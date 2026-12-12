import unittest

try:
    from parliament.agents import make_agents
    from parliament.cli import main as cli_main
    from parliament.sim import generate_arrivals, run_simulation
    from parliament.system import CLASSES, DEFAULT_RULES
except ModuleNotFoundError as exc:  # Slice A not merged yet
    if exc.name in ("parliament.protocol", "parliament.chamber"):
        raise unittest.SkipTest(
            "Slice A (parliament.protocol/chamber) not present yet"
        )
    raise


def _metrics(**overrides):
    metrics = {
        "urgent_mean_wait": 0.0,
        "mean_wait": 0.0,
        "fairness": 1.0,
        "completion_ratio": {cls: 1.0 for cls in CLASSES},
        "dropped_ratio": 0.0,
        "queue_lengths": {cls: 0 for cls in CLASSES},
        "recent_changes": {},
        "law_expiry": {},
    }
    metrics.update(overrides)
    return metrics


class AgentsTest(unittest.TestCase):
    def setUp(self):
        self.agents = {agent.name: agent for agent in make_agents()}

    def test_five_named_agents(self):
        self.assertEqual(
            list(self.agents),
            ["urgent-advocate", "bulk-advocate", "fairness",
             "efficiency", "stability"],
        )

    def test_quiet_system_no_proposals(self):
        for agent in self.agents.values():
            self.assertIsNone(
                agent.maybe_propose(_metrics(), dict(DEFAULT_RULES), 25),
                agent.name,
            )

    def test_urgent_advocate_reacts_to_wait(self):
        proposal = self.agents["urgent-advocate"].maybe_propose(
            _metrics(urgent_mean_wait=9.0), dict(DEFAULT_RULES), 25
        )
        self.assertIsNotNone(proposal)
        self.assertEqual(proposal.key, "reserve.urgent")
        self.assertGreater(proposal.value, 0)
        self.assertEqual(proposal.author, "urgent-advocate")
        self.assertGreater(proposal.sunset_ticks, 0)

    def test_bulk_advocate_reacts_to_low_ratio(self):
        metrics = _metrics(
            fairness=0.7,
            completion_ratio={"urgent": 1.0, "normal": 0.9, "bulk": 0.2},
        )
        proposal = self.agents["bulk-advocate"].maybe_propose(
            metrics, dict(DEFAULT_RULES), 25
        )
        self.assertIsNotNone(proposal)
        self.assertEqual(proposal.key, "priority.bulk")

    def test_efficiency_limits_backlogged_class(self):
        metrics = _metrics(queue_lengths={"urgent": 0, "normal": 10, "bulk": 300})
        proposal = self.agents["efficiency"].maybe_propose(
            metrics, dict(DEFAULT_RULES), 25
        )
        self.assertIsNotNone(proposal)
        self.assertEqual(proposal.key, "rate_limit.bulk")

    def test_stability_proposes_repeal_of_thrashing_law(self):
        metrics = _metrics(recent_changes={"reserve.urgent": 5})
        rules = dict(DEFAULT_RULES, **{"reserve.urgent": 0.4})
        proposal = self.agents["stability"].maybe_propose(metrics, rules, 25)
        self.assertIsNotNone(proposal)
        self.assertEqual(proposal.action, "repeal")
        self.assertEqual(proposal.key, "reserve.urgent")

    def test_evaluate_cites_observed_metric(self):
        metrics = _metrics(urgent_mean_wait=9.0)
        proposal = self.agents["urgent-advocate"].maybe_propose(
            metrics, dict(DEFAULT_RULES), 25
        )
        choice, evidence = self.agents["efficiency"].evaluate(
            proposal, metrics, dict(DEFAULT_RULES)
        )
        self.assertEqual(choice, "yes")
        self.assertIsNotNone(evidence)
        self.assertEqual(evidence.metric, "urgent_mean_wait")
        self.assertEqual(evidence.observed, 9.0)
        self.assertEqual(evidence.stance, "support")
        # The bulk advocate opposes reserving capacity for urgent.
        choice, evidence = self.agents["bulk-advocate"].evaluate(
            proposal, metrics, dict(DEFAULT_RULES)
        )
        self.assertEqual(choice, "no")
        self.assertEqual(evidence.stance, "oppose")

    def test_agents_are_deterministic(self):
        metrics = _metrics(
            urgent_mean_wait=9.0, fairness=0.6,
            completion_ratio={"urgent": 0.9, "normal": 0.8, "bulk": 0.1},
            queue_lengths={"urgent": 40, "normal": 20, "bulk": 200},
        )
        for agent in self.agents.values():
            first = agent.maybe_propose(metrics, dict(DEFAULT_RULES), 50)
            second = agent.maybe_propose(metrics, dict(DEFAULT_RULES), 50)
            self.assertEqual(first, second, agent.name)


