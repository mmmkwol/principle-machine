import copy
import json
import math
import sys
import types
import unittest
from unittest.mock import patch

if "openai" not in sys.modules:
    fake_openai = types.ModuleType("openai")
    fake_openai.OpenAI = object
    sys.modules["openai"] = fake_openai

from core import do_judge, do_patch_and_continue, do_simulation_control
from ir_model import migrate_ir, to_execution_data, validate_ir
from simulation import make_shm, make_single_bounce, replay_record
from simulation_session import SimulationSessionManager, convergence_report
from state_machine import ComputationLog, PhysicsStateMachine


SIMULATION_TRANSLATION = {
    "ir_version": "yuanli.ir/v0",
    "formula": "free_fall",
    "params": {"height": 20, "gravity": 9.8},
    "param_sources": {
        "height": {"source": "explicit", "note": "用户给出", "confidence": 1.0},
        "gravity": {"source": "program", "note": "默认重力", "confidence": 1.0},
    },
    "intent": "simulate", "persistent": False,
    "simulation": {"dt": 0.2, "formula_index": 0, "auto_run": False},
    "object_name": "ball",
    "scene_objects": {"ball": {"position_y": 20}},
    "object_types": {"ball": "rigid_body"},
    "analysis": "建立自由落体持续模拟。", "assumptions": [],
}


class SimulationIRTests(unittest.TestCase):
    def test_simulation_intent_round_trip(self):
        ir = migrate_ir(SIMULATION_TRANSLATION)
        self.assertTrue(validate_ir(ir)["valid"])
        self.assertEqual("simulate", ir["intent"])
        self.assertEqual(0.2, ir["simulation"]["dt"])
        execution = to_execution_data(ir)
        self.assertEqual(ir["simulation"], execution["simulation"])

    def test_simulation_cannot_be_persistent_or_auto_run(self):
        persistent = migrate_ir({**SIMULATION_TRANSLATION, "persistent": True})
        self.assertFalse(validate_ir(persistent)["valid"])
        auto = copy.deepcopy(SIMULATION_TRANSLATION)
        auto["simulation"]["auto_run"] = True
        result = validate_ir(migrate_ir(auto))
        self.assertFalse(result["valid"])
        self.assertIn("simulation_authority", {issue["code"] for issue in result["issues"]})


class MultiphaseTests(unittest.TestCase):
    def test_event_chain_switches_active_law_phases(self):
        engine = make_single_bounce(
            height=5, restitution=0.5, gravity=10, dt=0.7,
        )
        engine.run_until_complete()
        events = engine.event_log
        self.assertEqual(
            ["first_ground_contact", "apex", "second_ground_contact"],
            [event["event_id"] for event in events],
        )
        self.assertEqual(
            [("falling", "rising"), ("rising", "falling_after_bounce")],
            [(events[0]["phase_before"], events[0]["phase_after"]),
             (events[1]["phase_before"], events[1]["phase_after"])],
        )
        self.assertAlmostEqual(1.0, events[0]["time"], places=10)
        self.assertAlmostEqual(1.5, events[1]["time"], places=10)
        self.assertAlmostEqual(2.0, events[2]["time"], places=10)
        self.assertEqual(0.0, engine.state.get("ball", "acceleration_y"))
        replay = replay_record(engine.export_record())
        self.assertTrue(replay["success"], replay["errors"])


