"""`llm7shi chatgpt`: sign in with ChatGPT to run requests on your ChatGPT plan.

Run with: uv run llm7shi chatgpt {login,logout,status}
"""
from __future__ import annotations

import argparse
import datetime
import sys


def _status(chatgpt, out) -> int:
    """Print the session; non-zero when it is unusable, so scripts can check it.

    With the account and tokens encrypted, the file itself no longer shows who is
    signed in or whether the keyring key still matches. Tokens are never printed.
    """
    auth = chatgpt.AuthManager()
    if not auth.record and not auth.undecryptable:
        print(f"Not signed in ({auth.path} does not exist).", file=out)
        return 1
    print(f"File      : {auth.path}", file=out)
    print(f"Host ID   : {auth.record.get('ext_agent_host_id', '-')}", file=out)
    print(f"Client ID : {auth.record.get('client_id', '-')}", file=out)
    if auth.undecryptable:
        print("Account   : (cannot decrypt: keyring key missing or replaced)", file=out)
        return 1
    print(f"Account   : {auth.secrets.get('email') or auth.secrets.get('subject') or '-'}", file=out)
    if not auth.signed_in:
        print("Session   : signed out", file=out)
        return 1
    expires = datetime.datetime.fromtimestamp(auth.expires_at).strftime("%Y-%m-%d %H:%M:%S")
    print(f"Scopes    : {' '.join(auth.secrets.get('scopes', []))}", file=out)
    print(f"Expires   : {expires} (refreshed automatically)", file=out)
    if not auth.plan_enabled:
        print("Plan usage was not granted; run `llm7shi chatgpt login --consent`.", file=out)
        return 1
    return 0


def main(argv: list[str] | None = None, prog: str | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog=prog,
        description="Sign in with ChatGPT so that `chatgpt:<model>` requests run on your "
                    "ChatGPT plan instead of an API key. Tokens are stored encrypted with a "
                    "key kept in the OS keyring.",
    )
    sub = parser.add_subparsers(dest="command", required=True, metavar="<command>")
    p_login = sub.add_parser("login", help="Sign in with ChatGPT (opens a browser)")
    p_login.add_argument("--url", action="store_true",
                         help="print the URL and paste the redirected URL back instead of "
                              "opening a browser (for SSH sessions and VMs)")
    p_login.add_argument("--consent", action="store_true",
                         help="ask for consent again (e.g. to enable plan usage after declining it)")
    sub.add_parser("logout", help="Revoke the session and delete the tokens")
    sub.add_parser("status", help="Show the saved registration and session (never the tokens)")
    args = parser.parse_args(argv)

    try:
        from .. import chatgpt
    except ImportError as e:
        print(f"Error: {e}", file=sys.stderr)
        return 1

    out = sys.stdout
    if args.command in ("login", "logout"):
        # the cached model list belongs to the previous account; it holds no account
        # identifier (those stay encrypted in chatgpt.json), so drop it instead
        from .models import clear_cache
        clear_cache("chatgpt")
    try:
        if args.command == "login":
            auth = chatgpt.login(browser=not args.url, consent=args.consent, out=out)
            print("\nSigned in with ChatGPT.", file=out)
            status = _status(chatgpt, out)
            if auth.plan_enabled:
                print(f"\nYou're using your ChatGPT plan. Manage usage: {chatgpt.USAGE_URL}", file=out)
            return status
        if args.command == "logout":
            confirmed = chatgpt.logout(out=out)
            if confirmed:
                print("Signed out. The session was revoked.", file=out)
            elif confirmed is False:
                print("Signed out locally, but remote revocation was not confirmed.\n"
                      "You can disconnect the app in ChatGPT Settings.", file=out)
            return 0
        return _status(chatgpt, out)
    except chatgpt.ChatGPTError as e:
        print(f"\nError: {e}", file=sys.stderr)
        return 1
    except chatgpt.jwt.PyJWTError as e:
        print(f"\nID token validation failed: {e}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("\nCancelled.", file=sys.stderr)
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
