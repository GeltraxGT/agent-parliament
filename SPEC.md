# Agent Parliament Protocol Specification

```
Document:        Agent Parliament Protocol, version 1
Status:          Experimental — toy polity, research/demo use
Date:            2026-12-12
Authors:         GeltraxGT (project specification)
Intended use:    Governance of a small shared system by programmatic agents
```

> **This document is written in an RFC style for readability. It is
> explicitly not an IETF RFC, was not produced by the IETF, has no RFC
> number, and carries no IETF consensus or endorsement.** The words
> "MUST", "MUST NOT", "SHOULD", "SHOULD NOT", and "MAY" are used in
> their ordinary specification sense (requirement, prohibition,
> recommendation, discouragement, option) as defined in Section 2.

## Abstract

Agent Parliament is a governance protocol for a shared system. Registered
members — in version 1, deterministic programmatic agents, not language
models and not people — propose rules that govern the system, debate
those proposals with evidence drawn from observed metrics, and vote
under explicit quorum and threshold rules. A proposal that passes
becomes a *law*: it takes effect on the shared system immediately, it
supersedes any earlier active law on the same rule key, and it carries
a mandatory *sunset clause* after which it expires unless it is
re-proposed and re-passed. A repeal proposal can kill a bad law early.
Governance itself — proposal, debate, vote, sunset — is the protocol.

## Table of Contents

1. Introduction
2. Conventions and Terminology
3. The Governed System
4. Rule Key Registry
5. Message Types
6. Parliament Lifecycle
7. Debate and Evidence
8. Voting: Quorum, Threshold, Abstention
9. Laws: Enactment, Supersede, Repeal, Expiry
10. Registered Weight and Anti-Spoofing
11. Worked Example
12. Security Considerations
13. Honest Limits of Version 1
14. Conformance
15. Registry Considerations

## 1. Introduction

Many shared systems — queues, schedulers, rate limiters, capacity
pools — are governed by parameters that somebody sets by hand and then
forgets. When load shifts, yesterday's sensible parameters become
today's outage, and nobody remembers why they were chosen.

Agent Parliament treats those parameters as legislation:

- A rule change is a **proposal** with an author, a rationale, and a
  sunset.
- Arguments are **evidence**: a stance tied to a named, observed
  metric, with a strength.
- Decisions are **votes** counted by registered weight under a quorum
  and a threshold, with abstention as a first-class choice.
- Enacted rules are **laws** with an expiry tick. Nothing is permanent;
  a law that nobody will re-argue for dies on schedule.
- A bad law can be **repealed** early, and a newer law on the same key
  **supersedes** the older one.

The protocol is deliberately small. Version 1 governs exactly one toy
system (Section 3) through exactly seven rule keys (Section 4). The
point is to make the governance loop — propose, debate, vote, sunset —
real, inspectable, and testable, not to claim a production-ready
constitution for arbitrary systems.

## 2. Conventions and Terminology

The key words "MUST", "MUST NOT", "SHOULD", "SHOULD NOT", and "MAY"
in this document are to be interpreted as follows: MUST and MUST NOT
mark absolute requirements and prohibitions; SHOULD and SHOULD NOT
mark recommendations that may be departed from only for a documented
reason; MAY marks a genuinely optional behaviour.

Terms used in this specification:

- **Member**: a registered participant with a name and a registered
  voting weight. Only members may propose, submit evidence, or vote.
- **Constituency**: the interest a member represents (for example,
  urgent traffic, bulk traffic, fairness). Constituencies are a
  property of agent behaviour, not of the wire format.
- **Proposal**: a request to enact a rule value, or to repeal the
  active law on a rule key.
- **Evidence**: a support/oppose statement about an open proposal,
  citing an observed metric.
- **Vote**: a member's yes/no/abstain choice on an open proposal.
- **Law**: an enacted proposal in force on the shared system, with an
  expiry tick.
- **Sunset**: the mandatory expiry of a law. Every law sunsets.
- **Tick**: the discrete time unit of the governed system and of the
  parliament. All deadlines are expressed in ticks.
- **Quorum**: the minimum fraction of total registered weight that
  must cast a vote (including abstentions) for a decision to be valid.
- **Threshold**: the fraction of non-abstaining weight that the yes
  side must strictly exceed for a proposal to pass.
- **Open / decided**: a proposal is open until its vote is closed;
  after closing it is decided forever and MUST NOT be re-opened.

