import json
import math
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path

from formula_engine import FORMULAS, calculate
from run_record import append_record, build_run_record, replay_ir, verify_record
from state_machine import PhysicsStateMachine
from timeline import build_timeline

FIXTURE_PATH = Path(__file__).parent / "fixtures" / "baseline_cases.json"


def assert_subset(testcase, expected, actual, path="root"):
    if isinstance(expected, dict):
        testcase.assertIsInstance(actual, dict, path)
        for key, value in expected.items():
            testcase.assertIn(key, actual, f"{path}.{key}")
            assert_subset(testcase, value, actual[key], f"{path}.{key}")
    elif isinstance(expected, list):
        testcase.assertEqual(len(expected), len(actual), path)
        for index, value in enumerate(expected):
            assert_subset(testcase, value, actual[index], f"{path}[{index}]")
    elif isinstance(expected, (int, float)) and not isinstance(expected, bool):
        testcase.assertTrue(
            math.isclose(float(expected), float(actual), rel_tol=1e-9, abs_tol=1e-9),
            f"{path}: expected {expected}, got {actual}",
        )
    else:
        testcase.assertEqual(expected, actual, path)


class BaselineReplayTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.fixture = json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))

    def test_all_fixed_cases_replay(self):
        self.assertEqual("yuanli.baseline-cases/v1", self.fixture["schema_version"])
        for case in self.fixture["cases"]:
            with self.subTest(case=case["id"]):
                replay = replay_ir(case["ir"], case.get("initial_state"))
                self.assertEqual(case["expected"]["success"], replay["success"])
                results = [step["output"]["result"] for step in replay["execution"]]
                assert_subset(self, case["expected"]["results"], results, "results")
                assert_subset(self, case["expected"]["state_after"], replay["state_after"], "state_after")

    def test_same_ir_has_same_program_output(self):
        case = self.fixture["cases"][0]
        first = replay_ir(deepcopy(case["ir"]), deepcopy(case.get("initial_state")))
        second = replay_ir(deepcopy(case["ir"]), deepcopy(case.get("initial_state")))
        self.assertEqual(first, second)

    def test_hypothetical_does_not_change_state(self):
        case = next(c for c in self.fixture["cases"] if c["id"] == "hypothetical_acceleration")
        replay = replay_ir(case["ir"], case["initial_state"])
        self.assertEqual(replay["state_before"], replay["state_after"])
        self.assertEqual(14, replay["execution"][0]["output"]["result"]["final_velocity"])


class FormulaAndStateTests(unittest.TestCase):
    def test_formula_registry_has_expected_baseline(self):
        for name in ("free_fall", "projectile_horizontal", "collision", "ohm_law", "heat_capacity"):
            self.assertIn(name, FORMULAS)
            self.assertIn("state_outputs", FORMULAS[name])

    def test_formula_error_is_structured(self):
        result = calculate("free_fall", {})
        self.assertIn("error", result)

    def test_state_export_import_round_trip(self):
        original = PhysicsStateMachine()
        original.set_object_attr("ball", "mass", 0.5, source="test")
        original.set_object_attr("ball", "velocity", 3.0, source="test")
        exported = original.export_state()

        restored = PhysicsStateMachine()
        ok, message = restored.import_state(exported)
        self.assertTrue(ok, message)
        self.assertEqual(original.get_all_objects(), restored.get_all_objects())

    def test_projectile_timeline_queries_intermediate_state(self):
        params = {"initial_velocity": 10, "height": 5, "gravity": 9.8}
        output = calculate("projectile_horizontal", params)
        pairs = [("projectile_horizontal", output["result"], FORMULAS["projectile_horizontal"]["state_outputs"], "ball")]
        timeline = build_timeline(pairs, [params])

        self.assertEqual(1, timeline.n_phases)
        self.assertAlmostEqual(output["result"]["time"], timeline.total_time, places=4)
        middle = timeline.state_at(timeline.total_time / 2, obj_name="ball")
        self.assertAlmostEqual(5.051, middle["position_x"], places=3)
        self.assertGreater(middle["position_y"], 0)
        endpoint = timeline.state_at(timeline.total_time, obj_name="ball")
        self.assertEqual(0.0, endpoint["position_y"])
        self.assertLess(output["result"]["vy"], 0)
        self.assertLess(endpoint["vy"], 0)

    def test_free_fall_timeline_descends_to_ground(self):
        params = {"height": 5, "gravity": 9.8}
        output = calculate("free_fall", params)
        timeline = build_timeline([(
            "free_fall", output["result"],
            FORMULAS["free_fall"]["state_outputs"], "ball",
        )], [params])
        start = timeline.state_at(0, obj_name="ball")
        endpoint = timeline.state_at(timeline.total_time, obj_name="ball")
        self.assertEqual(5, start["position_y"])
        self.assertEqual(0, endpoint["position_y"])
        self.assertAlmostEqual(9.9, endpoint["velocity"], places=2)
        self.assertLess(endpoint["vy"], 0)
        self.assertLess(endpoint["acceleration"], 0)

    def test_electric_energy_is_a_ten_second_phase(self):
        ohm_params = {"voltage": 12, "resistance": 4}
        ohm = calculate("ohm_law", ohm_params)
        power_params = {
            "voltage": 12, "current": 3, "resistance": 4, "time": 10,
        }
        power = calculate("electric_power", power_params)
        timeline = build_timeline([
            (
                "ohm_law", ohm["result"],
                FORMULAS["ohm_law"]["state_outputs"], "circuit",
            ),
            (
                "electric_power", power["result"],
                FORMULAS["electric_power"]["state_outputs"], "circuit",
            ),
        ], [ohm_params, power_params])
        self.assertEqual(1, timeline.n_events)
        self.assertEqual(1, timeline.n_phases)
        self.assertEqual(10, timeline.total_time)
        self.assertEqual(0, timeline.phases[0].state_start["energy"])
        self.assertEqual(360, timeline.phases[0].state_end["energy"])
        self.assertNotEqual(
            timeline.events[0].state_before,
            timeline.events[0].state_after,
        )


class RunRecordTests(unittest.TestCase):
    def test_record_hash_append_and_tamper_detection(self):
        ir = {
            "formula": "ohm_law",
            "params": {"voltage": 12, "resistance": 4},
            "intent": "solve",
            "persistent": True,
            "object_name": "circuit",
        }
        replay = replay_ir(ir)
        record = build_run_record(question="测试", ir=ir, replay=replay, case_id="record-test")
        self.assertTrue(verify_record(record))

        with tempfile.TemporaryDirectory() as temp_dir:
            output = Path(temp_dir) / "records.jsonl"
            written = append_record(record, output)
            loaded = json.loads(written.read_text(encoding="utf-8").strip())
            self.assertTrue(verify_record(loaded))
            self.assertEqual("yuanli.run-record/v1", loaded["schema_version"])

        tampered = deepcopy(record)
        tampered["replay"]["success"] = False
        self.assertFalse(verify_record(tampered))


if __name__ == "__main__":
    unittest.main()
