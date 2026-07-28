"""翻译层验证器 —— 程序化检验LLM翻译输出的一致性

检验analysis文本与JSON参数之间是否存在数值不一致。
确定性程序检验，不依赖LLM。"""

import re
import json
from typing import Any


_SOURCE_UNIT_TO_SI = {
    "mm": ("m", 0.001), "毫米": ("m", 0.001),
    "cm": ("m", 0.01), "厘米": ("m", 0.01),
    "km": ("m", 1000.0), "千米": ("m", 1000.0), "公里": ("m", 1000.0),
    "g": ("kg", 0.001), "克": ("kg", 0.001),
    "min": ("s", 60.0), "分钟": ("s", 60.0),
    "h": ("s", 3600.0), "hr": ("s", 3600.0), "小时": ("s", 3600.0),
    "km/h": ("m/s", 1 / 3.6), "公里/小时": ("m/s", 1 / 3.6),
}

_UNIT_NOTE_PATTERNS = {
    "kg/m³": r"(?:kg\s*/\s*m(?:³|\^?3)|千克每立方米)",
    "J/(kg·°C)": r"(?:J\s*/\s*\(\s*kg\s*[·*]\s*°?C\s*\))",
    "kg·m/s": r"(?:kg\s*[·*]\s*m\s*/\s*s)",
    "m/s²": r"(?:m\s*/\s*s(?:²|\^?2)|米每二次方秒)",
    "m/s": r"(?:m\s*/\s*s|米每秒)",
    "m²": r"(?:m(?:²|\^?2)|平方米)",
    "m³": r"(?:m(?:³|\^?3)|立方米)",
    "N/m": r"(?:N\s*/\s*m|牛每米)",
    "rad/s": r"(?:rad\s*/\s*s)",
    "kg": r"(?:kg|千克|公斤)",
    "m": r"(?:m(?!\s*/|\s*(?:²|³|\^))|米(?!每秒|每二次方秒))",
    "s": r"(?:s(?!\s*(?:²|\^))|秒)",
    "度": r"(?:°|度)",
    "°C": r"(?:°C|摄氏度)",
    "K": r"(?:K|开尔文)",
    "N": r"(?:N|牛顿)",
    "J": r"(?:J|焦耳)",
    "W": r"(?:W|瓦特)",
    "Pa": r"(?:Pa|帕斯卡)",
    "Hz": r"(?:Hz|赫兹)",
    "rad": r"(?:rad|弧度)",
    "A": r"(?:A|安培)",
    "C": r"(?:C|库仑)",
    "F": r"(?:F|法拉)",
    "V": r"(?:V|伏特)",
    "Ω": r"(?:Ω|欧姆)",
    "mol": r"(?:mol|摩尔)",
}


def _value_from_source_note(note: str, param_name: str,
                            expected_unit: str) -> float | None:
    """Recover the value asserted by a parameter-specific provenance note."""
    if not isinstance(note, str) or not note.strip():
        return None
    number = r"-?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?"
    unit_pattern = _UNIT_NOTE_PATTERNS.get(expected_unit)
    if unit_pattern:
        matches = re.findall(
            rf"({number})\s*{unit_pattern}",
            note,
            re.IGNORECASE,
        )
        if matches:
            return float(matches[-1])
    named = re.search(
        rf"(?:{re.escape(param_name)})\s*(?:=|:|：|为|是)\s*({number})",
        note,
        re.IGNORECASE,
    )
    if named:
        return float(named.group(1))
    values = re.findall(number, note)
    if len(values) == 1:
        return float(values[0])
    return None


def _formula_param_unit(formula_name: str, param_name: str) -> str:
    try:
        from formula_engine import FORMULAS
    except ImportError:
        return ""
    return FORMULAS.get(formula_name, {}).get(
        "param_specs", {}
    ).get(param_name, ("", "", None))[1]


def _converted_value_from_note(note: str, expected_unit: str) -> float | None:
    """Deterministically recover a supported SI conversion from provenance text."""
    if not isinstance(note, str) or not expected_unit:
        return None
    unit_pattern = "|".join(
        re.escape(unit) for unit in sorted(_SOURCE_UNIT_TO_SI, key=len, reverse=True)
    )
    match = re.search(
        rf"(-?\d+(?:\.\d+)?)\s*({unit_pattern})(?![A-Za-z/])",
        note,
        re.IGNORECASE,
    )
    if not match:
        return None
    source_unit = match.group(2)
    normalized_key = next(
        (key for key in _SOURCE_UNIT_TO_SI if key.lower() == source_unit.lower()),
        source_unit,
    )
    target_unit, factor = _SOURCE_UNIT_TO_SI[normalized_key]
    if target_unit != expected_unit:
        return None
    return float(match.group(1)) * factor


