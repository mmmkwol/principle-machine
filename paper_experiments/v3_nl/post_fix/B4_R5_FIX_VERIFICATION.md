# B4-r5 修复后验证

## 性质

这是 2026-07-27 正式实验完成后的修复验证，不是新增正式运行，也不替换
`B4_prototype_r5`。正式评分继续保留 `action_correct = 0`，原理机总体结果继续为
29/30。

## 原始失败

原始记录：

`raw/prototype/B4/r5/20260727_125714.md`

LLM 输出正确包含：

- `params.height: null`；
- `param_sources.height.source: missing`；
- `param_sources.height.confidence: null`；
- `missing_params: height`。

旧版 IR 迁移器对显式存在但值为 `null` 的 `confidence` 直接执行
`float(None)`，使 IR 阶段在结构化缺参提示生成前失败。异常不是自由落体公式对
`height` 执行数值计算导致的。

## 修复

`ir_model.make_provenance` 现在先按来源确定默认置信度，再处理显式 `null`：

- `explicit/converted/program/...`：`1.0`；
- `estimated`：`0.5`；
- `missing/unknown`：`0.0`。

非空但不可转换的畸形置信度仍显式失败，不会被静默接受。

## 自动测试

新增两项回归：

- `test_null_confidence_uses_deterministic_source_default`；
- `test_null_confidence_missing_height_keeps_structured_prompt`。

完整测试：

```text
Ran 204 tests in 3.325s
OK
```

## 原始 JSON 离线复验

从正式失败 Markdown 中直接提取“LLM 翻译 JSON（程序规范化前）”，不修改内容，
送入修复后的候选裁决器，得到：

```text
status = rejected
ir_stage = passed
has_missing_params = true
contains_NoneType = false
state_empty = true
```

生成的用户提示明确包含：

```text
• height（下落高度（米）……）
填写格式示例：height: <请提供的值>
```

这表明修复后的程序会因为高度缺失而停止并请求高度，不会计算、不会虚构楼高，
也不会修改持久状态。
