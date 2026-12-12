"""Five programmatic parliament members.  No LLM, no randomness.

Each agent represents a constituency and acts on observed metrics only:

- ``urgent-advocate`` (weight 1.1) -- urgent latency above all.
- ``bulk-advocate``   (weight 1.1) -- bulk throughput / admissions.
- ``fairness``        (weight 1.0) -- equal per-class completion ratios.
- ``efficiency``      (weight 1.0) -- admission control, no wasted queueing.
- ``stability``       (weight 0.9) -- opposes churn; repeals thrashing laws.

Weights differ only slightly so no single constituency can pass or block a
law alone under the default quorum/threshold.

``metrics_window`` is a dict of recent observed metrics (the simulation
builds one per session); a list of per-tick step dicts is also accepted and
aggregated.  Recognised keys, all optional: ``urgent_mean_wait``,
``mean_wait``, ``fairness``, ``completion_ratio`` (per class),
``dropped_ratio``, ``queue_lengths`` (per class), ``recent_changes``
(rule key -> number of value changes in the recent past) and ``law_expiry``
(rule key -> tick the active law expires).  Every Evidence an agent submits
cites one of these observed values.
"""

from parliament.protocol import Evidence, Proposal
from parliament.system import CLASSES, DEFAULT_RULES, jain

SUNSET_TICKS = 100

# Baseline a rule is compared against when judging a renewal/repeal: the
# default priority, no reserve, and a notional generous rate limit.
_BASELINE = {
    "priority.urgent": DEFAULT_RULES["priority.urgent"],
    "priority.normal": DEFAULT_RULES["priority.normal"],
    "priority.bulk": DEFAULT_RULES["priority.bulk"],
    "reserve.urgent": 0.0,
    "rate_limit.urgent": 15.0,
    "rate_limit.normal": 15.0,
    "rate_limit.bulk": 15.0,
}

# Valid fallback values for repeal proposals (value is ignored on repeal,
# but must still be a valid float for the key).
_REPEAL_VALUE = {
    "rate_limit.urgent": 15.0,
    "rate_limit.normal": 15.0,
    "rate_limit.bulk": 15.0,
    "priority.urgent": DEFAULT_RULES["priority.urgent"],
    "priority.normal": DEFAULT_RULES["priority.normal"],
    "priority.bulk": DEFAULT_RULES["priority.bulk"],
    "reserve.urgent": 0.0,
}


def _normalise(metrics_window):
    """Return a metrics dict from a dict or a list of step dicts."""
    if metrics_window is None:
        return {}
    if isinstance(metrics_window, dict):
        return dict(metrics_window)
    # List of per-tick records: aggregate completed/dropped/waits.
    completed = {cls: 0 for cls in CLASSES}
    dropped = {cls: 0 for cls in CLASSES}
    arrivals = {cls: 0 for cls in CLASSES}
    waits = {cls: [] for cls in CLASSES}
    queue_lengths = {cls: 0 for cls in CLASSES}
    for record in metrics_window:
        for cls in CLASSES:
            completed[cls] += record.get("completed", {}).get(cls, 0)
            dropped[cls] += record.get("dropped", {}).get(cls, 0)
            arrivals[cls] += record.get("arrivals", {}).get(cls, 0)
        for cls, wait in record.get("waits", []):
            waits[cls].append(wait)
        queue_lengths = dict(record.get("queue_lengths", queue_lengths))
    ratios = {
        cls: (completed[cls] / arrivals[cls] if arrivals[cls] else 1.0)
        for cls in CLASSES
    }
    urgent_waits = waits["urgent"]
    all_waits = [w for cls in CLASSES for w in waits[cls]]
    total_arrivals = sum(arrivals.values())
    return {
        "urgent_mean_wait": (sum(urgent_waits) / len(urgent_waits)) if urgent_waits else 0.0,
        "mean_wait": (sum(all_waits) / len(all_waits)) if all_waits else 0.0,
        "fairness": jain([min(1.0, ratios[cls]) for cls in CLASSES]),
        "completion_ratio": ratios,
        "dropped_ratio": (sum(dropped.values()) / total_arrivals) if total_arrivals else 0.0,
        "queue_lengths": queue_lengths,
    }


