#!/bin/sh
# Callback installer for macOS and Linux.
#
#   In this folder:   sh install.sh
#   From nothing:     curl -fsSL https://raw.githubusercontent.com/mdialden/callback/main/install.sh | sh
#
# It needs no administrator password, no git, no Python and no Node. Everything goes into one folder:
#   <callback folder>/.engine    a private Python, the job scraper, and a browser if you have none
#   ~/.local/bin/callback        the "callback" command (a small file that points at that folder)
# Safe to run twice: finished parts are kept, and a stopped install carries on. "callback uninstall" takes it out.
#
# Options: --no-guide (install only, ask nothing), --dir FOLDER (where to put Callback when downloading it)
# Settings for testing: CALLBACK_HOME, CALLBACK_ARCHIVE_URL.
set -u

UV_VERSION="0.13.1"
PY_VERSION="3.12"
REPO="mdialden/callback"

say() { printf '%s\n' "$*"; [ -n "${LOG:-}" ] && printf '%s\n' "$*" >>"$LOG"; return 0; }
note() { [ -n "${LOG:-}" ] && printf '%s %s\n' "$(date '+%Y-%m-%dT%H:%M:%S')" "$*" >>"$LOG"; return 0; }

unlock() { [ -n "${LOCK:-}" ] && rm -f "${LOCK:?}/pid" && rmdir "${LOCK:?}" 2>/dev/null; LOCK=""; return 0; }

fail() {
  say ""
  say "The install stopped: $1"
  if [ -n "${2:-}" ]; then say "What to do: $2"; fi
  say "Nothing is broken. Running the same line again carries on from here."
  [ -n "${LOG:-}" ] && say "Details are in: $LOG"
  unlock
  exit 1
}

# Turn the last lines of the log into one plain reason.
explain() {
  last=$(tail -n 40 "$LOG" 2>/dev/null | tr 'A-Z' 'a-z')
  if printf '%s' "$last" | grep -q 'no space left'; then
    fail "$1 The disk is full." "Free about 2 GB, then run the same line again."
  elif printf '%s' "$last" | grep -qE 'resolve host|dns error|timed? ?out|connection (refused|reset)|network is unreachable|failed to (connect|download|fetch)|unable to resolve'; then
    fail "$1 The internet connection did not hold." "Check your connection (work and school networks sometimes block downloads), then run the same line again."
  elif printf '%s' "$last" | grep -q 'certificate'; then
    fail "$1 This network checks secure downloads in its own way." "Try from home internet or a phone hotspot, then run the same line again."
  elif printf '%s' "$last" | grep -qE 'permission denied|operation not permitted|read-only'; then
    fail "$1 Callback may not write in $ROOT." "Move the Callback folder into your home folder, then run it again there."
  fi
  fail "$1" "Run the same line again. If it stops at the same place, open an issue with the log file below."
}

fetch() { # fetch URL FILE
  note "download $1"
  if command -v curl >/dev/null 2>&1; then
    curl -fsSL --retry 3 --connect-timeout 20 -o "$2" "$1" 2>>"${LOG:-/dev/null}"
  elif command -v wget >/dev/null 2>&1; then
    wget -q -T 30 -t 3 -O "$2" "$1" 2>>"${LOG:-/dev/null}"
  else
    fail "this computer has no download tool (curl or wget)." "Install curl from your software centre, then run this again."
  fi
}

sha256() {
  if command -v sha256sum >/dev/null 2>&1; then sha256sum "$1" | cut -d' ' -f1
  elif command -v shasum >/dev/null 2>&1; then shasum -a 256 "$1" | cut -d' ' -f1
  elif command -v openssl >/dev/null 2>&1; then openssl dgst -sha256 "$1" | sed 's/.* //'
  fi
}

