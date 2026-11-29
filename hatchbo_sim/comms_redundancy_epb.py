from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

from hatchbo_sim.models import ScenarioOutcome

# Table 2.6 Rev 1 explicitly specifies only 9 of the 16 binary combinations.
REV1_TABLE_2_6: dict[tuple[bool, bool, bool, bool], str] = {
    (True, True, False, False): "NA",
    (True, True, False, True): "PMS_B",
    (True, True, True, False): "PMS_A",
    (True, True, True, True): "PMS_A",
    (True, False, False, False): "NA",
    (True, False, True, False): "PMS_A",
    (False, True, False, False): "NA",
    (False, True, False, True): "PMS_B",
    (False, False, False, False): "NA",
}


def validate_figure24_dataflow(revision: Literal["rev1", "rev2"]) -> tuple[bool, list[str]]:
    """Validate Figure 2.4 publisher/subscriber channels, redundancy links, and multi-master ownership."""
    errors: list[str] = []

    if revision == "rev1":
        epb_ctrl_a_slow = {"S7", "S8"}
        epb_ctrl_b_slow = {"C7", "C8"}  # Figure 2.4 mislabels Controller B NGV Slow as SCADA MMS C7/C8.
        epb_ctrl_interlink = False
        epb_ctrl_hmi_dnp3 = False
        epb_fep_mms_subs = {"M8", "M9", "M11", "M12", "M13"}  # M14 from EPB SEL-700G x4 is missing!
        epb_field_mms_pubs = {"M8", "M9", "M11", "M12", "M13", "M14"}
        pb_scada_fep_mms_subs = {"C1", "C2", "C4", "C5", "C6", "C7"}  # C3 from PB SEL-700G x9 is missing!
        pb_field_scada_pubs = {"C1", "C2", "C3", "C4", "C5", "C6", "C7"}
        epb_fep_writers = [
            "PB1_A", "PB1_B", "PB2_A", "PB2_B", "PB3_A", "PB3_B", "PB4_A", "PB4_B", "EPB_A", "EPB_B"
        ]
        epb_has_arbiter = False
    else:
        epb_ctrl_a_slow = {"S7", "S8"}
        epb_ctrl_b_slow = {"S7", "S8"}
        epb_ctrl_interlink = True
        epb_ctrl_hmi_dnp3 = True
        epb_fep_mms_subs = {"M8", "M9", "M11", "M12", "M13", "M14"}
        epb_field_mms_pubs = {"M8", "M9", "M11", "M12", "M13", "M14"}
        pb_scada_fep_mms_subs = {"C1", "C2", "C3", "C4", "C5", "C6", "C7"}
        pb_field_scada_pubs = {"C1", "C2", "C3", "C4", "C5", "C6", "C7"}
        # Only EPB Emergency Controller A/B write to EPB switchgear; PB dispatch gated by FEP ownership mask.
        epb_fep_writers = ["EPB_A", "EPB_B"]
        epb_has_arbiter = True

    if epb_ctrl_b_slow != epb_ctrl_a_slow:
        errors.append(
            f"EPB Controller B NGV Slow mismatch: bound to {sorted(epb_ctrl_b_slow)} instead of {sorted(epb_ctrl_a_slow)}."
        )
    if not epb_ctrl_interlink:
        errors.append("EPB Emergency Controller A <-> B lacks inter-controller redundancy handshake.")
    if not epb_ctrl_hmi_dnp3:
        errors.append("EPB Emergency Controller A/B lacks DNP3 Server connection to HMI.")

    orphaned_epb = sorted(epb_field_mms_pubs - epb_fep_mms_subs)
    if orphaned_epb:
        errors.append(f"Orphaned EPB PMS MMS publisher(s) with zero FEP subscribers: {orphaned_epb}.")

    orphaned_pb = sorted(pb_field_scada_pubs - pb_scada_fep_mms_subs)
    if orphaned_pb:
        errors.append(f"Orphaned PB SCADA MMS publisher(s) with zero FEP subscribers: {orphaned_pb}.")

    if len(epb_fep_writers) > 2 and not epb_has_arbiter:
        errors.append(
            f"Unarbitrated multi-master conflict: {len(epb_fep_writers)} controllers write to EPB PMS FEP A/B with only 2-controller Table 2.6 logic."
        )

    return len(errors) == 0, errors


