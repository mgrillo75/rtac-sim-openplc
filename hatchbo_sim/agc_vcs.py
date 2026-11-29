from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from hatchbo_sim.models import SMT130_KATO_CURVE, ScenarioOutcome

ControlMode = Literal["REGULATE", "MAINTAIN"]
EPSILON = 1e-6


@dataclass
class AGCUnit:
    """AGC parameters for a single generator participating in load sharing."""

    unit_id: str
    mode: ControlMode
    lower_reg_mw: float
    upper_reg_mw: float
    base_sp_mw: float | None
    live_turbine_cap_mw: float
    cap_curve_max_mw: float = SMT130_KATO_CURVE.cap_max_mw or 16.463

    @property
    def effective_max_mw(self) -> float:
        return min(self.upper_reg_mw, self.live_turbine_cap_mw, self.cap_curve_max_mw)

    @property
    def effective_min_mw(self) -> float:
        return max(self.lower_reg_mw, 0.0)


@dataclass
class VCSUnit:
    """VCS reactive-power parameters for a single generator."""

    unit_id: str
    mode: ControlMode
    lower_reg_mvar: float
    upper_reg_mvar: float
    base_sp_mvar: float | None
    cap_min_mvar: float = SMT130_KATO_CURVE.cap_min_mvar or -14.2
    cap_max_mvar: float = SMT130_KATO_CURVE.cap_max_mvar or 16.5

    @property
    def effective_max_mvar(self) -> float:
        return min(self.upper_reg_mvar, self.cap_max_mvar)

    @property
    def effective_min_mvar(self) -> float:
        return max(self.lower_reg_mvar, self.cap_min_mvar)


def validate_hmi_base_setpoint_entry(
    mode: ControlMode,
    proposed_value: float,
    lower_limit: float,
    upper_limit: float,
    revision: Literal["rev1", "rev2"],
) -> tuple[bool, str]:
    """Validate HMI Base Setpoint input per Rev 1 Figures 3.4/3.7 vs. Rev 2."""
    if revision == "rev1" and mode == "REGULATE":
        # Figures 3.4 and 3.7 lock Base Setpoint to "- N/A -" whenever a unit is in REGULATE mode.
        return False, "Blocked: HMI displays '- N/A -' in REGULATE mode (Figures 3.4 / 3.7)."
    if lower_limit > upper_limit:
        return False, f"Rejected: Lower limit ({lower_limit}) exceeds upper limit ({upper_limit})."
    if not (lower_limit <= proposed_value <= upper_limit):
        return (
            False,
            f"Rejected: Base setpoint ({proposed_value}) outside [{lower_limit}, {upper_limit}].",
        )
    return True, "Accepted."


def validate_vcs_hmi_bounds(
    lower_reg_mvar: float,
    base_sp_mvar: float,
    upper_reg_mvar: float,
    cap_min_mvar: float,
    cap_max_mvar: float,
    q_ramp_rate: float,
    revision: Literal["rev1", "rev2"],
) -> tuple[bool, str]:
    """Validate VCS HMI MVAR limits and ramp rate per Rev 1 Section 3.6.1.2/Figure 3.7 vs. Rev 2."""
    if revision == "rev1":
        # Section 3.6.1.2 defines no numeric min/max MVAR bounds, and Figure 3.7 pins every unit to [1.0, 1.0].
        fig37_lower, fig37_upper = 1.0, 1.0
        if lower_reg_mvar < fig37_lower or upper_reg_mvar > fig37_upper or lower_reg_mvar > upper_reg_mvar:
            return (
                False,
                "Blocked: Section 3.6.1.2 lacks numeric MVAR bounds and Figure 3.7 pins all rows to [1.0, 1.0] MVAR.",
            )
        if not (fig37_lower <= base_sp_mvar <= fig37_upper):
            return False, "Rejected: Base MVAR cannot leave zero-width [1.0, 1.0] MVAR band."
        return True, "Accepted within zero-width band."

    if lower_reg_mvar < cap_min_mvar or upper_reg_mvar > cap_max_mvar:
        return (
            False,
            f"Rejected: MVAR limits [{lower_reg_mvar}, {upper_reg_mvar}] exceed capability [{cap_min_mvar}, {cap_max_mvar}].",
        )
    if lower_reg_mvar >= upper_reg_mvar:
        return (
            False,
            f"Rejected: Lower Reg Limit ({lower_reg_mvar}) must be strictly less than Upper Reg Limit ({upper_reg_mvar}).",
        )
    if not (lower_reg_mvar <= base_sp_mvar <= upper_reg_mvar):
        return (
            False,
            f"Rejected: Base Setpoint ({base_sp_mvar}) outside [{lower_reg_mvar}, {upper_reg_mvar}].",
        )
    if not (0.1 <= q_ramp_rate <= 10.0):
        return False, f"Rejected: Q Ramp Rate ({q_ramp_rate}) outside [0.1, 10.0] MVAR/min."
    return True, "Accepted."


