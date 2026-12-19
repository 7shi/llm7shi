"""Tests for llm7shi.chatgpt: Sign in with ChatGPT and plan-usage inference.

The token endpoint, discovery and JWKS are mocked (ID tokens are signed with a
local RSA key) and the OS keyring is replaced with an in-memory backend, so no
account, network or real keyring is touched. Ported from codex-oauth's tests,
plus the storage rules specific to llm7shi: nothing secret or personal in plain
text, and no plain-text keyring backend.
"""
import json
import os
import stat
import sys
import threading
import time
from urllib.parse import parse_qs, urlencode, urlparse

import httpx
import jwt
import keyring
import keyring.backend
import openai
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa

from llm7shi import chatgpt as cg
from llm7shi import compat

KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
ISS = "https://auth.openai.com"
ISSUED = "oaiapp_TEST123"
EMAIL = "a@example.com"


def make_id_token(aud=ISSUED, nonce=None, sub="user-1", exp=3600):
    now = int(time.time())
    claims = {"iss": ISS, "sub": sub, "aud": [aud], "iat": now, "exp": now + exp,
              "email": EMAIL, "email_verified": True}
    if nonce:
        claims["nonce"] = nonce
    return jwt.encode(claims, KEY, algorithm="RS256")


class MemoryKeyring(keyring.backend.KeyringBackend):
    priority = 1

    def __init__(self):
        super().__init__()
        self.store = {}

    def get_password(self, service, username):
        return self.store.get((service, username))

    def set_password(self, service, username, password):
        self.store[(service, username)] = password

    def delete_password(self, service, username):
        self.store.pop((service, username), None)


class FakeJWKClient:
    def get_signing_key_from_jwt(self, token):
        return type("Key", (), {"key": KEY.public_key()})()


@pytest.fixture
def env(monkeypatch, tmp_path):
    """Isolated config dir, memory keyring and mocked endpoints. Returns the
    scenario dict: set keys before calling login() to change the mocks."""
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    previous = keyring.get_keyring()
    monkeypatch.setattr(cg, "_cached_key", None)
    ring = MemoryKeyring()
    keyring.set_keyring(ring)
    sc = {"token_calls": [], "ring": ring}
    monkeypatch.setattr(cg, "fetch_discovery", lambda: {
        "issuer": ISS, "jwks_uri": "x", "revocation_endpoint": "https://rev",
        "id_token_signing_alg_values_supported": ["RS256"]})
    monkeypatch.setattr(cg, "_jwks_client", lambda uri: FakeJWKClient())

    def callback(auth_url):
        p = {k: v[0] for k, v in parse_qs(urlparse(auth_url).query).items()}
        sc["auth_params"] = p
        cb = {"state": "evil" if sc.get("tamper") else p["state"], "code": "CODE1"}
        if sc.get("deny"):
            cb = {"state": p["state"], "error": "access_denied"}
        if p["client_id"] == cg.REGISTRATION_CLIENT_ID:
            cb["client_id"] = ISSUED
        if sc.get("other_client"):
            cb["client_id"] = "oaiapp_OTHER"
        return p["redirect_uri"], urlencode(cb)

    def fake_input(prompt=""):
        redirect_uri, query = callback(sc["printed_url"])
        if sc.get("query_only"):
            return query
        if sc.get("wrong_base"):
            return "http://localhost:1455/auth/callback?" + query
        return redirect_uri + "?" + query

    monkeypatch.setattr("builtins.input", fake_input)

    def fake_open(url):
        # the browser follows the redirect to the loopback listener
        sc["opened"] = url
        redirect_uri, query = callback(url)
        threading.Thread(target=lambda: httpx.get(redirect_uri + "?" + query, timeout=10)).start()
        return True

    monkeypatch.setattr(cg.webbrowser, "open", fake_open)

    def fake_post_token(data):
        sc["token_calls"].append(data)
        if sc.get("refresh_error") and data["grant_type"] == "refresh_token":
            raise cg.OAuthError("HTTP 400", sc["refresh_error"])
        n = len(sc["token_calls"])
        resp = {"access_token": f"AT-SECRET-{n}", "refresh_token": f"RT-SECRET-{n}",
                "token_type": "Bearer", "expires_in": 3600,
                "scope": sc.get("scope", " ".join(cg.SCOPES))}
        if data["grant_type"] == "authorization_code":
            resp["id_token"] = make_id_token(nonce=sc["auth_params"]["nonce"], sub=sc.get("sub", "user-1"))
        return resp

    monkeypatch.setattr(cg, "_post_token", fake_post_token)
    yield sc
    keyring.set_keyring(previous)


