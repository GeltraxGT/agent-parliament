"""Contract tests for Slice C: SPEC.md and the self-contained web demo.

These tests pin the deliverables named in CONTRACT.md (issue #3):
the files exist, the demo references no external resources, and the
honest labels / protocol vocabulary the contract requires are present.
They intentionally do not depend on Slices A or B.
"""

import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WEB = ROOT / "web"
SPEC = ROOT / "SPEC.md"
INDEX = WEB / "index.html"
CSS = WEB / "parliament.css"
JS = WEB / "parliament.js"


def read(path):
    return path.read_text(encoding="utf-8")


class FilesExistTest(unittest.TestCase):
    def test_spec_exists_and_is_substantial(self):
        self.assertTrue(SPEC.is_file(), "SPEC.md is missing")
        self.assertGreater(len(read(SPEC)), 4000)

    def test_web_files_exist(self):
        for path in (INDEX, CSS, JS):
            self.assertTrue(path.is_file(), f"{path.relative_to(ROOT)} is missing")
            self.assertGreater(len(read(path)), 500, f"{path} looks like a stub")

    def test_index_links_local_assets(self):
        html = read(INDEX)
        self.assertIn('href="parliament.css"', html)
        self.assertIn('src="parliament.js"', html)


class NoExternalResourcesTest(unittest.TestCase):
    def test_no_external_urls_anywhere_in_web(self):
        for path in (INDEX, CSS, JS):
            text = read(path)
            self.assertNotRegex(text, r"https?://", f"external URL in {path.name}")
            self.assertNotRegex(
                text, r"""(?:src|href)\s*=\s*["']//""",
                f"protocol-relative external resource in {path.name}",
            )
            self.assertNotRegex(
                text, r"url\(\s*['\"]?//", f"external CSS url() in {path.name}"
            )
            self.assertNotIn("@import", text, f"CSS @import in {path.name}")

    def test_no_network_calls_in_js(self):
        js = read(JS)
        for forbidden in ("fetch(", "XMLHttpRequest", "WebSocket", "sendBeacon"):
            self.assertNotIn(forbidden, js)


class DemoLabelsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.html = read(INDEX)
        cls.css = read(CSS)
        cls.js = read(JS)
        cls.web_text = cls.html + cls.css + cls.js

    def test_honest_labels_present(self):
        for label in ("in-browser simulation", "programmatic agents", "No LLM"):
            self.assertIn(label, self.html)

    def test_five_seats_named(self):
        for seat in (
            "urgent-advocate",
            "bulk-advocate",
            "fairness",
            "efficiency",
            "stability",
        ):
            self.assertIn(seat, self.web_text)

    def test_mode_toggle_labels(self):
        for label in ("Legislated", "Fixed rules", "No rules"):
            self.assertIn(label, self.html)
        for mode in ("legislated", "fixed", "no_rules"):
            self.assertIn(mode, self.js)

    def test_controls_and_loading_state(self):
        for element_id in ("btn-step", "btn-play", "btn-reset", "loading"):
            self.assertIn(f'id="{element_id}"', self.html)
        self.assertIn("Convening parliament", self.html)

    def test_protocol_vocabulary_in_demo(self):
        for word in (
            "quorum",
            "sunset",
            "evidence",
            "Vote tally",
            "Law book",
            "registered weight",
            "bulk flood",
            "urgent surge",
            "capacity drop",
            "fairness",
        ):
            self.assertIn(word.lower(), self.web_text.lower(), f"missing: {word}")

    def test_reduced_motion_and_keyboard_support(self):
        self.assertIn("prefers-reduced-motion", self.css)
        self.assertIn("prefers-reduced-motion", self.js)
        self.assertIn("keydown", self.js)
        self.assertIn("Keyboard:", self.html)

    def test_status_in_words_not_colour_alone(self):
        # Verdicts and law states are rendered as sentences, and the
        # live status region announces them to assistive tech.
        self.assertIn('aria-live="polite"', self.html)
        self.assertIn("sunsets in", self.js)
        self.assertIn("Quorum", self.js)

    def test_js_implements_protocol_not_canned_animation(self):
        # The miniature must contain the real decision rules, not just
        # playback of fixed numbers.
        for token in (
            "closeVote",
            "expireLaws",
            "debateScore",
            "castVote",
            "superseded",
            "repealed",
            "registered weight",
            "runComparison",
        ):
            self.assertIn(token, self.js, f"JS miniature missing: {token}")


class SpecContentTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.spec = read(SPEC)

    def test_explicitly_not_ietf(self):
        self.assertIn("not an IETF RFC", self.spec)

    def test_message_types_and_field_tables(self):
        for heading in ("### 5.1 Proposal", "### 5.2 Evidence",
                        "### 5.3 Vote", "### 5.4 Law"):
            self.assertIn(heading, self.spec)
        for field in ("sunset_ticks", "proposal_id", "stance", "strength",
                      "choice", "abstain", "enacted_tick", "expires_tick",
                      "votes_for", "votes_against"):
            self.assertIn(field, self.spec)

    def test_rule_key_registry_has_all_seven_keys(self):
        for key in (
            "rate_limit.urgent", "rate_limit.normal", "rate_limit.bulk",
            "priority.urgent", "priority.normal", "priority.bulk",
            "reserve.urgent",
        ):
            self.assertIn(f"`{key}`", self.spec)

    def test_voting_semantics_documented(self):
        for phrase in ("Quorum", "Threshold", "Abstention",
                       "strict", "lack of quorum"):
            self.assertIn(phrase.lower(), self.spec.lower())

    def test_law_lifecycle_documented(self):
        for phrase in ("supersede", "repeal", "expiry", "sunset",
                       "re-proposed and re-passed"):
            self.assertIn(phrase.lower(), self.spec.lower())

    def test_registered_weight_anti_spoofing(self):
        self.assertIn("advisory only", self.spec)
        self.assertIn("registered weight", self.spec.lower())
        self.assertIn("spoof", self.spec.lower())

    def test_security_considerations(self):
        for threat in ("Vote buying", "Sybil", "Proposal spam",
                       "Constituency capture", "Evidence fabrication"):
            self.assertIn(threat, self.spec)

    def test_honest_limits(self):
        for phrase in ("Programmatic agents, no LLM", "Toy polity",
                       "No identity, transport, or authentication"):
            self.assertIn(phrase, self.spec)


if __name__ == "__main__":
    unittest.main()
