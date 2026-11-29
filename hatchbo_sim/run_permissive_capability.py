from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from hatchbo_sim.models import (
    PGM130_REV1_MISSING,
    PGM130_REV2_DEFINED,
    SMT130_KATO_CURVE,
    GeneratorSpec,
    ScenarioOutcome,
)


@dataclass(frozen=True)
class RunPermissiveInputs:
    """Field and controller status inputs feeding Figure 3.15 / Section 3.15.3."""

    gcs_master: bool = True
    gcs_startup_complete: bool = True
    unknown_breaker_status: bool = False
    unknown_system_topology: bool = False
    breaker_52a_closed: bool = True
    generator_alarm_sum: bool = False
    torsional_stress_alarm: bool = False
    fep_a_io_fail: bool = False
    fep_b_io_fail: bool = False
    ied_2411_comm_fail: bool = False
    fep_a_meter_fail: bool = False
    fep_b_meter_fail: bool = False
    meter_ied_comm_fail: bool = False
    governor_in_droop: bool = True
    governor_remote: bool = True
    agc_enabled: bool = True
    agc_following_error: bool = False
    exciter_in_voltage_mode: bool = True
    exciter_remote: bool = True
    vcs_enabled: bool = True
    vcs_following_error: bool = False
    measured_mw: float = 12.0
    measured_hz: float = 60.0
    measured_v_pu: float = 1.00
    measured_mvar: float = 2.0


def evaluate_analog_limits(
    spec: GeneratorSpec,
    measured_mw: float,
    measured_hz: float,
    measured_v_pu: float,
    measured_mvar: float,
    revision: Literal["rev1", "rev2"],
) -> tuple[bool, bool, str]:
    """Return (mw_hz_bad, v_mvar_bad, reason) using Table 3.23 limits & Section 3.15.5.1 MVA rating."""
    if spec.mva_rating is None or spec.mva_rating <= 0.0:
        if revision == "rev1":
            # Missing PGM-130 MVA rating defaults to 0 -> Active Power max = 0 * 1.5 = 0 MW -> permanent Meter Bad!
            mva = 0.0
            mw_bad = not (-2.0 <= measured_mw <= mva * 1.5)
            hz_bad = not (54.0 <= measured_hz <= 66.0)
            v_bad = not (0.85 <= measured_v_pu <= 1.15)
            mvar_bad = True
            return (
                mw_bad or hz_bad,
                v_bad or mvar_bad,
                f"PGM-130 MVA rating missing in §3.15.5.1 (0 MVA -> P_max=0.0 MW, permanent Meter Bad at {measured_mw} MW).",
            )
        raise ValueError(f"Configuration compile error: {spec.model} requires positive MVA rating.")

    p_max = spec.mva_rating * 1.5
    q_max = spec.mva_rating * 1.5
    q_min = -spec.mva_rating * 1.5

    mw_bad = not (-2.0 <= measured_mw <= p_max)
    hz_bad = not (54.0 <= measured_hz <= 66.0)
    v_bad = not (0.85 <= measured_v_pu <= 1.15)
    mvar_bad = not (q_min <= measured_mvar <= q_max)
    return (
        mw_bad or hz_bad,
        v_bad or mvar_bad,
        f"Limits valid: P in [-2.0, {p_max:.2f}] MW, Q in [{q_min:.2f}, {q_max:.2f}] MVAR, V in [0.85, 1.15] pu, F in [54, 66] Hz.",
    )


