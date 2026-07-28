"""路由器（状态机）—— 问题分类：计算模式 / 对话模式

架构位置：用户输入 → 【路由器】 → 计算流程（翻译→解析→计算→渲染）
                                    → LLM对话（直接回答）

白箱设计：路由结果（模式+理由）始终展示给用户，可回溯可审计。
"""

import json
from openai import OpenAI


ROUTER_SYSTEM_PROMPT = """你是一个问题分类器。判断用户的问题属于哪种模式，只输出JSON。

【两种模式】
1. compute — 该问题需要物理公式计算才能得出确定性数值答案
   特征：涉及力、速度、质量、能量、时间、距离、角度等物理量的计算
   例："小明能推动箱子吗？"、"从3米高掉下来落地速度多大？"、"撞击力有多大？"

2. chat — 该问题是开放性、解释性、创意性或常识性的，不需要公式计算
   特征：询问原因、解释概念、请求举例、创意写作、闲聊
   例："为什么天空是蓝色的？"、"解释一下牛顿第一定律"、"什么是摩擦力？"

【判断规则】
- 只要问题核心是需要"算出一个数"或"判断能不能/会不会"，就是compute
- 如果问题只是"为什么"、"是什么"、"解释"、"举例"，就是chat
- 拿不准时选chat（宁可漏算，不可硬算）

【输出格式——只输出JSON，不要其他内容】
{"mode": "compute" 或 "chat", "reason": "一句话说明为什么这么分类"}"""


def route(question, base_url, api_key, model, temperature=0.1):
    """路由器：判断问题属于计算模式还是对话模式。

    返回 (success, result_dict)
    result_dict: {"mode": "compute"/"chat", "reason": "..."}
    """
    try:
        client = OpenAI(base_url=base_url, api_key=api_key)
        resp = client.chat.completions.create(
            model=model,
            messages=[
                {"role": "system", "content": ROUTER_SYSTEM_PROMPT},
                {"role": "user", "content": question},
            ],
            temperature=temperature,
            timeout=30,
            max_tokens=100,
        )

        raw = resp.choices[0].message.content.strip()

        # 解析JSON
        result = json.loads(raw)

        mode = result.get("mode", "chat")
        reason = result.get("reason", "")

        # 校验mode值
        if mode not in ("compute", "chat"):
            mode = "chat"

        return True, {"mode": mode, "reason": reason}

    except json.JSONDecodeError:
        # JSON解析失败，从文本中尝试提取
        text = raw.lower()
        if "compute" in text:
            return True, {"mode": "compute", "reason": f"(从文本推断) 原始输出: {raw}"}
        return True, {"mode": "chat", "reason": f"(路由解析失败，默认chat) 原始输出: {raw}"}

    except Exception as e:
        # 路由失败，默认走chat
        return False, {"mode": "chat", "reason": f"路由器调用失败: {e}"}


def chat_answer(question, base_url, api_key, model, temperature=0.7):
    """对话模式：LLM直接回答开放性问题。

    返回 (success, answer_text)
    """
    try:
        client = OpenAI(base_url=base_url, api_key=api_key)
        resp = client.chat.completions.create(
            model=model,
            messages=[
                {
                    "role": "system",
                    "content": "你是一个知识渊博的助手，用清晰、准确、简洁的中文回答问题。如果涉及物理概念，可以适当引用公式但不需要做详细计算。",
                },
                {"role": "user", "content": question},
            ],
            temperature=temperature,
            timeout=90,
        )

        answer = resp.choices[0].message.content.strip()
        return True, answer

    except Exception as e:
        return False, f"对话模式调用失败：{e}"


def format_route_display(result):
    """格式化路由结果为白箱展示文本"""
    mode = result.get("mode", "chat")
    reason = result.get("reason", "")
    mode_label = "🔬 计算模式" if mode == "compute" else "💬 对话模式"
    return f"【路由判定】{mode_label}\n理由：{reason}"
