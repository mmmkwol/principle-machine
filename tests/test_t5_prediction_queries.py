import copy
import unittest

from simulation import (
    PREDICTION_QUERY_VERSION,
    PREDICTION_RESULT_VERSION,
    PredictionQuery,
    make_free_fall,
    make_single_bounce,
    make_uniform_acceleration,
)
from simulation_session import SimulationSessionManager


class PredictionQueryContractTests(unittest.TestCase):
    def test_query_is_versioned_closed_and_canonicalized(self):
        query = PredictionQuery(
            query_id="q1", kind="state_at", target_time=1.0,
            object_ids=["b", "a"], fields={"a": ["y", "x"]},
        )
        self.assertEqual(PREDICTION_QUERY_VERSION, query.version)
        self.assertEqual(["a", "b"], query.object_ids)
        self.assertEqual(["x", "y"], query.fields["a"])
        with self.assertRaisesRegex(ValueError, "未知预测查询类型"):
            PredictionQuery(query_id="bad", kind="future", target_time=1.0)
        with self.assertRaisesRegex(ValueError, "包含在 object_ids"):
            PredictionQuery(
                query_id="bad-fields", kind="state_at", target_time=1.0,
                object_ids=["a"], fields={"b": ["x"]},
            )


class EnginePredictionTests(unittest.TestCase):
    def test_state_at_is_exact_projected_and_source_is_unchanged(self):
        engine = make_uniform_acceleration(
            position=0, velocity=0, acceleration=2, duration=2, dt=0.3,
        )
        before = copy.deepcopy(engine.export_record())
        result = engine.predict({
            "query_id": "state-1",
            "kind": "state_at",
            "target_time": 1.0,
            "object_ids": ["body"],
            "fields": {"body": ["position", "velocity"]},
            "include_trace": False,
            "version": PREDICTION_QUERY_VERSION,
        })
        self.assertEqual(PREDICTION_RESULT_VERSION, result["version"])
        self.assertEqual("target_reached", result["outcome"])
        self.assertEqual({"body": {"position": 1.0, "velocity": 2.0}}, result["values"])
        self.assertNotIn("trace", result)
        self.assertEqual(before, engine.export_record())

    def test_events_until_returns_window_events_and_optional_trace(self):
        engine = make_single_bounce(height=5, restitution=0.5, gravity=10, dt=0.7)
        result = engine.predict(PredictionQuery(
            query_id="events", kind="events_until", target_time=1.6,
            include_trace=True,
        ))
        self.assertEqual(["first_ground_contact", "apex"], [
            event["event_id"] for event in result["events"]
        ])
        self.assertTrue(result["trace"])
        self.assertEqual(len(result["trace"]), result["step_count"])

    def test_next_event_stops_at_first_event_before_horizon(self):
        engine = make_single_bounce(height=5, restitution=0.5, gravity=10, dt=0.7)
        result = engine.predict(PredictionQuery(
            query_id="next", kind="next_event", target_time=2.0,
        ))
        self.assertEqual("event_found", result["outcome"])
        self.assertFalse(result["reached_target"])
        self.assertEqual(1.0, result["reached_time"])
        self.assertEqual(["first_ground_contact"], [
            event["event_id"] for event in result["events"]
        ])

    def test_terminal_event_before_target_is_explicit(self):
        engine = make_free_fall(5, gravity=10, dt=0.3)
        result = engine.predict(PredictionQuery(
            query_id="terminal", kind="state_at", target_time=3.0,
        ))
        self.assertEqual("terminated_before_target", result["outcome"])
        self.assertFalse(result["reached_target"])
        self.assertEqual("completed", result["status"])
        self.assertEqual(1.0, result["reached_time"])

    def test_same_source_and_query_produce_same_hash_and_branch_contract(self):
        engine = make_uniform_acceleration(acceleration=1, duration=2, dt=0.2)
        query = PredictionQuery(query_id="stable", kind="state_at", target_time=0.6)
        first = engine.predict(query)
        second = engine.predict(query)
        self.assertEqual(first, second)
        self.assertEqual(first["result_hash"], second["result_hash"])
        self.assertEqual("root", first["prediction_branch"]["parent_branch_id"])
        self.assertEqual("explicit_only", first["prediction_branch"]["commit_policy"])

    def test_prediction_from_child_binds_child_as_source(self):
        root = make_uniform_acceleration(acceleration=1, duration=2, dt=0.2)
        root.step()
        child = root.fork("what_if")
        result = child.predict(PredictionQuery(
            query_id="child-query", kind="state_at", target_time=0.8,
        ))
        self.assertEqual("what_if", result["source"]["branch_id"])
        self.assertEqual("what_if", result["prediction_branch"]["parent_branch_id"])
        self.assertEqual(["root", "what_if"], result["prediction_branch"]["ancestry"])

    def test_past_time_and_unknown_projection_are_rejected(self):
        engine = make_uniform_acceleration(acceleration=1, duration=2, dt=0.2)
        engine.step()
        with self.assertRaisesRegex(ValueError, "不能早于"):
            engine.predict(PredictionQuery(
                query_id="past", kind="state_at", target_time=0.0,
            ))
        with self.assertRaisesRegex(ValueError, "预测对象不存在"):
            engine.predict(PredictionQuery(
                query_id="missing", kind="state_at", target_time=0.4,
                object_ids=["ghost"],
            ))


class SessionPredictionTests(unittest.TestCase):
    def test_session_records_and_exports_predictions_without_advancing_source(self):
        manager = SimulationSessionManager()
        engine = manager.prepare_engine(make_uniform_acceleration(
            acceleration=2, duration=2, dt=0.2,
        ))
        before = engine.state.to_dict()
        result = manager.predict({
            "query_id": "session-query", "kind": "state_at", "target_time": 1.0,
            "object_ids": [], "fields": {}, "include_trace": False,
            "version": PREDICTION_QUERY_VERSION,
        })
        self.assertEqual(before, engine.state.to_dict())
        self.assertEqual(result["result_hash"], manager.status()["predictions"][0]["result_hash"])
        exported = manager.export_session()
        self.assertEqual(result["result_hash"], exported["predictions"][0]["result_hash"])
        self.assertEqual(64, len(exported["session_hash"]))


if __name__ == "__main__":
    unittest.main()