class SessionAndCoreTests(unittest.TestCase):
    def test_simulation_narrative_and_explicit_rest_evidence_are_normalized(self):
        machine, log = PhysicsStateMachine(), ComputationLog()
        manager = SimulationSessionManager()
        translated = copy.deepcopy(SIMULATION_TRANSLATION)
        translated["scene_objects"]["ball"]["velocity"] = 0
        translated["analysis"] = "建立会话，因此 duration 设为 null。"
        translated["assumptions"] = ["忽略空气阻力", "小球从静止开始下落"]
        with patch("core.route", return_value=(True, {"mode": "compute", "reason": "test"})), \
             patch("core.translate", return_value=(True, translated)):
            result = do_judge(
                "建立持续模拟，初速度为 0。", "", "",
                "https://example.invalid/v1", "key", "model", 0,
                machine, log, manager,
            )
        saved = json.loads(result["prev_data"])
        self.assertIn("未设置 duration", saved["analysis"])
        self.assertNotIn("设为 null", saved["analysis"])
        self.assertEqual(["忽略空气阻力"], saved["assumptions"])
        canonical_assumptions = saved["_canonical_ir"]["knowledge"]["assumptions"]
        self.assertEqual("忽略空气阻力", canonical_assumptions[0]["statement"])
        self.assertIn("证据归类规范化", result["translation"])

    def test_core_prepares_session_without_endpoint_commit(self):
        machine, log = PhysicsStateMachine(), ComputationLog()
        manager = SimulationSessionManager()
        before = machine.snapshot()
        with patch("core.route", return_value=(True, {"mode": "compute", "reason": "test"})), \
             patch("core.translate", return_value=(True, copy.deepcopy(SIMULATION_TRANSLATION))), \
             patch("core.render") as render_mock:
            result = do_judge(
                "持续模拟小球直到落地", "", "", "https://example.invalid/v1",
                "key", "model", 0, machine, log, manager,
            )
        render_mock.assert_not_called()
        self.assertTrue(manager.has_session)
        self.assertEqual(before, machine.snapshot())
        self.assertEqual(0.0, manager.active_engine.state.time)
        self.assertIn("尚未推进", result["final"])

    def test_program_overrides_chat_route_for_explicit_simulation(self):
        machine, log = PhysicsStateMachine(), ComputationLog()
        manager = SimulationSessionManager()
        with patch("core.route", return_value=(True, {"mode": "chat", "reason": "LLM误判"})), \
             patch("core.translate", return_value=(True, copy.deepcopy(SIMULATION_TRANSLATION))), \
             patch("core.chat_answer") as chat_mock:
            result = do_judge(
                "持续模拟小球直到落地", "", "", "https://example.invalid/v1",
                "key", "model", 0, machine, log, manager,
            )
        chat_mock.assert_not_called()
        self.assertTrue(manager.has_session)
        self.assertIn("覆盖LLM路由", result["translation"])

    def test_patch_keeps_simulation_isolated(self):
        machine, log = PhysicsStateMachine(), ComputationLog()
        manager = SimulationSessionManager()
        incomplete = copy.deepcopy(SIMULATION_TRANSLATION)
        incomplete["params"]["height"] = None
        incomplete["param_sources"]["height"] = {"source": "missing", "note": "待补充"}
        incomplete["missing_params"] = [{"name": "height", "description": "高度"}]
        before = machine.snapshot()
        result = do_patch_and_continue(
            "持续模拟小球直到落地", "height=20",
            json.dumps(incomplete, ensure_ascii=False), machine, log,
            "", "https://example.invalid/v1", "key", "model", 0, manager,
        )
        self.assertTrue(manager.has_session)
        self.assertEqual(before, machine.snapshot())
        self.assertIn("会话已建立", result["final"])
        self.assertIn("尚未推进", result["calculation"])
        self.assertIn("rk4", result["calculation"])

    def test_control_only_changes_world_on_explicit_commit(self):
        machine, log = PhysicsStateMachine(), ComputationLog()
        manager = SimulationSessionManager()
        manager.prepare_from_ir(migrate_ir(SIMULATION_TRANSLATION), dt=0.2)
        before = machine.snapshot()
        result = do_simulation_control("run_event", manager, machine, log)
        self.assertIn("真实状态未改变", result["final"])
        self.assertIn("积分步数", result["calculation"])
        self.assertIn("free_fall", result["calculation"])
        self.assertIn("ground_contact", result["calculation"])
        self.assertEqual(before, machine.snapshot())
        self.assertEqual("completed", manager.active_engine.state.status)

        result = do_simulation_control("commit", manager, machine, log)
        self.assertIn("显式提交", result["final"])
        self.assertEqual(0.0, machine.get("ball", "position_y"))
        self.assertEqual(0.0, machine.get("ball", "velocity_y"))
        self.assertEqual("simulation_commit", log.get_entries()[-1]["formula"])
        self.assertTrue(log.get_entries()[-1]["result"]["explicit_commit"])

    def test_session_branch_and_export_are_whitebox(self):
        manager = SimulationSessionManager()
        manager.prepare_engine(make_single_bounce(height=5, restitution=0.5, gravity=10, dt=0.2))
        manager.run_to_next_event()
        root_time = manager.active_engine.state.time
        manager.fork("what_if")
        manager.run_to_next_event()
        self.assertGreater(manager.active_engine.state.time, root_time)
        manager.select_branch("root")
        self.assertEqual(root_time, manager.active_engine.state.time)
        exported = manager.export_session()
        self.assertEqual({"root", "what_if"}, set(exported["branch_records"]))
        self.assertEqual(64, len(exported["session_hash"]))

    def test_end_to_end_session_record_replays(self):
        manager = SimulationSessionManager()
        manager.prepare_from_ir(migrate_ir(SIMULATION_TRANSLATION), dt=0.2)
        manager.run_until_complete()
        record = manager.active_engine.export_record()
        replay = replay_record(record)
        self.assertTrue(replay["success"], replay["errors"])
        self.assertEqual(manager.active_engine.state.to_dict(), replay["final_state"])


class ConvergenceTests(unittest.TestCase):
    def test_step_convergence_is_reported_and_deterministic(self):
        engine = make_shm(
            displacement=1, angular_frequency=2, duration=1.3, dt=0.1,
        )
        program = engine.program.to_dict()
        first = convergence_report(program, [0.1, 0.05, 0.025])
        second = convergence_report(program, [0.1, 0.05, 0.025])
        self.assertEqual(first, second)
        self.assertEqual(0.025, first["reference_dt"])
        errors = {run["dt"]: run["max_state_error_vs_finest"] for run in first["runs"]}
        self.assertGreater(errors[0.1], errors[0.05])
        self.assertEqual(0.0, errors[0.025])


if __name__ == "__main__":
    unittest.main()
