"""Run only between the initial disposable API gate and its backup."""
import asyncio
from io import BytesIO
import os
from unittest.mock import patch

import asyncpg
from fastapi import UploadFile
from sqlalchemy.exc import DBAPIError

from app.core.database import database
from app.modules.file_module.handlers import upload_file
from app.modules.file_module.services import s3_client


async def check():
    assert os.environ['s3_bucket'] == 'rc-fixture'
    monitor = await asyncpg.connect(os.environ['database_url'].replace('+asyncpg', '', 1))
    try:
        assert await monitor.fetchval('select current_database()') == 'fixture'
        await monitor.execute('''create function rc_wait_commit() returns trigger language plpgsql as $$
            begin perform pg_advisory_xact_lock(819731); return null; end; $$;
            create constraint trigger rc_wait after insert on file deferrable initially deferred
            for each row execute function rc_wait_commit();''')
        await monitor.execute('select pg_advisory_lock(819731)')
        dep = database.get_session()
        session = await anext(dep)
        raw = await (await session.connection()).get_raw_connection()
        driver = raw.driver_connection
        pid = driver.get_server_pid()
        blob = b'uncertain-commit-fixture'
        row = await upload_file(session, UploadFile(BytesIO(blob), filename='fixture.bin'), note=None)
        fid, link = row.id, row.link
        count = 'select count(*) from file where id=$1'
        with patch.object(s3_client, 'delete', wraps=s3_client.delete) as delete:
            result = asyncio.create_task(anext(dep, None))
            # Observe the actual COMMIT waiting on our deferred trigger, not a delay.
            while not await monitor.fetchval('select pg_backend_pid()=any(pg_blocking_pids($1))', pid):
                if result.done():
                    await result
                    raise AssertionError('COMMIT did not reach the barrier')
                await asyncio.sleep(.02)
            driver.terminate()  # only this disposable SQLAlchemy client's connection
            try:
                await result
            except DBAPIError:
                pass
            else:
                raise AssertionError('client did not report lost COMMIT')
            assert await monitor.fetchval(count, fid) == 0
            delete.assert_not_called()
            await monitor.execute('select pg_advisory_unlock(819731)')
            # Wait for a POSITIVE observation in the fixture, never for a cleanup decision.
            while not await monitor.fetchval(count, fid):
                await asyncio.sleep(.02)
            assert await monitor.fetchval(count, fid) == 1
            delete.assert_not_called()
            assert await s3_client.read(link) == blob
            print('PASS uncertain COMMIT: client DBAPIError; before rows=0/delete_calls=0; '
                  'after rows=1/delete_calls=0; exact S3 bytes retained')
        # Leave only the original API fixture for the backup/restore check.
        await monitor.execute('drop trigger rc_wait on file; drop function rc_wait_commit()')
        await monitor.execute('delete from file where id=$1', fid)
        await s3_client.delete(link)
    finally:
        await monitor.close()  # releases the barrier on failure as well
        await database.dispose()


async def main():
    async with asyncio.timeout(30):
        await check()


asyncio.run(main())
