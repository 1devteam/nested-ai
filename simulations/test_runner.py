"""Verify model reproduction, independent execution and receipt rejection."""
import tempfile
import unittest
from pathlib import Path

from run import load_manifest, read_json, reconcile, run_section, write_json


class SimulationTests(unittest.TestCase):
    def test_independent_and_complete(self):
        manifest = load_manifest()
        with tempfile.TemporaryDirectory() as folder:
            output = Path(folder)
            run_section(manifest["sections"][0], manifest, output)
            partial = reconcile(manifest, output)
            self.assertEqual(partial["status"], "INCOMPLETE")
            self.assertEqual(partial["scenarios"], 8)
            for spec in manifest["sections"][1:]:
                run_section(spec, manifest, output)
            full = reconcile(manifest, output)
            self.assertEqual(full["status"], "COMPLETE_MODEL")
            for key, expected in manifest["expected_counts"].items():
                self.assertEqual(full[key], expected)
            self.assertEqual(len(full["unresolved"]), 23)
            path = output / "SIM-01.json"
            receipt = read_json(path)
            receipt["source_sha"] = "stale"
            write_json(path, receipt)
            self.assertIn("SIM-01", reconcile(manifest, output)["invalid_sections"])

    def test_positive_controls(self):
        from sections import sim_scheduler, sim_workforce, sim_saga
        self.assertEqual(sim_scheduler.evaluate("scheduler", {"outcome": "SUCCESS"}, False), "success")
        self.assertEqual(sim_workforce.evaluate("dag", {"predecessor": "SUCCESS"}, False), "dispatch")
        self.assertEqual(sim_saga.evaluate("saga", {"throws": True}, False), "stop")


if __name__ == "__main__":
    unittest.main()
