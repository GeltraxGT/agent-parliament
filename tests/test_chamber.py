import unittest

from parliament.chamber import Parliament
from parliament.protocol import Vote, make_evidence, make_proposal


def parliament(quorum=0.6, threshold=0.5, members=("alice", "bob", "carol", "dave", "erin")):
    p = Parliament(quorum=quorum, threshold=threshold)
    for name in members:
        p.register_member(name)
    return p


def propose(p, author="alice", key="rate_limit.bulk", value=5.0, tick=0,
            sunset_ticks=100, action="enact", id=None, title="A rule"):
    proposal = make_proposal(
        author, title, key, value,
        rationale="because", sunset_ticks=sunset_ticks, tick=tick,
        action=action, id=id,
    )
    p.propose(proposal)
    return proposal


def vote_all(p, proposal_id, choices, tick=1):
    for voter, choice in choices.items():
        p.cast_vote(Vote(voter=voter, proposal_id=proposal_id, choice=choice, tick=tick))


class ConstructorTest(unittest.TestCase):
    def test_defaults(self):
        p = Parliament()
        self.assertEqual(p.quorum, 0.6)
        self.assertEqual(p.threshold, 0.5)

    def test_quorum_range(self):
        Parliament(quorum=1)
        Parliament(quorum=0.01)
        for bad in (0, -0.1, 1.01, "most", None, True):
            with self.assertRaises(ValueError, msg=repr(bad)):
                Parliament(quorum=bad)

    def test_threshold_range(self):
        Parliament(threshold=0)
        Parliament(threshold=0.99)
        for bad in (-0.01, 1, 1.5, "half"):
            with self.assertRaises(ValueError, msg=repr(bad)):
                Parliament(threshold=bad)


class MembershipTest(unittest.TestCase):
    def test_register_and_weights(self):
        p = Parliament()
        p.register_member("alice", weight=2.0)
        p.register_member("bob")
        self.assertEqual(p.members, {"alice": 2.0, "bob": 1.0})
        self.assertEqual(p.total_weight, 3.0)

    def test_members_is_a_copy(self):
        p = parliament(members=("alice",))
        p.members["mallory"] = 100.0
        self.assertEqual(p.members, {"alice": 1.0})
        self.assertEqual(p.total_weight, 1.0)

    def test_duplicate_member(self):
        p = parliament(members=("alice",))
        with self.assertRaises(ValueError):
            p.register_member("alice")

    def test_bad_name_and_weight(self):
        p = Parliament()
        for bad in ("", "  ", None):
            with self.assertRaises(ValueError):
                p.register_member(bad)
        for bad in (0, -1, "heavy", True):
            with self.assertRaises(ValueError, msg=repr(bad)):
                p.register_member("alice", weight=bad)


class ProposeTest(unittest.TestCase):
    def test_propose_opens(self):
        p = parliament()
        proposal = propose(p)
        self.assertEqual(p.proposal_status(proposal.id), "open")

    def test_non_member_author(self):
        p = parliament()
        with self.assertRaises(ValueError):
            propose(p, author="mallory")

    def test_duplicate_proposal_id(self):
        p = parliament()
        propose(p, id="p1")
        with self.assertRaises(ValueError):
            propose(p, id="p1", author="bob")

    def test_unknown_proposal_status(self):
        with self.assertRaises(ValueError):
            parliament().proposal_status("nope")


class EvidenceTest(unittest.TestCase):
    def test_debate_score(self):
        p = parliament()
        proposal = propose(p)
        p.submit_evidence(make_evidence("alice", proposal.id, "support", "wait", 9, 0.8))
        p.submit_evidence(make_evidence("bob", proposal.id, "support", "wait", 8, 0.4))
        p.submit_evidence(make_evidence("carol", proposal.id, "oppose", "drops", 3, 0.5))
        self.assertAlmostEqual(p.debate_score(proposal.id), 0.7)

    def test_debate_score_no_evidence(self):
        p = parliament()
        proposal = propose(p)
        self.assertEqual(p.debate_score(proposal.id), 0.0)

    def test_debate_score_unknown_proposal(self):
        with self.assertRaises(ValueError):
            parliament().debate_score("nope")

    def test_non_member_evidence(self):
        p = parliament()
        proposal = propose(p)
        with self.assertRaises(ValueError):
            p.submit_evidence(
                make_evidence("mallory", proposal.id, "support", "wait", 9, 0.5)
            )

    def test_evidence_unknown_proposal(self):
        p = parliament()
        with self.assertRaises(ValueError):
            p.submit_evidence(make_evidence("alice", "nope", "support", "wait", 9, 0.5))

    def test_evidence_on_decided_proposal(self):
        p = parliament()
        proposal = propose(p)
        vote_all(p, proposal.id, {n: "yes" for n in ("alice", "bob", "carol")})
        p.close_vote(proposal.id, tick=2)
        with self.assertRaises(ValueError):
            p.submit_evidence(
                make_evidence("alice", proposal.id, "support", "wait", 9, 0.5)
            )

    def test_duplicate_evidence_id(self):
        p = parliament()
        proposal = propose(p)
        p.submit_evidence(
            make_evidence("alice", proposal.id, "support", "wait", 9, 0.5, id="e1")
        )
        with self.assertRaises(ValueError):
            p.submit_evidence(
                make_evidence("bob", proposal.id, "oppose", "wait", 9, 0.5, id="e1")
            )


