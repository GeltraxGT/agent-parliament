"""Protocol core for Agent Parliament.

Message types (Proposal, Evidence, Vote, Law) and the governable rule-key
registry. Python standard library only; programmatic agents, no LLM.

Rule keys (exact set, see CONTRACT.md):

- ``rate_limit.urgent|normal|bulk`` -- max admissions per tick (>= 1)
- ``priority.urgent|normal|bulk``   -- service weight (> 0)
- ``reserve.urgent``                -- fraction of capacity reserved for
  urgent first (0..0.9 inclusive)
"""

from __future__ import annotations

import math
import uuid
from dataclasses import dataclass
from enum import Enum

__all__ = [
    "RuleKind",
    "RULE_KEYS",
    "kind_for_key",
    "validate_rule_value",
    "Proposal",
    "Evidence",
    "Vote",
    "Law",
    "make_proposal",
    "make_evidence",
]


class RuleKind(str, Enum):
    """The kind of governable rule a key refers to."""

    RATE_LIMIT = "rate_limit"
    PRIORITY_WEIGHT = "priority_weight"
    RESERVE = "reserve"


#: The exact tuple of governable rule keys.
RULE_KEYS: tuple[str, ...] = (
    "rate_limit.urgent",
    "rate_limit.normal",
    "rate_limit.bulk",
    "priority.urgent",
    "priority.normal",
    "priority.bulk",
    "reserve.urgent",
)

_KIND_BY_KEY: dict[str, RuleKind] = {
    "rate_limit.urgent": RuleKind.RATE_LIMIT,
    "rate_limit.normal": RuleKind.RATE_LIMIT,
    "rate_limit.bulk": RuleKind.RATE_LIMIT,
    "priority.urgent": RuleKind.PRIORITY_WEIGHT,
    "priority.normal": RuleKind.PRIORITY_WEIGHT,
    "priority.bulk": RuleKind.PRIORITY_WEIGHT,
    "reserve.urgent": RuleKind.RESERVE,
}


def kind_for_key(key: str) -> RuleKind:
    """Return the :class:`RuleKind` for ``key``; ValueError if unknown."""
    try:
        return _KIND_BY_KEY[key]
    except (KeyError, TypeError):
        raise ValueError(f"unknown rule key: {key!r}") from None


def _is_number(value: object) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _require_finite_number(name: str, value: object) -> float:
    if not _is_number(value) or not math.isfinite(float(value)):  # type: ignore[arg-type]
        raise ValueError(f"{name} must be a finite number, got {value!r}")
    return float(value)  # type: ignore[arg-type]


def validate_rule_value(key: str, value: float) -> None:
    """Validate ``value`` against the range for ``key``.

    Raises ValueError for an unknown key, a non-numeric / non-finite value,
    or a value outside the key's range:

    - rate limits: ``value >= 1``
    - priority weights: ``value > 0``
    - reserve: ``0 <= value <= 0.9``
    """
    kind = kind_for_key(key)
    number = _require_finite_number("value", value)
    if kind is RuleKind.RATE_LIMIT and number < 1:
        raise ValueError(f"{key} must be >= 1, got {number!r}")
    if kind is RuleKind.PRIORITY_WEIGHT and number <= 0:
        raise ValueError(f"{key} must be > 0, got {number!r}")
    if kind is RuleKind.RESERVE and not 0.0 <= number <= 0.9:
        raise ValueError(f"{key} must be in [0, 0.9], got {number!r}")


def _require_non_empty_str(name: str, value: object) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{name} must be a non-empty string, got {value!r}")
    return value


def _require_tick(name: str, value: object) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError(f"{name} must be an int >= 0, got {value!r}")
    return value


@dataclass(frozen=True)
class Proposal:
    """A proposal to enact (or repeal) a rule.

    ``value`` is validated against the key's range for ``action="enact"``.
    For ``action="repeal"`` the value is ignored (the active law on ``key``
    is what gets repealed) but it must still be a finite number; it is
    stored as a float either way.
    """

    id: str
    author: str
    title: str
    key: str
    value: float
    rationale: str
    sunset_ticks: int
    tick: int
    action: str = "enact"

    def __post_init__(self) -> None:
        _require_non_empty_str("id", self.id)
        _require_non_empty_str("author", self.author)
        _require_non_empty_str("title", self.title)
        kind_for_key(self.key)  # raises ValueError for unknown key
        if self.action not in ("enact", "repeal"):
            raise ValueError(
                f"action must be 'enact' or 'repeal', got {self.action!r}"
            )
        number = _require_finite_number("value", self.value)
        if self.action == "enact":
            validate_rule_value(self.key, number)
        object.__setattr__(self, "value", number)
        if not isinstance(self.rationale, str):
            raise ValueError(f"rationale must be a string, got {self.rationale!r}")
        if (
            isinstance(self.sunset_ticks, bool)
            or not isinstance(self.sunset_ticks, int)
            or self.sunset_ticks <= 0
        ):
            raise ValueError(
                f"sunset_ticks must be an int > 0, got {self.sunset_ticks!r}"
            )
        _require_tick("tick", self.tick)

    @property
    def rule_kind(self) -> RuleKind:
        return kind_for_key(self.key)


