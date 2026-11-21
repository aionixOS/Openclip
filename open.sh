#!/bin/bash
# Sign the browser in to OpenClip: opens the login link, which sets the session cookie and lands on the UI.
cd "$(dirname "$0")/backend" && open "$(.venv/bin/python oc_token.py show-login-url)"
