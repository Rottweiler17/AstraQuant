"""Canonical multi-asset instrument identity and option-chain cadence contracts."""

from datetime import date
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from backend.app.domain.enums import AssetClass


class InstrumentId(BaseModel):
    """Canonical vendor-independent instrument identifier."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    venue: str = Field(min_length=2, max_length=32)
    asset_class: AssetClass
    base_symbol: str = Field(min_length=1, max_length=64)
    expiry_date: date | None = None
    strike_price: Decimal | None = Field(default=None, gt=Decimal("0"))
    option_type: Literal["CE", "PE"] | None = None

    @field_validator("venue", "base_symbol")
    @classmethod
    def normalize_upper(cls, value: str) -> str:
        """Normalize venue and symbol tokens to trimmed uppercase without colons."""
        cleaned = value.strip().upper()
        if not cleaned or ":" in cleaned:
            raise ValueError("venue and base_symbol must be non-empty and cannot contain ':'")
        return cleaned

    @model_validator(mode="after")
    def validate_contract_fields(self) -> "InstrumentId":
        """Enforce asset-class-specific contract fields."""
        if self.asset_class == AssetClass.OPTION:
            if self.expiry_date is None or self.strike_price is None or self.option_type is None:
                raise ValueError(
                    "OPTION instruments require expiry_date, strike_price, and option_type (CE/PE)"
                )
        elif self.asset_class == AssetClass.FUTURE:
            if self.expiry_date is None:
                raise ValueError("FUTURE instruments require expiry_date")
            if self.strike_price is not None or self.option_type is not None:
                raise ValueError("FUTURE instruments cannot set strike_price or option_type")
        else:
            if (
                self.expiry_date is not None
                or self.strike_price is not None
                or self.option_type is not None
            ):
                raise ValueError(
                    f"{self.asset_class.value} instruments cannot set expiry, "
                    "strike, or option_type"
                )
        return self

    @property
    def canonical_symbol(self) -> str:
        """Return canonical colon-delimited instrument identifier."""
        parts = [self.venue, self.asset_class.value, self.base_symbol]
        if self.asset_class == AssetClass.FUTURE and self.expiry_date is not None:
            parts.append(self.expiry_date.isoformat())
        elif (
            self.asset_class == AssetClass.OPTION
            and self.expiry_date is not None
            and self.strike_price is not None
            and self.option_type is not None
        ):
            strike_norm = format(self.strike_price.normalize(), "f")
            if "." in strike_norm:
                strike_norm = strike_norm.rstrip("0").rstrip(".")
            parts.extend([self.expiry_date.isoformat(), strike_norm, self.option_type])
        return ":".join(parts)

    @classmethod
    def from_canonical(cls, raw: str) -> "InstrumentId":
        """Parse a canonical symbol string back into a validated InstrumentId."""
        tokens = raw.strip().split(":")
        if len(tokens) < 3:
            raise ValueError(f"Invalid canonical instrument symbol: '{raw}'")
        venue, asset_raw, base_symbol = tokens[0], tokens[1].upper(), tokens[2]
        asset_class = AssetClass(asset_raw)
        if asset_class == AssetClass.FUTURE:
            if len(tokens) != 4:
                raise ValueError(f"FUTURE symbol must have 4 parts: '{raw}'")
            return cls(
                venue=venue,
                asset_class=asset_class,
                base_symbol=base_symbol,
                expiry_date=date.fromisoformat(tokens[3]),
            )
        if asset_class == AssetClass.OPTION:
            if len(tokens) != 6:
                raise ValueError(f"OPTION symbol must have 6 parts: '{raw}'")
            opt_type = tokens[5].upper()
            if opt_type not in ("CE", "PE"):
                raise ValueError(f"Invalid option type '{tokens[5]}' in '{raw}'")
            return cls(
                venue=venue,
                asset_class=asset_class,
                base_symbol=base_symbol,
                expiry_date=date.fromisoformat(tokens[3]),
                strike_price=Decimal(tokens[4]),
                option_type="CE" if opt_type == "CE" else "PE",
            )
        if len(tokens) != 3:
            raise ValueError(f"{asset_class.value} symbol must have 3 parts: '{raw}'")
        return cls(venue=venue, asset_class=asset_class, base_symbol=base_symbol)


class OptionChainCadence(BaseModel):
    """Configurable option-chain snapshot cadence (1m baseline; 5m & sub-minute supported)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    cadence_sec: int = Field(default=60, gt=0, le=3600)

    @property
    def is_baseline(self) -> bool:
        """Return True if cadence matches the 1-minute (60s) baseline."""
        return self.cadence_sec == 60

    @property
    def storage_target(self) -> Literal["TIMESCALEDB", "PARQUET"]:
        """Route sub-minute snapshots to Parquet and >=1m snapshots to TimescaleDB."""
        return "PARQUET" if self.cadence_sec < 60 else "TIMESCALEDB"
