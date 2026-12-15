"""Sprint 3B point-in-time macro_rates and quant_calculation_runs replay/audit tables.

Revision ID: 20261215_0012
Revises: 20261208_0011
Create Date: 2026-12-15 10:00:00+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "20261215_0012"
down_revision: str | Sequence[str] | None = "20261208_0011"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_JSON = sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), "postgresql")

_VERIFIED_REQUIRES_REF = (
    "verification_status != 'VERIFIED' OR ("
    "source_reference IS NOT NULL "
    "AND LENGTH(TRIM(source_reference)) > 0 "
    "AND UPPER(TRIM(source_reference)) NOT IN ('UNKNOWN', 'N/A', 'NONE'))"
)


def upgrade() -> None:
    """Create macro_rates and quant_calculation_runs (forward-only, additive)."""
    op.create_table(
        "macro_rates",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column(
            "source_id",
            sa.Uuid(),
            sa.ForeignKey("data_sources.source_id"),
            nullable=False,
        ),
        sa.Column("benchmark_id", sa.Text(), nullable=False),
        sa.Column("raw_yield_pct", sa.Numeric(12, 6), nullable=False),
        sa.Column("rate_cc", sa.Numeric(18, 12), nullable=False),
        sa.Column("tenor_days", sa.Integer(), nullable=False),
        sa.Column("observation_date", sa.Date(), nullable=False),
        sa.Column("effective_date", sa.Date(), nullable=False),
        sa.Column("publication_ts_utc", sa.DateTime(timezone=True), nullable=False),
        sa.Column("methodology_version", sa.Text(), nullable=False),
        sa.Column("is_fallback_repeat", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("source_reference", sa.Text(), nullable=False, server_default=""),
        sa.Column("verification_status", sa.Text(), nullable=False, server_default="UNVERIFIED"),
        sa.Column("ingested_at_utc", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "benchmark_id IN ('RBI_TBILL_91D', 'FBIL_ON_MIBOR')",
            name="ck_macro_rates_benchmark_id",
        ),
        sa.CheckConstraint(
            "raw_yield_pct > -5 AND raw_yield_pct < 50", name="ck_macro_rates_yield_range"
        ),
        sa.CheckConstraint("tenor_days > 0", name="ck_macro_rates_tenor_pos"),
        sa.CheckConstraint(
            "effective_date >= observation_date", name="ck_macro_rates_effective_after_obs"
        ),
        sa.CheckConstraint(
            "verification_status IN ('VERIFIED', 'UNVERIFIED')",
            name="ck_macro_rates_verif_status",
        ),
        sa.CheckConstraint(_VERIFIED_REQUIRES_REF, name="ck_macro_rates_verified_ref"),
        sa.UniqueConstraint(
            "benchmark_id",
            "observation_date",
            "methodology_version",
            name="uq_macro_rates_benchmark_obs_method",
        ),
    )
    op.create_index(
        "ix_macro_rates_benchmark_publication",
        "macro_rates",
        ["benchmark_id", "publication_ts_utc"],
    )

    op.create_table(
        "quant_calculation_runs",
        sa.Column("run_id", sa.Uuid(), primary_key=True),
        sa.Column("calculation_kind", sa.Text(), nullable=False),
        sa.Column("calculation_version", sa.Text(), nullable=False),
        sa.Column("inputs_sha256", sa.Text(), nullable=False),
        sa.Column("seed", sa.BigInteger(), nullable=True),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("result_summary", _JSON, nullable=False),
        sa.Column("created_at_utc", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("LENGTH(inputs_sha256) = 64", name="ck_quant_runs_sha256_len"),
        sa.CheckConstraint("LENGTH(TRIM(calculation_kind)) > 0", name="ck_quant_runs_kind"),
        sa.CheckConstraint("LENGTH(TRIM(calculation_version)) > 0", name="ck_quant_runs_version"),
        sa.UniqueConstraint(
            "calculation_kind",
            "calculation_version",
            "inputs_sha256",
            name="uq_quant_runs_replay_key",
        ),
    )


def downgrade() -> None:
    """Drop Sprint 3B tables (no Sprint 1-3A data is touched)."""
    op.drop_table("quant_calculation_runs")
    op.drop_index("ix_macro_rates_benchmark_publication", table_name="macro_rates")
    op.drop_table("macro_rates")
