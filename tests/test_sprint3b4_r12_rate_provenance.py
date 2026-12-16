"""Sprint 3B.4 correction R12: rate provenance point-in-time and source validation.

``monte_carlo.rate_problem()`` must reject a naive ``publication_ts_utc`` before any comparison
(previously an uncaught ``TypeError``), reject publication after ``as_of_utc`` (equality allowed)
and reject blank / whitespace / sentinel ``source_reference`` values (previously ``VALID``).
Verified through Q-measure ``simulate_gbm()``, historical VaR/ES and Monte Carlo VaR/ES with an
option position.
"""

from collections.abc import Callable
from datetime import timedelta

import pytest

from backend.app.domain.quant import RateProvenance
from backend.app.domain.risk import RiskStatus, VaRESResult
from backend.app.services.quant import risk_metrics as rm
from tests.test_sprint3b4_monte_carlo_risk import (
    AS_OF,
    DAY,
    daily_returns,
    hist,
    option,
    rbi_rate,
    sim_p,
    sim_q,
)

_BASE = rbi_rate(91)


def _with(**update: object) -> RateProvenance:
    return RateProvenance(**{**_BASE.model_dump(), **update})


assert _BASE.publication_ts_utc is not None
_PUB = _BASE.publication_ts_utc

# (case id, rate, expected status, reason fragment or None for a valid result)
CASES: list[tuple[str, RateProvenance, RiskStatus, str | None]] = [
    (
        "naive_publication",
        _with(publication_ts_utc=_PUB.replace(tzinfo=None)),
        RiskStatus.INVALID_INPUT,
        "publication_ts_utc must be timezone-aware",
    ),
    (
        "aware_future_publication",
        _with(publication_ts_utc=AS_OF + timedelta(seconds=1)),
        RiskStatus.INVALID_INPUT,
        "FUTURE_DATED_INPUT: rate published",
    ),
    ("publication_equal_to_as_of", _with(publication_ts_utc=AS_OF), RiskStatus.VALID, None),
    ("historical_publication", _BASE, RiskStatus.VALID, None),
    (
        "empty_source",
        _with(source_reference=""),
        RiskStatus.INVALID_INPUT,
        "rate.source_reference must be a real source reference",
    ),
    (
        "whitespace_source",
        _with(source_reference="   "),
        RiskStatus.INVALID_INPUT,
        "rate.source_reference must be a real source reference",
    ),
    (
        "sentinel_source_unknown",
        _with(source_reference="UNKNOWN"),
        RiskStatus.INVALID_INPUT,
        "rate.source_reference must be a real source reference",
    ),
    (
        "sentinel_source_na",
        _with(source_reference=" n/a "),
        RiskStatus.INVALID_INPUT,
        "rate.source_reference must be a real source reference",
    ),
    (
        "valid_non_sentinel_source",
        _with(source_reference="TEST_ONLY_RBI_PRESS_RELEASE_2026_12_09"),
        RiskStatus.VALID,
        None,
    ),
]
IDS = [c[0] for c in CASES]


def _check(status: RiskStatus, reason: str | None, expected: RiskStatus, frag: str | None) -> None:
    assert status == expected, reason
    if frag is None:
        assert reason is None
    else:
        assert reason is not None and frag in reason


@pytest.mark.parametrize(("case", "rate", "expected", "frag"), CASES, ids=IDS)
def test_r12_q_measure_simulation(
    case: str, rate: RateProvenance, expected: RiskStatus, frag: str | None
) -> None:
    out = sim_q(n_paths=1_000, rate=rate)  # must never raise
    _check(out.summary.status, out.summary.reason, expected, frag)
    assert (out.terminal_levels.size > 0) == (expected == RiskStatus.VALID)


def _historical(rate: RateProvenance) -> VaRESResult:
    return hist(daily_returns(300), [option()], option_rates={"opt1": rate})


def _monte_carlo(rate: RateProvenance) -> VaRESResult:
    return rm.monte_carlo_var_es(
        sim_p(n_paths=2_000),
        positions=[option()],
        as_of_utc=AS_OF,
        confidence=0.95,
        horizon_calendar=DAY,
        option_rates={"opt1": rate},
    )


@pytest.mark.parametrize("run", [_historical, _monte_carlo], ids=["historical", "monte_carlo"])
@pytest.mark.parametrize(("case", "rate", "expected", "frag"), CASES, ids=IDS)
def test_r12_var_es_with_option_position(
    run: Callable[[RateProvenance], VaRESResult],
    case: str,
    rate: RateProvenance,
    expected: RiskStatus,
    frag: str | None,
) -> None:
    res = run(rate)  # must never raise
    _check(res.status, res.reason, expected, frag)
    if expected == RiskStatus.VALID:
        assert res.var_loss is not None and res.es_loss is not None
    else:
        assert res.var_loss is None and res.es_loss is None
        assert res.reason is not None and res.reason.startswith("option opt1: ")


def test_r12_valid_outputs_and_hashes_unchanged() -> None:
    """Values and input hashes computed on the pre-R12 code for the same valid inputs."""
    q = sim_q(n_paths=1_000)
    assert q.summary.provenance.inputs_sha256 == (
        "47c97c7c74ef64ace1208d3091b46d637e57854bda7d15601f44a29ab5833bca"
    )
    assert q.summary.mean_terminal == 24857.102544865968
    h = _historical(_BASE)
    assert h.provenance.inputs_sha256 == (
        "83586777c400f81b18fc6384a6b94db33cde4d39f9b6c66dc847aa81dd13e6e6"
    )
    assert (h.var_loss, h.es_loss) == (15534.504994721634, 19341.440975810357)
    m = _monte_carlo(_BASE)
    assert m.provenance.inputs_sha256 == (
        "7090dc548071075e2ec09e918cc750f432ed8b1be8b61a4bf983868ea02b678a"
    )
    assert (m.var_loss, m.es_loss) == (16495.34534309325, 21442.031779712364)
