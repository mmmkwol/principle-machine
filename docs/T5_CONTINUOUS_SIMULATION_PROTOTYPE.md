# T5：持续状态模拟原型

## 定位

这是原始路线 T5 的提前原型，让原理机从“给定条件后计算一个结果”进入“从当前状态持续推进未来状态”。它没有替换既有模块，而是增加第三种明确职责：

| 层 | 回答的问题 | 模块 |
| --- | --- | --- |
| 公式计算 | 已知量对应什么结果？ | `formula_engine.py` |
| 过程查询 | 已知过程在任意时刻是什么状态？ | `evolution.py`、`timeline.py` |
| 正向模拟 | 当前状态在规律作用下下一步如何变化？ | `simulation.py` |

## 模拟循环

```text
当前 StateSnapshot
→ 读取 ActiveProcess 与确定性事件队列
→ 所有对象从同一 RK4 子阶段快照收集并计算 DerivativeLaw
→ 按 LawCompositionContract 解析同字段导数贡献与约束写入冲突
→ RK4 推进固定时间步
→ 应用 ConstraintLaw
→ 检测 EventRule 是否越过零点
→ 解析时间直接命中，其他事件二分定位
→ 执行离散 transition
→ 按 PhaseBoundaryContract 校验连续量与允许突变量
→ 原子提交全部对象或整步失败
→ 记录规律、变化量、事件、前后状态和哈希
→ 下一步
```

LLM 不参与以上任何步骤。

## 桌面端白箱观察与可视化

持续模拟建立时，计算层显示积分器、会话固定步长、活动规律、阶段和初始状态，但不提前计算终点。显式推进后，计算层按操作累计显示推进区间、积分步数、请求/实际步长范围、对象状态差分、事件定位证据和末步哈希。

当前活动分支的逐步 trace 通过 `simulation_observer.py` 转换为只读 `Timeline` 视图。普通判定继续使用解析公式时间轴；持续模拟的时间轴、图表和 3D GIF 则读取当前分支 trace。该转换不修改模拟状态，也不把分段数值轨迹冒充为解析解。

桌面端会记录图表和 3D 动画的生成时间、数据源、总时长与文件大小。导出 Markdown 时，`report_export.py` 把当前图表和本轮成功生成的动画复制到同名 `_assets` 目录，并使用相对链接写入报告；若存在持续模拟会话，还会同时导出 `simulation_session.json`，保存完整 trace、事件前后状态、规律/分支契约与会话、记录和步骤哈希。本机临时路径不会进入可公开报告。

翻译结果进入候选裁决前会执行最小证据规范化：未限定模拟时长表述为“未设置 duration”，不会在正式 IR 中制造 `null` 可选字段；用户明确给出的零初速度保留为事实，不再重复列为假设。

## 核心契约

### `StateSnapshot`（T5.1）

正式版本为 `yuanli.state-snapshot/v1`，包含模拟时钟、对象属性、对象关系、逐属性来源、运行状态、步编号和程序元数据。所有参与计算的对象属性必须是有限数值。旧的无版本 `SimulationState` 可向前迁移；未知版本会被拒绝。

运行状态只有：

- `running`
- `paused`
- `completed`

### `ActiveProcess`（T5.2）

正式版本为 `yuanli.active-process/v1`。每个持续过程明确保存过程 ID、规律及其契约引用、作用对象、参数、起始时刻、所属阶段和机器可读终止条件。阶段切换或终止事件发生时，旧过程进入 `process_log`，新阶段建立新的活动过程。

### 确定性事件队列（T5.3）

`DeterministicEventQueue` 统一登记定时事件和状态条件事件。定时事件按触发时间、优先级、事件 ID 和对象 ID 稳定排序；状态条件事件仍在每个积分区间内检测并二分定位。队列快照随步骤与运行记录保存，选择次序不依赖 LLM。

### `DerivativeLaw`

描述连续规律，返回状态量的一阶导数。例如自由落体：

