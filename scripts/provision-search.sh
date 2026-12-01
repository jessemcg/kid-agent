#!/usr/bin/env bash
# Explicit optional install. Never run by Kid Agent, never read or write API keys.
set -euo pipefail
if [[ $(id -u) == 0 ]]; then echo 'Run as a normal user.' >&2; exit 1; fi
root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd -P)
if ! command -v npm >/dev/null || ! node -e 'if (+process.versions.node.split(".")[0] < 22) process.exit(1)'; then
    echo 'Install Node.js 22+ and npm before provisioning search.' >&2
    exit 1
fi
base=${XDG_DATA_HOME:-$HOME/.local/share}
[[ $base == /* ]] || base=$HOME/.local/share
umask 077
mkdir -p -- "$base/kid-agent-tools"
parent=$base/kid-agent-tools
exec 9>"$parent/.provision.lock"
flock -n 9 || { echo 'Search provisioning is already running.' >&2; exit 1; }
if [[ -e $parent/search || -L $parent/search ]]; then
    echo 'A search adapter is already present. Existing files were not changed.' >&2
    exit 1
fi
stage=$(mktemp -d "$parent/.search-XXXXXXXX")
trap 'rm -rf -- "$stage"' EXIT
cp -- "$root/optional/search/package"{,-lock}.json "$stage/"
cd "$stage"
npm ci --ignore-scripts --audit=false --fund=false
[[ -x node_modules/.bin/pi-web-access-mcp ]]
mv -T --no-clobber -- "$stage" "$parent/search"
[[ ! -d $stage ]] || { echo 'The search destination already exists.' >&2; exit 1; }
echo 'Search adapter installed; account and eligibility settings were not changed.'