@dataclass(frozen=True)
class Evidence:
    """Evidence submitted in debate on a proposal.

    ``strength`` is the author's claimed weight for this evidence, in
    [0, 1]; it feeds :meth:`parliament.chamber.Parliament.debate_score`.
    It does not affect the vote tally.
    """

    id: str
    author: str
    proposal_id: str
    stance: str
    metric: str
    observed: float
    strength: float
    note: str = ""
    tick: int = 0

    def __post_init__(self) -> None:
        _require_non_empty_str("id", self.id)
        _require_non_empty_str("author", self.author)
        _require_non_empty_str("proposal_id", self.proposal_id)
        if self.stance not in ("support", "oppose"):
            raise ValueError(
                f"stance must be 'support' or 'oppose', got {self.stance!r}"
            )
        _require_non_empty_str("metric", self.metric)
        object.__setattr__(
            self, "observed", _require_finite_number("observed", self.observed)
        )
        strength = _require_finite_number("strength", self.strength)
        if not 0.0 <= strength <= 1.0:
            raise ValueError(f"strength must be in [0, 1], got {strength!r}")
        object.__setattr__(self, "strength", strength)
        if not isinstance(self.note, str):
            raise ValueError(f"note must be a string, got {self.note!r}")
        _require_tick("tick", self.tick)


@dataclass(frozen=True)
class Vote:
    """A member's vote on a proposal.

    ``weight`` is advisory only. The chamber tallies each vote at the
    voter's *registered* member weight, never at ``vote.weight`` -- this
    prevents weight spoofing (a member cannot inflate its own vote by
    claiming a larger weight on the ballot).
    """

    voter: str
    proposal_id: str
    choice: str
    weight: float = 1.0
    tick: int = 0

    def __post_init__(self) -> None:
        _require_non_empty_str("voter", self.voter)
        _require_non_empty_str("proposal_id", self.proposal_id)
        if self.choice not in ("yes", "no", "abstain"):
            raise ValueError(
                f"choice must be 'yes', 'no' or 'abstain', got {self.choice!r}"
            )
        weight = _require_finite_number("weight", self.weight)
        if weight <= 0:
            raise ValueError(f"weight must be > 0, got {weight!r}")
        object.__setattr__(self, "weight", weight)
        _require_tick("tick", self.tick)


@dataclass
class Law:
    """An enacted law. ``id`` equals the id of the proposal that enacted it.

    Mutable because ``status`` transitions over its life:
    ``active`` -> ``expired`` (sunset reached) | ``repealed`` (repeal
    proposal passed) | ``superseded`` (a newer law on the same key passed).
    ``votes_for`` / ``votes_against`` are the weighted tallies at enactment.
    """

    id: str
    key: str
    value: float
    author: str
    title: str
    enacted_tick: int
    expires_tick: int
    status: str = "active"
    votes_for: float = 0.0
    votes_against: float = 0.0

    def __post_init__(self) -> None:
        _require_non_empty_str("id", self.id)
        kind_for_key(self.key)
        self.value = _require_finite_number("value", self.value)
        validate_rule_value(self.key, self.value)
        _require_non_empty_str("author", self.author)
        _require_non_empty_str("title", self.title)
        _require_tick("enacted_tick", self.enacted_tick)
        _require_tick("expires_tick", self.expires_tick)
        if self.expires_tick <= self.enacted_tick:
            raise ValueError(
                "expires_tick must be > enacted_tick, got "
                f"{self.expires_tick!r} <= {self.enacted_tick!r}"
            )
        if self.status not in ("active", "expired", "repealed", "superseded"):
            raise ValueError(f"unknown law status: {self.status!r}")
        for name in ("votes_for", "votes_against"):
            number = _require_finite_number(name, getattr(self, name))
            if number < 0:
                raise ValueError(f"{name} must be >= 0, got {number!r}")
            setattr(self, name, number)

    @property
    def rule_kind(self) -> RuleKind:
        return kind_for_key(self.key)


def make_proposal(
    author: str,
    title: str,
    key: str,
    value: float = 0.0,
    rationale: str = "",
    sunset_ticks: int = 100,
    tick: int = 0,
    action: str = "enact",
    id: str | None = None,
) -> Proposal:
    """Build a :class:`Proposal`, generating a unique id when ``id=None``."""
    return Proposal(
        id=id if id is not None else f"prop-{uuid.uuid4().hex}",
        author=author,
        title=title,
        key=key,
        value=value,
        rationale=rationale,
        sunset_ticks=sunset_ticks,
        tick=tick,
        action=action,
    )


def make_evidence(
    author: str,
    proposal_id: str,
    stance: str,
    metric: str,
    observed: float,
    strength: float,
    note: str = "",
    tick: int = 0,
    id: str | None = None,
) -> Evidence:
    """Build an :class:`Evidence`, generating a unique id when ``id=None``."""
    return Evidence(
        id=id if id is not None else f"ev-{uuid.uuid4().hex}",
        author=author,
        proposal_id=proposal_id,
        stance=stance,
        metric=metric,
        observed=observed,
        strength=strength,
        note=note,
        tick=tick,
    )
