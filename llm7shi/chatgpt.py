"""Sign in with ChatGPT: run Responses API requests on the user's ChatGPT plan.

Implements OpenAI's "ChatGPT plan usage for open-source apps" flow
(https://developers.openai.com/siwc/token-sharing-open-source). Section names in
comments (sign-in §3, profiles-and-sessions, ...) refer to those pages.

Credentials live in one file (default `$XDG_CONFIG_HOME/llm7shi/chatgpt.json`):
the host ID, issued client ID and issuer in plain text, and everything that is
either a bearer credential or personal (tokens, subject, email) as one Fernet
blob whose key is kept in the OS keyring. See chatgpt.md for why.
"""
from __future__ import annotations

import base64
import contextlib
import datetime
import functools
import hashlib
import json
import os
import secrets as secrets_module
import sys
import tempfile
import time
import uuid
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import List, Optional
from urllib.parse import parse_qs, quote, urlencode, urlparse

import httpx
from openai import APIStatusError, AuthenticationError, OpenAI

import jwt
import keyring
import keyring.errors
from cryptography.fernet import Fernet, InvalidToken

from .openai import OpenAIResponsesStreamGenerator, _handle_openai_error
from .utils import locked

# --- Constants (official documentation, retrieved 2026-11-26) ---------------

DISCOVERY_URL = "https://auth.openai.com/.well-known/openid-configuration"
AUTHORIZE_URL = "https://auth.openai.com/api/accounts/authorize"  # sign-in §2
TOKEN_URL     = "https://auth.openai.com/api/accounts/oauth/token"  # sign-in §3, refresh
API_BASE      = "https://api.openai.com/v1"                         # models-and-inference
RESOURCE      = "https://api.openai.com/v1"                         # authorize, exchange, refresh

REGISTRATION_CLIENT_ID = "dynamic_agent_client"  # first-time registration entrypoint only
AGENT_NAME_HINT = "llm7shi"                      # the app's actual name (first registration only)
PLAN_SCOPE = "chatgpt.tokens.use.direct"
SCOPES = ["openid", "profile", "email", "offline_access", "resource.invoke", PLAN_SCOPE]

CALLBACK_HOST = "127.0.0.1"  # never "localhost" (sign-in §2)
CALLBACK_PATH = "/auth/callback"
CALLBACK_PORT = 1455         # docs example; later sign-ins may change only the port
LOGIN_TIMEOUT = 300          # seconds to wait for the browser to come back

REFRESH_MARGIN = 300  # refresh when less than 5 minutes of the 1-hour access token remain
CLOCK_LEEWAY   = 5    # seconds of clock skew allowed for ID-token validation
LOCK_TIMEOUT   = 60   # a refresh holds the lock across a network round trip

USAGE_URL = "https://chatgpt.com/settings/usage"

KEYRING_SERVICE  = "llm7shi-chatgpt"
KEYRING_USERNAME = "secrets-key"

# Keyring backends that store nothing, or store it in plain text.
INSECURE_KEYRING_MODULES = ("keyring.backends.fail", "keyring.backends.null", "keyrings.alt")

# Refresh error codes that make the refresh token unusable (errors-and-recovery).
TERMINAL_REFRESH_ERRORS = {
    "invalid_grant",
    "invalid_refresh_token",
    "token_expired",
    "refresh_token_expired",
    "refresh_token_invalidated",
    "refresh_token_reused",
}

