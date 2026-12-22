#!/bin/sh
# Callback's MCP server before Callback is installed: lists the same tools, and every tool says how to install.
# As soon as the install is there it hands over to the real server, so the AI tool needs no restart. Started by scripts/cb mcp.
here="$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd -P)"
lists="$here/scripts/mcp"
installer="sh install.sh"
case "$(uname -s)" in MINGW* | MSYS* | CYGWIN*) installer="powershell -ExecutionPolicy Bypass -File install.ps1" ;; esac

python_here() {
  [ -f "$here/.engine/install.json" ] || return 1
  for p in "$here/.engine/venv/bin/python" "$here/.engine/venv/Scripts/python.exe"; do
    if [ -x "$p" ] && "$p" -c '' >/dev/null 2>&1; then PY="$p"; return 0; fi
  done
  return 1
}

# The id and the method at the top level of one JSON message, whatever is nested inside params.
top() {
  printf '%s\n' "$1" | LC_ALL=C awk '{
    n = length($0); depth = 0; key = ""; want = ""; i = 1
    while (i <= n) {
      c = substr($0, i, 1)
      if (c == "\"") {
        j = i + 1
        while (j <= n) { d = substr($0, j, 1); if (d == "\\") { j += 2; continue } if (d == "\"") break; j++ }
        s = substr($0, i, j - i + 1); i = j + 1
        if (depth == 1) { if (want != "") { val[want] = s; want = "" } else key = s }
        continue
      }
      if (c == ":" && depth == 1) { want = key; i++; continue }
      if (c == "{" || c == "[") { depth++; if (depth == 2) want = ""; i++; continue }
      if (c == "}" || c == "]") { depth--; i++; continue }
      if (c == ",") { if (depth == 1) want = ""; i++; continue }
      if (depth == 1 && want != "" && c ~ /[-0-9a-z]/) {
        j = i; while (j <= n && substr($0, j, 1) ~ /[-+.0-9a-zA-Z]/) j++
        val[want] = substr($0, i, j - i); want = ""; i = j; continue
      }
      i++
    }
    print val["\"id\""]; print val["\"method\""]
  }'
}

say() { printf '{"jsonrpc":"2.0","id":%s,"%s":%s}\n' "$id" "$1" "$2"; }

while IFS= read -r line; do
  if python_here; then
    export PYTHONUTF8=1 PLAYWRIGHT_BROWSERS_PATH="$here/.engine/browsers"
    cd "$here" || exit 1
    { printf '%s\n' "$line"; exec cat; } | "$PY" -m callback mcp
    exit $?
  fi
  [ -n "$line" ] || continue
  got="$(top "$line")"
  id="$(printf '%s\n' "$got" | sed -n 1p)"
  method="$(printf '%s\n' "$got" | sed -n 2p)"
  [ -n "$id" ] || continue
  form=old
  case "$line" in *'"io.modelcontextprotocol/protocolVersion"'*) form=new ;; esac
  case "$method" in
    '"initialize"')
      v="$(printf '%s\n' "$line" | sed -n 's/.*"protocolVersion"[ ]*:[ ]*"\(20[0-9][0-9]-[0-9][0-9]-[0-9][0-9]\)".*/\1/p')"
      case "$v" in 2024-11-05 | 2025-03-26 | 2025-06-18) ;; *) v=2025-11-25 ;; esac
      say result "$(sed "s/@VERSION@/$v/" "$lists/initialize.json")" ;;
    '"server/discover"') say result "$(cat "$lists/discover.json")" ;;
    '"tools/list"') say result "$(cat "$lists/tools-$form.json")" ;;
    '"tools/call"') say result "$(sed "s|@INSTALLER@|$installer|" "$lists/call-$form.json")" ;;
    '"ping"') say result '{}' ;;
    *) say error '{"code":-32601,"message":"Method not found"}' ;;
  esac
done