def _get(metrics, key, default=0.0):
    value = metrics.get(key, default)
    return default if value is None else value


def _ratio(metrics, cls):
    return float(metrics.get("completion_ratio", {}).get(cls, 1.0))


def _queue(metrics, cls):
    return float(metrics.get("queue_lengths", {}).get(cls, 0))


class Agent:
    """Base class: constituency scoring shared by the five members."""

    name = "agent"
    weight = 1.0
    # Preference for *increasing* each rule key (negative = prefers decrease).
    preferences = {}

    def __init__(self, name=None, weight=None):
        if name is not None:
            self.name = name
        if weight is not None:
            self.weight = weight

    # -- proposal helpers -------------------------------------------------
    def _needed(self, key, target, current_rules, metrics, tick):
        """True if enacting ``key=target`` changes anything, or renews a
        law that expires before the next-but-one session."""
        current = current_rules.get(key)
        if current is None or abs(float(current) - float(target)) > 1e-9:
            return True
        expiry = metrics.get("law_expiry", {}).get(key)
        return expiry is not None and expiry <= tick + 25

    def _propose(self, key, target, title, rationale, tick, action="enact"):
        return Proposal(
            id="%s-%d-%s-%s" % (self.name, tick, action, key.replace(".", "-")),
            author=self.name,
            title=title,
            key=key,
            value=float(target),
            rationale=rationale,
            sunset_ticks=SUNSET_TICKS,
            tick=int(tick),
            action=action,
        )

    def _first_needed(self, candidates, current_rules, metrics, tick):
        for key, target, title, rationale in candidates:
            if self._needed(key, target, current_rules, metrics, tick):
                return self._propose(key, target, title, rationale, tick)
        return None

    def maybe_propose(self, metrics_window, current_rules, tick):
        raise NotImplementedError

    # -- evaluation --------------------------------------------------------
    def _score(self, proposal, metrics, current_rules):
        """Constituency score: >0 support, <0 oppose (before thresholds)."""
        key = proposal.key
        current = current_rules.get(key)
        if proposal.action == "repeal":
            # Repeal moves the rule back to its baseline.
            target = _BASELINE[key]
            start = float(current) if current is not None else _BASELINE[key]
        else:
            target = float(proposal.value)
            start = float(current) if current is not None else _BASELINE[key]
        delta = target - start
        scale = max(1.0, abs(start), abs(target))
        magnitude = min(1.0, abs(delta) / scale) if delta else 0.0
        if delta == 0.0:
            # Renewal of the status quo: judge the rule against baseline.
            direction = 1.0 if start > _BASELINE[key] else (-1.0 if start < _BASELINE[key] else 0.0)
            magnitude = 0.5 if direction else 0.0
        else:
            direction = 1.0 if delta > 0 else -1.0
        preference = self._preference(key, metrics, target)
        return preference * direction * (0.35 + 0.65 * magnitude), magnitude

    def _preference(self, key, metrics, target):
        return float(self.preferences.get(key, 0.0))

    def _evidence_metric(self, proposal, metrics):
        """Pick a real observed metric relevant to this proposal."""
        key = proposal.key
        if key == "reserve.urgent" or key == "priority.urgent":
            return "urgent_mean_wait", float(_get(metrics, "urgent_mean_wait"))
        if key.startswith("rate_limit."):
            cls = key.split(".", 1)[1]
            if _queue(metrics, cls) > 0:
                return "queue_length." + cls, _queue(metrics, cls)
            return "dropped_ratio", float(_get(metrics, "dropped_ratio"))
        if key.startswith("priority."):
            cls = key.split(".", 1)[1]
            return "completion_ratio." + cls, _ratio(metrics, cls)
        return "fairness", float(_get(metrics, "fairness", 1.0))

    def evaluate(self, proposal, metrics_window, current_rules):
        """Return ``(choice, evidence)`` with choice yes/no/abstain."""
        metrics = _normalise(metrics_window)
        current_rules = dict(current_rules or {})
        if proposal.author == self.name:
            choice, strength = "yes", 0.8
        else:
            score, _magnitude = self._score(proposal, metrics, current_rules)
            if score > 0.15:
                choice = "yes"
            elif score < -0.15:
                choice = "no"
            else:
                choice = "abstain"
            strength = min(0.95, max(0.3, abs(score)))
        metric, observed = self._evidence_metric(proposal, metrics)
        evidence = Evidence(
            id="ev-%s-%s" % (self.name, proposal.id),
            author=self.name,
            proposal_id=proposal.id,
            stance="support" if choice == "yes" else "oppose",
            metric=metric,
            observed=float(observed),
            strength=float(strength),
            note="%s observed %s=%.3f" % (self.name, metric, observed),
            tick=int(getattr(proposal, "tick", 0)),
        )
        # Abstainers file no evidence: they have no stance to support.
        return choice, (None if choice == "abstain" else evidence)


