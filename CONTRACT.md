# Agent Parliament — Build Contract (binding)

GeltraxGT only. Python stdlib only. Programmatic agents, no LLM.
No backdating, no farming. Real PRs/issues only. MIT.

## Idea
Agents legislate over a shared system. Programmatic agents propose rules
(rate limits, priority weights, capacity reserves), debate with evidence
(observed metrics), vote under quorum + threshold rules, and enacted laws
take effect on the shared system. Every law carries a sunset clause: it
expires unless re-proposed and re-passed, and a repeal proposal can kill a
bad law early. Governance as a protocol.

## Shared system being governed
Three request classes — `urgent`, `normal`, `bulk` — queue for a server with
fixed capacity per tick. Governable rule keys (exact set):
- `rate_limit.urgent|normal|bulk` — max admissions per tick for the class (>= 1)
- `priority.urgent|normal|bulk` — service weight (> 0)
- `reserve.urgent` — fraction of capacity reserved for urgent first (0..0.9)

## Protocol core (Slice A, exact API)
`parliament/protocol.py`:
- `RuleKind` enum (str): RATE_LIMIT, PRIORITY_WEIGHT, RESERVE.
  `kind_for_key(key) -> RuleKind`; ValueError for unknown key.
  `RULE_KEYS` tuple of the 7 keys above. `validate_rule_value(key, value)`
  enforces the ranges above (ValueError otherwise).
- `Proposal` frozen dataclass: id, author, title, key, value (float),
  rationale, sunset_ticks (int > 0), tick (int >= 0), action ("enact"|"repeal",
  default "enact"). Validation: non-empty id/author/title, key in RULE_KEYS,
  value valid for key (for repeal, value is ignored but must still be a float),
  sunset_ticks > 0. `rule_kind` property via kind_for_key.
- `Evidence` frozen dataclass: id, author, proposal_id, stance
  ("support"|"oppose"), metric (non-empty str), observed (float),
  strength float in [0,1], note="", tick=0.
- `Vote` frozen dataclass: voter, proposal_id, choice ("yes"|"no"|"abstain"),
  weight float > 0 (default 1.0), tick=0.
- `Law` dataclass: id (== proposal id), key, value, author, title,
  enacted_tick, expires_tick, status ("active"|"expired"|"repealed"|"superseded"),
  votes_for, votes_against (weighted floats).
- Factory helpers `make_proposal(...)`, `make_evidence(...)` with generated
  unique ids when id=None.

`parliament/chamber.py`:
- `Parliament(quorum=0.6, threshold=0.5)`; 0<quorum<=1, 0<=threshold<1.
- `register_member(name, weight=1.0)` (weight>0, duplicate -> ValueError);
  `members` property -> dict copy; `total_weight` property.
- `propose(proposal)` — author must be a member, id unique, else ValueError.
- `submit_evidence(evidence)` — author member, proposal exists and is open
  (not yet decided), else ValueError.
- `debate_score(proposal_id) -> float` — sum(strength) support minus oppose.
- `cast_vote(vote)` — voter member, proposal open, one vote per voter per
  proposal (duplicate -> ValueError). Vote weight in the tally is the
  member's registered weight, NOT vote.weight (vote.weight is advisory;
  document this — prevents weight spoofing).
- `close_vote(proposal_id, tick) -> Law | None`:
  - quorum: (weight of members who voted, incl. abstain) / total_weight
    >= quorum, else proposal fails (recorded, returns None).
  - passes iff yes_weight / (yes_weight + no_weight) > threshold
    (abstentions excluded from denominator; no yes+no votes -> fails).
  - On enact-pass: creates Law expiring at tick + sunset_ticks; any active
    law on the same key becomes "superseded". Returns the Law.
  - On repeal-pass: active law on that key (if any) becomes "repealed";
    returns that Law (or None if there was no active law — still a passed
    vote, record it).
  - Closing an already-decided proposal -> ValueError.
- `expire_laws(tick) -> list[Law]` — active laws with expires_tick <= tick
  become "expired"; returns them. Called lazily by current_rules too.
- `active_laws(tick) -> tuple[Law, ...]`, `current_rules(tick) -> dict`
  (key -> value from active laws; keys with no active law are absent).
- `proposal_status(proposal_id) -> str`: "open"|"enacted"|"rejected"|"repealed".
- `history` property -> tuple of event dicts {tick, event, ...} in order:
  events: member, proposal, evidence, vote, enacted, rejected, repealed,
  superseded, expired. Deterministic.

## Simulation (Slice B)
`parliament/system.py`:
- `DEFAULT_RULES` dict: no rate limits (use large value e.g. 10**9? NO —
  absent key = unlimited; DEFAULT_RULES = {priority.urgent:3, priority.normal:2,
  priority.bulk:1, reserve.urgent:0.0}).
- `SharedSystem(capacity=30)`: queues per class (store arrival tick per
  request; simple list/deque of ints). `step(tick, arrivals: dict, rules: dict)
  -> dict` with keys: admitted, dropped, completed (dicts per class),
  waits (list of (class, wait) for completed), queue_lengths.
  Admission: per class up to rate_limit if present, excess dropped.
  Service: reserve.urgent fraction of capacity serves urgent first; remaining
  capacity split by priority weights (largest-remainder, deterministic),
  unused share redistributed to backlogged classes (work-conserving).
- `jain(values) -> float` fairness index; empty/all-zero -> 1.0.

