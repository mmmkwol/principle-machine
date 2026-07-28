import sys
import types
import unittest

# core 的确定性内部函数测试不需要 OpenAI SDK；测试环境用占位模块阻止联网依赖。
if "openai" not in sys.modules:
    fake_openai = types.ModuleType("openai")
    fake_openai.OpenAI = object
    sys.modules["openai"] = fake_openai

from core import _run_calculation
from diagnostics import clear_diagnostics, get_diagnostics
from formula_engine import FORMULAS, calculate
from intuitive_reference import build_intuitive_references
from state_machine import ComputationLog, PhysicsStateMachine
from translation_validator import validate_translation


VALID_FORMULA_CASES = {
    "can_push": {"object_mass": 10, "friction_coeff": 0.3, "applied_force": 100},
    "newton_second_law": {"force": 10, "mass": 2},
    "friction_force": {"friction_coeff": 0.3, "mass": 10},
    "free_fall": {"height": 20},
    "projectile_horizontal": {"initial_velocity": 10, "height": 5},
    "projectile_angled": {"initial_velocity": 10, "angle": 45},
    "kinetic_energy": {"mass": 2, "velocity": 3},
    "potential_energy": {"mass": 2, "height": 3},
    "work_done": {"force": 10, "displacement": 2},
    "uniform_acceleration": {"initial_velocity": 2, "acceleration": 3, "time": 4},
    "momentum_impulse": {"mass": 1, "initial_velocity": 0, "final_velocity": 10, "time": 2},
    "inclined_plane": {"mass": 1, "angle": 30},
    "buoyancy": {"fluid_density": 1000, "displaced_volume": 0.001, "object_mass": 0.5},
    "circular_motion": {"mass": 1, "radius": 2, "velocity": 3},
    "hooke_law": {"spring_constant": 100, "displacement": 0.1},
    "spring_launch": {"spring_constant": 200, "compression": 0.5, "mass": 0.5},
    "universal_gravitation": {"mass1": 5.97e24, "mass2": 1, "distance": 6.37e6},
    "simple_pendulum": {"length": 1},
    "work_energy": {"mass": 1, "velocity1": 0, "height1": 10, "height2": 0},
    "collision": {"mass1": 1, "velocity1_before": 10, "mass2": 1, "velocity2_before": 0, "collision_type": "elastic"},
    "pressure": {"force": 100, "area": 0.1},
    "power": {"work": 100, "time": 10},
    "lever_torque": {"force1": 10, "arm1": 2, "force2": 20, "arm2": 1},
    "density": {"mass": 2, "volume": 0.001},
    "heat_capacity": {"specific_heat": 4200, "mass": 2, "temp_change": 5},
    "ideal_gas": {"pressure": 101325, "volume": 0.024, "moles": 1},
    "coulomb_law": {"charge1": 1e-6, "charge2": 2e-6, "distance": 0.1},
    "ohm_law": {"voltage": 12, "resistance": 4},
    "electric_power": {"voltage": 12, "current": 2},
    "capacitor_energy": {"capacitance": 1e-6, "voltage": 10},
    "circuit_resistance": {"circuit_type": "series", "R1": 10, "R2": 20},
    "shm_period": {"mass": 1, "spring_constant": 100},
    "momentum_conservation": {"mass1": 1, "velocity1_before": 10, "mass2": 1, "velocity2_before": 0, "velocity1_after": 0},
    "shm_displacement": {"amplitude": 1, "angular_frequency": 2, "time": 0.5},
}


class StateContractTests(unittest.TestCase):
    def test_scene_state_commit_rejects_estimated_and_unknown_values(self):
        machine = PhysicsStateMachine()
        machine.update_from_scene_objects(
            {
                "ball": {
                    "position_y": 5,
                    "position_x": 0,
                    "mass": 2,
                    "temperature": 20,
                },
            },
            scene_object_sources={
                "ball": {
                    "position_y": {"source": "explicit"},
                    "position_x": {"source": "program"},
                    "mass": {"source": "estimated"},
                    "temperature": {"source": "unknown"},
                },
            },
        )
        self.assertEqual(5, machine.get("ball", "position_y"))
        self.assertEqual(0, machine.get("ball", "position_x"))
        self.assertIsNone(machine.get("ball", "mass"))
        self.assertIsNone(machine.get("ball", "temperature"))

    def test_formula_result_maps_to_canonical_velocity(self):
        machine = PhysicsStateMachine()
        output = calculate("uniform_acceleration", VALID_FORMULA_CASES["uniform_acceleration"])
        machine.update_from_result(
            "uniform_acceleration", output["result"],
            FORMULAS["uniform_acceleration"]["state_outputs"], "car", True,
        )
        self.assertEqual(14, machine.get("car", "velocity"))
        self.assertEqual(14, machine.get("car", "final_velocity"))
        self.assertNotIn("final_velocity", machine.get_object("car"))

    def test_legacy_import_migrates_velocity_aliases(self):
        machine = PhysicsStateMachine()
        ok, message = machine.import_state('{"objects":{"car":{"final_velocity":12},"cart":{"v_final":3}}}')
        self.assertTrue(ok, message)
        self.assertEqual({"velocity": 12}, machine.get_object("car"))
        self.assertEqual({"velocity": 3}, machine.get_object("cart"))