def evaluate_fep_master_selection(
    pms_a_healthy: bool,
    pms_b_healthy: bool,
    pms_a_master: bool,
    pms_b_master: bool,
    health_score_a: int,
    health_score_b: int,
    revision: Literal["rev1", "rev2"],
) -> str:
    """Evaluate FEP output master selection per Rev 1 Table 2.6 vs. Rev 2 complete 16-state logic."""
    if revision == "rev1":
        return REV1_TABLE_2_6.get((pms_a_healthy, pms_b_healthy, pms_a_master, pms_b_master), "UNDEFINED")

    valid_a = pms_a_healthy and pms_a_master
    valid_b = pms_b_healthy and pms_b_master
    if valid_a and not valid_b:
        return "PMS_A"
    if valid_b and not valid_a:
        return "PMS_B"
    if valid_a and valid_b:
        # Tie-break dual-master split-brain by live health score instead of blindly favoring PMS_A.
        return "PMS_A" if health_score_a >= health_score_b else "PMS_B"
    return "NA"


@dataclass
class EPBSwitchgearState:
    """Simplified EPB breaker and unit commitment model for Table 3.11 verification."""

    closed_breakers: set[str] = field(default_factory=set)
    bus_owner: dict[str, str | None] = field(
        default_factory=lambda: {"BUS_1A": None, "BUS_1B": None, "BUS_2A": None, "BUS_2B": None}
    )
    unit_owner: dict[str, str | None] = field(
        default_factory=lambda: {"CTG-501": None, "CTG-502": None, "CTG-503": None, "CTG-504": None}
    )

    # Dedicated mapping of each PGM unit to its EPB bus section, sync breaker, and adjacent tie breaker.
    UNIT_TOPOLOGY = {
        "CTG-501": ("BUS_1A", "G1A", "TG1", {"PB1": "F1-1-PCM1", "PB4": "F1-2-PCM4"}),
        "CTG-502": ("BUS_2A", "G1B", "TG1", {"PB2": "F2-1-PCM2", "PB3": "F2-2-PCM3"}),
        "CTG-503": ("BUS_1B", "G2A", "TG2", {"PB2": "F3-1-PCM2", "PB3": "F3-2-PCM3"}),
        "CTG-504": ("BUS_2B", "G2B", "TG2", {"PB1": "F4-1-PCM1", "PB4": "F4-2-PCM4"}),
    }

    def commit_epb_unit_rev1(self, pb_id: str, unit_id: str) -> tuple[bool, str]:
        """Execute Rev 1 Table 3.11 literally: no T1A/T1B check on Step 0, all-6 open check on Step 1."""
        bus, sync_brk, _tie_brk, feeders = self.UNIT_TOPOLOGY[unit_id]
        feeder = feeders[pb_id]

        # Step 0: closes feeder directly without checking T1A/T1B or bus ownership.
        self.closed_breakers.add(feeder)
        hazard = False
        if bus in ("BUS_1A", "BUS_1B") and "T1A" in self.closed_breakers:
            other_bus = "BUS_1B" if bus == "BUS_1A" else "BUS_1A"
            if self.bus_owner[other_bus] not in (None, pb_id):
                hazard = True
        if hazard:
            return (
                False,
                f"OUT_OF_PHASE_PARALLEL_HAZARD: {pb_id} closed {feeder} onto {bus} while T1A closed and another PB owns adjacent bus!",
            )

        # Step 1: literally requires ALL six EPB GSU breakers (G1A, TG1, G1B, G2A, TG2, G2B) open.
        all_six = {"G1A", "TG1", "G1B", "G2A", "TG2", "G2B"}
        already_closed = sorted(all_six & self.closed_breakers)
        if already_closed:
            return (
                False,
                f"SECOND_UNIT_DEADLOCK: Table 3.11 Step 1 requires all 6 breakers open, blocked by {already_closed}.",
            )

        self.closed_breakers.add(sync_brk)
        self.bus_owner[bus] = pb_id
        self.unit_owner[unit_id] = pb_id
        return True, f"Committed {unit_id} to {pb_id} via {feeder} and {sync_brk}."

    def commit_epb_unit_rev2(self, pb_id: str, unit_id: str) -> tuple[bool, str]:
        """Execute Rev 2 arbitrated Table 3.11: bus-tie isolation, ownership lock, per-unit breaker check."""
        bus, sync_brk, bay_tie, feeders = self.UNIT_TOPOLOGY[unit_id]
        if pb_id not in feeders:
            return False, f"No direct feeder on {bus} to {pb_id}."
        if self.unit_owner[unit_id] is not None:
            return False, f"Unit {unit_id} already assigned to {self.unit_owner[unit_id]}."
        if self.bus_owner[bus] not in (None, pb_id):
            return False, f"Bus {bus} already assigned to {self.bus_owner[bus]}."

        # Enforce open bus-tie breaker T1A/T1B whenever the adjacent bus does not belong to the same PB.
        bus_tie = "T1A" if bus in ("BUS_1A", "BUS_1B") else "T1B"
        other_bus = {"BUS_1A": "BUS_1B", "BUS_1B": "BUS_1A", "BUS_2A": "BUS_2B", "BUS_2B": "BUS_2A"}[bus]
        if bus_tie in self.closed_breakers and self.bus_owner[other_bus] != pb_id:
            self.closed_breakers.remove(bus_tie)

        # Step 1 (Rev 2): check only THIS unit's sync breaker and bay tie are open (allows parallel independent units).
        if sync_brk in self.closed_breakers or bay_tie in self.closed_breakers:
            return False, f"Unit {unit_id} breakers ({sync_brk}, {bay_tie}) must be open before start/sync."

        feeder = feeders[pb_id]
        self.bus_owner[bus] = pb_id
        self.unit_owner[unit_id] = pb_id
        self.closed_breakers.add(feeder)
        self.closed_breakers.add(sync_brk)
        return (
            True,
            f"Safely committed {unit_id} to {pb_id} on isolated {bus} via {feeder} & {sync_brk} ({bus_tie} & {bay_tie} OPEN).",
        )