class VotingTest(unittest.TestCase):
    def test_pass_enacts_law(self):
        p = parliament()
        proposal = propose(p, tick=10, sunset_ticks=50)
        vote_all(p, proposal.id, {"alice": "yes", "bob": "yes", "carol": "yes",
                                  "dave": "no"})
        law = p.close_vote(proposal.id, tick=12)
        self.assertIsNotNone(law)
        self.assertEqual(law.id, proposal.id)
        self.assertEqual(law.key, "rate_limit.bulk")
        self.assertEqual(law.value, 5.0)
        self.assertEqual(law.author, "alice")
        self.assertEqual(law.enacted_tick, 12)
        self.assertEqual(law.expires_tick, 62)
        self.assertEqual(law.status, "active")
        self.assertEqual(law.votes_for, 3.0)
        self.assertEqual(law.votes_against, 1.0)
        self.assertEqual(p.proposal_status(proposal.id), "enacted")
        self.assertEqual(p.current_rules(12), {"rate_limit.bulk": 5.0})
        self.assertEqual(p.active_laws(12), (law,))

    def test_threshold_failure_rejects(self):
        p = parliament()
        proposal = propose(p)
        vote_all(p, proposal.id, {"alice": "yes", "bob": "no", "carol": "no",
                                  "dave": "no"})
        self.assertIsNone(p.close_vote(proposal.id, tick=2))
        self.assertEqual(p.proposal_status(proposal.id), "rejected")
        self.assertEqual(p.current_rules(2), {})

    def test_tie_at_threshold_fails_strictly_greater(self):
        # 2 yes / (2 yes + 2 no) = 0.5 is not > 0.5.
        p = parliament()
        proposal = propose(p)
        vote_all(p, proposal.id, {"alice": "yes", "bob": "yes",
                                  "carol": "no", "dave": "no"})
        self.assertIsNone(p.close_vote(proposal.id, tick=2))
        self.assertEqual(p.proposal_status(proposal.id), "rejected")

    def test_supermajority_threshold(self):
        p = parliament(threshold=0.66)
        proposal = propose(p)
        vote_all(p, proposal.id, {"alice": "yes", "bob": "yes", "carol": "no",
                                  "dave": "yes"})
        # 3/4 = 0.75 > 0.66 passes.
        self.assertIsNotNone(p.close_vote(proposal.id, tick=2))

    def test_quorum_failure_rejects_even_if_unanimous(self):
        # 2 of 5 voting = 0.4 < 0.6 quorum.
        p = parliament()
        proposal = propose(p)
        vote_all(p, proposal.id, {"alice": "yes", "bob": "yes"})
        self.assertIsNone(p.close_vote(proposal.id, tick=2))
        self.assertEqual(p.proposal_status(proposal.id), "rejected")
        rejected = [e for e in p.history if e["event"] == "rejected"]
        self.assertEqual(rejected[0]["reason"], "quorum")

    def test_quorum_exactly_met(self):
        # 3 of 5 = 0.6 meets quorum (>=).
        p = parliament()
        proposal = propose(p)
        vote_all(p, proposal.id, {"alice": "yes", "bob": "yes", "carol": "yes"})
        self.assertIsNotNone(p.close_vote(proposal.id, tick=2))

    def test_abstentions_count_toward_quorum(self):
        # 1 yes + 2 abstain = 3/5 quorum; threshold uses yes/(yes+no) = 1.
        p = parliament()
        proposal = propose(p)
        vote_all(p, proposal.id, {"alice": "yes", "bob": "abstain",
                                  "carol": "abstain"})
        law = p.close_vote(proposal.id, tick=2)
        self.assertIsNotNone(law)
        self.assertEqual(law.votes_for, 1.0)
        self.assertEqual(law.votes_against, 0.0)

    def test_abstentions_excluded_from_threshold_denominator(self):
        # 2 yes, 1 no, 2 abstain: 2/3 > 0.5 passes (2/5 would not).
        p = parliament()
        proposal = propose(p)
        vote_all(p, proposal.id, {"alice": "yes", "bob": "yes", "carol": "no",
                                  "dave": "abstain", "erin": "abstain"})
        self.assertIsNotNone(p.close_vote(proposal.id, tick=2))

    def test_all_abstain_fails(self):
        p = parliament()
        proposal = propose(p)
        vote_all(p, proposal.id, {"alice": "abstain", "bob": "abstain",
                                  "carol": "abstain", "dave": "abstain"})
        self.assertIsNone(p.close_vote(proposal.id, tick=2))
        self.assertEqual(p.proposal_status(proposal.id), "rejected")

    def test_no_votes_fails_quorum(self):
        p = parliament()
        proposal = propose(p)
        self.assertIsNone(p.close_vote(proposal.id, tick=2))
        self.assertEqual(p.proposal_status(proposal.id), "rejected")

    def test_duplicate_vote(self):
        p = parliament()
        proposal = propose(p)
        p.cast_vote(Vote(voter="alice", proposal_id=proposal.id, choice="yes"))
        with self.assertRaises(ValueError):
            p.cast_vote(Vote(voter="alice", proposal_id=proposal.id, choice="no"))

    def test_non_member_vote(self):
        p = parliament()
        proposal = propose(p)
        with self.assertRaises(ValueError):
            p.cast_vote(Vote(voter="mallory", proposal_id=proposal.id, choice="yes"))

    def test_vote_unknown_proposal(self):
        p = parliament()
        with self.assertRaises(ValueError):
            p.cast_vote(Vote(voter="alice", proposal_id="nope", choice="yes"))

    def test_vote_on_decided_proposal(self):
        p = parliament()
        proposal = propose(p)
        vote_all(p, proposal.id, {"alice": "yes", "bob": "yes", "carol": "yes"})
        p.close_vote(proposal.id, tick=2)
        with self.assertRaises(ValueError):
            p.cast_vote(Vote(voter="dave", proposal_id=proposal.id, choice="yes"))

    def test_close_unknown_proposal(self):
        with self.assertRaises(ValueError):
            parliament().close_vote("nope", tick=0)

    def test_close_twice(self):
        p = parliament()
        proposal = propose(p)
        vote_all(p, proposal.id, {"alice": "yes", "bob": "yes", "carol": "yes"})
        p.close_vote(proposal.id, tick=2)
        with self.assertRaises(ValueError):
            p.close_vote(proposal.id, tick=3)

    def test_close_rejected_twice(self):
        p = parliament()
        proposal = propose(p)
        p.close_vote(proposal.id, tick=2)
        with self.assertRaises(ValueError):
            p.close_vote(proposal.id, tick=3)


