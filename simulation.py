"""T5 持续状态模拟原型。

公式引擎回答一次性的“已知量 → 结果”；本模块回答“当前世界状态在规律作用下
如何持续演化”。所有步进、事件定位、分支和重放均为确定性程序，不调用 LLM。
"""

from __future__ import annotations

import copy
import hashlib
import json
import math
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable


SIMULATION_VERSION = "yuanli.simulation/v1"
RECORD_VERSION = "yuanli.simulation-record/v2"
LEGACY_RECORD_VERSION = "yuanli.simulation-record/v1"
SNAPSHOT_VERSION = "yuanli.state-snapshot/v1"
PROCESS_VERSION = "yuanli.active-process/v1"
EVENT_QUEUE_VERSION = "yuanli.event-queue/v1"
PHASE_BOUNDARY_VERSION = "yuanli.phase-boundary/v1"
CONCURRENT_UPDATE_VERSION = "yuanli.concurrent-update/v1"
LAW_COMPOSITION_VERSION = "yuanli.law-composition/v1"
STATE_BRANCH_VERSION = "yuanli.state-branch/v1"
PREDICTION_QUERY_VERSION = "yuanli.prediction-query/v1"
PREDICTION_RESULT_VERSION = "yuanli.prediction-result/v1"
CAUSAL_QUERY_VERSION = "yuanli.causal-query/v1"
CAUSAL_RESULT_VERSION = "yuanli.causal-result/v1"
_EPS = 1e-12


def _finite_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _canonical_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _hash(value: Any) -> str:
    return hashlib.sha256(_canonical_json(value).encode("utf-8")).hexdigest()


@dataclass
class SimulationConfig:
    dt: float = 0.01
    integrator: str = "rk4"
    event_tolerance: float = 1e-9
    max_event_iterations: int = 80
    rounding_digits: int = 12

    def __post_init__(self):
        if not _finite_number(self.dt) or self.dt <= 0:
            raise ValueError("dt 必须是有限正数")
        if self.integrator != "rk4":
            raise ValueError("T5 v1 只支持确定性 rk4 积分器")
        if not _finite_number(self.event_tolerance) or self.event_tolerance <= 0:
            raise ValueError("event_tolerance 必须是有限正数")
        if not isinstance(self.max_event_iterations, int) or self.max_event_iterations <= 0:
            raise ValueError("max_event_iterations 必须是正整数")
        if not isinstance(self.rounding_digits, int) or self.rounding_digits < 0:
            raise ValueError("rounding_digits 必须是非负整数")

    def to_dict(self) -> dict:
        return {
            "dt": self.dt, "integrator": self.integrator,
            "event_tolerance": self.event_tolerance,
            "max_event_iterations": self.max_event_iterations,
            "rounding_digits": self.rounding_digits,
        }

    @classmethod
    def from_dict(cls, raw: dict) -> "SimulationConfig":
        return cls(**(raw or {}))


@dataclass
class StateSnapshot:
    """某一模拟时刻的完整、版本化世界快照。"""

    time: float = 0.0
    objects: dict[str, dict[str, float]] = field(default_factory=dict)
    relations: list[dict[str, Any]] = field(default_factory=list)
    provenance: dict[str, dict[str, Any]] = field(default_factory=dict)
    status: str = "running"
    step_index: int = 0
    metadata: dict[str, Any] = field(default_factory=dict)
    version: str = SNAPSHOT_VERSION

    def __post_init__(self):
        if not _finite_number(self.time) or self.time < 0:
            raise ValueError("模拟时间必须是有限非负数")
        if self.status not in {"running", "paused", "completed"}:
            raise ValueError(f"未知模拟状态: {self.status}")
        if self.version != SNAPSHOT_VERSION:
            raise ValueError(f"需要状态快照版本 {SNAPSHOT_VERSION}")
        if not isinstance(self.step_index, int) or self.step_index < 0:
            raise ValueError("step_index 必须是非负整数")
        if not isinstance(self.objects, dict):
            raise TypeError("objects 必须是 object")
        for object_id, attrs in self.objects.items():
            if not isinstance(object_id, str) or not isinstance(attrs, dict):
                raise TypeError("对象名必须是字符串，对象属性必须是 object")
            for name, value in attrs.items():
                if not isinstance(name, str) or not _finite_number(value):
                    raise ValueError(f"{object_id}.{name} 必须是有限数值")
        if not isinstance(self.relations, list) or any(not isinstance(item, dict) for item in self.relations):
            raise TypeError("relations 必须是 object 数组")
        if not isinstance(self.provenance, dict) or any(
            not isinstance(path, str) or not isinstance(source, dict)
            for path, source in self.provenance.items()
        ):
            raise TypeError("provenance 必须是属性路径到来源对象的映射")
        if not isinstance(self.metadata, dict):
            raise TypeError("metadata 必须是 object")

    def clone(self) -> "StateSnapshot":
        return StateSnapshot.from_dict(self.to_dict())

    def get(self, object_id: str, field_name: str, default=None):
        return self.objects.get(object_id, {}).get(field_name, default)

    def set(self, object_id: str, field_name: str, value: float):
        if not _finite_number(value):
            raise ValueError(f"{object_id}.{field_name} 必须是有限数值")
        self.objects.setdefault(object_id, {})[field_name] = value

    def to_dict(self) -> dict:
        return {
            "version": self.version,
            "time": self.time, "objects": copy.deepcopy(self.objects),
            "relations": copy.deepcopy(self.relations),
            "provenance": copy.deepcopy(self.provenance),
            "status": self.status, "step_index": self.step_index,
            "metadata": copy.deepcopy(self.metadata),
        }

    @classmethod
    def from_dict(cls, raw: dict) -> "StateSnapshot":
        # T5 前的 SimulationState 没有版本、关系和来源；只做明确的向前迁移。
        version = raw.get("version", SNAPSHOT_VERSION)
        return cls(
            time=raw.get("time", 0.0), objects=copy.deepcopy(raw.get("objects", {})),
            relations=copy.deepcopy(raw.get("relations", [])),
            provenance=copy.deepcopy(raw.get("provenance", {})),
            status=raw.get("status", "running"), step_index=raw.get("step_index", 0),
            metadata=copy.deepcopy(raw.get("metadata", {})),
            version=version,
        )


# 兼容现有调用方；正式语义从 T5.1 起是 StateSnapshot。
SimulationState = StateSnapshot


@dataclass
class ActiveProcess:
    """当前持续生效的规律实例；不包含不可序列化执行函数。"""

    process_id: str
    law_id: str
    object_ids: list[str]
    start_time: float
    parameters: dict[str, Any] = field(default_factory=dict)
    termination_condition: dict[str, Any] = field(default_factory=dict)
    law_reference: dict[str, Any] = field(default_factory=dict)
    phase_id: str = "default"
    status: str = "active"
    end_time: float | None = None
    termination_event: str | None = None
    version: str = PROCESS_VERSION

    def __post_init__(self):
        if self.version != PROCESS_VERSION:
            raise ValueError(f"需要活动过程版本 {PROCESS_VERSION}")
        if not self.process_id or not self.law_id:
            raise ValueError("process_id/law_id 不能为空")
        if not self.object_ids or any(not isinstance(item, str) or not item for item in self.object_ids):
            raise ValueError("object_ids 必须包含至少一个对象")
        if not _finite_number(self.start_time) or self.start_time < 0:
            raise ValueError("过程起点必须是有限非负数")
        if self.status not in {"active", "completed", "paused"}:
            raise ValueError(f"未知过程状态: {self.status}")

    def to_dict(self) -> dict:
        return copy.deepcopy(self.__dict__)


@dataclass(frozen=True)
class EventQueueEntry:
    event_id: str
    object_id: str
    phase_id: str
    priority: int
    trigger_time: float | None
    boundary_contract: dict[str, Any] | None = None

    def sort_key(self) -> tuple:
        known_time = self.trigger_time is not None
        return (0 if known_time else 1,
                self.trigger_time if known_time else math.inf,
                self.priority, self.event_id, self.object_id)

    def to_dict(self) -> dict:
        return {
            "event_id": self.event_id, "object_id": self.object_id,
            "phase_id": self.phase_id, "priority": self.priority,
            "trigger_time": self.trigger_time,
            "boundary_contract": copy.deepcopy(self.boundary_contract),
        }


class DeterministicEventQueue:
    """统一管理定时事件和条件事件，并给出稳定、可审计的次序。"""

    def __init__(self):
        self._items: list[tuple[EventQueueEntry, EventRule]] = []

    def replace(self, events: list["EventRule"], phase_id: str) -> None:
        self._items = sorted((
            (EventQueueEntry(event.event_id, event.object_id, phase_id,
                             event.priority, event.trigger_time,
                             (event.boundary_contract.to_dict()
                              if event.boundary_contract else None)), event)
            for event in events
        ), key=lambda item: item[0].sort_key())

    def rules(self) -> list["EventRule"]:
        return [rule for _, rule in self._items]

    def discard(self, event: "EventRule") -> None:
        self._items = [item for item in self._items if item[1] is not event]

    def next_trigger_time(self, now: float) -> float | None:
        times = [entry.trigger_time for entry, _ in self._items
                 if entry.trigger_time is not None and entry.trigger_time > now + _EPS]
        return min(times) if times else None

    def to_dict(self) -> dict:
        return {
            "version": EVENT_QUEUE_VERSION,
            "entries": [entry.to_dict() for entry, _ in self._items],
        }


class DerivativeLaw:
    """连续规律：返回目标对象各状态量的一阶导数。"""

    def __init__(self, law_id: str, object_id: str,
                 derivative: Callable[[SimulationState], dict[str, float]],
                 description: str = "", definition_reference: dict | None = None):
        self.law_id = law_id
        self.object_id = object_id
        self._derivative = derivative
        self.description = description
        self.definition_reference = copy.deepcopy(definition_reference or {})

    def evaluate(self, state: SimulationState) -> dict[str, float]:
        result = self._derivative(state)
        if not isinstance(result, dict):
            raise TypeError(f"规律 {self.law_id} 必须返回 object")
        for name, value in result.items():
            if not _finite_number(value):
                raise ValueError(f"规律 {self.law_id} 产生非法导数 {name}={value}")
        return result


class ConstraintLaw:
    """约束规律：在步进或事件后投影到合法状态域。"""

    def __init__(self, constraint_id: str,
                 apply: Callable[[SimulationState], None], description: str = ""):
        self.constraint_id = constraint_id
        self._apply = apply
        self.description = description

    def apply(self, state: SimulationState):
        self._apply(state)