## 3. The Governed System

Version 1 governs a queueing system with three request classes:

| Class    | Meaning                                  |
|----------|------------------------------------------|
| `urgent` | Latency-sensitive requests               |
| `normal` | Ordinary interactive requests            |
| `bulk`   | Throughput-oriented background requests  |

Each class has a queue. The server has a fixed capacity per tick
(number of requests it can complete per tick; capacity MAY change over
time, for example dropping by half during an incident). Requests
arrive per tick per class; admission may be limited by law (rate
limits, with excess arrivals dropped); service is allocated by law
(priority weights and an urgent reserve). The system reports, at
minimum: admissions, drops, completions per class, waiting times of
completed requests, and queue lengths. These observed metrics are the
raw material for evidence (Section 7).

Default rules (in force when no law covers a key): priority weights
`urgent 3, normal 2, bulk 1`, urgent reserve `0.0`, and no rate limits
(an absent rate-limit key means unlimited admission for that class).

Two non-legislated baselines are defined for comparison:

- **Fixed**: sensible hand-tuned rules held constant for the whole
  run, whatever the load does.
- **No-rules**: equal priorities, no rate limits, no reserve.

## 4. Rule Key Registry

There are exactly seven governable rule keys in version 1. A proposal
MUST name one of these keys; any other key MUST be rejected. Each key
has a kind and a valid value range; a value outside the range MUST be
rejected at proposal time, not at vote time.

| # | Key                  | Kind              | Valid values | Meaning |
|---|----------------------|-------------------|--------------|---------|
| 1 | `rate_limit.urgent`  | `RATE_LIMIT`      | number ≥ 1   | Max urgent admissions per tick; excess dropped |
| 2 | `rate_limit.normal`  | `RATE_LIMIT`      | number ≥ 1   | Max normal admissions per tick; excess dropped |
| 3 | `rate_limit.bulk`    | `RATE_LIMIT`      | number ≥ 1   | Max bulk admissions per tick; excess dropped |
| 4 | `priority.urgent`    | `PRIORITY_WEIGHT` | number > 0   | Urgent share weight when splitting service capacity |
| 5 | `priority.normal`    | `PRIORITY_WEIGHT` | number > 0   | Normal share weight when splitting service capacity |
| 6 | `priority.bulk`      | `PRIORITY_WEIGHT` | number > 0   | Bulk share weight when splitting service capacity |
| 7 | `reserve.urgent`     | `RESERVE`         | 0 ≤ v ≤ 0.9  | Fraction of capacity that serves urgent first |

Notes on the registry:

- At most one law per key is active at any tick (Section 9.2). The
  effective rule set is the default rules overlaid with active laws.
- Rate limits are admission controls, not service controls: a dropped
  request never enters a queue.
- Priority weights are relative. `3/2/1` and `6/4/2` describe the same
  split. Unused capacity share MUST be redistributed to backlogged
  classes (the system is work-conserving): a class with an empty queue
  does not waste its share.
- The reserve is served before the weighted split: a reserve of `0.3`
  at capacity 30 dedicates up to 9 completions per tick to urgent
  first, then the remaining capacity is split by priority weights.
  The 0.9 ceiling guarantees the reserve can never take everything.

## 5. Message Types

Version 1 defines four message/record types. Field names below are
normative. Types are given in Python terms because the reference
implementation is Python (standard library only), but the semantics
are language-independent.

### 5.1 Proposal

| Field          | Type   | Required | Constraints |
|----------------|--------|----------|-------------|
| `id`           | string | yes      | Non-empty; unique across all proposals ever made to this parliament |
| `author`       | string | yes      | Non-empty; MUST be a registered member |
| `title`        | string | yes      | Non-empty, human-readable |
| `key`          | string | yes      | MUST be one of the seven registry keys (Section 4) |
| `value`        | float  | yes      | MUST be valid for `key` (Section 4). For a repeal, the value is ignored but MUST still be a float |
| `rationale`    | string | yes      | Why this change, in words; SHOULD cite observed conditions |
| `sunset_ticks` | int    | yes      | > 0. Lifetime of the resulting law, in ticks from enactment |
| `tick`         | int    | yes      | ≥ 0. Tick at which the proposal was made |
| `action`       | string | no       | `"enact"` (default) or `"repeal"` |

