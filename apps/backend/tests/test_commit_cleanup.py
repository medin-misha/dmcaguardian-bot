import asyncio
from contextlib import asynccontextmanager
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from asyncpg import exceptions as pg_errors
from sqlalchemy.exc import DBAPIError

from app.core.database import database
from app.modules.file_module.services import s3_client


def db_error(cause, invalidated=False):
    adapted = Exception('driver fixture')
    adapted.__cause__ = cause
    return DBAPIError(None, None, adapted, connection_invalidated=invalidated)


@pytest.mark.parametrize('phase,failure,cleanup', [
    ('handler', ValueError(), True),
    ('flush', ConnectionError(), True),  # COMMIT not yet attempted
    ('commit', db_error(pg_errors.ForeignKeyViolationError()), True),
    ('commit', db_error(pg_errors.SerializationError()), True),
    ('commit', db_error(pg_errors.StatementCompletionUnknownError()), False),
    ('commit', db_error(pg_errors.ForeignKeyViolationError(), invalidated=True), False),
    ('commit', TimeoutError(), False),
    ('commit', asyncio.CancelledError(), False),
    ('commit', RuntimeError(), False),
])
def test_upload_cleanup_depends_on_commit_outcome(phase, failure, cleanup, caplog):
    session = MagicMock()
    session.info = {'uploaded_links': ['private-link-sentinel']}
    session.flush = AsyncMock(side_effect=failure if phase == 'flush' else None)
    session.commit = AsyncMock(side_effect=failure if phase == 'commit' else None)
    session.rollback = AsyncMock()
    cm = MagicMock()
    cm.__aenter__.return_value = session

    async def run():
        async with asynccontextmanager(database.get_session)():
            if phase == 'handler':
                raise failure

    with patch.object(database, 'sessionmaker', return_value=cm) as factory, patch.object(s3_client, 'delete', AsyncMock()) as delete:
        with pytest.raises(type(failure)):
            asyncio.run(run())
    factory.assert_called_once()  # no second connection or negative SELECT inference
    session.rollback.assert_awaited_once()
    if cleanup:
        delete.assert_awaited_once_with('private-link-sentinel')
    else:
        delete.assert_not_awaited()
        assert 'reconciliation' in caplog.text and 'private-link-sentinel' not in caplog.text