```text
d(position_y)/dt = velocity_y
d(velocity_y)/dt = -gravity
```

多个规律作用于同一状态量时，导数贡献由程序相加。

### `ConstraintLaw`

将积分结果投影到合法或派生状态，例如同步合速度、加速度和简谐运动能量。约束产生的修改可进入步骤记录。

### `EventRule`

以带方向的零点条件描述事件，并用 transition 表示离散跃迁。例如接触地面：

```text
condition = position_y
direction = -1
transition = position_y→0, velocity→0, ground_contact→true
```

有解析事件时间时直接命中；否则在时间步内进行确定性二分定位，避免穿透后才处理。

### `PhaseBoundaryContract`（T5.5）

正式版本为 `yuanli.phase-boundary/v1`。所有带 `next_phase` 的阶段切换事件必须显式声明：

- `continuous_fields`：同一事件时刻前后必须保持连续的 `objects.<object_id>.<field>` 路径；
- `allowed_discontinuities`：允许由事件跃迁或新阶段约束离散修改的路径；
- `tolerance`：判定数值连续性的有限非负容差。

内核先把状态积分到事件点，再在临时状态上执行 transition 和新阶段约束，最后比较同一时刻的前后快照。连续量变化或任何未声明突变都会在运行态提交前抛出错误，因此不会留下半完成的阶段切换。校验结果、实际观察到的突变量和契约原文写入事件记录与单步哈希；事件队列快照也携带契约。

首个多阶段基准已经声明：接触地面时位置连续、速度允许突变；最高点切换时位置、速度和加速度均连续；最终接触时位置连续、速度与加速度允许突变。

### `ConcurrentUpdateContract`（T5.6）

正式版本为 `yuanli.concurrent-update/v1`，封闭声明参与一次模拟的完整对象集合，并固定三个执行边界：

- `clock=global`：所有对象共享一个模拟时间；
- `read_mode=stage_snapshot`：同一 RK4 子阶段的每条规律读取同一状态快照的独立副本，求值顺序不能泄漏到其他对象；
- `commit_mode=atomic`：全部对象计算和边界校验成功后才提交整步，任一对象失败则时间、状态、轨迹和事件记录均不推进。

每步白箱记录包含契约、统一的起止时刻，以及按稳定对象 ID 排序的 `object_updates`。模拟程序和会话状态也暴露同一契约，记录重放会逐步比较这些字段。

`coupled_pair` 是首个双对象基准：对象 A 满足 `da/dt=b`，对象 B 满足 `db/dt=-a`。两条规律必须在每个 RK4 子阶段读取同一快照；该基准同时覆盖双对象推进、非整步时长截断和完整重放。

### `LawCompositionContract`（T5.7）

正式版本为 `yuanli.law-composition/v1`，把此前隐式的导数相加和约束覆盖改为封闭、可重放的程序契约：

- `derivative_combiners`：当多个规律写入同一 `objects.<object_id>.<field>` 导数时，必须为该路径显式声明 `sum`；未声明冲突立即拒绝；
- `constraint_order`：声明约束的唯一稳定顺序，调用方传入顺序不影响结果；
- `constraint_overrides`：默认禁止多个约束写同一路径，只有实际写入链与声明链完全一致时才允许有序覆盖。

规律按 `law_id/object_id` 稳定排序，每条规律的贡献、合成器和最终导数都会进入步骤记录。约束记录包含实际写入路径；允许的覆盖链进入冲突解析记录。任何未声明冲突都发生在 T5.6 原子提交之前，因此整步状态、时间、事件和轨迹保持不变。

`force_balance` 是首个组合基准：驱动规律和反向规律分别贡献速度导数，契约用 `sum` 得到净加速度；两个派生约束按声明链写入加速度字段。该基准覆盖组合结果、稳定顺序、覆盖治理与完整重放。

### `StateBranchContract`（T5.8）