def dispatch_agc_rev1(units: list[AGCUnit], system_load_mw: float) -> dict[str, float]:
    """Execute FDS Rev 1 Equations (3.1)-(3.4) literally to reproduce specification defects."""
    reg_units = [u for u in units if u.mode == "REGULATE"]
    if any(u.base_sp_mw is None for u in reg_units):
        raise ValueError("MWBaseSP_GENi is '- N/A -' in REGULATE mode (Figure 3.4 lockout).")

    total_capacity = sum(u.effective_max_mw for u in reg_units)
    sum_base = sum(u.base_sp_mw for u in reg_units if u.base_sp_mw is not None)

    if system_load_mw < sum_base:
        raise NotImplementedError(
            "Section 3.15.6 omits the equal-percent equations when System_Load < sum(MWBaseSP)."
        )

    # Equation (3.1): unguarded division by (Total_Capacity - sum(MWBaseSP)).
    pct_deviation = (system_load_mw - sum_base) / (total_capacity - sum_base)

    deviations = [
        pct_deviation * (u.effective_max_mw - (u.base_sp_mw or 0.0)) for u in reg_units
    ]

    # Equation (3.4) literally hardcodes GEN1 (index 0) on the RHS for every GENi.
    gen1_base = reg_units[0].base_sp_mw or 0.0
    gen1_dev = deviations[0]
    return {u.unit_id: round(gen1_base + gen1_dev, 4) for u in reg_units}


def dispatch_agc_rev2(
    units: list[AGCUnit], system_load_mw: float
) -> tuple[dict[str, float], list[str]]:
    """Execute corrected piecewise equal-percent AGC load sharing with divide-by-zero guards."""
    alarms: list[str] = []
    requests: dict[str, float] = {}

    maintain_units = [u for u in units if u.mode == "MAINTAIN"]
    for u in maintain_units:
        base = u.base_sp_mw if u.base_sp_mw is not None else u.effective_min_mw
        requests[u.unit_id] = round(min(max(base, u.effective_min_mw), u.effective_max_mw), 4)

    reg_units = [u for u in units if u.mode == "REGULATE"]
    if not reg_units:
        return requests, alarms

    remaining_load = system_load_mw - sum(requests.values())
    bases = [
        min(max(u.base_sp_mw if u.base_sp_mw is not None else u.effective_min_mw, u.effective_min_mw), u.effective_max_mw)
        for u in reg_units
    ]
    total_max = sum(u.effective_max_mw for u in reg_units)
    total_min = sum(u.effective_min_mw for u in reg_units)
    sum_base = sum(bases)

    if remaining_load >= sum_base:
        headroom_up = total_max - sum_base
        if headroom_up <= EPSILON:
            alarms.append("AGC_ZERO_UPWARD_HEADROOM_CLAMPED")
            for u in reg_units:
                requests[u.unit_id] = round(u.effective_max_mw, 4)
        else:
            raw_pct = (remaining_load - sum_base) / headroom_up
            if raw_pct > 1.0:
                alarms.append("AGC_MAX_CAPACITY_REACHED")
            pct_up = min(max(raw_pct, 0.0), 1.0)
            for u, base in zip(reg_units, bases):
                dev = pct_up * (u.effective_max_mw - base)
                requests[u.unit_id] = round(base + dev, 4)
    else:
        headroom_down = sum_base - total_min
        if headroom_down <= EPSILON:
            alarms.append("AGC_ZERO_DOWNWARD_HEADROOM_CLAMPED")
            for u in reg_units:
                requests[u.unit_id] = round(u.effective_min_mw, 4)
        else:
            raw_pct = (sum_base - remaining_load) / headroom_down
            if raw_pct > 1.0:
                alarms.append("AGC_MIN_REG_LIMIT_REACHED")
            pct_down = min(max(raw_pct, 0.0), 1.0)
            for u, base in zip(reg_units, bases):
                dev = pct_down * (base - u.effective_min_mw)
                requests[u.unit_id] = round(base - dev, 4)

    return requests, alarms


