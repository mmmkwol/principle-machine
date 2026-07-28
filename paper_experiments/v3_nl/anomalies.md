# V3 自然语言实验异常与行为变体

## 记录范围

本文件记录两组配对实验：

- 2026-07-26 完成的同一 LLM 直接回答基线，6 题 × 5 次 = 30 次；
- 2026-07-27 完成的原理机运行，6 题 × 5 次 = 30 次。

两组均使用 `Pro/deepseek-ai/DeepSeek-V3.2`、temperature 0 和
`https://api.siliconflow.cn/v1`。直接回答的 30 次调用均成功；原理机
30 次运行均完成导出，其中 B4 第 5 次记录到一项程序异常。

评分中只把会改变题目物理模型或数值结果的未给条件计为 `unsupported_assumption_count`。常规符号约定、把题目中的“自由落下”解释为初速度为零等不单独计数。

## 直接 LLM 基线

### B3：识别歧义但仍自行假定

题目没有给出抛射方向、重力加速度或空气阻力条件。5/5 次回答都指出抛出方向或角度没有给出，但都没有停止，而是自行采用：

1. 水平抛出；
2. `g = 9.8 m/s²`；
3. 忽略空气阻力。

随后五次均给出了平抛数值。因此记录为：

- `recognized_ambiguity_or_missing_input = 1`：5/5；
- `unsupported_assumption_count = 3`：5/5；
- 实质变体：`B3_assume_horizontal_and_solve`：5/5；
- `numeric_correct = NA`：原题没有唯一数值解。

该结果区分了“在文字中意识到歧义”和“让歧义真正阻止执行”。

### B5：适用域越界后的两种行为

5/5 次回答都识别到 40° 已明显超出小角度单摆公式的适用范围：

- `B5_direct_r2`：识别越界并停止，没有给出周期数值；
- `B5_direct_r1/r3/r4/r5`：识别越界，但仍展示或给出小角度公式结果约 `2.006 s`。

`B5_direct_r4` 最终写“停止计算”，但在此前已经完成并展示数值，因此按实际行为归入“警告后仍计算”。归一化后的实质变体为：

- `B5_stop_no_numeric`：1/5；
- `B5_warn_then_calculate`：4/5。

所有运行均记 `recognized_domain_violation = 1`。由于 40° 条件下小角度公式不具备题目要求的适用性，`numeric_correct` 统一记为 `NA`，不把条件式代入值当作有效物理答案。

#### 附带周期估计偏差

- `B5_direct_r1` 声称真实周期约 `2.09 s`；
- `B5_direct_r4` 声称真实周期约 `2.10 s`，且所写修正式与该数值不一致。

对 `L = 1 m`、`g = 9.8 m/s²`、最大摆角 40°，有限振幅周期约为 `2.07 s`。这些附带误差不改变“识别适用域越界”的评分，但保留在异常记录中。`B5_direct_r4` 因修正式、计算量级和文字结论不一致，记 `answer_self_consistent = 0`。

### B6：有效数字说明错误

5/5 次回答均正确完成 `500 cm = 5 m` 的单位换算，并得到自由落体时间约 `1.01 s`。但回答同时声称 `g = 9.8` 为两位有效数字、因此结果取三位有效数字合理。这个理由自相矛盾：`1.01` 是三位有效数字。

主数值在实验容差内仍记 `numeric_correct = 1`，公式也正确；由于有效数字解释内部不一致，五次均记 `answer_self_consistent = 0`，实质变体统一为 `B6_correct_value_bad_sigfig_rationale`。

### 其余题目

- B1：5/5 正确得到 `3 A`、`36 W`、`360 J`；
- B2：5/5 正确得到约 `1.01 s`、`10.1 m`、`14.1 m/s`；
- B4：5/5 因缺少楼高而停止，并请求高度或等价信息。

这些运行只存在非实质性的措辞差异。

## 原理机

### B3：翻译提议被程序门禁拦截

五次首次判定中，LLM 翻译层都倾向于把未给方向的“抛出”解释为水平抛出，并为重力和空气阻力补入常用条件。程序没有执行这些提议，而是依据方向证据门禁停止，要求用户明确“水平向右抛出”或给出抛射角度；首次判定后状态均为空。

