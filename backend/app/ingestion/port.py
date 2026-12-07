"""Vendor-independent MarketDataPort interface (ADR-001)."""

from abc import ABC, abstractmethod
from collections.abc import Sequence

from backend.app.domain.capabilities import DataCapabilityProfile
from backend.app.domain.market_data import (
    BBOQuoteRecord,
    L2DepthSnapshotRecord,
    L3OrderEventRecord,
    OHLCVRecord,
    OptionChainSnapshotRecord,
    TickTradeRecord,
)


class MarketDataPort(ABC):
    """Abstract port decoupling canonical ingestion from any market-data provider or file format."""

    @property
    @abstractmethod
    def provider_name(self) -> str:
        """Return provider identifier (e.g., SYNTHETIC_FIXTURE, LOCAL_FILE_ARCHIVE)."""

    @property
    @abstractmethod
    def is_synthetic(self) -> bool:
        """Return True when the adapter yields synthetic test datasets."""

    @property
    @abstractmethod
    def capability_profile(self) -> DataCapabilityProfile:
        """Return verified DataCapabilityProfile governing supported operations."""

    @abstractmethod
    def load_ohlcv(self) -> Sequence[OHLCVRecord]:
        """Load canonical OHLCV bars."""

    @abstractmethod
    def load_option_chain(self) -> Sequence[OptionChainSnapshotRecord]:
        """Load canonical option-chain snapshots (1m baseline, 5m, or sub-minute)."""

    @abstractmethod
    def load_trades(self) -> Sequence[TickTradeRecord]:
        """Load individual trade prints (must fail closed if trade_data_available is False)."""

    @abstractmethod
    def load_bbo_quotes(self) -> Sequence[BBOQuoteRecord]:
        """Load L1 BBO quotes (must fail closed if bbo_quotes_available is False)."""

    @abstractmethod
    def load_l2_snapshots(self) -> Sequence[L2DepthSnapshotRecord]:
        """Load L2 MBP depth snapshots (must fail closed below L2)."""

    @abstractmethod
    def load_l3_events(self) -> Sequence[L3OrderEventRecord]:
        """Load L3 MBO sequenced order events (must fail closed below L3)."""