@dataclass
class PhaseBoundaryContract:
    """同一事件时刻的阶段边界：哪些量必须连续，哪些量允许离散跳变。"""

    continuous_fields: list[str] = field(default_factory=list)
    allowed_discontinuities: list[str] = field(default_factory=list)
    tolerance: float = 1e-9
    version: str = PHASE_BOUNDARY_VERSION

    def __post_init__(self):
        if self.version != PHASE_BOUNDARY_VERSION:
            raise ValueError(f"需要阶段边界契约版本 {PHASE_BOUNDARY_VERSION}")
        if not _finite_number(self.tolerance) or self.tolerance < 0:
            raise ValueError("阶段边界 tolerance 必须是有限非负数")
        for name, paths in {
            "continuous_fields": self.continuous_fields,
            "allowed_discontinuities": self.allowed_discontinuities,
        }.items():
            if not isinstance(paths, list) or any(not self._valid_path(path) for path in paths):
                raise ValueError(f"{name} 必须是 objects.<object_id>.<field> 路径数组")
            if len(paths) != len(set(paths)):
                raise ValueError(f"{name} 不能包含重复路径")
        overlap = set(self.continuous_fields) & set(self.allowed_discontinuities)
        if overlap:
            raise ValueError(f"连续量不能同时声明为允许突变量: {sorted(overlap)}")

    @staticmethod
    def _valid_path(path: Any) -> bool:
        if not isinstance(path, str):
            return False
        parts = path.split(".")
        return len(parts) == 3 and parts[0] == "objects" and all(parts[1:])

    @staticmethod
    def _value(state: SimulationState, path: str) -> tuple[bool, float | None]:
        _, object_id, field_name = path.split(".")
        attrs = state.objects.get(object_id)
        if attrs is None or field_name not in attrs:
            return False, None
        return True, attrs[field_name]

    @staticmethod
    def _all_paths(before: SimulationState, after: SimulationState) -> list[str]:
        paths = set()
        for state in (before, after):
            for object_id, attrs in state.objects.items():
                paths.update(f"objects.{object_id}.{field_name}" for field_name in attrs)
        return sorted(paths)

    def validate(self, before: SimulationState, after: SimulationState) -> dict:
        continuous = set(self.continuous_fields)
        allowed = set(self.allowed_discontinuities)
        issues = []
        observed = []
        for path in self._all_paths(before, after):
            before_exists, old = self._value(before, path)
            after_exists, new = self._value(after, path)
            changed = (
                before_exists != after_exists
                or (before_exists and after_exists and abs(new - old) > self.tolerance)
            )
            if not changed:
                continue
            delta = new - old if before_exists and after_exists else None
            observed.append({"path": path, "before": old, "after": new, "delta": delta})
            if path in continuous:
                issues.append({
                    "code": "continuous_field_changed", "path": path,
                    "message": f"连续量 {path} 在阶段边界发生变化",
                })
            elif path not in allowed:
                issues.append({
                    "code": "undeclared_discontinuity", "path": path,
                    "message": f"状态量 {path} 的突变未被契约允许",
                })
        for path in self.continuous_fields:
            before_exists, _ = self._value(before, path)
            after_exists, _ = self._value(after, path)
            if not before_exists or not after_exists:
                issues.append({
                    "code": "continuous_field_missing", "path": path,
                    "message": f"连续量 {path} 在阶段边界一侧不存在",
                })
        return {
            "contract": self.to_dict(),
            "valid": not issues,
            "observed_discontinuities": observed,
            "issues": issues,
        }

    def to_dict(self) -> dict:
        return {
            "version": self.version,
            "continuous_fields": list(self.continuous_fields),
            "allowed_discontinuities": list(self.allowed_discontinuities),
            "tolerance": self.tolerance,
        }

    @classmethod
    def from_dict(cls, raw: dict) -> "PhaseBoundaryContract":
        if not isinstance(raw, dict):
            raise TypeError("阶段边界契约必须是 object")
        return cls(
            continuous_fields=copy.deepcopy(raw.get("continuous_fields", [])),
            allowed_discontinuities=copy.deepcopy(raw.get("allowed_discontinuities", [])),
            tolerance=raw.get("tolerance", 1e-9),
            version=raw.get("version", PHASE_BOUNDARY_VERSION),
        )


class EventRule:
    """事件规律：condition 穿过零点时触发离散状态跃迁。"""

    def __init__(self, event_id: str, object_id: str,
                 condition: Callable[[SimulationState], float],
                 transition: Callable[[SimulationState], None],
                 *, direction: int = 0, terminal: bool = False,
                 priority: int = 100, description: str = "",
                 trigger_time: float | None = None,
                 next_phase: str | None = None,
                 boundary_contract: PhaseBoundaryContract | dict | None = None):
        if direction not in {-1, 0, 1}:
            raise ValueError("事件 direction 只能是 -1、0、1")
        self.event_id = event_id
        self.object_id = object_id
        self._condition = condition
        self._transition = transition
        self.direction = direction
        self.terminal = terminal
        self.priority = priority
        self.description = description
        self.trigger_time = trigger_time
        self.next_phase = next_phase
        if isinstance(boundary_contract, dict):
            boundary_contract = PhaseBoundaryContract.from_dict(boundary_contract)
        if boundary_contract is not None and not isinstance(boundary_contract, PhaseBoundaryContract):
            raise TypeError("boundary_contract 必须是 PhaseBoundaryContract")
        if next_phase is not None and boundary_contract is None:
            raise ValueError(f"阶段切换事件 {event_id} 必须声明 boundary_contract")
        self.boundary_contract = boundary_contract

    def value(self, state: SimulationState) -> float:
        value = self._condition(state)
        if not _finite_number(value):
            raise ValueError(f"事件 {self.event_id} 条件值非法: {value}")
        return float(value)

    def transition(self, state: SimulationState):
        self._transition(state)


@dataclass
class SimulationPhase:
    """一组同时生效的连续规律、事件和约束。事件可切换到下一阶段。"""
    phase_id: str
    laws: list[DerivativeLaw]
    events: list[EventRule] = field(default_factory=list)
    constraints: list[ConstraintLaw] = field(default_factory=list)
    description: str = ""


@dataclass
class ConcurrentUpdateContract:
    """多个对象共享全局时钟，并从同一 RK4 子阶段快照原子更新。"""

    object_ids: list[str]
    clock: str = "global"
    read_mode: str = "stage_snapshot"
    commit_mode: str = "atomic"
    version: str = CONCURRENT_UPDATE_VERSION

    def __post_init__(self):
        if self.version != CONCURRENT_UPDATE_VERSION:
            raise ValueError(f"需要并发更新契约版本 {CONCURRENT_UPDATE_VERSION}")
        if not isinstance(self.object_ids, list) or not self.object_ids:
            raise ValueError("并发更新 object_ids 必须包含至少一个对象")
        if any(not isinstance(item, str) or not item for item in self.object_ids):
            raise ValueError("并发更新对象 ID 必须是非空字符串")
        if len(self.object_ids) != len(set(self.object_ids)):
            raise ValueError("并发更新 object_ids 不能重复")
        self.object_ids = sorted(self.object_ids)
        if self.clock != "global":
            raise ValueError("T5.6 只支持 global 全局时钟")
        if self.read_mode != "stage_snapshot":
            raise ValueError("T5.6 只支持 stage_snapshot 读取模式")
        if self.commit_mode != "atomic":
            raise ValueError("T5.6 只支持 atomic 提交模式")

    def validate_objects(self, objects: dict[str, dict[str, float]]) -> None:
        actual = sorted(objects)
        if actual != self.object_ids:
            raise ValueError(
                f"并发更新对象集合不匹配: contract={self.object_ids}, state={actual}"
            )

    def to_dict(self) -> dict:
        return {
            "version": self.version,
            "object_ids": list(self.object_ids),
            "clock": self.clock,
            "read_mode": self.read_mode,
            "commit_mode": self.commit_mode,
        }

    @classmethod
    def from_dict(cls, raw: dict) -> "ConcurrentUpdateContract":
        if not isinstance(raw, dict):
            raise TypeError("并发更新契约必须是 object")
        return cls(
            object_ids=copy.deepcopy(raw.get("object_ids", [])),
            clock=raw.get("clock", "global"),
            read_mode=raw.get("read_mode", "stage_snapshot"),
            commit_mode=raw.get("commit_mode", "atomic"),
            version=raw.get("version", CONCURRENT_UPDATE_VERSION),
        )


@dataclass
class LawCompositionContract:
    """显式治理同一状态量的多规律导数合成与约束覆盖。"""

    derivative_combiners: dict[str, str] = field(default_factory=dict)
    constraint_order: list[str] = field(default_factory=list)
    constraint_overrides: dict[str, list[str]] = field(default_factory=dict)
    version: str = LAW_COMPOSITION_VERSION

    def __post_init__(self):
        if self.version != LAW_COMPOSITION_VERSION:
            raise ValueError(f"需要规律合成契约版本 {LAW_COMPOSITION_VERSION}")
        if not isinstance(self.derivative_combiners, dict):
            raise TypeError("derivative_combiners 必须是 object")
        for path, combiner in self.derivative_combiners.items():
            if not self._valid_path(path) or combiner != "sum":
                raise ValueError("导数组合只支持 objects.<id>.<field> 路径上的 sum")
        if not isinstance(self.constraint_order, list) or any(
            not isinstance(item, str) or not item for item in self.constraint_order
        ):
            raise ValueError("constraint_order 必须是非空字符串数组")
        if len(self.constraint_order) != len(set(self.constraint_order)):
            raise ValueError("constraint_order 不能包含重复约束")
        if not isinstance(self.constraint_overrides, dict):
            raise TypeError("constraint_overrides 必须是 object")
        order_index = {constraint_id: index for index, constraint_id in enumerate(self.constraint_order)}
        for path, chain in self.constraint_overrides.items():
            if not self._valid_path(path) or not isinstance(chain, list) or len(chain) < 2:
                raise ValueError("约束覆盖链必须包含路径和至少两个约束 ID")
            if len(chain) != len(set(chain)) or any(item not in order_index for item in chain):
                raise ValueError(f"约束覆盖链 {path} 必须引用 constraint_order 中的不同约束")
            if chain != sorted(chain, key=order_index.get):
                raise ValueError(f"约束覆盖链 {path} 必须遵循 constraint_order")

    @staticmethod
    def _valid_path(path: Any) -> bool:
        return PhaseBoundaryContract._valid_path(path)

    def ordered_constraints(self, constraints: list[ConstraintLaw]) -> list[ConstraintLaw]:
        active_ids = [constraint.constraint_id for constraint in constraints]
        if len(active_ids) != len(set(active_ids)):
            raise ValueError("同一阶段不能包含重复 constraint_id")
        order_index = {constraint_id: index for index, constraint_id in enumerate(self.constraint_order)}
        missing = sorted(set(active_ids) - set(order_index))
        if missing:
            raise ValueError(f"约束未在 constraint_order 声明: {missing}")
        return sorted(constraints, key=lambda item: order_index[item.constraint_id])

    def to_dict(self) -> dict:
        return {
            "version": self.version,
            "derivative_combiners": copy.deepcopy(self.derivative_combiners),
            "constraint_order": list(self.constraint_order),
            "constraint_overrides": copy.deepcopy(self.constraint_overrides),
        }

    @classmethod
    def from_dict(cls, raw: dict) -> "LawCompositionContract":
        if not isinstance(raw, dict):
            raise TypeError("规律合成契约必须是 object")
        return cls(
            derivative_combiners=copy.deepcopy(raw.get("derivative_combiners", {})),
            constraint_order=copy.deepcopy(raw.get("constraint_order", [])),
            constraint_overrides=copy.deepcopy(raw.get("constraint_overrides", {})),
            version=raw.get("version", LAW_COMPOSITION_VERSION),
        )


