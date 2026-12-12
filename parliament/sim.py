"""Simulation: legislated vs fixed vs no-rules over identical arrivals.

Modes:
- ``legislated``: starts from DEFAULT_RULES; every 25 ticks the five agents
  hold a session (propose, evidence, vote, close).  Laws carry a ~100-tick
  sunset, so a rule persists only if it is re-proposed and re-passed;
  expired laws fall back to the defaults.  ``expire_laws`` runs every tick.
- ``fixed``: hand-tuned rules for the whole run (FIXED_RULES below).
- ``no_rules``: equal priorities, no rate limits, no reserve.

Scenarios (arrival rates per tick, urgent/normal/bulk; capacity 30):
- ``stable``: 6/12/8 throughout (26 < 30, system keeps up).
- ``flood``: 6/12/30 throughout (bulk flood, 48 > 30).
- ``shifting``: quarters of the run -- normal 6/12/8, bulk flood 6/12/30,
  urgent surge 20/12/10, then normal arrivals with capacity halved to 15.

Arrivals are Poisson (Knuth's algorithm) from ``random.Random(seed)`` and
are generated once per (seed, scenario, ticks), so every mode replays the
identical arrival stream for a given seed.  Fully deterministic.

Score (exact definition)::

    score = total_completion_ratio
            - 0.01 * urgent_mean_wait
            - 0.5 * (1 - fairness)

where total_completion_ratio is completed/arrivals over all classes,
urgent_mean_wait is the mean wait of completed urgent requests (ticks),
and fairness is Jain's index over the per-class completion ratios.
"""

import math
import random

from parliament.agents import make_agents
from parliament.chamber import Parliament
from parliament.protocol import Vote
from parliament.system import CLASSES, DEFAULT_RULES, SharedSystem, jain

MODES = ("legislated", "fixed", "no_rules")
SCENARIOS = ("shifting", "stable", "flood")

BASE_CAPACITY = 30
SESSION_EVERY = 25

# Hand-tuned fixed rules: strong urgent priority + reserve, admission
# limits a little above the stable arrival rates.
FIXED_RULES = {
    "rate_limit.urgent": 18.0,
    "rate_limit.normal": 14.0,
    "rate_limit.bulk": 10.0,
    "priority.urgent": 5.0,
    "priority.normal": 2.0,
    "priority.bulk": 1.0,
    "reserve.urgent": 0.3,
}

NO_RULES = {
    "priority.urgent": 1.0,
    "priority.normal": 1.0,
    "priority.bulk": 1.0,
    "reserve.urgent": 0.0,
}


