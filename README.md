# Agent Parliament

Agents legislate. Programmatic agents propose rules for a shared system,
debate with evidence, vote under quorum — and every law carries a sunset
clause, so bad laws expire unless they can win again.

**Live demo:** https://geltraxgt.github.io/agent-parliament/
**Specification:** [SPEC.md](SPEC.md) (RFC-style, explicitly not an IETF document)

![Parliament floor](docs/screenshots/demo.png)
![Sessions, votes and sunsets](docs/screenshots/parliament.gif)

## The idea

A shared server serves three request classes — `urgent`, `normal`, `bulk` —
with fixed capacity per tick. Five programmatic members sit in parliament,
each speaking for a constituency: **urgent-advocate**, **bulk-advocate**,
**fairness**, **efficiency**, and **stability** (which opposes churn).

Every 25 ticks parliament sits. Members propose rule changes from a fixed
registry of seven governable keys (`rate_limit.*`, `priority.*`,
`reserve.urgent`), submit evidence citing observed metrics, and vote.
Quorum is 60% of registered weight (abstentions count toward quorum, not
toward the decisive denominator); a proposal passes when yes strictly
exceeds 50% of yes+no weight. Tallies use **registered** member weight —
a vote claiming more weight still counts for its registered weight, so
weight cannot be spoofed.

Enacted laws take effect immediately, supersede older laws on the same key,
can be repealed early by vote, and **sunset after ~100 ticks** unless
re-proposed and re-passed. Nothing is permanent.

## Benchmark (real run, `benchmarks/results.json`)

Seeds 1–5 averaged, 600 ticks each, identical arrival stream across modes.
Score = total completion ratio − 0.01·urgent mean wait − 0.5·(1 − fairness),
fairness = Jain index over per-class completion ratios.

| scenario | mode | score | urgent wait | fairness | completed | dropped |
|---|---|---:|---:|---:|---:|---:|
| shifting | **legislated** | **0.6558** | 2.22 | 0.936 | 15,111 | 3,665 |
| shifting | fixed | 0.6515 | 0.00 | 0.927 | 14,640 | 4,139 |
| shifting | no_rules | 0.3325 | 37.45 | 0.988 | 15,171 | 0 |
| stable | **legislated** | **0.9996** | 0.00 | 1.000 | 15,631 | 0 |
| stable | fixed | 0.9584 | 0.00 | 0.999 | 14,991 | 644 |
| stable | no_rules | 0.9996 | 0.01 | 1.000 | 15,631 | 0 |
| flood | **legislated** | **0.5730** | 0.00 | 0.916 | 17,708 | 10,956 |
| flood | fixed | 0.5003 | 0.00 | 0.863 | 16,376 | 12,411 |
| flood | no_rules | 0.5704 | 0.01 | 0.890 | 18,000 | 0 |

Shifting conditions cycle normal → bulk flood → urgent surge → capacity
halved. Honest reading: legislation edges out hand-tuned fixed rules under
shifting and flood conditions because it adapts — fixed rules keep dropping
traffic they were tuned for a different world to drop. But it pays a
reaction lag: urgent mean wait 2.22 ticks under shifting vs fixed's 0.00,
because parliament only sits every 25 ticks. No-rules is the fairest under
shifting (0.988) and completes the most — while urgent traffic waits 37
ticks. Under stable conditions legislated merely ties no-rules; when
nothing changes, governing adds nothing. Seeds are fixed (1–5), nothing
cherry-picked.

Demo run (seed 42, shifting): 34 proposals, 19 enacted, 5 expired by
sunset, 1 repealed, 10 superseded.

## Run it

```bash
python3 -m parliament.cli demo    # one legislated run, session by session
python3 -m parliament.cli bench   # modes x scenarios as JSON
python3 benchmarks/bench.py       # regenerate benchmarks/results.json
python3 -m unittest discover -s tests -v
```

Python 3.10+ standard library only. No LLM anywhere: members are
deterministic constituency logic, evidence cites real observed metrics.

## Layout

- `parliament/protocol.py` — Proposal / Evidence / Vote / Law, rule registry
- `parliament/chamber.py` — membership, debate, voting, sunset/repeal/supersede
- `parliament/system.py` — the shared system being governed
- `parliament/agents.py` — the five constituencies
- `parliament/sim.py` — legislated / fixed / no-rules simulation
- `web/` — self-contained parliament-floor demo (in-browser simulation)
- `SPEC.md` — the governance protocol, specified

## Honest limits

Programmatic agents with hand-written constituency logic — a toy polity,
not evidence about real multi-agent governance. No identity, transport, or
authentication in v1: member identity is a string, so Sybil members, vote
buying, evidence fabrication, and constituency capture are discussed in
SPEC.md, not solved. Arrivals are synthetic Poisson streams; the score
composite is a chosen weighting, not a law of nature. Sunset and repeal
bound the damage of a bad law; they do not prevent one passing.

## Future work

Signed proposals/votes and member admission, evidence verification against
shared metric logs, supermajority keys (constitutional rules), filibuster /
session-time budgets, multi-chamber federation, and a second implementation
against SPEC.md.

MIT licensed. Part of the Crazy Concepts series by GeltraxGT.
