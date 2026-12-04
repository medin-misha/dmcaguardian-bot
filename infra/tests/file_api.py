"""Disposable stack only; invoked inside the isolated test API container."""
import asyncio
import json
import os
import sys
import urllib.error
import urllib.request

import asyncpg
from botocore.exceptions import ClientError
from app.modules.file_module.services import s3_client

assert os.environ['s3_bucket'] == 'rc-fixture'


def http(route, data=None, method=None, **headers):
    req = urllib.request.Request('http://localhost:8000/api/' + route, data=data, method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()


async def main():
    db = await asyncpg.connect(os.environ['database_url'].replace('+asyncpg', '', 1))
    status, response = http('auth/login', json.dumps({'username': 'fixture', 'password': os.environ['admin_password']}).encode(), **{'Content-Type': 'application/json'})
    assert status == 200, status
    auth = {'Authorization': 'Bearer ' + json.loads(response)['access_token']}
    blob = b'rc fixture bytes\x00\xff'

    def upload():
        payload = b'--rc\r\nContent-Disposition: form-data; name="file"; filename="fixture.bin"\r\nContent-Type: application/octet-stream\r\n\r\n' + blob + b'\r\n--rc--\r\n'
        return http('files/', payload, **auth, **{'Content-Type': 'multipart/form-data; boundary=rc'})

    async with s3_client._client() as s3:
        async def keys():
            return {v['Key'] for v in (await s3.list_objects_v2(Bucket='rc-fixture')).get('Contents', [])}
        for name in ('list_objects_v2', 'create_bucket'):
            try:
                await getattr(s3, name)(Bucket='foreign-fixture')
            except ClientError as exc:
                assert exc.response['ResponseMetadata']['HTTPStatusCode'] == 403
            else:
                raise AssertionError('foreign bucket access')

        if 'restore' in sys.argv:
            row = await db.fetchrow('select id, link from file')
            assert row['link'].startswith('http://minio:9000/rc-fixture/')
            assert http('files/' + str(row['id']), **auth) == (200, blob)
            print('PASS restored PG row + legacy read + exact object bytes')
            return
        # A public request uses signed Telegram identity but needs no live bot/broker.
        import hashlib, hmac, time
        from urllib.parse import urlencode
        headers = {"Content-Type":"application/json"}
        register = {"telegram_user":{"telegram_id":777,"username":"fixture"},
                    "profile":{"note":"internal only", "email":"fixture@example.invalid"}}
        status, user = http('telegram/users', json.dumps(register).encode(), **auth, **headers)
        assert status == 201, status
        uid = json.loads(user)['id']
        assert http(f'telegram/users/{uid}', b'{"telegram_id":778}', method='PATCH', **auth, **headers)[0] == 422
        init = {"auth_date":str(int(time.time())),"user":'{"id":777}'}
        check = '\n'.join(f'{k}={v}' for k,v in sorted(init.items())).encode()
        key = hmac.digest(b'WebAppData', os.environ['user_bot'].encode(), hashlib.sha256)
        init['hash'] = hmac.digest(key, check, hashlib.sha256).hex()
        status, receipt = http('requisitions/public', b'{"name":"Fixture","phone":"synthetic"}', **headers,
                               **{'X-Telegram-Init-Data':urlencode(init)})
        assert status == 201 and set(json.loads(receipt)) == {'id','status'}, status
        assert http('requisitions')[0] == 401
        assert await db.fetchval("select count(*) from rmq_outbox_message where status='pending' and event in ('requisition.created','telegram.notification')") == 2
        assert await db.fetchval("select count(*) from rmq_outbox_message where event='telegram.newsletter'") == 0
        print('PASS signed public receipt, immutable identity, broker-independent transactional outbox')
        status, response = upload()
        assert status == 201, status
        row = json.loads(response)
        path = 'files/' + str(row['id'])
        assert http(path, **auth) == (200, blob)
        await db.execute('''create function rc_fail_commit() returns trigger language plpgsql as $$
            begin raise exception 'rc deferred commit failure'; end; $$;
            create constraint trigger rc_fail after insert or delete on file deferrable initially deferred
            for each row execute function rc_fail_commit();''')
        baseline = await keys()
        assert len(baseline) == 1
        assert http(path, method='DELETE', **auth)[0] == 500
        assert http(path, **auth) == (200, blob)
        assert upload()[0] == 500
        assert await keys() == baseline and await db.fetchval('select count(*) from file') == 1
        await db.execute('drop trigger rc_fail on file')
        assert http(path, method='DELETE', **auth)[0] == 200
        for _ in range(20):
            if not await keys(): break
            await asyncio.sleep(.1)
        assert not await keys()
        status, response = upload()
        assert status == 201
        fid = json.loads(response)['id']
        await db.execute("update file set link=replace(link,'s3-proxy:8333','minio:9000') where id=$1", fid)
        assert http('files/' + str(fid), **auth) == (200, blob)
        print('PASS real API authenticated upload/download/delete, rollback on INSERT/DELETE, legacy read, foreign IAM')
    await db.close()

asyncio.run(main())