正式版本为 `yuanli.state-branch/v1`。根分支与每个预测分支都保存完整、可哈希的谱系契约：

- `branch_id`、`parent_branch_id` 与无环 `ancestry`；
- `fork_time`、`fork_step_index` 和 `fork_trace_length`；
- 分叉时父轨迹的 SHA-256 与基态快照 SHA-256；
- `isolation_mode=snapshot_copy`，保证父子状态、事件、过程和轨迹深拷贝隔离；
- `commit_policy=explicit_only`，任何分支都只能通过显式会话提交修改真实状态。

分叉后的步骤记录携带分支 ID 与契约哈希，子分支导出仍可从共同前缀精确重放。会话维护 `yuanli.branch-graph/v1` 分支图，并在导出前验证父节点存在、祖先链闭合、共同轨迹前缀哈希、基态哈希和分叉时刻；篡改谱系会阻止导出。显式提交记录绑定分支契约哈希。

### `PredictionQuery` / `PredictionResult`（T5.9）

统一预测查询正式版本为 `yuanli.prediction-query/v1`，支持三种绝对时间查询：

- `state_at`：查询指定未来时刻的对象状态；
- `events_until`：查询当前时刻至目标时刻之间的事件；
- `next_event`：在给定时间上界内定位并停在第一个事件。

查询可以选择对象和字段，也可以要求返回完整新增轨迹。每次查询从当前源分支建立确定命名的临时 T5.8 快照分支，在其上复用 `simulate_until`、事件队列、阶段边界和冲突治理；查询结束后会复验源分支运行指纹，确保状态、时间、事件、过程、轨迹和分支契约均未改变。

统一结果版本为 `yuanli.prediction-result/v1`，包含查询原文、源分支及状态哈希、临时预测分支契约、结果状态、字段值和来源、事件、终止原因、轨迹哈希、快照哈希和结果总哈希。`terminated_before_target` 明确区分“目标时刻已到达”和“系统更早终止”。会话管理器保存预测审计历史并随会话导出。

```python
result = engine.predict({
    "version": "yuanli.prediction-query/v1",
    "query_id": "where-at-2s",
    "kind": "state_at",
    "target_time": 2.0,
    "object_ids": ["ball"],
    "fields": {"ball": ["position_y", "velocity_y"]},
    "include_trace": False
})
```

### `CausalQuery` / `CausalResult`（T5.10）

因果查询正式版本为 `yuanli.causal-query/v1`。它只读取已提交到当前分支白箱轨迹中的证据，不推进模拟、不建立预测分支，也不调用 LLM：

- `state_change`：以步号、对象和字段定位一次状态变化，连接导数规律、活动过程、合成决议、约束写入和事件跃迁；
- `event`：以事件 ID 和从零开始的发生序号定位事件，连接条件穿越、活动规律/过程、阶段切换和边界校验；
- `process`：以过程 ID 定位活动或已结束过程，连接规律身份、活动步骤和终止事件。

统一结果版本为 `yuanli.causal-result/v1`。结果包含源分支契约哈希、状态/轨迹/运行指纹、根节点、稳定排序且去重的节点与边、摘要和结果总哈希。相同源记录与相同查询得到完全相同的结果；查询结束后内核复验运行指纹，意外修改源状态会直接失败。会话管理器保存因果查询审计历史并随会话导出。

```python
result = engine.causal_query({
    "version": "yuanli.causal-query/v1",
    "query_id": "why-velocity-changed",
    "kind": "state_change",
    "step_index": 10,
    "object_id": "ball",
    "field_name": "velocity_y",
    "event_id": None,
    "occurrence": 0,
    "process_id": None
})
```

## 首批持续规律

- 自由落体；
- 水平/斜向抛体；
- 一维匀加速运动；
- 一维简谐运动。
- 双对象耦合状态基准。
- 多规律合力与约束覆盖基准。

