"""T5 模拟会话管理：把持续模拟安全地接入原理机主流程。"""

from __future__ import annotations

import copy
import hashlib
import json

from ir_model import ir_hash, migrate_ir, validate_ir
from simulation import SimulationEngine, build_simulation
from simulation_adapter import simulation_from_ir


SESSION_VERSION = "yuanli.simulation-session/v1"
BRANCH_GRAPH_VERSION = "yuanli.branch-graph/v1"


class SimulationSessionManager:
    """持有显式模拟会话及隔离分支；任何分支都不会自动提交世界状态。"""

    def __init__(self):
        self._branches: dict[str, SimulationEngine] = {}
        self._active_branch: str | None = None
        self._session_index = 0
        self._session_id: str | None = None
        self._source_ir_hash: str | None = None
        self._commits: list[dict] = []
        self._predictions: list[dict] = []
        self._causal_queries: list[dict] = []

    @property
    def active_engine(self) -> SimulationEngine | None:
        return self._branches.get(self._active_branch) if self._active_branch else None

    @property
    def has_session(self) -> bool:
        return self.active_engine is not None

    def prepare_from_ir(self, ir: dict, *, dt: float = 0.01,
                        duration: float | None = None,
                        formula_index: int = 0) -> SimulationEngine:
        canonical = migrate_ir(ir)
        validation = validate_ir(canonical)
        if not validation["valid"]:
            raise ValueError("IR 未通过验证: " + "; ".join(
                issue["message"] for issue in validation["issues"]
            ))
        engine = simulation_from_ir(
            canonical, formula_index=formula_index, dt=dt, duration=duration,
        )
        self._session_index += 1
        self._session_id = f"simulation_{self._session_index}"
        self._source_ir_hash = ir_hash(canonical)
        root_id = engine.branch.branch_id
        self._branches = {root_id: engine}
        self._active_branch = root_id
        self._commits = []
        self._predictions = []
        self._causal_queries = []
        return engine

    def prepare_engine(self, engine: SimulationEngine,
                       source_ir_hash: str | None = None) -> SimulationEngine:
        self._session_index += 1
        self._session_id = f"simulation_{self._session_index}"
        self._source_ir_hash = source_ir_hash
        root_id = engine.branch.branch_id
        self._branches = {root_id: engine}
        self._active_branch = root_id
        self._commits = []
        self._predictions = []
        self._causal_queries = []
        return engine

    def require_engine(self) -> SimulationEngine:
        engine = self.active_engine
        if engine is None:
            raise RuntimeError("当前没有模拟会话")
        return engine

    def step(self, dt: float | None = None) -> dict:
        return self.require_engine().step(dt)

    def run_for(self, duration: float):
        return self.require_engine().run_for(duration)

    def simulate_until(self, target_time: float, *, max_steps: int = 1_000_000) -> dict:
        return self.require_engine().simulate_until(target_time, max_steps=max_steps)

    def predict(self, query: dict, *, max_steps: int = 1_000_000) -> dict:
        result = self.require_engine().predict(query, max_steps=max_steps)
        self._predictions.append(copy.deepcopy(result))
        return result

    def causal_query(self, query: dict) -> dict:
        result = self.require_engine().causal_query(query)
        self._causal_queries.append(copy.deepcopy(result))
        return result

    def run_to_next_event(self, max_steps: int = 1_000_000) -> dict | None:
        engine = self.require_engine()
        initial_events = len(engine.event_log)
        steps = 0
        while engine.state.status == "running" and len(engine.event_log) == initial_events:
            if steps >= max_steps:
                raise RuntimeError("等待下一事件达到 max_steps")
            engine.step()
            steps += 1
        return copy.deepcopy(engine.event_log[-1]) if len(engine.event_log) > initial_events else None

    def run_until_complete(self, *, max_time: float = 1000.0,
                           max_steps: int = 1_000_000):
        return self.require_engine().run_until_complete(
            max_time=max_time, max_steps=max_steps,
        )

    def pause(self):
        self.require_engine().pause()

    def resume(self):
        self.require_engine().resume()

    def fork(self, branch_id: str) -> SimulationEngine:
        if branch_id in self._branches:
            raise ValueError(f"分支已存在: {branch_id}")
        branch = self.require_engine().fork(branch_id)
        self._branches[branch_id] = branch
        self._active_branch = branch_id
        return branch

    def select_branch(self, branch_id: str) -> SimulationEngine:
        if branch_id not in self._branches:
            raise ValueError(f"分支不存在: {branch_id}")
        self._active_branch = branch_id
        return self._branches[branch_id]

    def commit(self, state_machine) -> dict:
        engine = self.require_engine()
        before = state_machine.snapshot()
        engine.commit_to_state_machine(
            state_machine,
            source=f"持续模拟({self._session_id}/{self._active_branch})",
        )
        record = {
            "session_id": self._session_id,
            "branch_id": self._active_branch,
            "branch_contract_hash": engine.branch.contract_hash(),
            "explicit_commit": True,
            "simulation_time": engine.state.time,
            "state_before_hash": _stable_hash(before.get("objects", {})),
            "state_after_hash": _stable_hash(state_machine.get_all_objects()),
            "trace_hash": _stable_hash(engine.trace),
        }
        self._commits.append(record)
        return copy.deepcopy(record)

    def validate_branch_graph(self) -> dict:
        issues = []
        nodes = {}
        for branch_id, engine in sorted(self._branches.items()):
            contract = engine.branch
            nodes[branch_id] = contract.to_dict()
            if contract.branch_id != branch_id:
                issues.append(f"分支键 {branch_id} 与契约 ID {contract.branch_id} 不一致")
            parent_id = contract.parent_branch_id
            if parent_id is None:
                if branch_id != "root":
                    issues.append(f"非 root 分支 {branch_id} 缺少父分支")
                continue
            if parent_id not in self._branches:
                issues.append(f"分支 {branch_id} 的父分支 {parent_id} 不存在")
                continue
            parent = self._branches[parent_id]
            expected_ancestry = parent.branch.ancestry + [parent_id]
            if contract.ancestry != expected_ancestry:
                issues.append(f"分支 {branch_id} 的 ancestry 与父分支不一致")
            fork_length = contract.fork_trace_length
            if fork_length > len(engine.trace):
                issues.append(f"分支 {branch_id} 的 fork_trace_length 超出自身轨迹")
                continue
            if _stable_hash(engine.trace[:fork_length]) != contract.parent_trace_hash:
                issues.append(f"分支 {branch_id} 的父轨迹哈希不一致")
            fork_state = None
            if fork_length > 0:
                fork_state = engine.trace[fork_length - 1]["state_after"]
            elif engine.trace:
                fork_state = engine.trace[0]["state_before"]
            if fork_state is not None:
                if _stable_hash(fork_state) != contract.base_state_hash:
                    issues.append(f"分支 {branch_id} 的基态哈希不一致")
                if (fork_state["time"] != contract.fork_time
                        or fork_state["step_index"] != contract.fork_step_index):
                    issues.append(f"分支 {branch_id} 的分叉时刻或步号不一致")
        return {
            "version": BRANCH_GRAPH_VERSION,
            "valid": not issues,
            "nodes": nodes,
            "issues": issues,
        }

    def discard(self):
        self._branches = {}
        self._active_branch = None
        self._session_id = None
        self._source_ir_hash = None
        self._commits = []
        self._predictions = []
        self._causal_queries = []

    def status(self) -> dict:
        engine = self.active_engine
        return {
            "session_version": SESSION_VERSION,
            "session_id": self._session_id,
            "source_ir_hash": self._source_ir_hash,
            "active_branch": self._active_branch,
            "branches": sorted(self._branches),
            "branch_contract": (engine.branch.to_dict() if engine else None),
            "branch_graph": self.validate_branch_graph(),
            "state": engine.state.to_dict() if engine else None,
            "current_phase": engine.current_phase_id if engine else None,
            "active_processes": ([process.to_dict() for process in engine.active_processes]
                                 if engine else []),
            "event_queue": engine.event_queue.to_dict() if engine else None,
            "concurrent_update": (engine.concurrent_update.to_dict() if engine else None),
            "law_composition": (engine.law_composition.to_dict() if engine else None),
            "events": copy.deepcopy(engine.event_log) if engine else [],
            "predictions": copy.deepcopy(self._predictions),
            "causal_queries": copy.deepcopy(self._causal_queries),
            "commits": copy.deepcopy(self._commits),
        }

    def format_display(self) -> str:
        status = self.status()
        if status["state"] is None:
            return "【持续模拟】无活动会话"
        state = status["state"]
        lines = [
            f"【持续模拟】{status['session_id']} / {status['active_branch']}",
            f"状态: {state['status']}  时间: {state['time']} s  步数: {state['step_index']}",
            f"阶段: {status['current_phase']}  事件数: {len(status['events'])}",
        ]
        for object_id, attrs in state["objects"].items():
            summary = ", ".join(f"{name}={value}" for name, value in sorted(attrs.items()))
            lines.append(f"  {object_id}: {summary}")
        return "\n".join(lines)

    def export_session(self) -> dict:
        engine = self.require_engine()
        branch_graph = self.validate_branch_graph()
        if not branch_graph["valid"]:
            raise ValueError("分支图校验失败: " + "; ".join(branch_graph["issues"]))
        payload = {
            "session_version": SESSION_VERSION,
            "session_id": self._session_id,
            "source_ir_hash": self._source_ir_hash,
            "active_branch": self._active_branch,
            "branch_graph": branch_graph,
            "branch_records": {
                name: branch.export_record() for name, branch in sorted(self._branches.items())
            },
            "predictions": copy.deepcopy(self._predictions),
            "causal_queries": copy.deepcopy(self._causal_queries),
            "commits": copy.deepcopy(self._commits),
        }
        payload["session_hash"] = _stable_hash(payload)
        return payload


