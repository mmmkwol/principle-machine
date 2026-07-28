# 原理机 IR v1

`yuanli.ir/v1` 是自然语言理解层与确定性执行层之间的正式契约。它不是 LLM 的思维链，也不是公式计算结果；它描述“程序准备依据哪些事实、估计、假设、对象、关系和参数执行哪些公式”。

机器可读 JSON Schema 位于 `schemas/translation_ir_v1.schema.json`，语义验证器位于 `ir_model.py`。

## 边界原则

+- LLM 当前只需输出简单的 `yuanli.ir/v0` 翻译 JSON。
+- 程序负责 v0→v1 迁移、单位补充、量纲绑定、对象类型推断和来源规范化。
+- v1 验证失败时不得进入公式引擎。
+- 公式引擎仍使用现有 `formula/params` 接口，由 `to_execution_data()` 适配。
+- 相同 v1 IR、代码版本和依赖版本必须可重放。
+
+## 顶层结构
+
+```json
+{
+  "ir_version": "yuanli.ir/v1",
+  "intent": "solve",
+  "persistent": true,
+  "program": [],
+  "world": {"objects": {}, "relations": []},
+  "knowledge": {"facts": [], "estimates": [], "assumptions": []},
+  "missing_params": [],
+  "metadata": {}
+}
+```
+
+## 数值绑定
+
+每个公式参数和对象属性都使用绑定对象：
+
+```json
+{
+  "value": 10,
+  "unit": "m/s",
+  "dimension": "velocity",
+  "provenance": {
+    "source": "explicit",
+    "actor": "user",
+    "note": "用户明确给出",
+    "confidence": 1.0
+  }
+}
+```
+
+`source` 描述产生方式，`actor` 描述责任主体。`observed_at` 是可选的外部观察时间；迁移器不会为了填时间而引入非确定性当前时间。
+
+支持的来源包括：
+
+- `explicit`、`user_corrected`：用户事实；
+- `converted`：程序单位换算；
+- `state_machine`、`calc_log`：已存在的确定性状态或计算；
+- `auto_fill`、`program`：程序推导；
+- `estimated`：模型或参考表估计，必须有置信度；
+- `missing`：缺失，不得伪装成事实。
+
+## 事实、估计与假设
+
+- `knowledge.facts`：用户确认、程序换算、状态机或已验证计算所得内容；
+- `knowledge.estimates`：依赖典型值、语言推断或参考表的参数；
+- `knowledge.assumptions`：模型适用前提，如“忽略空气阻力”。
+
+三个区域不可混用。验证器拒绝把 `estimated` 放进事实区。
+
+## 对象与关系
+
+对象类型目前包括 `generic`、`rigid_body`、`person`、`surface`、`spring`、`celestial_body`、`fluid`、`gas`、`circuit`、`thermal_body`、`system` 和 `container`。
+
+关系目前包括 `on`、`inside`、`contains`、`connected_to`、`attached_to`、`touching`、`supported_by`、`part_of`、`near`、`above` 和 `below`。关系端点必须引用已存在对象。
+
+对象类型当前主要服务于结构验证；公式适用对象能力将在“公式升级为规律”阶段接入前置条件。
+
+## 单位与量纲
+
+v1 同时记录公式声明的单位和程序映射的量纲。例如：
+
+```text
+kg    → mass
+m/s   → velocity
+m/s²  → acceleration
+N     → force
+J     → energy
+Pa    → pressure
+```
+
+修改单位却不修改量纲、或把质量单位绑定给速度参数，都会被验证器拒绝。当前版本进行严格同单位校验；自动单位换算仍在翻译/参数解析层完成。
+
+## 保存、迁移和重放
+
+```powershell
+# 将旧翻译 JSON 迁移为带哈希的 v1 文档
+python run_record.py migrate-ir old.json scene.yuanli.json
+
+# 不调用 LLM，直接重放已保存文档
+python run_record.py replay-ir scene.yuanli.json
+```
+
+保存文档包含 `document_version`、规范 IR 和 `ir_hash`。加载时必须验证哈希和 IR 语义。哈希用于发现意外修改，不等同于数字签名。
+
+## 版本策略
+
+- 缺少 `ir_version` 的旧翻译 JSON 按 `yuanli.ir/v0` 处理；
+- `yuanli.ir/v0` 只能通过确定性迁移进入 v1；
+- v1 文档直接深拷贝并重新验证；
+- 未知未来版本显式失败，禁止猜测性降级；
+- 破坏性变更必须增加迁移函数或升级主版本。