class Out:
    """Captures login output and remembers the printed authorization URL for fake_input."""

    def __init__(self, sc):
        self.sc, self.text = sc, ""

    def write(self, s):
        self.text += s
        for line in s.splitlines():
            if line.startswith(cg.AUTHORIZE_URL):
                self.sc["printed_url"] = line.strip()

    def flush(self):
        pass


def login(sc, browser=False, consent=False, **options):
    """Run login with fresh mock options; returns (auth or exception, output, authorize params)."""
    for k in ("tamper", "deny", "other_client", "query_only", "wrong_base", "sub", "scope", "auth_params"):
        sc.pop(k, None)
    sc.update(options)
    sc["token_calls"].clear()
    out = Out(sc)
    try:
        result = cg.login(browser=browser, consent=consent, out=out)
    except cg.ChatGPTError as e:
        result = e
    return result, out.text, sc.get("auth_params", {})


def saved():
    with open(cg.default_path()) as f:
        return json.load(f)


def expire():
    auth = cg.AuthManager()
    auth.secrets["saved_at"] = "2000-01-01T00:00:00Z"
    auth.save()


# --- storage ---------------------------------------------------------------------

def test_file_holds_nothing_secret_or_personal(env):
    auth, out, _ = login(env)
    assert isinstance(auth, cg.AuthManager)
    raw = cg.default_path().read_text()
    data = json.loads(raw)
    assert set(data) == {"ext_agent_host_id", "client_id", "issuer", "secrets"}
    for secret in ("SECRET", "user-1", EMAIL, "eyJ"):
        assert secret not in raw
    if sys.platform != "win32":  # no POSIX modes on Windows; the blob is encrypted anyway
        assert stat.S_IMODE(os.stat(cg.default_path()).st_mode) == 0o600
    # only the encryption key is in the keyring
    assert list(env["ring"].store) == [(cg.KEYRING_SERVICE, cg.KEYRING_USERNAME)]
    assert len(env["ring"].store[(cg.KEYRING_SERVICE, cg.KEYRING_USERNAME)]) == 44
    reloaded = cg.AuthManager()
    assert reloaded.secrets["subject"] == "user-1" and reloaded.secrets["email"] == EMAIL
    assert reloaded.secrets["refresh_token"] == "RT-SECRET-1"
    assert "id_token" not in reloaded.secrets
    assert "SECRET" not in out and "eyJ" not in out


def test_plaintext_keyring_is_refused(env):
    class PlaintextKeyring(MemoryKeyring):
        pass

    PlaintextKeyring.__module__ = "keyrings.alt.file"
    keyring.set_keyring(PlaintextKeyring())
    result, _, _ = login(env)
    assert isinstance(result, cg.CredentialStoreError)
    assert not cg.default_path().exists()


def test_lost_key_requires_login_but_keeps_registration(env):
    login(env)
    env["ring"].store.clear()
    cg._cached_key = None  # as seen by a new process
    auth = cg.AuthManager()
    assert auth.undecryptable
    with pytest.raises(cg.LoginRequired, match="could not be decrypted"):
        auth.ensure_valid()
    auth, _, p = login(env)
    assert isinstance(auth, cg.AuthManager)
    assert p["client_id"] == ISSUED and "login_hint" not in p  # email was encrypted with the lost key


def test_key_is_read_from_keyring_once_per_process(env):
    """Requests keep working after the keyring becomes unreachable mid-process."""
    login(env)

    class BrokenKeyring(MemoryKeyring):
        def get_password(self, service, username):
            raise keyring.errors.KeyringError("Remote peer disconnected")

    keyring.set_keyring(BrokenKeyring())
    auth = cg.AuthManager()
    assert auth.secrets["refresh_token"] == "RT-SECRET-1"
    auth.save()