@dataclass
class StateBranchContract:
    """状态分支的不可含糊谱系、分叉锚点、隔离和提交策略。"""

    branch_id: str
    parent_branch_id: str | None
    fork_time: float
    fork_step_index: int
    fork_trace_length: int
    parent_trace_hash: str | None
    base_state_hash: str
    ancestry: list[str] = field(default_factory=list)
    isolation_mode: str = "snapshot_copy"
    commit_policy: str = "explicit_only"
    version: str = STATE_BRANCH_VERSION

    def __post_init__(self):
        if self.version != STATE_BRANCH_VERSION:
            raise ValueError(f"需要状态分支契约版本 {STATE_BRANCH_VERSION}")
        if not isinstance(self.branch_id, str) or not self.branch_id:
            raise ValueError("branch_id 必须是非空字符串")
        if self.parent_branch_id is not None and (
            not isinstance(self.parent_branch_id, str) or not self.parent_branch_id
        ):
            raise ValueError("parent_branch_id 必须是 null 或非空字符串")
        if self.parent_branch_id == self.branch_id:
            raise ValueError("分支不能以自身作为父分支")
        if not _finite_number(self.fork_time) or self.fork_time < 0:
            raise ValueError("fork_time 必须是有限非负数")
        for name, value in {
            "fork_step_index": self.fork_step_index,
            "fork_trace_length": self.fork_trace_length,
        }.items():
            if not isinstance(value, int) or isinstance(value, bool) or value < 0:
                raise ValueError(f"{name} 必须是非负整数")
        if self.fork_step_index != self.fork_trace_length:
            raise ValueError("T5.8 要求 fork_step_index 与 fork_trace_length 一致")
        if not self._valid_hash(self.base_state_hash):
            raise ValueError("base_state_hash 必须是 SHA-256")
        if self.parent_branch_id is None:
            if self.parent_trace_hash is not None or self.ancestry:
                raise ValueError("根分支不能声明父轨迹或祖先")
        else:
            if not self._valid_hash(self.parent_trace_hash):
                raise ValueError("子分支 parent_trace_hash 必须是 SHA-256")
            if not self.ancestry or self.ancestry[-1] != self.parent_branch_id:
                raise ValueError("子分支 ancestry 必须以父分支结尾")
        if len(self.ancestry) != len(set(self.ancestry)) or self.branch_id in self.ancestry:
            raise ValueError("分支 ancestry 不能重复或包含自身")
        if self.isolation_mode != "snapshot_copy":
            raise ValueError("T5.8 只支持 snapshot_copy 隔离")
        if self.commit_policy != "explicit_only":
            raise ValueError("T5.8 只支持 explicit_only 提交")

    @staticmethod
    def _valid_hash(value: Any) -> bool:
        return (
            isinstance(value, str) and len(value) == 64
            and all(char in "0123456789abcdef" for char in value)
        )

    @classmethod
    def root(cls, base_state_hash: str) -> "StateBranchContract":
        return cls(
            branch_id="root", parent_branch_id=None,
            fork_time=0.0, fork_step_index=0, fork_trace_length=0,
            parent_trace_hash=None, base_state_hash=base_state_hash,
        )

    def to_dict(self) -> dict:
        return copy.deepcopy(self.__dict__)

    def contract_hash(self) -> str:
        return _hash(self.to_dict())

    def __getitem__(self, key: str):
        """兼容 T5.8 前把 engine.branch 当作 dict 读取的调用方。"""
        return self.to_dict()[key]

    @classmethod
    def from_dict(cls, raw: dict) -> "StateBranchContract":
        if not isinstance(raw, dict):
            raise TypeError("状态分支契约必须是 object")
        return cls(**copy.deepcopy(raw))


@dataclass
class PredictionQuery:
    """不修改源分支的统一绝对时间预测查询。"""

    query_id: str
    kind: str
    target_time: float
    object_ids: list[str] = field(default_factory=list)
    fields: dict[str, list[str]] = field(default_factory=dict)
    include_trace: bool = False
    version: str = PREDICTION_QUERY_VERSION

    def __post_init__(self):
        if self.version != PREDICTION_QUERY_VERSION:
            raise ValueError(f"需要预测查询版本 {PREDICTION_QUERY_VERSION}")
        if not isinstance(self.query_id, str) or not self.query_id:
            raise ValueError("query_id 必须是非空字符串")
        if self.kind not in {"state_at", "events_until", "next_event"}:
            raise ValueError(f"未知预测查询类型: {self.kind}")
        if not _finite_number(self.target_time) or self.target_time < 0:
            raise ValueError("target_time 必须是有限非负数")
        if not isinstance(self.object_ids, list) or any(
            not isinstance(item, str) or not item for item in self.object_ids
        ):
            raise ValueError("object_ids 必须是非空字符串数组")
        if len(self.object_ids) != len(set(self.object_ids)):
            raise ValueError("object_ids 不能重复")
        self.object_ids = sorted(self.object_ids)
        if not isinstance(self.fields, dict):
            raise TypeError("fields 必须是对象 ID 到字段数组的映射")
        for object_id, names in self.fields.items():
            if (not isinstance(object_id, str) or not object_id
                    or not isinstance(names, list)
                    or any(not isinstance(name, str) or not name for name in names)
                    or len(names) != len(set(names))):
                raise ValueError("fields 必须包含唯一的非空对象/字段名")
            self.fields[object_id] = sorted(names)
        if self.object_ids and not set(self.fields).issubset(self.object_ids):
            raise ValueError("fields 的对象必须包含在 object_ids 中")
        if not isinstance(self.include_trace, bool):
            raise TypeError("include_trace 必须是 boolean")

    def to_dict(self) -> dict:
        return copy.deepcopy(self.__dict__)

    @classmethod
    def from_dict(cls, raw: dict) -> "PredictionQuery":
        if not isinstance(raw, dict):
            raise TypeError("预测查询必须是 object")
        return cls(**copy.deepcopy(raw))


@dataclass
class CausalQuery:
    """从白箱运行记录查询状态、事件或过程的确定性因果证据。"""

    query_id: str
    kind: str
    step_index: int | None = None
    object_id: str | None = None
    field_name: str | None = None
    event_id: str | None = None
    occurrence: int = 0
    process_id: str | None = None
    version: str = CAUSAL_QUERY_VERSION

    def __post_init__(self):
        if self.version != CAUSAL_QUERY_VERSION:
            raise ValueError(f"需要因果查询版本 {CAUSAL_QUERY_VERSION}")
        if not isinstance(self.query_id, str) or not self.query_id:
            raise ValueError("query_id 必须是非空字符串")
        if self.kind not in {"state_change", "event", "process"}:
            raise ValueError(f"未知因果查询类型: {self.kind}")
        if not isinstance(self.occurrence, int) or isinstance(self.occurrence, bool) or self.occurrence < 0:
            raise ValueError("occurrence 必须是非负整数")
        if self.kind == "state_change":
            if (not isinstance(self.step_index, int) or isinstance(self.step_index, bool)
                    or self.step_index <= 0):
                raise ValueError("state_change 查询需要正整数 step_index")
            if not self.object_id or not self.field_name:
                raise ValueError("state_change 查询需要 object_id/field_name")
            if self.event_id is not None or self.process_id is not None:
                raise ValueError("state_change 查询不能混用事件或过程选择器")
        elif self.kind == "event":
            if not self.event_id:
                raise ValueError("event 查询需要 event_id")
            if any(value is not None for value in (
                self.step_index, self.object_id, self.field_name, self.process_id,
            )):
                raise ValueError("event 查询不能混用状态或过程选择器")
        else:
            if not self.process_id:
                raise ValueError("process 查询需要 process_id")
            if any(value is not None for value in (
                self.step_index, self.object_id, self.field_name, self.event_id,
            )):
                raise ValueError("process 查询不能混用状态或事件选择器")

    def to_dict(self) -> dict:
        return copy.deepcopy(self.__dict__)

    @classmethod
    def from_dict(cls, raw: dict) -> "CausalQuery":
        if not isinstance(raw, dict):
            raise TypeError("因果查询必须是 object")
        return cls(**copy.deepcopy(raw))


@dataclass
class SimulationProgram:
    scenario: str
    object_id: str
    parameters: dict[str, Any]
    initial_state: dict[str, dict[str, float]]
    concurrent_update: ConcurrentUpdateContract | None = None
    law_composition: LawCompositionContract | None = None
    initial_relations: list[dict[str, Any]] = field(default_factory=list)
    initial_provenance: dict[str, dict[str, Any]] = field(default_factory=dict)
    config: SimulationConfig = field(default_factory=SimulationConfig)
    metadata: dict[str, Any] = field(default_factory=dict)
    version: str = SIMULATION_VERSION

    def to_dict(self) -> dict:
        return {
            "version": self.version, "scenario": self.scenario,
            "object_id": self.object_id, "parameters": copy.deepcopy(self.parameters),
            "initial_state": copy.deepcopy(self.initial_state),
            "concurrent_update": (self.concurrent_update.to_dict()
                                  if self.concurrent_update else None),
            "law_composition": (self.law_composition.to_dict()
                                if self.law_composition else None),
            "initial_relations": copy.deepcopy(self.initial_relations),
            "initial_provenance": copy.deepcopy(self.initial_provenance),
            "config": self.config.to_dict(),
            "metadata": copy.deepcopy(self.metadata),
        }

    @classmethod
    def from_dict(cls, raw: dict) -> "SimulationProgram":
        if raw.get("version") != SIMULATION_VERSION:
            raise ValueError(f"需要模拟程序版本 {SIMULATION_VERSION}")
        return cls(
            scenario=raw["scenario"], object_id=raw["object_id"],
            parameters=copy.deepcopy(raw.get("parameters", {})),
            initial_state=copy.deepcopy(raw.get("initial_state", {})),
            concurrent_update=(ConcurrentUpdateContract.from_dict(raw["concurrent_update"])
                               if raw.get("concurrent_update") else None),
            law_composition=(LawCompositionContract.from_dict(raw["law_composition"])
                             if raw.get("law_composition") else None),
            initial_relations=copy.deepcopy(raw.get("initial_relations", [])),
            initial_provenance=copy.deepcopy(raw.get("initial_provenance", {})),
            config=SimulationConfig.from_dict(raw.get("config", {})),
            metadata=copy.deepcopy(raw.get("metadata", {})),
        )