class TransactionTests(unittest.TestCase):
    def test_failed_chain_rolls_back_state_and_log(self):
        machine = PhysicsStateMachine()
        machine.set_object_attr("car", "velocity", 2, "test")
        log = ComputationLog()
        data = {
            "formulas": [
                {"formula": "uniform_acceleration", "object_name": "car", "params": {"initial_velocity": 2, "acceleration": 3, "time": 4}},
                {"formula": "free_fall", "object_name": "ball", "params": {}},
            ]
        }
        before = machine.snapshot()
        _, _, _, _, error = _run_calculation(data, log, True, "solve", machine)
        self.assertIsNotNone(error)
        self.assertEqual(before["objects"], machine.get_all_objects())
        self.assertEqual([], log.get_entries())

    def test_successful_chain_commits_canonical_state(self):
        machine = PhysicsStateMachine()
        log = ComputationLog()
        data = {"formula": "uniform_acceleration", "params": {"initial_velocity": 2, "acceleration": 3, "time": 4}, "object_name": "car"}
        _, _, _, _, error = _run_calculation(data, log, True, "solve", machine)
        self.assertIsNone(error)
        self.assertEqual(14, machine.get("car", "velocity"))
        self.assertEqual(1, len(log.get_entries()))

    def test_log_distinguishes_state_outputs_from_calculation_only_results(self):
        machine = PhysicsStateMachine()
        log = ComputationLog()
        data = {
            "formulas": [
                {
                    "formula": "ohm_law",
                    "params": {"voltage": 12, "resistance": 4},
                    "object_name": "circuit",
                },
                {
                    "formula": "electric_power",
                    "params": {"voltage": 12, "current": 3},
                    "object_name": "circuit",
                },
            ],
        }
        _, _, _, _, error = _run_calculation(data, log, True, "solve", machine)
        self.assertIsNone(error)
        display = log.format_display()
        self.assertIn("[ohm_law]", display)
        self.assertIn("状态输出=current", display)
        self.assertIn("[electric_power]", display)
        self.assertIn("状态输出=无（仅计算记录）", display)

    def test_scene_initial_state_does_not_overwrite_formula_final_state(self):
        machine = PhysicsStateMachine()
        data = {
            "formula": "free_fall",
            "params": {"height": 20},
            "object_name": "ball",
            "scene_objects": {"ball": {"position_y": 20}},
        }
        _, _, _, _, error = _run_calculation(data, None, True, "solve", machine)
        self.assertIsNone(error)
        self.assertEqual(0, machine.get("ball", "position_y"))
        self.assertEqual(19.8, machine.get("ball", "velocity"))

    def test_hypothetical_chain_uses_working_state_without_commit(self):
        machine = PhysicsStateMachine()
        log = ComputationLog()
        data = {
            "formulas": [
                {"formula": "spring_launch", "object_name": "ball", "params": {"spring_constant": 200, "compression": 0.5, "mass": 0.5}},
                {"formula": "projectile_horizontal", "object_name": "ball", "params": {"initial_velocity": None, "height": 5}},
            ]
        }
        _, conclusions, _, _, error = _run_calculation(data, log, False, "hypothetical", machine)
        self.assertIsNone(error)
        self.assertEqual(2, len(conclusions))
        self.assertEqual({}, machine.get_all_objects())
        self.assertEqual(2, len(log.get_entries()))


