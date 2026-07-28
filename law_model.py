"""可执行规律的领域模型（原始路线 T4）。

规律只声明契约；数值计算由执行器完成。声明中的条件、状态映射和检查器
都使用稳定 ID，运行记录不序列化 Python callable，从而保持可审计与可重放。
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from typing import Any, Protocol


@dataclass(frozen=True)
class ParameterDefinition:
    name: str
    description: str
    unit: str
    dimension: str | None
    required: bool = False


@dataclass(frozen=True)
class StateMapping:
    parameter: str
    properties: tuple[str, ...]
    transform: str = "identity"


@dataclass(frozen=True)
class ConditionDefinition:
    id: str
    predicate: str
    message: str


@dataclass(frozen=True)
class CheckDefinition:
    id: str
    checker: str
    message: str


@dataclass(frozen=True)
class DomainConstraint:
    id: str
    parameter: str
    operator: str
    values: tuple[Any, ...]
    message: str


@dataclass(frozen=True)
class ApplicabilityDefinition:
    object_types: frozenset[str] = frozenset({"generic"})
    domain: str = ""
    approximations: tuple[str, ...] = ()
    exclusions: tuple[str, ...] = ()


@dataclass
class LawExecutionResult:
    success: bool
    output: dict[str, Any] | None = None
    evidence: dict[str, Any] = field(default_factory=dict)
    issues: list[dict[str, Any]] = field(default_factory=list)
    missing_inputs: list[str] = field(default_factory=list)


class LawExecutor(Protocol):
    executor_id: str

    def execute(self, law: "LawDefinition", params: dict[str, Any]) -> LawExecutionResult:
        ...

    def missing_inputs(self, law: "LawDefinition", params: dict[str, Any]) -> list[str]:
        ...


@dataclass(frozen=True)
class LawDefinition:
    law_id: str
    law_version: str
    description: str
    inputs: dict[str, ParameterDefinition]
    outputs: dict[str, ParameterDefinition]
    executor: LawExecutor
    input_groups: tuple[tuple[str, ...], ...] = ()
    applicability: ApplicabilityDefinition = ApplicabilityDefinition()
    preconditions: tuple[ConditionDefinition, ...] = ()
    exclusions: tuple[ConditionDefinition, ...] = ()
    state_inputs: tuple[StateMapping, ...] = ()
    state_outputs: tuple[StateMapping, ...] = ()
    invariants: tuple[CheckDefinition, ...] = ()
    postconditions: tuple[CheckDefinition, ...] = ()
    domain_constraints: tuple[DomainConstraint, ...] = ()
    examples: tuple[dict[str, Any], ...] = ()
    migration_status: str = "native"

    def metadata(self) -> dict[str, Any]:
        """返回无 callable 的稳定声明，供文档、日志和测试生成。"""
        return {
            "contract_version": "yuanli.law-definition/v1",
            "law_id": self.law_id,
            "law_version": self.law_version,
            "description": self.description,
            "executor": self.executor.executor_id,
            "migration_status": self.migration_status,
            "inputs": {name: vars(value) for name, value in self.inputs.items()},
            "outputs": {name: vars(value) for name, value in self.outputs.items()},
            "input_groups": [list(group) for group in self.input_groups],
            "applicability": {
                "object_types": sorted(self.applicability.object_types),
                "domain": self.applicability.domain,
                "approximations": list(self.applicability.approximations),
                "exclusions": list(self.applicability.exclusions),
            },
            "preconditions": [vars(item) for item in self.preconditions],
            "exclusions": [vars(item) for item in self.exclusions],
            "state_inputs": [vars(item) for item in self.state_inputs],
            "state_outputs": [vars(item) for item in self.state_outputs],
            "invariants": [vars(item) for item in self.invariants],
            "postconditions": [vars(item) for item in self.postconditions],
            "domain_constraints": [vars(item) for item in self.domain_constraints],
            "examples": [dict(item) for item in self.examples],
        }

    def contract_hash(self) -> str:
        encoded = json.dumps(self.metadata(), ensure_ascii=False, sort_keys=True,
                             separators=(",", ":"), allow_nan=False).encode("utf-8")
        return hashlib.sha256(encoded).hexdigest()

    def reference(self) -> dict[str, Any]:
        return {
            "law_id": self.law_id,
            "law_version": self.law_version,
            "contract_hash": self.contract_hash(),
            "executor": self.executor.executor_id,
            "migration_status": self.migration_status,
        }
