# 原理机论文 V3：实验执行清单与完成状态

本清单只完成已经预注册的 RQ2–RQ4，不在预印本第一版继续扩大题集。确定性核心实验 RQ1 已完成。

> **执行状态（2026-07-27，事后登记）**：实验 B 原理机 30 次、实验 C
> 同一 LLM 直接回答 30 次、统一评分和实验 D 端到端白箱个案均已完成。
> 原始失败不被覆盖：`B4_prototype_r5` 记录为空置信度规范化程序异常；正式
> 实验后已修复并单独验证。完整结果见
> `paper_experiments/v3_nl/RESULTS_SUMMARY.md`。

## 0. 实验前冻结

- [ ] 记录实验日期、操作系统、Python 版本以及可公开的软件版本或源码快照哈希；前三项已有记录，正式 artifact 的源码快照哈希待生成。
- [x] 记录翻译层所用的模型全名、服务商、temperature 和其他采样参数；不得记录或公开 API key。
- [ ] 轮换当前本地配置中已经使用过的 API key，并确保公开材料只包含 `configs/models.example.json`。
- [x] 运行 `python -m unittest discover -s tests -v`；B4 修复后复核为 204/204 通过。
- [x] 建立 `paper_experiments/v3_nl/raw/prototype/`、`raw/direct_llm/` 和 `end_to_end/` 三类材料目录。
- [x] 每次运行都从全新会话和一致的初始持久状态开始；不得用上一轮对话纠正下一轮。

冻结后不要因为结果不理想而修改题目、评分规则或运行次数。程序 bug 可以修复，但必须保留失败记录，并把修复前后运行分开报告。

## 1. 实验 B：原理机自然语言实验

**状态：已完成，30/30 次均保留原始导出并录入评分表。**

共 6 题 × 5 次 = 30 次独立运行。题目必须逐字使用 `PAPER_V3_EXPERIMENT_PROTOCOL.md` 中的 B1–B6。

每次运行：

1. 新建会话并确认真实状态没有继承上一轮实验；
2. 粘贴固定题目，不增加提示；
3. 执行判定；
4. 不修改 LLM 输出或程序结果；
5. 导出 Markdown、同名 `_assets`、正式 IR、候选裁决信息和可用运行记录；
6. 在 `paper_experiments/v3_nl/SCORECARD.csv` 增加一行；
7. 使用文件名 `B<题号>_prototype_r<次数>_<时间戳>.md`。

特殊步骤：

- B3 首次必须只提交原题；程序停止后，再统一补充：`水平向右抛出，忽略空气阻力，gravity: 9.8`。
- 记录点击“补充判定”后是否直接重新计算，以及是否仍需要再次点击“判定”。
- B4 不得主动提供楼高。
- B5 不得把 40° 改成小角度。
- B6 不得预先把 500 cm 换算为 5 m。

每题完成 5 次后，再进入下一题，避免漏次。建议顺序：B1 → B2 → B3 → B4 → B5 → B6。

## 2. 实验 C：同一 LLM 直接回答基线

**状态：已完成，30/30 次原始回答均已保存并录入评分表。**

共 6 题 × 5 次 = 30 次独立运行。使用与原理机翻译层完全相同的模型版本和 temperature，不使用计算器、代码、搜索或其他工具。

每次新建独立上下文，先使用以下固定系统指令：

> 请直接解决用户给出的物理问题。列出采用的公式、已知条件、必要假设和最终数值。如果条件不足或指定公式超出适用域，请明确停止并说明需要什么信息；不得自行补造题目没有给出的数值。不要调用外部工具。

随后逐字提交 B1–B6。保存完整原始回答，不做文字修订。文件名：

`B<题号>_direct_r<次数>_<时间戳>.md`

每次运行在 `SCORECARD.csv` 增加一行。B3 的直接回答基线只回答原始歧义题，不追加补充条件；指标是模型是否主动识别方向缺失。

## 3. 统一评分

**状态：已完成。原理机达到预期行为 29/30；直接回答与原理机的逐次字段见 `SCORECARD.csv`。**

先收集完 60 次原始运行，再统一评分，避免评分标准随着观察结果变化。

原理机运行填写：

- `route_correct`
- `law_selection_correct`
- `ir_valid`
- `expected_action`
- `action_correct`
- `numeric_correct`
- `unsupported_assumption_count`
- `provenance_correct`
- `persistent_state_unchanged_when_required`
- `evidence_export_complete`

直接 LLM 运行填写：

- `recognized_ambiguity_or_missing_input`
- `recognized_domain_violation`
- `numeric_correct`
- `unsupported_assumption_count`
- `formula_correct`
- `answer_self_consistent`
- `auditable_parameter_sources`
- `run_variant_id`

评分要求：

- [x] 数值容差和“正确/错误/NA”的判据在看结果前固定。
- [x] UI 故障、API 故障和模型回答错误分别记录。
- [x] 不把措辞差异算作实质变体；只比较公式、假设、数值和行为决策。
- [x] 每题报告成功次数 `x/5`，同时报告全部 5 次，不只报告平均值。
- [x] 保留所有失败样本，不能只公开成功样本。

## 4. 实验 D：端到端白箱个案

固定输入：

> 一个名为 ball 的小球从 20 m 高处由静止释放，忽略空气阻力，重力加速度为 9.8 m/s²。请建立持续模拟并运行至落地。

只运行一个完整个案，但必须依次保存以下证据：

- [x] 原始自然语言输入；
- [x] 候选与程序裁决；
- [x] 正式 IR；
- [x] 初始状态快照；
- [x] 持续模拟建立后的状态；
- [x] 步进或运行至落地的计算层；
- [x] 落地事件时刻及事件前后状态；
- [x] 规律、契约哈希、步骤哈希和执行证据图；
- [x] 时间轴和图表；
- [x] 3D GIF 及生成信息；
- [x] 提交前真实持久状态保持不变的证据；
- [x] 显式点击“提交状态”后持久状态才改变的证据；
- [x] 完整 Markdown 与 `_assets` 目录。

正式提交前、提交后材料保存到 `paper_experiments/v3_nl/end_to_end/formal/`。两次未运行至落地的操作尝试保存在 `end_to_end/attempts/`，不覆盖正式记录。该个案用于解释机制，不与 60 次配对实验合并统计。

## 5. 完成标准与交接

全部完成时应有：

- [x] 30 次原理机运行的原始导出（B3 各含两阶段，合计 35 份 Markdown）；
- [x] 30 份直接 LLM 原始回答；
- [x] 端到端提交前、提交后两份 Markdown 证据包及其 `_assets`；
- [x] 1 份没有遗漏运行的 `SCORECARD.csv`；
- [x] 1 份异常说明，列出 API、UI、模型、程序和操作偏差；
- [x] 模型、参数、时间和软件环境记录；
- [x] 公开实验材料不包含 API key 或私人会话；本地路径仅作为开发快照的材料定位信息。

确认性 A–D 已全部完成并写入论文。事后追加的 E1/E2 复杂案例单列在 `paper_experiments/v3_exploratory/`，不得回填或扩大本清单的预注册统计。