def test_stale_cached_key_is_reloaded(env):
    """Another process re-created the key and re-encrypted the file."""
    login(env)
    cg._cached_key = cg.Fernet.generate_key()  # what this process saw before the reset
    auth = cg.AuthManager()
    assert not auth.undecryptable
    assert auth.secrets["refresh_token"] == "RT-SECRET-1"
    assert cg._cached_key == env["ring"].store[(cg.KEYRING_SERVICE, cg.KEYRING_USERNAME)].encode("ascii")


# --- registration / reauthorization ------------------------------------------------

def test_first_registration(env):
    auth, _, p = login(env)
    assert isinstance(auth, cg.AuthManager)
    assert p["client_id"] == "dynamic_agent_client"
    assert p["agent_name_hint"] == "llm7shi"
    assert p["redirect_uri"] == "http://127.0.0.1:1455/auth/callback"
    assert p["scope"] == " ".join(cg.SCOPES)
    assert p["resource"] == "https://api.openai.com/v1"
    assert p["code_challenge_method"] == "S256" and p["nonce"] and p["state"]
    assert p["ext_agent_host_id"].startswith("urn:uuid:")
    exchange = env["token_calls"][0]
    assert exchange["client_id"] == ISSUED
    assert exchange["redirect_uri"] == p["redirect_uri"]
    assert exchange["resource"] == cg.RESOURCE
    assert saved()["client_id"] == ISSUED


def test_browser_login_receives_callback(env, monkeypatch):
    monkeypatch.setattr(cg, "CALLBACK_PORT", 0)  # any free port, so tests never collide
    auth, out, p = login(env, browser=True)
    assert isinstance(auth, cg.AuthManager), out
    assert env["opened"] in out  # printed as a fallback in case no browser opens
    assert p["redirect_uri"].startswith("http://127.0.0.1:")
    assert env["token_calls"][0]["redirect_uri"] == p["redirect_uri"]


def test_browser_login_falls_back_to_free_port(env):
    import socket
    with socket.socket() as busy:
        busy.bind((cg.CALLBACK_HOST, 0))
        busy.listen()
        port = busy.getsockname()[1]
        with pytest.MonkeyPatch.context() as mp:
            mp.setattr(cg, "CALLBACK_PORT", port)
            auth, out, p = login(env, browser=True)
    assert isinstance(auth, cg.AuthManager), out
    assert f":{port}/" not in p["redirect_uri"]


def test_browser_login_state_mismatch(env, monkeypatch):
    monkeypatch.setattr(cg, "CALLBACK_PORT", 0)
    result, _, _ = login(env, browser=True, tamper=True)
    assert isinstance(result, cg.OAuthError) and "state mismatch" in str(result)


def test_reauthorization_reuses_client_and_host(env):
    _, _, first = login(env)
    auth, out, p = login(env)
    assert isinstance(auth, cg.AuthManager)
    assert p["client_id"] == ISSUED
    assert p["ext_agent_host_id"] == first["ext_agent_host_id"]
    assert "agent_name_hint" not in p and "id_token_hint" not in p
    assert p["login_hint"] == EMAIL


def test_bare_query_string_is_accepted(env):
    auth, _, _ = login(env, query_only=True)
    assert isinstance(auth, cg.AuthManager)


def test_wrong_redirect_base_is_rejected(env):
    result, _, _ = login(env, wrong_base=True)
    assert isinstance(result, cg.OAuthError) and "does not start with" in str(result)


def test_different_client_id_is_rejected(env):
    login(env)
    result, _, _ = login(env, other_client=True)
    assert isinstance(result, cg.OAuthError) and "different client_id" in str(result)
    assert saved()["client_id"] == ISSUED


def test_different_account_is_rejected(env):
    login(env)
    result, _, _ = login(env, sub="user-2")
    assert isinstance(result, cg.OAuthError) and "different account" in str(result)
    assert cg.AuthManager().secrets["subject"] == "user-1"


def test_state_mismatch(env):
    result, _, _ = login(env, tamper=True)
    assert isinstance(result, cg.OAuthError) and "state mismatch" in str(result)
    assert "client_id" not in saved()  # only the host ID was persisted


def test_access_denied(env):
    result, _, _ = login(env, deny=True)
    assert isinstance(result, cg.OAuthError) and "declined" in str(result)
    assert "secrets" not in saved()


