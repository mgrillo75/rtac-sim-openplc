from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from hatchbo_sim.models import ScenarioOutcome

MECL_FLOOR_PCT = 50.1
MIN_HYSTERESIS_PCT = 15.0


@dataclass(frozen=True)
class GMSSetpoints:
    """Operator-entered GMS setpoints."""

    low_loading_sp_pct: float
    high_loading_sp_pct: float
    margin_limit_timer_min: float
    turbine_online_target: int
    mecl_alert_timer_min: float | None = None


def validate_gms_hmi_setpoints(
    sp: GMSSetpoints, revision: Literal["rev1", "rev2"]
) -> tuple[bool, list[str]]:
    """Validate GMS HMI entries per Rev 1 (no margin/target bounds) vs. Rev 2."""
    errors: list[str] = []

    if not (3.0 <= sp.margin_limit_timer_min <= 60.0):
        errors.append(
            f"Margin Limit Timer ({sp.margin_limit_timer_min} min) outside [3, 60] min."
        )

    if revision == "rev1":
        # Rev 1 defines no min/max or ordering validation for High/Low Reserve Margin or Turbine Online Target.
        if sp.mecl_alert_timer_min is None:
            errors.append("Missing HMI setpoint: MECL user-defined timer does not exist in Figure 3.14 / Section 3.10.5.")
        return len(errors) == 0, errors

    if not (MECL_FLOOR_PCT <= sp.low_loading_sp_pct <= 90.0):
        errors.append(
            f"Low Loading Limit ({sp.low_loading_sp_pct}%) outside [{MECL_FLOOR_PCT}%, 90.0%] (MECL floor)."
        )
    if not (60.0 <= sp.high_loading_sp_pct <= 98.0):
        errors.append(
            f"High Loading Limit ({sp.high_loading_sp_pct}%) outside [60.0%, 98.0%]."
        )
    if sp.low_loading_sp_pct >= sp.high_loading_sp_pct:
        errors.append(
            f"Low Loading Limit ({sp.low_loading_sp_pct}%) must be strictly below High Loading Limit ({sp.high_loading_sp_pct}%)."
        )
    elif (sp.high_loading_sp_pct - sp.low_loading_sp_pct) < MIN_HYSTERESIS_PCT:
        errors.append(
            f"Hysteresis gap ({sp.high_loading_sp_pct - sp.low_loading_sp_pct:.1f}%) below minimum {MIN_HYSTERESIS_PCT:.1f}% anti-cycling band."
        )
    if not (1 <= sp.turbine_online_target <= 13):
        errors.append(
            f"Turbine Online Target ({sp.turbine_online_target}) outside [1, 13] (9 native + 4 EPB)."
        )
    if sp.mecl_alert_timer_min is None or not (3.0 <= sp.mecl_alert_timer_min <= 60.0):
        errors.append("MECL Alert Timer missing or outside [3, 60] min.")

    return len(errors) == 0, errors


def evaluate_gms_spinning_reserve(
    island_load_mw: float,
    online_live_capacity_mw: float,
    low_sp_pct: float,
    high_sp_pct: float,
    formula: Literal["load_over_capacity", "load_over_spinning_reserve"],
) -> dict[str, object]:
    """Evaluate GMS start/stop arming logic under the selected percentage definition."""
    if formula == "load_over_spinning_reserve":
        # Literal Section 3.10.1.1.1 text: ratio of current load demand versus spinning reserve capacity.
        spinning_reserve_mw = online_live_capacity_mw - island_load_mw
        metric_pct = (island_load_mw / spinning_reserve_mw) * 100.0
    else:
        if online_live_capacity_mw <= 0.0:
            return {
                "metric_pct": 0.0,
                "arm_start": False,
                "arm_stop": False,
                "conflict": False,
                "alarm": "NO_ONLINE_GENERATION",
            }
        metric_pct = (island_load_mw / online_live_capacity_mw) * 100.0

    arm_start = metric_pct > high_sp_pct
    arm_stop = metric_pct < low_sp_pct
    return {
        "metric_pct": round(metric_pct, 2),
        "arm_start": arm_start,
        "arm_stop": arm_stop,
        "conflict": arm_start and arm_stop,
        "alarm": None,
    }


