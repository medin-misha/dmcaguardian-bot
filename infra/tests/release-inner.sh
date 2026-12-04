#!/bin/bash
set -Eeuo pipefail
: "${RC_SANDBOX:?}" "${RC_ID:?}"
[[ "$PWD" == "$RC_SANDBOX/src/infra" && "$RC_ID" == dmcarc-* && "$DOCKER_HOST" == unix://* ]]
umask 077
export IDENTITY_FILE="$RC_SANDBOX/identity.json" BOOTSTRAP_ENV_FILE="$RC_SANDBOX/bootstrap.env"
select_stack() { export INFRA_PROJECT="$RC_ID-i$1" APPS_PROJECT="$RC_ID-a" APP_NETWORK="$RC_ID-app$1" S3_CLIENT_NETWORK="$RC_ID-s3$1"; }
i() { docker compose -f docker-compose.infra.yml "$@"; }
a() { docker compose -f docker-compose.apps.yml "$@"; }
cleanup() {
  for suffix in 1 2; do select_stack "$suffix"; docker rm -f "$RC_ID-api$suffix" >/dev/null 2>&1 || :; i --profile storage-admin down -v >/dev/null 2>&1 || :; done
  docker image rm "$APPS_PROJECT-backend" "$APPS_PROJECT-bucket-bootstrap" >/dev/null 2>&1 || :
  rm -rf -- "$RC_SANDBOX"
}
trap cleanup EXIT
trap 'echo "release gate failed near line $LINENO" >&2' ERR
select_stack 1
# Only the disposable copy is changed: no egress even from the API/PG bridge.
sed -i '/^    driver: bridge/a\    internal: true' docker-compose.infra.yml
cat >.env <<'EOF'
EDGE_ADMIN_USER=fixture
EDGE_ADMIN_PASSWORD_HASH=synthetic-unused
PUBLIC_HOST=fixture.invalid
POSTGRES_USER=fixture
POSTGRES_DB=fixture
POSTGRES_PASSWORD=rc@fixture
RABBITMQ_DEFAULT_USER=fixture
RABBITMQ_DEFAULT_PASS=synthetic-unused
redis_password=synthetic-unused
user_bot=123:synthetic-no-network
CLIENT_MINIAPP_URL=https://fixture.invalid
GRAFANA_ADMIN_USER=fixture
GRAFANA_ADMIN_PASSWORD=synthetic-unused
admin_username=fixture
admin_password=fixture-admin-pass
jwt_secret_key=synthetic-jwt-unique-signing-not-for-production
service_token=synthetic-service-to-service-not-for-production
s3_bucket=rc-fixture
s3_access_key=fixture-key
s3_secret_key=synthetic-storage-secret-unique
database_url=postgresql+asyncpg://fixture:rc%40fixture@postgres/fixture
rabbitmq_enabled=false
drip_enabled=true
taskiq_enabled=true
EOF
cat >"$BOOTSTRAP_ENV_FILE" <<'EOF'
s3_bucket=rc-fixture
BOOTSTRAP_ACCESS_KEY=bootstrap-fixture
BOOTSTRAP_SECRET_KEY=bootstrap-rc-fixture-secret
EOF
printf '%s\n' rc-fixture fixture-key synthetic-storage-secret-unique bootstrap-fixture bootstrap-rc-fixture-secret | python3 create-seaweed-config.py "$IDENTITY_FILE"
i config -q; a config -q
[[ $(a config --services | sort | xargs) == 'admin_miniapp backend client_miniapp' ]]
python3 tests/config_gate.py
./storage.sh build
if i run --rm -T --no-deps seaweedfs true; then echo 'missing identity accepted'; exit 1; fi
./storage.sh install
./storage.sh start
i exec -T -u 1000 seaweedfs sh -ec 'test -r /run/secrets/seaweed-s3.json && test "$(stat -c %u:%a /run/secrets/seaweed-s3.json)" = 1000:400'
./storage.sh bucket
./storage.sh bucket
sed -i 's/^s3_bucket=.*/s3_bucket=foreign-fixture/' "$BOOTSTRAP_ENV_FILE"
if ./storage.sh bucket > "$RC_SANDBOX/denied" 2>&1; then exit 1; fi
grep -q "HTTP 403" "$RC_SANDBOX/denied"
sed -i 's/^s3_bucket=.*/s3_bucket=rc-fixture/' "$BOOTSTRAP_ENV_FILE"
python3 - "$IDENTITY_FILE" <<'PY'
import json,sys
from pathlib import Path
p=Path(sys.argv[1]); v=json.loads(p.read_text()); v['identities']=[x for x in v['identities'] if x['name']=='backend']; p.write_text(json.dumps(v))
PY
./storage.sh install
./storage.sh reload
if ./storage.sh bucket > "$RC_SANDBOX/revoked" 2>&1; then exit 1; fi
grep -q "HTTP 403" "$RC_SANDBOX/revoked"
pgstart() { i up -d --wait postgres; }
pgstart
pgid=$(i ps -q postgres)
./storage.sh preflight
[[ "$pgid" == "$(i ps -q postgres)" ]]
api() {
 a run -d --no-deps --name "$RC_ID-api$1" backend >/dev/null
 local n="$RC_ID-api$1"
 for ((k=0;k<60;k++)); do
   if docker exec "$n" python -c 'import urllib.request;urllib.request.urlopen("http://localhost:8000/api/system/health")' >/dev/null 2>&1; then break; fi
   sleep 1
 done
 [[ $(docker inspect -f '{{len .HostConfig.PortBindings}}' "$n") == 0 ]]
 docker exec -i "$n" python - "$2" < tests/file_api.py
}
# Only the S3 proxy is reachable even by an S3-side client.
docker run --rm --network "$S3_CLIENT_NETWORK" python:3.12-slim-bookworm python -c 'import socket
s=socket.create_connection(("s3-proxy",8333),3); s.close()
try: socket.getaddrinfo("seaweedfs",9333)
except socket.gaierror: pass
else: raise RuntimeError("storage DNS leaked")
for port in (9333,8888,8080,19333,18888,18080):
 s=socket.socket(); s.settimeout(2); assert s.connect_ex(("s3-proxy",port))!=0; s.close()'
api 1 initial
docker exec -i "$RC_ID-api1" python - < tests/uncertain_commit.py
docker rm -f "$RC_ID-api1" >/dev/null
i exec -T postgres pg_dump -U fixture -d fixture -Fc > "$RC_SANDBOX/db.dump"
i stop seaweedfs
oldvol="$INFRA_PROJECT"_seaweed_data
select_stack 2
# Create new compose-owned volumes without starting storage or overwriting source.
i create seaweedfs
newvol="$INFRA_PROJECT"_seaweed_data
docker run --rm --network none -v "$oldvol:/from:ro" -v "$newvol:/to" python:3.12-slim-bookworm cp -a /from/. /to/
./storage.sh install
./storage.sh start
pgstart
i exec -T postgres pg_restore --exit-on-error -U fixture -d fixture < "$RC_SANDBOX/db.dump"
./storage.sh preflight
api 2 restore
printf 'PASS canonical bootstrap twice, revocation, isolation, persistence and cold restore; daemon: '
docker info --format '{{json .SecurityOptions}}'
