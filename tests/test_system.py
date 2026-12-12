import unittest

from parliament.system import CLASSES, DEFAULT_RULES, SharedSystem, jain


class JainTest(unittest.TestCase):
    def test_equal_values_are_perfectly_fair(self):
        self.assertAlmostEqual(jain([1.0, 1.0, 1.0]), 1.0)

    def test_empty_and_all_zero_are_one(self):
        self.assertEqual(jain([]), 1.0)
        self.assertEqual(jain([0, 0, 0]), 1.0)

    def test_unequal_values(self):
        # (1+0)^2 / (2*(1+0)) = 0.5
        self.assertAlmostEqual(jain([1.0, 0.0]), 0.5)
        self.assertLess(jain([1.0, 0.5, 0.1]), jain([1.0, 0.9, 0.8]))


class SharedSystemTest(unittest.TestCase):
    def test_default_rules_shape(self):
        self.assertEqual(DEFAULT_RULES["priority.urgent"], 3.0)
        self.assertEqual(DEFAULT_RULES["priority.normal"], 2.0)
        self.assertEqual(DEFAULT_RULES["priority.bulk"], 1.0)
        self.assertEqual(DEFAULT_RULES["reserve.urgent"], 0.0)
        self.assertFalse(any(k.startswith("rate_limit.") for k in DEFAULT_RULES))

    def test_absent_rate_limit_is_unlimited(self):
        system = SharedSystem(capacity=10)
        result = system.step(0, {"bulk": 50}, dict(DEFAULT_RULES))
        self.assertEqual(result["admitted"]["bulk"], 50)
        self.assertEqual(result["dropped"]["bulk"], 0)

    def test_rate_limit_drops_excess(self):
        system = SharedSystem(capacity=10)
        rules = dict(DEFAULT_RULES, **{"rate_limit.bulk": 5})
        result = system.step(0, {"bulk": 12}, rules)
        self.assertEqual(result["admitted"]["bulk"], 5)
        self.assertEqual(result["dropped"]["bulk"], 7)
        self.assertEqual(result["completed"]["bulk"], 5)
        self.assertEqual(result["queue_lengths"]["bulk"], 0)

    def test_capacity_never_exceeded_and_work_conserving(self):
        system = SharedSystem(capacity=30)
        result = system.step(
            0, {"urgent": 1, "normal": 1, "bulk": 100}, dict(DEFAULT_RULES)
        )
        # Only 2 non-bulk requests exist, so bulk takes the idle capacity.
        self.assertEqual(sum(result["completed"].values()), 30)
        self.assertEqual(result["completed"]["urgent"], 1)
        self.assertEqual(result["completed"]["normal"], 1)
        self.assertEqual(result["completed"]["bulk"], 28)

    def test_priority_weights_split_capacity(self):
        system = SharedSystem(capacity=30)
        result = system.step(
            0, {"urgent": 30, "normal": 30, "bulk": 30}, dict(DEFAULT_RULES)
        )
        # Weights 3:2:1 over 30 slots.
        self.assertEqual(result["completed"], {"urgent": 15, "normal": 10, "bulk": 5})

    def test_reserve_serves_urgent_first(self):
        system = SharedSystem(capacity=30)
        rules = dict(DEFAULT_RULES, **{"reserve.urgent": 0.5})
        result = system.step(0, {"urgent": 30, "normal": 30, "bulk": 30}, rules)
        # 15 reserved for urgent, remaining 15 split 3:2:1 -> 8/5/2
        # (largest remainder: quotas 7.5/5/2.5, tie to urgent first).
        self.assertEqual(result["completed"]["urgent"], 23)
        self.assertEqual(sum(result["completed"].values()), 30)

    def test_unused_reserve_is_redistributed(self):
        system = SharedSystem(capacity=30)
        rules = dict(DEFAULT_RULES, **{"reserve.urgent": 0.9})
        result = system.step(0, {"urgent": 2, "bulk": 100}, rules)
        self.assertEqual(result["completed"]["urgent"], 2)
        self.assertEqual(result["completed"]["bulk"], 28)

    def test_waits_are_fifo_age(self):
        system = SharedSystem(capacity=1)
        rules = {"priority.urgent": 1, "priority.normal": 1,
                 "priority.bulk": 1, "reserve.urgent": 0.0}
        first = system.step(0, {"bulk": 3}, rules)
        self.assertEqual(first["waits"], [("bulk", 0)])
        second = system.step(5, {}, rules)
        self.assertEqual(second["waits"], [("bulk", 5)])
        self.assertEqual(second["queue_lengths"]["bulk"], 1)

    def test_all_classes_present_in_result(self):
        system = SharedSystem()
        result = system.step(0, {}, dict(DEFAULT_RULES))
        for key in ("admitted", "dropped", "completed", "queue_lengths"):
            self.assertEqual(set(result[key]), set(CLASSES))
        self.assertEqual(result["waits"], [])

    def test_invalid_inputs_raise(self):
        with self.assertRaises(ValueError):
            SharedSystem(capacity=0)
        system = SharedSystem()
        with self.assertRaises(ValueError):
            system.step(0, {"mystery": 1}, dict(DEFAULT_RULES))
        with self.assertRaises(ValueError):
            system.step(0, {"bulk": -1}, dict(DEFAULT_RULES))
        with self.assertRaises(ValueError):
            system.step(0, {"bulk": 1}, dict(DEFAULT_RULES, **{"reserve.urgent": 1.5}))


if __name__ == "__main__":
    unittest.main()