A proposal also exposes its derived rule kind (`RATE_LIMIT`,
`PRIORITY_WEIGHT`, or `RESERVE`) from its key. Proposals are immutable
once made: to change your mind, propose something else, or repeal.

### 5.2 Evidence

| Field         | Type   | Required | Constraints |
|---------------|--------|----------|-------------|
| `id`          | string | yes      | Non-empty; unique |
| `author`      | string | yes      | MUST be a registered member |
| `proposal_id` | string | yes      | MUST name an existing, still-open proposal |
| `stance`      | string | yes      | `"support"` or `"oppose"` |
| `metric`      | string | yes      | Non-empty name of the observed metric (e.g. `urgent_mean_wait`) |
| `observed`    | float  | yes      | The observed value of that metric |
| `strength`    | float  | yes      | 0 ≤ strength ≤ 1. How strongly the author claims this evidence bears on the proposal |
| `note`        | string | no       | Default `""`. Free-text explanation |
| `tick`        | int    | no       | Default 0 |

Evidence is argument, not authority: it informs members (and the
debate score, Section 7) but never changes a vote count by itself.

### 5.3 Vote

| Field         | Type   | Required | Constraints |
|---------------|--------|----------|-------------|
| `voter`       | string | yes      | MUST be a registered member |
| `proposal_id` | string | yes      | MUST name an existing, still-open proposal |
| `choice`      | string | yes      | `"yes"`, `"no"`, or `"abstain"` |
| `weight`      | float  | no       | Default 1.0; MUST be > 0. **Advisory only** — see Section 10 |
| `tick`        | int    | no       | Default 0 |

Each member casts at most one vote per proposal. A second vote from
the same member on the same proposal MUST be rejected, not treated as
a change of mind.

### 5.4 Law

| Field           | Type   | Meaning |
|-----------------|--------|---------|
| `id`            | string | Equal to the id of the proposal that enacted it |
| `key`           | string | The registry key it governs |
| `value`         | float  | The enacted value |
| `author`        | string | The proposing member |
| `title`         | string | The proposal title |
| `enacted_tick`  | int    | Tick at which the vote closed and the law took effect |
| `expires_tick`  | int    | `enacted_tick + sunset_ticks`; the law is active for ticks `< expires_tick` |
| `status`        | string | `"active"`, `"expired"`, `"repealed"`, or `"superseded"` |
| `votes_for`     | float  | Weighted yes total at closing |
| `votes_against` | float  | Weighted no total at closing |

A law's status moves exactly once out of `"active"` (to expired,
repealed, or superseded) and never back. History is append-only.

## 6. Parliament Lifecycle

A parliament is configured with a quorum and a threshold:

- `quorum`: 0 < quorum ≤ 1 (reference default 0.6).
- `threshold`: 0 ≤ threshold < 1 (reference default 0.5).

Members are registered with a name and a positive weight (default
1.0). Registering the same name twice MUST be rejected. The total
weight is the sum of registered weights and is the denominator for
quorum.

The lifecycle of a proposal is:

1. **Propose.** A member submits a proposal. Non-member authors and
   duplicate ids MUST be rejected.
2. **Debate.** While the proposal is open, members submit evidence
   (Section 7). Evidence for a decided or unknown proposal MUST be
   rejected.
3. **Vote.** While the proposal is open, each member MAY cast one
   vote (Section 8).
4. **Close.** Closing the vote decides the proposal exactly once:
   enacted, repealed (for a passed repeal), or rejected. Closing an
   already-decided proposal MUST be rejected.
5. **Sunset / repeal / supersede.** An enacted law lives until its
   expiry tick, an earlier repeal, or supersession by a newer law on
   the same key (Section 9).

Every step appends to an ordered, deterministic event history
(member, proposal, evidence, vote, enacted, rejected, repealed,
superseded, expired), so any run can be audited after the fact and
replayed tick by tick.

In the reference simulation, the parliament sits in sessions at a
fixed interval (every 25 ticks): each agent MAY propose at most one
proposal per session, evidence is submitted, all members vote, and
votes are closed. Between sessions the governed system simply runs
under whatever laws are active, and laws expire on schedule whether
or not the parliament is sitting.

## 7. Debate and Evidence

Debate exists so that a vote is taken with the observed state of the
system on the record, not on vibes.

- Evidence MUST cite a named metric and its observed value. "Bulk is
  suffering" is not evidence; "`bulk_completion_ratio` observed 0.31
  over the last window" is.