def extract_numbers(text: str) -> list[float]:
    """从文本中提取所有数值（含小数、负数、科学计数法）
    
    过滤掉数学表达式中的中间结果（=后面的部分），
    只保留独立陈述的数值。
    """
    # 先按句号、换行分段，去掉明显的算式中间结果
    # 策略：提取"X"格式的最终结果，而非"A × B = C"中的A和B
    numbers = []
    
    # 提取所有数字
    pattern = r'-?\d+\.?\d*(?:[eE][+-]?\d+)?'
    
    # 按行和句号分割，逐段处理
    segments = re.split(r'[。\n]', text)
    
    for seg in segments:
        matches = list(re.finditer(pattern, seg))
        if not matches:
            continue
        
        # 如果这段包含"="号，只取等号后面的最后一个数值（最终结果）
        if '=' in seg:
            # 找等号最后出现位置之后的数字
            last_eq_pos = seg.rfind('=')
            post_eq = seg[last_eq_pos:]
            post_matches = list(re.finditer(pattern, post_eq))
            if post_matches:
                # 取等号后的第一个数值
                try:
                    numbers.append(float(post_matches[0].group()))
                except ValueError:
                    pass
            # 等号前的数字是输入量/中间量，跳过
        else:
            # 没有等号的段落，所有数字都是独立陈述的
            for m in matches:
                try:
                    numbers.append(float(m.group()))
                except ValueError:
                    pass
    
    return numbers


def extract_json_numbers(params: dict, param_sources: dict = None) -> list[tuple[str, float]]:
    """从JSON参数中提取所有数值型参数
    
    返回: [(参数名, 数值), ...]
    """
    results = []
    for key, val in params.items():
        if isinstance(val, (int, float)) and not isinstance(val, bool):
            results.append((key, float(val)))
        elif isinstance(val, dict):
            # 标签参数如 {"body_class": "中年男性", "effort": "全力"} 跳过
            pass
    return results


def is_close(a: float, b: float, rel_tol: float = 0.01) -> bool:
    """判断两个数是否在相对误差内接近"""
    if a == 0 and b == 0:
        return True
    if a == 0 or b == 0:
        return abs(a - b) < 0.01
    return abs(a - b) / max(abs(a), abs(b)) < rel_tol


def _find_param_context(analysis_text: str, param_name: str) -> list[float]:
    """在analysis中寻找与特定参数名关联的数值
    
    策略：找参数名附近的数字，而非全文盲目匹配
    """
    numbers = []
    
    # 常见参数名到中文/英文关键字的映射
    param_keywords = {
        # Avoid broad aliases such as “速度”: in a multi-quantity sentence they
        # can bind an impact speed or gravity value to initial_velocity.
        "initial_velocity": ["初速度", "initial_velocity", "v₀", "v0"],
        "angle": ["角度", "angle", "θ", "抛射角"],
        "gravity": ["重力加速度", "gravity", "g="],
        "mass": ["质量", "mass", "m=", "m₁", "m₂"],
        "force": ["力", "force", "F=", "F₁", "F₂", "推力"],
        "height": ["高度", "height", "h=", "h₁", "h₂"],
        "velocity": ["速度", "velocity", "v="],
        "friction_coeff": ["摩擦系数", "friction_coeff", "μ"],
        "applied_force": ["推力", "施加力", "applied_force"],
        "acceleration": ["加速度", "acceleration", "a="],
        "displacement": ["位移", "displacement", "s="],
        "time": ["时间", "time", "t="],
        "radius": ["半径", "radius", "R=", "r="],
        "work": ["功", "work", "W="],
        "power": ["功率", "power", "P="],
        "pressure": ["压强", "pressure", "P="],
        "area": ["面积", "area", "S="],
        "object_mass": ["物体质量", "object_mass"],
        "spring_constant": ["劲度系数", "spring_constant", "k="],
    }
    
    keywords = param_keywords.get(param_name, [param_name])
    pattern = r'-?\d+\.?\d*(?:[eE][+-]?\d+)?'
    
    for kw in keywords:
        # 在关键词前后150字符范围内找数字
        for match in re.finditer(re.escape(kw), analysis_text, re.IGNORECASE):
            start = max(0, match.start() - 150)
            end = min(len(analysis_text), match.end() + 150)
            context = analysis_text[start:end]
            
            # 按句号/逗号/换行分割上下文，只取包含关键词的句子
            sentences = re.split(r'[。，；\n]', context)
            for sent in sentences:
                if kw.lower() not in sent.lower():
                    continue
                # 在这个句子中提取数字
                # 如果有等号，只取最后一个等号后的数字（最终结果）
                if '=' in sent:
                    last_eq = sent.rfind('=')
                    post_eq = sent[last_eq:]
                    for num_match in re.finditer(pattern, post_eq):
                        try:
                            numbers.append(float(num_match.group()))
                        except ValueError:
                            pass
                else:
                    for num_match in re.finditer(pattern, sent):
                        try:
                            numbers.append(float(num_match.group()))
                        except ValueError:
                            pass
    
    return numbers


