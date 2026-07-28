import unittest
from datetime import datetime
import json
from pathlib import Path
import tempfile

from formula_engine import FORMULAS, calculate
from report_export import (
    build_judgment_audit_entry,
    build_markdown_record,
    package_visualization_assets,
)
from plot_timeline import (
    HAS_MPL, generate_all_plots, plot_phase_gantt, plot_trajectory,
)
from renderer_3d import _infer_scene
from simulation import make_free_fall
from simulation_session import SimulationSessionManager
from timeline import InstantEvent, Timeline, build_timeline


class MarkdownExportTests(unittest.TestCase):
    def test_supplement_and_simulation_audit_are_exported(self):
        first_attempt = build_judgment_audit_entry(
            kind="首次判定",
            translation="抛出方向不明确",
            rendering="请补充方向",
            recorded_at=datetime(2026, 7, 23, 17, 0, 0),
        )
        text = build_markdown_record(
            question="测试问题",
            supplement="水平向右抛出，gravity: 9.8",
            judgment_history=[first_attempt],
            simulation="会话状态",
            simulation_history=["### 12:00:00 · step\n\n推进一步"],
            exported_at=datetime(2026, 7, 23, 18, 0, 0),
        )
        self.assertIn("## 补充条件", text)
        self.assertIn("gravity: 9.8", text)
        self.assertIn("## 判定交互历史（当前结果之前）", text)
        self.assertIn("抛出方向不明确", text)
        self.assertIn("请补充方向", text)
        self.assertIn("## 持续模拟当前状态", text)
        self.assertIn("## 持续模拟操作记录", text)
        self.assertIn("推进一步", text)

    def test_visualization_assets_are_copied_and_linked(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            plot = root / "plot.tmp"
            animation = root / "animation.tmp"
            plot.write_bytes(b"png")
            animation.write_bytes(b"gif")
            report_path = root / "record.md"
            packaged = package_visualization_assets(
                report_path,
                plot_assets=[{
                    "name": "v-t", "path": str(plot),
                    "source": "当前持续模拟分支轨迹", "total_time": 1.0,
                }],
                animation_records=[{
                    "path": str(animation), "generated_at": "21:50:00",
                    "source": "当前持续模拟分支轨迹", "total_time": 1.0,
                }],
                visualization_history=["21:49:00：生成 v-t"],
            )
            text = build_markdown_record(visualization=packaged["markdown"])
            self.assertEqual(2, len(packaged["files"]))
            self.assertTrue(all(Path(path).is_file() for path in packaged["files"]))
            self.assertIn("## 时间轴与 3D 可视化证据", text)
            self.assertIn("record_assets/01_v-t.png", text)
            self.assertIn("record_assets/animation_01.tmp", text)

    def test_simulation_session_is_packaged_and_temp_paths_are_redacted(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            animation = root / "animation.gif"
            animation.write_bytes(b"gif")
            manager = SimulationSessionManager()
            engine = manager.prepare_engine(
                make_free_fall(5, gravity=10, dt=0.1),
                source_ir_hash="a" * 64,
            )
            engine.run_until_complete()
            session = manager.export_session()
            packaged = package_visualization_assets(
                root / "record.md",
                animation_records=[{
                    "path": str(animation), "generated_at": "21:50:00",
                    "source": "当前持续模拟分支轨迹", "total_time": 1.0,
                }],
                visualization_history=[
                    r"- 从 `C:\Users\tester\AppData\Local\Temp\physics.gif` 生成",
                ],
                simulation_session=session,
            )
            session_path = root / "record_assets" / "simulation_session.json"
            self.assertTrue(session_path.is_file())
            saved = json.loads(session_path.read_text(encoding="utf-8"))
            self.assertEqual(session["session_hash"], saved["session_hash"])
            self.assertEqual(
                session["branch_records"]["root"]["record_hash"],
                saved["branch_records"]["root"]["record_hash"],
            )
            self.assertEqual(
                len(engine.trace),
                len(saved["branch_records"]["root"]["trace"]),
            )
            self.assertIn("结构化持续模拟记录", packaged["markdown"])
            self.assertIn("record_assets/simulation_session.json",
                          packaged["markdown"])
            self.assertNotIn(r"C:\Users", packaged["markdown"])
            self.assertIn("本地临时文件（已打包）", packaged["markdown"])

    @unittest.skipUnless(HAS_MPL, "matplotlib is unavailable")
    def test_event_only_timeline_plot_labels_instant_events(self):
        timeline = Timeline()
        timeline.add_event(InstantEvent(
            t=0.0, event_name="ohm_law", obj_name="circuit",
            state_before={}, state_after={"current": 3.0},
        ))
        timeline.add_event(InstantEvent(
            t=0.0, event_name="electric_power", obj_name="circuit",
            state_before={"current": 3.0}, state_after={"power": 36.0},
        ))
        figure = plot_phase_gantt(timeline)
        self.assertIsNotNone(figure)
        labels = [text.get_text() for text in figure.axes[0].texts]
        self.assertTrue(any("ohm_law" in label for label in labels))
        self.assertTrue(any("electric_power" in label for label in labels))
        self.assertEqual(2, len(figure.axes[0].collections))

    @unittest.skipUnless(HAS_MPL, "matplotlib is unavailable")
    def test_free_fall_uses_vertical_position_plot_without_fake_trajectory(self):
        params = {"height": 5, "gravity": 9.8}
        output = calculate("free_fall", params)
        timeline = build_timeline([(
            "free_fall", output["result"],
            FORMULAS["free_fall"]["state_outputs"], "ball",
        )], [params])
        plots = generate_all_plots(timeline)
        self.assertIn("y-t", plots)
        self.assertNotIn("x-t", plots)
        self.assertNotIn("trajectory", plots)
        self.assertIsNone(plot_trajectory(timeline))
        y_values = plots["y-t"].axes[0].lines[0].get_ydata()
        self.assertGreater(y_values[0], y_values[-1])

    def test_vertical_free_fall_expands_3d_height_range_without_horizontal_position(self):
        params = {"height": 20, "gravity": 9.8}
        output = calculate("free_fall", params)
        timeline = build_timeline([(
            "free_fall", output["result"],
            FORMULAS["free_fall"]["state_outputs"], "ball",
        )], [params])
        scene = _infer_scene(timeline)
        self.assertLessEqual(scene["z_range"][0], 0)
        self.assertGreater(scene["z_range"][1], 20)

    @unittest.skipUnless(HAS_MPL, "matplotlib is unavailable")
    def test_constant_power_phase_generates_energy_plot(self):
        params = {"voltage": 12, "current": 3, "resistance": 4, "time": 10}
        output = calculate("electric_power", params)
        timeline = build_timeline([(
            "electric_power", output["result"],
            FORMULAS["electric_power"]["state_outputs"], "circuit",
        )], [params])
        plots = generate_all_plots(timeline)
        self.assertIn("E-t", plots)
        energy = plots["E-t"].axes[0].lines[0].get_ydata()
        self.assertEqual(0, energy[0])
        self.assertEqual(360, energy[-1])


if __name__ == "__main__":
    unittest.main()
