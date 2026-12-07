"""CLI helper to seed deterministic synthetic fixtures into PostgreSQL + Parquet."""

import logging

from backend.app.core.config import get_settings
from backend.app.core.logging import configure_logging
from backend.app.db.session import get_session_factory
from backend.app.ingestion.pipeline import seed_synthetic_workspace
from backend.app.storage.parquet_store import ParquetArchiveStore

logger = logging.getLogger(__name__)


def main() -> None:
    """Seed deterministic synthetic datasets into the configured database & Parquet archive."""
    settings = get_settings()
    configure_logging(log_level=settings.log_level, log_format=settings.log_format)
    store = ParquetArchiveStore(settings.parquet_root_dir)
    session_factory = get_session_factory()
    with session_factory() as session:
        results = seed_synthetic_workspace(session=session, parquet_store=store)
        logger.info(
            "Seeded synthetic Sprint 2 workspace",
            extra={
                "batches_created": len(results),
                "parquet_root": str(store.root_dir),
            },
        )


if __name__ == "__main__":
    main()