# Structured Responses error codes and their documented recovery (errors-and-recovery).
ERROR_HINTS = {
    "subscription_sharing_user_not_eligible":
        "ChatGPT plan usage is unavailable for this user, workspace, or policy.",
    "subscription_sharing_usage_limit_exceeded":
        f"Usage limit reached (plan or app-specific). Review it at {USAGE_URL}",
    "subscription_sharing_usage_unavailable":
        "Usage availability could not be checked. Try again later.",
    "subscription_sharing_unsupported_capability":
        "The request used an unsupported input, tool, feature, model, or service tier (see param).",
    "subscription_sharing_route_not_supported":
        "This HTTP method/endpoint is not supported for ChatGPT plan usage.",
    "subscription_sharing_invalid_user":
        "The subscriber context could not be validated. Run `llm7shi chatgpt login` if this persists.",
    "chatpass_v2_scope_not_authorized":
        "The granted permission does not authorize this operation. Check the client and grant.",
    "chatpass_v2_invalid_authorization_context":
        "The granted permission does not authorize this operation. Check the client and grant.",
    "subscription_sharing_user_unavailable":
        "User/workspace information is temporarily unavailable. Try again later.",
}

# Fields of the encrypted blob that belong to one token response; the rest
# (subject, email) is the account mapping, kept across sign-out.
TOKEN_FIELDS = ("access_token", "refresh_token", "expires_in", "saved_at", "scopes")


# --- Errors -------------------------------------------------------------------

class ChatGPTError(Exception):
    """Base class for errors raised by this module."""


class LoginRequired(ChatGPTError):
    """No usable credentials; the user must sign in."""


class PlanUsageDisabled(ChatGPTError):
    """Signed in, but `chatgpt.tokens.use.direct` was not granted."""


class CredentialStoreError(ChatGPTError):
    """The OS keyring is unavailable or would store secrets in plain text."""


class OAuthError(ChatGPTError):
    def __init__(self, message: str, code: Optional[str] = None):
        super().__init__(message)
        self.code = code


class InferenceError(ChatGPTError):
    def __init__(self, message: str, code: Optional[str] = None, param: Optional[str] = None):
        super().__init__(message)
        self.code = code
        self.param = param


# --- Files and keyring ----------------------------------------------------------

def default_path() -> Path:
    """`$XDG_CONFIG_HOME/llm7shi/chatgpt.json`, or `~/.config/llm7shi/chatgpt.json`."""
    base = os.environ.get("XDG_CONFIG_HOME") or os.path.join(os.path.expanduser("~"), ".config")
    return Path(base) / "llm7shi" / "chatgpt.json"


def _utc_now_iso() -> str:
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _read_json(path: Path) -> Optional[dict]:
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return None