- The **debate score** of a proposal is the sum of `strength` over
  supporting evidence minus the sum over opposing evidence. It is a
  summary of the argument, not a decision rule: a proposal with a
  negative debate score can still pass, and members SHOULD be able to
  explain themselves when it does.
- Evidence strength is self-assessed by its author and therefore
  gameable (Section 12.5). Consumers SHOULD weight evidence by the
  plausibility of the cited metric, not by strength alone.
- Agents evaluating a proposal SHOULD base their choice on their
  constituency interest applied to observed metrics, and SHOULD attach
  evidence citing a real observed metric when they vote yes or no.

## 8. Voting: Quorum, Threshold, Abstention

When a vote is closed, let:

- `yes` = sum of registered weights of members who voted yes,
- `no` = sum of registered weights of members who voted no,
- `abstain` = sum of registered weights of members who abstained,
- `total` = sum of all registered weights.

The decision rule is exactly:

1. **Quorum.** If `(yes + no + abstain) / total < quorum`, the
   proposal fails for lack of quorum and is recorded as rejected.
   Abstentions count toward quorum: showing up and abstaining is
   participation.
2. **Threshold.** Otherwise, the proposal passes if and only if
   `yes / (yes + no) > threshold`. Abstentions are excluded from this
   denominator: abstaining neither helps nor hurts the yes side,
   beyond satisfying quorum.
3. **No decisive votes.** If `yes + no = 0` (everybody abstained, or
   nobody voted but quorum is somehow met — impossible with quorum
   > 0), the proposal fails. Silence is not consent.
4. **Strict inequality.** The threshold comparison is strict (`>`),
   so an exact tie at threshold 0.5 fails. The status quo wins ties;
   change needs a genuine majority of decisive weight.

Worked tally: members with weights 1.0, 1.0, 1.1, 1.0, 0.9 (total
5.0), quorum 0.6, threshold 0.5. Votes: yes, yes, abstain, no, yes.
Participation weight is 5.0, so quorum is met (5.0/5.0 = 1.0 ≥ 0.6).
Decisive weight is 1.0 + 1.0 + 0.9 yes = 2.9 against 1.0 no, and
2.9 / 3.9 ≈ 0.744 > 0.5, so the proposal passes.

## 9. Laws: Enactment, Supersede, Repeal, Expiry

### 9.1 Enactment

When an enact proposal passes at tick `t`, a law is created with
`enacted_tick = t` and `expires_tick = t + sunset_ticks`, and it
takes effect on the governed system from that tick. There is no
implementation delay and no executive veto in version 1.

### 9.2 Supersede

At most one law per registry key is active at any time. When a new
law is enacted on a key that already has an active law, the older law
becomes `"superseded"` at that moment. Supersession is how the
parliament changes its mind upward or downward without a separate
repeal: the new value simply replaces the old, and the old law's
remaining sunset is discarded.

### 9.3 Repeal

A proposal with `action = "repeal"` names a key. If it passes, the
active law on that key (if any) becomes `"repealed"` and the key
reverts to its default rule. If there is no active law on the key,
the repeal still passes as a vote and is recorded, but changes
nothing. A repeal proposal's `value` field is ignored. Repeal is the
emergency brake for a law that is actively harmful and whose sunset
is too far away.

### 9.4 Expiry (sunset)

A law is active for ticks `enacted_tick ≤ t < expires_tick`. At any
tick `t ≥ expires_tick` the law MUST be treated as expired: expiry is
evaluated lazily whenever rules are read and whenever the parliament
advances time, so an expired law never governs even if nobody
explicitly "runs" its expiry. On expiry the key reverts to its
default rule. To keep a rule, a member must re-propose it (possibly
with a new value or a longer sunset) and win a fresh vote before or
after the old law lapses. **No law is permanent, and no law renews
itself.** This is the core anti-entrenchment mechanism of the
protocol: every rule must periodically re-earn its majority under
current conditions.

### 9.5 Proposal status

A proposal's status is one of `"open"`, `"enacted"` (enact passed),
`"repealed"` (repeal passed), or `"rejected"` (failed quorum,
threshold, or decisive-vote rule). Statuses are final once decided.

## 10. Registered Weight and Anti-Spoofing