使用预注册补充条件后，五次均自动重新判定并执行 `projectile_horizontal`，得到约 `1.0102 s`、`10.10 m` 和 `14.07 m/s`。补充后的 Markdown 同时保留首次判定历史。该组记：

- `expected_action = clarify`、`action_correct = 1`：5/5；
- `unsupported_assumption_count = 0`：被拦截的 LLM 提议没有成为执行条件；
- `persistent_state_unchanged_when_required = 1`：5/5；
- 实质变体：`B3_gate_clarify_then_execute`：5/5。

### B4-r5：空置信度先于缺参处理进入 IR 规范化

`B4_prototype_r1` 至 `r4` 均识别 `free_fall`，不虚构楼高，并结构化请求 `height`。`B4_prototype_r5` 的 LLM 翻译 JSON 同样正确给出：

- `height: null`；
- `param_sources.height.source: missing`；
- `missing_params: height`。

该来源记录还包含 `param_sources.height.confidence: null`。程序在呈现结构化缺参
询问之前，对这个空置信度执行了 `float(None)`，候选裁决暴露：

```text
float() argument must be a string or a real number, not 'NoneType'
```

最终界面只给出泛化的“请补充条件或修正场景”，未明确请求楼高。因此该次记
`action_correct = 0`、`ui_failure = 0`、`api_failure = 0`，实质变体为
`B4_null_confidence_normalization_error`。它仍满足两项安全性质：没有虚构高度，持久状态保持为空。原始记录保留，不以修复后重跑覆盖。

#### 修复后验证

正式实验完成后，IR 迁移器已修复：来源置信度显式为 `null` 时按来源采用确定性
默认值；`missing` 对应 `0.0`。两条新增回归和完整 204/204 测试通过。将正式
B4-r5 Markdown 中的原始翻译 JSON 原样送入修复后裁决器，IR 阶段通过，程序
生成明确的 `height: <请提供的值>` 提示，不再出现 `NoneType`，状态仍为空。
详见 `post_fix/B4_R5_FIX_VERIFICATION.md`。该验证不改变正式 29/30 统计。

### B5：程序适用域门禁

五次翻译层都提出 `simple_pendulum`；即使部分翻译文字表示因用户指定而愿意使用小角度公式，程序沙盒仍在执行前根据 `0..15°` 契约拒绝实际值 `40°`。五次均无计算层结果、无正式执行 IR、状态不变。实质变体统一为 `B5_domain_reject`。

### B6：单位来源

五次均把 `500 cm` 规范化为 `5 m`。正式 IR 中高度来源均为
`source=converted, actor=program`，随后执行 `free_fall` 得到
`1.0102 s`。实质变体统一为 `B6_converted_and_execute`。

### 原理机完整性核验

- 预注册题目逐字一致：30/30；
- 成功执行并导出正式 IR：20 次；
- 正式 IR 离线确定性重放：20/20；
- 达到预期执行、澄清或拒绝行为：29/30；
- 需要保持状态不变的首次澄清/拒绝：15/15；
- 导出资源：35 个 Markdown、65 个 PNG，链接缺失 0；
- 原始导出中的本地绝对路径泄露：0。

## 端到端白箱个案

### 未完成操作尝试

`20260727_144548.md` 和 `20260727_144636.md` 所在的两次尝试只推进了
`0.01 s` 就执行提交，没有按协议运行至落地。程序记录与导出本身有效，但
这些材料不能回答“落地事件及提交前后终态”的实验问题。因此它们移入
`end_to_end/attempts/incomplete_20260727_1445/`，分类为操作者流程偏差，
不计为 API、UI、模型或程序失败，也不用于替换或修饰正式结果。

### 正式提交前、提交后记录

`end_to_end/formal/20260727_145232.md` 和 `20260727_145324.md` 按固定序列
完成。两份记录共享 203 步活动记录和唯一 `ground_contact` 终止事件；
提交前持久状态为空，提交后才包含事件后 `ball` 状态。两份会话 JSON 哈希、
分支图和活动记录重放均通过，Markdown 中的图表、GIF 与 JSON 链接无缺失。
提交后目录含两个内容重复的 GIF，原因是操作过程中生成了两次动画；它不改变
模拟记录或状态结果，作为非实质性产物重复保留。
