# V3 exploratory stress cases

本目录保存预注册 A–D 实验完成后的探索性复杂案例，不与
`paper_experiments/v3_nl/SCORECARD.csv` 的 60 次配对实验合并统计。

状态：

- E1 长链计算：3/3 完成并通过；
- E2 事件驱动持续模拟重复性：3/3 完成并通过；
- 固定题面、操作顺序和评分标准：`EXPERIMENT_PROTOCOL.md`；
- 环境：`environment.md`；
- 逐次评分：`SCORECARD.csv`；
- 可读结果：`RESULTS_SUMMARY.md`；
- 异常和修复：`anomalies.md`。

原始导出布局：

```text
raw/prototype/
  E1/
    r1/
    r2/
    r3/
  E2/
    r1/
    r2/
    r3/
```

每个 `rN` 必须从全新会话和空持久状态开始。原理机导出的时间戳文件名及同名
`_assets` 保持不变，不人工修改原始 Markdown、JSON、PNG 或 GIF。

此前位于 `test2/E1*` 和 `test2/E2*` 的材料是开发期冒烟与修复验证，不复制到
本目录，也不计入 E1/E2 的三次探索性运行。