class WeightTest(unittest.TestCase):
    def test_registered_weights_tally(self):
        p = Parliament(quorum=0.5, threshold=0.5)
        p.register_member("big", weight=3.0)
        p.register_member("small-a", weight=1.0)
        p.register_member("small-b", weight=1.0)
        proposal = propose(p, author="big")
        vote_all(p, proposal.id, {"big": "yes", "small-a": "no", "small-b": "no"})
        law = p.close_vote(proposal.id, tick=2)
        self.assertIsNotNone(law)  # 3/(3+2) > 0.5
        self.assertEqual(law.votes_for, 3.0)
        self.assertEqual(law.votes_against, 2.0)

    def test_weight_spoofing_ignored(self):
        # alice (registered 1.0) claims weight 1000 on her ballot; the tally
        # must use 1.0, so 1 yes vs 2 no fails.
        p = parliament()
        proposal = propose(p)
        p.cast_vote(Vote(voter="alice", proposal_id=proposal.id, choice="yes",
                         weight=1000.0))
        vote_all(p, proposal.id, {"bob": "no", "carol": "no", "dave": "abstain"})
        self.assertIsNone(p.close_vote(proposal.id, tick=2))
        self.assertEqual(p.proposal_status(proposal.id), "rejected")

    def test_weight_spoofing_recorded_tally(self):
        p = parliament()
        proposal = propose(p)
        p.cast_vote(Vote(voter="alice", proposal_id=proposal.id, choice="yes",
                         weight=1000.0))
        vote_all(p, proposal.id, {"bob": "yes", "carol": "yes"})
        law = p.close_vote(proposal.id, tick=2)
        self.assertEqual(law.votes_for, 3.0)  # not 1002.0

    def test_quorum_uses_registered_weight(self):
        p = Parliament(quorum=0.6, threshold=0.5)
        p.register_member("big", weight=4.0)
        p.register_member("small", weight=1.0)
        proposal = propose(p, author="big")
        # Only small votes, claiming huge weight: 1/5 < 0.6 quorum.
        p.cast_vote(Vote(voter="small", proposal_id=proposal.id, choice="yes",
                         weight=999.0))
        self.assertIsNone(p.close_vote(proposal.id, tick=2))