def _rates(scenario, tick, ticks):
    """(arrival rates dict, capacity) for one tick of a scenario."""
    if scenario == "stable":
        return {"urgent": 6, "normal": 12, "bulk": 8}, BASE_CAPACITY
    if scenario == "flood":
        return {"urgent": 6, "normal": 12, "bulk": 30}, BASE_CAPACITY
    # shifting: four quarters
    quarter = min(3, (4 * tick) // max(1, ticks))
    if quarter == 0:
        return {"urgent": 6, "normal": 12, "bulk": 8}, BASE_CAPACITY
    if quarter == 1:
        return {"urgent": 6, "normal": 12, "bulk": 30}, BASE_CAPACITY
    if quarter == 2:
        return {"urgent": 20, "normal": 12, "bulk": 10}, BASE_CAPACITY
    return {"urgent": 6, "normal": 12, "bulk": 8}, BASE_CAPACITY // 2


def _poisson(rng, lam):
    """Knuth's Poisson sampler; exact and deterministic for a seeded rng."""
    limit = math.exp(-lam)
    count = 0
    product = 1.0
    while True:
        product *= rng.random()
        if product <= limit:
            return count
        count += 1


def generate_arrivals(seed, ticks, scenario):
    """The arrival stream for (seed, scenario, ticks): list of dicts."""
    rng = random.Random(seed)
    stream = []
    for tick in range(ticks):
        rates, _capacity = _rates(scenario, tick, ticks)
        stream.append({cls: _poisson(rng, rates[cls]) for cls in CLASSES})
    return stream


def _metrics_window(records, system, parliament, tick, change_log):
    """Recent-window metrics the agents legislate from."""
    window = records[-SESSION_EVERY:]
    arrivals = {cls: sum(r["arrivals"][cls] for r in window) for cls in CLASSES}
    completed = {cls: sum(r["completed"][cls] for r in window) for cls in CLASSES}
    dropped = {cls: sum(r["dropped"][cls] for r in window) for cls in CLASSES}
    waits = {cls: [] for cls in CLASSES}
    for record in window:
        for cls, wait in record["waits"]:
            waits[cls].append(wait)
    ratios = {
        cls: (completed[cls] / arrivals[cls] if arrivals[cls] else 1.0)
        for cls in CLASSES
    }
    all_waits = [w for cls in CLASSES for w in waits[cls]]
    total_arrivals = sum(arrivals.values())
    recent_changes = {}
    for change_tick, key in change_log:
        if tick - change_tick <= 100:
            recent_changes[key] = recent_changes.get(key, 0) + 1
    return {
        "urgent_mean_wait": (
            sum(waits["urgent"]) / len(waits["urgent"]) if waits["urgent"] else 0.0
        ),
        "mean_wait": (sum(all_waits) / len(all_waits)) if all_waits else 0.0,
        "fairness": jain([min(1.0, ratios[cls]) for cls in CLASSES]),
        "completion_ratio": ratios,
        "dropped_ratio": (
            sum(dropped.values()) / total_arrivals if total_arrivals else 0.0
        ),
        "queue_lengths": system.queue_lengths,
        "recent_changes": recent_changes,
        "law_expiry": {law.key: law.expires_tick for law in parliament.active_laws(tick)},
    }


def _run_session(parliament, agents, metrics, tick, change_log, trace):
    """One legislative session: propose, evidence, vote, close each bill."""
    current = dict(DEFAULT_RULES)
    current.update(parliament.current_rules(tick))
    proposals = []
    seen = set()
    for agent in agents:
        proposal = agent.maybe_propose(metrics, current, tick)
        if proposal is None:
            continue
        signature = (proposal.key, proposal.value, proposal.action)
        if signature in seen:
            continue  # identical bill already tabled this session
        seen.add(signature)
        proposals.append(proposal)
    for proposal in proposals:
        parliament.propose(proposal)
        # Rules may have changed under earlier bills in this session.
        current = dict(DEFAULT_RULES)
        current.update(parliament.current_rules(tick))
        votes = {}
        for agent in agents:
            choice, evidence = agent.evaluate(proposal, metrics, current)
            if evidence is not None:
                parliament.submit_evidence(evidence)
            parliament.cast_vote(
                Vote(voter=agent.name, proposal_id=proposal.id,
                     choice=choice, weight=agent.weight, tick=tick)
            )
            votes[agent.name] = choice
        before = parliament.current_rules(tick).get(proposal.key)
        law = parliament.close_vote(proposal.id, tick)
        status = parliament.proposal_status(proposal.id)
        after = parliament.current_rules(tick).get(proposal.key)
        if status in ("enacted", "repealed") and before != after:
            change_log.append((tick, proposal.key))
        if trace is not None:
            trace.append({
                "tick": tick,
                "proposal": proposal.id,
                "author": proposal.author,
                "title": proposal.title,
                "key": proposal.key,
                "value": proposal.value,
                "action": proposal.action,
                "votes": votes,
                "status": status,
                "expires_tick": law.expires_tick if law is not None else None,
            })
    return len(proposals)


def _run(seed, ticks, mode, scenario, collect_trace=False):
    if mode not in MODES:
        raise ValueError("unknown mode: %r (expected one of %s)" % (mode, MODES))
    if scenario not in SCENARIOS:
        raise ValueError("unknown scenario: %r (expected one of %s)" % (scenario, SCENARIOS))
    if int(ticks) != ticks or ticks <= 0:
        raise ValueError("ticks must be a positive integer")

    arrivals_stream = generate_arrivals(seed, ticks, scenario)
    system = SharedSystem(capacity=BASE_CAPACITY)

    parliament = None
    agents = []
    if mode == "legislated":
        parliament = Parliament(quorum=0.6, threshold=0.5)
        agents = make_agents()
        for agent in agents:
            parliament.register_member(agent.name, weight=agent.weight)

    records = []
    trace = [] if collect_trace else None
    expiries = []
    change_log = []
    proposals_made = 0
    laws_expired = 0

    for tick in range(ticks):
        _rates_now, capacity = _rates(scenario, tick, ticks)
        system.capacity = capacity
        if mode == "legislated":
            expired = parliament.expire_laws(tick)
            laws_expired += len(expired)
            if collect_trace:
                expiries.extend(
                    {"tick": tick, "law": law.id, "key": law.key} for law in expired
                )
            if tick > 0 and tick % SESSION_EVERY == 0:
                metrics = _metrics_window(records, system, parliament, tick, change_log)
                proposals_made += _run_session(
                    parliament, agents, metrics, tick, change_log, trace
                )
            rules = dict(DEFAULT_RULES)
            rules.update(parliament.current_rules(tick))
        elif mode == "fixed":
            rules = dict(FIXED_RULES)
        else:
            rules = dict(NO_RULES)
        arrivals = arrivals_stream[tick]
        result = system.step(tick, arrivals, rules)
        result["arrivals"] = dict(arrivals)
        records.append(result)

    arrivals_total = {cls: sum(r["arrivals"][cls] for r in records) for cls in CLASSES}
    completed = {cls: sum(r["completed"][cls] for r in records) for cls in CLASSES}
    dropped = {cls: sum(r["dropped"][cls] for r in records) for cls in CLASSES}
    waits = {cls: [] for cls in CLASSES}
    for record in records:
        for cls, wait in record["waits"]:
            waits[cls].append(wait)
    ratios = {
        cls: (completed[cls] / arrivals_total[cls] if arrivals_total[cls] else 1.0)
        for cls in CLASSES
    }
    all_waits = [w for cls in CLASSES for w in waits[cls]]
    urgent_mean_wait = (
        sum(waits["urgent"]) / len(waits["urgent"]) if waits["urgent"] else 0.0
    )
    mean_wait = sum(all_waits) / len(all_waits) if all_waits else 0.0
    fairness = jain([ratios[cls] for cls in CLASSES])
    total_arrivals = sum(arrivals_total.values())
    total_ratio = sum(completed.values()) / total_arrivals if total_arrivals else 1.0
    score = total_ratio - 0.01 * urgent_mean_wait - 0.5 * (1.0 - fairness)

    laws_enacted = laws_repealed = laws_superseded = 0
    if parliament is not None:
        for event in parliament.history:
            kind = event.get("event")
            if kind == "enacted":
                laws_enacted += 1
            elif kind == "repealed":
                laws_repealed += 1
            elif kind == "superseded":
                laws_superseded += 1

    result = {
        "mode": mode,
        "scenario": scenario,
        "seed": seed,
        "ticks": ticks,
        "arrivals": arrivals_total,
        "completed": completed,
        "dropped": dropped,
        "completion_ratio": ratios,
        "urgent_mean_wait": urgent_mean_wait,
        "mean_wait": mean_wait,
        "fairness": fairness,
        "proposals": proposals_made,
        "laws_enacted": laws_enacted,
        "laws_expired": laws_expired,
        "laws_repealed": laws_repealed,
        "laws_superseded": laws_superseded,
        "score": score,
    }
    if collect_trace:
        result["trace"] = trace
        result["expiries"] = expiries
        result["final_rules"] = (
            parliament.current_rules(ticks) if parliament is not None else {}
        )
    return result


def run_simulation(seed=42, ticks=600, mode="legislated", scenario="shifting"):
    """Run one simulation; see module docstring for the score definition."""
    return _run(seed, ticks, mode, scenario, collect_trace=False)