def evaluate_run_permissive(
    inp: RunPermissiveInputs,
    spec: GeneratorSpec,
    revision: Literal["rev1", "rev2"],
) -> dict[str, object]:
    """Evaluate AGC and VCS Run Permissives per Rev 1 vs. Rev 2."""
    mw_hz_bad, v_mvar_bad, limit_msg = evaluate_analog_limits(
        spec, inp.measured_mw, inp.measured_hz, inp.measured_v_pu, inp.measured_mvar, revision
    )

    if revision == "rev1":
        # Paragraph 3 of FDS p. 70 asserts CommFail on ANY single redundant FEP failure (OR instead of AND).
        comm_fail_io = inp.fep_a_io_fail or inp.fep_b_io_fail or inp.ied_2411_comm_fail
        comm_fail_meter = inp.fep_a_meter_fail or inp.fep_b_meter_fail or inp.meter_ied_comm_fail
        comm_fail = comm_fail_io or comm_fail_meter

        # Figure 3.15 omits 52A=Closed and ALARM_SUM!
        common_ok = (
            inp.gcs_master
            and inp.gcs_startup_complete
            and (not inp.unknown_breaker_status)
            and (not inp.unknown_system_topology)
            and (not comm_fail)
        )
        # Figure 3.15 splits MW/Hz vs V/MVAR, contradicting p. 70 text that drops BOTH on any meter bad.
        agc_ok = (
            common_ok
            and inp.governor_in_droop
            and inp.governor_remote
            and inp.agc_enabled
            and (not mw_hz_bad)
            and (not inp.agc_following_error)
        )
        vcs_ok = (
            common_ok
            and inp.exciter_in_voltage_mode
            and inp.exciter_remote
            and inp.vcs_enabled
            and (not v_mvar_bad)
            and (not inp.vcs_following_error)
        )
        return {
            "agc_in_pms_control": agc_ok,
            "vcs_in_pms_control": vcs_ok,
            "comm_fail": comm_fail,
            "maintenance_alarm": False,
            "limit_msg": limit_msg,
        }

    # Rev 2: true redundant path health (AND of redundant FEP failures) + mandatory 52A & ALARM_SUM interlocks.
    comm_fail_io = (inp.fep_a_io_fail and inp.fep_b_io_fail) or inp.ied_2411_comm_fail
    comm_fail_meter = (inp.fep_a_meter_fail and inp.fep_b_meter_fail) or inp.meter_ied_comm_fail
    comm_fail = comm_fail_io or comm_fail_meter
    degraded_redundancy_alarm = (
        (inp.fep_a_io_fail ^ inp.fep_b_io_fail) or (inp.fep_a_meter_fail ^ inp.fep_b_meter_fail)
    )

    common_ok = (
        inp.gcs_master
        and inp.gcs_startup_complete
        and (not inp.unknown_breaker_status)
        and (not inp.unknown_system_topology)
        and inp.breaker_52a_closed
        and (not inp.generator_alarm_sum)
        and (not inp.torsional_stress_alarm)
        and (not comm_fail)
    )
    # Aligned across Figure 3.15 and Section 3.15.3: MW/Hz bad drops AGC; V/MVAR bad drops VCS
    # (and P out-of-limits also flags VCS capability-curve protection if P is invalid).
    agc_ok = (
        common_ok
        and inp.governor_in_droop
        and inp.governor_remote
        and inp.agc_enabled
        and (not mw_hz_bad)
        and (not inp.agc_following_error)
    )
    vcs_ok = (
        common_ok
        and inp.exciter_in_voltage_mode
        and inp.exciter_remote
        and inp.vcs_enabled
        and (not v_mvar_bad)
        and (not inp.vcs_following_error)
    )
    return {
        "agc_in_pms_control": agc_ok,
        "vcs_in_pms_control": vcs_ok,
        "comm_fail": comm_fail,
        "maintenance_alarm": degraded_redundancy_alarm,
        "limit_msg": limit_msg,
    }