class SimulationTest(unittest.TestCase):
    def test_identical_arrivals_across_modes(self):
        # Same seed -> same arrival stream, so totals match across modes.
        results = {
            mode: run_simulation(seed=7, ticks=200, mode=mode, scenario="shifting")
            for mode in ("legislated", "fixed", "no_rules")
        }
        arrivals = [r["arrivals"] for r in results.values()]
        self.assertEqual(arrivals[0], arrivals[1])
        self.assertEqual(arrivals[1], arrivals[2])
        stream = generate_arrivals(7, 200, "shifting")
        for cls in CLASSES:
            self.assertEqual(
                arrivals[0][cls], sum(tick[cls] for tick in stream)
            )

    def test_deterministic_per_seed(self):
        first = run_simulation(seed=3, ticks=300, mode="legislated", scenario="flood")
        second = run_simulation(seed=3, ticks=300, mode="legislated", scenario="flood")
        self.assertEqual(first, second)

    def test_result_shape_and_score(self):
        result = run_simulation(seed=42, ticks=600, mode="legislated",
                                scenario="shifting")
        for key in ("mode", "scenario", "seed", "ticks", "completed", "dropped",
                    "completion_ratio", "urgent_mean_wait", "mean_wait",
                    "fairness", "proposals", "laws_enacted", "laws_expired",
                    "laws_repealed", "laws_superseded", "score"):
            self.assertIn(key, result)
        total_ratio = sum(result["completed"].values()) / sum(result["arrivals"].values())
        expected = total_ratio - 0.01 * result["urgent_mean_wait"] \
            - 0.5 * (1.0 - result["fairness"])
        self.assertAlmostEqual(result["score"], expected)
        self.assertGreater(result["proposals"], 0)
        self.assertGreater(result["laws_enacted"], 0)

    def test_laws_expire_by_sunset(self):
        result = run_simulation(seed=42, ticks=600, mode="legislated",
                                scenario="flood")
        self.assertGreater(result["laws_expired"], 0)

    def test_fixed_and_no_rules_make_no_laws(self):
        for mode in ("fixed", "no_rules"):
            result = run_simulation(seed=1, ticks=200, mode=mode, scenario="stable")
            self.assertEqual(result["proposals"], 0)
            self.assertEqual(result["laws_enacted"], 0)

    def test_legislated_beats_no_rules_on_urgent_wait_under_shifting(self):
        legislated = run_simulation(seed=42, ticks=600, mode="legislated",
                                    scenario="shifting")
        no_rules = run_simulation(seed=42, ticks=600, mode="no_rules",
                                  scenario="shifting")
        self.assertLess(legislated["urgent_mean_wait"],
                        no_rules["urgent_mean_wait"])

    def test_invalid_mode_scenario_ticks(self):
        with self.assertRaises(ValueError):
            run_simulation(mode="anarchy")
        with self.assertRaises(ValueError):
            run_simulation(scenario="chaos")
        with self.assertRaises(ValueError):
            run_simulation(ticks=0)


class CliTest(unittest.TestCase):
    def test_usage_errors_exit_2(self):
        self.assertEqual(cli_main([]), 2)
        self.assertEqual(cli_main(["bogus"]), 2)
        self.assertEqual(cli_main(["demo", "extra"]), 2)


if __name__ == "__main__":
    unittest.main()