class SimulationEngine:
    """固定时间步、事件精确定位、可暂停/分支/重放的模拟器。"""

    def __init__(self, program: SimulationProgram, laws: list[DerivativeLaw],
                 events: list[EventRule] | None = None,
                 constraints: list[ConstraintLaw] | None = None,
                 phases: list[SimulationPhase] | None = None,
                 initial_phase: str | None = None):
        self.program = copy.deepcopy(program)
        self.config = copy.deepcopy(program.config)
        self.state = StateSnapshot(
            objects=copy.deepcopy(program.initial_state),
            relations=copy.deepcopy(program.initial_relations),
            provenance=copy.deepcopy(program.initial_provenance),
        )
        self._seed_initial_provenance()
        self.concurrent_update = copy.deepcopy(program.concurrent_update) or ConcurrentUpdateContract(
            object_ids=sorted(self.state.objects),
        )
        self.concurrent_update.validate_objects(self.state.objects)
        self.program.concurrent_update = copy.deepcopy(self.concurrent_update)
        self.phases = {phase.phase_id: phase for phase in (phases or [])}
        self.current_phase_id = "default"
        self.laws = sorted(list(laws), key=lambda item: (item.law_id, item.object_id))
        self.events = sorted(list(events or []), key=lambda event: (event.priority, event.event_id))
        self.constraints = list(constraints or [])
        all_constraint_ids = sorted({
            constraint.constraint_id
            for constraint in self.constraints
        } | {
            constraint.constraint_id
            for phase in self.phases.values()
            for constraint in phase.constraints
        })
        self.law_composition = copy.deepcopy(program.law_composition) or LawCompositionContract(
            constraint_order=all_constraint_ids,
        )
        self.program.law_composition = copy.deepcopy(self.law_composition)
        self.constraints = self.law_composition.ordered_constraints(self.constraints)
        self.event_queue = DeterministicEventQueue()
        self.active_processes: list[ActiveProcess] = []
        self.process_log: list[dict] = []
        self.trace: list[dict] = []
        self.event_log: list[dict] = []
        self._validate_law_targets(self.laws)
        for phase in self.phases.values():
            self._validate_law_targets(phase.laws)
            self.law_composition.ordered_constraints(phase.constraints)
        if self.phases:
            self.activate_phase(initial_phase or next(iter(self.phases)))
        else:
            self._refresh_runtime_descriptors()
        self._apply_constraints(self.state)
        self.concurrent_update.validate_objects(self.state.objects)
        self._round_state(self.state)
        self.branch = StateBranchContract.root(_hash(self.state.to_dict()))

    def _seed_initial_provenance(self) -> None:
        for object_id, attrs in self.state.objects.items():
            for name in attrs:
                path = f"objects.{object_id}.{name}"
                self.state.provenance.setdefault(path, {
                    "source": "simulation_program.initial_state",
                    "producer": "program",
                    "step_index": 0,
                })

    def _validate_law_targets(self, laws: list[DerivativeLaw]) -> None:
        declared = set(self.concurrent_update.object_ids)
        identities = [(law.law_id, law.object_id) for law in laws]
        if len(identities) != len(set(identities)):
            raise ValueError("同一阶段不能包含重复的 law_id/object_id")
        for law in laws:
            if law.object_id not in declared:
                raise ValueError(
                    f"规律 {law.law_id} 的对象 {law.object_id} 不在并发更新契约中"
                )

    def _refresh_runtime_descriptors(self) -> None:
        self.event_queue.replace(self.events, self.current_phase_id)
        event_ids = [entry["event_id"] for entry in self.event_queue.to_dict()["entries"]]
        self.active_processes = [
            ActiveProcess(
                process_id=f"{self.current_phase_id}:{index}:{law.law_id}:{law.object_id}",
                law_id=law.law_id,
                object_ids=[law.object_id],
                start_time=self.state.time,
                parameters=copy.deepcopy(self.program.parameters),
                termination_condition={"mode": "first_matching_event", "event_ids": event_ids},
                law_reference=copy.deepcopy(law.definition_reference),
                phase_id=self.current_phase_id,
            )
            for index, law in enumerate(self.laws)
        ]

    def _complete_active_processes(self, event_id: str, event_time: float) -> None:
        for process in self.active_processes:
            process.status = "completed"
            process.end_time = event_time
            process.termination_event = event_id
            self.process_log.append(process.to_dict())
        self.active_processes = []

    def activate_phase(self, phase_id: str):
        if phase_id not in self.phases:
            raise ValueError(f"未知模拟阶段: {phase_id}")
        phase = self.phases[phase_id]
        self.current_phase_id = phase_id
        self.laws = sorted(list(phase.laws), key=lambda item: (item.law_id, item.object_id))
        self.events = sorted(list(phase.events), key=lambda event: (event.priority, event.event_id))
        self.constraints = self.law_composition.ordered_constraints(list(phase.constraints))
        self._validate_law_targets(self.laws)
        self.state.metadata["simulation_phase"] = phase_id
        self._refresh_runtime_descriptors()

    def _law_values(self, state: SimulationState) -> tuple[
        dict[str, dict[str, float]], list[dict], list[dict]
    ]:
        combined: dict[str, dict[str, float]] = {}
        evaluations = []
        contributions: dict[str, list[dict]] = {}
        for law in sorted(self.laws, key=lambda item: (item.law_id, item.object_id)):
            # 每条规律获得同一子阶段状态的独立副本，杜绝求值顺序造成跨对象泄漏。
            values = law.evaluate(state.clone())
            for name, value in values.items():
                path = f"objects.{law.object_id}.{name}"
                contributions.setdefault(path, []).append({
                    "law_id": law.law_id, "value": value,
                })
            evaluations.append({
                "law_id": law.law_id, "object_id": law.object_id,
                "derivatives": copy.deepcopy(values),
                "definition_reference": copy.deepcopy(law.definition_reference),
            })
        resolutions = []
        for path in sorted(contributions):
            items = contributions[path]
            _, object_id, field_name = path.split(".")
            if len(items) > 1:
                combiner = self.law_composition.derivative_combiners.get(path)
                if combiner != "sum":
                    raise ValueError(f"导数冲突 {path} 未声明 sum 合成器")
            else:
                combiner = "single"
            result = sum(item["value"] for item in items)
            combined.setdefault(object_id, {})[field_name] = result
            resolutions.append({
                "path": path, "combiner": combiner,
                "contributions": copy.deepcopy(items), "result": result,
            })
        return combined, evaluations, resolutions

    def bind_definition_reference(self, reference: dict[str, Any]) -> None:
        """把 T4 规律身份绑定到所有连续导数规律，供每步记录和重放审计。"""
        if not isinstance(reference, dict) or not reference.get("law_id"):
            raise ValueError("规律引用必须包含 law_id")
        for law in self.laws:
            law.definition_reference = copy.deepcopy(reference)
        for phase in self.phases.values():
            for law in phase.laws:
                law.definition_reference = copy.deepcopy(reference)
        self.program.metadata["source_law"] = copy.deepcopy(reference)
        # 更新正在运行的过程描述，保证规律身份和逐步执行记录一致。
        for process in self.active_processes:
            process.law_reference = copy.deepcopy(reference)

    @staticmethod
    def _offset(state: SimulationState, derivatives: dict[str, dict[str, float]],
                scale: float, time_offset: float) -> SimulationState:
        result = state.clone()
        result.time = state.time + time_offset
        for object_id, attrs in derivatives.items():
            for name, derivative in attrs.items():
                current = state.get(object_id, name, 0.0)
                result.set(object_id, name, current + derivative * scale)
        return result

    def _integrate(self, state: SimulationState, dt: float, *,
                   return_audit: bool = False):
        if dt < 0 or not _finite_number(dt):
            raise ValueError("积分步长必须是有限非负数")
        if dt <= _EPS:
            result = state.clone()
            audit = {"constraint_changes": [], "constraint_resolutions": []}
            return (result, audit) if return_audit else result
        k1, _, _ = self._law_values(state)
        s2 = self._offset(state, k1, dt / 2, dt / 2)
        k2, _, _ = self._law_values(s2)
        s3 = self._offset(state, k2, dt / 2, dt / 2)
        k3, _, _ = self._law_values(s3)
        s4 = self._offset(state, k3, dt, dt)
        k4, _, _ = self._law_values(s4)

        result = state.clone()
        result.time = state.time + dt
        targets = set(k1) | set(k2) | set(k3) | set(k4)
        for object_id in targets:
            fields = set(k1.get(object_id, {})) | set(k2.get(object_id, {})) | set(k3.get(object_id, {})) | set(k4.get(object_id, {}))
            for name in fields:
                derivative = (
                    k1.get(object_id, {}).get(name, 0.0)
                    + 2 * k2.get(object_id, {}).get(name, 0.0)
                    + 2 * k3.get(object_id, {}).get(name, 0.0)
                    + k4.get(object_id, {}).get(name, 0.0)
                ) / 6
                result.set(object_id, name, state.get(object_id, name, 0.0) + dt * derivative)
        constraint_changes, constraint_resolutions = self._apply_constraint_set(
            result, self.constraints,
        )
        self._round_state(result)
        audit = {
            "constraint_changes": constraint_changes,
            "constraint_resolutions": constraint_resolutions,
        }
        return (result, audit) if return_audit else result

    @staticmethod
    def _changed_paths(before: dict, after: dict) -> list[str]:
        paths = []
        for object_id in sorted(set(before) | set(after)):
            before_attrs, after_attrs = before.get(object_id, {}), after.get(object_id, {})
            for field_name in sorted(set(before_attrs) | set(after_attrs)):
                if before_attrs.get(field_name) != after_attrs.get(field_name):
                    paths.append(f"objects.{object_id}.{field_name}")
        return paths

    def _apply_constraint_set(self, state: SimulationState,
                              constraints: list[ConstraintLaw]) -> tuple[list[dict], list[dict]]:
        changes = []
        writers: dict[str, list[str]] = {}
        for constraint in self.law_composition.ordered_constraints(constraints):
            before = copy.deepcopy(state.objects)
            constraint.apply(state)
            if before != state.objects:
                writes = self._changed_paths(before, state.objects)
                for path in writes:
                    writers.setdefault(path, []).append(constraint.constraint_id)
                changes.append({
                    "constraint_id": constraint.constraint_id,
                    "writes": writes,
                    "before": before, "after": copy.deepcopy(state.objects),
                })
        resolutions = []
        for path in sorted(writers):
            chain = writers[path]
            if len(chain) <= 1:
                continue
            declared = self.law_composition.constraint_overrides.get(path)
            if chain != declared:
                raise ValueError(
                    f"约束冲突 {path} 的实际写入链 {chain} 未被明确允许"
                )
            resolutions.append({
                "path": path, "policy": "ordered_override", "writers": list(chain),
            })
        return changes, resolutions

    def _apply_constraints(self, state: SimulationState) -> list[dict]:
        changes, _ = self._apply_constraint_set(state, self.constraints)
        return changes

    def _round_state(self, state: SimulationState):
        digits = self.config.rounding_digits
        state.time = round(state.time, digits)
        for attrs in state.objects.values():
            for name, value in attrs.items():
                attrs[name] = round(value, digits)

    def _crosses(self, event: EventRule, start: float, end: float) -> bool:
        tolerance = self.config.event_tolerance
        if event.direction < 0:
            return start > tolerance and end <= tolerance
        if event.direction > 0:
            return start < -tolerance and end >= -tolerance
        return ((start > tolerance and end <= tolerance)
                or (start < -tolerance and end >= -tolerance))

    def _locate_event(self, event: EventRule, start: SimulationState,
                      dt: float) -> tuple[float, SimulationState]:
        if event.trigger_time is not None:
            offset = event.trigger_time - start.time
            if -_EPS <= offset <= dt + _EPS:
                offset = max(0.0, min(dt, offset))
                return offset, self._integrate(start, offset)
        low, high = 0.0, dt
        start_value = event.value(start)
        for _ in range(self.config.max_event_iterations):
            if high - low <= self.config.event_tolerance:
                break
            mid = (low + high) / 2
            mid_state = self._integrate(start, mid)
            mid_value = event.value(mid_state)
            if self._crosses(event, start_value, mid_value):
                high = mid
            else:
                low = mid
        event_state = self._integrate(start, high)
        return high, event_state

    def _first_event(self, start: SimulationState, end: SimulationState,
                     dt: float):
        candidates = []
        for event in self.event_queue.rules():
            start_value, end_value = event.value(start), event.value(end)
            timed_trigger = (
                event.trigger_time is not None
                and start.time + self.config.event_tolerance < event.trigger_time
                <= end.time + self.config.event_tolerance
            )
            if timed_trigger or self._crosses(event, start_value, end_value):
                offset, event_state = self._locate_event(event, start, dt)
                candidates.append((offset, event.priority, event.event_id,
                                   event, event_state, start_value, end_value))
        return min(candidates, key=lambda item: (item[0], item[1], item[2])) if candidates else None

    @staticmethod
    def _deltas(before: SimulationState, after: SimulationState) -> dict:
        deltas = {}
        for object_id in set(before.objects) | set(after.objects):
            attrs = {}
            before_attrs, after_attrs = before.objects.get(object_id, {}), after.objects.get(object_id, {})
            for name in set(before_attrs) | set(after_attrs):
                old, new = before_attrs.get(name, 0.0), after_attrs.get(name, 0.0)
                if _finite_number(old) and _finite_number(new) and abs(new - old) > _EPS:
                    attrs[name] = new - old
            if attrs:
                deltas[object_id] = attrs
        return deltas

    def _concurrent_update_record(self, before: SimulationState,
                                  after: SimulationState) -> dict:
        deltas = self._deltas(before, after)
        return {
            "contract": self.concurrent_update.to_dict(),
            "time_before": before.time,
            "time_after": after.time,
            "committed": True,
            "object_updates": [
                {
                    "object_id": object_id,
                    "state_before": copy.deepcopy(before.objects[object_id]),
                    "state_after": copy.deepcopy(after.objects[object_id]),
                    "deltas": copy.deepcopy(deltas.get(object_id, {})),
                }
                for object_id in self.concurrent_update.object_ids
            ],
        }

    @staticmethod
    def _record_step_provenance(state: StateSnapshot, evaluations: list[dict],
                                event_record: dict | None) -> None:
        law_ids = sorted({item["law_id"] for item in evaluations})
        event_id = event_record["event_id"] if event_record else None
        for object_id, attrs in state.objects.items():
            for name in attrs:
                state.provenance[f"objects.{object_id}.{name}"] = {
                    "source": "deterministic_simulation",
                    "producer": "SimulationEngine",
                    "step_index": state.step_index,
                    "law_ids": law_ids,
                    "event_id": event_id,
                }

    def step(self, dt: float | None = None) -> dict:
        if self.state.status == "paused":
            raise RuntimeError("模拟已暂停；请先 resume()")
        if self.state.status == "completed":
            raise RuntimeError("模拟已完成，不能继续推进")
        requested = self.config.dt if dt is None else dt
        if not _finite_number(requested) or requested <= 0:
            raise ValueError("步长必须是有限正数")

        before = self.state.clone()
        phase_before = self.current_phase_id
        _, law_evaluations, derivative_resolutions = self._law_values(before)
        proposed, integration_audit = self._integrate(
            before, requested, return_audit=True,
        )
        event_match = self._first_event(before, proposed, requested)
        event_record = None
        event_constraint_resolutions = []
        actual_dt = requested
        if event_match is not None:
            actual_dt, _, _, event, _, condition_before, condition_proposed = event_match
            after, integration_audit = self._integrate(
                before, actual_dt, return_audit=True,
            )
            transition_before = after.clone()
            event.transition(after)
            target_constraints = self.constraints
            if event.next_phase is not None:
                if event.next_phase not in self.phases:
                    raise ValueError(f"未知模拟阶段: {event.next_phase}")
                target_constraints = self.phases[event.next_phase].constraints
            # 边界校验覆盖 transition 与新阶段约束的全部离散修改，但发生在运行态提交之前。
            constraint_changes, event_constraint_resolutions = self._apply_constraint_set(
                after, target_constraints,
            )
            self._round_state(after)
            self.concurrent_update.validate_objects(after.objects)
            boundary_validation = None
            if event.boundary_contract is not None:
                boundary_validation = event.boundary_contract.validate(transition_before, after)
                if not boundary_validation["valid"]:
                    messages = "; ".join(issue["message"] for issue in boundary_validation["issues"])
                    raise ValueError(f"事件 {event.event_id} 阶段边界校验失败: {messages}")
            if event.next_phase is not None:
                self._complete_active_processes(event.event_id, after.time)
                self.state = after
                self.activate_phase(event.next_phase)
                after = self.state
            event_record = {
                "event_id": event.event_id, "object_id": event.object_id,
                "time": after.time, "terminal": event.terminal,
                "condition_before": condition_before,
                "condition_proposed": condition_proposed,
                "state_before_transition": transition_before.to_dict(),
                "state_after_transition": after.to_dict(),
                "constraint_changes": constraint_changes,
                "constraint_resolutions": event_constraint_resolutions,
                "boundary_validation": boundary_validation,
                "phase_before": phase_before,
                "phase_after": self.current_phase_id,
            }
            self.event_log.append(copy.deepcopy(event_record))
            if event.terminal:
                after.status = "completed"
                self._complete_active_processes(event.event_id, after.time)
            elif event.next_phase is None:
                self.event_queue.discard(event)
        else:
            after = proposed

        self.concurrent_update.validate_objects(after.objects)
        after.step_index = before.step_index + 1
        self._record_step_provenance(after, law_evaluations, event_record)
        self.state = after
        record = {
            "step_index": after.step_index,
            "dt_requested": requested, "dt_actual": actual_dt,
            "time_before": before.time, "time_after": after.time,
            "state_before": before.to_dict(), "state_after": after.to_dict(),
            "phase_before": phase_before, "phase_after": self.current_phase_id,
            "active_laws": law_evaluations,
            "active_processes": [process.to_dict() for process in self.active_processes],
            "event_queue": self.event_queue.to_dict(),
            "deltas": self._deltas(before, after),
            "concurrent_update": self._concurrent_update_record(before, after),
            "law_composition": {
                "contract": self.law_composition.to_dict(),
                "derivative_resolutions": derivative_resolutions,
                "constraint_changes": (
                    integration_audit["constraint_changes"]
                    + (event_record["constraint_changes"] if event_record else [])
                ),
                "constraint_resolutions": (
                    integration_audit["constraint_resolutions"]
                    + event_constraint_resolutions
                ),
            },
            "branch": {
                "branch_id": self.branch.branch_id,
                "contract_hash": self.branch.contract_hash(),
            },
            "event": event_record,
        }
        record["step_hash"] = _hash({key: value for key, value in record.items() if key != "step_hash"})
        self.trace.append(record)
        return copy.deepcopy(record)

    def run_for(self, duration: float) -> SimulationState:
        if not _finite_number(duration) or duration < 0:
            raise ValueError("duration 必须是有限非负数")
        target = self.state.time + duration
        self.simulate_until(target)
        return self.state.clone()

    def simulate_until(self, target_time: float, *, max_steps: int = 1_000_000) -> dict:
        """事件驱动地推进到绝对时刻；终止事件可以使模拟提前停止。"""
        if not _finite_number(target_time) or target_time < self.state.time - _EPS:
            raise ValueError("target_time 必须是不早于当前时刻的有限数")
        if not isinstance(max_steps, int) or max_steps <= 0:
            raise ValueError("max_steps 必须是正整数")
        if self.state.status == "paused":
            raise RuntimeError("模拟已暂停；请先 resume()")
        start_trace = len(self.trace)
        start_events = len(self.event_log)
        while self.state.status == "running" and self.state.time < target_time - _EPS:
            if len(self.trace) - start_trace >= max_steps:
                raise RuntimeError("simulate_until 达到 max_steps，拒绝无限运行")
            step_size = min(self.config.dt, target_time - self.state.time)
            scheduled = self.event_queue.next_trigger_time(self.state.time)
            if scheduled is not None:
                step_size = min(step_size, scheduled - self.state.time)
            self.step(step_size)
        return {
            "requested_time": target_time,
            "reached_time": self.state.time,
            "reached_target": abs(self.state.time - target_time) <= self.config.event_tolerance,
            "status": self.state.status,
            "steps": len(self.trace) - start_trace,
            "events": copy.deepcopy(self.event_log[start_events:]),
            "state": self.state.to_dict(),
        }

    def _prediction_source_fingerprint(self) -> str:
        return _hash({
            "state": self.state.to_dict(),
            "trace": self.trace,
            "events": self.event_log,
            "process_log": self.process_log,
            "active_processes": [process.to_dict() for process in self.active_processes],
            "event_queue": self.event_queue.to_dict(),
            "branch": self.branch.to_dict(),
        })

    @staticmethod
    def _prediction_values(state: StateSnapshot, query: PredictionQuery) -> tuple[dict, dict]:
        selected_ids = query.object_ids or sorted(query.fields) or sorted(state.objects)
        values, provenance = {}, {}
        for object_id in selected_ids:
            if object_id not in state.objects:
                raise ValueError(f"预测对象不存在: {object_id}")
            available = state.objects[object_id]
            selected_fields = query.fields.get(object_id) or sorted(available)
            missing = [name for name in selected_fields if name not in available]
            if missing:
                raise ValueError(f"预测字段不存在: {object_id}.{','.join(missing)}")
            values[object_id] = {
                name: available[name] for name in selected_fields
            }
            for name in selected_fields:
                path = f"objects.{object_id}.{name}"
                if path in state.provenance:
                    provenance[path] = copy.deepcopy(state.provenance[path])
        return values, provenance

    def predict(self, query: PredictionQuery | dict, *, max_steps: int = 1_000_000) -> dict:
        """在临时快照分支执行统一预测查询，源分支的任何运行态均不改变。"""
        if isinstance(query, dict):
            query = PredictionQuery.from_dict(query)
        if not isinstance(query, PredictionQuery):
            raise TypeError("query 必须是 PredictionQuery 或 object")
        if query.target_time < self.state.time - _EPS:
            raise ValueError("预测 target_time 不能早于源分支当前时刻")
        if not isinstance(max_steps, int) or max_steps <= 0:
            raise ValueError("max_steps 必须是正整数")

        source_fingerprint = self._prediction_source_fingerprint()
        source = {
            "branch_id": self.branch.branch_id,
            "branch_contract_hash": self.branch.contract_hash(),
            "time": self.state.time,
            "state_hash": _hash(self.state.to_dict()),
            "runtime_fingerprint": source_fingerprint,
        }
        prediction_branch_id = "prediction_" + _hash({
            "source": source, "query": query.to_dict(),
        })[:16]
        branch = self.fork(prediction_branch_id)
        start_trace = len(branch.trace)
        start_events = len(branch.event_log)

        if query.kind == "next_event":
            steps = 0
            while (branch.state.status == "running"
                   and branch.state.time < query.target_time - _EPS
                   and len(branch.event_log) == start_events):
                if steps >= max_steps:
                    raise RuntimeError("预测查询达到 max_steps")
                step_size = min(branch.config.dt, query.target_time - branch.state.time)
                scheduled = branch.event_queue.next_trigger_time(branch.state.time)
                if scheduled is not None:
                    step_size = min(step_size, scheduled - branch.state.time)
                branch.step(step_size)
                steps += 1
        else:
            branch.simulate_until(query.target_time, max_steps=max_steps)

        new_trace = copy.deepcopy(branch.trace[start_trace:])
        new_events = copy.deepcopy(branch.event_log[start_events:])
        if query.kind == "next_event" and new_events:
            new_events = new_events[:1]
        reached_target = abs(branch.state.time - query.target_time) <= branch.config.event_tolerance
        if query.kind == "next_event" and new_events:
            outcome = "event_found"
        elif reached_target:
            outcome = "no_event_before_target" if query.kind == "next_event" else "target_reached"
        else:
            outcome = "terminated_before_target"
        values, provenance = self._prediction_values(branch.state, query)
        result = {
            "version": PREDICTION_RESULT_VERSION,
            "query": query.to_dict(),
            "source": source,
            "prediction_branch": branch.branch.to_dict(),
            "outcome": outcome,
            "reached_time": branch.state.time,
            "reached_target": reached_target,
            "status": branch.state.status,
            "step_count": len(new_trace),
            "values": values,
            "provenance": provenance,
            "events": new_events,
            "snapshot_hash": _hash(branch.state.to_dict()),
            "trace_hash": _hash(new_trace),
        }
        if query.include_trace:
            result["trace"] = new_trace
        result["result_hash"] = _hash(result)
        if self._prediction_source_fingerprint() != source_fingerprint:
            raise RuntimeError("预测查询意外修改了源分支")
        return result

    def causal_query(self, query: CausalQuery | dict) -> dict:
        """从既有白箱记录生成确定性因果证据图；查询不会推进或修改模拟。"""
        if isinstance(query, dict):
            query = CausalQuery.from_dict(query)
        if not isinstance(query, CausalQuery):
            raise TypeError("query 必须是 CausalQuery 或 object")

        source_fingerprint = self._prediction_source_fingerprint()
        source = {
            "branch_id": self.branch.branch_id,
            "branch_contract_hash": self.branch.contract_hash(),
            "state_hash": _hash(self.state.to_dict()),
            "trace_hash": _hash(self.trace),
            "runtime_fingerprint": source_fingerprint,
        }
        nodes: dict[str, dict] = {}
        edges: dict[tuple[str, str, str], dict] = {}

        def add_node(node_id: str, node_type: str, data: dict) -> str:
            nodes[node_id] = {
                "id": node_id, "type": node_type, "data": copy.deepcopy(data),
            }
            return node_id

        def add_edge(source_id: str, target_id: str, relation: str,
                     data: dict | None = None) -> None:
            edge = {"from": source_id, "to": target_id, "relation": relation}
            if data:
                edge["data"] = copy.deepcopy(data)
            edges[(source_id, target_id, relation)] = edge

        process_records = {
            item["process_id"]: copy.deepcopy(item)
            for item in (
                copy.deepcopy(self.process_log)
                + [process.to_dict() for process in self.active_processes]
            )
        }

        def related_processes(law_id: str, object_id: str,
                              time_value: float) -> list[dict]:
            matches = []
            for process in process_records.values():
                end_time = process.get("end_time")
                if (process.get("law_id") == law_id
                        and object_id in process.get("object_ids", [])
                        and process.get("start_time", 0.0) <= time_value + _EPS
                        and (end_time is None or time_value <= end_time + _EPS)):
                    matches.append(process)
            return sorted(matches, key=lambda item: item["process_id"])

        root_node = ""
        summary: dict[str, Any]
        if query.kind == "state_change":
            matches = [
                record for record in self.trace
                if record["step_index"] == query.step_index
            ]
            if not matches:
                raise ValueError(f"未找到 step_index={query.step_index}")
            record = matches[0]
            before_attrs = record["state_before"]["objects"].get(query.object_id, {})
            after_attrs = record["state_after"]["objects"].get(query.object_id, {})
            if query.field_name not in before_attrs and query.field_name not in after_attrs:
                raise ValueError(
                    f"状态字段不存在: {query.object_id}.{query.field_name}"
                )
            path = f"objects.{query.object_id}.{query.field_name}"
            before_value = before_attrs.get(query.field_name)
            after_value = after_attrs.get(query.field_name)
            delta = (
                after_value - before_value
                if _finite_number(before_value) and _finite_number(after_value)
                else None
            )
            root_node = add_node(
                f"state:{query.step_index}:{path}", "state_change", {
                    "path": path, "step_index": query.step_index,
                    "time_before": record["time_before"],
                    "time_after": record["time_after"],
                    "before": before_value, "after": after_value, "delta": delta,
                },
            )
            law_ids = []
            for law in record["active_laws"]:
                if (law["object_id"] == query.object_id
                        and query.field_name in law["derivatives"]):
                    law_id = law["law_id"]
                    law_ids.append(law_id)
                    law_node = add_node(
                        f"law:{law_id}:{query.object_id}", "law", law,
                    )
                    add_edge(law_node, root_node, "contributes_derivative", {
                        "value": law["derivatives"][query.field_name],
                    })
                    for process in related_processes(
                        law_id, query.object_id, record["time_before"],
                    ):
                        process_node = add_node(
                            f"process:{process['process_id']}", "process", process,
                        )
                        add_edge(process_node, law_node, "instantiates")
            for resolution in record["law_composition"]["derivative_resolutions"]:
                if resolution["path"] == path:
                    resolution_node = add_node(
                        f"resolution:{query.step_index}:{path}",
                        "derivative_resolution", resolution,
                    )
                    add_edge(resolution_node, root_node, "resolves_derivative")
                    for contribution in resolution["contributions"]:
                        law_node = f"law:{contribution['law_id']}:{query.object_id}"
                        if law_node in nodes:
                            add_edge(law_node, resolution_node, "contributes", {
                                "value": contribution["value"],
                            })
            for change in record["law_composition"]["constraint_changes"]:
                if path in change.get("writes", []):
                    constraint_node = add_node(
                        f"constraint:{query.step_index}:{change['constraint_id']}",
                        "constraint", change,
                    )
                    add_edge(constraint_node, root_node, "writes")
            event = record.get("event")
            if event:
                before_objects = event["state_before_transition"]["objects"]
                after_objects = event["state_after_transition"]["objects"]
                if path in self._changed_paths(before_objects, after_objects):
                    event_node = add_node(
                        f"event:{query.step_index}:{event['event_id']}",
                        "event", event,
                    )
                    add_edge(event_node, root_node, "transitions")
            summary = {
                "kind": query.kind, "path": path,
                "law_ids": sorted(law_ids), "changed": before_value != after_value,
            }
        elif query.kind == "event":
            occurrences = [
                (record, record["event"]) for record in self.trace
                if record.get("event")
                and record["event"]["event_id"] == query.event_id
            ]
            if query.occurrence >= len(occurrences):
                raise ValueError(
                    f"未找到事件 {query.event_id} 的第 {query.occurrence} 次发生"
                )
            record, event = occurrences[query.occurrence]
            root_node = add_node(
                f"event:{record['step_index']}:{event['event_id']}",
                "event", event,
            )
            condition_node = add_node(
                f"condition:{record['step_index']}:{event['event_id']}",
                "event_condition", {
                    "before": event["condition_before"],
                    "proposed": event["condition_proposed"],
                },
            )
            add_edge(condition_node, root_node, "triggers")
            phase_node = add_node(
                f"phase:{event['phase_after']}", "phase", {
                    "before": event["phase_before"], "after": event["phase_after"],
                },
            )
            add_edge(root_node, phase_node, "transitions_to")
            if event.get("boundary_validation") is not None:
                boundary_node = add_node(
                    f"boundary:{record['step_index']}:{event['event_id']}",
                    "boundary_validation", event["boundary_validation"],
                )
                add_edge(root_node, boundary_node, "validated_by")
            for law in record["active_laws"]:
                law_node = add_node(
                    f"law:{law['law_id']}:{law['object_id']}", "law", law,
                )
                add_edge(law_node, condition_node, "evolves_condition")
                for process in related_processes(
                    law["law_id"], law["object_id"], record["time_before"],
                ):
                    process_node = add_node(
                        f"process:{process['process_id']}", "process", process,
                    )
                    add_edge(process_node, law_node, "instantiates")
            summary = {
                "kind": query.kind, "event_id": event["event_id"],
                "occurrence": query.occurrence, "step_index": record["step_index"],
                "time": event["time"],
            }
        else:
            if query.process_id not in process_records:
                raise ValueError(f"未找到过程: {query.process_id}")
            process = process_records[query.process_id]
            root_node = add_node(
                f"process:{process['process_id']}", "process", process,
            )
            law_node = add_node(
                f"law:{process['law_id']}:{','.join(process['object_ids'])}",
                "law_reference", {
                    "law_id": process["law_id"],
                    "object_ids": process["object_ids"],
                    "law_reference": process.get("law_reference"),
                },
            )
            add_edge(root_node, law_node, "governs")
            active_steps = []
            for record in self.trace:
                if any(
                    item["process_id"] == process["process_id"]
                    for item in record.get("active_processes", [])
                ):
                    step_node = add_node(
                        f"step:{record['step_index']}", "simulation_step", {
                            "step_index": record["step_index"],
                            "time_before": record["time_before"],
                            "time_after": record["time_after"],
                            "phase": record["phase_before"],
                        },
                    )
                    add_edge(root_node, step_node, "active_during")
                    active_steps.append(record["step_index"])
            termination_event = process.get("termination_event")
            if termination_event:
                candidates = [
                    (record, record["event"]) for record in self.trace
                    if record.get("event")
                    and record["event"]["event_id"] == termination_event
                    and abs(record["event"]["time"] - process["end_time"]) <= _EPS
                ]
                if candidates:
                    record, event = candidates[0]
                    event_node = add_node(
                        f"event:{record['step_index']}:{termination_event}",
                        "event", event,
                    )
                    add_edge(event_node, root_node, "terminates")
            summary = {
                "kind": query.kind, "process_id": process["process_id"],
                "status": process["status"], "active_steps": active_steps,
            }

        result = {
            "version": CAUSAL_RESULT_VERSION,
            "query": query.to_dict(),
            "source": source,
            "root_node": root_node,
            "nodes": [nodes[key] for key in sorted(nodes)],
            "edges": [
                edges[key] for key in sorted(
                    edges, key=lambda item: (item[0], item[1], item[2])
                )
            ],
            "summary": summary,
        }
        result["result_hash"] = _hash(result)
        if self._prediction_source_fingerprint() != source_fingerprint:
            raise RuntimeError("因果查询意外修改了源分支")
        return result

    def run_until_complete(self, *, max_time: float = 1000.0,
                           max_steps: int = 1_000_000) -> SimulationState:
        if max_time <= self.state.time or max_steps <= 0:
            raise ValueError("max_time/max_steps 必须允许至少一次推进")
        steps = 0
        while self.state.status == "running" and self.state.time < max_time - _EPS:
            if steps >= max_steps:
                raise RuntimeError("模拟达到 max_steps，拒绝无限运行")
            self.step(min(self.config.dt, max_time - self.state.time))
            steps += 1
        return self.state.clone()

    def pause(self):
        if self.state.status == "running":
            self.state.status = "paused"
            for process in self.active_processes:
                process.status = "paused"

    def resume(self):
        if self.state.status == "paused":
            self.state.status = "running"
            for process in self.active_processes:
                process.status = "active"

    def fork(self, branch_id: str) -> "SimulationEngine":
        if not branch_id or not isinstance(branch_id, str):
            raise ValueError("branch_id 必须是非空字符串")
        branch = copy.deepcopy(self)
        branch.branch = StateBranchContract(
            branch_id=branch_id,
            parent_branch_id=self.branch.branch_id,
            fork_time=self.state.time,
            fork_step_index=self.state.step_index,
            fork_trace_length=len(self.trace),
            parent_trace_hash=_hash(self.trace),
            base_state_hash=_hash(self.state.to_dict()),
            ancestry=self.branch.ancestry + [self.branch.branch_id],
        )
        return branch

    def commit_to_state_machine(self, state_machine, source: str = "持续模拟"):
        """显式提交当前模拟状态；分支预测不会自动污染会话状态。"""
        for object_id, attrs in self.state.objects.items():
            for name, value in attrs.items():
                state_machine.set_object_attr(object_id, name, value, source=source)

    def export_record(self) -> dict:
        payload = {
            "record_version": RECORD_VERSION,
            "program": self.program.to_dict(),
            "branch": self.branch.to_dict(),
            "trace": copy.deepcopy(self.trace),
            "events": copy.deepcopy(self.event_log),
            "active_processes": [process.to_dict() for process in self.active_processes],
            "process_log": copy.deepcopy(self.process_log),
            "event_queue": self.event_queue.to_dict(),
            "concurrent_update": self.concurrent_update.to_dict(),
            "law_composition": self.law_composition.to_dict(),
            "final_state": self.state.to_dict(),
        }
        payload["record_hash"] = _hash(payload)
        return payload


