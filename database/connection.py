import aiosqlite
import logging
from contextlib import asynccontextmanager

from config import DB_PATH, DB_BUSY_TIMEOUT_MS, PROMPT_LOG_RETENTION_DAYS

logger = logging.getLogger(__name__)
_wal_configured_for: str | None = None


@asynccontextmanager
async def get_db():
    global _wal_configured_for
    db = await aiosqlite.connect(DB_PATH, timeout=10)
    if _wal_configured_for != DB_PATH:
        await db.execute('PRAGMA journal_mode=WAL')
        _wal_configured_for = DB_PATH
    await db.execute(f'PRAGMA busy_timeout={int(DB_BUSY_TIMEOUT_MS)}')
    try:
        yield db
    finally:
        await db.close()


async def init_db():
    """Initialize database schema using versioned migrations."""
    global _wal_configured_for
    try:
        async with get_db() as db:
            await db.execute('PRAGMA journal_mode=WAL')
            _wal_configured_for = DB_PATH
            from database.migrations import apply_migrations
            await apply_migrations(db)
            retention_seconds = int(PROMPT_LOG_RETENTION_DAYS) * 86400
            await db.execute(
                "DELETE FROM prompt_logs WHERE created_at < CAST(strftime('%s', 'now') AS REAL) - ?",
                (retention_seconds,),
            )
            await db.commit()
            logger.info('База данных успешно инициализирована')
    except Exception as e:
        logger.exception(f'Ошибка при инициализации базы данных: {e}')
        raise
