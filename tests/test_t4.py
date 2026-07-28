import json
import math
import sys
import tempfile
import types
import unittest
from pathlib import Path

if "openai" not in sys.modules:
    fake_openai = types.ModuleType("openai")
    fake_openai.OpenAI = object
    sys.modules["openai"] = fake_openai

from simulation import (
    SimulationConfig, build_simulation, load_simulation_record,
    make_free_fall, make_projectile, make_shm, make_uniform_acceleration,
    replay_record, save_simulation_record,
)
from simulation_adapter import simulation_from_execution, simulation_from_ir
from law_registry import get_law
from state_machine import PhysicsStateMachine


class ContinuousBenchmarkTests(unittest.TestCase):
    def test_free_fall_localizes_ground_event_without_penetration(self):
        engine = make_free_fall(20, gravity=9.8, dt=0.7)
        engine.run_until_complete()
        expected_time = math.sqrt(2 * 20 / 9.8)
        self.assertAlmostEqual(expected_time, engine.state.time, places=8)
        self.assertEqual(0.0, engine.state.get("ball", "position_y"))
        self.assertEqual(0.0, engine.state.get("ball", "velocity_y"))
        self.assertEqual(0.0, engine.state.get("ball", "acceleration_y"))
        self.assertEqual("ground_contact", engine.event_log[-1]["event_id"])
        self.assertLess(engine.trace[-1]["dt_actual"], engine.trace[-1]["dt_requested"])

    def test_projectile_matches_analytic_range_and_lands(self):
        engine = make_projectile(y0=5, vx0=10, vy0=0, gravity=9.8, dt=0.23)
        engine.run_until_complete()
        flight_time = math.sqrt(2 * 5 / 9.8)
        self.assertAlmostEqual(flight_time, engine.state.time, places=8)
        self.assertAlmostEqual(10 * flight_time, engine.state.get("ball", "position_x"), places=7)
        self.assertEqual(0.0, engine.state.get("ball", "position_y"))
        self.assertEqual(0.0, engine.state.get("ball", "speed"))

    def test_projectile_can_launch_upward_from_ground(self):
        engine = make_projectile(y0=0, vx0=3, vy0=10, gravity=10, dt=3.0)
        self.assertEqual("running", engine.state.status)
        engine.run_until_complete()
        self.assertAlmostEqual(2.0, engine.state.time, places=8)
        self.assertAlmostEqual(6.0, engine.state.get("ball", "position_x"), places=7)

    def test_uniform_acceleration_endpoint(self):
        engine = make_uniform_acceleration(
            position=1, velocity=2, acceleration=3, duration=4, dt=0.7,
        )
        engine.run_until_complete()
        self.assertAlmostEqual(4.0, engine.state.time, places=8)
        self.assertAlmostEqual(33.0, engine.state.get("body", "position"), places=8)
        self.assertAlmostEqual(14.0, engine.state.get("body", "velocity"), places=8)

    def test_shm_returns_after_one_period_and_conserves_energy(self):
        period = 2 * math.pi / 2
        engine = make_shm(
            displacement=1, velocity=0, spring_constant=4, mass=1,
            duration=period, dt=0.003,
        )
        engine.run_until_complete()
        self.assertAlmostEqual(1.0, engine.state.get("oscillator", "displacement"), places=8)
        self.assertAlmostEqual(0.0, engine.state.get("oscillator", "velocity"), places=7)
        self.assertAlmostEqual(2.0, engine.state.get("oscillator", "total_energy"), places=8)


class ControlAndBranchTests(unittest.TestCase):
    def test_pause_resume_and_partial_step(self):
        engine = make_uniform_acceleration(acceleration=1, duration=2, dt=0.1)
        engine.step()
        engine.pause()
        with self.assertRaisesRegex(RuntimeError, "暂停"):
            engine.step()
        paused_time = engine.state.time
        engine.resume()
        engine.step(0.05)
        self.assertAlmostEqual(paused_time + 0.05, engine.state.time)

    def test_fork_is_independent_and_records_lineage(self):
        engine = make_uniform_acceleration(acceleration=1, duration=3, dt=0.1)
        engine.run_for(0.5)
        branch = engine.fork("what_if")
        branch.run_for(0.5)
        self.assertAlmostEqual(0.5, engine.state.time)
        self.assertAlmostEqual(1.0, branch.state.time)
        self.assertEqual("what_if", branch.branch["branch_id"])
        self.assertIsNotNone(branch.branch["parent_trace_hash"])

    def test_simulation_does_not_touch_session_state_until_commit(self):
        machine = PhysicsStateMachine()
        engine = make_uniform_acceleration(
            position=0, velocity=1, acceleration=2, duration=1, object_id="car",
        )
        engine.run_until_complete()
        self.assertEqual({}, machine.get_all_objects())
        engine.commit_to_state_machine(machine)
        self.assertAlmostEqual(2.0, machine.get("car", "position"))
        self.assertAlmostEqual(3.0, machine.get("car", "velocity"))

    def test_max_steps_guard_prevents_unbounded_run(self):
        engine = make_uniform_acceleration(acceleration=0, duration=100, dt=0.01)
        with self.assertRaisesRegex(RuntimeError, "max_steps"):
            engine.run_until_complete(max_time=100, max_steps=2)