def _positive(name: str, value: float, *, allow_zero: bool = False) -> float:
    if not _finite_number(value) or (value < 0 if allow_zero else value <= 0):
        relation = "非负" if allow_zero else "正"
        raise ValueError(f"{name} 必须是有限{relation}数")
    return float(value)


def _time_limit(end_time: float, object_id: str, event_id: str = "duration_reached") -> EventRule:
    return EventRule(
        event_id, object_id,
        condition=lambda state: end_time - state.time,
        transition=lambda state: None,
        direction=-1, terminal=True, description="达到指定模拟时长",
        trigger_time=end_time,
    )


def make_free_fall(height: float, *, gravity: float = 9.8, dt: float = 0.01,
                   object_id: str = "ball") -> SimulationEngine:
    height, gravity = _positive("height", height, allow_zero=True), _positive("gravity", gravity)
    program = SimulationProgram(
        scenario="free_fall", object_id=object_id,
        parameters={"height": height, "gravity": gravity},
        initial_state={object_id: {"position_y": height, "velocity_y": 0.0, "acceleration_y": -gravity}},
        config=SimulationConfig(dt=dt),
    )
    law = DerivativeLaw(
        "free_fall", object_id,
        lambda state: {"position_y": state.get(object_id, "velocity_y", 0.0), "velocity_y": -gravity},
        "dy/dt=vy, dvy/dt=-g",
    )
    def ground_transition(state):
        state.set(object_id, "position_y", 0.0)
        state.set(object_id, "velocity_y", 0.0)
        state.metadata["ground_contact"] = True

    event = EventRule(
        "ground_contact", object_id,
        condition=lambda state: state.get(object_id, "position_y", 0.0),
        transition=ground_transition,
        direction=-1, terminal=True, priority=0, description="物体接触地面并停止",
        trigger_time=math.sqrt(2 * height / gravity) if height > 0 else 0.0,
        boundary_contract=PhaseBoundaryContract(
            continuous_fields=[f"objects.{object_id}.position_y"],
            allowed_discontinuities=[
                f"objects.{object_id}.velocity_y",
                f"objects.{object_id}.acceleration_y",
            ],
        ),
    )
    constraint = ConstraintLaw(
        "free_fall_derived_state",
        lambda state: state.set(
            object_id, "acceleration_y",
            0.0 if state.metadata.get("ground_contact") else -gravity,
        ),
        "加速度由重力规律确定",
    )
    engine = SimulationEngine(program, [law], [event], [constraint])
    if height == 0:
        engine.state.status = "completed"
    return engine


