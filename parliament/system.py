"""The shared system governed by the parliament.

Three request classes (``urgent``, ``normal``, ``bulk``) queue for a server
with fixed capacity per tick.  Governable rules (see CONTRACT.md):

- ``rate_limit.<class>`` -- max admissions per tick for the class; an absent
  key means unlimited admissions, excess arrivals are dropped.
- ``priority.<class>`` -- service weight used to split capacity.
- ``reserve.urgent`` -- fraction of capacity that serves urgent first.

Service is work-conserving: capacity a class cannot use (its queue is
shorter than its share) is redistributed to backlogged classes, so the
server never idles while work waits.
"""

from collections import deque

CLASSES = ("urgent", "normal", "bulk")

# No rate limits by default: an absent rate_limit key means unlimited.
DEFAULT_RULES = {
    "priority.urgent": 3.0,
    "priority.normal": 2.0,
    "priority.bulk": 1.0,
    "reserve.urgent": 0.0,
}


def jain(values):
    """Jain's fairness index for ``values``; empty/all-zero -> 1.0.

    (sum x)^2 / (n * sum x^2), in (0, 1]; 1.0 means perfectly equal.
    """
    vals = [float(v) for v in values]
    if not vals or all(v == 0.0 for v in vals):
        return 1.0
    total = sum(vals)
    squares = sum(v * v for v in vals)
    if squares == 0.0:
        return 1.0
    return (total * total) / (len(vals) * squares)


def _largest_remainder(capacity, weights, queue_lengths):
    """Split ``capacity`` among backlogged classes by ``weights``.

    Deterministic largest-remainder apportionment, capped by each queue
    length; unused share is redistributed to still-backlogged classes
    (work-conserving).  Ties break in CLASSES order.
    """
    allocation = {cls: 0 for cls in CLASSES}
    remaining = capacity
    active = [cls for cls in CLASSES if queue_lengths[cls] > 0]
    while remaining > 0 and active:
        total_weight = sum(weights[cls] for cls in active)
        if total_weight <= 0:
            break
        quotas = {cls: remaining * weights[cls] / total_weight for cls in active}
        shares = {cls: int(quotas[cls]) for cls in active}  # floor
        leftover = remaining - sum(shares.values())
        # Largest fractional remainder first; CLASSES order breaks ties.
        order = sorted(
            active,
            key=lambda cls: (-(quotas[cls] - shares[cls]), CLASSES.index(cls)),
        )
        for cls in order[:leftover]:
            shares[cls] += 1
        capped_any = False
        for cls in list(active):
            room = queue_lengths[cls] - allocation[cls]
            grant = min(shares[cls], room)
            allocation[cls] += grant
            remaining -= grant
            if grant < shares[cls] or allocation[cls] >= queue_lengths[cls]:
                capped_any = True
                active.remove(cls)
        if not capped_any:
            break
    return allocation


class SharedSystem:
    """FIFO queues per class in front of a fixed-capacity server."""

    def __init__(self, capacity=30):
        if int(capacity) != capacity or capacity <= 0:
            raise ValueError("capacity must be a positive integer")
        self.capacity = int(capacity)
        self._queues = {cls: deque() for cls in CLASSES}

    @property
    def queue_lengths(self):
        return {cls: len(self._queues[cls]) for cls in CLASSES}

    def step(self, tick, arrivals, rules):
        """Advance one tick.

        ``arrivals`` maps class -> number of new requests; ``rules`` maps
        rule keys to values (absent rate limit = unlimited).  Returns a dict
        with admitted/dropped/completed per class, waits (list of
        ``(class, wait)`` for completed requests) and queue_lengths.
        """
        rules = dict(rules or {})
        admitted = {}
        dropped = {}
        for cls in CLASSES:
            count = int((arrivals or {}).get(cls, 0))
            if count < 0:
                raise ValueError("arrivals must be >= 0")
            limit = rules.get("rate_limit." + cls)
            if limit is None:
                take = count
            else:
                take = min(count, max(0, int(limit)))
            admitted[cls] = take
            dropped[cls] = count - take
            self._queues[cls].extend([tick] * take)
        for cls in (arrivals or {}):
            if cls not in CLASSES:
                raise ValueError("unknown request class: %r" % (cls,))

        weights = {}
        for cls in CLASSES:
            weight = float(rules.get("priority." + cls, DEFAULT_RULES["priority." + cls]))
            if weight <= 0:
                raise ValueError("priority weights must be > 0")
            weights[cls] = weight
        reserve = float(rules.get("reserve.urgent", 0.0))
        if not 0.0 <= reserve <= 0.9:
            raise ValueError("reserve.urgent must be in [0, 0.9]")

        completed = {cls: 0 for cls in CLASSES}
        waits = []

        def serve(cls, count):
            for _ in range(count):
                arrived = self._queues[cls].popleft()
                waits.append((cls, tick - arrived))
                completed[cls] += 1

        # Reserved slice serves urgent first.
        reserve_slots = int(self.capacity * reserve)
        serve("urgent", min(reserve_slots, len(self._queues["urgent"])))

        # Remaining capacity split by priority weights, work-conserving.
        remaining = self.capacity - completed["urgent"]
        if remaining > 0:
            allocation = _largest_remainder(remaining, weights, self.queue_lengths)
            for cls in CLASSES:
                serve(cls, allocation[cls])

        return {
            "admitted": admitted,
            "dropped": dropped,
            "completed": completed,
            "waits": waits,
            "queue_lengths": self.queue_lengths,
        }
