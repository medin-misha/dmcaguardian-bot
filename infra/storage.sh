#!/bin/sh
# Run from infra/ after selecting the existing operator Docker context/project.
set -eu
i() { docker compose -f docker-compose.infra.yml "$@"; }
a() { docker compose -f docker-compose.apps.yml "$@"; }
case "$1" in
  install) i run --rm -T --no-deps identity-install < "$IDENTITY_FILE" ;;
  start) i up -d --wait seaweedfs s3-proxy ;;
  build) a build backend bucket-bootstrap ;;
  bucket) test -r "$BOOTSTRAP_ENV_FILE"; a run --rm -T --no-deps bucket-bootstrap < seaweed-bucket.py ;;
  reload) i up -d --no-deps --wait --force-recreate seaweedfs ;;
  preflight) a run --rm -T --no-deps --entrypoint python backend /app/scripts/wait_for_s3.py ;;
  *) echo 'usage: storage.sh install|start|build|bucket|reload|preflight' >&2; exit 2 ;;
esac
