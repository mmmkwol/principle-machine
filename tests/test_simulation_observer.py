import unittest

from simulation import make_free_fall
from simulation_observer import (
    format_simulation_initial,
    format_simulation_operation,
    timeline_from_simulation_trace,
)


class SimulationCalculationViewTests(unittest.TestCase):
    def test_initial_view_explains_that_no_step_has_run(self):
        engine = make_free_fall(5, gravity=10, dt=0.1)
        text = format_simulation_initial(engine)
        self.assertIn("尚未推进", text)
        self.assertIn("rk4", text)
        self.assertIn("free_fall", text)
        self.assertIn("position_y=5", text)

    def test_operation_view_contains_law_delta_event_and_hash(self):
        engine = make_free_fall(5, gravity=10, dt=0.3)
        engine.run_until_complete()
        text = format_simulation_operation(
            "推进至完成", engine.trace, status={"state": engine.state.to_dict()}
        )
        self.assertIn("积分步数", text)
        self.assertIn("free_fall", text)
        self.assertIn("position_y: 5", text)
        self.assertIn("ground_contact", text)
        self.assertIn("事件前状态 [ball]", text)
        self.assertIn("velocity_y=-10", text)
        self.assertIn("事件后状态 [ball]", text)
        self.assertIn("velocity_y=0", text)
        self.assertIn("末步哈希", text)


class SimulationTimelineAdapterTests(unittest.TestCase):
    def test_trace_becomes_queryable_timeline_with_event(self):
        engine = make_free_fall(5, gravity=10, dt=0.3)
        engine.run_until_complete()
        timeline = timeline_from_simulation_trace(engine.trace)
        self.assertIsNotNone(timeline)
        self.assertAlmostEqual(1.0, timeline.total_time)
        self.assertEqual(1, timeline.n_events)
        endpoint = timeline.state_at(1.0, obj_name="ball")
        self.assertEqual(0.0, endpoint["position_y"])
        self.assertEqual(0.0, endpoint["velocity_y"])
        self.assertEqual(0.0, endpoint["velocity"])

    def test_empty_trace_has_no_visual_timeline(self):
        self.assertIsNone(timeline_from_simulation_trace([]))


if __name__ == "__main__":
    unittest.main()