def make_projectile(*, x0: float = 0.0, y0: float, vx0: float, vy0: float = 0.0,
                    gravity: float = 9.8, dt: float = 0.01,
                    object_id: str = "ball") -> SimulationEngine:
    y0, gravity = _positive("y0", y0, allow_zero=True), _positive("gravity", gravity)
    for name, value in {"x0": x0, "vx0": vx0, "vy0": vy0}.items():
        if not _finite_number(value):
            raise ValueError(f"{name} 必须是有限数值")
    program = SimulationProgram(
        scenario="projectile", object_id=object_id,
        parameters={"x0": x0, "y0": y0, "vx0": vx0, "vy0": vy0, "gravity": gravity},
        initial_state={object_id: {
            "position_x": float(x0), "position_y": y0,
            "vx": float(vx0), "vy": float(vy0),
            "acceleration_x": 0.0, "acceleration_y": -gravity,
        }},
        config=SimulationConfig(dt=dt),
    )
    law = DerivativeLaw(
        "projectile_motion", object_id,
        lambda state: {
            "position_x": state.get(object_id, "vx", 0.0),
            "position_y": state.get(object_id, "vy", 0.0),
            "vx": 0.0, "vy": -gravity,
        },
        "dx/dt=vx, dy/dt=vy, dvx/dt=0, dvy/dt=-g",
    )
    def ground_transition(state):
        state.set(object_id, "position_y", 0.0)
        state.set(object_id, "vx", 0.0)
        state.set(object_id, "vy", 0.0)
        state.metadata["ground_contact"] = True

    event = EventRule(
        "ground_contact", object_id,
        condition=lambda state: state.get(object_id, "position_y", 0.0),
        transition=ground_transition,
        direction=-1, terminal=True, priority=0,
        trigger_time=(vy0 + math.sqrt(vy0 * vy0 + 2 * gravity * y0)) / gravity,
        boundary_contract=PhaseBoundaryContract(
            continuous_fields=[
                f"objects.{object_id}.position_x",
                f"objects.{object_id}.position_y",
                f"objects.{object_id}.acceleration_x",
            ],
            allowed_discontinuities=[
                f"objects.{object_id}.vx",
                f"objects.{object_id}.vy",
                f"objects.{object_id}.acceleration_y",
                f"objects.{object_id}.speed",
            ],
        ),
    )

    def projectile_derived(state):
        vx = state.get(object_id, "vx", 0.0)
        vy = state.get(object_id, "vy", 0.0)
        state.set(object_id, "acceleration_x", 0.0)
        state.set(
            object_id, "acceleration_y",
            0.0 if state.metadata.get("ground_contact") else -gravity,
        )
        state.set(object_id, "speed", math.sqrt(vx * vx + vy * vy))

    constraint = ConstraintLaw("projectile_derived_state", projectile_derived, "同步加速度和合速度")
    engine = SimulationEngine(program, [law], [event], [constraint])
    if y0 == 0 and vy0 <= 0:
        engine.state.status = "completed"
    return engine


