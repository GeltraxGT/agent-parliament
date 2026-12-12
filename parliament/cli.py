"""Command line: ``python3 -m parliament.cli demo|bench``.

- ``demo``: one legislated run under shifting conditions, printing each
  session's proposals, votes, enacted/rejected/repealed laws and expiries,
  then the final metrics.  Programmatic agents, no LLM.
- ``bench``: JSON table of the three modes on shifting + stable.

Exit codes: 0 ok, 2 usage error, 1 runtime error.
"""

import json
import sys

from parliament.sim import MODES, _run, run_simulation

USAGE = "usage: python3 -m parliament.cli demo|bench"


def _demo():
    result = _run(42, 600, "legislated", "shifting", collect_trace=True)
    print("Agent Parliament demo: legislated, shifting conditions, seed 42")
    print("(programmatic agents, no LLM; laws sunset after ~100 ticks)")
    current_tick = None
    for entry in result["trace"]:
        if entry["tick"] != current_tick:
            current_tick = entry["tick"]
            print("\nSession at tick %d:" % current_tick)
        votes = ", ".join(
            "%s=%s" % (name, choice) for name, choice in entry["votes"].items()
        )
        print(
            "  %s proposes %s %s=%g (%s)"
            % (entry["author"], entry["action"], entry["key"], entry["value"], entry["title"])
        )
        print("    votes: %s" % votes)
        if entry["status"] == "enacted":
            print("    -> enacted, expires at tick %s" % entry["expires_tick"])
        else:
            print("    -> %s" % entry["status"])
    if result["expiries"]:
        print("\nLaw expiries (sunset):")
        for expiry in result["expiries"]:
            print("  tick %d: %s (%s) expired" % (expiry["tick"], expiry["law"], expiry["key"]))
    print("\nFinal rules in force: %s" % (result["final_rules"] or "defaults only"))
    print(
        "completed=%s dropped=%s" % (result["completed"], result["dropped"])
    )
    print(
        "completion_ratio=%s"
        % {cls: round(v, 3) for cls, v in result["completion_ratio"].items()}
    )
    print(
        "urgent_mean_wait=%.2f mean_wait=%.2f fairness=%.3f score=%.4f"
        % (result["urgent_mean_wait"], result["mean_wait"],
           result["fairness"], result["score"])
    )
    print(
        "proposals=%d enacted=%d expired=%d repealed=%d superseded=%d"
        % (result["proposals"], result["laws_enacted"], result["laws_expired"],
           result["laws_repealed"], result["laws_superseded"])
    )
    return 0


def _bench():
    rows = []
    for scenario in ("shifting", "stable"):
        for mode in MODES:
            result = run_simulation(seed=42, ticks=600, mode=mode, scenario=scenario)
            rows.append({
                "scenario": scenario,
                "mode": mode,
                "seed": result["seed"],
                "ticks": result["ticks"],
                "completed": sum(result["completed"].values()),
                "dropped": sum(result["dropped"].values()),
                "completion_ratio": {
                    cls: round(v, 4) for cls, v in result["completion_ratio"].items()
                },
                "urgent_mean_wait": round(result["urgent_mean_wait"], 3),
                "mean_wait": round(result["mean_wait"], 3),
                "fairness": round(result["fairness"], 4),
                "proposals": result["proposals"],
                "laws_enacted": result["laws_enacted"],
                "laws_expired": result["laws_expired"],
                "laws_repealed": result["laws_repealed"],
                "laws_superseded": result["laws_superseded"],
                "score": round(result["score"], 4),
            })
    print(json.dumps(rows, indent=2))
    return 0


def main(argv=None):
    args = list(sys.argv[1:] if argv is None else argv)
    if len(args) != 1 or args[0] not in ("demo", "bench"):
        print(USAGE, file=sys.stderr)
        return 2
    try:
        return _demo() if args[0] == "demo" else _bench()
    except Exception as exc:  # noqa: BLE001 - CLI boundary, exit 1 per contract
        print("error: %s" % exc, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
