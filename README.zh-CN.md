# 原理机（Principle Machine）

[English](README.md) | **中文**

原理机是一个以**显式、可执行规律**为计算内核的神经—符号世界模拟原型。它尝试解决大语言模型“有经验、无原理”的问题：LLM 负责理解自然语言和生成结构化候选，程序负责参数解析、公式计算、状态更新和过程演化。

论文：田源，*Principles as Dynamics: A Program-Governed World Simulation Prototype*，
[DOI: 10.5281/zenodo.21622085](https://doi.org/10.5281/zenodo.21622085)。

软件存档：[DOI: 10.5281/zenodo.21623899](https://doi.org/10.5281/zenodo.21623899)。

> **让语言模型解释世界，让程序决定世界如何演化。**

## 看一次完整运行

下面的案例从一条自然语言要求开始：让小球以 `10 m/s` 的水平速度从
`5 m` 高处向右抛出，忽略空气阻力，并持续模拟至接触地面。

LLM 先提出结构化解释；程序随后检查正式 IR、对象类型、输入、前置条件和
可执行规律契约，再建立隔离的持续模拟会话。右侧计算层显示的不是事后生成
的解释文案，而是真实程序轨迹：单步积分、事件驱动推进、事件前后状态、步骤
哈希以及显式状态提交。

![原理机桌面端中的平抛白箱执行过程](docs/assets/readme/white-box-execution.png)

程序把落地事件定位在 `t = 1.01015 s`、`x = 10.1015 m`。小球在接触地面
**之前**的速度为 `14.0712 m/s`；随后终止性的 `ground_contact` 事件将
事件后速度置为零。因此速度曲线末端的不连续变化来自显式事件跃迁，而不是
数值误差。

<p align="center">
  <img src="docs/assets/readme/projectile-trajectory.png" width="49%" alt="从五米高处到接触地面的确定性平抛轨迹">
  <img src="docs/assets/readme/projectile-3d.gif" width="49%" alt="由平抛持续模拟轨迹驱动的三维观察层动画">
</p>

这里的三维视图是由确定性时间轴驱动、可以替换的**观察层**，不是通用三维
物理引擎。

完整导出证据：

- [20 m 自由落体持续模拟记录](sample/20260728_074448.md)：203 个轨迹步骤、
  一个终止事件、显式提交和可重放会话；
- [平抛持续模拟记录](sample/20260728_074806.md)：包含参数来源、事件定位、
  状态与轨迹哈希，以及打包后的可视化资源。

### 它为什么不只是“让 LLM 调一个公式”

- **不对称的计算权威**：LLM 可以提出语义解释，但不能选择无效物理模型、
  推进模拟状态或把预测直接提交为事实。
- **可执行规律契约**：规律声明输入、输出、单位、适用对象、前置条件、数值
  适用域、状态映射、不变量、后置条件、版本和契约哈希。
- **事务化状态**：候选验算、失败公式链、假设和预测分支不能静默修改持久
  世界状态；持续模拟必须显式提交。
- **执行证据**：结果可以追溯到正式 IR、参数来源、规律版本、状态差分、
  事件、哈希和离线重放。

## 快速开始

推荐 Python 3.12，最低需要 Python 3.10。

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -r requirements.lock
Copy-Item configs\models.example.json configs\models.json
python ui_qt.py
```

自然语言入口需要在 `configs/models.json` 中填写兼容 OpenAI
Chat Completions 的服务地址和 API Key。确定性测试、IR 重放和核心复现实验
不需要 LLM 或网络。

## 设计原则

1. **LLM 与程序各守边界**：LLM 不承担数值计算，程序不猜测自然语言意图。
2. **确定性**：给定同一份完整结构化 IR，程序计算结果应完全可重放。
3. **白箱化**：公式、参数、参数来源、计算步骤、状态变化和退化路径应可查看。
4. **程序主导**：任何写入世界状态的数值最终都应受到程序规则约束。
5. **事实与假设隔离**：假设性推演不得污染持久世界状态。

当前版本主要覆盖常用物理公式，已经具备对象状态机、计算日志、部分链式计算、连续演化函数、时间线、绘图和三维动画。它仍是研究原型，不应被用于安全关键或高风险决策。

## 系统边界

```text
用户自然语言
  → LLM 路由与候选生成（1–3个互斥解释）
  → 程序候选裁决（IR / 前置条件 / 对象 / 输入 / 沙盒）
  → 唯一合法解释，或歧义时请求用户确认
  → 参数解析
  → 公式引擎（确定性计算）
  → 状态机 / 演化函数 / 时间线
  → 程序结论
  → LLM 自然语言渲染（表达层）
```

可复现性分为两层：

- **程序层可复现**：相同 IR、代码版本和依赖版本产生相同计算结果。
- **端到端可复现**：自然语言到 IR 仍受模型、提示词和采样参数影响，不能与程序层确定性混为一谈。

## 目录说明

```text
formula_engine.py       公式注册与确定性计算
law_model.py            T4 可执行规律统一契约
law_executors.py        确定性规律执行器
law_registry.py         规律适用域、条件、状态映射与检查注册表
physics_reference.py    人体、材质和常见物体参考值
param_resolver.py       语义标签到确定性数值
llm_client.py           LLM 翻译与结果渲染
router.py               计算/对话路由
state_machine.py        对象状态与计算日志
evolution.py            连续演化函数
timeline.py             Phase/Event 时间线
core.py                 主业务流程
candidate_engine.py      多候选展开、约束检查、沙盒验算与确定性裁决
simulation.py            T5 持续模拟原型、固定步进、事件、分支与重放
simulation_adapter.py    已验证公式/IR 到持续模拟程序的确定性适配
simulation_session.py    显式模拟会话、分支、提交和步长收敛报告
ui_qt.py                Qt 桌面界面
run_record.py           结构化运行记录与离线 IR 重放
tests/                   无网络确定性测试
tests/fixtures/          固定结构化测试语料
```

## 依赖说明

`requirements.in` 记录直接依赖，`requirements.lock` 固定当前基线版本。更新依赖时应先运行测试，再更新锁文件和运行记录中的环境信息。

## 许可证

- 程序源代码：GNU General Public License v3.0 only（`GPL-3.0-only`），见 `LICENSE`；
- `paper_experiments/` 与 Markdown 研究文档：Creative Commons Attribution 4.0 International（`CC BY 4.0`），见 `LICENSE-DATA`；
- 详细适用范围见 `LICENSE_SCOPE.md`；
- 第三方依赖不随源码包再分发，仍受各自许可证约束，见 `THIRD_PARTY_NOTICES.md`。

## 模型配置与密钥

复制模板后填写自己的模型服务配置：

```powershell
Copy-Item configs\models.example.json configs\models.json
```

`configs/models.json` 已加入 `.gitignore`。不要提交真实 API 密钥；如果密钥曾出现在公开仓库或日志中，应立即在服务商控制台撤销并更换。

## 时间轴、计算层与 3D

- 普通判定使用公式结果构造解析时间轴；计算完成后自动生成速度、位置、轨迹和阶段图。
- 持续模拟使用当前活动分支的确定性 trace 构造独立时间轴；每次 `step`、`run_event` 或 `run_complete` 后自动刷新。
- 持续模拟的计算层会累计显示积分器、推进区间、步数、活动规律、状态差分、事件定位和步骤哈希；建立会话本身不会执行积分。
- “3D动画”始终使用当前界面数据源：普通判定读取解析时间轴，持续模拟读取当前活动分支 trace。动画输出为 GIF，需要 `matplotlib`、`numpy` 和 `Pillow`。
- 导出 MD 时会创建同名 `<时间戳>_assets` 目录，复制当前时间轴 PNG 和本轮成功生成的 3D GIF；若存在持续模拟会话，还会写入可重放的 `simulation_session.json`（完整 trace、事件、规律/分支契约与哈希）。报告只记录打包后的相对链接、总时长、生成时间和文件大小，不公开本机临时路径。
- `commit` 是持续模拟写入真实状态的唯一入口；绘图和动画只读取轨迹，不改变模拟或真实状态。

## 测试

核心测试只使用 Python 标准库，不调用 LLM，也不需要 GUI：

```powershell
python -m unittest discover -s tests -v
```

固定语料位于 `tests/fixtures/baseline_cases.json`，覆盖单公式计算、多公式链、假设性非持久化、已发生事件持久化、状态机导入导出、时间线查询，以及结构化记录与 IR 重放。

测试比较结构化数值结果，不比较容易因文案调整而变化的自然语言描述。

## 结构化运行记录

`run_record.py` 提供两个基础能力：

1. 对完整 IR 进行不调用 LLM 的离线重放；
2. 将输入、环境、IR、结果和哈希写入 JSONL。

```powershell
python run_record.py replay tests\fixtures\baseline_cases.json --case free_fall_20m
python run_record.py replay tests\fixtures\baseline_cases.json --case free_fall_20m --record
```

记录默认写入 `run_records/YYYY-MM-DD.jsonl`。运行记录可能包含用户输入，因此默认不纳入版本控制。`record_hash` 用于检查记录内容是否被修改；它不是安全签名。

## 正式中间表示（IR）

所有计算型翻译结果都会由程序迁移并验证为 `yuanli.ir/v1`，其中显式区分公式程序、对象、关系、事实、估计、假设、单位、量纲和来源。验证失败的 IR 不会进入公式引擎。

详细契约见 `docs/IR_V1.md`，机器可读 Schema 位于 `schemas/translation_ir_v1.schema.json`。

```powershell
python run_record.py migrate-ir examples\free_fall_v0.json free_fall.yuanli.json
python run_record.py replay-ir free_fall.yuanli.json
```

## 状态字段契约

世界状态使用 `velocity` 表示一维标量速度，使用 `vx`/`vy` 表示二维速度分量。公式内部可以保留 `final_velocity`、`v_final` 等领域命名，但写入状态机时会映射为规范字段。旧状态文件在导入时自动迁移。详见 `CHANGELOG.md`。

公式链采用事务执行：场景初态、链式计算和时间线先写入工作副本，全部成功后才提交；失败则回滚。假设推演不会修改真实状态。

## 多候选程序裁决

语义明确时，翻译层仍可输出单一解释；确有歧义时，LLM 最多提出三个互斥候选。程序分别在克隆状态中检查 IR、机器可读前置条件、对象类型、输入可满足性并真实调用公式引擎验算。

只有一个合法候选时才执行；多个候选产生不同预测时，程序停止并请用户选择。多个候选输出严格相同时，才按稳定评分和候选编号确定性选择。用户确认候选后程序直接复核，不让 LLM 再次选择。

详细协议见 `docs/T3_CANDIDATE_ADJUDICATION.md`。

## 可执行规律与持续状态模拟

原始路线 T4 新增 `LawDefinition`：统一声明输入、输出、对象类型、前置条件、可执行数值域、近似、状态映射、执行器、不变量和后置条件。现有公式引擎继续作为 `DeterministicFormulaExecutor` 的计算内核；当前 34/34 条公式均已完成原生迁移，不再使用 `legacy_compatibility`。

原始路线 T5 的持续模拟内核提供 `yuanli.simulation/v1`。T5.1–T5.10 已全部落地并通过正式目录 204/204 总回归：状态快照、活动过程、确定性事件队列、事件驱动推进、阶段边界、多对象原子更新、规律冲突治理、状态分支、统一预测查询和只读因果查询均已进入内核。

模拟适配器只接受完成 T4 原生迁移的规律，并在模拟程序和每一步记录中保存规律版本及契约哈希；重放时如果规律契约发生变化，程序会明确拒绝。

首批基准场景包括自由落体、抛体、匀加速和简谐运动。模拟支持暂停、继续、分支、显式提交、逐步哈希记录和离线重放。预测分支不会自动写入真实 `PhysicsStateMachine`。

T5 原型已把 `simulate` 意图接入正式 IR 和主流程：程序只建立隔离会话，不先计算端点；桌面端“持续模拟”页提供步进、下一事件、运行完成、暂停、继续、提交和丢弃。只有“提交状态”会修改真实世界。

```python
from simulation import make_free_fall

engine = make_free_fall(20, dt=0.1)
report = engine.simulate_until(1.0)
record = engine.export_record()
```

规律契约见 `docs/T4_EXECUTABLE_LAWS.md`；持续模拟设计见 `docs/T5_CONTINUOUS_SIMULATION_PROTOTYPE.md`。机器可读 Schema 位于 `schemas/`，覆盖模拟程序、状态快照、活动过程、阶段边界、并发更新、规律合成、状态分支、预测查询/结果和因果查询/结果。

原始 T0–T7 的完成度见 `docs/ROADMAP_T0_T7_STATUS.md`。

## 论文 V3.3 与可复现实验

论文 V3.3 将本项目界定为“程序治理的显式规律世界模拟原型”：LLM 提出结构化候选，程序负责契约检查、规律执行、状态提交与可重放证据，不把语言模型的文本判断当作物理真值。正文不使用内部 T0–T7 开发编号，而以权威分离、规律动力学和认识论事务三条可检验论证组织系统贡献。

- 论文正文：`docs/PAPER_DRAFT_V3.md`
- 贡献与主张边界：`docs/PAPER_V3_CLAIMS_AND_SCOPE.md`
- 实验协议：`docs/PAPER_V3_EXPERIMENT_PROTOCOL.md`
- 确认性实验完成状态：`docs/PAPER_V3_EXPERIMENT_TASKS.md`
- 自然语言与端到端结果：`paper_experiments/v3_nl/RESULTS_SUMMARY.md`
- 探索性复杂案例：`paper_experiments/v3_exploratory/RESULTS_SUMMARY.md`

无需 LLM 或 GUI 即可复现核心数值、步长收敛、重复确定性和记录重放实验：

```powershell
python paper_v3_experiments.py --output-dir paper_experiments\v3_core --repeats 10
```

运行结果写入 `paper_experiments/v3_core/`，包括机器可读 JSON、指标 CSV 和论文可读 Markdown 摘要。确认性 A–D 已完成：自然语言边界测试和同一 LLM 直接回答基线各 30 次，端到端白箱个案保存提交前、提交后两套证据。E1/E2 各 3 次复杂路径测试作为事后探索材料单列，不并入预注册统计。

## 当前研究限制

- 自然语言到候选集合仍由 LLM 生成，端到端结果不具有程序层同等的确定性。
- 34 条规律均已有机器可执行对象限制和数值适用域；自然语言场景冲突仍只对高频互斥场景提供专门谓词。
- 状态字段命名和跨公式契约仍需进一步统一。
- 时间线和 T5 模拟器尚未统一成复杂多物体事件网络。
- T5 原型当前只适配四类连续运动，尚无多物体接触、碰撞响应、自适应步长和统一力图。
- 参考表估计值不是物理定律，必须与用户显式值和程序计算值区分。
- 当前规律库只覆盖有限的理想化模型及其适用条件。

## 基线变更规则

修改公式、状态字段或重放语义时，应同时：

1. 添加或更新对应测试；
2. 说明是 bug 修复、契约迁移还是规律变化；
3. 保留旧 IR 的迁移方法，或明确报告不兼容；
4. 运行完整测试；
5. 不用修改期望值的方式掩盖未解释的行为变化。