run() { # run a command quietly, into the log, up to three times
  n=1
  while :; do
    note "run ($n): $*"
    "$@" >>"$LOG" 2>&1 </dev/null && return 0
    [ "$n" -ge 3 ] && return 1
    n=$((n + 1))
    export UV_SYSTEM_CERTS=1   # a second try trusts the computer's own certificates (some networks need it)
    sleep 2
  done
}

find_system() {
  os=$(uname -s); arch=$(uname -m)
  case "$os" in
    Darwin)
      [ "$(sysctl -n sysctl.proc_translated 2>/dev/null || echo 0)" = "1" ] && arch=arm64
      case "$arch" in
        arm64) UV_NAME=uv-aarch64-apple-darwin; UV_SHA=cfe454573412ff7380d15fc7dae5997ab53ffce72fce0a78e91ddbc84001acd2 ;;
        x86_64) UV_NAME=uv-x86_64-apple-darwin; UV_SHA=bb7b805bdcf3d0bc8c74ceb94569e6b3e8aa35bd492acdbb9d46bf46d9d4ff6b ;;
        *) fail "this kind of Mac ($arch) is not supported." ;;
      esac ;;
    Linux)
      if ls /lib/ld-musl-* >/dev/null 2>&1 && ! ldd --version 2>&1 | grep -qiE 'glibc|gnu'; then
        fail "this kind of Linux (Alpine) cannot run the job scraper." "Use Ubuntu, Debian, Fedora or a similar system."
      fi
      case "$arch" in
        aarch64 | arm64) UV_NAME=uv-aarch64-unknown-linux-gnu; UV_SHA=9041c73c99fdc5892cf128140beb354eca9231d502068cc36e6cb53a8e59ad14 ;;
        x86_64 | amd64) UV_NAME=uv-x86_64-unknown-linux-gnu; UV_SHA=eadd9d27c134ab5ac1ffd4473b97a741407f3ea238288f03121fc4deddf90220 ;;
        *) fail "this kind of computer ($arch) is not supported." "Use a computer with an Intel, AMD or 64-bit ARM chip." ;;
      esac ;;
    MINGW* | MSYS* | CYGWIN*)
      fail "this is the Mac and Linux installer." "On Windows run: powershell -ExecutionPolicy Bypass -File install.ps1" ;;
    *) fail "$os is not supported." "Use a Mac, Windows or Linux computer." ;;
  esac
}

take_lock() {
  L="$ENGINE/tmp/lock"
  if ! mkdir "$L" 2>/dev/null; then
    other=$(cat "$L/pid" 2>/dev/null || echo "")
    if [ -n "$other" ] && kill -0 "$other" 2>/dev/null; then
      say "Another Callback install is already running here. Give it a minute, then run: callback next"
      exit 1
    fi
    [ -d "$L" ] || fail "Callback may not write in $ROOT." "Move the folder into your home folder and try again."
  fi
  echo $$ >"$L/pid"
  LOCK="$L"
}

