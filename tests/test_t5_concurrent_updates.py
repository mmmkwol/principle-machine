import math
import unittest

from simulation import (
    CONCURRENT_UPDATE_VERSION,
    ConcurrentUpdateContract,
    ConstraintLaw,
    DerivativeLaw,
    LawCompositionContract,
    SimulationConfig,
    SimulationEngine,
    SimulationProgram,
    make_coupled_pair,
    replay_record,
)
from simulation_session import SimulationSessionManager


def _program():
    return SimulationProgram(
        scenario="coupled_pair",
        object_id="a",
        parameters={},
        initial_state={"a": {"value": 1.0}, "b": {"value": 2.0}},
        concurrent_update=ConcurrentUpdateContract(["a", "b"]),
        config=SimulationConfig(dt=0.1),
    )


class ConcurrentUpdateContractTests(unittest.TestCase):
    def test_contract_is_closed_and_matches_complete_object_set(self):
        contract = ConcurrentUpdateContract(["b", "a"])
        self.assertEqual(["a", "b"], contract.object_ids)
        self.assertEqual(CONCURRENT_UPDATE_VERSION, contract.to_dict()["version"])
        with self.assertRaisesRegex(ValueError, "对象集合不匹配"):
            contract.validate_objects({"a": {"value": 1.0}})
        with self.assertRaisesRegex(ValueError, "只支持 global"):
            ConcurrentUpdateContract(["a"], clock="per_object")

    def test_law_target_must_be_declared_by_contract(self):
        law = DerivativeLaw("outside", "c", lambda state: {"value": 0.0})
        with self.assertRaisesRegex(ValueError, "不在并发更新契约"):
            SimulationEngine(_program(), [law])

    def test_each_law_reads_an_isolated_copy_of_the_same_stage_snapshot(self):
        def mutating_law(state):
            state.set("b", "value", 999.0)
            return {"value": 0.0}

        laws = [
            DerivativeLaw("mutator", "a", mutating_law),
            DerivativeLaw(
                "growth", "b",
                lambda state: {"value": state.get("b", "value")},
            ),
        ]
        engine = SimulationEngine(_program(), laws)
        engine.step()
        self.assertEqual(1.0, engine.state.get("a", "value"))
        self.assertAlmostEqual(2.0 * math.exp(0.1), engine.state.get("b", "value"), places=6)

    def test_failure_of_one_object_aborts_the_whole_step(self):
        def fail(_state):
            raise ValueError("object b failed")

        laws = [
            DerivativeLaw("a_ok", "a", lambda state: {"value": 1.0}),
            DerivativeLaw("b_fail", "b", fail),
        ]
        engine = SimulationEngine(_program(), laws)
        before = engine.state.to_dict()
        with self.assertRaisesRegex(ValueError, "object b failed"):
            engine.step()
        self.assertEqual(before, engine.state.to_dict())
        self.assertEqual([], engine.trace)

    def test_constraint_cannot_expand_the_closed_object_set(self):
        laws = [
            DerivativeLaw("a", "a", lambda state: {"value": 0.0}),
            DerivativeLaw("b", "b", lambda state: {"value": 0.0}),
        ]
        constraint = ConstraintLaw(
            "illegal_object",
            lambda state: state.set("c", "value", 1.0),
        )
        program = _program()
        program.law_composition = LawCompositionContract(
            constraint_order=["illegal_object"],
        )
        with self.assertRaisesRegex(ValueError, "对象集合不匹配"):
            SimulationEngine(program, laws, constraints=[constraint])


class CoupledPairBenchmarkTests(unittest.TestCase):
    def test_two_objects_advance_on_one_global_interval_and_atomic_record(self):
        engine = make_coupled_pair(value_a=1.0, value_b=0.0, duration=1.0, dt=0.1)
        record = engine.step()
        self.assertAlmostEqual(0.995004166667, engine.state.get("a", "value"), places=12)
        self.assertAlmostEqual(-0.099833333333, engine.state.get("b", "value"), places=12)
        concurrent = record["concurrent_update"]
        self.assertTrue(concurrent["committed"])
        self.assertEqual(0.0, concurrent["time_before"])
        self.assertEqual(0.1, concurrent["time_after"])
        self.assertEqual(["a", "b"], [item["object_id"] for item in concurrent["object_updates"]])

    def test_multi_object_record_replays_exactly(self):
        engine = make_coupled_pair(value_a=1.0, value_b=0.5, duration=0.6, dt=0.13)
        engine.run_until_complete()
        replay = replay_record(engine.export_record())
        self.assertTrue(replay["success"], replay["errors"])

    def test_session_exposes_concurrent_update_contract(self):
        manager = SimulationSessionManager()
        manager.prepare_engine(make_coupled_pair(duration=0.2, dt=0.1))
        contract = manager.status()["concurrent_update"]
        self.assertEqual(CONCURRENT_UPDATE_VERSION, contract["version"])
        self.assertEqual(["a", "b"], contract["object_ids"])


if __name__ == "__main__":
    unittest.main()