def make_uniform_acceleration(*, position: float = 0.0, velocity: float = 0.0,
                              acceleration: float, duration: float,
                              dt: float = 0.01, object_id: str = "body") -> SimulationEngine:
    duration = _positive("duration", duration)
    for name, value in {"position": position, "velocity": velocity, "acceleration": acceleration}.items():
        if not _finite_number(value):
            raise ValueError(f"{name} 必须是有限数值")
    program = SimulationProgram(
        scenario="uniform_acceleration", object_id=object_id,
        parameters={
            "position": position, "velocity": velocity,
            "acceleration": acceleration, "duration": duration,
        },
        initial_state={object_id: {
            "position": float(position), "velocity": float(velocity),
            "acceleration": float(acceleration),
        }}, config=SimulationConfig(dt=dt),
    )
    law = DerivativeLaw(
        "uniform_acceleration", object_id,
        lambda state: {"position": state.get(object_id, "velocity", 0.0), "velocity": acceleration},
        "dx/dt=v, dv/dt=a",
    )
    constraint = ConstraintLaw(
        "uniform_acceleration_derived_state",
        lambda state: state.set(object_id, "acceleration", float(acceleration)),
    )
    return SimulationEngine(program, [law], [_time_limit(duration, object_id)], [constraint])


def make_shm(*, displacement: float, velocity: float = 0.0,
             angular_frequency: float | None = None,
             spring_constant: float | None = None, mass: float | None = None,
             duration: float, dt: float = 0.001,
             object_id: str = "oscillator") -> SimulationEngine:
    duration = _positive("duration", duration)
    if angular_frequency is None:
        spring_constant = _positive("spring_constant", spring_constant)
        mass = _positive("mass", mass)
        angular_frequency = math.sqrt(spring_constant / mass)
    angular_frequency = _positive("angular_frequency", angular_frequency)
    if not _finite_number(displacement) or not _finite_number(velocity):
        raise ValueError("displacement/velocity 必须是有限数值")
    parameters = {
        "displacement": displacement, "velocity": velocity,
        "angular_frequency": angular_frequency, "duration": duration,
    }
    if spring_constant is not None:
        parameters["spring_constant"] = spring_constant
    if mass is not None:
        parameters["mass"] = mass
    program = SimulationProgram(
        scenario="shm", object_id=object_id, parameters=parameters,
        initial_state={object_id: {
            "displacement": float(displacement), "velocity": float(velocity),
            "acceleration": -(angular_frequency ** 2) * displacement,
        }}, config=SimulationConfig(dt=dt),
    )

    def derivative(state):
        x = state.get(object_id, "displacement", 0.0)
        v = state.get(object_id, "velocity", 0.0)
        return {
            "displacement": v,
            "velocity": -(angular_frequency ** 2) * x,
        }

    law = DerivativeLaw("simple_harmonic_motion", object_id, derivative, "dx/dt=v, dv/dt=-ω²x")

    def shm_derived(state):
        x = state.get(object_id, "displacement", 0.0)
        v = state.get(object_id, "velocity", 0.0)
        state.set(object_id, "acceleration", -(angular_frequency ** 2) * x)
        if spring_constant is not None and mass is not None:
            kinetic = 0.5 * mass * v * v
            potential = 0.5 * spring_constant * x * x
            state.set(object_id, "kinetic_energy", kinetic)
            state.set(object_id, "potential_energy", potential)
            state.set(object_id, "total_energy", kinetic + potential)

    constraint = ConstraintLaw("shm_derived_state", shm_derived, "同步加速度和机械能")
    return SimulationEngine(program, [law], [_time_limit(duration, object_id)], [constraint])


def make_coupled_pair(*, value_a: float = 1.0, value_b: float = 0.0,
                      duration: float, dt: float = 0.01,
                      object_a: str = "a", object_b: str = "b") -> SimulationEngine:
    """T5.6 双对象基准：da/dt=b，db/dt=-a，两个对象按同一子阶段快照推进。"""
    duration = _positive("duration", duration)
    if not _finite_number(value_a) or not _finite_number(value_b):
        raise ValueError("value_a/value_b 必须是有限数值")
    if not object_a or not object_b or object_a == object_b:
        raise ValueError("object_a/object_b 必须是不同的非空对象 ID")
    contract = ConcurrentUpdateContract(object_ids=[object_a, object_b])
    program = SimulationProgram(
        scenario="coupled_pair", object_id=object_a,
        parameters={
            "value_a": value_a, "value_b": value_b, "duration": duration,
            "object_a": object_a, "object_b": object_b,
        },
        initial_state={
            object_a: {"value": float(value_a)},
            object_b: {"value": float(value_b)},
        },
        concurrent_update=contract,
        config=SimulationConfig(dt=dt),
    )
    law_a = DerivativeLaw(
        "coupled_pair_a", object_a,
        lambda state: {"value": state.get(object_b, "value", 0.0)},
        "da/dt=b",
    )
    law_b = DerivativeLaw(
        "coupled_pair_b", object_b,
        lambda state: {"value": -state.get(object_a, "value", 0.0)},
        "db/dt=-a",
    )
    return SimulationEngine(
        program, [law_a, law_b], [_time_limit(duration, object_a)],
    )


def make_force_balance(*, driving_acceleration: float,
                       opposing_acceleration: float, duration: float,
                       position: float = 0.0, velocity: float = 0.0,
                       dt: float = 0.01, object_id: str = "body") -> SimulationEngine:
    """T5.7 基准：两个规律对同一速度导数做显式 sum，约束按声明链覆盖。"""
    duration = _positive("duration", duration)
    for name, value in {
        "driving_acceleration": driving_acceleration,
        "opposing_acceleration": opposing_acceleration,
        "position": position, "velocity": velocity,
    }.items():
        if not _finite_number(value):
            raise ValueError(f"{name} 必须是有限数值")
    path_velocity = f"objects.{object_id}.velocity"
    path_acceleration = f"objects.{object_id}.acceleration"
    composition = LawCompositionContract(
        derivative_combiners={path_velocity: "sum"},
        constraint_order=["declared_drive", "net_acceleration"],
        constraint_overrides={
            path_acceleration: ["declared_drive", "net_acceleration"],
        },
    )
    program = SimulationProgram(
        scenario="force_balance", object_id=object_id,
        parameters={
            "driving_acceleration": driving_acceleration,
            "opposing_acceleration": opposing_acceleration,
            "duration": duration, "position": position, "velocity": velocity,
        },
        initial_state={object_id: {
            "position": float(position), "velocity": float(velocity),
            "acceleration": float(driving_acceleration - opposing_acceleration),
        }},
        law_composition=composition,
        config=SimulationConfig(dt=dt),
    )
    laws = [
        DerivativeLaw(
            "kinematic_position", object_id,
            lambda state: {"position": state.get(object_id, "velocity", 0.0)},
        ),
        DerivativeLaw(
            "driving_acceleration", object_id,
            lambda state: {"velocity": driving_acceleration},
        ),
        DerivativeLaw(
            "opposing_acceleration", object_id,
            lambda state: {"velocity": -opposing_acceleration},
        ),
    ]
    constraints = [
        ConstraintLaw(
            "declared_drive",
            lambda state: state.set(object_id, "acceleration", driving_acceleration),
        ),
        ConstraintLaw(
            "net_acceleration",
            lambda state: state.set(
                object_id, "acceleration",
                driving_acceleration - opposing_acceleration,
            ),
        ),
    ]
    return SimulationEngine(
        program, laws, [_time_limit(duration, object_id)], constraints,
    )


