import unittest

from simulation import (
    LAW_COMPOSITION_VERSION,
    ConstraintLaw,
    DerivativeLaw,
    LawCompositionContract,
    SimulationConfig,
    SimulationEngine,
    SimulationProgram,
    make_force_balance,
    replay_record,
)
from simulation_session import SimulationSessionManager


def _program(contract=None):
    return SimulationProgram(
        scenario="uniform_acceleration",
        object_id="body",
        parameters={},
        initial_state={"body": {"value": 0.0, "derived": 0.0}},
        law_composition=contract,
        config=SimulationConfig(dt=0.1),
    )


class LawCompositionContractTests(unittest.TestCase):
    def test_contract_rejects_unknown_combiner_and_reversed_override_chain(self):
        with self.assertRaisesRegex(ValueError, "只支持 .*sum"):
            LawCompositionContract(
                derivative_combiners={"objects.body.value": "last_wins"},
            )
        with self.assertRaisesRegex(ValueError, "必须遵循 constraint_order"):
            LawCompositionContract(
                constraint_order=["first", "second"],
                constraint_overrides={
                    "objects.body.derived": ["second", "first"],
                },
            )

    def test_undeclared_derivative_conflict_aborts_without_commit(self):
        laws = [
            DerivativeLaw("left", "body", lambda state: {"value": 1.0}),
            DerivativeLaw("right", "body", lambda state: {"value": 2.0}),
        ]
        engine = SimulationEngine(_program(), laws)
        before = engine.state.to_dict()
        with self.assertRaisesRegex(ValueError, "导数冲突 .*未声明 sum"):
            engine.step()
        self.assertEqual(before, engine.state.to_dict())
        self.assertEqual([], engine.trace)

    def test_declared_sum_is_independent_of_input_law_order(self):
        contract = LawCompositionContract(
            derivative_combiners={"objects.body.value": "sum"},
        )
        left = DerivativeLaw("left", "body", lambda state: {"value": 1.0})
        right = DerivativeLaw("right", "body", lambda state: {"value": 2.0})
        first = SimulationEngine(_program(contract), [left, right]).step()
        second = SimulationEngine(_program(contract), [right, left]).step()
        self.assertEqual(first, second)
        resolution = first["law_composition"]["derivative_resolutions"][-1]
        self.assertEqual("sum", resolution["combiner"])
        self.assertEqual(3.0, resolution["result"])

    def test_undeclared_constraint_overwrite_is_rejected(self):
        contract = LawCompositionContract(constraint_order=["first", "second"])
        constraints = [
            ConstraintLaw("first", lambda state: state.set("body", "derived", 1.0)),
            ConstraintLaw("second", lambda state: state.set("body", "derived", 2.0)),
        ]
        with self.assertRaisesRegex(ValueError, "约束冲突 .*未被明确允许"):
            SimulationEngine(_program(contract), [], constraints=constraints)

    def test_declared_constraint_override_uses_contract_order(self):
        contract = LawCompositionContract(
            constraint_order=["first", "second"],
            constraint_overrides={
                "objects.body.derived": ["first", "second"],
            },
        )
        constraints = [
            ConstraintLaw("second", lambda state: state.set("body", "derived", 2.0)),
            ConstraintLaw("first", lambda state: state.set("body", "derived", 1.0)),
        ]
        engine = SimulationEngine(_program(contract), [], constraints=constraints)
        self.assertEqual(2.0, engine.state.get("body", "derived"))
        record = engine.step()
        resolution = record["law_composition"]["constraint_resolutions"][0]
        self.assertEqual(["first", "second"], resolution["writers"])


class ForceBalanceBenchmarkTests(unittest.TestCase):
    def test_force_balance_records_contributions_and_constraint_resolution(self):
        engine = make_force_balance(
            driving_acceleration=3.0,
            opposing_acceleration=1.0,
            duration=1.0,
            dt=0.2,
        )
        record = engine.step()
        self.assertAlmostEqual(0.04, engine.state.get("body", "position"), places=12)
        self.assertAlmostEqual(0.4, engine.state.get("body", "velocity"), places=12)
        self.assertEqual(2.0, engine.state.get("body", "acceleration"))
        audit = record["law_composition"]
        self.assertEqual(LAW_COMPOSITION_VERSION, audit["contract"]["version"])
        velocity = next(
            item for item in audit["derivative_resolutions"]
            if item["path"] == "objects.body.velocity"
        )
        self.assertEqual("sum", velocity["combiner"])
        self.assertEqual(2.0, velocity["result"])
        self.assertEqual(
            ["declared_drive", "net_acceleration"],
            audit["constraint_resolutions"][0]["writers"],
        )

    def test_force_balance_record_replays_exactly(self):
        engine = make_force_balance(
            driving_acceleration=4.0,
            opposing_acceleration=1.5,
            duration=0.7,
            dt=0.13,
        )
        engine.run_until_complete()
        replay = replay_record(engine.export_record())
        self.assertTrue(replay["success"], replay["errors"])

    def test_session_exposes_law_composition_contract(self):
        manager = SimulationSessionManager()
        manager.prepare_engine(make_force_balance(
            driving_acceleration=2.0,
            opposing_acceleration=0.5,
            duration=0.2,
        ))
        contract = manager.status()["law_composition"]
        self.assertEqual(LAW_COMPOSITION_VERSION, contract["version"])
        self.assertEqual("sum", contract["derivative_combiners"]["objects.body.velocity"])


if __name__ == "__main__":
    unittest.main()