def _write_json_atomic(path: Path, data: dict):
    """Temp file + rename, owner-only (sign-in §5); readers never see a half-written file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".tmp-", suffix=".json")
    try:
        os.chmod(tmp, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, ensure_ascii=False)
            f.write("\n")
            f.flush()
            os.fsync(f.fileno())
        for attempt in range(10):
            try:
                os.replace(tmp, path)
                break
            except PermissionError:
                # Windows refuses to replace a file another process has open
                # (e.g. a reader outside the refresh lock); it is only briefly
                if attempt == 9:
                    raise
                time.sleep(0.05)
    except BaseException:
        with contextlib.suppress(FileNotFoundError):
            os.unlink(tmp)
        raise


def _check_keyring():
    """Refuse a keyring that stores nothing or stores secrets in plain text."""
    backend = keyring.get_keyring()
    for b in getattr(backend, "backends", None) or [backend]:
        name = f"{type(b).__module__}.{type(b).__name__}"
        if type(b).__module__.startswith(INSECURE_KEYRING_MODULES):
            raise CredentialStoreError(
                f"No secure OS keyring is available (backend: {name}). Credentials are never "
                "stored in plain text; on Linux, run a Secret Service provider such as "
                "gnome-keyring or KeePassXC.")


# Every request builds an AuthManager, so without this each one would go to the keyring
# and fail once it becomes unreachable mid-run (a Secret Service daemon that exits:
# "Remote peer disconnected"). The key never changes and the decrypted tokens are in
# memory anyway, so keeping it for the life of the process exposes nothing new.
_cached_key: Optional[bytes] = None


def _load_key(create: bool = False, reload: bool = False) -> Optional[bytes]:
    """The Fernet key from the OS keyring, generated on first use if `create`.

    Served from the process cache unless `reload`, which reads the keyring again.
    """
    global _cached_key
    if _cached_key is not None and not reload:
        return _cached_key
    _check_keyring()
    try:
        key = keyring.get_password(KEYRING_SERVICE, KEYRING_USERNAME)
        if key is None and create:
            key = Fernet.generate_key().decode("ascii")
            keyring.set_password(KEYRING_SERVICE, KEYRING_USERNAME, key)
    except keyring.errors.KeyringError as e:
        raise CredentialStoreError(f"The OS keyring could not be used: {e}") from e
    _cached_key = key.encode("ascii") if key else None
    return _cached_key


@functools.lru_cache(maxsize=None)
def fetch_discovery() -> dict:
    resp = httpx.get(DISCOVERY_URL, timeout=30)
    resp.raise_for_status()
    return resp.json()


@functools.lru_cache(maxsize=None)
def _jwks_client(jwks_uri: str) -> "jwt.PyJWKClient":
    # PyJWKClient caches keys and refetches when an unknown `kid` appears.
    return jwt.PyJWKClient(jwks_uri)


def verify_id_token(id_token: str, client_id: str, nonce: Optional[str]) -> dict:
    """Validate an ID token (sign-in §4, website §6).

    `nonce=None` is used only for an ID token returned by a refresh, since the
    nonce is bound to the authorization request.
    """
    disc = fetch_discovery()
    algorithms = [a for a in disc.get("id_token_signing_alg_values_supported", []) if a != "none"]
    key = _jwks_client(disc["jwks_uri"]).get_signing_key_from_jwt(id_token)
    claims = jwt.decode(
        id_token,
        key.key,
        algorithms=algorithms,
        audience=client_id,
        issuer=disc["issuer"],
        leeway=CLOCK_LEEWAY,
        options={"require": ["sub", "exp", "iat"]},
    )
    if nonce is not None and claims.get("nonce") != nonce:
        raise OAuthError("The ID token nonce did not match.")
    if not isinstance(claims.get("sub"), str) or not claims["sub"]:
        raise OAuthError("The ID token did not contain a subject.")
    sid = claims.get("sid")
    if sid is not None and (not isinstance(sid, str) or not sid.strip()):
        raise OAuthError("The ID token contained an invalid session identifier.")
    return claims


def _post_token(data: dict) -> dict:
    """Form POST to the token endpoint; raises OAuthError with the error code."""
    resp = httpx.post(TOKEN_URL, data=data, headers={"Accept": "application/json"}, timeout=30)
    if resp.status_code == 200:
        return resp.json()
    try:
        body = resp.json()
    except ValueError:
        body = {}
    err = body.get("error")
    if isinstance(err, dict):  # RFC 6749 uses a string; tolerate an error object too
        code, desc = err.get("code"), err.get("message")
    else:
        code, desc = err, body.get("error_description")
    request_id = resp.headers.get("openai-request-id") or resp.headers.get("x-request-id")
    msg = f"Token endpoint returned HTTP {resp.status_code}"
    if code:
        msg += f" ({code})"
    if desc:
        msg += f": {desc}"
    if request_id:
        msg += f" [request_id={request_id}]"
    raise OAuthError(msg, code)


# --- AuthManager ----------------------------------------------------------------

class AuthManager:
    """One credential record (sign-in §5) that keeps its access token fresh.

    `record` holds the plain-text part of the file (`ext_agent_host_id`,
    `client_id`, `issuer`); `secrets` the decrypted part (`subject`, `email`
    and the TOKEN_FIELDS).
    """

    def __init__(self, path=None):
        self.path = Path(path) if path is not None else default_path()
        self._load()

    @property
    def lock_path(self) -> Path:
        return self.path.with_suffix(".lock")

    def _load(self):
        self.record = _read_json(self.path) or {}
        self.secrets = {}
        self.undecryptable = False
        blob = self.record.pop("secrets", None)
        if blob:
            try:
                self.secrets = self._decrypt(blob, _load_key())
            except InvalidToken:
                try:
                    # the cached key may be stale: another process re-created the key
                    # (after a keyring reset) and re-encrypted the file with it
                    self.secrets = self._decrypt(blob, _load_key(reload=True))
                except InvalidToken:
                    # signed out rather than an error (chatgpt.md: Losing the Key Is Recoverable)
                    self.undecryptable = True

    @staticmethod
    def _decrypt(blob: str, key: Optional[bytes]) -> dict:
        if key is None:
            raise InvalidToken
        return json.loads(Fernet(key).decrypt(blob.encode("ascii")))

    def save(self):
        data = dict(self.record)
        if self.secrets:
            key = _load_key(create=True)
            data["secrets"] = Fernet(key).encrypt(
                json.dumps(self.secrets, ensure_ascii=False).encode("utf-8")).decode("ascii")
        _write_json_atomic(self.path, data)
        self.undecryptable = False

    @property
    def signed_in(self) -> bool:
        return bool(self.secrets.get("refresh_token"))

    @property
    def plan_enabled(self) -> bool:
        return PLAN_SCOPE in self.secrets.get("scopes", [])

    @property
    def expires_at(self) -> float:
        saved_at = self.secrets.get("saved_at")
        if not saved_at:
            return 0
        start = datetime.datetime.strptime(saved_at, "%Y-%m-%dT%H:%M:%SZ").replace(
            tzinfo=datetime.timezone.utc).timestamp()
        return start + int(self.secrets.get("expires_in") or 0)

    def clear_tokens(self):
        """Drop tokens but keep the client/account mapping (profiles-and-sessions)."""
        for k in TOKEN_FIELDS:
            self.secrets.pop(k, None)

    def _require_signed_in(self):
        if self.undecryptable:
            raise LoginRequired(
                f"The credentials in {self.path} could not be decrypted (keyring key missing "
                "or replaced). Run `llm7shi chatgpt login`.")
        if not self.signed_in:
            raise LoginRequired("Not signed in with ChatGPT. Run `llm7shi chatgpt login`.")

    def ensure_valid(self):
        self._require_signed_in()
        if not self.plan_enabled:
            raise PlanUsageDisabled(
                f"ChatGPT plan usage ({PLAN_SCOPE}) was not granted. "
                "Run `llm7shi chatgpt login --consent` to enable it.")
        if self.expires_at - REFRESH_MARGIN < time.time():
            self.refresh()

    def refresh(self):
        """Rotate the refresh token (profiles-and-sessions: Refreshing tokens)."""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with locked(self.lock_path, "a", timeout=LOCK_TIMEOUT):
            # Re-read under the lock: another process may have rotated the token
            # (use its result) or signed out (stop) while we waited.
            previous = self.secrets.get("refresh_token")
            self._load()
            self._require_signed_in()
            if (self.secrets["refresh_token"] != previous
                    and self.expires_at - REFRESH_MARGIN >= time.time()):
                return
            try:
                tokens = _post_token({
                    "grant_type":    "refresh_token",
                    "client_id":     self.record["client_id"],  # issued ID, never dynamic_agent_client
                    "refresh_token": self.secrets["refresh_token"],
                    "resource":      RESOURCE,
                    # `scope` omitted to retain the grant
                })
            except OAuthError as e:
                if e.code in TERMINAL_REFRESH_ERRORS:
                    self.clear_tokens()
                    self.save()
                    raise LoginRequired(
                        f"{e}\nThe session has ended. Run `llm7shi chatgpt login` again.") from e
                if e.code == "invalid_client":
                    raise OAuthError(f"{e}\nThe saved client ID was rejected.", e.code) from e
                raise  # temporary failure: keep credentials
            if id_token := tokens.get("id_token"):
                claims = verify_id_token(id_token, self.record["client_id"], nonce=None)
                if claims["sub"] != self.secrets.get("subject"):
                    raise OAuthError("The refreshed ID token belongs to a different account.")
            self._apply_tokens(tokens)
            self.save()

    def _apply_tokens(self, tokens: dict):
        """Replace access token, expiry, scopes and refresh token together (sign-in §5).

        The ID token itself is not kept: its claims are extracted at sign-in, and
        `id_token_hint` is never sent (see _authorization_params).
        """
        self.secrets["access_token"]  = tokens["access_token"]
        self.secrets["refresh_token"] = tokens["refresh_token"]
        self.secrets["expires_in"]    = int(tokens.get("expires_in") or 3600)
        self.secrets["saved_at"]      = _utc_now_iso()
        if "scope" in tokens:
            self.secrets["scopes"] = tokens["scope"].split()

    def make_client(self) -> OpenAI:
        # the access token is the bearer credential; retries are left to the caller
        return OpenAI(api_key=self.secrets["access_token"], base_url=API_BASE, max_retries=0)

    def call(self, f, *args, **kwargs):
        """Refresh if near expiry, call f(client, ...), and retry once after a 401."""
        self.ensure_valid()
        try:
            return f(self.make_client(), *args, **kwargs)
        except AuthenticationError:
            self.refresh()
            return f(self.make_client(), *args, **kwargs)


# --- Sign-in --------------------------------------------------------------------

def _pkce_pair() -> tuple:
    verifier = secrets_module.token_urlsafe(64)
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    challenge = base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")
    return verifier, challenge


def _redirect_uri(port: int) -> str:
    return f"http://{CALLBACK_HOST}:{port}{CALLBACK_PATH}"


_CALLBACK_PAGE = """<!doctype html><html><head><meta charset="utf-8"><title>llm7shi</title></head>
<body style="font-family:sans-serif;margin:3em"><h1>{title}</h1><p>{message}</p></body></html>"""


class _CallbackHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        url = urlparse(self.path)
        if url.path != CALLBACK_PATH:
            self.send_error(404)  # e.g. /favicon.ico; keep waiting for the callback
            return
        result = {k: v[0] for k, v in parse_qs(url.query).items()}
        self.server.result = result
        if "error" in result:
            page = _CALLBACK_PAGE.format(title="Sign-in was not completed",
                                         message="Return to the terminal for details.")
        else:
            page = _CALLBACK_PAGE.format(title="Sign in with ChatGPT",
                                         message="You can close this tab and return to the terminal.")
        body = page.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format, *args):
        pass  # the query holds the authorization code


def _start_listener() -> HTTPServer:
    """Bind the loopback listener before the browser is opened (sign-in §2).

    Falls back to a free port when 1455 is taken (e.g. by the Codex CLI), which
    the docs allow: later sign-ins may change only the port.
    """
    try:
        server = HTTPServer((CALLBACK_HOST, CALLBACK_PORT), _CallbackHandler)
    except OSError:
        server = HTTPServer((CALLBACK_HOST, 0), _CallbackHandler)
    server.result = None
    server.timeout = 1  # handle_request() returns regularly so the deadline is checked
    return server


def _wait_for_callback(server: HTTPServer, timeout: float = LOGIN_TIMEOUT) -> dict:
    deadline = time.monotonic() + timeout
    while server.result is None:
        if time.monotonic() >= deadline:
            raise OAuthError("Timed out waiting for the browser to return. Run login again "
                             "(or use --url to paste the redirected URL).")
        server.handle_request()
    return server.result


def _read_pasted_callback(redirect_uri: str, out) -> dict:
    """Ask the user to paste the URL the browser was redirected to (--url).

    Nothing listens on the loopback address, so the browser shows a connection
    error after sign-in; its address bar still holds `code`, `state` and (on a
    new registration) the issued `client_id`. A bare query string is accepted too.
    """
    print("After signing in, the browser is redirected to a page that fails to load:", file=out)
    print(f"  {redirect_uri}?code=...", file=out)
    print("Copy the full URL from the address bar and paste it here.", file=out)
    try:
        pasted = input("Callback URL: ").strip()
    except EOFError:
        pasted = ""
    if not pasted:
        raise OAuthError("No URL was pasted.")
    if "?" in pasted:
        base, query = pasted.split("?", 1)
        if base and base != redirect_uri:
            raise OAuthError(f"The pasted URL does not start with {redirect_uri}.")
    else:
        query = pasted
    return {k: v[0] for k, v in parse_qs(query.split("#", 1)[0]).items()}


def _authorization_params(auth: AuthManager, redirect_uri: str, state: str, nonce: str,
                          challenge: str, consent: bool) -> dict:
    client_id = auth.record.get("client_id")
    params = {
        "response_type":         "code",
        "client_id":             client_id or REGISTRATION_CLIENT_ID,
        "ext_agent_host_id":     auth.record["ext_agent_host_id"],
        "redirect_uri":          redirect_uri,
        "scope":                 " ".join(SCOPES),
        "resource":              RESOURCE,
        "state":                 state,
        "nonce":                 nonce,
        "code_challenge_method": "S256",
        "code_challenge":        challenge,
    }
    if client_id is None:
        params["agent_name_hint"] = AGENT_NAME_HINT
    elif auth.secrets.get("email"):
        params["login_hint"] = auth.secrets["email"]
    # `id_token_hint` is not sent: the URL is printed (as a fallback in browser
    # mode, for copying in --url mode), and URLs containing it must be kept out
    # of logs (profiles-and-sessions); without it the account selector is shown.
    if consent:
        params["prompt"] = "consent"  # re-request plan usage after an earlier decline
    return params


def login(path=None, *, browser: bool = True, consent: bool = False, out=sys.stdout) -> AuthManager:
    """Sign in with ChatGPT (sign-in §1-§5) and save the credentials.

    browser=True opens the authorization URL and receives the callback on a
    loopback listener; browser=False prints the URL and reads the redirected URL
    pasted back by the user (for SSH sessions and VMs). The first sign-in
    registers a client with `dynamic_agent_client`; later ones reauthorize the
    saved client ID with the same host ID.
    """
    auth = AuthManager(path)
    # fail on an unusable keyring before the browser is involved; reload so that
    # save() encrypts with the key actually in the keyring, not a stale cached one
    _load_key(create=True, reload=True)
    if not auth.record.get("ext_agent_host_id"):
        # chosen and persisted before the first sign-in (overview: Host-ID)
        auth.record["ext_agent_host_id"] = f"urn:uuid:{uuid.uuid4()}"
        auth.save()
    client_id = auth.record.get("client_id")
    registering = client_id is None

    state = secrets_module.token_urlsafe(32)
    nonce = secrets_module.token_urlsafe(32)
    verifier, challenge = _pkce_pair()

    print("Registering a new client" if registering else f"Reauthorizing client {client_id}", file=out)
    server = _start_listener() if browser else None
    try:
        redirect_uri = _redirect_uri(server.server_port if server else CALLBACK_PORT)
        params = _authorization_params(auth, redirect_uri, state, nonce, challenge, consent)
        auth_url = f"{AUTHORIZE_URL}?{urlencode(params, quote_via=quote)}"
        if server:
            print("Opening the browser to Sign in with ChatGPT. If it does not open, "
                  f"visit this URL:\n\n{auth_url}\n", file=out, flush=True)
            webbrowser.open(auth_url)
            print("Waiting for the browser...", file=out, flush=True)
            result = _wait_for_callback(server)
        else:
            print(f"Open this URL in a browser to Sign in with ChatGPT:\n\n{auth_url}\n", file=out)
            result = _read_pasted_callback(redirect_uri, out)
    finally:
        if server:
            server.server_close()

    # Validate state before looking at anything else (sign-in §3).
    if result.get("state") != state:
        raise OAuthError("state mismatch (possible CSRF or a URL from another attempt).")
    if "error" in result:
        if result["error"] == "access_denied":
            raise OAuthError("Consent was declined; nothing was saved.", "access_denied")
        raise OAuthError(f"Authorization failed: {result.get('error_description') or result['error']}",
                         result["error"])
    if not result.get("code"):
        raise OAuthError("The callback did not contain an authorization code.")

    returned_client_id = result.get("client_id")
    if registering:
        if not returned_client_id or returned_client_id == REGISTRATION_CLIENT_ID:
            raise OAuthError("Registration incomplete: the callback did not include an issued client_id.")
        client_id = returned_client_id
    elif returned_client_id and returned_client_id != client_id:
        raise OAuthError(f"The callback returned a different client_id ({returned_client_id}); "
                         "rejected, the existing registration is kept.")

    try:
        tokens = _post_token({
            "grant_type":    "authorization_code",
            "client_id":     client_id,
            "code":          result["code"],
            "code_verifier": verifier,
            "redirect_uri":  redirect_uri,  # the exact URI of the authorization request
            "resource":      RESOURCE,
        })
    except OAuthError as e:
        if e.code == "invalid_grant":
            raise OAuthError(f"{e}\nThe code was discarded. Run login again.", e.code) from e
        raise
    for k in ("id_token", "access_token", "refresh_token"):
        if not tokens.get(k):
            raise OAuthError(f"The token response did not contain {k}.")

    claims = verify_id_token(tokens["id_token"], client_id, nonce)
    if auth.secrets.get("subject") and claims["sub"] != auth.secrets["subject"]:
        raise OAuthError("Signed in as a different account than the saved registration; "
                         "credentials were not replaced.")

    email = claims.get("email") if claims.get("email") and claims.get("email_verified") is True else None
    auth.record["client_id"] = client_id
    auth.record["issuer"] = claims["iss"]
    auth.secrets = {"subject": claims["sub"], "email": email or auth.secrets.get("email")}
    auth._apply_tokens(tokens)
    auth.save()
    return auth


def logout(path=None, out=sys.stdout) -> Optional[bool]:
    """Revoke the refresh token, then clear tokens locally (profiles-and-sessions).

    Returns True if the revocation was confirmed, False if it was not (the
    tokens are cleared anyway), None if not signed in. The client ID, host ID and
    account mapping are kept so the next login reuses the registration.
    """
    auth = AuthManager(path)
    auth.path.parent.mkdir(parents=True, exist_ok=True)
    with locked(auth.lock_path, "a", timeout=LOCK_TIMEOUT):
        auth._load()
        refresh_token = auth.secrets.get("refresh_token")
        if not refresh_token:
            if auth.undecryptable:
                # nothing can be revoked without the key; drop the unreadable blob
                auth.save()
            print("Not signed in.", file=out)
            return None
        confirmed = False
        endpoint = fetch_discovery()["revocation_endpoint"]
        for attempt in range(3):
            try:
                resp = httpx.post(endpoint, timeout=30, data={
                    "token":           refresh_token,
                    "token_type_hint": "refresh_token",
                    "client_id":       auth.record["client_id"],
                })
                if resp.status_code == 200:
                    confirmed = True
                    break
                if resp.status_code < 500:
                    print(f"Revocation returned HTTP {resp.status_code}.", file=out)
                    break
            except httpx.TransportError:
                pass
            if attempt < 2:
                time.sleep(2 ** attempt)
        auth.clear_tokens()
        auth.save()
    return confirmed


# --- Models and inference ---------------------------------------------------------

def list_models(auth: Optional[AuthManager] = None) -> List[dict]:
    """GET /v1/models; keep `visibility == "list"` in server order (models-and-inference §1).

    The body has `models[]` with `slug`/`display_name`, not the standard `data[]`,
    so the raw response is parsed.
    """
    auth = auth or AuthManager()

    def fetch(client):
        return json.loads(client.models.with_raw_response.list().text)

    data = auth.call(fetch)
    return [m for m in data.get("models", []) if m.get("visibility") == "list"]


def default_model(auth: Optional[AuthManager] = None) -> str:
    """The last listed model, which tends to be the lightest."""
    models = list_models(auth)
    if not models:
        raise InferenceError("The account has no listed models.", "no_models")
    return models[-1]["slug"]


def describe_api_error(e: APIStatusError) -> tuple:
    """(message, code, param) preserving status, error code and request ID (errors-and-recovery)."""
    body = e.body if isinstance(e.body, dict) else {}
    nested = body.get("error") if isinstance(body.get("error"), dict) else {}
    code = body.get("code") or nested.get("code")
    param = body.get("param") or nested.get("param")
    detail = body.get("message") or nested.get("message") or body.get("detail") or e.message
    lines = [f"HTTP {e.status_code}" + (f" {code}" if code else "") + f": {detail}"]
    if param:
        lines.append(f"param: {param}")
    if code in ERROR_HINTS:
        lines.append(ERROR_HINTS[code])
    elif e.status_code == 401:
        lines.append("Identity or plan permission was not accepted. Check the account and granted scopes.")
    elif e.status_code == 403:
        lines.append("A policy or permission check (e.g. serving region) prevented the request.")
    elif e.status_code == 503:
        lines.append("Direct routing is unavailable. Try again later.")
    if e.request_id:
        lines.append(f"request_id: {e.request_id}")
    return "\n".join(lines), code, param


class ChatGPTStreamGenerator(OpenAIResponsesStreamGenerator):
    """Responses stream on the ChatGPT plan: bearer token from AuthManager, and a
    request counts as successful only after `response.completed` (models-and-inference §3)."""

    def __init__(self, *args, auth: AuthManager, **kwargs):
        super().__init__(*args, **kwargs)
        self.auth = auth

    def make_stream(self):
        self.completed = False
        self.stopped = False
        self.auth.ensure_valid()
        self.client = self.auth.make_client()
        try:
            return super().make_stream()
        except AuthenticationError:
            # the token can be revoked or rotated elsewhere before it expires
            self.auth.refresh()
            self.client = self.auth.make_client()
            return super().make_stream()

    def process_chunk(self, event, processor) -> bool:
        event_type = getattr(event, "type", None)
        if event_type == "response.completed":
            self.completed = True
        elif event_type == "response.failed":
            err = event.response.error
            code = err.code if err else "unknown_error"
            message = f"{code}: {err.message}" if err and err.message else code
            if code in ERROR_HINTS:
                message += f"\n{ERROR_HINTS[code]}"
            raise InferenceError(message, code)
        elif event_type == "response.incomplete":
            details = event.response.incomplete_details
            raise InferenceError(f"incomplete: {details.reason if details else ''}", "incomplete")
        elif event_type == "error":
            raise InferenceError(f"{event.code or 'error'}: {event.message}", event.code, event.param)
        if not super().process_chunk(event, processor):
            self.stopped = True  # stopped on our side (repetition, max_length)
            return False
        return True

    def finalize_stream(self, processor):
        super().finalize_stream(processor)
        if not self.completed and not self.stopped:
            raise InferenceError("Stream ended without response.completed.", "interrupted")

    def handle_error(self, e: Exception):
        if isinstance(e, APIStatusError):
            # 429 is the plan's usage limit, which a retry within minutes cannot clear
            if e.status_code != 429:
                retry = _handle_openai_error(e)
                if retry is not None:
                    return retry
            message, code, param = describe_api_error(e)
            raise InferenceError(message, code, param) from e
        return None
