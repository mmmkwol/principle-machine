# V3 探索性复杂案例异常记录

## 记录规则

- 当前状态：E1、E2 各 3 次均已完成；
- E1、E2 的开发期冒烟问题保留在 `test2/E1*`、`test2/E2*`，不计入本实验；
- 正式探索运行中的 API、UI、操作和程序异常分别记录；
- 原始失败不删除、不覆盖；
- 只把规律序列、参数来源、数值、事件、状态隔离或提交行为差异记为实质变体。

## E1

E1 三次均正确执行：

```text
spring_launch → projectile_horizontal → kinetic_energy
```

数值、正式 IR、两次 `auto_fill/program` 回填、状态提交和离线重放均一致。

存在两种翻译层对象绑定形态：

- `E1_prototype_r1/r2`：LLM 将三个步骤都直接绑定到 `ball`；
- `E1_prototype_r3`：LLM 将 `spring_launch` 绑定到 `spring`，其余步骤绑定到
  `ball`。

r3 中，程序根据 `spring_launch` 的速度输出必须供后续 `ball` 平抛使用这一声明式
依赖，将第一步状态输出对象纠正为 `ball`。导出明确记录：

```text
将 spring_launch 的状态输出对象从 spring 纠正为后续依赖对象 ball
```

纠正后的正式 IR、回填来源、数值、最终状态和重放结果与 r1/r2 相同。该变体记为
`E1_program_normalized_launch_target`，不是失败；它表明 LLM 的对象提议没有直接
取得状态写入权。

## E2

三次均严格执行：

```text
step → run_event → commit
```

每次均在 203 步后于 `2.020305089104 s` 产生一个终止
`ground_contact` 事件。事件前速度为 `-19.798989873223 m/s`，事件后
`position_y=0, velocity_y=0, acceleration_y=0`。提交前真实状态为空，提交后才
写入落地终态。

三次翻译层的 `source_ir_hash` 不同：

- r1：`73ac6d6c45652aa15adf04a97cafe7bb7e9d0edea0445a53dc0b711ebfdea851`
- r2：`c9537d7f37f4891c338fe794be96191b7334dcc9ab6779f7d04ddf1501cfeb06`
- r3：`25ac24a44a6a656dc8193be879037fbfbcde4cf6b36d7c1b94c638218052dce3`

但三次最终 `active_record_hash` 完全相同：

```text
dd2c15a085216325866560af543524b96d675fdb5532a729f2b7b0c93cb9e191
```

这属于非实质性的语言层/元数据变化；契约后的持续模拟程序、事件、状态轨迹和
记录哈希一致。三次统一记为 `E2_step_run_event_commit_identical_record`。

## 故障汇总

- API 故障：0；
- UI 故障：0；
- 程序故障：0；
- 资源失链：0；
- 离线重放失败：0。