get_source() { # download or refresh Callback itself; me/ is never touched
  url="${CALLBACK_ARCHIVE_URL:-https://github.com/$REPO/archive/refs/heads/main.tar.gz}"
  rm -rf "${ENGINE:?}/tmp/src"; mkdir -p "$ENGINE/tmp/src"
  fetch "$url" "$ENGINE/tmp/src.tar.gz" || explain "Callback could not be downloaded."
  tar -xzf "$ENGINE/tmp/src.tar.gz" -C "$ENGINE/tmp/src" --strip-components=1 >>"$LOG" 2>&1 || explain "The download was damaged."
  [ -f "$ENGINE/tmp/src/callback/__init__.py" ] && [ -f "$ENGINE/tmp/src/scripts/cb" ] || fail "the download does not look like Callback."
  [ -e "$ENGINE/tmp/src/me" ] && fail "the download holds a me/ folder, which it never should."
  (cd "$ENGINE/tmp/src" && find . -type f | sed 's|^\./||' | sort) >"$ENGINE/tmp/files.new"
  if [ -f "$ENGINE/source-files.txt" ]; then # drop files that a newer version no longer has
    while IFS= read -r f; do
      case "$f" in "" | /* | *..* | me/* | .engine/*) continue ;; esac
      grep -qxF "$f" "$ENGINE/tmp/files.new" || rm -f "${ROOT:?}/${f:?}"
    done <"$ENGINE/source-files.txt"
  fi
  cp -R "$ENGINE/tmp/src/." "$ROOT/" >>"$LOG" 2>&1 || explain "Callback could not be saved."
  mv "$ENGINE/tmp/files.new" "$ENGINE/source-files.txt"
  rm -rf "${ENGINE:?}/tmp/src"; rm -f "${ENGINE:?}/tmp/src.tar.gz"
}

get_uv() {
  UV="$ENGINE/uv/uv"
  if [ -x "$UV" ] && "$UV" --version 2>/dev/null | grep -q "^uv $UV_VERSION"; then note "uv is there"; return 0; fi
  mkdir -p "$ENGINE/uv"
  fetch "https://github.com/astral-sh/uv/releases/download/$UV_VERSION/$UV_NAME.tar.gz" "$ENGINE/tmp/uv.tar.gz" ||
    explain "The setup tool (uv) could not be downloaded."
  got=$(sha256 "$ENGINE/tmp/uv.tar.gz")
  if [ -z "$got" ]; then fail "this computer has no way to check downloads (sha256sum, shasum or openssl)."; fi
  if [ "$got" != "$UV_SHA" ]; then
    rm -f "${ENGINE:?}/tmp/uv.tar.gz"
    fail "a download did not match its checksum, so it was thrown away." "Run the same line again, from another network if it repeats."
  fi
  tar -xzf "$ENGINE/tmp/uv.tar.gz" -C "$ENGINE/uv" --strip-components=1 >>"$LOG" 2>&1 || explain "The setup tool could not be unpacked."
  rm -f "${ENGINE:?}/tmp/uv.tar.gz"
}

get_python() {
  # never look at the computer's own Python: on a Mac, /usr/bin/python3 opens a developer-tools dialog
  run "$UV" python install --no-progress "$PY_VERSION" || explain "The private Python could not be installed."
  PY="$ENGINE/venv/bin/python"
  made_in=$(cat "$ENGINE/venv/.made-in" 2>/dev/null || echo "")
  if [ "$made_in" != "$ROOT" ] || ! "$PY" -c 'import sys' >/dev/null 2>&1; then
    note "making the private environment (was: ${made_in:-none})"
    run "$UV" venv --clear --python "$PY_VERSION" "$ENGINE/venv" || explain "The private environment could not be made."
    printf '%s' "$ROOT" >"$ENGINE/venv/.made-in"
  fi
}

get_packages() {
  run "$UV" pip sync --no-progress --python "$PY" --require-hashes --only-binary :all: "$ROOT/scripts/requirements.lock" ||
    explain "The job scraper could not be installed."
}

get_browser() {
  if [ -n "$("$PY" -m callback.install browser 2>>"$LOG")" ]; then note "browser is there"; return 0; fi
  say "        No Chrome or Edge here, so a private copy of Chromium is added."
  if [ "$(uname -s)" = Linux ] && [ "$(id -u)" = 0 ] && command -v apt-get >/dev/null 2>&1; then
    "$PY" -m playwright --version >>"$LOG" 2>&1 || { run apt-get update; run apt-get install -y libatomic1; }   # bare servers lack it
  fi
  if ! run "$PY" -m playwright install --no-shell chromium; then
    say "        Note: the browser could not be added. Job search works without it. \"callback repair\" tries again."
    return 0
  fi
  if [ "$(uname -s)" = Linux ] && [ "$(id -u)" = 0 ]; then
    run "$PY" -m playwright install-deps chromium || note "browser system parts not installed"
  fi
  return 0
}

add_command() {
  BIN="$HOME/.local/bin"; SHIM="$BIN/callback"
  mkdir -p "$BIN" 2>>"$LOG" || { say "        Note: $BIN cannot be written. Use scripts/cb instead of callback."; SHIM=""; return 0; }
  if [ -e "$SHIM" ] && ! grep -q 'Callback launcher' "$SHIM" 2>/dev/null; then
    say "        Note: another program is already called \"callback\" ($SHIM). It was left alone. Use scripts/cb instead."
    SHIM=""; return 0
  fi
  quoted=$(printf '%s' "$ROOT" | sed "s/'/'\\\\''/g")
  cat >"$SHIM.new" <<END
#!/bin/sh
# Callback launcher (made by install.sh; "callback uninstall" removes it)
root='$quoted'
if [ ! -f "\$root/scripts/cb" ]; then
  echo "The Callback folder is no longer at \$root."
  echo "Open the folder where it is now and run: sh install.sh"
  exit 1
fi
exec sh "\$root/scripts/cb" "\$@"
END
  chmod +x "$SHIM.new" && mv "$SHIM.new" "$SHIM"
  case ":$PATH:" in *":$BIN:"*) return 0 ;; esac
  line='export PATH="$HOME/.local/bin:$PATH"'
  case "${SHELL:-}" in
    */zsh) PROFILE="${ZDOTDIR:-$HOME}/.zshrc" ;;
    */bash) if [ "$(uname -s)" = Darwin ]; then PROFILE="$HOME/.bash_profile"; else PROFILE="$HOME/.bashrc"; fi ;;
    */fish) PROFILE="$HOME/.config/fish/conf.d/callback.fish"; line='set -gx PATH "$HOME/.local/bin" $PATH'; mkdir -p "$HOME/.config/fish/conf.d" ;;
    *) PROFILE="$HOME/.profile" ;;
  esac
  NEW_WINDOW=1
  if ! grep -q '>>> callback >>>' "$PROFILE" 2>/dev/null; then
    printf '\n# >>> callback >>>\n%s\n# <<< callback <<<\n' "$line" >>"$PROFILE" 2>>"$LOG" || PROFILE=""
    [ -n "$PROFILE" ] && say "        One line was added to $PROFILE, so that new windows know the command."
  fi
}

