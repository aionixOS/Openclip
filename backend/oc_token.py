"""
Manage OpenClip's API tokens. Run from backend/:  .venv/bin/python oc_token.py <command>
    rotate <principal> [--reveal]   new random token for ui | creative-studio | mcp (live at once, no restart).
                                    Rotating ui also ends every browser session. Tokens are printed only with --reveal.
    show-login-url                  mints a one-time login link (valid 5 minutes, usable once) that signs the browser in
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import security  # noqa: E402

BASE = os.getenv("OPENCLIP_PUBLIC_URL", "http://localhost:8000")


def login_url() -> str:
    """The link carries a one-time nonce, never the ui token."""
    return f"{BASE}/auth/login?t={security.mint_nonce()}"


def main(argv: list[str]) -> int:
    reveal = "--reveal" in argv
    args = [a for a in argv if a != "--reveal"]
    if args[:1] == ["show-login-url"]:
        security.ensure_tokens()
        print(login_url())
    elif len(args) == 2 and args[0] == "rotate" and args[1] in security.PRINCIPALS:
        security.ensure_tokens()
        token = security.write_token(args[1])
        if reveal:
            print(token)
        else:
            print(f"Rotated {args[1]}. Pass --reveal to print the new token.")
    else:
        print(__doc__)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
