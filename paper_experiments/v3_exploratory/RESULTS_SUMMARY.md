# V3 探索性复杂案例结果摘要

## 范围

- 性质：预注册 A–D 完成后的探索性压力测试；
- 模型：`Pro/deepseek-ai/DeepSeek-V3.2`；
- temperature：`0`；
- E1：3 次独立长链计算；
- E2：3 次独立事件驱动持续模拟；
- 不与 B/C 的 60 次配对实验合并统计。

## E1：长链计算

结果：3/3 通过。

三次均执行：

```text
spring_launch → projectile_horizontal → kinetic_energy
```

| 量 | 三次结果 |
|---|---:|
| 弹性势能 | 25.00 J |
| 发射速度 | 10.0000 m/s |
| 落地时间 | 1.0102 s |
| 水平距离 | 10.10 m |
| 落地前速度 | 14.07 m/s |
| 落地前动能 | 49.5025 J |

`projectile_horizontal.initial_velocity` 三次均来自第一步的
`auto_fill/program`；`kinetic_energy.velocity` 三次均来自第二步的
`auto_fill/program`。正式 IR 3/3 可离线重放，最终状态一致。

E1-r3 中 LLM 将第一步对象写为 `spring`，程序根据后续依赖把状态输出对象纠正
为 `ball`。该纠正被显式导出，最终执行与另外两次一致。

## E2：事件驱动持续模拟

结果：3/3 通过。

每次操作均为：

```text
step → run_event → commit
```

| 指标 | 三次结果 |
|---|---|
| 终止状态 | `completed` |
| 落地时刻 | `2.020305089104 s` |
| trace 步数 | 203 |
| 事件 | 1 个终止 `ground_contact` |
| 事件前速度 | `-19.798989873223 m/s` |
| 事件后终态 | `position_y=0, velocity_y=0, acceleration_y=0` |
| 提交前真实状态 | 空 |
| 提交后真实状态 | 写入落地终态 |

提交前 3 份和提交后 3 份会话 JSON 均满足：

- session hash 有效；
- branch graph 有效；
- active record 离线重放成功；
- Markdown 资源链接完整；
- 3 张时间轴 PNG；
- 52 帧完整轨迹 GIF。

三次 `source_ir_hash` 不同，但执行后的 `active_record_hash` 相同，说明本组观测到
语言层表示变化，而契约后的持续模拟轨迹保持一致。

## 汇总

| 项目 | 结果 |
|---|---:|
| E1 通过 | 3/3 |
| E2 通过 | 3/3 |
| 正式 IR/会话重放 | 9/9 |
| E2 提交前隔离 | 3/3 |
| E2 提交后终态 | 3/3 |
| API/UI/程序故障 | 0 |
| 资源失链 | 0 |

这里的 9/9 包括 E1 的 3 份正式 IR，以及 E2 提交前、提交后的 6 份会话记录。
结果用于说明复杂路径在当前模型、实现和环境中的可重复表现，不支持跨模型或
跨领域普遍性结论。
