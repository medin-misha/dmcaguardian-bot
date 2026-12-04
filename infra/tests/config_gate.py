"""Only use in the synthetic stack. Do not emit interpolated values."""
import json
import subprocess


def services(kind):
    return json.loads(subprocess.check_output(['docker', 'compose', '-f', f'docker-compose.{kind}.yml', '--profile', '*', 'config', '--format', 'json']))['services']

infra = services('infra')
apps = services('apps')
for name, service in infra.items():
    expected = {'postgres': 'POSTGRES_DB POSTGRES_USER POSTGRES_PASSWORD',
                'rabbitmq': 'RABBITMQ_DEFAULT_USER RABBITMQ_DEFAULT_PASS',
                'grafana': 'GF_SECURITY_ADMIN_USER GF_SECURITY_ADMIN_PASSWORD GF_ANALYTICS_REPORTING_ENABLED GF_SERVER_ROOT_URL',
                'caddy': 'PUBLIC_HOST EDGE_ADMIN_PASSWORD_HASH EDGE_ADMIN_USER'}.get(name, '')
    assert set(service.get('environment', {})) == set(expected.split()), name
assert set(apps['bucket-bootstrap']['environment']) == {'s3_bucket','BOOTSTRAP_ACCESS_KEY','BOOTSTRAP_SECRET_KEY'}
assert set(infra['seaweedfs']['networks']) == {'storage'} and not infra['seaweedfs'].get('ports')
for name, service in apps.items():
    env = service.get('environment', {})
    if name != 'backend':
        assert not {'jwt_secret_key','admin_password','s3_secret_key','s3_access_key'}.intersection(env), name
    if name != 'bucket-bootstrap': assert 'BOOTSTRAP_SECRET_KEY' not in env
    if name != 'backend' and name != 'bucket-bootstrap': assert 's3_clients' not in service['networks']
    if name == 'tg_user_bot': assert 'database_url' not in env and env['drop_pending_updates'] == 'false'
    if 'broadcast_enabled' in env: assert env['broadcast_enabled'] == 'false'
    if 'taskiq_enabled' in env: assert env['taskiq_enabled'] == env['drip_enabled'] == 'false'
    if 'miniapp' in name: assert not env
print('PASS compose profiles, legacy flags, service env and network boundaries')
