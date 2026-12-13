"""Controls for the observation-only composition helper."""
import unittest

from composition_helper import Probe, Step, run_case


class HelperTests(unittest.TestCase):
    def execute(self, expected=1, fail=False):
        state = {"value": 0, "events": []}

        def admit():
            state["value"] += 1
            state["events"].append("admitted")
            if fail:
                raise RuntimeError("injected fault")
            return state

        def consume():
            state["events"].append("consumed")
            return state

        steps = (
            Step("admit", "SIM-01", admit,
                 (Probe("count", lambda: state["value"], expected),)),
            Step("consume", "SIM-03", consume,
                 (Probe("events", lambda: state["events"], ["admitted", "consumed"]),)),
        )
        return run_case(case_id="helper-control", seed=7, adapter_revision="fixture-v1",
                        inputs={}, snapshot=lambda: state, steps=steps,
                        required_probes=("count", "events"),
                        limitations=("Helper control only, not domain evidence.",))

    def test_connected_history_and_replay(self):
        first = self.execute()
        self.assertEqual(first, self.execute())
        self.assertEqual(first["status"], "CASE_PASS")
        self.assertEqual(first["trace"][0]["after"], first["trace"][1]["before"])
        self.assertEqual(first["trace"][0]["result"]["events"], ["admitted"])
        self.assertEqual(first["final"]["events"], ["admitted", "consumed"])
        self.assertEqual(first["qualification"], "CASE_ONLY_NOT_STAGE_PROOF")

    def test_negative_control(self):
        result = self.execute(expected=2)
        self.assertEqual(result["status"], "CASE_FAIL")
        self.assertEqual(result["first_divergence"], {"step_id": "admit", "probe_id": "count"})
        self.assertEqual(result["missing_probes"], ["events"])

    def test_exception_is_not_success(self):
        result = self.execute(fail=True)
        self.assertEqual(result["status"], "CASE_FAIL")
        self.assertEqual(result["trace"][0]["error"]["type"], "RuntimeError")
        self.assertEqual(result["final"]["value"], 1)

    def test_boolean_not_integer(self):
        self.assertEqual(self.execute(expected=True)["status"], "CASE_FAIL")

    def test_missing_coverage_rejected(self):
        with self.assertRaises(ValueError):
            run_case(case_id="empty", seed=0, adapter_revision="v1", inputs={},
                     snapshot=lambda: {}, steps=(), required_probes=("missing",),
                     limitations=("control",))


if __name__ == "__main__":
    unittest.main()
