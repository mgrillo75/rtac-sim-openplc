from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class ScenarioOutcome:
    """Result of executing a single baseline verification check."""

    finding_id: int
    check_name: str
    revision: str
    passed: bool
    summary: str
    details: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class GeneratorSpec:
    """Nameplate and capability metadata for a Hatchbo turbine generator."""

    unit_id: str
    model: str
    nominal_mw: float
    mva_rating: float | None
    cap_max_mw: float | None
    cap_min_mvar: float | None
    cap_max_mvar: float | None


SMT130_KATO_CURVE = GeneratorSpec(
    unit_id="SMT-130-TEMPLATE",
    model="SMT-130",
    nominal_mw=13.19,
    mva_rating=20.5788,
    cap_max_mw=16.463,
    cap_min_mvar=-14.2,
    cap_max_mvar=16.5,
)

# Rev 1 FDS Section 3.15.5.1 omits the PGM-130 capability curve and MVA rating.
PGM130_REV1_MISSING = GeneratorSpec(
    unit_id="PGM-130-TEMPLATE",
    model="PGM-130",
    nominal_mw=14.0,
    mva_rating=None,
    cap_max_mw=None,
    cap_min_mvar=None,
    cap_max_mvar=None,
)

# Rev 2 placeholder scaled +10% per FDS Section 1.2 Note (confirm against Solar datasheet before FAT).
PGM130_REV2_DEFINED = GeneratorSpec(
    unit_id="PGM-130-TEMPLATE",
    model="PGM-130",
    nominal_mw=14.0,
    mva_rating=22.637,
    cap_max_mw=18.109,
    cap_min_mvar=-15.6,
    cap_max_mvar=18.15,
)
