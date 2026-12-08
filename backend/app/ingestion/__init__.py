"""Vendor-independent ingestion layer, QA framework, and deterministic synthetic fixtures."""

from backend.app.ingestion.file_adapter import LocalFileMarketDataAdapter
from backend.app.ingestion.fixtures import (
    SyntheticMarketDataAdapter,
    build_synthetic_instruments,
    build_synthetic_l1_bbo_only_fixture,
    build_synthetic_l1_trades_fixture,
    build_synthetic_l2_fixture,
    build_synthetic_l3_fixture,
    build_synthetic_ohlcv_fixture,
)
from backend.app.ingestion.pipeline import (
    BatchIngestResult,
    BatchReconciliationReport,
    IngestionPipeline,
    OrphanedParquetFile,
    detect_orphaned_parquet_batches,
    reconcile_orphaned_parquet_batches,
    record_stream_resynchronization,
    seed_synthetic_workspace,
)
from backend.app.ingestion.port import MarketDataPort
from backend.app.ingestion.qa import (
    DataQualityReport,
    QualityIssueSpec,
    compute_sha256_bytes,
    compute_sha256_file,
    run_bbo_qa,
    run_l2_qa,
    run_l3_qa,
    run_ohlcv_qa,
    run_option_chain_qa,
    run_trade_qa,
)

__all__ = [
    "BatchIngestResult",
    "BatchReconciliationReport",
    "DataQualityReport",
    "IngestionPipeline",
    "LocalFileMarketDataAdapter",
    "MarketDataPort",
    "OrphanedParquetFile",
    "QualityIssueSpec",
    "SyntheticMarketDataAdapter",
    "build_synthetic_instruments",
    "build_synthetic_l1_bbo_only_fixture",
    "build_synthetic_l1_trades_fixture",
    "build_synthetic_l2_fixture",
    "build_synthetic_l3_fixture",
    "build_synthetic_ohlcv_fixture",
    "compute_sha256_bytes",
    "compute_sha256_file",
    "detect_orphaned_parquet_batches",
    "reconcile_orphaned_parquet_batches",
    "record_stream_resynchronization",
    "run_bbo_qa",
    "run_l2_qa",
    "run_l3_qa",
    "run_ohlcv_qa",
    "run_option_chain_qa",
    "run_trade_qa",
    "seed_synthetic_workspace",
]