def test_plan_scope_missing_then_consent(env):
    auth, _, _ = login(env, scope="openid profile email offline_access")
    assert not auth.plan_enabled
    with pytest.raises(cg.PlanUsageDisabled, match="--consent"):
        cg.AuthManager().ensure_valid()
    auth, _, p = login(env, consent=True)
    assert auth.plan_enabled and p["prompt"] == "consent"


# --- refresh / sign-out ------------------------------------------------------------

def test_refresh_rotates_tokens(env):
    login(env)
    expire()
    env["token_calls"].clear()
    cg.AuthManager().ensure_valid()
    form = env["token_calls"][0]
    assert form["grant_type"] == "refresh_token"
    assert form["client_id"] == ISSUED
    assert form["resource"] == cg.RESOURCE
    assert "scope" not in form
    assert cg.AuthManager().secrets["refresh_token"] == "RT-SECRET-1"


def test_terminal_refresh_error_clears_tokens(env):
    login(env)
    expire()
    env["refresh_error"] = "refresh_token_reused"
    with pytest.raises(cg.LoginRequired):
        cg.AuthManager().ensure_valid()
    auth = cg.AuthManager()
    assert not auth.signed_in and auth.record["client_id"] == ISSUED
    assert auth.secrets["subject"] == "user-1"
    env.pop("refresh_error")
    auth, _, p = login(env)
    assert isinstance(auth, cg.AuthManager) and p["client_id"] == ISSUED


def test_temporary_refresh_error_keeps_tokens(env):
    login(env)
    expire()
    env["refresh_error"] = "server_error"
    with pytest.raises(cg.OAuthError):
        cg.AuthManager().ensure_valid()
    assert cg.AuthManager().secrets["refresh_token"] == "RT-SECRET-1"


def test_logout_revokes_and_keeps_registration(env, monkeypatch):
    login(env)
    posted = {}

    def fake_post(url, data=None, **kwargs):
        posted.update(data, url=url)
        return httpx.Response(200)

    monkeypatch.setattr(cg.httpx, "post", fake_post)
    assert cg.logout(out=Out(env)) is True
    assert posted["url"] == "https://rev"
    assert posted["token"] == "RT-SECRET-1"
    assert posted["token_type_hint"] == "refresh_token"
    assert posted["client_id"] == ISSUED
    auth = cg.AuthManager()
    assert not auth.signed_in and auth.record["client_id"] == ISSUED
    with pytest.raises(cg.LoginRequired, match="Not signed in"):
        auth.ensure_valid()
    assert cg.logout(out=Out(env)) is None


# --- ID token validation ----------------------------------------------------------

@pytest.mark.parametrize("token_args", [
    {"aud": "oaiapp_OTHER", "nonce": "N1"},
    {"nonce": "other"},
    {"nonce": "N1", "exp": -100},
], ids=["audience", "nonce", "expired"])
def test_invalid_id_token_is_rejected(env, token_args):
    with pytest.raises((jwt.PyJWTError, cg.OAuthError)):
        cg.verify_id_token(make_id_token(**token_args), ISSUED, "N1")


# --- inference ---------------------------------------------------------------------

def _response(status, **extra):
    return {"id": "r", "object": "response", "created_at": 0, "model": "m", "output": [],
            "parallel_tool_calls": True, "tool_choice": "auto", "tools": [], "status": status, **extra}


USAGE = {"input_tokens": 20, "input_tokens_details": {"cached_tokens": 0},
         "output_tokens": 15, "output_tokens_details": {"reasoning_tokens": 8}, "total_tokens": 35}