def validate_translation(analysis_text: str, raw_json: dict) -> dict:
    """检验翻译层analysis与JSON的一致性
    
    返回: {
        "warnings": [警告列表],
        "has_warning": bool,
        "summary": 摘要文本
    }
    """
    warnings = []
    
    # 1. 遍历顶层单公式或 formulas[] 中的每个公式，不能只验证顶层 params。
    formulas = raw_json.get("formulas")
    if isinstance(formulas, list) and formulas:
        payloads = [
            (index, item) for index, item in enumerate(formulas)
            if isinstance(item, dict)
        ]
    else:
        payloads = [(None, raw_json)]

    # 2. 对每个公式的每个数值，在 analysis 的关联上下文中查找。
    for formula_index, payload in payloads:
        params = payload.get("params", {})
        json_num_pairs = extract_json_numbers(params)
        formula_name = payload.get("formula", raw_json.get("formula", ""))
        scope = (f"formulas[{formula_index}]/{formula_name}"
                 if formula_index is not None else (formula_name or "formula"))

        for param_name, json_val in json_num_pairs:
            if abs(json_val) < 1e-6:
                continue
            source_info = payload.get(
                "param_sources", raw_json.get("param_sources", {})
            ).get(param_name, {})
            source = source_info.get("source")
            expected_unit = _formula_param_unit(formula_name, param_name)
            if source == "converted":
                converted_value = _converted_value_from_note(
                    source_info.get("note", ""), expected_unit,
                )
                # Converted values require unit-aware checking.  The generic
                # proximity heuristic must not compare 5 m with a neighboring
                # gravity value such as 9.8 m/s².
                if converted_value is None:
                    continue
                if is_close(json_val, converted_value, 0.01):
                    continue
                diff_ratio = abs(json_val - converted_value) / max(
                    abs(json_val), abs(converted_value), 1e-12,
                )
                warnings.append({
                    "level": "❌ 不一致",
                    "scope": scope,
                    "formula_index": formula_index,
                    "formula": formula_name,
                    "param": param_name,
                    "param_path": (
                        f"formulas[{formula_index}].params.{param_name}"
                        if formula_index is not None else f"params.{param_name}"
                    ),
                    "json_value": json_val,
                    "analysis_value": converted_value,
                    "deviation": f"{diff_ratio*100:.1f}%",
                    "message": (
                        f"{scope} 参数 {param_name}：JSON值为 {json_val}，"
                        f"但来源单位换算结果应为 {converted_value}"
                        f"（偏差{diff_ratio*100:.1f}%）"
                    ),
                })
                continue
            if source in {
                "explicit", "estimated", "state_machine", "calc_log",
                "auto_fill", "user_corrected", "program",
            }:
                source_value = _value_from_source_note(
                    source_info.get("note", ""), param_name, expected_unit,
                )
                # Provenance notes are parameter-specific.  Once they provide
                # a value, they are safer evidence than a long analysis
                # sentence containing several assignments.  If they do not,
                # do not fall back to fuzzy cross-sentence matching for a
                # declared source.
                if source_value is None:
                    continue
                if is_close(json_val, source_value, 0.01):
                    continue
                diff_ratio = abs(json_val - source_value) / max(
                    abs(json_val), abs(source_value), 1e-12,
                )
                level = "⚠️ 可能不一致" if (
                    source == "estimated" and diff_ratio < 0.05
                ) else "❌ 不一致"
                warnings.append({
                    "level": level,
                    "scope": scope,
                    "formula_index": formula_index,
                    "formula": formula_name,
                    "param": param_name,
                    "param_path": (
                        f"formulas[{formula_index}].params.{param_name}"
                        if formula_index is not None else f"params.{param_name}"
                    ),
                    "json_value": json_val,
                    "analysis_value": source_value,
                    "deviation": f"{diff_ratio*100:.1f}%",
                    "message": (
                        f"{scope} 参数 {param_name}：JSON值为 {json_val}，"
                        f"但该参数的来源说明值为 {source_value}"
                        f"（偏差{diff_ratio*100:.1f}%）"
                    ),
                })
                continue
            context_nums = _find_param_context(analysis_text, param_name)
            if not context_nums:
                continue
            if any(is_close(json_val, value, 0.01) for value in context_nums):
                continue

            nearby = []
            for value in context_nums:
                if value == 0:
                    continue
                diff_ratio = abs(json_val - value) / max(abs(json_val), abs(value))
                if 0.01 < diff_ratio < 0.5:
                    nearby.append((value, diff_ratio))
            if not nearby:
                continue

            closest = min(nearby, key=lambda item: item[1])
            level = "⚠️ 可能不一致" if closest[1] < 0.05 else "❌ 不一致"
            warnings.append({
                "level": level,
                "scope": scope,
                "formula_index": formula_index,
                "formula": formula_name,
                "param": param_name,
                "param_path": (f"formulas[{formula_index}].params.{param_name}"
                               if formula_index is not None else f"params.{param_name}"),
                "json_value": json_val,
                "analysis_value": closest[0],
                "deviation": f"{closest[1]*100:.1f}%",
                "message": (
                    f"{scope} 参数 {param_name}：JSON值为 {json_val}，"
                    f"但analysis中关联值为 {closest[0]}（偏差{closest[1]*100:.1f}%）"
                ),
            })

    # 3. 检查analysis中是否提到了公式名与JSON不一致
    formula_in_json = raw_json.get("formula", "")
    formulas_in_json = raw_json.get("formulas", [])
    formula_names = [formula_in_json] if formula_in_json else []
    formula_names += [f.get("formula", "") for f in formulas_in_json if isinstance(f, dict)]
    
    allowed_formula_names = {name for name in formula_names if name}
    for fname in formula_names:
        if not fname:
            continue
        try:
            from formula_engine import FORMULAS
            all_formula_names = list(FORMULAS.keys())
        except ImportError:
            all_formula_names = []
        
        for other_name in all_formula_names:
            # 多公式 IR 中提及其他已选公式是正常的，不应互相误报。
            if other_name in allowed_formula_names:
                continue
            patterns = [
                f"应选{other_name}", f"用{other_name}", f"选择{other_name}",
                f"应使用{other_name}", f"更适合{other_name}",
            ]
            for p in patterns:
                if p in analysis_text and other_name != fname:
                    warnings.append({
                        "level": "⚠️ 公式可能选错",
                        "param": "formula",
                        "json_value": fname,
                        "analysis_value": other_name,
                        "deviation": "",
                        "message": f"JSON选择了公式 '{fname}'，但analysis中提到了 '{other_name}'"
                    })
                    break
    
    summary = ""
    if warnings:
        lines = ["【翻译层验证结果】"]
        for w in warnings:
            lines.append(f"  {w['level']} {w['message']}")
        summary = "\n".join(lines)
    else:
        summary = "【翻译层验证结果】✅ analysis与JSON参数一致"
    
    return {
        "warnings": warnings,
        "has_warning": len(warnings) > 0,
        "summary": summary
    }


if __name__ == "__main__":
    # 测试：analysis和JSON不一致的情况
    test_analysis = """用户问题涉及旋转运动和抛体运动。
    孩子的切向速度 v_t = ωR = 0.8 × 4 = 3.2 m/s。
    球在惯性系中的初速度是切向速度和竖直速度的合成：
    v_total = sqrt(3.2² + 6²) = sqrt(10.24 + 36) = sqrt(46.24) ≈ 6.8 m/s
    抛射角 θ = arctan(6/3.2) ≈ 61.9°
    应选择 projectile_angled 公式，初速度6.8 m/s，角度61.9°。"""
    
    test_json = {
        "formula": "projectile_angled",
        "params": {
            "initial_velocity": 6,
            "angle": 90,
            "gravity": 10
        }
    }
    
    result = validate_translation(test_analysis, test_json)
    print(result["summary"])
    print()
    
    # 测试：一致的情况
    test_json_ok = {
        "formula": "projectile_angled",
        "params": {
            "initial_velocity": 6.8,
            "angle": 61.9,
            "gravity": 10
        }
    }
    
    result2 = validate_translation(test_analysis, test_json_ok)
    print(result2["summary"])
