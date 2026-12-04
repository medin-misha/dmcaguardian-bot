#!/bin/bash
# New, non-routable networks and unique volumes only. Never source a live .env.
set -Eeuo pipefail
root=$(git rev-parse --show-toplevel)
t=$(mktemp -d); chmod 700 "$t"; umask 077
id=dmcarc-$(basename "$t" | tr -cd 'a-z0-9')-$$
mkdir "$t/src"
cd "$root"
git ls-files -co --exclude-standard -z -- apps/backend infra | tar cf - --null -T - | tar xf - -C "$t/src"
cd "$t/src/infra"
# Isolate interpolation from the operator's environment. Keep only local daemon connection.
socket=${DOCKER_HOST:-$(docker context inspect --format '{{.Endpoints.docker.Host}}')}
[[ "$socket" == unix://* ]] || { echo "A local Unix socket is required" >&2; exit 1; }
exec env -i PATH="$PATH" HOME="$HOME" DOCKER_HOST="$socket" RC_SANDBOX="$t" RC_ID="$id" bash "$t/src/infra/tests/release-inner.sh"
