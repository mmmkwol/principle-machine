"""规律执行器。现有公式引擎作为确定性执行内核保留。"""

from __future__ import annotations

import re
from typing import Any

from formula_engine import calculate
from law_model import LawDefinition, LawExecutionResult


class DeterministicFormulaExecutor:
    executor_id = "deterministic_formula/v1"

    def __init__(self, formula_name: str):
        self.formula_name = formula_name

    @staticmethod
    def missing_inputs(law: LawDefinition, params: dict[str, Any]) -> list[str]:
        if not law.input_groups:
            return []
        available = {name for name, value in params.items() if value is not None}
        if any(set(group) <= available for group in law.input_groups):
            return []
        # First minimize the missing set.  On a tie, prefer the input shape
        # explicitly proposed by the caller (including keys set to None), then
        # preserve the contract's declared order.
        present = set(params)
        best = min(
            enumerate(law.input_groups),
            key=lambda pair: (
                len(set(pair[1]) - available),
                -len(set(pair[1]) & present),
                pair[0],
            ),
        )[1]
        return sorted(set(best) - available)

    def execute(self, law: LawDefinition, params: dict[str, Any]) -> LawExecutionResult:
        missing = self.missing_inputs(law, params)
        if missing:
            return LawExecutionResult(
                success=False, missing_inputs=missing,
                issues=[{"stage": "inputs", "code": "missing_inputs", "parameters": missing,
                         "message": "缺少必要参数: " + ", ".join(missing)}],
            )
        output = calculate(self.formula_name, params)
        if "error" in output:
            match = re.search(r"缺少必要参数:\s*['\"]?([^'\"\s]+)", output["error"])
            missing = [match.group(1)] if match else []
            return LawExecutionResult(
                success=False, output=output, missing_inputs=missing,
                issues=[{"stage": "execute", "code": "formula_error",
                         "message": output["error"], "parameters": missing}],
            )
        return LawExecutionResult(success=True, output=output,
                                  evidence={"executor": self.executor_id, "formula": self.formula_name})
