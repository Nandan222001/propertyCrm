#!/usr/bin/env bash
# Deploy this project to cPanel shared hosting over SSH.
#
#   ./deploy/cpanel/deploy.sh <command>
#
# Run it on YOUR computer: your SSH key and its passphrase stay there (ssh asks for the passphrase itself, once —
# the connection is reused for every step). Nothing secret is stored in this repo or in deploy.env.
#
# Commands (first time, in this order):  check -> init-env -> backend -> migrate -> admin -> frontend
#   check      test the SSH login (port from deploy.env) and what the server offers
#   init-env   create the backend .env on the server (generates the secrets, asks for the database password)
#   backend    upload the API, install its Python packages in the cPanel virtualenv, restart it
#   migrate    create / update the database tables (alembic upgrade head)
#   admin      create the platform owner (the first sign-in)
#   frontend   build the web app and upload it (plus the .htaccess rules)
#   restart    restart the API without uploading anything
#   all        frontend + backend + migrate + restart   (updates after the first install)
# DRY_RUN=1 prints what would run instead of running it.
set -euo pipefail

HERE=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
ROOT=$(cd "$HERE/../.." && pwd)
CONF=${DEPLOY_ENV:-$HERE/deploy.env}

die() { echo "error: $*" >&2; exit 1; }
say() { printf '\n==> %s\n' "$*"; }

