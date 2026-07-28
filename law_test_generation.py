"""从 LawDefinition 声明生成基础契约测试案例（T4.7）。"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from ir_model import dimension_for_unit
from law_model import LawDefinition


@dataclass(frozen=True)
class GeneratedLawCase:
    case_id: str
    params: dict[str, Any]
    expected_success: bool
    expected_missing: tuple[str, ...] = ()


def validate_declaration(law: LawDefinition) -> list[str]:
    issues = []
    if not law.law_version:
        issues.append("缺少规律版本")
    if not law.applicability.domain:
        issues.append("缺少适用域")
    for collection_name, collection in (("input", law.inputs), ("output", law.outputs)):
        for name, definition in collection.items():
            if definition.dimension != dimension_for_unit(definition.unit):
                issues.append(f"{collection_name} {name} 的单位与量纲不一致")
    for mapping in law.state_inputs:
        if mapping.parameter not in law.inputs:
            issues.append(f"state_input 引用未知参数 {mapping.parameter}")
    for mapping in law.state_outputs:
        if mapping.parameter not in law.outputs:
            issues.append(f"state_output 引用未知输出 {mapping.parameter}")
    ids = [item.id for item in (*law.preconditions, *law.exclusions, *law.invariants, *law.postconditions)]
    if len(ids) != len(set(ids)):
        issues.append("条件或检查 ID 重复")
    if not law.examples:
        issues.append("缺少可重放基准例")
    supported_operators = {"gt", "ge", "lt", "le", "between_inclusive", "between_exclusive", "in"}
    for constraint in law.domain_constraints:
        if constraint.parameter not in law.inputs:
            issues.append(f"适用域约束引用未知参数 {constraint.parameter}")
        if constraint.operator not in supported_operators:
            issues.append(f"未知适用域操作符 {constraint.operator}")
    return issues


def generate_basic_cases(law: LawDefinition) -> list[GeneratedLawCase]:
    cases = []
    for index, example in enumerate(law.examples, 1):
        cases.append(GeneratedLawCase(f"{law.law_id}:valid:{index}", dict(example), True))
    # 生成一个不满足任何可解输入组的案例，验证结构化缺参报告。
    if law.input_groups:
        base = dict(law.examples[0]) if law.examples else {}
        grouped = {name for group in law.input_groups for name in group}
        for name in grouped:
            base.pop(name, None)
        expected = tuple(sorted(law.executor.missing_inputs(law, base)))
        cases.append(GeneratedLawCase(f"{law.law_id}:missing_all_groups", base, False, expected))
    # 每条数值/枚举适用域声明自动产生一个越界例。
    for constraint in law.domain_constraints:
        base = dict(law.examples[0]) if law.examples else {}
        limit = constraint.values
        if constraint.operator == "gt":
            invalid = limit[0]
        elif constraint.operator == "ge":
            invalid = limit[0] - 1
        elif constraint.operator == "lt":
            invalid = limit[0]
        elif constraint.operator == "le":
            invalid = limit[0] + 1
        elif constraint.operator == "between_inclusive":
            invalid = limit[1] + 1
        elif constraint.operator == "between_exclusive":
            invalid = limit[0]
        else:
            invalid = "__outside_declared_domain__"
        base[constraint.parameter] = invalid
        cases.append(GeneratedLawCase(f"{law.law_id}:domain:{constraint.id}", base, False))
    return cases