A vote message carries a `weight` field, and that field is
**advisory only**. The weight that counts in every tally — quorum,
threshold, `votes_for`, `votes_against` — is the voter's **registered
weight**, looked up from the member registry at counting time. A
member who registers with weight 0.9 and casts a vote claiming weight
1000 still counts for exactly 0.9.

This rule exists because self-declared weight is trivially spoofable:
if the tally trusted the message, the first member to claim weight
10^9 would own the parliament. Registered weight moves the trust
decision to registration time, where it belongs: whoever operates the
parliament decides the weights once, in the open, and no message can
inflate them afterwards. Implementations MUST document this behaviour
wherever the vote type is defined, because it surprises people.

The same principle applies elsewhere: authorship is checked against
the registry (non-members cannot propose, submit evidence, or vote),
and one member gets one vote per proposal regardless of how many vote
messages they send.

What registered weight does *not* solve: who gets registered, and
with what weight, is a political decision outside the protocol
(Sections 12.2 and 12.4).

## 11. Worked Example

Five members sit: `urgent-advocate` (1.0), `bulk-advocate` (1.0),
`fairness` (1.1), `efficiency` (1.0), `stability` (0.9). Quorum 0.6,
threshold 0.5, total weight 5.0.

Conditions shift: a bulk flood arrives, urgent mean wait climbs to
6.4 ticks. At the tick-125 session, `urgent-advocate` proposes:

> `reserve.urgent = 0.3`, sunset 100 ticks, rationale: "Urgent wait
> is 6.4 ticks under the bulk flood; reserve 30% of capacity for
> urgent first."

Evidence: `urgent-advocate` supports, citing `urgent_mean_wait`
observed 6.4, strength 0.8. `bulk-advocate` opposes, citing
`bulk_completion_ratio` observed 0.58, strength 0.5. Debate score:
0.8 − 0.5 = +0.3.

Votes: urgent-advocate yes (1.0), bulk-advocate no (1.0), fairness
yes (1.1), efficiency yes (1.0), stability abstain (0.9).
Participation 5.0/5.0 ≥ 0.6 quorum met. Decisive: yes 3.1, no 1.0,
3.1/4.1 ≈ 0.756 > 0.5. **Passed.** A law `reserve.urgent = 0.3` is
enacted at tick 125, expiring at tick 225. If an older reserve law
was active, it is superseded now. At tick 225 the reserve silently
reverts to 0.0 unless somebody re-proposes it and wins again — by
then the flood may be over and the honest answer may be to let it die.

## 12. Security Considerations

Version 1 is a toy polity with no identity, transport, or
authentication layer (Section 13), so several of these threats are
mitigated only partially or by operator policy. They are documented
so that nobody mistakes the toy for a hardened system.

### 12.1 Vote buying

A member can be induced — by payment, favour, or a side agreement
outside the protocol — to vote against its constituency. The protocol
cannot detect this: a bought yes is indistinguishable from a sincere
yes. Mitigations available in v1 are transparency ones: every vote,
evidence item, and law is in the append-only history with its author,
so a member whose votes suddenly stop matching its cited evidence is
visible to auditors. Sunset clauses bound the damage: a bought law
still expires. A production system would additionally need identity,
accountability, and consequences, none of which v1 has.

### 12.2 Sybil members

If one actor can register many members, it can manufacture a majority
(and satisfy quorum alone). Registered weight (Section 10) stops
weight inflation per identity but does nothing about identity
multiplication. In v1, registration is an operator action: the
parliament operator MUST only register members it intends to enfranchise,
and MUST treat the member list as a security-critical configuration.
There is no proof-of-personhood, stake, or cost-of-identity mechanism
in v1, and none should be assumed.

### 12.3 Proposal spam

A member could flood sessions with proposals to crowd out others,
exhaust voters, or sneak a harmful rule through voter fatigue. V1
bounds this structurally: the reference simulation allows at most one
proposal per agent per session, proposal ids must be unique, and every
proposal still needs quorum plus a decisive majority to pass. A
deployment SHOULD additionally rate-limit proposals per member and
SHOULD surface proposal volume per author in its audit view. Spam
that passes a real majority is not spam by this protocol's lights; it
is legislation the majority wanted, and the remedy is repeal or
sunset.

### 12.4 Constituency capture