class UrgentAdvocate(Agent):
    name = "urgent-advocate"
    weight = 1.1
    preferences = {
        "reserve.urgent": 2.0,
        "priority.urgent": 2.0,
        "priority.normal": -0.5,
        "priority.bulk": -1.0,
        "rate_limit.urgent": 1.5,
        "rate_limit.normal": -0.5,
        "rate_limit.bulk": -1.5,
    }

    def maybe_propose(self, metrics_window, current_rules, tick):
        metrics = _normalise(metrics_window)
        current_rules = dict(current_rules or {})
        wait = float(_get(metrics, "urgent_mean_wait"))
        if wait <= 3.0 and _queue(metrics, "urgent") <= 30:
            return None
        return self._first_needed(
            [
                ("reserve.urgent", 0.5, "Reserve 50% of capacity for urgent",
                 "urgent_mean_wait=%.2f ticks" % wait),
                ("priority.urgent", 5.0, "Raise urgent priority weight to 5",
                 "urgent_mean_wait=%.2f ticks" % wait),
                ("rate_limit.bulk", 8.0, "Limit bulk admissions to 8/tick",
                 "bulk queue=%.0f while urgent waits %.2f" % (_queue(metrics, "bulk"), wait)),
            ],
            current_rules, metrics, tick,
        )


class BulkAdvocate(Agent):
    name = "bulk-advocate"
    weight = 1.1
    preferences = {
        "reserve.urgent": -1.5,
        "priority.urgent": -1.0,
        "priority.normal": -0.5,
        "priority.bulk": 2.0,
        "rate_limit.urgent": -0.5,
        "rate_limit.normal": 0.5,
        "rate_limit.bulk": 1.5,
    }

    def maybe_propose(self, metrics_window, current_rules, tick):
        metrics = _normalise(metrics_window)
        current_rules = dict(current_rules or {})
        ratio = _ratio(metrics, "bulk")
        if ratio >= 0.5 and _queue(metrics, "bulk") <= 80:
            return None
        candidates = [
            ("priority.bulk", 2.0, "Raise bulk priority weight to 2",
             "bulk completion_ratio=%.3f" % ratio),
        ]
        if "rate_limit.bulk" in current_rules:
            # Only a real limit can be raised; proposing 14 against no
            # limit would impose one, the opposite of this constituency.
            candidates.append(
                ("rate_limit.bulk", 14.0, "Raise bulk admission limit to 14/tick",
                 "bulk completion_ratio=%.3f" % ratio)
            )
        return self._first_needed(candidates, current_rules, metrics, tick)


