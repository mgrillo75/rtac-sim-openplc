from __future__ import annotations

from collections import deque
from typing import Literal

from hatchbo_sim.models import ScenarioOutcome

# Rev 1 omits TG1, TG2, TG3, TG4, and G5B in all five black-start breaker lists.
REV1_GSU_BREAKER_LIST = (
    "G1A",
    "G1B",
    "G2A",
    "G2B",
    "G3A",
    "G3B",
    "G4A",
    "G4B",
    "G5A",
    "TG5",
    "TG6",
)

# All 16 actual GSU-bay 34.5 kV breakers on Figure 1.2 Typical Power Block #1-4.
REV2_ALL_GSU_BAY_BREAKERS = (
    "G1A",
    "TG1",
    "G1B",
    "G2A",
    "TG2",
    "G2B",
    "G3A",
    "TG3",
    "G3B",
    "G4A",
    "TG4",
    "G4B",
    "G5A",
    "TG5",
    "G5B",
    "TG6",
)

# Electrical edges (node_a, node_b, breaker_id) matching Figure 1.2 breaker-and-a-half SLD.
PB_GSU_EDGES: tuple[tuple[str, str, str], ...] = (
    ("MVSG_G1_1", "GSU_1", "G1A"),
    ("GSU_1", "GSU_2", "TG1"),
    ("GSU_2", "MVSG_G1_2", "G1B"),
    ("MVSG_G1_1", "GSU_3", "G2A"),
    ("GSU_3", "GSU_4", "TG2"),
    ("GSU_4", "MVSG_G1_2", "G2B"),
    ("MVSG_G1_1", "GSU_5", "G3A"),
    ("GSU_5", "GSU_6", "TG3"),
    ("GSU_6", "MVSG_G1_2", "G3B"),
    ("MVSG_G1_1", "GSU_7", "G4A"),
    ("GSU_7", "GSU_8", "TG4"),
    ("GSU_8", "MVSG_G1_2", "G4B"),
    ("MVSG_G1_1", "BAY5_TOP_MID", "G5A"),
    ("BAY5_TOP_MID", "BAY5_TAP", "TG5"),
    ("BAY5_TAP", "MVSG_G1_2", "G5B"),
    ("BAY5_TAP", "GSU_9", "TG6"),
)

PB_BESS_EDGES_REV2: tuple[tuple[str, str, str], ...] = (
    ("MVSG_G1_1", "M1A_LINE", "MVSG_G_B1A"),
    ("M1A_LINE", "M1B_LINE", "MVSG_G_TB1"),
    ("M1B_LINE", "MVSG_G1_2", "MVSG_G_B1B"),
    ("M1A_LINE", "MVSG_B_1", "MVSG_B_M1A"),
    ("M1B_LINE", "MVSG_B_2", "MVSG_B_M1B"),
    ("MVSG_B_1", "MP_STR1", "MVSG_B_B1A"),
    ("MP_STR1", "MVSG_B_2", "MVSG_B_B1B"),
    ("MVSG_B_1", "MP_STR2", "MVSG_B_B2A"),
    ("MP_STR2", "MVSG_B_2", "MVSG_B_B2B"),
    ("MVSG_B_1", "MP_STR3", "MVSG_B_B3A"),
    ("MP_STR3", "MVSG_B_2", "MVSG_B_B3B"),
    ("MVSG_B_1", "MP_STR4", "MVSG_B_B4A"),
    ("MP_STR4", "MVSG_B_2", "MVSG_B_B4B"),
)


