import dataclasses
import math
import unittest

from parliament.protocol import (
    RULE_KEYS,
    Evidence,
    Law,
    Proposal,
    RuleKind,
    Vote,
    kind_for_key,
    make_evidence,
    make_proposal,
    validate_rule_value,
)


def proposal(**overrides):
    fields = dict(
        id="p1",
        author="alice",
        title="Cap bulk",
        key="rate_limit.bulk",
        value=5.0,
        rationale="bulk is flooding",
        sunset_ticks=100,
        tick=0,
    )
    fields.update(overrides)
    return Proposal(**fields)


class RuleKeyTest(unittest.TestCase):
    def test_exact_rule_keys(self):
        self.assertEqual(
            RULE_KEYS,
            (
                "rate_limit.urgent",
                "rate_limit.normal",
                "rate_limit.bulk",
                "priority.urgent",
                "priority.normal",
                "priority.bulk",
                "reserve.urgent",
            ),
        )

    def test_kind_for_key(self):
        self.assertIs(kind_for_key("rate_limit.urgent"), RuleKind.RATE_LIMIT)
        self.assertIs(kind_for_key("rate_limit.normal"), RuleKind.RATE_LIMIT)
        self.assertIs(kind_for_key("rate_limit.bulk"), RuleKind.RATE_LIMIT)
        self.assertIs(kind_for_key("priority.urgent"), RuleKind.PRIORITY_WEIGHT)
        self.assertIs(kind_for_key("priority.normal"), RuleKind.PRIORITY_WEIGHT)
        self.assertIs(kind_for_key("priority.bulk"), RuleKind.PRIORITY_WEIGHT)
        self.assertIs(kind_for_key("reserve.urgent"), RuleKind.RESERVE)

    def test_rule_kind_is_str_enum(self):
        self.assertIsInstance(RuleKind.RATE_LIMIT, str)

    def test_kind_for_unknown_key(self):
        for key in ("rate_limit", "reserve.bulk", "priority", "", None, 7):
            with self.assertRaises(ValueError, msg=repr(key)):
                kind_for_key(key)


class ValidateRuleValueTest(unittest.TestCase):
    def test_rate_limit_range(self):
        validate_rule_value("rate_limit.bulk", 1)
        validate_rule_value("rate_limit.bulk", 1.0)
        validate_rule_value("rate_limit.urgent", 10**6)
        for bad in (0, 0.5, -1):
            with self.assertRaises(ValueError):
                validate_rule_value("rate_limit.bulk", bad)

    def test_priority_range(self):
        validate_rule_value("priority.bulk", 0.001)
        validate_rule_value("priority.urgent", 3)
        for bad in (0, -0.5):
            with self.assertRaises(ValueError):
                validate_rule_value("priority.bulk", bad)

    def test_reserve_range(self):
        validate_rule_value("reserve.urgent", 0)
        validate_rule_value("reserve.urgent", 0.0)
        validate_rule_value("reserve.urgent", 0.9)
        for bad in (-0.01, 0.91, 1.0):
            with self.assertRaises(ValueError):
                validate_rule_value("reserve.urgent", bad)

    def test_unknown_key_and_non_numeric(self):
        with self.assertRaises(ValueError):
            validate_rule_value("reserve.bulk", 0.5)
        for bad in ("5", None, True, math.nan, math.inf, -math.inf):
            with self.assertRaises(ValueError, msg=repr(bad)):
                validate_rule_value("rate_limit.bulk", bad)


class ProposalTest(unittest.TestCase):
    def test_valid_proposal_defaults_and_kind(self):
        p = proposal()
        self.assertEqual(p.action, "enact")
        self.assertIs(p.rule_kind, RuleKind.RATE_LIMIT)
        self.assertIsInstance(p.value, float)

    def test_int_value_coerced_to_float(self):
        self.assertEqual(proposal(value=5).value, 5.0)
        self.assertIsInstance(proposal(value=5).value, float)

    def test_frozen(self):
        with self.assertRaises(dataclasses.FrozenInstanceError):
            proposal().value = 9.0

    def test_non_empty_fields(self):
        for field in ("id", "author", "title"):
            for bad in ("", "   ", None, 3):
                with self.assertRaises(ValueError, msg=f"{field}={bad!r}"):
                    proposal(**{field: bad})

    def test_unknown_key(self):
        with self.assertRaises(ValueError):
            proposal(key="reserve.bulk")

    def test_value_validated_for_key(self):
        with self.assertRaises(ValueError):
            proposal(key="reserve.urgent", value=0.95)
        with self.assertRaises(ValueError):
            proposal(value=0.5)
        with self.assertRaises(ValueError):
            proposal(value="five")

    def test_repeal_value_ignored_but_must_be_number(self):
        # Out-of-range value is fine for a repeal: it is ignored.
        p = proposal(action="repeal", key="reserve.urgent", value=0.0)
        self.assertEqual(p.action, "repeal")
        p = proposal(action="repeal", value=-99.0)
        self.assertEqual(p.value, -99.0)
        with self.assertRaises(ValueError):
            proposal(action="repeal", value="ignored?")
        with self.assertRaises(ValueError):
            proposal(action="repeal", value=math.nan)

    def test_bad_action(self):
        with self.assertRaises(ValueError):
            proposal(action="amend")

    def test_sunset_and_tick(self):
        for bad in (0, -1, 1.5, True, "100"):
            with self.assertRaises(ValueError, msg=repr(bad)):
                proposal(sunset_ticks=bad)
        for bad in (-1, 0.5, True):
            with self.assertRaises(ValueError, msg=repr(bad)):
                proposal(tick=bad)
        proposal(tick=0, sunset_ticks=1)

    def test_rationale_must_be_string_but_may_be_empty(self):
        proposal(rationale="")
        with self.assertRaises(ValueError):
            proposal(rationale=None)