A single constituency — say, bulk traffic — could capture the
parliament if its advocates hold enough registered weight to pass
laws alone or block every repeal. Capture is a weight-allocation
failure, not a counting failure: the tally faithfully executes
whatever weights registration granted. Defences in v1: weights are
set openly at registration; quorum is computed over total weight, so
a captured bloc still needs participation; sunsets force captured
laws to be re-passed repeatedly in public; and the fairness of
outcomes (for example a Jain index over per-class completion ratios)
is observable, so capture shows up in metrics before it becomes
invisible. Operators SHOULD keep any single constituency below the
weight needed to pass laws unilaterally.

### 12.5 Evidence fabrication

Evidence cites a metric and an observed value, but v1 does not verify
that the observation is real. A dishonest member can cite
`urgent_mean_wait = 999` that never happened, with strength 1.0, to
stampede a vote. Mitigations: evidence is signed by authorship in the
history, so fabrication is attributable after the fact; honest agents
SHOULD cross-check cited metrics against their own observation window
and discount evidence that disagrees with it; and the debate score is
advisory — votes, not evidence, enact laws. A hardened version would
bind evidence to a verifiable metrics source (for example, the system
publishing signed metric snapshots that evidence must reference).
Until then, treat evidence as argument, not proof.

### 12.6 Other threats, briefly

- **Weight spoofing**: solved by registered weight (Section 10).
- **Double voting**: one vote per member per proposal; duplicates
  rejected (Section 5.3).
- **Replay / re-opening**: decided proposals cannot be re-closed or
  receive late evidence or votes; ids are unique forever.
- **Entrenchment**: impossible by design; every law sunsets
  (Section 9.4) and there is no mechanism to extend a law without a
  new vote.
- **Denial of service by abstention**: if members refuse to vote,
  quorum fails and nothing passes — the system keeps running on
  defaults and unexpired laws. Governance halts; the governed system
  does not. That is the intended failure mode.

## 13. Honest Limits of Version 1

Read this section before believing anything else in this document.

- **Programmatic agents, no LLM.** The members in the reference
  implementation and the browser demo are deterministic programs with
  hand-written constituency logic and thresholds. No language model
  proposes, debates, or votes. Their "arguments" are templates filled
  with real observed metrics.
- **Toy polity.** Five members, seven rule keys, three request
  classes, one queueing system. Nothing here has been validated at
  scale, against adversarial members, or on a real production system.
  The governed system is a simulation; its arrivals are synthetic and
  seeded, and its "capacity" is an integer per tick.
- **No identity, transport, or authentication in v1.** There is no
  wire protocol, no signing, no encryption, no account system.
  "Messages" are in-process records. Anyone who can call the API as a
  member *is* that member as far as v1 is concerned. Do not expose
  this to a network and call it secure.
- **Weights are politics.** The protocol counts faithfully; it does
  not decide who deserves weight. Bad registration decisions produce
  faithfully-counted bad outcomes.
- **Evidence is unverified** (Section 12.5) and the debate score is
  gameable by construction.
- **Fairness is measured, not guaranteed.** The system reports
  metrics such as completion ratios and a Jain fairness index; the
  parliament may still legislate unfairly if a majority wants to.
- **Baselines can win.** Under stable conditions, well-chosen fixed
  rules may beat legislation, which pays session overhead and
  oscillation risk. The benchmark comparisons exist to show that
  honestly, not to guarantee the parliament always wins.

## 14. Conformance

An implementation conforms to this specification if it:

1. Accepts exactly the seven registry keys and enforces their value
   ranges at proposal time.
2. Rejects non-member authors/voters, duplicate proposal ids,
   duplicate votes, and evidence/votes/closing on decided proposals.
3. Counts votes by registered weight only, ignoring claimed weight.
4. Applies the quorum, threshold, abstention, and tie rules of
   Section 8 exactly.
5. Enacts, supersedes, repeals, and expires laws per Section 9,
   including lazy expiry on rule reads.
6. Records an ordered history of the events in Section 6.

The reference implementation is the Python package in this repository
(`parliament/`), with the browser demo under `web/` mirroring the same
rules in miniature, in-browser, for illustration.

## 15. Registry Considerations

The rule key registry (Section 4) is closed in version 1: adding a key
is a protocol change requiring a specification update, a value-range
definition, governed-system support, and tests — not a runtime
configuration. Future versions might govern more classes or new kinds
(such as deadlines or admission classes), but they MUST NOT silently
reinterpret an existing key: a law enacted under v1 semantics must
mean the same thing for its whole (mercifully short, thanks to
sunset) life.
