#!/bin/sh
set -eu
ROOT=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
command -v node >/dev/null 2>&1 || { echo 'Node.js 20+ is required; no software installed automatically.' >&2; exit 1; }
exec node "$ROOT/tools/start-dual.mjs"