def validate_tag_namespace(revision: Literal["rev1", "rev2"]) -> tuple[bool, list[str]]:
    """Compile the PB1 + EPB switchgear breaker and bus tag table and detect duplicate IDs."""
    collisions: list[str] = []

    if revision == "rev1":
        pb_breaker_tags = [
            *REV2_ALL_GSU_BAY_BREAKERS,
            # Main PB BESS bay breakers (Figure 1.2 top-left)
            "B1A",
            "TB1",
            "B1B",
            # BESS switchgear breakers (Figure 1.2 bottom-left) - B1A and B1B collide!
            "M1A",
            "M1B",
            "B1A",
            "B2A",
            "B3A",
            "B4A",
            "B1B",
            "B2B",
            "B3B",
            "B4B",
        ]
        epb_bus_tags = ["BUS 1A", "BUS 1B", "BUS 1B", "BUS 2B"]
    else:
        pb_breaker_tags = [
            *REV2_ALL_GSU_BAY_BREAKERS,
            "MVSG_G_B1A",
            "MVSG_G_TB1",
            "MVSG_G_B1B",
            "MVSG_B_M1A",
            "MVSG_B_M1B",
            "MVSG_B_B1A",
            "MVSG_B_B2A",
            "MVSG_B_B3A",
            "MVSG_B_B4A",
            "MVSG_B_B1B",
            "MVSG_B_B2B",
            "MVSG_B_B3B",
            "MVSG_B_B4B",
        ]
        epb_bus_tags = ["BUS 1A", "BUS 1B", "BUS 2A", "BUS 2B"]

    seen_bkr: set[str] = set()
    for tag in pb_breaker_tags:
        if tag in seen_bkr:
            collisions.append(f"Duplicate PB breaker tag: {tag}")
        seen_bkr.add(tag)

    seen_bus: set[str] = set()
    for bus in epb_bus_tags:
        if bus in seen_bus:
            collisions.append(f"Duplicate EPB bus tag: {bus}")
        seen_bus.add(bus)

    return len(collisions) == 0, collisions


def connected_nodes_from_sources(
    edges: tuple[tuple[str, str, str], ...],
    closed_breakers: set[str],
    source_nodes: set[str],
) -> set[str]:
    """Compute electrical connectivity via BFS over closed breaker edges."""
    adj: dict[str, list[str]] = {}
    for a, b, brk in edges:
        if brk in closed_breakers:
            adj.setdefault(a, []).append(b)
            adj.setdefault(b, []).append(a)

    visited = set(source_nodes)
    queue: deque[str] = deque(source_nodes)
    while queue:
        node = queue.popleft()
        for nxt in adj.get(node, ()):
            if nxt not in visited:
                visited.add(nxt)
                queue.append(nxt)
    return visited


def evaluate_gsu_soft_energize_permissive(
    closed_breakers: set[str],
    revision: Literal["rev1", "rev2"],
) -> tuple[bool, int, int]:
    """Return (permissive_ok, reported_count, true_connected_gsu_count)."""
    reached = connected_nodes_from_sources(PB_GSU_EDGES, closed_breakers, {"MVSG_G1_1", "MVSG_G1_2"})
    true_connected_gsus = sum(1 for i in range(1, 10) if f"GSU_{i}" in reached)

    if revision == "rev1":
        # Literal Table 3.12 Step 3: count closed breakers in the incomplete 11-breaker list.
        listed_closed = sum(1 for b in REV1_GSU_BREAKER_LIST if b in closed_breakers)
        return listed_closed >= 4, listed_closed, true_connected_gsus

    # Rev 2: topological count of GSU transformers connected to energized 34.5 kV main bus(es).
    return true_connected_gsus >= 4, true_connected_gsus, true_connected_gsus


def evaluate_bess_blackstart_topology(
    closed_breakers: set[str],
    revision: Literal["rev1", "rev2"],
) -> tuple[bool, str]:
    """Check Table 3.12 Step 5 BESS topology permissive under Rev 1 vs. Rev 2."""
    if revision == "rev1":
        required_all_8 = {
            "MVSG_B_B1A",
            "MVSG_B_B2A",
            "MVSG_B_B3A",
            "MVSG_B_B4A",
            "MVSG_B_B1B",
            "MVSG_B_B2B",
            "MVSG_B_B3B",
            "MVSG_B_B4B",
            "MVSG_B_M1A",
            "MVSG_B_M1B",
        }
        missing = sorted(required_all_8 - closed_breakers)
        if missing:
            return False, f"Blocked in normal split-bus config: Step 5 demands all 8 string breakers closed (missing {missing})."
        return True, "All 8 closed (parallels MVSG-B-1 and MVSG-B-2 through every Megapack string!)."

    # Rev 2: each string connects to exactly one BESS bus (XOR), preventing bus paralleling through strings.
    strings_ok = True
    bus_parallel_faults: list[str] = []
    disconnected_strings: list[str] = []
    for idx in range(1, 5):
        a_closed = f"MVSG_B_B{idx}A" in closed_breakers
        b_closed = f"MVSG_B_B{idx}B" in closed_breakers
        if a_closed and b_closed:
            strings_ok = False
            bus_parallel_faults.append(f"MP_STR{idx}")
        elif not a_closed and not b_closed:
            strings_ok = False
            disconnected_strings.append(f"MP_STR{idx}")

    if not strings_ok:
        return (
            False,
            f"Rejected: string bus-paralleling={bus_parallel_faults}, disconnected={disconnected_strings}.",
        )

    reached = connected_nodes_from_sources(
        PB_BESS_EDGES_REV2, closed_breakers, {"MP_STR1", "MP_STR2", "MP_STR3", "MP_STR4"}
    )
    buses_energized = "MVSG_G1_1" in reached and "MVSG_G1_2" in reached
    if not buses_energized:
        return False, "Rejected: BESS strings lack closed path through M1A/M1B and MVSG_G_B1A/TB1/B1B to main buses."

    return True, "Permissive satisfied: 4 strings connected in split-bus (no string paralleling) with closed path to MVSG-G1-1 & G1-2."