class EvidenceTest(unittest.TestCase):
    def evidence(self, **overrides):
        fields = dict(
            id="e1",
            author="alice",
            proposal_id="p1",
            stance="support",
            metric="urgent_mean_wait",
            observed=12.5,
            strength=0.8,
        )
        fields.update(overrides)
        return Evidence(**fields)

    def test_valid_defaults(self):
        e = self.evidence()
        self.assertEqual(e.note, "")
        self.assertEqual(e.tick, 0)
        self.assertIsInstance(e.observed, float)

    def test_frozen(self):
        with self.assertRaises(dataclasses.FrozenInstanceError):
            self.evidence().strength = 0.1

    def test_validation(self):
        cases = [
            dict(id=""),
            dict(author=""),
            dict(proposal_id=""),
            dict(stance="maybe"),
            dict(metric=""),
            dict(metric="  "),
            dict(observed="high"),
            dict(observed=math.inf),
            dict(strength=-0.1),
            dict(strength=1.1),
            dict(strength="strong"),
            dict(note=None),
            dict(tick=-1),
        ]
        for case in cases:
            with self.assertRaises(ValueError, msg=repr(case)):
                self.evidence(**case)

    def test_strength_boundaries(self):
        self.evidence(strength=0)
        self.evidence(strength=1)


class VoteTest(unittest.TestCase):
    def test_valid_defaults(self):
        v = Vote(voter="alice", proposal_id="p1", choice="yes")
        self.assertEqual(v.weight, 1.0)
        self.assertEqual(v.tick, 0)

    def test_frozen(self):
        with self.assertRaises(dataclasses.FrozenInstanceError):
            Vote(voter="a", proposal_id="p", choice="no").choice = "yes"

    def test_validation(self):
        cases = [
            dict(voter=""),
            dict(proposal_id=""),
            dict(choice="maybe"),
            dict(choice="YES"),
            dict(weight=0),
            dict(weight=-1),
            dict(weight="heavy"),
            dict(weight=math.nan),
            dict(tick=-1),
        ]
        for case in cases:
            fields = dict(voter="alice", proposal_id="p1", choice="yes")
            fields.update(case)
            with self.assertRaises(ValueError, msg=repr(case)):
                Vote(**fields)

    def test_all_choices(self):
        for choice in ("yes", "no", "abstain"):
            Vote(voter="a", proposal_id="p", choice=choice)


class LawTest(unittest.TestCase):
    def law(self, **overrides):
        fields = dict(
            id="p1",
            key="rate_limit.bulk",
            value=5.0,
            author="alice",
            title="Cap bulk",
            enacted_tick=10,
            expires_tick=110,
        )
        fields.update(overrides)
        return Law(**fields)

    def test_defaults_and_kind(self):
        law = self.law()
        self.assertEqual(law.status, "active")
        self.assertEqual(law.votes_for, 0.0)
        self.assertEqual(law.votes_against, 0.0)
        self.assertIs(law.rule_kind, RuleKind.RATE_LIMIT)

    def test_status_is_mutable(self):
        law = self.law()
        law.status = "expired"
        self.assertEqual(law.status, "expired")

    def test_validation(self):
        cases = [
            dict(id=""),
            dict(key="nope"),
            dict(value=0.5),
            dict(author=""),
            dict(title=""),
            dict(enacted_tick=-1),
            dict(expires_tick=10),  # must be > enacted_tick
            dict(expires_tick=5),
            dict(status="pending"),
            dict(votes_for=-1),
            dict(votes_against="many"),
        ]
        for case in cases:
            with self.assertRaises(ValueError, msg=repr(case)):
                self.law(**case)

    def test_all_statuses(self):
        for status in ("active", "expired", "repealed", "superseded"):
            self.assertEqual(self.law(status=status).status, status)


class FactoryTest(unittest.TestCase):
    def test_make_proposal_generates_unique_ids(self):
        a = make_proposal("alice", "Cap bulk", "rate_limit.bulk", 5.0, tick=3)
        b = make_proposal("alice", "Cap bulk", "rate_limit.bulk", 5.0, tick=3)
        self.assertTrue(a.id)
        self.assertNotEqual(a.id, b.id)
        self.assertEqual(a.sunset_ticks, 100)
        self.assertEqual(a.action, "enact")

    def test_make_proposal_explicit_id_and_repeal(self):
        p = make_proposal(
            "alice", "Repeal cap", "rate_limit.bulk", action="repeal", id="p9"
        )
        self.assertEqual(p.id, "p9")
        self.assertEqual(p.action, "repeal")

    def test_make_proposal_validates(self):
        with self.assertRaises(ValueError):
            make_proposal("alice", "Bad", "reserve.urgent", 2.0)

    def test_make_evidence_generates_unique_ids(self):
        a = make_evidence("alice", "p1", "support", "wait", 9.0, 0.5)
        b = make_evidence("alice", "p1", "support", "wait", 9.0, 0.5)
        self.assertTrue(a.id)
        self.assertNotEqual(a.id, b.id)

    def test_make_evidence_explicit_id(self):
        e = make_evidence("alice", "p1", "oppose", "wait", 9.0, 0.5, id="e9")
        self.assertEqual(e.id, "e9")


if __name__ == "__main__":
    unittest.main()