class FairnessAgent(Agent):
    name = "fairness"
    weight = 1.0
    preferences = {}

    def _preference(self, key, metrics, target):
        # Severe urgent latency is itself unfair: urgent requests are the
        # ones that cannot wait, whatever the completion ratios say.
        if float(_get(metrics, "urgent_mean_wait")) > 5.0:
            if key in ("reserve.urgent", "priority.urgent"):
                return 1.5
            if key.startswith("priority."):
                return -1.0
        ratios = {cls: _ratio(metrics, cls) for cls in CLASSES}
        lowest = min(CLASSES, key=lambda cls: ratios[cls])
        highest = max(CLASSES, key=lambda cls: ratios[cls])
        if key == "reserve.urgent":
            pref = 1.0 if lowest == "urgent" else -1.0
            if target > 0.5:
                pref -= 1.5  # extreme reserve starves the other classes
            return pref
        cls = key.split(".", 1)[1]
        if key.startswith("priority."):
            pref = 1.5 if cls == lowest else (-1.0 if cls == highest else 0.0)
            if target > 5.0:
                pref -= 1.0
            return pref
        # Admission control on a class whose queue is already enormous
        # does not reduce its completions; it only stops the backlog
        # from crowding out later phases.  That is fair.
        if _queue(metrics, cls) > 100:
            return -1.0
        # Rate limits: restraining the dominant class is fair, restraining
        # the worst-served class is not.
        pref = -1.0 if cls == highest else (1.0 if cls == lowest else 0.0)
        if target < 4.0:
            pref -= 1.0  # near-total exclusion is never fair
        return pref

    def maybe_propose(self, metrics_window, current_rules, tick):
        metrics = _normalise(metrics_window)
        current_rules = dict(current_rules or {})
        fairness = float(_get(metrics, "fairness", 1.0))
        ratios = {cls: _ratio(metrics, cls) for cls in CLASSES}
        lowest = min(CLASSES, key=lambda cls: ratios[cls])
        if fairness >= 0.85:
            if float(current_rules.get("reserve.urgent", 0.0)) > 0.5:
                return self._first_needed(
                    [("reserve.urgent", 0.3, "Trim urgent reserve to 30%",
                      "fairness=%.3f with an extreme reserve" % fairness)],
                    current_rules, metrics, tick,
                )
            return None
        if lowest == "urgent":
            candidates = [
                ("reserve.urgent", 0.3, "Reserve 30% of capacity for urgent",
                 "urgent completion_ratio=%.3f, fairness=%.3f" % (ratios["urgent"], fairness)),
                ("priority.urgent", 4.0, "Raise urgent priority weight to 4",
                 "urgent completion_ratio=%.3f" % ratios["urgent"]),
            ]
        else:
            current_weight = float(
                current_rules.get("priority." + lowest, DEFAULT_RULES["priority." + lowest])
            )
            target = min(5.0, current_weight + 1.0)
            candidates = [
                ("priority." + lowest, target,
                 "Raise %s priority weight to %.0f" % (lowest, target),
                 "%s completion_ratio=%.3f, fairness=%.3f" % (lowest, ratios[lowest], fairness)),
            ]
        return self._first_needed(candidates, current_rules, metrics, tick)