def make_single_bounce(*, height: float, restitution: float = 0.8,
                       gravity: float = 9.8, dt: float = 0.01,
                       object_id: str = "ball") -> SimulationEngine:
    """自由落下→反弹上升→到达最高点→再次落地停止的多阶段基准。"""
    height, gravity = _positive("height", height), _positive("gravity", gravity)
    if not _finite_number(restitution) or not 0 < restitution <= 1:
        raise ValueError("restitution 必须在 (0, 1] 范围")
    t_impact = math.sqrt(2 * height / gravity)
    impact_speed = gravity * t_impact
    rebound_speed = restitution * impact_speed
    t_apex = t_impact + rebound_speed / gravity
    t_final = t_impact + 2 * rebound_speed / gravity
    program = SimulationProgram(
        scenario="single_bounce", object_id=object_id,
        parameters={
            "height": height, "restitution": restitution, "gravity": gravity,
        },
        initial_state={object_id: {
            "position_y": height, "velocity_y": 0.0,
            "acceleration_y": -gravity,
        }}, config=SimulationConfig(dt=dt),
    )
    gravity_law = DerivativeLaw(
        "gravity", object_id,
        lambda state: {
            "position_y": state.get(object_id, "velocity_y", 0.0),
            "velocity_y": -gravity,
        }, "dy/dt=vy, dvy/dt=-g",
    )

    def in_air_constraint(state):
        state.set(
            object_id, "acceleration_y",
            0.0 if state.metadata.get("ground_contact") else -gravity,
        )

    air_constraint = ConstraintLaw("in_air", in_air_constraint)

    def rebound(state):
        incoming = state.get(object_id, "velocity_y", 0.0)
        state.set(object_id, "position_y", 0.0)
        state.set(object_id, "velocity_y", -restitution * incoming)
        state.metadata["bounce_count"] = 1

    first_contact = EventRule(
        "first_ground_contact", object_id,
        condition=lambda state: state.get(object_id, "position_y", 0.0),
        transition=rebound, direction=-1, terminal=False, priority=0,
        trigger_time=t_impact, next_phase="rising",
        boundary_contract=PhaseBoundaryContract(
            continuous_fields=[
                f"objects.{object_id}.position_y",
                f"objects.{object_id}.acceleration_y",
            ],
            allowed_discontinuities=[f"objects.{object_id}.velocity_y"],
        ),
    )
    apex = EventRule(
        "apex", object_id,
        condition=lambda state: state.get(object_id, "velocity_y", 0.0),
        transition=lambda state: state.set(object_id, "velocity_y", 0.0),
        direction=-1, terminal=False, priority=0,
        trigger_time=t_apex, next_phase="falling_after_bounce",
        boundary_contract=PhaseBoundaryContract(
            continuous_fields=[
                f"objects.{object_id}.position_y",
                f"objects.{object_id}.velocity_y",
                f"objects.{object_id}.acceleration_y",
            ],
        ),
    )

    def final_contact(state):
        state.set(object_id, "position_y", 0.0)
        state.set(object_id, "velocity_y", 0.0)
        state.set(object_id, "acceleration_y", 0.0)
        state.metadata["ground_contact"] = True

    second_contact = EventRule(
        "second_ground_contact", object_id,
        condition=lambda state: state.get(object_id, "position_y", 0.0),
        transition=final_contact, direction=-1, terminal=True, priority=0,
        trigger_time=t_final,
        boundary_contract=PhaseBoundaryContract(
            continuous_fields=[f"objects.{object_id}.position_y"],
            allowed_discontinuities=[
                f"objects.{object_id}.velocity_y",
                f"objects.{object_id}.acceleration_y",
            ],
        ),
    )
    phases = [
        SimulationPhase("falling", [gravity_law], [first_contact], [air_constraint]),
        SimulationPhase("rising", [gravity_law], [apex], [air_constraint]),
        SimulationPhase("falling_after_bounce", [gravity_law], [second_contact], [air_constraint]),
    ]
    return SimulationEngine(program, [], phases=phases, initial_phase="falling")


def build_simulation(program: SimulationProgram | dict) -> SimulationEngine:
    """从可序列化程序确定性重建模拟器。"""
    if isinstance(program, dict):
        program = SimulationProgram.from_dict(program)
    params, object_id, dt = program.parameters, program.object_id, program.config.dt
    builders = {
        "free_fall": lambda: make_free_fall(
            params["height"], gravity=params.get("gravity", 9.8), dt=dt, object_id=object_id),
        "projectile": lambda: make_projectile(
            x0=params.get("x0", 0.0), y0=params["y0"], vx0=params["vx0"],
            vy0=params.get("vy0", 0.0), gravity=params.get("gravity", 9.8),
            dt=dt, object_id=object_id),
        "uniform_acceleration": lambda: make_uniform_acceleration(
            position=params.get("position", 0.0), velocity=params.get("velocity", 0.0),
            acceleration=params["acceleration"], duration=params["duration"],
            dt=dt, object_id=object_id),
        "shm": lambda: make_shm(
            displacement=params["displacement"], velocity=params.get("velocity", 0.0),
            angular_frequency=params.get("angular_frequency"),
            spring_constant=params.get("spring_constant"), mass=params.get("mass"),
            duration=params["duration"], dt=dt, object_id=object_id),
        "coupled_pair": lambda: make_coupled_pair(
            value_a=params.get("value_a", 1.0), value_b=params.get("value_b", 0.0),
            duration=params["duration"], dt=dt,
            object_a=params.get("object_a", object_id), object_b=params.get("object_b", "b")),
        "force_balance": lambda: make_force_balance(
            driving_acceleration=params["driving_acceleration"],
            opposing_acceleration=params["opposing_acceleration"],
            duration=params["duration"], position=params.get("position", 0.0),
            velocity=params.get("velocity", 0.0), dt=dt, object_id=object_id),
        "single_bounce": lambda: make_single_bounce(
            height=params["height"], restitution=params.get("restitution", 0.8),
            gravity=params.get("gravity", 9.8), dt=dt, object_id=object_id),
    }
    if program.scenario not in builders:
        raise ValueError(f"未知持续模拟场景: {program.scenario}")
    engine = builders[program.scenario]()
    # 保留记录中明确给出的完整初态与精度配置，而非依赖构造器默认值。
    engine.program = copy.deepcopy(program)
    engine.config = copy.deepcopy(program.config)
    engine.state = StateSnapshot(
        objects=copy.deepcopy(program.initial_state),
        relations=copy.deepcopy(program.initial_relations),
        provenance=copy.deepcopy(program.initial_provenance),
    )
    engine._seed_initial_provenance()
    engine.concurrent_update = copy.deepcopy(program.concurrent_update) or ConcurrentUpdateContract(
        object_ids=sorted(engine.state.objects),
    )
    engine.concurrent_update.validate_objects(engine.state.objects)
    engine.program.concurrent_update = copy.deepcopy(engine.concurrent_update)
    all_constraint_ids = sorted({
        constraint.constraint_id for constraint in engine.constraints
    } | {
        constraint.constraint_id
        for phase in engine.phases.values()
        for constraint in phase.constraints
    })
    engine.law_composition = copy.deepcopy(program.law_composition) or LawCompositionContract(
        constraint_order=all_constraint_ids,
    )
    engine.program.law_composition = copy.deepcopy(engine.law_composition)
    engine.constraints = engine.law_composition.ordered_constraints(engine.constraints)
    engine._validate_law_targets(engine.laws)
    for phase in engine.phases.values():
        engine._validate_law_targets(phase.laws)
        engine.law_composition.ordered_constraints(phase.constraints)
    engine.process_log = []
    if engine.phases:
        engine.activate_phase(engine.current_phase_id)
    else:
        engine._refresh_runtime_descriptors()
    engine._apply_constraints(engine.state)
    engine.concurrent_update.validate_objects(engine.state.objects)
    engine._round_state(engine.state)
    engine.branch = StateBranchContract.root(_hash(engine.state.to_dict()))
    source_law = program.metadata.get("source_law")
    if isinstance(source_law, dict):
        from law_registry import get_law
        current = get_law(source_law.get("law_id"))
        if current is None or current.contract_hash() != source_law.get("contract_hash"):
            raise ValueError("模拟程序引用的规律契约不存在或哈希不匹配")
        engine.bind_definition_reference(source_law)
    return engine


def replay_record(record: dict) -> dict:
    """按原步长序列重放并核验哈希、每步结果和终态。"""
    record_version = record.get("record_version")
    if record_version not in {RECORD_VERSION, LEGACY_RECORD_VERSION}:
        return {"success": False, "errors": [
            f"需要记录版本 {RECORD_VERSION} 或 {LEGACY_RECORD_VERSION}"
        ]}
    expected_hash = record.get("record_hash")
    payload = {key: copy.deepcopy(value) for key, value in record.items() if key != "record_hash"}
    errors = []
    if expected_hash != _hash(payload):
        errors.append("record_hash 不一致，记录可能被修改")
        return {"success": False, "errors": errors}
    try:
        engine = build_simulation(record["program"])
        raw_branch = record.get("branch", {"branch_id": "root", "parent_trace_hash": None})
        if record_version == LEGACY_RECORD_VERSION and raw_branch.get("version") is None:
            if raw_branch.get("branch_id", "root") == "root":
                branch_contract = copy.deepcopy(engine.branch)
            else:
                branch_contract = StateBranchContract(
                    branch_id=raw_branch["branch_id"], parent_branch_id="root",
                    fork_time=0.0, fork_step_index=0, fork_trace_length=0,
                    parent_trace_hash=(raw_branch.get("parent_trace_hash") or _hash([])),
                    base_state_hash=_hash(engine.state.to_dict()), ancestry=["root"],
                )
        else:
            branch_contract = StateBranchContract.from_dict(raw_branch)
        for trace_index, expected in enumerate(record.get("trace", [])):
            if (branch_contract.parent_branch_id is not None
                    and trace_index == branch_contract.fork_trace_length):
                engine.branch = copy.deepcopy(branch_contract)
            actual = engine.step(expected["dt_requested"])
            if record_version == LEGACY_RECORD_VERSION:
                # v1 没有快照版本/来源、活动过程和事件队列；比较其原有语义投影。
                comparable_actual = _legacy_record_projection(actual)
                comparable_expected = _legacy_record_projection(expected)
            else:
                comparable_actual, comparable_expected = actual, expected
            if comparable_actual != comparable_expected:
                errors.append(f"step {expected.get('step_index')} 重放不一致")
                break
        engine.branch = copy.deepcopy(branch_contract)
        if record.get("final_state", {}).get("status") == "paused":
            engine.pause()
    except (KeyError, TypeError, ValueError, RuntimeError) as error:
        errors.append(f"重放失败: {type(error).__name__}: {error}")
        return {"success": False, "errors": errors}
    actual_final = engine.state.to_dict()
    expected_final = record.get("final_state")
    if record_version == LEGACY_RECORD_VERSION:
        actual_final = _legacy_record_projection(actual_final)
        expected_final = _legacy_record_projection(expected_final)
    if actual_final != expected_final:
        errors.append("终态不一致")
    return {
        "success": not errors, "errors": errors,
        "final_state": engine.state.to_dict(), "engine": engine,
    }


def _legacy_record_projection(value: Any) -> Any:
    """把 T5 v2 运行数据投影回 v1 可比较字段，不伪造旧哈希。"""
    if isinstance(value, list):
        return [_legacy_record_projection(item) for item in value]
    if not isinstance(value, dict):
        return value
    dropped = {"active_processes", "event_queue", "process_log", "step_hash",
               "concurrent_update", "law_composition"}
    result = {
        key: _legacy_record_projection(item)
        for key, item in value.items() if key not in dropped
    }
    if {"time", "objects", "status", "step_index", "metadata"}.issubset(result):
        result.pop("version", None)
        result.pop("relations", None)
        result.pop("provenance", None)
    if "dt_requested" in result:
        result.pop("branch", None)
    return result


def save_simulation_record(record: dict, path: str | Path):
    Path(path).write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")


def load_simulation_record(path: str | Path) -> dict:
    record = json.loads(Path(path).read_text(encoding="utf-8"))
    replay = replay_record(record)
    if not replay["success"]:
        raise ValueError("; ".join(replay["errors"]))
    return record
