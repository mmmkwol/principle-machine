import copy
import hashlib
import json
import unittest

from simulation import (
    ActiveProcess,
    DeterministicEventQueue,
    EventRule,
    PROCESS_VERSION,
    SNAPSHOT_VERSION,
    StateSnapshot,
    make_free_fall,
    make_single_bounce,
    make_uniform_acceleration,
    replay_record,
)
from simulation import _legacy_record_projection
from simulation_session import SimulationSessionManager


def _stable_hash(value):
    text = json.dumps(value, ensure_ascii=False, sort_keys=True,
                      separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


class StateSnapshotTests(unittest.TestCase):
    def test_snapshot_contains_version_relations_and_provenance(self):
        snapshot = StateSnapshot(
            time=1.0,
            objects={"ball": {"position_y": 2.0}},
            relations=[{"type": "above", "subject": "ball", "object": "ground"}],
            provenance={"objects.ball.position_y": {"source": "user"}},
        )
        restored = StateSnapshot.from_dict(snapshot.to_dict())
        self.assertEqual(snapshot.to_dict(), restored.to_dict())
        self.assertEqual(SNAPSHOT_VERSION, restored.version)

    def test_legacy_state_is_migrated_but_unknown_version_is_rejected(self):
        migrated = StateSnapshot.from_dict({"objects": {"x": {"value": 1}}})
        self.assertEqual(SNAPSHOT_VERSION, migrated.version)
        with self.assertRaisesRegex(ValueError, "状态快照版本"):
            StateSnapshot.from_dict({"version": "yuanli.state-snapshot/v9"})

    def test_engine_seeds_and_updates_value_provenance(self):
        engine = make_uniform_acceleration(acceleration=2, duration=2, dt=0.1)
        initial = engine.state.provenance["objects.body.position"]
        self.assertEqual("simulation_program.initial_state", initial["source"])
        engine.step()
        current = engine.state.provenance["objects.body.position"]
        self.assertEqual("deterministic_simulation", current["source"])
        self.assertEqual(["uniform_acceleration"], current["law_ids"])


class ActiveProcessTests(unittest.TestCase):
    def test_process_declares_start_objects_parameters_and_termination(self):
        engine = make_free_fall(5, gravity=10, dt=0.2)
        process = engine.active_processes[0]
        self.assertIsInstance(process, ActiveProcess)
        self.assertEqual(PROCESS_VERSION, process.version)
        self.assertEqual(["ball"], process.object_ids)
        self.assertEqual(0.0, process.start_time)
        self.assertEqual(5.0, process.parameters["height"])
        self.assertEqual(["ground_contact"], process.termination_condition["event_ids"])
        engine.run_until_complete()
        self.assertEqual([], engine.active_processes)
        self.assertEqual("ground_contact", engine.process_log[-1]["termination_event"])

    def test_phase_switch_replaces_process_at_event_time(self):
        engine = make_single_bounce(height=5, restitution=0.5, gravity=10, dt=0.7)
        engine.simulate_until(1.0)
        self.assertEqual("rising", engine.current_phase_id)
        self.assertEqual(1.0, engine.active_processes[0].start_time)
        self.assertEqual("first_ground_contact", engine.process_log[-1]["termination_event"])


class EventQueueAndAdvanceTests(unittest.TestCase):
    def test_queue_order_is_deterministic_and_timed_events_are_first(self):
        noop = lambda state: None
        condition = lambda state: 1.0
        queue = DeterministicEventQueue()
        queue.replace([
            EventRule("z", "body", condition, noop, priority=1),
            EventRule("b", "body", condition, noop, priority=2, trigger_time=3.0),
            EventRule("a", "body", condition, noop, priority=3, trigger_time=3.0),
        ], "phase")
        self.assertEqual(["b", "a", "z"], [item["event_id"] for item in queue.to_dict()["entries"]])
        self.assertEqual(3.0, queue.next_trigger_time(0.0))

    def test_simulate_until_reaches_exact_time_or_stops_at_terminal_event(self):
        engine = make_uniform_acceleration(
            position=0, velocity=0, acceleration=2, duration=2, dt=0.7,
        )
        report = engine.simulate_until(1.1)
        self.assertTrue(report["reached_target"])
        self.assertAlmostEqual(1.1, engine.state.time)
        self.assertAlmostEqual(1.21, engine.state.get("body", "position"), places=9)
        report = engine.simulate_until(3.0)
        self.assertFalse(report["reached_target"])
        self.assertEqual("completed", report["status"])
        self.assertAlmostEqual(2.0, report["reached_time"])

    def test_session_exposes_simulate_until_and_runtime_descriptors(self):
        manager = SimulationSessionManager()
        manager.prepare_engine(make_free_fall(20, gravity=10, dt=0.3))
        report = manager.simulate_until(1.0)
        self.assertTrue(report["reached_target"])
        status = manager.status()
        self.assertTrue(status["active_processes"])
        self.assertEqual("yuanli.event-queue/v1", status["event_queue"]["version"])

    def test_new_runtime_records_replay_exactly(self):
        engine = make_single_bounce(height=2, gravity=10, dt=0.13)
        engine.run_until_complete()
        replay = replay_record(engine.export_record())
        self.assertTrue(replay["success"], replay["errors"])

    def test_legacy_v1_record_replays_through_explicit_projection(self):
        engine = make_free_fall(2, gravity=10, dt=0.13)
        engine.run_until_complete()
        current = engine.export_record()
        legacy = _legacy_record_projection(copy.deepcopy(current))
        legacy["record_version"] = "yuanli.simulation-record/v1"
        for step in legacy["trace"]:
            step["step_hash"] = _stable_hash(step)
        payload = {key: value for key, value in legacy.items() if key != "record_hash"}
        legacy["record_hash"] = _stable_hash(payload)
        replay = replay_record(legacy)
        self.assertTrue(replay["success"], replay["errors"])


if __name__ == "__main__":
    unittest.main()