def convergence_report(program: dict, dts: list[float], *,
                       max_time: float = 1000.0) -> dict:
    """用同一程序在多个固定步长下运行，报告相对最细步长的终态误差。"""
    if not dts or any(not isinstance(dt, (int, float)) or dt <= 0 for dt in dts):
        raise ValueError("dts 必须是有限正数列表")
    runs = []
    for dt in sorted(set(float(value) for value in dts), reverse=True):
        raw = copy.deepcopy(program)
        raw["config"]["dt"] = dt
        engine = build_simulation(raw)
        engine.run_until_complete(max_time=max_time)
        runs.append({
            "dt": dt, "time": engine.state.time,
            "objects": copy.deepcopy(engine.state.objects),
            "events": copy.deepcopy(engine.event_log),
            "steps": len(engine.trace),
        })
    reference = min(runs, key=lambda item: item["dt"])
    for run in runs:
        errors = []
        for object_id, attrs in reference["objects"].items():
            for name, ref_value in attrs.items():
                value = run["objects"].get(object_id, {}).get(name)
                if isinstance(value, (int, float)) and isinstance(ref_value, (int, float)):
                    errors.append(abs(value - ref_value))
        run["max_state_error_vs_finest"] = max(errors, default=0.0)
        run["time_error_vs_finest"] = abs(run["time"] - reference["time"])
    return {
        "reference_dt": reference["dt"], "runs": runs,
        "deterministic_hash": _stable_hash(runs),
    }


def _stable_hash(value) -> str:
    text = json.dumps(value, ensure_ascii=False, sort_keys=True,
                      separators=(",", ":"), default=str)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()
