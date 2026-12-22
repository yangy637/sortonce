"""SortOnce tests: classification, recall path, handover, metrics.

Run: python3 -m unittest discover -s tests -v
All tests run against the local fallback backend (no API key needed); the
Meko client shares the same interface.
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sortonce import seed_data
from sortonce.agents import classify, estimate_tokens
from sortonce.demo import run_demo
from sortonce.local_backend import LocalBackend
from sortonce.seed_data import Incident


def make_incident(**signals):
    base = {"read_rate_before": 98.0, "read_rate_now": 98.0,
            "minutes_degraded": 1, "label_condition": "intact",
            "posture": "normal", "neighbour_scanners_healthy": True}
    base.update(signals)
    return Incident("INC-T", "S1", "1", "test shift", "note", base, [])


class TestClassification(unittest.TestCase):
    def test_dirty_scanner_head(self):
        cls, conf, _ = classify(seed_data.INCIDENT_1)
        self.assertEqual(cls, "dirty_scanner_head")
        self.assertGreater(conf, 0.8)

    def test_damaged_barcode(self):
        cls, _, _ = classify(seed_data.INCIDENT_3)
        self.assertEqual(cls, "damaged_barcode")

    def test_bad_posture(self):
        cls, _, _ = classify(make_incident(posture="tilted"))
        self.assertEqual(cls, "bad_posture")

    def test_unrecognized(self):
        cls, conf, _ = classify(make_incident())
        self.assertEqual(cls, "unrecognized")
        self.assertLess(conf, 0.6)

    def test_label_damage_beats_read_rate(self):
        # Torn label + big drop: still a label problem first.
        cls, _, _ = classify(make_incident(
            label_condition="smudged", read_rate_now=70.0))
        self.assertEqual(cls, "damaged_barcode")


class TestLocalBackend(unittest.TestCase):
    def setUp(self):
        self.backend = LocalBackend()

    def test_memory_roundtrip_and_promote(self):
        mid = self.backend.memory_add(
            "VERIFIED FIX for dirty scanner head: wipe the window",
            agent_id="a1")
        hits = self.backend.memory_search("dirty scanner head fix", "a2")
        self.assertTrue(hits)
        self.assertEqual(hits[0]["id"], mid)
        moved = self.backend.memory_promote([mid], agent_id="a1")
        self.assertEqual(moved, [mid])
        # after promotion it is shared knowledge, searchable by others
        kb = self.backend.knowledgebase_search("dirty scanner head", "a2")
        self.assertTrue(any("VERIFIED FIX" in h["text"] for h in kb))
        self.assertEqual(self.backend.memory_get_all("a1"), [])

    def test_artifact_roundtrip(self):
        digest = self.backend.artifact_put(
            "r.md", b"# report\n", "text/markdown", agent_id="a1")
        self.assertEqual(len(digest), 64)
        self.assertEqual(self.backend.artifact_get(digest, "a1"),
                         "# report\n")

    def test_conversation_dedup_by_session(self):
        c1 = self.backend.conversation_create("a1", "sess-1", "t")
        c2 = self.backend.conversation_create("a1", "sess-1", "t")
        self.assertEqual(c1, c2)


class TestDemoFlow(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.result = run_demo(backend=LocalBackend(), verbose=False)

    def test_incident1_no_recall_yet(self):
        # SOP helps, but no verified fix exists to recall on day 1
        self.assertEqual(self.result["diagnoses"][0].path, "sop_guided")

    def test_incident2_recalled(self):
        diag = self.result["diagnoses"][1]
        self.assertEqual(diag.path, "recall")
        self.assertIn("INC-2026-1201", diag.action + diag.decision_trace
                      if "INC-2026-1201" in diag.action
                      else diag.decision_trace + diag.action)
        self.assertLess(diag.steps, self.result["diagnoses"][0].steps)

    def test_decision_trace_cites_memory(self):
        trace = self.result["diagnoses"][1].decision_trace
        self.assertIn("shared memory", trace)

    def test_handover_promotes_and_stores_artifact(self):
        self.assertEqual(len(self.result["promoted"]), 3)
        self.assertIn("Shift handover report", self.result["report"])
        self.assertEqual(len(self.result["artifact_hash"]), 64)

    def test_metrics_are_real_and_favour_retrieval(self):
        m = self.result["metrics"]
        self.assertGreater(m["raw_shift_log_chars"],
                           m["retrieved_slice_chars"])
        self.assertGreater(m["context_reduction_x"], 5)
        self.assertEqual(m["incident2_path"], "recall")


class TestTokenEstimate(unittest.TestCase):
    def test_estimate(self):
        self.assertEqual(estimate_tokens(""), 0)
        self.assertEqual(estimate_tokens("abcd"), 1)
        self.assertEqual(estimate_tokens("abcde"), 2)


if __name__ == "__main__":
    unittest.main()
