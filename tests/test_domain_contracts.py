"""Tests for Sprint 1 Pydantic v2 domain contracts."""

from datetime import date
from decimal import Decimal
from uuid import uuid4

import pytest
from pydantic import ValidationError

from backend.app.domain import (
    AssetClass,
    CapabilityTier,
    DataCapabilityProfile,
    EntitlementApprovalStatus,
    EntitlementVerificationStatus,
    InstrumentId,
    OptionChainCadence,
    ProviderEntitlement,
)


def test_instrument_id_canonical_roundtrip() -> None:
    """Verify INDEX, FUTURE, and OPTION canonical formatting and parsing."""
    idx = InstrumentId(venue="nse", asset_class=AssetClass.INDEX, base_symbol="nifty")
    assert idx.canonical_symbol == "NSE:INDEX:NIFTY"
    assert InstrumentId.from_canonical(idx.canonical_symbol) == idx

    fut = InstrumentId(
        venue="NSE",
        asset_class=AssetClass.FUTURE,
        base_symbol="NIFTY",
        expiry_date=date(2026, 12, 31),
    )
    assert fut.canonical_symbol == "NSE:FUTURE:NIFTY:2026-12-31"
    assert InstrumentId.from_canonical(fut.canonical_symbol) == fut

    opt = InstrumentId(
        venue="NSE",
        asset_class=AssetClass.OPTION,
        base_symbol="BANKNIFTY",
        expiry_date=date(2026, 12, 31),
        strike_price=Decimal("52000.00"),
        option_type="CE",
    )
    assert opt.canonical_symbol == "NSE:OPTION:BANKNIFTY:2026-12-31:52000:CE"
    assert InstrumentId.from_canonical(opt.canonical_symbol) == opt

    opt_dec = InstrumentId(
        venue="NSE",
        asset_class=AssetClass.OPTION,
        base_symbol="NIFTY",
        expiry_date=date(2026, 12, 31),
        strike_price=Decimal("24150.50"),
        option_type="PE",
    )
    assert opt_dec.canonical_symbol == "NSE:OPTION:NIFTY:2026-12-31:24150.5:PE"
    assert InstrumentId.from_canonical(opt_dec.canonical_symbol) == opt_dec


def test_instrument_id_rejects_invalid_contract_combinations() -> None:
    """Reject missing expiry/strike on derivatives or unexpected expiry on spot indices."""
    with pytest.raises(ValidationError):
        InstrumentId(venue="NSE", asset_class=AssetClass.OPTION, base_symbol="NIFTY")

    with pytest.raises(ValidationError):
        InstrumentId(
            venue="NSE",
            asset_class=AssetClass.FUTURE,
            base_symbol="NIFTY",
            expiry_date=date(2026, 12, 31),
            strike_price=Decimal("24000"),
        )

    with pytest.raises(ValidationError):
        InstrumentId(
            venue="NSE",
            asset_class=AssetClass.INDEX,
            base_symbol="NIFTY",
            expiry_date=date(2026, 12, 31),
        )


def test_option_chain_cadence_baseline_and_storage_routing() -> None:
    """Verify 1m baseline, 5m, and sub-minute storage routing."""
    baseline = OptionChainCadence()
    assert baseline.cadence_sec == 60
    assert baseline.is_baseline is True
    assert baseline.storage_target == "TIMESCALEDB"

    five_min = OptionChainCadence(cadence_sec=300)
    assert five_min.is_baseline is False
    assert five_min.storage_target == "TIMESCALEDB"

    sub_min = OptionChainCadence(cadence_sec=5)
    assert sub_min.storage_target == "PARQUET"


def test_capability_profile_rejects_contradictory_declarations() -> None:
    """Prevent inconsistent tier declarations such as OHLCV claiming depth or L2 claiming L3."""
    base_kwargs = {
        "profile_id": uuid4(),
        "source_id": uuid4(),
        "venue": "NSE",
        "segment": "NFO",
        "effective_from": date(2026, 1, 1),
    }

    with pytest.raises(ValidationError):
        DataCapabilityProfile(
            **base_kwargs,
            capability_tier=CapabilityTier.OHLCV,
            trade_data_available=True,
        )

    with pytest.raises(ValidationError):
        DataCapabilityProfile(
            **base_kwargs,
            capability_tier=CapabilityTier.L1,
            bbo_quotes_available=True,
            depth_levels=5,
        )

    with pytest.raises(ValidationError):
        DataCapabilityProfile(
            **base_kwargs,
            capability_tier=CapabilityTier.L2,
            depth_levels=20,
            order_event_stream_available=True,
        )

    with pytest.raises(ValidationError):
        DataCapabilityProfile(
            **base_kwargs,
            capability_tier=CapabilityTier.L3,
            order_event_stream_available=False,
        )


def test_provider_entitlement_date_validation() -> None:
    """Ensure entitlement rejects inverted date ranges."""
    with pytest.raises(ValidationError):
        ProviderEntitlement(
            entitlement_id=uuid4(),
            source_id=uuid4(),
            data_product="NSE_NFO_1M",
            permitted_use="INTERNAL_RESEARCH",
            approval_status=EntitlementApprovalStatus.APPROVED,
            effective_from=date(2026, 6, 1),
            effective_to=date(2026, 1, 1),
        )


def test_capability_profile_verified_aggressor_mode() -> None:
    """Confirm aggressor mode is INFERRED when trade prints exist without native side."""
    profile = DataCapabilityProfile(
        profile_id=uuid4(),
        source_id=uuid4(),
        venue="NSE",
        segment="NFO",
        capability_tier=CapabilityTier.L1,
        trade_data_available=True,
        bbo_quotes_available=True,
        aggressor_side_available=False,
        effective_from=date(2026, 1, 1),
        entitlement_status=EntitlementVerificationStatus.VERIFIED,
    )
    assert profile.aggressor_classification_mode == "INFERRED"