class EfficiencyAgent(Agent):
    name = "efficiency"
    weight = 1.0
    preferences = {}

    def _preference(self, key, metrics, target):
        total_queue = sum(_queue(metrics, cls) for cls in CLASSES)
        urgent_wait = float(_get(metrics, "urgent_mean_wait"))
        if key.startswith("rate_limit."):
            # Admission control pays when queues are long; when the system
            # is quiet a limit only drops work that would have completed.
            return -1.5 if total_queue > 60 else 1.0
        if key == "reserve.urgent":
            pref = 1.5 if urgent_wait > 3.0 else -0.5
            if target > 0.6:
                pref -= 1.5
            return pref
        cls = key.split(".", 1)[1]
        # Priority for a backlogged class is efficient; priority for bulk
        # while urgent waits is not.
        if cls == "bulk" and urgent_wait > 5.0:
            return -1.0
        return 1.0 if _queue(metrics, cls) > 20 else 0.0

    def maybe_propose(self, metrics_window, current_rules, tick):
        metrics = _normalise(metrics_window)
        current_rules = dict(current_rules or {})
        total_queue = sum(_queue(metrics, cls) for cls in CLASSES)
        if total_queue > 120:
            # Limit admissions of the most backlogged class first; queueing
            # work that cannot be served only inflates waits.
            # Never admission-limit urgent: dropping the class that
            # cannot wait defeats the point of the system.
            limits = {"normal": 10.0, "bulk": 8.0}
            order = sorted(limits, key=lambda cls: -_queue(metrics, cls))
            candidates = [
                ("rate_limit." + cls, limits[cls],
                 "Limit %s admissions to %.0f/tick" % (cls, limits[cls]),
                 "%s queue=%.0f, total queue=%.0f" % (cls, _queue(metrics, cls), total_queue))
                for cls in order
            ]
            return self._first_needed(candidates, current_rules, metrics, tick)
        if total_queue < 20 and float(_get(metrics, "dropped_ratio")) > 0.05:
            for cls in ("bulk", "normal", "urgent"):
                if "rate_limit." + cls in current_rules:
                    return self._propose(
                        "rate_limit." + cls, _REPEAL_VALUE["rate_limit." + cls],
                        "Repeal the %s admission limit" % cls,
                        "queues are short (%.0f) but dropped_ratio=%.3f"
                        % (total_queue, float(_get(metrics, "dropped_ratio"))),
                        tick, action="repeal",
                    )
        return None


class StabilityAgent(Agent):
    name = "stability"
    weight = 0.9
    preferences = {}

    def _preference(self, key, metrics, target):
        # Stability has no constituency interest in any direction; its
        # opposition is to change itself, handled in _score.
        return 0.0

    def _score(self, proposal, metrics, current_rules):
        changes = int(metrics.get("recent_changes", {}).get(proposal.key, 0))
        current = current_rules.get(proposal.key)
        if proposal.action == "repeal":
            # Repealing a thrashing law restores stability; repealing a
            # settled law is itself churn.
            return (1.5 if changes >= 3 else -0.8), 0.5
        if current is not None and abs(float(current) - float(proposal.value)) <= 1e-9:
            return 1.0, 0.0  # renewal: no change, support continuity
        _score, magnitude = super()._score(proposal, metrics, current_rules)
        penalty = 0.6 + 0.5 * magnitude + 0.4 * changes
        # A severe observed problem can justify one change.
        severe = (
            float(_get(metrics, "urgent_mean_wait")) > 6.0
            or float(_get(metrics, "fairness", 1.0)) < 0.6
        )
        if severe and changes == 0:
            penalty -= 0.8
        return -penalty, magnitude

    def maybe_propose(self, metrics_window, current_rules, tick):
        metrics = _normalise(metrics_window)
        current_rules = dict(current_rules or {})
        changes = metrics.get("recent_changes", {})
        thrashing = [
            key for key in sorted(changes)
            if int(changes[key]) >= 4 and key in current_rules
        ]
        if not thrashing:
            return None
        key = max(thrashing, key=lambda k: int(changes[k]))
        return self._propose(
            key, _REPEAL_VALUE[key],
            "Repeal the thrashing %s law" % key,
            "%s changed %d times recently" % (key, int(changes[key])),
            tick, action="repeal",
        )


AGENT_CLASSES = (UrgentAdvocate, BulkAdvocate, FairnessAgent, EfficiencyAgent, StabilityAgent)


def make_agents():
    """The five members, in fixed deterministic order."""
    return [cls() for cls in AGENT_CLASSES]


# Aliases for callers that guess a different factory name.
default_agents = make_agents
agents = make_agents
