import math
import unittest
from copy import deepcopy

from candidate_engine import evaluate_candidates
from formula_engine import FORMULAS
from ir_model import infer_object_type, migrate_ir, validate_ir
from law_registry import LAW_REGISTRY, apply_state_outputs, check_output, execute_law, resolve_state_inputs
from law_test_generation import generate_basic_cases, validate_declaration
from run_record import replay_ir
from state_machine import PhysicsStateMachine


class ClosedIRContractTests(unittest.TestCase):
    def setUp(self):
        self.legacy = {
            "formula": "free_fall", "params": {"height": 10},
            "param_sources": {"height": {"source": "explicit"}},
            "intent": "solve", "persistent": True, "object_name": "ball",
        }

    def test_unknown_v1_field_is_rejected(self):
        ir = migrate_ir(self.legacy)
        ir["llm_private_guess"] = 42
        result = validate_ir(ir)
        self.assertFalse(result["valid"])
        self.assertIn("unknown_field", {issue["code"] for issue in result["issues"]})

    def test_numeric_binding_has_complete_provenance_and_object_path(self):
        binding = migrate_ir(self.legacy)["program"][0]["bindings"]["height"]
        self.assertEqual({"source", "actor", "note", "confidence", "observed_at"},
                         set(binding["provenance"]))
        self.assertEqual("ball", binding["object_id"])
        self.assertEqual("world.objects.ball.properties.height", binding["property_path"])

    def test_binding_cannot_claim_another_object(self):
        ir = migrate_ir(self.legacy)
        ir["program"][0]["bindings"]["height"]["object_id"] = "other"
        result = validate_ir(ir)
        self.assertIn("binding_object", {issue["code"] for issue in result["issues"]})

    def test_system_name_has_priority_over_child_object_hint(self):
        self.assertEqual("system", infer_object_type("two_ball_system"))


class LawDefinitionTests(unittest.TestCase):
    def test_every_formula_has_a_native_law_contract(self):
        self.assertEqual(set(FORMULAS), set(LAW_REGISTRY))
        self.assertEqual(
            set(),
            {
                name for name, law in LAW_REGISTRY.items()
                if law.migration_status != "native"
            },
        )

    def test_kinematic_laws_are_native_and_complete(self):
        for name in ("free_fall", "projectile_horizontal", "projectile_angled", "uniform_acceleration",
                     "can_push", "inclined_plane", "kinetic_energy", "potential_energy", "collision",
                     "shm_displacement", "newton_second_law", "friction_force", "hooke_law"):
            with self.subTest(law=name):
                law = LAW_REGISTRY[name]
                self.assertEqual("native", law.migration_status)
                self.assertFalse(validate_declaration(law), validate_declaration(law))
                self.assertTrue(law.inputs)
                self.assertTrue(law.outputs)
                self.assertTrue(law.applicability.domain)
                if name not in {"can_push", "kinetic_energy", "potential_energy"}:
                    self.assertTrue(law.state_outputs)
                self.assertTrue(law.postconditions)

    def test_existing_formula_engine_is_used_as_executor(self):
        execution = execute_law("free_fall", {"height": 20, "gravity": 9.8})
        self.assertTrue(execution.success, execution.issues)
        self.assertEqual("deterministic_formula/v1", execution.evidence["executor"])
        self.assertEqual(19.8, execution.output["result"]["velocity"])

    def test_declared_output_dimensions_and_domain_are_evidence(self):
        execution = execute_law("projectile_horizontal", {"initial_velocity": 10, "height": 5})
        metadata = execution.evidence["law"]
        self.assertEqual("length", metadata["outputs"]["range"]["dimension"])
        self.assertIn("忽略空气阻力", metadata["applicability"]["approximations"])

    def test_postcondition_rejects_impossible_endpoint(self):
        law = LAW_REGISTRY["free_fall"]
        issues = check_output(law, {"height": 10}, {"result": {"time": 1, "velocity": 2, "position_y": 3}})
        self.assertIn("ground_endpoint", {issue["code"] for issue in issues})

    def test_declarations_generate_replayable_basic_cases(self):
        for law in LAW_REGISTRY.values():
            cases = generate_basic_cases(law)
            self.assertGreaterEqual(len(cases), 2)
            for case in cases:
                execution = execute_law(law.law_id, deepcopy(case.params))
                with self.subTest(case=case.case_id):
                    self.assertEqual(case.expected_success, execution.success)
                    if case.expected_missing:
                        self.assertTrue(execution.missing_inputs)

    def test_domain_constraints_reject_before_formula_execution(self):
        execution = execute_law("free_fall", {"height": -1, "gravity": 9.8})
        self.assertFalse(execution.success)
        self.assertEqual("applicability", execution.issues[0]["stage"])
        self.assertEqual("height_nonnegative", execution.issues[0]["code"])
        self.assertIsNone(execution.output)

    def test_object_applicability_is_enforced_by_normal_execution(self):
        execution = execute_law("kinetic_energy", {"mass": 2, "velocity": 3},
                                object_id="battery", object_type="circuit")
        self.assertFalse(execution.success)
        self.assertEqual("object_type", execution.issues[0]["code"])

    def test_law_reference_is_versioned_and_hash_stable(self):
        law = LAW_REGISTRY["free_fall"]
        first = law.reference()
        second = law.reference()
        self.assertEqual(first, second)
        self.assertEqual("1.0.0", first["law_version"])
        self.assertEqual(64, len(first["contract_hash"]))

    def test_offline_replay_records_law_reference(self):
        replay = replay_ir({
            "formula": "newton_second_law", "params": {"force": 10, "mass": 2},
            "intent": "solve", "persistent": True, "object_name": "cart",
        })
        self.assertTrue(replay["success"], replay["errors"])
        self.assertEqual(getattr(LAW_REGISTRY["newton_second_law"], "contract_hash")(),
                         replay["execution"][0]["law_reference"]["contract_hash"])

    def test_collision_checks_momentum_and_energy_class(self):
        execution = execute_law("collision", {
            "mass1": 1, "velocity1_before": 10, "mass2": 1,
            "velocity2_before": 0, "collision_type": "elastic",
        })
        self.assertTrue(execution.success, execution.issues)
        self.assertAlmostEqual(execution.output["result"]["p_before"],
                               execution.output["result"]["p_after"])