class SunsetTest(unittest.TestCase):
    def enact(self, p, tick=0, sunset_ticks=50, **kwargs):
        proposal = propose(p, tick=tick, sunset_ticks=sunset_ticks, **kwargs)
        vote_all(p, proposal.id, {"alice": "yes", "bob": "yes", "carol": "yes"})
        return p.close_vote(proposal.id, tick=tick)

    def test_expiry_at_sunset_boundary(self):
        p = parliament()
        law = self.enact(p, tick=10, sunset_ticks=50)  # expires at 60
        self.assertEqual(p.active_laws(59), (law,))
        self.assertEqual(law.status, "active")
        expired = p.expire_laws(60)  # expires_tick <= tick
        self.assertEqual(expired, [law])
        self.assertEqual(law.status, "expired")
        self.assertEqual(p.active_laws(60), ())
        self.assertEqual(p.current_rules(60), {})

    def test_expire_is_idempotent(self):
        p = parliament()
        self.enact(p, tick=0, sunset_ticks=10)
        self.assertEqual(len(p.expire_laws(10)), 1)
        self.assertEqual(p.expire_laws(20), [])
        expired_events = [e for e in p.history if e["event"] == "expired"]
        self.assertEqual(len(expired_events), 1)

    def test_current_rules_expires_lazily(self):
        p = parliament()
        law = self.enact(p, tick=0, sunset_ticks=10)
        self.assertEqual(p.current_rules(9), {"rate_limit.bulk": 5.0})
        self.assertEqual(p.current_rules(10), {})
        self.assertEqual(law.status, "expired")

    def test_current_rules_absent_keys_and_multiple_laws(self):
        p = parliament()
        self.enact(p, key="rate_limit.bulk", value=5.0)
        self.enact(p, key="reserve.urgent", value=0.3, author="bob")
        rules = p.current_rules(1)
        self.assertEqual(rules, {"rate_limit.bulk": 5.0, "reserve.urgent": 0.3})
        self.assertNotIn("priority.bulk", rules)


class SupersedeTest(unittest.TestCase):
    def test_new_law_supersedes_old_on_same_key(self):
        p = parliament()
        first = propose(p, value=5.0, id="p1")
        vote_all(p, first.id, {"alice": "yes", "bob": "yes", "carol": "yes"})
        law1 = p.close_vote(first.id, tick=1)

        second = propose(p, value=8.0, id="p2", author="bob", tick=5)
        vote_all(p, second.id, {"alice": "yes", "bob": "yes", "carol": "yes"})
        law2 = p.close_vote(second.id, tick=6)

        self.assertEqual(law1.status, "superseded")
        self.assertEqual(law2.status, "active")
        self.assertEqual(p.active_laws(6), (law2,))
        self.assertEqual(p.current_rules(6), {"rate_limit.bulk": 8.0})
        events = [e["event"] for e in p.history]
        self.assertIn("superseded", events)

    def test_other_keys_not_superseded(self):
        p = parliament()
        first = propose(p, key="rate_limit.bulk", value=5.0)
        vote_all(p, first.id, {"alice": "yes", "bob": "yes", "carol": "yes"})
        law1 = p.close_vote(first.id, tick=1)
        second = propose(p, key="priority.bulk", value=2.0, author="bob")
        vote_all(p, second.id, {"alice": "yes", "bob": "yes", "carol": "yes"})
        p.close_vote(second.id, tick=2)
        self.assertEqual(law1.status, "active")
        self.assertEqual(len(p.active_laws(2)), 2)

    def test_already_expired_law_expires_not_superseded(self):
        p = parliament()
        first = propose(p, value=5.0, sunset_ticks=10)
        vote_all(p, first.id, {"alice": "yes", "bob": "yes", "carol": "yes"})
        law1 = p.close_vote(first.id, tick=0)
        second = propose(p, value=8.0, author="bob", tick=20)
        vote_all(p, second.id, {"alice": "yes", "bob": "yes", "carol": "yes"})
        p.close_vote(second.id, tick=20)
        self.assertEqual(law1.status, "expired")