def evaluate_blackout_detection(
    main_uv_relays: int,
    main_healthy_relays: int,
    bess_uv_relays: int,
    bess_healthy_relays: int,
    bus_voltage_pu: float,
    uv_duration_s: float,
    revision: Literal["rev1", "rev2"],
) -> tuple[bool, str]:
    """Compare Rev 1 contradictory Step 0 vs. narrative Item 2 blackout criteria against Rev 2."""
    if revision == "rev1":
        # Table 3.12 Step 0 says >=15 main & >=6 BESS AND >=80%, which contradicts 80% of 31 (25) and 10 (8),
        # and conflicts with narrative Item 2's SEL-787z <20% for >12 s (only 2 SEL-787z per bus).
        table_ok = (
            bus_voltage_pu < 0.20
            and main_uv_relays >= 15
            and main_uv_relays >= 0.80 * main_healthy_relays
            and bess_uv_relays >= 6
            and bess_uv_relays >= 0.80 * bess_healthy_relays
        )
        # Narrative checks SEL-787z > 12 s (no 80% SEL-751 quorum).
        narrative_ok = bus_voltage_pu < 0.20 and uv_duration_s > 12.0
        disagree = table_ok != narrative_ok
        if disagree:
            return (
                False,
                f"Contradiction: Table Step 0={table_ok} (needs >=25/31 main & >=8/10 BESS, no timer) "
                f"vs Narrative Item 2={narrative_ok} (SEL-787z >12 s); 15/31=48% != 80% and 6/10=60% != 80%.",
            )
        return False, "Unresolved ambiguity between SEL-751 quorum (15 vs 25, 6 vs 8) and SEL-787z timer."

    quorum_main = main_healthy_relays > 0 and (main_uv_relays / main_healthy_relays) >= 0.80
    quorum_bess = bess_healthy_relays > 0 and (bess_uv_relays / bess_healthy_relays) >= 0.80
    ok = bus_voltage_pu < 0.20 and uv_duration_s >= 12.0 and quorum_main and quorum_bess
    return (
        ok,
        f"Unified permissive={ok} (V={bus_voltage_pu:.2f} pu < 0.20 for {uv_duration_s:.1f}s >= 12s; "
        f"main {main_uv_relays}/{main_healthy_relays}>=80%, BESS {bess_uv_relays}/{bess_healthy_relays}>=80%).",
    )