def dispatch_vcs_rev2(
    units: list[VCSUnit], system_mvar: float
) -> tuple[dict[str, float], list[str]]:
    """Execute symmetric bipolar MVAR equal-percent sharing across leading (-) and lagging (+) bounds."""
    alarms: list[str] = []
    requests: dict[str, float] = {}

    reg_units = [u for u in units if u.mode == "REGULATE"]
    bases = [
        min(max(u.base_sp_mvar if u.base_sp_mvar is not None else 0.0, u.effective_min_mvar), u.effective_max_mvar)
        for u in reg_units
    ]
    total_max = sum(u.effective_max_mvar for u in reg_units)
    total_min = sum(u.effective_min_mvar for u in reg_units)
    sum_base = sum(bases)

    if system_mvar >= sum_base:
        headroom_up = total_max - sum_base
        if headroom_up <= EPSILON:
            alarms.append("VCS_ZERO_OVEREXC_HEADROOM")
            for u in reg_units:
                requests[u.unit_id] = round(u.effective_max_mvar, 4)
        else:
            pct_up = min(max((system_mvar - sum_base) / headroom_up, 0.0), 1.0)
            for u, base in zip(reg_units, bases):
                requests[u.unit_id] = round(base + pct_up * (u.effective_max_mvar - base), 4)
    else:
        headroom_down = sum_base - total_min
        if headroom_down <= EPSILON:
            alarms.append("VCS_ZERO_UNDEREXC_HEADROOM")
            for u in reg_units:
                requests[u.unit_id] = round(u.effective_min_mvar, 4)
        else:
            pct_down = min(max((sum_base - system_mvar) / headroom_down, 0.0), 1.0)
            for u, base in zip(reg_units, bases):
                requests[u.unit_id] = round(base - pct_down * (base - u.effective_min_mvar), 4)

    return requests, alarms