def run_finding_2(revision: Literal["rev1", "rev2"]) -> list[ScenarioOutcome]:
    """Run all Finding 2 GMS Spinning Reserve & HMI parameterization scenarios."""
    outcomes: list[ScenarioOutcome] = []
    online_cap_8_units = 8 * 13.19  # 105.52 MW

    # Check 2A: Inverted Figure 3.14 HMI entries (Low=30%, High=10%) at normal 80 MW load and 26 MW low load.
    fig314_sp = GMSSetpoints(
        low_loading_sp_pct=30.0,
        high_loading_sp_pct=10.0,
        margin_limit_timer_min=9.0,
        turbine_online_target=9,
        mecl_alert_timer_min=None if revision == "rev1" else 5.0,
    )
    if revision == "rev1":
        # Rev 1 accepts inverted Low=30% / High=10% without rejecting them, causing false start at 75.8% and dual-arm at 25%.
        at_normal = evaluate_gms_spinning_reserve(80.0, online_cap_8_units, 30.0, 10.0, "load_over_capacity")
        at_low = evaluate_gms_spinning_reserve(26.38, online_cap_8_units, 30.0, 10.0, "load_over_capacity")
        outcomes.append(
            ScenarioOutcome(
                finding_id=2,
                check_name="2A_Inverted_Figure314_Bounds_And_DualArm",
                revision=revision,
                passed=not at_normal["arm_start"] and not at_low["conflict"],
                summary=(
                    f"HMI failed to block Low=30%/High=10%: at 75.8% load arm_start={at_normal['arm_start']} "
                    f"(runaway starts); at 25.0% load arm_start={at_low['arm_start']} AND arm_stop={at_low['arm_stop']}."
                ),
                details={"at_80mw": at_normal, "at_26mw": at_low},
            )
        )
    else:
        accepted_bad, errs_bad = validate_gms_hmi_setpoints(fig314_sp, "rev2")
        valid_sp = GMSSetpoints(
            low_loading_sp_pct=60.0,
            high_loading_sp_pct=95.0,
            margin_limit_timer_min=9.0,
            turbine_online_target=9,
            mecl_alert_timer_min=5.0,
        )
        accepted_good, errs_good = validate_gms_hmi_setpoints(valid_sp, "rev2")
        at_normal = evaluate_gms_spinning_reserve(
            80.0, online_cap_8_units, valid_sp.low_loading_sp_pct, valid_sp.high_loading_sp_pct, "load_over_capacity"
        )
        at_low = evaluate_gms_spinning_reserve(
            26.38, online_cap_8_units, valid_sp.low_loading_sp_pct, valid_sp.high_loading_sp_pct, "load_over_capacity"
        )
        ok = (
            (not accepted_bad)
            and accepted_good
            and (not at_normal["arm_start"])
            and (not at_normal["arm_stop"])
            and (not at_low["conflict"])
            and bool(at_low["arm_stop"])
        )
        outcomes.append(
            ScenarioOutcome(
                finding_id=2,
                check_name="2A_Inverted_Figure314_Bounds_And_DualArm",
                revision=revision,
                passed=ok,
                summary=(
                    f"HMI rejected Low=30%/High=10% ({len(errs_bad)} rules); valid 60%/95% gives idle at 75.8% "
                    f"and clean stop-only at 25.0% (no conflict)."
                ),
                details={"rejected_errors": errs_bad, "valid_errors": errs_good, "at_80mw": at_normal, "at_26mw": at_low},
            )
        )

    # Check 2B: Literal Section 3.10.1.1.1 formula (Load / Spinning Reserve) at 80 MW and 100% load.
    if revision == "rev1":
        res_80 = evaluate_gms_spinning_reserve(
            80.0, online_cap_8_units, 60.0, 95.0, "load_over_spinning_reserve"
        )
        div_zero_hit = False
        try:
            evaluate_gms_spinning_reserve(
                online_cap_8_units, online_cap_8_units, 60.0, 95.0, "load_over_spinning_reserve"
            )
        except ZeroDivisionError:
            div_zero_hit = True
        outcomes.append(
            ScenarioOutcome(
                finding_id=2,
                check_name="2B_Sec310111_LoadOverSpinningReserve_Formula",
                revision=revision,
                passed=not res_80["arm_start"] and not div_zero_hit,
                summary=(
                    f"Literal Load/SpinningReserve = {res_80['metric_pct']}% at 75.8% load (>95% false start); "
                    f"100% load triggers ZeroDivisionError={div_zero_hit}."
                ),
                details={"at_80mw": res_80, "zero_division_at_100pct": div_zero_hit},
            )
        )
    else:
        res_80 = evaluate_gms_spinning_reserve(80.0, online_cap_8_units, 60.0, 95.0, "load_over_capacity")
        res_100 = evaluate_gms_spinning_reserve(
            online_cap_8_units, online_cap_8_units, 60.0, 95.0, "load_over_capacity"
        )
        ok = res_80["metric_pct"] == 75.82 and (not res_80["arm_start"]) and res_100["metric_pct"] == 100.0 and bool(res_100["arm_start"])
        outcomes.append(
            ScenarioOutcome(
                finding_id=2,
                check_name="2B_Sec310111_LoadOverSpinningReserve_Formula",
                revision=revision,
                passed=ok,
                summary=(
                    f"Unified Load/OnlineCapacity = {res_80['metric_pct']}% at 80 MW (idle) and "
                    f"{res_100['metric_pct']}% at 105.52 MW (clean start, no divide-by-zero)."
                ),
                details={"at_80mw": res_80, "at_100pct": res_100},
            )
        )

    # Check 2C: MECL timer availability and Turbine Online Target bounds validation.
    if revision == "rev1":
        ok_mecl, errs = validate_gms_hmi_setpoints(
            GMSSetpoints(60.0, 95.0, 10.0, 99, mecl_alert_timer_min=None), "rev1"
        )
        outcomes.append(
            ScenarioOutcome(
                finding_id=2,
                check_name="2C_MECL_Timer_And_Target_Bounds",
                revision=revision,
                passed=False,
                summary=(
                    f"MECL user-defined timer missing from HMI ({errs}); invalid Turbine Online Target=99 "
                    f"has no defined min/max validation bound."
                ),
                details={"errors": errs},
            )
        )
    else:
        bad_target_ok, bad_target_errs = validate_gms_hmi_setpoints(
            GMSSetpoints(60.0, 95.0, 10.0, 99, mecl_alert_timer_min=10.0), "rev2"
        )
        good_ok, good_errs = validate_gms_hmi_setpoints(
            GMSSetpoints(60.0, 95.0, 10.0, 9, mecl_alert_timer_min=10.0), "rev2"
        )
        outcomes.append(
            ScenarioOutcome(
                finding_id=2,
                check_name="2C_MECL_Timer_And_Target_Bounds",
                revision=revision,
                passed=(not bad_target_ok) and good_ok,
                summary=(
                    f"MECL Alert Timer [3-60 min] added; out-of-range Target=99 rejected ({bad_target_errs}); "
                    f"Target=9 accepted."
                ),
                details={"bad_target_errors": bad_target_errs, "good_errors": good_errs},
            )
        )

    return outcomes