`simulation_adapter.py` 可把已经验证和解析的旧执行数据或正式 IR 转换为这些模拟程序。适配器不调用 LLM，也不猜测模拟时长；简谐运动没有显式 `duration` 时会拒绝执行。

## 暂停、分支和提交

```python
from simulation import make_free_fall

engine = make_free_fall(20, dt=0.1)
engine.step()
engine.pause()
engine.resume()

branch = engine.fork("what_if")
branch.run_for(0.5)

report = branch.simulate_until(2.0)  # 绝对模拟时刻
```

`branch.branch` 现在是正式的 `StateBranchContract`；仍支持按键读取，以兼容早期原型调用方。

模拟器不会自动修改会话的 `PhysicsStateMachine`。只有显式调用：

```python
engine.commit_to_state_machine(state_machine)
```

才会提交当前模拟状态。预测分支默认保持隔离。

## T4.1 主流程闭环

正式 IR 支持 `intent=simulate` 及可选 `simulation` 配置：

```json
{
  "intent": "simulate",
  "persistent": false,
  "simulation": {
    "dt": 0.01,
    "duration": 5,
    "formula_index": 0,
    "auto_run": false
  }
}
```

程序会强制模拟意图不持久化，并拒绝 `auto_run=true`。core 只准备 `SimulationSessionManager`，不先计算公式端点；推进和提交必须由用户显式触发。

当用户文本含有明确的持续模拟请求时，程序规则可以覆盖 LLM 将其误分为聊天的路由结果，保证模拟请求一定进入 IR 验证，而不是由路由模型决定是否执行程序边界。

事件可以通过 `next_phase` 切换当前 `SimulationPhase`。单次反弹基准已经覆盖下落、反弹上升、最高点和再次下落三个阶段，每次阶段切换都会先通过 T5.5 边界校验，再写入白箱步骤记录。

`convergence_report()` 使用同一模拟程序和多个固定步长运行，报告相对最细步长的状态误差和时间误差。该报告用于区分“程序可确定性重放”和“数值离散误差足够小”这两个不同命题。

## 重放与白箱记录

`simulate_until(t)` 是 T5.4 的事件驱动推进接口：步长不会越过已知定时事件；状态事件在步内精确定位；终止事件早于目标时刻时明确返回 `reached_target=false`。

每一步记录：

- 请求步长与实际步长；
- 前后时间和完整状态；
- 实际生效的规律及导数；
- 活动过程与事件队列快照；
- 各对象状态变化量；
- 触发的事件、条件值和跃迁前后状态；
- 单步 SHA-256 哈希。

完整记录使用 `yuanli.simulation-record/v2`，包含模拟程序、分支来源、活动/已结束过程、事件队列、轨迹、事件、终态及总哈希。`replay_record()` 按原步长序列重新计算并逐步比较，而不是简单信任保存的终态；旧 `v1` 记录通过明确的字段投影继续重放，不会被静默改写。

## 确定性边界

在代码版本、模拟程序、配置和浮点运行环境相同的前提下，同一程序产生完全相同的轨迹记录。T5 v1 固定使用 RK4，并在每一步按配置的小数位数规范化。

数值积分仍是近似计算。确定性表示“同输入得到同输出”，不表示任意步长都具有足够精度。事件时间容差和步长必须成为实验报告的一部分。

## 当前限制

- 当前只适配四类连续运动规律；
- 已有多对象同步和规律冲突治理，但尚无正式的多物体接触与碰撞响应网络；
- 非终止事件发生后，本步在事件点结束，剩余时间由下一步继续；
- Qt 已有基础模拟控制页；分支创建/切换和轨迹图形化仍主要通过程序接口完成；
- 尚未实现自适应步长；T5 v1 有意固定 RK4 和步长以优先保证可复现性；
- 当前是独立模拟会话，尚未由程序自动从复杂多公式链生成完整事件网络。
- 预测查询只从当前分支时刻向未来推进；历史状态变化、事件和过程的解释由只读因果查询承担。
