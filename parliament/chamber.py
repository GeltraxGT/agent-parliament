"""The chamber: membership, debate, voting, and the law book.

Governance rules (see CONTRACT.md):

- Quorum: the registered weight of members who voted (abstentions count
  toward quorum) divided by total member weight must be >= ``quorum``.
- Threshold: a proposal passes iff
  ``yes_weight / (yes_weight + no_weight) > threshold``. Abstentions are
  excluded from that denominator; a ballot with no yes/no votes fails.
- Weight spoofing defence: every vote is tallied at the voter's
  *registered* member weight. ``Vote.weight`` is advisory and ignored by
  the tally, so a member cannot inflate its own vote.
- Sunset: an enacted law expires at ``enacted_tick + sunset_ticks`` unless
  re-proposed and re-passed. A repeal proposal can kill a law early; a new
  law on the same key supersedes the old one.
"""

from __future__ import annotations

import math

from parliament.protocol import Evidence, Law, Proposal, Vote

__all__ = ["Parliament"]


def _require_tick(tick: object) -> int:
    if isinstance(tick, bool) or not isinstance(tick, int) or tick < 0:
        raise ValueError(f"tick must be an int >= 0, got {tick!r}")
    return tick


class Parliament:
    """A parliament of weighted members legislating over rule keys."""

    def __init__(self, quorum: float = 0.6, threshold: float = 0.5) -> None:
        for name, value in (("quorum", quorum), ("threshold", threshold)):
            if (
                isinstance(value, bool)
                or not isinstance(value, (int, float))
                or not math.isfinite(float(value))
            ):
                raise ValueError(f"{name} must be a finite number, got {value!r}")
        if not 0 < float(quorum) <= 1:
            raise ValueError(f"quorum must satisfy 0 < quorum <= 1, got {quorum!r}")
        if not 0 <= float(threshold) < 1:
            raise ValueError(
                f"threshold must satisfy 0 <= threshold < 1, got {threshold!r}"
            )
        self.quorum = float(quorum)
        self.threshold = float(threshold)
        self._members: dict[str, float] = {}
        self._proposals: dict[str, Proposal] = {}
        self._status: dict[str, str] = {}  # proposal id -> open/enacted/...
        self._evidence: dict[str, list[Evidence]] = {}
        self._evidence_ids: set[str] = set()
        self._votes: dict[str, dict[str, Vote]] = {}  # proposal id -> voter -> Vote
        self._laws: list[Law] = []  # in enactment order
        self._history: list[dict] = []
        self._last_tick = 0

    # -- membership -----------------------------------------------------

    def register_member(self, name: str, weight: float = 1.0) -> None:
        """Register a member with a voting weight (> 0).

        Duplicate names raise ValueError; a member's weight is fixed at
        registration and is what the tally uses (see module docstring).
        """
        if not isinstance(name, str) or not name.strip():
            raise ValueError(f"member name must be a non-empty string, got {name!r}")
        if (
            isinstance(weight, bool)
            or not isinstance(weight, (int, float))
            or not math.isfinite(float(weight))
            or float(weight) <= 0
        ):
            raise ValueError(f"member weight must be > 0, got {weight!r}")
        if name in self._members:
            raise ValueError(f"member already registered: {name!r}")
        self._members[name] = float(weight)
        self._record(self._last_tick, "member", name=name, weight=float(weight))

    @property
    def members(self) -> dict[str, float]:
        """A copy of the member registry: name -> registered weight."""
        return dict(self._members)

    @property
    def total_weight(self) -> float:
        return sum(self._members.values())

    # -- proposals, evidence, votes --------------------------------------

    def propose(self, proposal: Proposal) -> None:
        """Open a proposal. Author must be a member; id must be unique."""
        if not isinstance(proposal, Proposal):
            raise ValueError(f"expected a Proposal, got {proposal!r}")
        if proposal.author not in self._members:
            raise ValueError(f"proposal author is not a member: {proposal.author!r}")
        if proposal.id in self._proposals:
            raise ValueError(f"duplicate proposal id: {proposal.id!r}")
        self._proposals[proposal.id] = proposal
        self._status[proposal.id] = "open"
        self._evidence[proposal.id] = []
        self._votes[proposal.id] = {}
        self._record(
            proposal.tick,
            "proposal",
            proposal_id=proposal.id,
            author=proposal.author,
            title=proposal.title,
            key=proposal.key,
            value=proposal.value,
            action=proposal.action,
            sunset_ticks=proposal.sunset_ticks,
        )

    def submit_evidence(self, evidence: Evidence) -> None:
        """Submit debate evidence on an open proposal (author must be a member)."""
        if not isinstance(evidence, Evidence):
            raise ValueError(f"expected Evidence, got {evidence!r}")
        if evidence.author not in self._members:
            raise ValueError(f"evidence author is not a member: {evidence.author!r}")
        self._require_open(evidence.proposal_id)
        if evidence.id in self._evidence_ids:
            raise ValueError(f"duplicate evidence id: {evidence.id!r}")
        self._evidence_ids.add(evidence.id)
        self._evidence[evidence.proposal_id].append(evidence)
        self._record(
            evidence.tick,
            "evidence",
            evidence_id=evidence.id,
            proposal_id=evidence.proposal_id,
            author=evidence.author,
            stance=evidence.stance,
            metric=evidence.metric,
            observed=evidence.observed,
            strength=evidence.strength,
        )

    def debate_score(self, proposal_id: str) -> float:
        """Sum of support strengths minus sum of oppose strengths."""
        self._require_proposal(proposal_id)
        return sum(
            item.strength if item.stance == "support" else -item.strength
            for item in self._evidence[proposal_id]
        )

    def cast_vote(self, vote: Vote) -> None:
        """Cast one vote. Voter must be a member; one vote per voter.

        The tally uses the voter's registered weight, NOT ``vote.weight``
        (advisory only -- prevents weight spoofing).
        """
        if not isinstance(vote, Vote):
            raise ValueError(f"expected a Vote, got {vote!r}")
        if vote.voter not in self._members:
            raise ValueError(f"voter is not a member: {vote.voter!r}")
        self._require_open(vote.proposal_id)
        ballots = self._votes[vote.proposal_id]
        if vote.voter in ballots:
            raise ValueError(
                f"duplicate vote by {vote.voter!r} on proposal {vote.proposal_id!r}"
            )
        ballots[vote.voter] = vote
        self._record(
            vote.tick,
            "vote",
            proposal_id=vote.proposal_id,
            voter=vote.voter,
            choice=vote.choice,
            weight=self._members[vote.voter],
            advisory_weight=vote.weight,
        )

    # -- deciding ---------------------------------------------------------

    def close_vote(self, proposal_id: str, tick: int) -> Law | None:
        """Close voting on a proposal and apply the result.

        Returns the enacted Law on an enact-pass; the repealed Law on a
        repeal-pass (or None if there was no active law on that key -- the
        vote still passed and is recorded); None when the proposal fails
        quorum or threshold (recorded as rejected). Closing an
        already-decided proposal raises ValueError.
        """
        _require_tick(tick)
        proposal = self._require_proposal(proposal_id)
        if self._status[proposal_id] != "open":
            raise ValueError(
                f"proposal {proposal_id!r} is already decided "
                f"({self._status[proposal_id]})"
            )

        ballots = self._votes[proposal_id]
        weights = {"yes": 0.0, "no": 0.0, "abstain": 0.0}
        for voter, vote in ballots.items():
            # Registered weight, never vote.weight (anti-spoofing).
            weights[vote.choice] += self._members[voter]
        voted_weight = sum(weights.values())
        total = self.total_weight

        if total <= 0 or voted_weight / total < self.quorum:
            return self._reject(proposal, tick, "quorum", weights)
        decided = weights["yes"] + weights["no"]
        if decided <= 0 or weights["yes"] / decided <= self.threshold:
            return self._reject(proposal, tick, "threshold", weights)

        # Passed. Laws whose sunset has already passed by `tick` expire
        # first, so they are recorded as expired rather than superseded /
        # repealed.
        self.expire_laws(tick)

        if proposal.action == "repeal":
            return self._apply_repeal(proposal, tick, weights)
        return self._apply_enact(proposal, tick, weights)

    def _reject(
        self, proposal: Proposal, tick: int, reason: str, weights: dict[str, float]
    ) -> None:
        self._status[proposal.id] = "rejected"
        self._record(
            tick,
            "rejected",
            proposal_id=proposal.id,
            key=proposal.key,
            action=proposal.action,
            reason=reason,
            votes_for=weights["yes"],
            votes_against=weights["no"],
            abstentions=weights["abstain"],
        )
        return None

    def _apply_enact(
        self, proposal: Proposal, tick: int, weights: dict[str, float]
    ) -> Law:
        for law in self._laws:
            if law.status == "active" and law.key == proposal.key:
                law.status = "superseded"
                self._record(
                    tick,
                    "superseded",
                    law_id=law.id,
                    key=law.key,
                    superseded_by=proposal.id,
                )
        law = Law(
            id=proposal.id,
            key=proposal.key,
            value=proposal.value,
            author=proposal.author,
            title=proposal.title,
            enacted_tick=tick,
            expires_tick=tick + proposal.sunset_ticks,
            status="active",
            votes_for=weights["yes"],
            votes_against=weights["no"],
        )
        self._laws.append(law)
        self._status[proposal.id] = "enacted"
        self._record(
            tick,
            "enacted",
            proposal_id=proposal.id,
            law_id=law.id,
            key=law.key,
            value=law.value,
            expires_tick=law.expires_tick,
            votes_for=weights["yes"],
            votes_against=weights["no"],
            abstentions=weights["abstain"],
        )
        return law

    def _apply_repeal(
        self, proposal: Proposal, tick: int, weights: dict[str, float]
    ) -> Law | None:
        target = next(
            (
                law
                for law in self._laws
                if law.status == "active" and law.key == proposal.key
            ),
            None,
        )
        if target is not None:
            target.status = "repealed"
        self._status[proposal.id] = "repealed"
        self._record(
            tick,
            "repealed",
            proposal_id=proposal.id,
            law_id=target.id if target is not None else None,
            key=proposal.key,
            votes_for=weights["yes"],
            votes_against=weights["no"],
            abstentions=weights["abstain"],
        )
        return target

    # -- law book -----------------------------------------------------------

    def expire_laws(self, tick: int) -> list[Law]:
        """Expire active laws with ``expires_tick <= tick``; return them."""
        _require_tick(tick)
        expired = []
        for law in self._laws:
            if law.status == "active" and law.expires_tick <= tick:
                law.status = "expired"
                expired.append(law)
                self._record(tick, "expired", law_id=law.id, key=law.key)
        self._last_tick = max(self._last_tick, tick)
        return expired

    def active_laws(self, tick: int) -> tuple[Law, ...]:
        """Currently active laws at ``tick`` (expiry applied lazily)."""
        self.expire_laws(tick)
        return tuple(law for law in self._laws if law.status == "active")

    def current_rules(self, tick: int) -> dict[str, float]:
        """key -> value from active laws; keys with no active law are absent."""
        return {law.key: law.value for law in self.active_laws(tick)}

    def proposal_status(self, proposal_id: str) -> str:
        """``open`` | ``enacted`` | ``rejected`` | ``repealed``."""
        self._require_proposal(proposal_id)
        return self._status[proposal_id]

    @property
    def history(self) -> tuple[dict, ...]:
        """Event dicts ``{tick, event, ...}`` in the order they happened.

        Events: member, proposal, evidence, vote, enacted, rejected,
        repealed, superseded, expired. Deterministic for a given sequence
        of calls.
        """
        return tuple(dict(event) for event in self._history)

    # -- internals ----------------------------------------------------------

    def _require_proposal(self, proposal_id: str) -> Proposal:
        try:
            return self._proposals[proposal_id]
        except (KeyError, TypeError):
            raise ValueError(f"unknown proposal: {proposal_id!r}") from None

    def _require_open(self, proposal_id: str) -> Proposal:
        proposal = self._require_proposal(proposal_id)
        if self._status[proposal_id] != "open":
            raise ValueError(
                f"proposal {proposal_id!r} is not open "
                f"({self._status[proposal_id]})"
            )
        return proposal

    def _record(self, tick: int, event: str, **fields: object) -> None:
        self._last_tick = max(self._last_tick, tick)
        self._history.append({"tick": tick, "event": event, **fields})