# ---- settings (parsed, never sourced: values like $HOME must stay literal until they reach the server) ----
[ -f "$CONF" ] || die "missing $CONF — copy deploy.env.example to deploy.env and fill it in"
while IFS= read -r line || [ -n "$line" ]; do
  line=${line%%#*}
  [[ $line =~ ^[[:space:]]*([A-Z_]+)=(.*)$ ]] || continue
  key=${BASH_REMATCH[1]}; val=${BASH_REMATCH[2]}
  val=${val%"${val##*[![:space:]]}"}
  val=${val#\"}; val=${val%\"}
  printf -v "$key" '%s' "$val"
done < "$CONF"

: "${SSH_HOST:?set SSH_HOST in deploy.env}" "${SSH_USER:?set SSH_USER in deploy.env}" "${DOMAIN:?set DOMAIN in deploy.env}"
SSH_PORT=${SSH_PORT:-3052}
WEB_ROOT=${WEB_ROOT:-public_html}
APP_DIR=${APP_DIR:-propertycrm_api}
BRAND_NAME=${BRAND_NAME:-Property CRM}
VENV_ACTIVATE=${VENV_ACTIVATE:-}
[[ $SSH_PORT =~ ^[0-9]+$ ]] || die "SSH_PORT must be a number"
for v in WEB_ROOT APP_DIR; do
  [[ ${!v} =~ ^[A-Za-z0-9._/-]+$ && ${!v} != /* && ${!v} != *..* ]] || die "$v must be a relative path inside your home directory"
done
[[ $DOMAIN =~ ^[A-Za-z0-9.-]+$ ]] || die "DOMAIN looks wrong: $DOMAIN"

SSH_OPTS=(-p "$SSH_PORT" -o ControlMaster=auto -o "ControlPath=${TMPDIR:-/tmp}/pcrm-ssh-%C"
          -o ControlPersist=15m -o ServerAliveInterval=30)
if [ -n "${SSH_KEY:-}" ]; then SSH_OPTS+=(-i "${SSH_KEY/#\~/$HOME}"); fi
TARGET="$SSH_USER@$SSH_HOST"

run() { if [ "${DRY_RUN:-}" = 1 ]; then printf '[dry-run]'; printf ' %q' "$@"; echo; else "$@"; fi; }
remote() { local cmd; cmd=$(printf '%q ' "$@"); run ssh "${SSH_OPTS[@]}" "$TARGET" "$cmd"; }
remote_tty() { local cmd; cmd=$(printf '%q ' "$@"); run ssh -t "${SSH_OPTS[@]}" "$TARGET" "$cmd"; }
sync() { run rsync -az --human-readable -e "ssh ${SSH_OPTS[*]}" "$@"; }

# Runs a snippet on the server inside the cPanel Python virtualenv, in the app directory.
in_venv() {
  remote bash -c '
    set -e
    cd "$1"
    v=${2/#\$HOME/$HOME}; v=${v/#\~/$HOME}
    [ -n "$v" ] && [ -f "$v" ] || { echo "VENV_ACTIVATE not found on the server: $2 (create the Python app in cPanel first)" >&2; exit 3; }
    . "$v"
    shift 2
    eval "$1"
  ' _ "$APP_DIR" "$VENV_ACTIVATE" "$1"
}

cmd_check() {
  say "SSH login to $TARGET on port $SSH_PORT (enter your key passphrase if asked)"
  remote bash -c '
    echo "logged in as $(whoami) on $(hostname)"
    for t in python3 rsync; do command -v $t >/dev/null && echo "  have $t" || echo "  MISSING $t"; done
    [ -d "$1" ] && echo "  web root $1: ok" || echo "  web root $1: NOT FOUND"
    [ -d "$2" ] && echo "  app dir $2: exists" || echo "  app dir $2: not yet (created on first backend upload)"
    ls -d "$HOME"/virtualenv/*/*/bin/activate 2>/dev/null | sed "s/^/  python app virtualenv: /" || true
    ls -d "$HOME"/virtualenv 2>/dev/null >/dev/null || echo "  no Python app virtualenv yet: create it in cPanel > Setup Python App"
  ' _ "$WEB_ROOT" "$APP_DIR"
  command -v rsync >/dev/null || echo "  MISSING local rsync (install it before uploading)"
  command -v node >/dev/null || echo "  MISSING local node (needed for the frontend build)"
}

cmd_init_env() {
  say "Creating $APP_DIR/.env on the server"
  if [ "${DRY_RUN:-}" != 1 ] && remote test -f "$APP_DIR/.env" 2>/dev/null; then
    [ "${1:-}" = "--force" ] || die "$APP_DIR/.env already exists on the server (re-run with --force to replace it; secrets would change and sign-ins stop working)"
  fi
  read -r -p "MySQL database name (cPanel prefixes it, e.g. ${SSH_USER}_crm): " DBN
  read -r -p "MySQL user (e.g. ${SSH_USER}_crmuser): " DBU
  read -r -s -p "MySQL user password (not echoed): " DBP; echo
  [ -n "$DBN" ] && [ -n "$DBU" ] && [ -n "$DBP" ] || die "database name, user and password are required"
  case $DBP in *'${'*) die 'the database password must not contain "${" (the .env format would expand it)';; esac
  command -v python3 >/dev/null || die "local python3 is needed to generate the secrets"
  local body
  body=$(DBN="$DBN" DBU="$DBU" DBP="$DBP" BRAND="$BRAND_NAME" DOM="$DOMAIN" python3 -I - "$HERE/env.example" <<'PY'
import base64, os, re, secrets, sys
def q(v):
    return v if re.fullmatch(r"[A-Za-z0-9_./:@+=-]+", v) else '"' + v.replace("\\", "\\\\").replace('"', '\\"') + '"'
fernet = base64.urlsafe_b64encode(os.urandom(32)).decode()
subs = {"__BRAND_NAME__": q(os.environ["BRAND"]), "__DOMAIN__": os.environ["DOM"], "__DB_NAME__": q(os.environ["DBN"]),
        "__DB_USER__": q(os.environ["DBU"]), "__DB_PASSWORD__": q(os.environ["DBP"]),
        "__SECRET_KEY__": secrets.token_urlsafe(48), "__INDEX_PEPPER__": secrets.token_urlsafe(36),
        "__FIELD_ENCRYPTION_KEY__": fernet}
text = open(sys.argv[1]).read()
for k, v in subs.items():
    text = text.replace(k, v)
print(text, end="")
PY
)
  remote mkdir -p "$APP_DIR"
  if [ "${DRY_RUN:-}" = 1 ]; then echo "[dry-run] would write $APP_DIR/.env (mode 600) with generated secrets"; return; fi
  printf '%s\n' "$body" | ssh "${SSH_OPTS[@]}" "$TARGET" "umask 077; cat > $(printf %q "$APP_DIR/.env")"
  echo "written (mode 600). The generated secrets exist only on the server — back them up (see README)."
}

cmd_backend() {
  say "Uploading the API to $APP_DIR"
  remote mkdir -p "$APP_DIR/tmp"
  sync --delete \
    --exclude '.env' --exclude '.env.*' --exclude 'var/' --exclude '.venv/' --exclude 'venv/' --exclude 'tests/' \
    --exclude '__pycache__/' --exclude '*.pyc' --exclude '.pytest_cache/' --exclude 'tmp/' \
    --exclude 'Dockerfile' --exclude '.dockerignore' --exclude 'requirements-dev.txt' \
    --exclude 'passenger_wsgi.py' --exclude 'requirements-cpanel.txt' \
    "$ROOT/backend/" "$TARGET:$APP_DIR/"
  sync "$HERE/passenger_wsgi.py" "$HERE/requirements-cpanel.txt" "$TARGET:$APP_DIR/"
  say "Installing Python packages in the cPanel virtualenv"
  [ -n "$VENV_ACTIVATE" ] || die "set VENV_ACTIVATE in deploy.env (cPanel > Setup Python App shows the command)"
  in_venv 'python -m pip install --upgrade pip >/dev/null && python -m pip install -r requirements-cpanel.txt'
  cmd_restart
}

cmd_migrate() {
  say "Creating / updating the database tables"
  in_venv 'test -f .env || { echo "no .env on the server: run init-env first" >&2; exit 4; }; python -m alembic upgrade head'
}

cmd_admin() {
  say "Create the platform owner (first sign-in)"
  read -r -p "Name: " N; read -r -p "E-mail: " E; read -r -p "Mobile (10 digits): " P
  local v="$VENV_ACTIVATE"
  remote_tty bash -c '
    set -e; cd "$1"; v=${2/#\$HOME/$HOME}; v=${v/#\~/$HOME}; . "$v"
    python -m app.db.create_platform_admin --name "$3" --email "$4" --phone "$5"
  ' _ "$APP_DIR" "$v" "$N" "$E" "$P"
}

cmd_frontend() {
  say "Building the web app"
  ( cd "$ROOT" && run npm ci && run npm run build )
  [ "${DRY_RUN:-}" = 1 ] || [ -f "$ROOT/dist/index.html" ] || die "build did not produce dist/index.html"
  say "Uploading to $WEB_ROOT"
  remote mkdir -p "$WEB_ROOT"
  sync --delete "$ROOT/dist/assets/" "$TARGET:$WEB_ROOT/assets/"
  sync --exclude assets --exclude .htaccess "$ROOT/dist/" "$TARGET:$WEB_ROOT/"
  say "Applying HTTPS + single-page-app rules to $WEB_ROOT/.htaccess"
  if [ "${DRY_RUN:-}" = 1 ]; then echo "[dry-run] would merge htaccess.snippet into $WEB_ROOT/.htaccess"; return; fi
  ssh "${SSH_OPTS[@]}" "$TARGET" "$(printf '%q ' bash -c '
    set -e; f="$1/.htaccess"; touch "$f"
    [ -e "$f.bak-propertycrm" ] || cp "$f" "$f.bak-propertycrm"
    awk "/# >>> propertycrm/{s=1} !s{print} /# <<< propertycrm/{s=0}" "$f" > "$f.new"
    cat >> "$f.new"; mv "$f.new" "$f"
  ' _ "$WEB_ROOT")" < "$HERE/htaccess.snippet"
}

cmd_restart() {
  say "Restarting the API"
  remote bash -c 'mkdir -p "$1/tmp" && touch "$1/tmp/restart.txt"' _ "$APP_DIR"
}

cmd_health() {
  say "Checking https://$DOMAIN"
  run curl -fsS -o /dev/null -w 'site: HTTP %{http_code}\n' "https://$DOMAIN/"
  run curl -fsS "https://$DOMAIN/api/v1/health" && echo
}

case "${1:-}" in
  check) cmd_check ;;
  init-env) shift; cmd_init_env "$@" ;;
  backend) cmd_backend ;;
  migrate) cmd_migrate ;;
  admin) cmd_admin ;;
  frontend) cmd_frontend ;;
  restart) cmd_restart ;;
  health) cmd_health ;;
  all) cmd_frontend; cmd_backend; cmd_migrate; cmd_restart; cmd_health ;;
  *) sed -n '2,19p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'; exit 1 ;;
esac
