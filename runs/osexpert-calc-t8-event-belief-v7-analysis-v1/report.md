# 事件日志与异常更新：v7 对照 v6

原生产物通过、模型 M/P 验证、任务流程正确结束分开统计。合法的范围、锚点、新鲜度拒绝不算接口故障。

| 版本 | 原生评分 | 状态 | 有效响应 | 操作批次 | 失败响应/独立轮 | 格式/参数轮 | 图/引用协调轮 | 验证未通过轮 | 输入 token | 输出 token | 正确结束 |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 前一版 B-v6 | 0.0 | budget_exhausted | 75 | 17 | 21/21 | 7 | 5 | 2 | 1090005 | 127735 | False |
| 新版 B-v7 | 0.0 | budget_exhausted | 75 | 29 | 20/20 | 12 | 3 | 2 | 1068660 | 88391 | False |

已知总 token 变化 -5.0%。缓存不从输入量扣除，失败缺 usage 单列未知；规划、记忆维护、验证与 recall 均包含在同一主模型预算，没有辅助模型。

本轮 v7 只有一次正式尝试，没有中断后重跑。全部 API 尝试、失败和未知用量均保留。

## 前一版

失败分类：{"format_json": {"responses": 1, "independent_turns": 1}, "graph_information_request": {"responses": 1, "independent_turns": 1}, "graph_reference_selection": {"responses": 4, "independent_turns": 4}, "schema_or_argument": {"responses": 6, "independent_turns": 6}, "valid_evidence_or_workflow_guard": {"responses": 1, "independent_turns": 1}, "valid_semantic_review_contract_guard": {"responses": 8, "independent_turns": 8}}。

调用失败或验证未通过的独立轮次合计 23。验证操作成功但 claim 未通过仍计入拒绝统计；不能凭工具 ok=true 宣称验证成功。

原生分项 [1.0, 1.0, 0.0, 0.0]；HTTP {'200': 75, '429': 3}；无 usage 尝试 3；缺少缓存拆分的输入 token 0。

主模型阶段用量：{"answer_or_reasoning_only": {"attempts_with_usage": 20, "input": 278701, "output": 78680}, "decompose": {"attempts_with_usage": 2, "input": 20908, "output": 2510}, "recall": {"attempts_with_usage": 9, "input": 136768, "output": 7513}, "Desktop_Action": {"attempts_with_usage": 34, "input": 496376, "output": 31850}, "verify": {"attempts_with_usage": 4, "input": 68691, "output": 2835}, "bind_target": {"attempts_with_usage": 1, "input": 16856, "output": 983}, "Zoom_In_Tool": {"attempts_with_usage": 5, "input": 71705, "output": 3364}}。阶段按响应操作分类，不能凭 usage 精确拆分一次响应内的规划与动作 token。

流程与模型保证：{"product_native_score": 0.0, "workflow_correctly_ended": false, "explicit_terminal_control": null, "finish_receipt_count": 0, "graph_all_nodes_verified": false, "finish_reviews": [], "terminal_qualification": null, "remaining_repairs": [], "final_claim_assurance": {"M": 1, "P": 0}, "agent_error": "Reached max_iterations (75) without a final answer.", "native_score_is_not_model_validation": true}。

同材料失败重提 0 次；该定义不把换了输入但仍未成功的补证都称为无效重试。

## 新版

失败分类：{"graph_consistency_guard": {"responses": 1, "independent_turns": 1}, "graph_reference_selection": {"responses": 1, "independent_turns": 1}, "reference_or_operation_prerequisite": {"responses": 2, "independent_turns": 2}, "schema_or_argument": {"responses": 12, "independent_turns": 12}, "valid_evidence_or_workflow_guard": {"responses": 3, "independent_turns": 3}, "valid_execution_readiness_guard": {"responses": 1, "independent_turns": 1}}。

调用失败或验证未通过的独立轮次合计 22。验证操作成功但 claim 未通过仍计入拒绝统计；不能凭工具 ok=true 宣称验证成功。

原生分项 [1.0, 1.0, 1.0, 0.0]；HTTP {'200': 75}；无 usage 尝试 0；缺少缓存拆分的输入 token 44666。

主模型阶段用量：{"answer_or_reasoning_only": {"attempts_with_usage": 5, "input": 68619, "output": 20480}, "decompose": {"attempts_with_usage": 3, "input": 30248, "output": 3552}, "Zoom_In_Tool": {"attempts_with_usage": 12, "input": 173435, "output": 10837}, "Desktop_Action": {"attempts_with_usage": 42, "input": 616259, "output": 43902}, "verify": {"attempts_with_usage": 6, "input": 78944, "output": 4616}, "recall": {"attempts_with_usage": 5, "input": 73388, "output": 3732}, "bind_target": {"attempts_with_usage": 2, "input": 27767, "output": 1272}}。阶段按响应操作分类，不能凭 usage 精确拆分一次响应内的规划与动作 token。

流程与模型保证：{"product_native_score": 0.0, "workflow_correctly_ended": false, "explicit_terminal_control": null, "finish_receipt_count": 0, "graph_all_nodes_verified": false, "finish_reviews": [], "terminal_qualification": null, "remaining_repairs": [], "final_claim_assurance": {"M": 0, "P": 0}, "agent_error": "Reached max_iterations (75) without a final answer.", "native_score_is_not_model_validation": true}。

同材料失败重提 1 次；该定义不把换了输入但仍未成功的补证都称为无效重试。

## 结果：仍未通过，日期数据保持正确