def run_finding_4(revision: Literal["rev1", "rev2"]) -> list[ScenarioOutcome]:
    """Run all Finding 4 data-flow, failover truth-table, and EPB autosync scenarios."""
    outcomes: list[ScenarioOutcome] = []

    # Check 4A: Figure 2.4 Data-Flow Graph Compiler.
    df_ok, df_errs = validate_figure24_dataflow(revision)
    outcomes.append(
        ScenarioOutcome(
            finding_id=4,
            check_name="4A_Figure24_DataFlow_And_MultiMaster_Check",
            revision=revision,
            passed=df_ok,
            summary=(
                "Figure 2.4 channels valid: EPB Ctrl B on S7/S8, M14/C3 connected, centralized EPB arbiter active."
                if df_ok
                else f"Figure 2.4 failed with {len(df_errs)} architecture errors: {df_errs}"
            ),
            details={"errors": df_errs},
        )
    )

    # Check 4B: Exhaustive 16-state Table 2.6 coverage + degraded-PMS_A split-brain health tie-break.
    undefined_states: list[tuple[bool, bool, bool, bool]] = []
    for a_ok in (True, False):
        for b_ok in (True, False):
            for a_m in (True, False):
                for b_m in (True, False):
                    res = evaluate_fep_master_selection(a_ok, b_ok, a_m, b_m, 100, 100, revision)
                    if res == "UNDEFINED":
                        undefined_states.append((a_ok, b_ok, a_m, b_m))

    # Split-brain: inter-controller CommFail forces both Master=TRUE; PMS_A degraded (score=10) vs PMS_B healthy (score=100).
    split_brain_winner = evaluate_fep_master_selection(True, True, True, True, 10, 100, revision)
    # Failover transient: PMS_A CommFail with stale Master=TRUE while PMS_B Healthy & Master=FALSE.
    transient_res = evaluate_fep_master_selection(False, True, True, False, 0, 100, revision)

    check_4b_ok = len(undefined_states) == 0 and split_brain_winner == "PMS_B" and transient_res == "NA"
    outcomes.append(
        ScenarioOutcome(
            finding_id=4,
            check_name="4B_Tables25_26_Failover_TruthTable_And_SplitBrain",
            revision=revision,
            passed=check_4b_ok,
            summary=(
                f"Undefined states={len(undefined_states)}/16; transient stale-master={transient_res}; "
                f"split-brain (score A=10 vs B=100) selected {split_brain_winner}."
            ),
            details={
                "undefined_count": len(undefined_states),
                "transient_result": transient_res,
                "split_brain_winner": split_brain_winner,
            },
        )
    )

    # Check 4C: Multi-unit EPB commitment (PB1 takes CTG-501, then PB2 takes CTG-502) + T1A bus-tie isolation (PB3 on BUS_1B).
    epb = EPBSwitchgearState(closed_breakers={"T1A"})
    if revision == "rev1":
        ok1, msg1 = epb.commit_epb_unit_rev1("PB1", "CTG-501")
        # Next, PB3 tries to connect on BUS_1B while T1A is closed -> out-of-phase hazard!
        ok_par, msg_par = epb.commit_epb_unit_rev1("PB3", "CTG-503")
        # Separate state where T1A is open: PB1 commits CTG-501, then PB2 tries CTG-502 -> blocked by Step 1 all-6 open check!
        epb2 = EPBSwitchgearState()
        epb2.commit_epb_unit_rev1("PB1", "CTG-501")
        ok2, msg2 = epb2.commit_epb_unit_rev1("PB2", "CTG-502")
        outcomes.append(
            ScenarioOutcome(
                finding_id=4,
                check_name="4C_Table311_EPB_MultiUnit_And_IslandIsolation",
                revision=revision,
                passed=ok1 and ok_par and ok2,
                summary=f"T1A-closed test: {msg_par} | 2nd-unit test: {msg2}",
                details={"pb1_msg": msg1, "t1a_test": msg_par, "second_unit_test": msg2},
            )
        )
    else:
        ok1, msg1 = epb.commit_epb_unit_rev2("PB1", "CTG-501")
        ok_pb3, msg_pb3 = epb.commit_epb_unit_rev2("PB3", "CTG-503")
        ok2, msg2 = epb.commit_epb_unit_rev2("PB2", "CTG-502")
        t1a_open = "T1A" not in epb.closed_breakers
        tg1_open = "TG1" not in epb.closed_breakers
        outcomes.append(
            ScenarioOutcome(
                finding_id=4,
                check_name="4C_Table311_EPB_MultiUnit_And_IslandIsolation",
                revision=revision,
                passed=ok1 and ok_pb3 and ok2 and t1a_open and tg1_open,
                summary=(
                    f"PB1->CTG-501, PB3->CTG-503, PB2->CTG-502 all committed cleanly with "
                    f"T1A_open={t1a_open} and TG1_open={tg1_open} (zero island paralleling)."
                ),
                details={"pb1": msg1, "pb3": msg_pb3, "pb2": msg2, "closed_breakers": sorted(epb.closed_breakers)},
            )
        )

    return outcomes