class RepealTest(unittest.TestCase):
    def enact_bulk_cap(self, p, sunset_ticks=100):
        proposal = propose(p, value=5.0, sunset_ticks=sunset_ticks)
        vote_all(p, proposal.id, {"alice": "yes", "bob": "yes", "carol": "yes"})
        return p.close_vote(proposal.id, tick=1)

    def test_repeal_active_law(self):
        p = parliament()
        law = self.enact_bulk_cap(p)
        repeal = propose(p, action="repeal", value=0.0, author="bob", tick=10,
                         title="Repeal bulk cap")
        vote_all(p, repeal.id, {"alice": "yes", "bob": "yes", "carol": "yes",
                                "dave": "no"})
        returned = p.close_vote(repeal.id, tick=11)
        self.assertIs(returned, law)
        self.assertEqual(law.status, "repealed")
        self.assertEqual(p.proposal_status(repeal.id), "repealed")
        self.assertEqual(p.current_rules(11), {})
        self.assertEqual(p.active_laws(11), ())

    def test_repeal_with_no_active_law_still_passes(self):
        p = parliament()
        repeal = propose(p, action="repeal", value=0.0, title="Repeal nothing")
        vote_all(p, repeal.id, {"alice": "yes", "bob": "yes", "carol": "yes"})
        self.assertIsNone(p.close_vote(repeal.id, tick=2))
        self.assertEqual(p.proposal_status(repeal.id), "repealed")
        repealed = [e for e in p.history if e["event"] == "repealed"]
        self.assertEqual(len(repealed), 1)
        self.assertIsNone(repealed[0]["law_id"])

    def test_failed_repeal_leaves_law_active(self):
        p = parliament()
        law = self.enact_bulk_cap(p)
        repeal = propose(p, action="repeal", value=0.0, author="bob")
        vote_all(p, repeal.id, {"alice": "no", "bob": "yes", "carol": "no",
                                "dave": "no"})
        self.assertIsNone(p.close_vote(repeal.id, tick=5))
        self.assertEqual(p.proposal_status(repeal.id), "rejected")
        self.assertEqual(law.status, "active")
        self.assertEqual(p.current_rules(5), {"rate_limit.bulk": 5.0})

    def test_repeal_quorum_failure(self):
        p = parliament()
        law = self.enact_bulk_cap(p)
        repeal = propose(p, action="repeal", value=0.0, author="bob")
        vote_all(p, repeal.id, {"bob": "yes"})
        self.assertIsNone(p.close_vote(repeal.id, tick=5))
        self.assertEqual(p.proposal_status(repeal.id), "rejected")
        self.assertEqual(law.status, "active")

    def test_repeal_only_affects_its_key(self):
        p = parliament()
        bulk = self.enact_bulk_cap(p)
        other = propose(p, key="reserve.urgent", value=0.3, author="bob")
        vote_all(p, other.id, {"alice": "yes", "bob": "yes", "carol": "yes"})
        reserve = p.close_vote(other.id, tick=2)
        repeal = propose(p, action="repeal", value=0.0, author="carol")
        vote_all(p, repeal.id, {"alice": "yes", "bob": "yes", "carol": "yes"})
        p.close_vote(repeal.id, tick=3)
        self.assertEqual(bulk.status, "repealed")
        self.assertEqual(reserve.status, "active")
        self.assertEqual(p.current_rules(3), {"reserve.urgent": 0.3})


class HistoryTest(unittest.TestCase):
    def test_event_sequence_and_shape(self):
        p = Parliament()
        p.register_member("alice")
        p.register_member("bob")
        proposal = propose(p, tick=1)
        p.submit_evidence(
            make_evidence("bob", proposal.id, "support", "wait", 9, 0.5, tick=2)
        )
        vote_all(p, proposal.id, {"alice": "yes", "bob": "yes"}, tick=3)
        p.close_vote(proposal.id, tick=4)
        p.expire_laws(1000)
        events = [e["event"] for e in p.history]
        self.assertEqual(
            events,
            ["member", "member", "proposal", "evidence", "vote", "vote",
             "enacted", "expired"],
        )
        for event in p.history:
            self.assertIn("tick", event)
            self.assertIn("event", event)
        ticks = [e["tick"] for e in p.history]
        self.assertEqual(ticks, sorted(ticks))

    def test_history_is_a_copy(self):
        p = parliament(members=("alice",))
        p.history[0]["event"] = "tampered"
        self.assertEqual(p.history[0]["event"], "member")

    def test_deterministic_history(self):
        def run():
            p = parliament()
            proposal = propose(p, id="p1")
            vote_all(p, proposal.id, {"alice": "yes", "bob": "yes", "carol": "no"})
            p.close_vote(proposal.id, tick=2)
            return p.history

        self.assertEqual(run(), run())


if __name__ == "__main__":
    unittest.main()
