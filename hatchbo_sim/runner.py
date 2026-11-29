from __future__ import annotations

import argparse
import json
from dataclasses import asdict
from typing import Literal

from hatchbo_sim.agc_vcs import run_finding_1
from hatchbo_sim.comms_redundancy_epb import run_finding_4
from hatchbo_sim.gms import run_finding_2
from hatchbo_sim.models import ScenarioOutcome
from hatchbo_sim.run_permissive_capability import run_finding_5
from hatchbo_sim.topology_blackstart import run_finding_3

FINDING_TITLES: dict[int, str] = {
    1: "AGC/VCS Equal-Percent Load Sharing & HMI Parameterization",
    2: "GMS Spinning Reserve Margin Definition & HMI Bounds",
    3: "Switchgear Topology Tag Namespace & Black-Start Permissives",
    4: "EPB Multi-Master Comms, Failover Truth Table & Autosync Logic",
    5: "Core GCS Run-Permissive Logic & PGM-130 Capability/Limits",
}


def run_all_scenarios(revision: Literal["rev1", "rev2"]) -> list[ScenarioOutcome]:
    """Execute all 5 top-blocker verification suites for the requested FDS revision."""
    results: list[ScenarioOutcome] = []
    results.extend(run_finding_1(revision))
    results.extend(run_finding_2(revision))
    results.extend(run_finding_3(revision))
    results.extend(run_finding_4(revision))
    results.extend(run_finding_5(revision))
    return results


def _print_single_run(revision: Literal["rev1", "rev2"], outcomes: list[ScenarioOutcome]) -> None:
    passed = sum(1 for o in outcomes if o.passed)
    total = len(outcomes)
    print(f"\n================ HATCHBO POWERMAX SIMULATOR ({revision.upper()}) ================")
    print(f"Summary: {passed}/{total} checks passed")
    current_finding = 0
    for o in outcomes:
        if o.finding_id != current_finding:
            current_finding = o.finding_id
            print(f"\n[Finding {current_finding}] {FINDING_TITLES[current_finding]}")
        status = "PASS" if o.passed else "FAIL"
        print(f"  - [{status}] {o.check_name}: {o.summary}")


def _print_comparison(rev1: list[ScenarioOutcome], rev2: list[ScenarioOutcome]) -> None:
    r1_pass = sum(1 for o in rev1 if o.passed)
    r2_pass = sum(1 for o in rev2 if o.passed)
    print("\n================ HATCHBO POWERMAX FDS REV 1 vs. REV 2 COMPARISON ================")
    print(f"FDS Rev 1 (As-Written):         {r1_pass}/{len(rev1)} checks passed")
    print(f"FDS Rev 2 (Proposed Revisions): {r2_pass}/{len(rev2)} checks passed")

    current_finding = 0
    for o1, o2 in zip(rev1, rev2):
        if o1.finding_id != current_finding:
            current_finding = o1.finding_id
            print(f"\n[Finding {current_finding}] {FINDING_TITLES[current_finding]}")
        s1 = "PASS" if o1.passed else "FAIL"
        s2 = "PASS" if o2.passed else "FAIL"
        print(f"  * {o1.check_name}: Rev1=[{s1}] -> Rev2=[{s2}]")
        print(f"      Rev1: {o1.summary}")
        print(f"      Rev2: {o2.summary}")


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Simulate Hatchbo POWERMAX FDS Rev 1 blockers and verify Rev 2 proposed corrections."
    )
    parser.add_argument(
        "--mode",
        choices=("rev1", "rev2", "compare"),
        default="compare",
        help="Run FDS Rev 1 as-written, Rev 2 corrected, or side-by-side comparison.",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Emit machine-readable JSON output instead of text report.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_arg_parser().parse_args(argv)

    if args.mode == "compare":
        rev1 = run_all_scenarios("rev1")
        rev2 = run_all_scenarios("rev2")
        if args.json:
            print(
                json.dumps(
                    {"rev1": [asdict(o) for o in rev1], "rev2": [asdict(o) for o in rev2]},
                    indent=2,
                )
            )
        else:
            _print_comparison(rev1, rev2)
        return 0 if all(o.passed for o in rev2) else 1

    outcomes = run_all_scenarios(args.mode)
    if args.json:
        print(json.dumps([asdict(o) for o in outcomes], indent=2))
    else:
        _print_single_run(args.mode, outcomes)
    return 0 if all(o.passed for o in outcomes) else 1
