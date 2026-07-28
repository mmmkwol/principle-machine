import copy
import unittest

from simulation import (
    CAUSAL_QUERY_VERSION,
    CAUSAL_RESULT_VERSION,
    CausalQuery,
    make_force_balance,
    make_free_fall,
    make_single_bounce,
    make_uniform_acceleration,
)
from simulation_session import SimulationSessionManager


def node_types(result):
    return {node["type"] for node in result["nodes"]}


def relations(result):
    return {edge["relation"] for edge in result["edges"]}


class CausalQueryContractTests(unittest.TestCase):
    def test_three_query_kinds_are_closed_and_versioned(self):
        state = CausalQuery(
            query_id="state", kind="state_change", step_index=1,
            object_id="body", field_name="velocity",
        )
        event = CausalQuery(query_id="event", kind="event", event_id="hit")
        process = CausalQuery(query_id="process", kind="process", process_id="p")
        self.assertEqual(CAUSAL_QUERY_VERSION, state.version)
        self.assertEqual(0, event.occurrence)
        self.assertEqual("p", process.process_id)
        with self.assertRaises(ValueError):
            CausalQuery(
                query_id="mixed", kind="event", event_id="hit", step_index=1,
            )


class EngineCausalQueryTests(unittest.TestCase):
    def test_state_change_connects_process_law_resolution_and_value(self):
        engine = make_uniform_acceleration(
            position=0, velocity=0, acceleration=2, duration=2, dt=0.25,
        )
        engine.step()
        result = engine.causal_query(CausalQuery(
            query_id="velocity", kind="state_change", step_index=1,
            object_id="body", field_name="velocity",
        ))
        self.assertEqual(CAUSAL_RESULT_VERSION, result["version"])
        self.assertEqual(0.5, next(
            node["data"]["after"] for node in result["nodes"]
            if node["type"] == "state_change"
        ))
        self.assertIn("law", node_types(result))
        self.assertIn("process", node_types(result))
        self.assertIn("contributes_derivative", relations(result))

    def test_composed_derivatives_expose_both_laws_and_sum_resolution(self):
        engine = make_force_balance(
            driving_acceleration=3, opposing_acceleration=1,
            duration=1, dt=0.2,
        )
        engine.step()
        result = engine.causal_query({
            "query_id": "composition", "kind": "state_change",
            "step_index": 1, "object_id": "body", "field_name": "velocity",
            "event_id": None, "occurrence": 0, "process_id": None,
            "version": CAUSAL_QUERY_VERSION,
        })
        self.assertEqual(2, len(result["summary"]["law_ids"]))
        resolution = next(
            node for node in result["nodes"]
            if node["type"] == "derivative_resolution"
        )
        self.assertEqual("sum", resolution["data"]["combiner"])
        self.assertEqual(2, len(resolution["data"]["contributions"]))

    def test_event_query_exposes_condition_phase_boundary_and_process(self):
        engine = make_single_bounce(
            height=5, restitution=0.5, gravity=10, dt=0.7,
        )
        engine.simulate_until(1.1)
        result = engine.causal_query(CausalQuery(
            query_id="bounce", kind="event",
            event_id="first_ground_contact",
        ))
        self.assertTrue({
            "event", "event_condition", "phase", "boundary_validation",
            "law", "process",
        }.issubset(node_types(result)))
        self.assertTrue({
            "triggers", "transitions_to", "validated_by",
            "evolves_condition", "instantiates",
        }.issubset(relations(result)))

    def test_process_query_survives_completion_and_links_termination(self):
        engine = make_free_fall(5, gravity=10, dt=0.3)
        process_id = engine.active_processes[0].process_id
        engine.run_until_complete(max_time=2)
        result = engine.causal_query(CausalQuery(
            query_id="fall", kind="process", process_id=process_id,
        ))
        self.assertEqual("completed", result["summary"]["status"])
        self.assertTrue(result["summary"]["active_steps"])
        self.assertIn("active_during", relations(result))
        self.assertIn("terminates", relations(result))

    def test_unknown_occurrence_and_unknown_process_are_rejected(self):
        engine = make_free_fall(5, gravity=10, dt=0.3)
        engine.run_until_complete(max_time=2)
        with self.assertRaises(ValueError):
            engine.causal_query(CausalQuery(
                query_id="missing-event", kind="event",
                event_id="ground_contact", occurrence=1,
            ))
        with self.assertRaises(ValueError):
            engine.causal_query(CausalQuery(
                query_id="missing-process", kind="process", process_id="ghost",
            ))

    def test_query_is_deterministic_and_does_not_mutate_source(self):
        engine = make_uniform_acceleration(acceleration=1, duration=1, dt=0.2)
        engine.step()
        before = copy.deepcopy(engine.export_record())
        query = CausalQuery(
            query_id="stable", kind="state_change", step_index=1,
            object_id="body", field_name="position",
        )
        first = engine.causal_query(query)
        second = engine.causal_query(query)
        self.assertEqual(first, second)
        self.assertEqual(64, len(first["result_hash"]))
        self.assertEqual(before, engine.export_record())

    def test_child_query_binds_child_branch_source(self):
        root = make_uniform_acceleration(acceleration=1, duration=1, dt=0.2)
        root.step()
        child = root.fork("what_if")
        result = child.causal_query(CausalQuery(
            query_id="child", kind="state_change", step_index=1,
            object_id="body", field_name="velocity",
        ))
        self.assertEqual("what_if", result["source"]["branch_id"])


class SessionCausalQueryTests(unittest.TestCase):
    def test_session_records_status_and_export_history(self):
        manager = SimulationSessionManager()
        engine = manager.prepare_engine(
            make_uniform_acceleration(acceleration=2, duration=1, dt=0.2)
        )
        engine.step()
        before = engine.state.to_dict()
        result = manager.causal_query({
            "query_id": "session", "kind": "state_change",
            "step_index": 1, "object_id": "body", "field_name": "velocity",
            "event_id": None, "occurrence": 0, "process_id": None,
            "version": CAUSAL_QUERY_VERSION,
        })
        self.assertEqual(before, engine.state.to_dict())
        self.assertEqual(
            result["result_hash"],
            manager.status()["causal_queries"][0]["result_hash"],
        )
        self.assertEqual(
            result["result_hash"],
            manager.export_session()["causal_queries"][0]["result_hash"],
        )


if __name__ == "__main__":
    unittest.main()
