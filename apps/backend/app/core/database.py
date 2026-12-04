import logging
from collections.abc import AsyncIterator

from asyncpg import exceptions as pg_errors
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import settings


logger = logging.getLogger(__name__)


def _server_rejected_commit(exc: BaseException) -> bool:
    # Only affirmative PostgreSQL ErrorResponses that reject this transaction.
    # In particular, neither a disconnect nor SQLSTATE 40003 is a rollback.
    return isinstance(exc, DBAPIError) and not exc.connection_invalidated and isinstance(
        exc.orig.__cause__,
        (pg_errors.IntegrityConstraintViolationError, pg_errors.RaiseError,
         pg_errors.SerializationError, pg_errors.DeadlockDetectedError),
    )


class Database:
    def __init__(
        self,
        url: str,
        *,
        pool_size: int,
        max_overflow: int,
        pool_timeout: int,
        pool_recycle: int,
    ) -> None:
        self.engine = create_async_engine(
            url=url,
            pool_pre_ping=True,
            pool_size=pool_size,
            max_overflow=max_overflow,
            pool_timeout=pool_timeout,
            pool_recycle=pool_recycle,
        )
        self.sessionmaker = async_sessionmaker(
            self.engine,
            class_=AsyncSession,
            autoflush=False,
            autocommit=False,
            expire_on_commit=False,
        )

    async def get_session(self) -> AsyncIterator[AsyncSession]:
        async with self.sessionmaker() as session:
            committing = False
            try:
                yield session
                await session.flush()
                committing = True
                await session.commit()
            except BaseException as exc:
                uploads = session.info.pop("uploaded_links", [])
                if uploads and committing and not _server_rejected_commit(exc):
                    # A fresh primary read can still miss a COMMIT in flight. Keep
                    # the bytes even if rolling back the local session succeeds.
                    logger.warning("Commit outcome unknown; retain uploads for reconciliation")
                    uploads = []
                await session.rollback()
                if uploads:
                    from app.modules.file_module.services import s3_client

                    for link in uploads:
                        try:
                            await s3_client.delete(link)
                        except Exception:
                            logger.warning("Upload reconciliation required after rollback")
                raise

    async def dispose(self) -> None:
        await self.engine.dispose()


database = Database(
    url=settings.database_url,
    pool_size=settings.database_pool_size,
    max_overflow=settings.database_max_overflow,
    pool_timeout=settings.database_pool_timeout,
    pool_recycle=settings.database_pool_recycle,
)
