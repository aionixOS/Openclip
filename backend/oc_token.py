"""
Manage OpenClip's API tokens. Run from backend/:  .venv/bin/python oc_token.py <command>
    rotate <principal> [--reveal]   new random token for ui | creative-studio | mcp (live at once, no restart);
                                    ui prints its login link, the others print their token only with --reveal
    show-login-url                  the one-time-use-anywhere link that signs the browser in as the ui
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import security  # noqa: E402

BASE = os.getenv("OPENCLIP_PUBLIC_URL", "http://localhost:8000")


def login_url(token: str) -> str:
    return f"{BASE}/auth/login?t={token}"


def main(argv: list[str]) -> int:
    reveal = "--reveal" in argv
    args = [a for a in argv if a != "--reveal"]
    if args[:1] == ["show-login-url"]:
        security.ensure_tokens()
        print(login_url(security.read_tokens()["ui"]))
    elif len(args) == 2 and args[0] == "rotate" and args[1] in security.PRINCIPALS:
        security.ensure_tokens()
        token = security.write_token(args[1])
        if args[1] == "ui":
            print(login_url(token))
        elif reveal:
            print(token)
        else:
            print(f"Rotated {args[1]}. Pass --reveal to print the new token.")
    else:
        print(__doc__)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
