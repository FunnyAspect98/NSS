#!/bin/bash
# One-time setup on PythonAnywhere. Run it from a Bash console:
#     bash ~/NSS/setup_pythonanywhere.sh
# Safe to run again: it never overwrites data/config.env or data/nss.db.
set -e
cd "$(dirname "$0")"
APP_DIR="$(pwd)"
PY="${PYTHON_VERSION:-3.10}"
VENV="$HOME/.virtualenvs/nss"

echo "== 1/3  Python $PY virtual environment in $VENV"
if [ ! -x "$VENV/bin/python" ]; then
    "python$PY" -m venv "$VENV"
fi
"$VENV/bin/pip" install --quiet --upgrade pip
"$VENV/bin/pip" install --quiet -r requirements.txt

echo "== 2/3  Private settings in data/config.env"
mkdir -p data
chmod 700 data
if [ -f data/config.env ]; then
    echo "   data/config.env already exists - kept as it is."
else
    while true; do
        read -r -s -p "   Choose the password for the first 'admin' login (8+ characters): " PW; echo
        read -r -s -p "   Type it again: " PW2; echo
        if [ "$PW" != "$PW2" ]; then echo "   They don't match, try again."; continue; fi
        if [ ${#PW} -lt 8 ]; then echo "   Too short, try again."; continue; fi
        break
    done
    KEY="$("$VENV/bin/python" -c 'import secrets; print(secrets.token_hex(32))')"
    umask 077
    printf 'NSS_SECRET_KEY=%s\nNSS_ADMIN_PASSWORD=%s\n' "$KEY" "$PW" > data/config.env
    echo "   Saved (only your account can read it)."
fi

echo "== 3/3  Checking the app starts"
"$VENV/bin/python" -c "import sys; sys.path.insert(0, '.'); import app; print('   App OK. Database:', app.DB_PATH)"

if [ -f data/nss.db ] && "$VENV/bin/python" - <<'PY'
import sqlite3; c = sqlite3.connect("data/nss.db")
n = c.execute("SELECT COUNT(*) FROM students").fetchone()[0]
print(f"   Students in the database: {n}")
PY
then :; fi

cat <<EOF

=====================================================================
Setup done. Now, on the Web tab (https://www.pythonanywhere.com/user/$USER/webapps/):

  Source code:        $APP_DIR
  Working directory:  $APP_DIR
  Virtualenv:         $VENV
  Force HTTPS:        Enabled

Then open the "WSGI configuration file" link, delete everything in it,
and paste these 3 lines:

import sys
sys.path.insert(0, "$APP_DIR")
from app import app as application

Save, go back to the Web tab and click the green Reload button.
Your site: https://$USER.pythonanywhere.com   (log in as: admin)
=====================================================================
EOF