@pytest.fixture
def api(env, monkeypatch):
    """Signed in, with the API behind a mock transport. Set "limit", "fail",
    "cut" or "unauthorized" in the returned dict; "body" holds the last request."""
    login(env)
    mode = {"auth_headers": []}

    def handler(req):
        mode["auth_headers"].append(req.headers["authorization"])
        if mode.pop("unauthorized", False):
            return httpx.Response(401, json={"error": {"message": "expired", "type": "x",
                                                       "code": None, "param": None}})
        if req.url.path.endswith("/models"):
            return httpx.Response(200, json={"models": [
                {"slug": "hidden", "visibility": "hide"},
                {"slug": "m-1", "display_name": "M One", "visibility": "list"},
                {"slug": "m-2", "display_name": "M Two", "visibility": "list"}]})
        mode["body"] = json.loads(req.content)
        if mode.get("limit"):
            return httpx.Response(429, json={"error": {
                "code": "subscription_sharing_usage_limit_exceeded", "message": "limit",
                "type": "x", "param": None}})
        events = [{"type": "response.output_text.delta", "delta": "Hello", "item_id": "i",
                   "output_index": 0, "content_index": 0, "sequence_number": 1, "logprobs": []}]
        if mode.get("fail"):
            events.append({"type": "response.failed", "sequence_number": 2, "response": _response(
                "failed", error={"code": "subscription_sharing_usage_unavailable", "message": "x"})})
        elif not mode.get("cut"):
            events.append({"type": "response.completed", "sequence_number": 2,
                           "response": _response("completed", usage=USAGE)})
        sse = "".join(f"event: {e['type']}\ndata: {json.dumps(e)}\n\n" for e in events)
        return httpx.Response(200, text=sse, headers={"content-type": "text/event-stream"})

    def make_client(self):
        return openai.OpenAI(api_key=self.secrets["access_token"], base_url=cg.API_BASE, max_retries=0,
                             http_client=httpx.Client(transport=httpx.MockTransport(handler)))

    monkeypatch.setattr(cg.AuthManager, "make_client", make_client)
    monkeypatch.delenv("OPENAI_BASE_URL", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    return mode


def generate(model="chatgpt:m-1", **kwargs):
    return compat.generate_with_schema(["Hi"], model=model, file=None, show_params=False, **kwargs)


def test_list_models_filters_and_keeps_order(api):
    assert [m["slug"] for m in cg.list_models()] == ["m-1", "m-2"]


def test_generate_on_plan(api):
    resp = generate(system_prompt="Be brief.")
    body = api["body"]
    assert resp.text == "Hello"
    assert resp.usage.output_tokens == 15
    assert body["model"] == "m-1"
    assert body["store"] is False and body["stream"] is True
    assert body["instructions"] == "Be brief."
    assert not any(item.get("role") == "system" for item in body["input"])
    assert not {"temperature", "max_output_tokens", "top_p", "metadata"} & set(body)
    assert body["reasoning"] == {"effort": "medium", "summary": "auto"}
    assert api["auth_headers"][-1] == "Bearer AT-SECRET-1"


def test_no_system_prompt_omits_instructions(api):
    generate()
    assert "instructions" not in api["body"]  # not sent as null


def test_empty_model_uses_last_listed(api):
    generate(model="chatgpt:")
    assert api["body"]["model"] == "m-2"


def test_openai_base_url_is_ignored(api, monkeypatch):
    monkeypatch.setenv("OPENAI_BASE_URL", "http://localhost:9999/v1")
    generate()
    assert "input" in api["body"]  # still the Responses API


def test_unsupported_options_are_rejected(api):
    with pytest.raises(ValueError, match="temperature"):
        generate(temperature=0.5)
    with pytest.raises(ValueError, match="base_url"):
        generate(model="chatgpt:m-1@http://x/v1")


def test_401_refreshes_and_retries_once(api, env):
    api["unauthorized"] = True
    resp = generate()
    assert resp.text == "Hello"
    assert env["token_calls"][-1]["grant_type"] == "refresh_token"
    assert api["auth_headers"][-1] == "Bearer AT-SECRET-2"


def test_stream_without_completed_fails(api):
    api["cut"] = True
    with pytest.raises(cg.InferenceError) as e:
        generate()
    assert e.value.code == "interrupted"


def test_response_failed_reports_code(api):
    api["fail"] = True
    with pytest.raises(cg.InferenceError) as e:
        generate()
    assert e.value.code == "subscription_sharing_usage_unavailable"
    assert "Try again later" in str(e.value)


def test_usage_limit_is_not_retried(api):
    api["limit"] = True
    with pytest.raises(cg.InferenceError) as e:
        generate()
    assert e.value.code == "subscription_sharing_usage_limit_exceeded"
    assert "HTTP 429" in str(e.value) and cg.USAGE_URL in str(e.value)


def test_not_signed_in(env):
    with pytest.raises(cg.LoginRequired):
        generate()