def run_finding_3(revision: Literal["rev1", "rev2"]) -> list[ScenarioOutcome]:
    """Run all Finding 3 switchgear topology & black-start permissive scenarios."""
    outcomes: list[ScenarioOutcome] = []

    # Check 3A: Tag namespace compilation (B1A/B1B duplicate collision & EPB BUS 1B duplicate).
    ns_ok, collisions = validate_tag_namespace(revision)
    outcomes.append(
        ScenarioOutcome(
            finding_id=3,
            check_name="3A_Tag_Namespace_Compile_Check",
            revision=revision,
            passed=ns_ok,
            summary=(
                "All PB & EPB breaker/bus tags unique."
                if ns_ok
                else f"Tag namespace compile failed with {len(collisions)} collisions: {collisions}"
            ),
            details={"collisions": collisions},
        )
    )

    # Check 3B: GSU soft-energization false reject (4 GSUs via G1A+TG1+G2A+TG2) AND false pass (G1A+G2A+G5A+TG5 with TG6 open).
    valid_4_gsus = {"G1A", "TG1", "G2A", "TG2"}
    unsafe_2_gsus = {"G1A", "G2A", "G5A", "TG5"}  # TG6 and G5B open -> Bay 5 connects 0 GSUs!
    ok_valid, rep_valid, true_valid = evaluate_gsu_soft_energize_permissive(valid_4_gsus, revision)
    ok_unsafe, rep_unsafe, true_unsafe = evaluate_gsu_soft_energize_permissive(unsafe_2_gsus, revision)
    check_3b_passed = ok_valid and (not ok_unsafe)
    outcomes.append(
        ScenarioOutcome(
            finding_id=3,
            check_name="3B_GSU_Soft_Energize_Topology_Permissive",
            revision=revision,
            passed=check_3b_passed,
            summary=(
                f"Valid 4-GSU config (G1A,TG1,G2A,TG2): perm={ok_valid} (reported={rep_valid}, actual={true_valid}) | "
                f"Unsafe 2-GSU config (G1A,G2A,G5A,TG5, TG6 open): perm={ok_unsafe} (reported={rep_unsafe}, actual={true_unsafe})."
            ),
            details={
                "valid_4_gsu": {"permissive": ok_valid, "reported": rep_valid, "actual_gsus": true_valid},
                "unsafe_2_gsu": {"permissive": ok_unsafe, "reported": rep_unsafe, "actual_gsus": true_unsafe},
            },
        )
    )

    # Check 3C: BESS normal split-bus configuration (B4A,B3A,B1B,B2B + M1A,M1B + main PB BESS bay).
    normal_split_bus = {
        "MVSG_B_B4A",
        "MVSG_B_B3A",
        "MVSG_B_B1B",
        "MVSG_B_B2B",
        "MVSG_B_M1A",
        "MVSG_B_M1B",
        "MVSG_G_B1A",
        "MVSG_G_TB1",
        "MVSG_G_B1B",
    }
    bess_ok, bess_msg = evaluate_bess_blackstart_topology(normal_split_bus, revision)
    if revision == "rev2":
        # Also confirm Rev 2 rejects unsafe all-8 string paralleling.
        all_8 = normal_split_bus | {"MVSG_B_B1A", "MVSG_B_B2A", "MVSG_B_B3B", "MVSG_B_B4B"}
        parallel_ok, parallel_msg = evaluate_bess_blackstart_topology(all_8, revision)
        bess_ok = bess_ok and (not parallel_ok)
        bess_msg = f"{bess_msg} | All-8 parallel test: {parallel_msg}"
    outcomes.append(
        ScenarioOutcome(
            finding_id=3,
            check_name="3C_BESS_SplitBus_BlackStart_Permissive",
            revision=revision,
            passed=bess_ok,
            summary=bess_msg,
        )
    )

    # Check 3D: Blackout detection quorum + 12 s timer consistency (26/31 main SEL-751, 8/10 BESS SEL-751, V=0.05 pu, 15 s vs 5 s).
    bo_15s_ok, bo_15s_msg = evaluate_blackout_detection(26, 31, 8, 10, 0.05, 15.0, revision)
    bo_5s_ok, bo_5s_msg = evaluate_blackout_detection(26, 31, 8, 10, 0.05, 5.0, revision)
    if revision == "rev1":
        # At 5 s, Table Step 0 (no timer) passes while Narrative Item 2 (>12 s) fails.
        outcomes.append(
            ScenarioOutcome(
                finding_id=3,
                check_name="3D_Blackout_Detection_Quorum_And_Timer",
                revision=revision,
                passed=False,
                summary=f"At 5 s transient: {bo_5s_msg}",
            )
        )
    else:
        outcomes.append(
            ScenarioOutcome(
                finding_id=3,
                check_name="3D_Blackout_Detection_Quorum_And_Timer",
                revision=revision,
                passed=bo_15s_ok and (not bo_5s_ok),
                summary=f"At 5 s: rejected (waits for 12 s timer) | At 15 s: {bo_15s_msg}",
            )
        )

    return outcomes