`parliament/agents.py`:
- Five programmatic members with distinct constituencies, e.g. names/roles:
  "urgent-advocate", "bulk-advocate", "fairness", "efficiency", "stability"
  (weights may differ slightly; document). Each has:
  - `maybe_propose(metrics_window, current_rules, tick) -> Proposal | None`
    based on observed recent metrics (urgent wait high -> propose
    rate_limit.bulk down / reserve.urgent up; bulk completion ratio low ->
    priority.bulk up; drops high -> rate limits; stability opposes churn:
    proposes repeal of a law whose key recently changed often, or longer
    sunsets). Deterministic given inputs.
  - `evaluate(proposal, metrics_window, current_rules) -> (choice, evidence|None)`
    scoring by constituency interest; evidence cites a real observed metric.
- No randomness inside agents except via a passed-in random.Random if needed;
  prefer deterministic thresholds.

`parliament/sim.py`:
- `run_simulation(seed=42, ticks=600, mode="legislated", scenario="shifting")
  -> dict` modes: "legislated" | "fixed" | "no_rules";
  scenarios: "shifting" | "stable" | "flood".
  - shifting phases (quarters of ticks): normal, bulk flood, urgent surge,
    capacity drop (capacity halved in last quarter — implement via system
    capacity change).
  - fixed: sensible hand-tuned rules all run (document them).
  - no_rules: equal priorities, no limits, no reserve.
  - legislated: starts from DEFAULT_RULES; session every 25 ticks: agents
    propose (max one per agent), evidence submitted, all vote, close_vote;
    laws expire by sunset (proposals use sunset ~100 ticks) and must be
    re-passed to persist; expire_laws each tick.
  - Arrivals: seeded Poisson-ish (random.Random; Knuth or normal approx —
    document). Same seed -> identical arrival stream across modes (generate
    arrivals once per (seed, scenario, ticks), replay per mode).
  - Returns dict: mode, scenario, seed, ticks, completed, dropped,
    completion_ratio per class, urgent_mean_wait, mean_wait, fairness
    (Jain over per-class completion ratios), proposals, laws_enacted,
    laws_expired, laws_repealed, laws_superseded, score.
    score: documented composite, e.g. completion_ratio_total
    - 0.01*urgent_mean_wait - 0.5*(1-fairness); define exactly in docstring.
  - Deterministic per seed.
- `parliament/cli.py`: `python3 -m parliament.cli demo|bench`;
  demo prints one legislated run trace (sessions, proposals, votes, laws,
  expiries); bench prints table JSON (3 modes x shifting + stable).
  Exit 0 ok, 2 usage, 1 error.
- `benchmarks/bench.py`: runs modes x scenarios (shifting, stable, flood),
  multiple seeds (e.g. 5) averaged, writes benchmarks/results.json, prints
  table. Must run against the real core (no stubs in final results).

## Spec + demo (Slice C)
- `SPEC.md` RFC-style (explicitly not IETF): message types + field tables
  (Proposal/Evidence/Vote/Law), rule key registry, debate, quorum/threshold,
  sunset + repeal + supersede semantics, weight-spoofing defence, security
  considerations (vote buying, Sybil members, proposal spam, capture by one
  constituency, evidence fabrication), honest limits (programmatic agents,
  toy polity, no identity/transport/auth in v1).
- `web/index.html` + `web/parliament.css` + `web/parliament.js`:
  self-contained, no external resources; parliament floor: five agent seats,
  current proposal card, evidence for/against, vote tally animating,
  law book with sunset countdowns, shared-system metrics (queues, waits,
  fairness) under shifting conditions; mode toggle legislated/fixed/no-rules
  with comparison counters; step/play/reset; loading state; reduced-motion +
  keyboard support; status in words not colour alone; honest label:
  in-browser simulation mirroring the protocol rules, programmatic agents,
  no LLM.
- `tests/test_web_contract.py`: files exist, no external URLs, labels present.

## Ownership
- Slice A (issue #1): parliament/protocol.py, parliament/chamber.py,
  tests/test_protocol.py, tests/test_chamber.py
- Slice B (issue #2): parliament/system.py, parliament/agents.py,
  parliament/sim.py, parliament/cli.py, benchmarks/bench.py,
  tests/test_system.py, tests/test_sim.py. Depends only on Slice A API above.
  If Slice A not yet merged, code against this contract; do not stub in
  committed benchmark results.
- Slice C (issue #3): SPEC.md, web/*, tests/test_web_contract.py
- Integration (coordinator): README.md, index.html, benchmarks/results.json,
  docs/screenshots/*, favicon. Workers do not edit README/index.html.

## Workflow
Clone https://github.com/GeltraxGT/agent-parliament.git to your assigned dir.
Branch slice-a|slice-b|slice-c. git config user.name GeltraxGT,
user.email 88043201+GeltraxGT@users.noreply.github.com.
Commit, push branch via:
  python3 ~/workspace/ci-healer-tools/api_push.py <clone> <branch> agent-parliament
Create PR via API (sys.path ~/workspace/custom-connectors/custom.github-geltraxgt/bin;
from backfill import api; POST /repos/GeltraxGT/agent-parliament/pulls).
PR body: Closes #N, summary, tests run.
Do NOT merge your own PR. Coordinator merges after green CI.
Never read/print/commit credentials. Plain git push never works for GT;
use api_push. No backdating.