main() {
  GUIDE=1; LOCK=""; LOG=""; WANT="${CALLBACK_HOME:-}"; NEW_WINDOW=0; PROFILE=""; SHIM=""
  while [ $# -gt 0 ]; do
    case "$1" in
      --no-guide) GUIDE=0 ;;
      --dir) shift; WANT="${1:-}" ;;
      -h | --help) sed -n '2,14p' "$0" 2>/dev/null | sed 's/^# \{0,1\}//'; exit 0 ;;
      *) echo "Unknown option: $1"; exit 2 ;;
    esac
    shift
  done
  [ -n "${HOME:-}" ] || fail "this session has no home folder."
  if [ "$(id -u)" = 0 ] && [ -n "${SUDO_USER:-}" ]; then
    fail "please run this without sudo." "Callback needs no administrator password. Run the same line without \"sudo\"."
  fi
  find_system

  here=""
  case "$0" in *install.sh) here=$(CDPATH= cd -- "$(dirname -- "$0")" 2>/dev/null && pwd -P) || here="" ;; esac
  if [ -n "$here" ] && [ -f "$here/callback/__init__.py" ]; then
    ROOT="$here"; MODE=checkout; FETCH=0
    [ -f "$ROOT/.engine/source-files.txt" ] && MODE=download
  else
    ROOT="${WANT:-$HOME/callback}"; MODE=download; FETCH=1
    mkdir -p "$ROOT" 2>/dev/null || fail "the folder $ROOT could not be made."
    ROOT=$(CDPATH= cd -- "$ROOT" && pwd -P)
    if [ -e "$ROOT/.git" ] && [ -f "$ROOT/callback/__init__.py" ]; then
      MODE=checkout; FETCH=0   # the person's own copy: use it, never write over it
    elif [ ! -d "$ROOT/.engine" ] && [ ! -d "$ROOT/me" ] && [ -n "$(ls -A "$ROOT" 2>/dev/null)" ]; then
      fail "the folder $ROOT already has other files in it." "Pick another place: sh install.sh --dir \"\$HOME/callback-jobs\", or set CALLBACK_HOME to a new folder."
    fi
  fi
  ENGINE="$ROOT/.engine"
  mkdir -p "$ENGINE/tmp" 2>/dev/null || fail "Callback may not write in $ROOT." "Move the folder into your home folder and try again."
  LOG="$ENGINE/install.log"
  printf '\n==== %s install, %s, %s %s\n' "$(date '+%Y-%m-%dT%H:%M:%S')" "$MODE" "$(uname -s)" "$(uname -m)" >>"$LOG"
  take_lock
  trap 'unlock' EXIT
  trap 'echo; echo "Stopped. Run the same line again to carry on."; unlock; exit 130' INT TERM

  free=$(df -Pk "$ROOT" 2>/dev/null | awk 'NR==2 {print $4}')
  case "$free" in
    "" | *[!0-9]*) ;;
    *) [ "$free" -lt 1500000 ] && [ ! -x "$ENGINE/venv/bin/python" ] &&
         fail "there is not enough free space on this disk." "Free about 2 GB, then run it again." ;;
  esac

  export UV_PYTHON_INSTALL_DIR="$ENGINE/python" UV_CACHE_DIR="$ENGINE/cache" UV_PYTHON_PREFERENCE=only-managed
  export UV_NO_CONFIG=1 UV_PYTHON_INSTALL_BIN=0 UV_NO_MODIFY_PATH=1 UV_HTTP_TIMEOUT=120 UV_LINK_MODE=copy
  export PLAYWRIGHT_BROWSERS_PATH="$ENGINE/browsers" PYTHONUTF8=1
  unset PYTHONHOME PYTHONPATH VIRTUAL_ENV CONDA_PREFIX 2>/dev/null || true

  say "Installing Callback in $ROOT"
  say "This takes one to three minutes. No administrator password is needed."
  say ""
  if [ "$FETCH" = 1 ]; then say "1 of 5  Getting Callback"; get_source; else say "1 of 5  Callback is already here"; fi
  cd "$ROOT" || fail "the folder $ROOT cannot be opened."
  say "2 of 5  Getting a private copy of Python"
  get_uv; get_python
  say "3 of 5  Getting the job scraper"
  get_packages
  say "4 of 5  Checking for a browser"
  get_browser
  say "5 of 5  Adding the callback command and your private folder"
  add_command
  run "$PY" -m callback.install record --mode "$MODE" --shim "$SHIM" --profile "$PROFILE" || explain "The install could not be finished."
  unlock
  say ""
  if ! "$PY" -m callback.install verify 2>>"$LOG"; then
    fail "one part did not pass its check (see above)." "Run: $ROOT/scripts/cb repair"
  fi
  rm -rf "${ENGINE:?}/cache"   # about 250 MB of downloads that are no longer needed
  note "install finished"
  CB="$ROOT/scripts/cb"
  case "$CB" in *" "*) CB="\"$CB\"" ;; esac
  if [ "$NEW_WINDOW" = 1 ]; then
    say "In a new terminal window you can type: callback"
    say "In this one, use: $CB"
  fi
  if [ "$GUIDE" = 1 ] && [ -z "${CI:-}" ] && [ -t 1 ] && (: </dev/tty) 2>/dev/null; then
    say ""
    exec "$PY" -m callback next --guide </dev/tty
  fi
  say ""
  if [ "$NEW_WINDOW" = 1 ]; then say "Next: $CB next"; else say "Next: callback next"; fi
}

main "$@"
