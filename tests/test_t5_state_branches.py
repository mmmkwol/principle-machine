import unittest

from simulation import (
    STATE_BRANCH_VERSION,
    StateBranchContract,
    make_uniform_acceleration,
    replay_record,
)
from simulation_session import BRANCH_GRAPH_VERSION, SimulationSessionManager
from state_machine import PhysicsStateMachine


class StateBranchContractTests(unittest.TestCase):
    def test_root_contract_is_versioned_and_explicit_only(self):
        engine = make_uniform_acceleration(acceleration=2, duration=1, dt=0.2)
        contract = engine.branch
        self.assertEqual(STATE_BRANCH_VERSION, contract.version)
        self.assertEqual("root", contract.branch_id)
        self.assertIsNone(contract.parent_branch_id)
        self.assertEqual("snapshot_copy", contract.isolation_mode)
        self.assertEqual("explicit_only", contract.commit_policy)
        self.assertEqual(64, len(contract.base_state_hash))

    def test_contract_rejects_self_parent_and_unknown_version(self):
        root = make_uniform_acceleration(acceleration=1, duration=1).branch.to_dict()
        root["version"] = "yuanli.state-branch/v9"
        with self.assertRaisesRegex(ValueError, "状态分支契约版本"):
            StateBranchContract.from_dict(root)
        root["version"] = STATE_BRANCH_VERSION
        root["parent_branch_id"] = "root"
        with self.assertRaisesRegex(ValueError, "自身作为父分支"):
            StateBranchContract.from_dict(root)

    def test_fork_captures_exact_parent_anchor_and_isolates_state(self):
        engine = make_uniform_acceleration(acceleration=2, duration=2, dt=0.2)
        engine.step()
        parent_state = engine.state.to_dict()
        child = engine.fork("what_if")
        contract = child.branch
        self.assertEqual("root", contract.parent_branch_id)
        self.assertEqual(["root"], contract.ancestry)
        self.assertEqual(engine.state.time, contract.fork_time)
        self.assertEqual(len(engine.trace), contract.fork_trace_length)
        self.assertEqual(engine.state.step_index, contract.fork_step_index)
        child.step()
        self.assertEqual(parent_state, engine.state.to_dict())
        self.assertNotEqual(parent_state, child.state.to_dict())

    def test_child_record_marks_branch_steps_and_replays_exactly(self):
        engine = make_uniform_acceleration(acceleration=2, duration=1, dt=0.2)
        engine.step()
        child = engine.fork("what_if")
        child.step()
        self.assertEqual("root", child.trace[0]["branch"]["branch_id"])
        self.assertEqual("what_if", child.trace[1]["branch"]["branch_id"])
        replay = replay_record(child.export_record())
        self.assertTrue(replay["success"], replay["errors"])
        self.assertEqual("what_if", replay["engine"].branch.branch_id)


class BranchGraphTests(unittest.TestCase):
    def test_nested_branch_graph_has_closed_ancestry(self):
        manager = SimulationSessionManager()
        manager.prepare_engine(make_uniform_acceleration(acceleration=1, duration=2, dt=0.2))
        manager.step()
        manager.fork("child")
        manager.step()
        manager.fork("grandchild")
        graph = manager.validate_branch_graph()
        self.assertTrue(graph["valid"], graph["issues"])
        self.assertEqual(BRANCH_GRAPH_VERSION, graph["version"])
        self.assertEqual(["root", "child"], graph["nodes"]["grandchild"]["ancestry"])

    def test_tampered_parent_anchor_blocks_session_export(self):
        manager = SimulationSessionManager()
        manager.prepare_engine(make_uniform_acceleration(acceleration=1, duration=1, dt=0.2))
        manager.step()
        child = manager.fork("child")
        child.branch.parent_trace_hash = "0" * 64
        graph = manager.validate_branch_graph()
        self.assertFalse(graph["valid"])
        with self.assertRaisesRegex(ValueError, "分支图校验失败"):
            manager.export_session()

    def test_export_contains_verified_branch_graph(self):
        manager = SimulationSessionManager()
        manager.prepare_engine(make_uniform_acceleration(acceleration=1, duration=1, dt=0.2))
        manager.step()
        manager.fork("child")
        exported = manager.export_session()
        self.assertTrue(exported["branch_graph"]["valid"])
        self.assertEqual({"root", "child"}, set(exported["branch_graph"]["nodes"]))

    def test_commit_audit_binds_explicit_branch_contract(self):
        manager = SimulationSessionManager()
        manager.prepare_engine(make_uniform_acceleration(acceleration=1, duration=1, dt=0.2))
        manager.fork("proposal")
        manager.step()
        record = manager.commit(PhysicsStateMachine())
        self.assertTrue(record["explicit_commit"])
        self.assertEqual("proposal", record["branch_id"])
        self.assertEqual(64, len(record["branch_contract_hash"]))


if __name__ == "__main__":
    unittest.main()
