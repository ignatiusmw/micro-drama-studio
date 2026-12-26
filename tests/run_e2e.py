#!/usr/bin/env python3
"""Zero-dependency E2E test runner for micro-drama-studio.

Usage:
  python3 tests/run_e2e.py
  python3 tests/run_e2e.py --tier 1
  python3 tests/run_e2e.py --tier all --live
  python3 tests/run_e2e.py --json
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

TIER_MODULES = {
    "1": "tests.test_tier1_features",
    "2": "tests.test_tier2_boundaries",
    "3": "tests.test_tier3_pairwise",
    "4": "tests.test_tier4_scenarios",
    "5": "tests.test_tier5_adversarial",
}

FEATURE_NAMES = {
    "f1": "F1: Catalog & Release Sync",
    "f2": "F2: Asset Sheet Generation",
    "f3": "F3: UX Movie Generation",
    "f4": "F4: Stripe Checkout & Verification API",
    "f5": "F5: Frontend Video & Dynamic Manifests",
    "f6": "F6: Frontend Stripe Integration",
    "f7": "F7: Animated Interactive Seasonal Adornments",
    "f8": "F8: Movie Generation Flow UX",
    "f9": "F9: Git Push, Cloudflare Pages Deploy & E2E Pass",
}


class StructuredResult(unittest.TestResult):
    def __init__(self) -> None:
        super().__init__()
        self.passed: list[str] = []
        self.failed: list[tuple[str, str]] = []
        self.errored: list[tuple[str, str]] = []
        self.skipped_list: list[tuple[str, str]] = []

    def addSuccess(self, test: unittest.TestCase) -> None:
        super().addSuccess(test)
        self.passed.append(test.id())

    def addFailure(self, test: unittest.TestCase, err: object) -> None:
        super().addFailure(test, err)
        msg = self._exc_info_to_string(err, test).strip().splitlines()[-1]
        self.failed.append((test.id(), msg))

    def addError(self, test: unittest.TestCase, err: object) -> None:
        super().addError(test, err)
        msg = self._exc_info_to_string(err, test).strip().splitlines()[-1]
        self.errored.append((test.id(), msg))

    def addSkip(self, test: unittest.TestCase, reason: str) -> None:
        super().addSkip(test, reason)
        self.skipped_list.append((test.id(), reason))


def run_node_contract_tests() -> dict[str, object]:
    proc = subprocess.run(
        ["node", "--test", str(REPO_ROOT / "tests" / "functions_contract.test.mjs")],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        timeout=60,
    )
    output = proc.stdout + "\n" + proc.stderr
    m_tests = re.search(r"# tests\s+(\d+)", output)
    m_pass = re.search(r"# pass\s+(\d+)", output)
    m_fail = re.search(r"# fail\s+(\d+)", output)
    return {
        "returncode": proc.returncode,
        "tests": int(m_tests.group(1)) if m_tests else 0,
        "pass": int(m_pass.group(1)) if m_pass else 0,
        "fail": int(m_fail.group(1)) if m_fail else 0,
        "output": output.strip(),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="micro-drama-studio E2E Test Runner")
    parser.add_argument(
        "--tier",
        choices=["1", "2", "3", "4", "5", "all"],
        default="all",
        help="Run a specific tier (1-5) or all tiers",
    )
    parser.add_argument("--live", action="store_true", help="Enable live Cloudflare Pages checks (MDS_RUN_LIVE=1)")
    parser.add_argument("--json", action="store_true", help="Output machine-readable JSON report")
    args = parser.parse_args()

    if args.live:
        os.environ["MDS_RUN_LIVE"] = "1"

    tiers_to_run = ["1", "2", "3", "4", "5"] if args.tier == "all" else [args.tier]
    loader = unittest.TestLoader()

    tier_reports: dict[str, dict[str, object]] = {}
    feature_stats: dict[str, dict[str, int]] = {
        k: {"total": 0, "passed": 0, "failed": 0, "skipped": 0} for k in FEATURE_NAMES
    }

    total_run = 0
    total_passed = 0
    total_failed = 0
    total_errored = 0
    total_skipped = 0

    for tier in tiers_to_run:
        suite = loader.loadTestsFromName(TIER_MODULES[tier])
        res = StructuredResult()
        suite.run(res)

        tier_reports[f"tier_{tier}"] = {
            "total": res.testsRun,
            "passed": len(res.passed),
            "failed": len(res.failed),
            "errored": len(res.errored),
            "skipped": len(res.skipped_list),
            "failures": [{"id": tid, "reason": msg} for tid, msg in res.failed + res.errored],
            "skipped_details": [{"id": tid, "reason": rsn} for tid, rsn in res.skipped_list],
        }

        total_run += res.testsRun
        total_passed += len(res.passed)
        total_failed += len(res.failed)
        total_errored += len(res.errored)
        total_skipped += len(res.skipped_list)

        for tid in res.passed:
            m = re.search(r"\.test_(f[1-9])_", tid)
            if m:
                feature_stats[m.group(1)]["total"] += 1
                feature_stats[m.group(1)]["passed"] += 1
        for tid, _ in res.failed + res.errored:
            m = re.search(r"\.test_(f[1-9])_", tid)
            if m:
                feature_stats[m.group(1)]["total"] += 1
                feature_stats[m.group(1)]["failed"] += 1
        for tid, _ in res.skipped_list:
            m = re.search(r"\.test_(f[1-9])_", tid)
            if m:
                feature_stats[m.group(1)]["total"] += 1
                feature_stats[m.group(1)]["skipped"] += 1

    node_report = run_node_contract_tests() if args.tier == "all" else None

    overall_ok = (total_failed == 0 and total_errored == 0) and (
        node_report is None or node_report["returncode"] == 0
    )

    if args.json:
        payload = {
            "ok": overall_ok,
            "live_enabled": os.environ.get("MDS_RUN_LIVE") == "1",
            "python_totals": {
                "total": total_run,
                "passed": total_passed,
                "failed": total_failed,
                "errored": total_errored,
                "skipped": total_skipped,
            },
            "tiers": tier_reports,
            "features_tier1_tier2": feature_stats,
            "node_functions_contract": node_report,
        }
        print(json.dumps(payload, indent=2))
    else:
        print("=== micro-drama-studio E2E Report ===")
        print(f"Live mode: {'ON' if os.environ.get('MDS_RUN_LIVE') == '1' else 'OFF'}")
        print("\nPer-Tier Summary:")
        for tkey, trep in tier_reports.items():
            print(
                f"  {tkey}: total={trep['total']} pass={trep['passed']} "
                f"fail={trep['failed']} err={trep['errored']} skip={trep['skipped']}"
            )
            for item in trep["failures"]:
                short_id = item["id"].split(".")[-1]
                print(f"    [FAIL] {short_id}: {item['reason']}")
            for item in trep["skipped_details"]:
                short_id = item["id"].split(".")[-1]
                print(f"    [SKIP] {short_id}: {item['reason']}")

        if any(v["total"] > 0 for v in feature_stats.values()):
            print("\nPer-Feature Breakdown (Tier 1 + Tier 2):")
            for fkey, label in FEATURE_NAMES.items():
                st = feature_stats[fkey]
                if st["total"] > 0:
                    print(
                        f"  {label:46s} total={st['total']:2d} pass={st['passed']:2d} "
                        f"fail={st['failed']:2d} skip={st['skipped']:2d}"
                    )

        if node_report is not None:
            print(
                f"\nNode Contract Suite (functions_contract.test.mjs): "
                f"tests={node_report['tests']} pass={node_report['pass']} fail={node_report['fail']} "
                f"(rc={node_report['returncode']})"
            )

        print(
            f"\nPython Totals: total={total_run} pass={total_passed} "
            f"fail={total_failed} err={total_errored} skip={total_skipped}"
        )

    return 0 if overall_ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
