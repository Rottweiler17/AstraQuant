"""Tests for fail-closed capability enforcement and entitlement gating."""

from datetime import date
from uuid import uuid4

import pytest
from fastapi import APIRouter
from fastapi.testclient import TestClient

from backend.app.core.exceptions import CapabilityError
from backend.app.domain import (
    CapabilityTier,
    DataCapabilityProfile,
    EntitlementApprovalStatus,
    EntitlementVerificationStatus,
    FeatureCapability,
    ProviderEntitlement,
)
from backend.app.main import create_app


def _make_profile(**overrides: object) -> DataCapabilityProfile:
    defaults: dict[str, object] = {
        "profile_id": uuid4(),
        "source_id": uuid4(),
        "venue": "NSE",
        "segment": "NFO",
        "capability_tier": CapabilityTier.OHLCV,
        "effective_from": date(2026, 1, 1),
        "entitlement_status": EntitlementVerificationStatus.VERIFIED,
    }
    defaults.update(overrides)
    return DataCapabilityProfile.model_validate(defaults)


def test_ohlcv_allows_coarse_profile_but_fails_closed_on_orderflow() -> None:
    """OHLCV must allow coarse volume profile and fail closed on footprint, CVD, L2, and L3."""
    ohlcv = _make_profile(capability_tier=CapabilityTier.OHLCV)
    ohlcv.require(FeatureCapability.COARSE_VOLUME_PROFILE)

    for forbidden in (
        FeatureCapability.FOOTPRINT,
        FeatureCapability.DELTA_CVD,
        FeatureCapability.TICK_EXACT_VOLUME_PROFILE,
        FeatureCapability.L2_ORDERBOOK_ANALYTICS,
        FeatureCapability.SNAPSHOT_LIQUIDITY_HEATMAP,
        FeatureCapability.L3_QUEUE_ANALYSIS,
    ):
        with pytest.raises(CapabilityError) as exc_info:
            ohlcv.require(forbidden)
        assert exc_info.value.to_payload()["status"] == "UNAVAILABLE"


def test_l1_bbo_only_fails_closed_on_footprint_and_trade_features() -> None:
    """BBO quotes alone do not provide trade volume or a genuine footprint."""
    bbo_only = _make_profile(
        capability_tier=CapabilityTier.L1,
        bbo_quotes_available=True,
        trade_data_available=False,
    )
    assert bbo_only.aggressor_classification_mode == "UNAVAILABLE"
    bbo_only.require(FeatureCapability.SPREAD_QUOTE_MONITORING)

    for trade_feature in (
        FeatureCapability.FOOTPRINT,
        FeatureCapability.DELTA_CVD,
        FeatureCapability.TICK_EXACT_VOLUME_PROFILE,
        FeatureCapability.LARGE_TRADES,
    ):
        with pytest.raises(CapabilityError) as exc_info:
            bbo_only.require(trade_feature)
        assert "BBO quotes" in exc_info.value.message


def test_l1_with_trade_prints_supports_footprint_inferred_and_blocks_l2() -> None:
    """L1 with trade prints supports footprint (INFERRED aggressor) but fails closed on L2/L3."""
    l1_trades = _make_profile(
        capability_tier=CapabilityTier.L1,
        trade_data_available=True,
        bbo_quotes_available=True,
        aggressor_side_available=False,
        historical_trade_available=True,
    )
    assert l1_trades.aggressor_classification_mode == "INFERRED"
    l1_trades.require(FeatureCapability.FOOTPRINT, require_historical=True)
    l1_trades.require(FeatureCapability.DELTA_CVD, require_historical=True)

    with pytest.raises(CapabilityError):
        l1_trades.require(FeatureCapability.SNAPSHOT_LIQUIDITY_HEATMAP)


def test_l2_snapshots_fail_closed_on_l3_queue_and_order_event_replay() -> None:
    """L2 depth snapshots support OBI/snapshot heatmap but must fail closed on L3 capabilities."""
    l2_profile = _make_profile(
        capability_tier=CapabilityTier.L2,
        trade_data_available=True,
        depth_levels=20,
        snapshot_cadence_ms=250,
        historical_depth_available=True,
        historical_trade_available=True,
    )
    l2_profile.require(FeatureCapability.L2_ORDERBOOK_ANALYTICS, require_historical=True)
    l2_profile.require(FeatureCapability.SNAPSHOT_LIQUIDITY_HEATMAP, require_historical=True)

    for l3_only in (
        FeatureCapability.L3_BOOK_RECONSTRUCTION,
        FeatureCapability.L3_QUEUE_ANALYSIS,
        FeatureCapability.L3_ORDER_EVENT_REPLAY,
        FeatureCapability.EVENT_DERIVED_HEATMAP,
    ):
        with pytest.raises(CapabilityError):
            l2_profile.require(l3_only)


def test_sequence_gaps_and_unverified_profiles_fail_closed() -> None:
    """Sequence gaps invalidate L2/L3 book analytics; unverified profiles block everything."""
    gapped_l3 = _make_profile(
        capability_tier=CapabilityTier.L3,
        trade_data_available=True,
        aggressor_side_available=True,
        depth_levels=20,
        order_event_stream_available=True,
        has_sequence_gaps=True,
    )
    with pytest.raises(CapabilityError):
        gapped_l3.require(FeatureCapability.L3_BOOK_RECONSTRUCTION)

    unverified = _make_profile(
        capability_tier=CapabilityTier.L1,
        trade_data_available=True,
        entitlement_status=EntitlementVerificationStatus.PENDING_VERIFICATION,
    )
    with pytest.raises(CapabilityError):
        unverified.require(FeatureCapability.FOOTPRINT)


def test_provider_entitlement_fails_closed_for_simulation_and_redistribution() -> None:
    """Virtual simulation and redistribution must fail closed unless explicitly approved."""
    entitlement = ProviderEntitlement(
        entitlement_id=uuid4(),
        source_id=uuid4(),
        data_product="NSE_HISTORICAL_1M",
        permitted_use="INTERNAL_RESEARCH_ONLY",
        permitted_simulation=False,
        redistribution_allowed=False,
        approval_status=EntitlementApprovalStatus.PENDING_REVIEW,
        effective_from=date(2026, 1, 1),
    )
    with pytest.raises(CapabilityError):
        entitlement.require_simulation_allowed(date(2026, 6, 1))
    with pytest.raises(CapabilityError):
        entitlement.require_redistribution_allowed()


def test_fastapi_capability_error_returns_http_422() -> None:
    """Verify FastAPI converts CapabilityError into structured HTTP 422 UNAVAILABLE."""
    app = create_app()
    test_router = APIRouter()

    @test_router.get("/_test/require-heatmap")
    def _trigger_capability_error() -> dict[str, str]:
        ohlcv = _make_profile(capability_tier=CapabilityTier.OHLCV)
        ohlcv.require(FeatureCapability.SNAPSHOT_LIQUIDITY_HEATMAP)
        return {"status": "ok"}

    app.include_router(test_router)
    client = TestClient(app)
    resp = client.get("/_test/require-heatmap")
    assert resp.status_code == 422
    body = resp.json()
    assert body["error"] == "CAPABILITY_NOT_SUPPORTED_BY_DATA_SOURCE"
    assert body["status"] == "UNAVAILABLE"
    assert body["feature"] == "SNAPSHOT_LIQUIDITY_HEATMAP"