class WhiteboxAndReplayTests(unittest.TestCase):
    def test_step_record_exposes_laws_deltas_event_and_hash(self):
        engine = make_uniform_acceleration(acceleration=2, duration=0.1, dt=0.1)
        record = engine.step()
        self.assertEqual("uniform_acceleration", record["active_laws"][0]["law_id"])
        self.assertIn("position", record["deltas"]["body"])
        self.assertEqual("duration_reached", record["event"]["event_id"])
        self.assertEqual(64, len(record["step_hash"]))

    def test_same_program_produces_identical_trace(self):
        first = make_projectile(y0=3, vx0=4, vy0=2, dt=0.07)
        second = build_simulation(first.program.to_dict())
        first.run_until_complete()
        second.run_until_complete()
        self.assertEqual(first.trace, second.trace)
        self.assertEqual(first.state.to_dict(), second.state.to_dict())

    def test_record_replays_exactly_and_detects_tampering(self):
        engine = make_free_fall(7, dt=0.11)
        engine.run_until_complete()
        record = engine.export_record()
        replay = replay_record(record)
        self.assertTrue(replay["success"], replay["errors"])

        tampered = json.loads(json.dumps(record))
        tampered["final_state"]["objects"]["ball"]["position_y"] = -1
        replay = replay_record(tampered)
        self.assertFalse(replay["success"])
        self.assertIn("record_hash", replay["errors"][0])

    def test_paused_record_replays_with_paused_status(self):
        engine = make_uniform_acceleration(acceleration=1, duration=2, dt=0.1)
        engine.step()
        engine.pause()
        replay = replay_record(engine.export_record())
        self.assertTrue(replay["success"], replay["errors"])
        self.assertEqual("paused", replay["final_state"]["status"])

    def test_save_and_load_verified_record(self):
        engine = make_shm(displacement=0.5, angular_frequency=3, duration=0.2, dt=0.01)
        engine.run_until_complete()
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "simulation.json"
            save_simulation_record(engine.export_record(), path)
            loaded = load_simulation_record(path)
        self.assertEqual(engine.export_record(), loaded)


class ValidationTests(unittest.TestCase):
    def test_invalid_config_is_rejected(self):
        with self.assertRaises(ValueError):
            SimulationConfig(dt=0)
        with self.assertRaises(ValueError):
            SimulationConfig(integrator="euler")

    def test_grounded_non_upward_projectile_is_already_complete(self):
        engine = make_projectile(y0=0, vx0=3, vy0=0)
        self.assertEqual("completed", engine.state.status)

    def test_machine_readable_schema_tracks_program_version(self):
        schema_path = Path(__file__).resolve().parents[1] / "schemas" / "simulation_v1.schema.json"
        schema = json.loads(schema_path.read_text(encoding="utf-8"))
        self.assertEqual("yuanli.simulation/v1", schema["properties"]["version"]["const"])
        self.assertEqual("rk4", schema["properties"]["config"]["properties"]["integrator"]["const"])

    def test_example_program_builds_and_runs(self):
        example_path = Path(__file__).resolve().parents[1] / "examples" / "free_fall_simulation_v1.json"
        program = json.loads(example_path.read_text(encoding="utf-8"))
        engine = build_simulation(program)
        engine.run_until_complete()
        self.assertEqual("completed", engine.state.status)
        self.assertEqual(0.0, engine.state.get("ball", "position_y"))


class FormulaAdapterTests(unittest.TestCase):
    def test_execution_adapter_builds_continuous_free_fall(self):
        engine = simulation_from_execution({
            "formula": "free_fall", "params": {"height": 5, "gravity": 10},
            "object_name": "stone",
        }, dt=0.3)
        engine.run_until_complete()
        self.assertAlmostEqual(1.0, engine.state.time, places=9)
        self.assertEqual("free_fall", engine.program.metadata["source_formula"])
        reference = engine.program.metadata["source_law"]
        self.assertEqual(get_law("free_fall").contract_hash(), reference["contract_hash"])
        self.assertEqual(reference, engine.trace[-1]["active_laws"][0]["definition_reference"])

    def test_simulation_program_rejects_changed_law_contract(self):
        engine = simulation_from_execution({
            "formula": "free_fall", "params": {"height": 5, "gravity": 10},
            "object_name": "stone",
        })
        program = engine.program.to_dict()
        program["metadata"]["source_law"]["contract_hash"] = "0" * 64
        with self.assertRaisesRegex(ValueError, "哈希不匹配"):
            build_simulation(program)

    def test_adapter_rejects_out_of_domain_law_before_simulation(self):
        with self.assertRaisesRegex(ValueError, "height_nonnegative"):
            simulation_from_execution({
                "formula": "free_fall", "params": {"height": -1, "gravity": 9.8},
            })

    def test_every_supported_simulation_formula_has_native_law(self):
        from simulation_adapter import SUPPORTED_SIMULATION_FORMULAS
        for formula in SUPPORTED_SIMULATION_FORMULAS:
            with self.subTest(formula=formula):
                self.assertEqual("native", get_law(formula).migration_status)

    def test_ir_adapter_uses_validated_program(self):
        legacy = {
            "formula": "uniform_acceleration",
            "params": {"initial_velocity": 2, "acceleration": 3, "time": 4},
            "intent": "solve", "persistent": True, "object_name": "car",
            "scene_objects": {"car": {}},
        }
        engine = simulation_from_ir(legacy, dt=0.7)
        engine.run_until_complete()
        self.assertAlmostEqual(14, engine.state.get("car", "velocity"), places=8)

    def test_adapter_refuses_to_invent_duration(self):
        with self.assertRaisesRegex(ValueError, "显式提供 duration"):
            simulation_from_execution({
                "formula": "shm_displacement",
                "params": {"amplitude": 1, "angular_frequency": 2, "time": 1},
            })


if __name__ == "__main__":
    unittest.main()