本轮实际协议为 `event-belief-graph-v7`。75 次模型响应全部 HTTP 200，没有重试和 usage 未知请求；正式运行 88.6 分钟，比 v6 的 86.3 分钟略长。原生分项从 `[1,1,0,0]` 变成 `[1,1,1,0]`，总体仍为 0。原生四项要求全部通过，不按三项通过折算任务成功率。

13 行隐藏准确，没有应用筛选，也没有单元格数据变化。原始 188 个日期单元格的值和日期表示均保持；v6 中五个日期格式改成 General 的问题本轮没有发生。

第二张表实际有 44 个红格，其中 34 个位置正确，10 个位置错误、另漏掉 10 个目标格。例如 D14（2022-08-12，周五）被涂红，D16（2022-08-14，周日）未涂红。原生有效背景比较还保留全部空白区域/使用范围差异，没有放宽评分规则。

另外，原始文件的 I35 没有背景色，产物 I35 为黄色。最后一轮却把它描述成“预先存在、保留未改”的黄色格；该说法与原始工作簿不符。`input_fill_audit` 单列原件与产物的直接背景差异。非背景样式仍有 303 处表示差异，不能据数据相同宣称完整格式保真。

## 图状态与结束协议仍有缺口

第 38 轮经过绑定和正确图像 recall 后，Sheet1 子目标获得一次局部 M 支持。对应裁剪像素确实进入该轮实际 HTTP 输入，几何、锚点和全部目标像素经独立核对。此前第 33、36 轮工具操作成功、claim 未通过的两次尝试仍计为未通过验证。

随后第 39 轮以 `write_scope=['*']` 切换工作表，该证明被置为过期，后续没有重新完成验证。29 个实际桌面操作全部记在 `hide_na_rows` 节点；模型处理日历时一直没有切换到已声明的 `highlight_weekends` 节点。默认沿用活动节点减少了必填字段，也容许语义任务与图归属偏离。写入范围是模型声明，系统没有自动识别哪次 GUI 操作真正改动了哪张表。

第 22 轮提议记录“只选中 9/13 行”的 finding，同时仍在它的父节点执行动作，触发未完成子节点守卫，整个事务被拒。该 finding 没有进入权威事件日志；后续没有重新提交。最终零个 repair 节点不能解释为全部修复，发现到关闭延迟没有合法样本。

第 75 轮请求 `DONE`，`stop_reason='complete'`，并声称任务已完成；它没有先补齐过期/未验证的要求。守卫正确拒绝了结束请求。最终没有成功的 finish receipt，也没有实际执行 DONE；五项要求仍未确认，M/P 的有效末态计数均为零。未发生以原生评分回填模型证明或自动关闭任务。

## 交互与用量

失败工具响应/涉及轮次为 20/20，v6 为 21/21。格式/参数类轮次反而由 7 增至 12：六次 write_scope 缺失/为空、三次按键名 Escape/Return/Enter 不受支持，以及 source、缩放坐标、missing_information 各一次。图/引用协调轮为 5→3。原始拒绝均保留，合法证据和结束守卫单列；不能把全部拒绝归为 API 故障。

只有推理、无正文和工具调用且耗尽 4096 输出 token 的响应由 19 轮降至 5 轮；没有截断的工具调用。全部已知输入/输出为 1,068,660 / 88,391，总量 1,157,051，比 v6 正式复评减少 5.0%。本轮只有一次尝试，全部成本均纳入；比较分母为 v6 正式复评，v6 的早期中断调试成本仍保留在旧报告。

75 次请求的输入/输出 usage 均已知，但四次请求缺少缓存拆分，对应 44,666 个输入 token。已知缓存输入 327,168，已知未缓存输入 696,826；缓存不从输入总量扣除。没有辅助模型，规划、recall、验证均消耗同一 75 轮。

API HTTP/响应处理约 45.1 分钟，主动配额节流等待约 40.0 分钟。没有 API 重试；原始 `retry_wait_seconds` 字段包含非 HTTP 的 pacing 等时间，不能把这 40 分钟称为后端重试等待。

## 事件日志和报告口径

406 个事件的序号、哈希链和归约后状态校验通过。一个可丢弃的最终 checkpoint 对应可按需回看的历史事件状态；没有把 406 记成 406 份物理快照。独立核对使用事件日志作为权威，兼容诊断的三个 claim 记录均与已提交事件匹配。没有通过恢复日志重新执行桌面动作。

通用 runner 的旧 reference 计数仍读取 v6 路径，因此原始 summary 写着零。原始 summary 不修改；本报告从 v7 的真实 `derived/` 路径核对出四次 reference 读取、四个裁剪，实际读取 text/image、没有 Mermaid。75 个实际请求体和源消息归档已还原并校验；图片峰值 3、快照标记 1、最近工具组 2，文本估算峰值 17,743 token，服务商 prompt 峰值 20,650（含图片且分词口径不同）。

已有 v7 实现没有在运行中修改。本次只增加独立 runner 及离线接入测试，33 项测试通过，Ruff 检查通过。旧 A/B、v4、B-graph、v6 原始记录和分析校验不变。本轮提供了更接近目标的产物，但仍没有任务成功或验证闭环，单题结果不能证明总体收益。


## 解释边界

- One repeated development case; no generalization or single-cause efficacy claim
- Prompt, planning/schema and termination policy change together: not pure context compression ablation
- Model judgments still supply semantic observation/goal correspondence; M/P guarantees stay bounded
- Same remote project is shared; provider load and stochastic generation remain confounds

本地文本估算不含图片开销、使用不同于 Kimi 的分词口径；服务商 usage 另列。这里只约束实际模型输入，宿主仍保留完整归档。原生通过不等于全部格式保真。