class StateBindingAndCandidateTests(unittest.TestCase):
    def test_state_input_never_scans_another_object(self):
        machine = PhysicsStateMachine()
        machine.set_object_attr("other_ball", "velocity", 12, "test")
        params = {"initial_velocity": None, "height": 5}
        fills = resolve_state_inputs(LAW_REGISTRY["projectile_horizontal"], params, machine, "ball")
        self.assertEqual([], fills)
        self.assertIsNone(params["initial_velocity"])

    def test_declared_output_maps_formula_name_to_world_property(self):
        machine = PhysicsStateMachine()
        apply_state_outputs(LAW_REGISTRY["uniform_acceleration"],
                            {"final_velocity": 14, "displacement": 32}, machine, "car")
        self.assertEqual(14, machine.get("car", "velocity"))
        self.assertEqual(32, machine.get("car", "position"))
        self.assertNotIn("final_velocity", machine.get_object("car"))

    def test_candidate_reports_structured_missing_inputs(self):
        raw = {
            "candidates": [{"candidate_id": "c1", "formula": "projectile_horizontal",
                            "params": {"height": 5}, "object_name": "ball"}],
            "intent": "solve", "persistent": True, "scene_objects": {"ball": {}},
            "object_types": {"ball": "rigid_body"},
        }
        result = evaluate_candidates(raw, PhysicsStateMachine())
        missing = result["evaluations"][0]["missing_inputs"]
        self.assertEqual("initial_velocity", missing[0]["parameter"])
        self.assertEqual("ball", missing[0]["object_id"])

    def test_kinetic_energy_missing_input_prefers_proposed_velocity(self):
        raw = {
            "formula": "kinetic_energy",
            "params": {"mass": 0.5, "velocity": None},
            "param_sources": {
                "mass": {"source": "explicit", "confidence": 1.0},
                "velocity": {"source": "state_machine", "confidence": 1.0},
            },
            "object_name": "ball",
            "intent": "solve",
            "persistent": True,
            "scene_objects": {"ball": {"mass": 0.5}},
            "scene_object_sources": {
                "ball": {"mass": {"source": "explicit", "confidence": 1.0}},
            },
            "object_types": {"ball": "rigid_body"},
        }
        result = evaluate_candidates(raw, PhysicsStateMachine())
        missing = result["evaluations"][0]["missing_inputs"]
        self.assertEqual(["velocity"], [item["parameter"] for item in missing])

    def test_kinetic_energy_resolves_speed_from_velocity_components(self):
        machine = PhysicsStateMachine()
        machine.set_object_attr("ball", "vx", 3, "test")
        machine.set_object_attr("ball", "vy", -4, "test")
        params = {"mass": 2, "velocity": None}
        fills = resolve_state_inputs(
            LAW_REGISTRY["kinetic_energy"], params, machine, "ball",
        )
        self.assertEqual(5, params["velocity"])
        speed_fill = next(
            item for item in fills if item["parameter"] == "velocity"
        )
        self.assertEqual("magnitude_2d", speed_fill["transform"])
        self.assertEqual(2, len(speed_fill["property_paths"]))

    def test_state_migration_is_visible_in_history(self):
        machine = PhysicsStateMachine()
        ok, _ = machine.import_state('{"objects":{"car":{"final_velocity":12}}}')
        self.assertTrue(ok)
        self.assertTrue(any("[字段迁移] car.final_velocity" in item for item in machine.get_history()))


if __name__ == "__main__":
    unittest.main()
