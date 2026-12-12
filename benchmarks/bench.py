#!/usr/bin/env python3
"""Benchmark: 3 modes x 3 scenarios x 5 seeds, averaged.

Writes benchmarks/results.json and prints a table.  Runs against the real
parliament core (protocol/chamber/system/agents/sim) -- no stubs.  Every
mode replays the identical arrival stream per seed, so differences are
governance, not luck.  Seeds are fixed and all results are reported,
including where legislated loses to fixed.
"""

import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from parliament.sim import MODES, SCENARIOS, run_simulation  # noqa: E402
from parliament.system import CLASSES  # noqa: E402

SEEDS = (1, 2, 3, 4, 5)
TICKS = 600


def run_benchmark(seeds=SEEDS, ticks=TICKS):
    rows = []
    for scenario in SCENARIOS:
        for mode in MODES:
            runs = [
                run_simulation(seed=seed, ticks=ticks, mode=mode, scenario=scenario)
                for seed in seeds
            ]
            n = len(runs)
            rows.append({
                "scenario": scenario,
                "mode": mode,
                "seeds": list(seeds),
                "ticks": ticks,
                "completed": sum(sum(r["completed"].values()) for r in runs) / n,
                "dropped": sum(sum(r["dropped"].values()) for r in runs) / n,
                "completion_ratio": {
                    cls: sum(r["completion_ratio"][cls] for r in runs) / n
                    for cls in CLASSES
                },
                "urgent_mean_wait": sum(r["urgent_mean_wait"] for r in runs) / n,
                "mean_wait": sum(r["mean_wait"] for r in runs) / n,
                "fairness": sum(r["fairness"] for r in runs) / n,
                "proposals": sum(r["proposals"] for r in runs) / n,
                "laws_enacted": sum(r["laws_enacted"] for r in runs) / n,
                "laws_expired": sum(r["laws_expired"] for r in runs) / n,
                "laws_repealed": sum(r["laws_repealed"] for r in runs) / n,
                "laws_superseded": sum(r["laws_superseded"] for r in runs) / n,
                "score": sum(r["score"] for r in runs) / n,
            })
    return rows


def main():
    rows = run_benchmark()
    out_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "results.json")
    with open(out_path, "w", encoding="utf-8") as handle:
        json.dump(
            {"seeds": list(SEEDS), "ticks": TICKS, "results": rows},
            handle, indent=2,
        )
        handle.write("\n")
    print("%-9s %-11s %9s %9s %9s %8s %8s" % (
        "scenario", "mode", "score", "urg_wait", "fairness", "compl.", "dropped"))
    for row in rows:
        print("%-9s %-11s %9.4f %9.2f %9.3f %8.0f %8.0f" % (
            row["scenario"], row["mode"], row["score"],
            row["urgent_mean_wait"], row["fairness"],
            row["completed"], row["dropped"]))
    print("wrote %s (averaged over seeds %s, %d ticks each)"
          % (out_path, list(SEEDS), TICKS))
    return 0


if __name__ == "__main__":
    sys.exit(main())