def run_finding_5(revision: Literal["rev1", "rev2"]) -> list[ScenarioOutcome]:
    """Run all Finding 5 Run Permissive & PGM-130 capability parameterization scenarios."""
    outcomes: list[ScenarioOutcome] = []
    pgm_spec = PGM130_REV1_MISSING if revision == "rev1" else PGM130_REV2_DEFINED

    # Check 5A: PGM-130 (CTG-501) parameterization & Table 3.23 analog limit evaluation at 14.0 MW / -3.0 MVAR.
    pgm_res = evaluate_run_permissive(
        RunPermissiveInputs(measured_mw=14.0, measured_mvar=-3.0),
        pgm_spec,
        revision,
    )
    check_5a_ok = bool(pgm_res["agc_in_pms_control"]) and bool(pgm_res["vcs_in_pms_control"])
    outcomes.append(
        ScenarioOutcome(
            finding_id=5,
            check_name="5A_PGM130_Capability_And_Analog_Limits",
            revision=revision,
            passed=check_5a_ok,
            summary=(
                f"CTG-501 (14.0 MW, -3.0 MVAR): AGC={pgm_res['agc_in_pms_control']}, "
                f"VCS={pgm_res['vcs_in_pms_control']} | {pgm_res['limit_msg']}"
            ),
            details=pgm_res,
        )
    )

    # Check 5B: Single redundant FEP failure (FEP 1B down while FEP 1A healthy) must preserve Run Permissive.
    single_fep_res = evaluate_run_permissive(
        RunPermissiveInputs(fep_b_io_fail=True, fep_b_meter_fail=True),
        SMT130_KATO_CURVE,
        revision,
    )
    if revision == "rev1":
        check_5b_ok = bool(single_fep_res["agc_in_pms_control"]) and bool(single_fep_res["vcs_in_pms_control"])
        msg_5b = (
            f"FEP 1B offline (FEP 1A healthy): AGC={single_fep_res['agc_in_pms_control']}, "
            f"VCS={single_fep_res['vcs_in_pms_control']} (p.70 Para 3 OR-gate stripped control!)."
        )
    else:
        # Also verify losing BOTH FEP 1A and FEP 1B DOES drop run permissive.
        dual_fep_res = evaluate_run_permissive(
            RunPermissiveInputs(fep_a_io_fail=True, fep_b_io_fail=True),
            SMT130_KATO_CURVE,
            revision,
        )
        check_5b_ok = (
            bool(single_fep_res["agc_in_pms_control"])
            and bool(single_fep_res["vcs_in_pms_control"])
            and bool(single_fep_res["maintenance_alarm"])
            and (not dual_fep_res["agc_in_pms_control"])
            and (not dual_fep_res["vcs_in_pms_control"])
        )
        msg_5b = (
            f"FEP 1B offline (FEP 1A healthy): AGC/VCS retained with maintenance_alarm=True; "
            f"both FEPs offline: AGC={dual_fep_res['agc_in_pms_control']}, VCS={dual_fep_res['vcs_in_pms_control']}."
        )
    outcomes.append(
        ScenarioOutcome(
            finding_id=5,
            check_name="5B_Single_Redundant_FEP_Failover_Permissive",
            revision=revision,
            passed=check_5b_ok,
            summary=msg_5b,
            details=single_fep_res,
        )
    )

    # Check 5C: Open breaker (52A=False, valid status) & active ALARM_SUM must inhibit AGC/VCS control.
    open_bkr_res = evaluate_run_permissive(
        RunPermissiveInputs(breaker_52a_closed=False, unknown_breaker_status=False, measured_mw=0.0, measured_mvar=0.0),
        SMT130_KATO_CURVE,
        revision,
    )
    alarm_res = evaluate_run_permissive(
        RunPermissiveInputs(generator_alarm_sum=True),
        SMT130_KATO_CURVE,
        revision,
    )
    check_5c_ok = (
        (not open_bkr_res["agc_in_pms_control"])
        and (not open_bkr_res["vcs_in_pms_control"])
        and (not alarm_res["agc_in_pms_control"])
        and (not alarm_res["vcs_in_pms_control"])
    )
    outcomes.append(
        ScenarioOutcome(
            finding_id=5,
            check_name="5C_Open_Breaker_52A_And_ALARM_SUM_Inhibit",
            revision=revision,
            passed=check_5c_ok,
            summary=(
                f"52A=OPEN (valid status): AGC={open_bkr_res['agc_in_pms_control']}, VCS={open_bkr_res['vcs_in_pms_control']} | "
                f"ALARM_SUM=TRUE: AGC={alarm_res['agc_in_pms_control']}, VCS={alarm_res['vcs_in_pms_control']}."
            ),
            details={"open_breaker": open_bkr_res, "alarm_sum": alarm_res},
        )
    )

    # Check 5D: Meter Out-of-Limits scope alignment (MVAR = -40.0 MVAR exceeds SMT-130 -30.87 MVAR limit).
    mvar_bad_res = evaluate_run_permissive(
        RunPermissiveInputs(measured_mw=12.0, measured_hz=60.0, measured_v_pu=1.00, measured_mvar=-40.0),
        SMT130_KATO_CURVE,
        revision,
    )
    if revision == "rev1":
        # FDS p. 70 says drop BOTH AGC & VCS; Figure 3.15 drops VCS only; FDS p. 71 text checks Voltage only (omits MVAR).
        outcomes.append(
            ScenarioOutcome(
                finding_id=5,
                check_name="5D_Meter_Bad_Scope_Alignment",
                revision=revision,
                passed=False,
                summary=(
                    f"MVAR=-40.0 MVAR (outside ±30.87 MVAR): Figure 3.15 gives AGC={mvar_bad_res['agc_in_pms_control']}/"
                    f"VCS={mvar_bad_res['vcs_in_pms_control']}, conflicting with p. 70 text (drop both) and p. 71 text (voltage only)."
                ),
                details=mvar_bad_res,
            )
        )
    else:
        mw_bad_res = evaluate_run_permissive(
            RunPermissiveInputs(measured_mw=35.0, measured_hz=60.0, measured_v_pu=1.00, measured_mvar=2.0),
            SMT130_KATO_CURVE,
            revision,
        )
        ok_5d = (
            bool(mvar_bad_res["agc_in_pms_control"])
            and (not mvar_bad_res["vcs_in_pms_control"])
            and (not mw_bad_res["agc_in_pms_control"])
            and bool(mw_bad_res["vcs_in_pms_control"])
        )
        outcomes.append(
            ScenarioOutcome(
                finding_id=5,
                check_name="5D_Meter_Bad_Scope_Alignment",
                revision=revision,
                passed=ok_5d,
                summary=(
                    f"Unified split scope: MVAR=-40.0 drops VCS only (AGC=True, VCS=False); "
                    f"MW=35.0 drops AGC only (AGC=False, VCS=True)."
                ),
                details={"mvar_bad": mvar_bad_res, "mw_bad": mw_bad_res},
            )
        )

    return outcomes