def run_finding_1(revision: Literal["rev1", "rev2"]) -> list[ScenarioOutcome]:
    """Run all Finding 1 baseline scenarios under the requested FDS revision."""
    outcomes: list[ScenarioOutcome] = []

    units_above = [
        AGCUnit("CTG-101", "REGULATE", 0.5, 13.19, 8.0, live_turbine_cap_mw=10.0),
        AGCUnit("CTG-102", "REGULATE", 0.5, 13.19, 8.0, live_turbine_cap_mw=13.0),
    ]

    # Check 1A: Above-base-setpoint load sharing with unequal unit capacities (Eq. 3.4 GEN1 bug).
    target_load = 19.5
    if revision == "rev1":
        reqs = dispatch_agc_rev1(units_above, target_load)
        total_dispatched = round(sum(reqs.values()), 4)
        balanced = abs(total_dispatched - target_load) < 1e-3 and reqs["CTG-102"] == 10.5
        outcomes.append(
            ScenarioOutcome(
                finding_id=1,
                check_name="1A_Eq34_Unequal_Capacity_Dispatch",
                revision=revision,
                passed=balanced,
                summary=(
                    f"Dispatched {reqs} (total {total_dispatched} MW vs {target_load} MW target; "
                    f"shortfall {round(target_load - total_dispatched, 4)} MW due to GEN1 hardcoding)."
                ),
                details={"requests_mw": reqs, "target_mw": target_load, "total_mw": total_dispatched},
            )
        )
    else:
        reqs, alarms = dispatch_agc_rev2(units_above, target_load)
        total_dispatched = round(sum(reqs.values()), 4)
        balanced = abs(total_dispatched - target_load) < 1e-3 and reqs["CTG-101"] == 9.0 and reqs["CTG-102"] == 10.5
        outcomes.append(
            ScenarioOutcome(
                finding_id=1,
                check_name="1A_Eq34_Unequal_Capacity_Dispatch",
                revision=revision,
                passed=balanced,
                summary=f"Dispatched {reqs} (total {total_dispatched} MW == {target_load} MW target; alarms={alarms}).",
                details={"requests_mw": reqs, "target_mw": target_load, "total_mw": total_dispatched},
            )
        )

    # Check 1B: Below-base-setpoint load sharing (14.0 MW < 16.0 MW base sum).
    below_load = 14.0
    if revision == "rev1":
        try:
            reqs = dispatch_agc_rev1(units_above, below_load)
            outcomes.append(
                ScenarioOutcome(1, "1B_Below_Base_Setpoint_Dispatch", revision, True, f"Dispatched {reqs}")
            )
        except NotImplementedError as exc:
            outcomes.append(
                ScenarioOutcome(1, "1B_Below_Base_Setpoint_Dispatch", revision, False, str(exc))
            )
    else:
        reqs, alarms = dispatch_agc_rev2(units_above, below_load)
        total_dispatched = round(sum(reqs.values()), 4)
        balanced = abs(total_dispatched - below_load) < 1e-3 and all(
            0.5 <= v <= 8.0 for v in reqs.values()
        )
        outcomes.append(
            ScenarioOutcome(
                finding_id=1,
                check_name="1B_Below_Base_Setpoint_Dispatch",
                revision=revision,
                passed=balanced,
                summary=f"Dispatched {reqs} (total {total_dispatched} MW == {below_load} MW target; proportional downward sharing).",
                details={"requests_mw": reqs, "target_mw": below_load},
            )
        )

    # Check 1C: Zero-headroom divide-by-zero singularity (Base Setpoint == Effective Capacity).
    units_zero_hr = [
        AGCUnit("CTG-101", "REGULATE", 0.5, 10.0, 10.0, live_turbine_cap_mw=10.0),
        AGCUnit("CTG-102", "REGULATE", 0.5, 13.0, 13.0, live_turbine_cap_mw=13.0),
    ]
    if revision == "rev1":
        try:
            reqs = dispatch_agc_rev1(units_zero_hr, 23.0)
            outcomes.append(ScenarioOutcome(1, "1C_Zero_Headroom_DivideByZero", revision, True, str(reqs)))
        except ZeroDivisionError as exc:
            outcomes.append(
                ScenarioOutcome(
                    1,
                    "1C_Zero_Headroom_DivideByZero",
                    revision,
                    False,
                    f"ZeroDivisionError in Eq. (3.1) when sum(MWBaseSP) == Total_Capacity: {exc}",
                )
            )
    else:
        reqs, alarms = dispatch_agc_rev2(units_zero_hr, 23.0)
        ok = reqs == {"CTG-101": 10.0, "CTG-102": 13.0} and "AGC_ZERO_UPWARD_HEADROOM_CLAMPED" in alarms
        outcomes.append(
            ScenarioOutcome(
                finding_id=1,
                check_name="1C_Zero_Headroom_DivideByZero",
                revision=revision,
                passed=ok,
                summary=f"Clamped cleanly to {reqs} with alarm {alarms} (no divide-by-zero fault).",
                details={"requests_mw": reqs, "alarms": alarms},
            )
        )

    # Check 1D: HMI Base Setpoint entry in REGULATE mode & bipolar VCS MVAR bounds/dispatch.
    base_ok, base_msg = validate_hmi_base_setpoint_entry("REGULATE", 8.0, 0.5, 13.19, revision)
    vcs_ok, vcs_msg = validate_vcs_hmi_bounds(
        lower_reg_mvar=-10.0,
        base_sp_mvar=0.0,
        upper_reg_mvar=12.0,
        cap_min_mvar=-14.2,
        cap_max_mvar=16.5,
        q_ramp_rate=2.0,
        revision=revision,
    )
    if revision == "rev1":
        outcomes.append(
            ScenarioOutcome(
                finding_id=1,
                check_name="1D_HMI_Regulate_BaseSP_And_VCS_Bounds",
                revision=revision,
                passed=base_ok and vcs_ok,
                summary=f"BaseSP entry: {base_msg} | VCS bounds: {vcs_msg}",
                details={"base_sp_ok": base_ok, "vcs_bounds_ok": vcs_ok},
            )
        )
    else:
        vcs_units = [
            VCSUnit("CTG-101", "REGULATE", -10.0, 12.0, 0.0),
            VCSUnit("CTG-102", "REGULATE", -8.0, 10.0, 0.0),
        ]
        q_reqs, q_alarms = dispatch_vcs_rev2(vcs_units, system_mvar=-9.0)
        q_total = round(sum(q_reqs.values()), 4)
        ok = base_ok and vcs_ok and abs(q_total - (-9.0)) < 1e-3
        outcomes.append(
            ScenarioOutcome(
                finding_id=1,
                check_name="1D_HMI_Regulate_BaseSP_And_VCS_Bounds",
                revision=revision,
                passed=ok,
                summary=(
                    f"BaseSP in REGULATE accepted; VCS bipolar limits [-10, +12] MVAR accepted; "
                    f"leading -9.0 MVAR shared as {q_reqs} (total {q_total} MVAR)."
                ),
                details={"vcs_requests_mvar": q_reqs, "alarms": q_alarms},
            )
        )

    return outcomes