class ValidationAndRenderingBoundaryTests(unittest.TestCase):
    def test_validator_checks_each_formula_params(self):
        data = {
            "formulas": [
                {"formula": "free_fall", "params": {"height": 20}},
                {"formula": "projectile_horizontal", "params": {"initial_velocity": 15, "height": 5}},
            ]
        }
        result = validate_translation("第一阶段高度20米；第二阶段初速度10米每秒，高度5米。", data)
        paths = {warning.get("param_path") for warning in result["warnings"]}
        self.assertIn("formulas[1].params.initial_velocity", paths)

    def test_validator_does_not_bind_gravity_to_initial_velocity(self):
        data = {
            "formula": "projectile_horizontal",
            "params": {"initial_velocity": 10, "height": 5, "gravity": 9.8},
            "param_sources": {
                key: {"source": "explicit"}
                for key in ("initial_velocity", "height", "gravity")
            },
        }
        analysis = (
            "小球从5米高处以10 m/s抛出，水平向右抛出。"
            "水平初速度与高度用于平抛计算，重力加速度为9.8 m/s²。"
        )
        result = validate_translation(analysis, data)
        self.assertFalse(result["has_warning"], result["summary"])

    def test_validator_uses_parameter_notes_in_dense_multi_value_analysis(self):
        data = {
            "formula": "projectile_horizontal",
            "params": {"initial_velocity": 10, "height": 5, "gravity": 9.8},
            "param_sources": {
                "initial_velocity": {
                    "source": "explicit",
                    "note": "用户明确给出：10 m/s 水平向右抛出",
                },
                "height": {
                    "source": "explicit",
                    "note": "用户明确给出：从 5 m 高处",
                },
                "gravity": {
                    "source": "explicit",
                    "note": "用户明确给出：重力加速度为 9.8 m/s²",
                },
            },
        }
        analysis = (
            "该公式已知水平初速度、抛出高度和重力加速度，可以同时计算结果。"
            "用户提供了initial_velocity=10 m/s, height=5 m, gravity=9.8 m/s²。"
        )
        result = validate_translation(analysis, data)
        self.assertFalse(result["has_warning"], result["summary"])

        data["params"]["height"] = 9.8
        result = validate_translation(analysis, data)
        self.assertTrue(result["has_warning"])
        self.assertIn("来源说明值为 5.0", result["summary"])

    def test_validator_provenance_notes_cover_every_formula_smoke_case(self):
        for formula_name, params in VALID_FORMULA_CASES.items():
            numeric_params = {
                name: value for name, value in params.items()
                if isinstance(value, (int, float)) and not isinstance(value, bool)
            }
            sources = {}
            assignments = []
            for name, value in numeric_params.items():
                unit = FORMULAS[formula_name]["param_specs"][name][1]
                sources[name] = {
                    "source": "explicit",
                    "note": f"{name}={value} {unit}".strip(),
                }
                assignments.append(f"{name}={value} {unit}".strip())
            data = {
                "formula": formula_name,
                "params": dict(params),
                "param_sources": sources,
            }
            with self.subTest(formula=formula_name, mode="consistent"):
                result = validate_translation(
                    "已知" + ", ".join(assignments) + "，据此选择公式。",
                    data,
                )
                self.assertFalse(result["has_warning"], result["summary"])

            if numeric_params:
                changed_name = next(iter(numeric_params))
                original = numeric_params[changed_name]
                data["params"][changed_name] = (
                    original + 1 if original == 0 else original * 2
                )
                with self.subTest(formula=formula_name, mode="tampered"):
                    result = validate_translation(
                        "已知" + ", ".join(assignments) + "，据此选择公式。",
                        data,
                    )
                    self.assertIn(
                        f"params.{changed_name}",
                        {warning.get("param_path") for warning in result["warnings"]},
                        result["summary"],
                    )

    def test_validator_checks_converted_units_without_cross_binding_gravity(self):
        data = {
            "formula": "free_fall",
            "params": {"height": 5, "gravity": 9.8},
            "param_sources": {
                "height": {
                    "source": "converted",
                    "note": "用户给出500 cm，换算为5 m",
                },
                "gravity": {"source": "explicit"},
            },
        }
        analysis = "用户给出高度500 cm和重力加速度9.8 m/s²，高度需换算为米。"
        result = validate_translation(analysis, data)
        self.assertFalse(result["has_warning"], result["summary"])

        data["params"]["height"] = 9.8
        result = validate_translation(analysis, data)
        self.assertTrue(result["has_warning"])
        self.assertIn("来源单位换算结果应为 5.0", result["summary"])

    def test_intuitive_references_are_program_calculated(self):
        refs = build_intuitive_references({"demo": {"force": 19600, "height": 6, "velocity": 10, "heat": 42000}})
        by_kind = {item["kind"]: item for item in refs}
        self.assertEqual(2.0, by_kind["force_equivalent"]["tonne_force"])
        self.assertEqual(2.0, by_kind["floor_equivalent"]["floors_at_3m"])
        self.assertEqual(36.0, by_kind["speed_conversion"]["kilometres_per_hour"])
        self.assertEqual(42.0, by_kind["energy_conversion"]["kilojoules"])


class FormulaBoundaryTests(unittest.TestCase):
    def test_every_registered_formula_has_valid_smoke_case(self):
        self.assertEqual(set(FORMULAS), set(VALID_FORMULA_CASES))
        for name, params in VALID_FORMULA_CASES.items():
            with self.subTest(formula=name):
                output = calculate(name, params)
                self.assertNotIn("error", output, output.get("error"))
                self.assertIn("result", output)

    def test_every_formula_rejects_completely_missing_input(self):
        for name in FORMULAS:
            with self.subTest(formula=name):
                output = calculate(name, {})
                self.assertIn("error", output)

    def test_numeric_failure_is_structured_and_diagnosed(self):
        clear_diagnostics()
        output = calculate("ohm_law", {"voltage": 12, "resistance": "invalid"})
        self.assertIn("error", output)
        self.assertIn("diagnostic", output)
        diagnostics = get_diagnostics()
        self.assertEqual("formula.calculate", diagnostics[-1]["stage"])
        self.assertEqual("拒绝本次公式结果", diagnostics[-1]["fallback"])


if __name__ == "__main__":
    unittest.main()
