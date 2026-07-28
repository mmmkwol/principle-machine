import unittest

from simulation import (
    DerivativeLaw,
    EventRule,
    PHASE_BOUNDARY_VERSION,
    PhaseBoundaryContract,
    SimulationConfig,
    SimulationEngine,
    SimulationPhase,
    SimulationProgram,
    make_single_bounce,
)


def _engine_with_boundary(contract, transition):
    object_id = "body"
    law = DerivativeLaw(
        "constant_velocity", object_id,
        lambda state: {"position": state.get(object_id, "velocity", 0.0)},
    )
    event = EventRule(
        "switch", object_id,
        condition=lambda state: 0.1 - state.time,
        transition=transition,
        direction=-1,
        trigger_time=0.1,
        next_phase="after",
        boundary_contract=contract,
    )
    phases = [
        SimulationPhase("before", [law], [event]),
        SimulationPhase("after", [law]),
    ]
    program = SimulationProgram(
        scenario="uniform_acceleration",
        object_id=object_id,
        parameters={},
        initial_state={object_id: {"position": 0.0, "velocity": 1.0}},
        config=SimulationConfig(dt=0.2),
    )
    return SimulationEngine(program, [], phases=phases, initial_phase="before")


class PhaseBoundaryContractTests(unittest.TestCase):
    def test_phase_switch_requires_explicit_boundary_contract(self):
        with self.assertRaisesRegex(ValueError, "必须声明 boundary_contract"):
            EventRule(
                "switch", "body", lambda state: 0.0, lambda state: None,
                next_phase="after",
            )

    def test_contract_rejects_overlap_and_invalid_paths(self):
        with self.assertRaisesRegex(ValueError, "不能同时声明"):
            PhaseBoundaryContract(
                continuous_fields=["objects.body.position"],
                allowed_discontinuities=["objects.body.position"],
            )
        with self.assertRaisesRegex(ValueError, "路径数组"):
            PhaseBoundaryContract(continuous_fields=["body.position"])

    def test_allowed_discontinuity_is_audited_at_phase_boundary(self):
        contract = PhaseBoundaryContract(
            continuous_fields=["objects.body.position"],
            allowed_discontinuities=["objects.body.velocity"],
        )
        engine = _engine_with_boundary(
            contract,
            lambda state: state.set("body", "velocity", -2.0),
        )
        record = engine.step()
        validation = record["event"]["boundary_validation"]
        self.assertTrue(validation["valid"])
        self.assertEqual(PHASE_BOUNDARY_VERSION, validation["contract"]["version"])
        self.assertEqual(
            ["objects.body.velocity"],
            [item["path"] for item in validation["observed_discontinuities"]],
        )
        self.assertEqual("after", engine.current_phase_id)
        self.assertEqual(-2.0, engine.state.get("body", "velocity"))

    def test_undeclared_change_is_rejected_before_runtime_commit(self):
        contract = PhaseBoundaryContract(
            continuous_fields=["objects.body.position"],
            allowed_discontinuities=["objects.body.velocity"],
        )

        def invalid_transition(state):
            state.set("body", "position", 99.0)
            state.set("body", "velocity", -2.0)

        engine = _engine_with_boundary(contract, invalid_transition)
        with self.assertRaisesRegex(ValueError, "连续量 .*发生变化"):
            engine.step()
        self.assertEqual(0.0, engine.state.time)
        self.assertEqual("before", engine.current_phase_id)
        self.assertEqual([], engine.trace)
        self.assertEqual([], engine.event_log)

    def test_single_bounce_declares_and_passes_each_boundary(self):
        engine = make_single_bounce(height=5, restitution=0.5, gravity=10, dt=0.7)
        engine.run_until_complete()
        self.assertEqual(3, len(engine.event_log))
        for event in engine.event_log:
            validation = event["boundary_validation"]
            self.assertIsNotNone(validation)
            self.assertTrue(validation["valid"], validation["issues"])
        first = engine.event_log[0]["boundary_validation"]
        self.assertEqual(
            ["objects.ball.velocity_y"],
            [item["path"] for item in first["observed_discontinuities"]],
        )


if __name__ == "__main__":
    unittest.main()
