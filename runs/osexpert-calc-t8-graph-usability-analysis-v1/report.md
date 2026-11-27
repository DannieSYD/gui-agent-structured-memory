# 结构化工具、图一致性与补证恢复：新版 B 对照

原生产物通过、模型 M/P 验证、任务流程正确结束分开统计。合法的范围、锚点、新鲜度拒绝不算接口故障。

| 版本 | 原生评分 | 状态 | 有效响应 | 操作批次 | 失败响应/独立轮 | 格式/参数轮 | 图/引用协调轮 | 验证未通过轮 | 输入 token | 输出 token | 正确结束 |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 前一版 B-graph | 1.0 | budget_exhausted | 75 | 19 | 34/32 | 9 | 9 | 5 | 1371226 | 81887 | False |
| 新版 B-v6 | 0.0 | budget_exhausted | 75 | 17 | 21/21 | 7 | 5 | 2 | 1090005 | 127735 | False |

已知总 token 变化 -16.2%。缓存不从输入量扣除，失败缺 usage 单列未知；规划、记忆维护、验证与 recall 均包含在同一主模型预算，没有辅助模型。

上述为正式复评。另有已公开说明的 13 请求实现回执中断尝试，未赋模型分数，完整保留。计入其开销后，全部新尝试已知 token 为 1,398,070，相对前版变化 -3.8%。

## 前一版

失败分类：{"format_json": {"responses": 1, "independent_turns": 1}, "function_batch_limit": {"responses": 3, "independent_turns": 1}, "graph_reference_selection": {"responses": 6, "independent_turns": 6}, "reference_or_operation_prerequisite": {"responses": 3, "independent_turns": 3}, "restricted_code_interface": {"responses": 4, "independent_turns": 4}, "schema_or_argument": {"responses": 2, "independent_turns": 2}, "valid_evidence_boundary_guard": {"responses": 4, "independent_turns": 4}, "valid_execution_readiness_guard": {"responses": 3, "independent_turns": 3}, "valid_semantic_review_contract_guard": {"responses": 7, "independent_turns": 7}, "zoom_parameter": {"responses": 1, "independent_turns": 1}}。

调用失败或验证未通过的独立轮次合计 37。验证操作成功但 claim 未通过仍计入拒绝统计；不能凭工具 ok=true 宣称验证成功。

原生分项 [1.0, 1.0, 1.0, 1.0]；HTTP {'200': 75}；无 usage 尝试 0；缺少缓存拆分的输入 token 44988。

主模型阶段用量：{"memory": {"attempts_with_usage": 1, "input": 9072, "output": 4096}, "decompose": {"attempts_with_usage": 3, "input": 41313, "output": 2699}, "recall": {"attempts_with_usage": 4, "input": 78110, "output": 3239}, "Desktop_Action": {"attempts_with_usage": 31, "input": 513920, "output": 29015}, "Zoom_In_Tool": {"attempts_with_usage": 6, "input": 110718, "output": 5174}, "recover": {"attempts_with_usage": 1, "input": 14030, "output": 895}, "bind_target": {"attempts_with_usage": 17, "input": 346509, "output": 18508}, "verify": {"attempts_with_usage": 9, "input": 195282, "output": 7677}, "bind_target+bind_target+bind_target": {"attempts_with_usage": 1, "input": 20555, "output": 2392}, "answer_or_reasoning_only": {"attempts_with_usage": 2, "input": 41717, "output": 8192}}。阶段按响应操作分类，不能凭 usage 精确拆分一次响应内的规划与动作 token。

流程与模型保证：{"product_native_score": 1.0, "workflow_correctly_ended": false, "explicit_terminal_control": null, "finish_receipt_count": 0, "graph_all_nodes_verified": false, "remaining_repairs": ["fix_find_na", "fix_find_values"], "final_claim_assurance": {"M": 1, "P": 0}, "agent_error": "Reached max_iterations (75) without a final answer.", "native_score_is_not_model_validation": true}。

同材料失败重提 1 次；该定义不把换了输入但仍未成功的补证都称为无效重试。

## 新版

失败分类：{"format_json": {"responses": 1, "independent_turns": 1}, "graph_information_request": {"responses": 1, "independent_turns": 1}, "graph_reference_selection": {"responses": 4, "independent_turns": 4}, "schema_or_argument": {"responses": 6, "independent_turns": 6}, "valid_evidence_or_workflow_guard": {"responses": 1, "independent_turns": 1}, "valid_semantic_review_contract_guard": {"responses": 8, "independent_turns": 8}}。

调用失败或验证未通过的独立轮次合计 23。验证操作成功但 claim 未通过仍计入拒绝统计；不能凭工具 ok=true 宣称验证成功。

原生分项 [1.0, 1.0, 0.0, 0.0]；HTTP {'200': 75, '429': 3}；无 usage 尝试 3；缺少缓存拆分的输入 token 0。

主模型阶段用量：{"answer_or_reasoning_only": {"attempts_with_usage": 20, "input": 278701, "output": 78680}, "decompose": {"attempts_with_usage": 2, "input": 20908, "output": 2510}, "recall": {"attempts_with_usage": 9, "input": 136768, "output": 7513}, "Desktop_Action": {"attempts_with_usage": 34, "input": 496376, "output": 31850}, "verify": {"attempts_with_usage": 4, "input": 68691, "output": 2835}, "bind_target": {"attempts_with_usage": 1, "input": 16856, "output": 983}, "Zoom_In_Tool": {"attempts_with_usage": 5, "input": 71705, "output": 3364}}。阶段按响应操作分类，不能凭 usage 精确拆分一次响应内的规划与动作 token。

流程与模型保证：{"product_native_score": 0.0, "workflow_correctly_ended": false, "explicit_terminal_control": null, "finish_receipt_count": 0, "graph_all_nodes_verified": false, "remaining_repairs": [], "final_claim_assurance": {"M": 1, "P": 0}, "agent_error": "Reached max_iterations (75) without a final answer.", "native_score_is_not_model_validation": true}。

同材料失败重提 0 次；该定义不把换了输入但仍未成功的补证都称为无效重试。

## 本轮没有达到可信闭环目标

正式复评仍获得完整 75 次有效模型响应，但原生产物分数由前版 1 降至 0，分项由 `[1,1,1,1]` 变为 `[1,1,0,0]`。它再次耗尽预算，没有 finish_review / DONE。第 75 轮输出了一段“部分完成”的文字，不能替代明确的结束协议。最终只有 Sheet1 子目标通过局部 M 视觉验证，P 为零，父任务及其余义务未全部通过。

13 行隐藏正确；第二张表的目标红色背景没有完成。原生有效背景比较缺少全部 44 个目标红格，没有多余红格。五个日期单元格被评测读取为数字：原格式 `m/d/yyyy` 改成 `General`。逐一复核 XLSX XML 后，原始数字序列号未变，不能说底层日期值被删除或写成了其他数值；但日期显示格式改变，原生日期/数据比较失败，任务要求仍未满足。日期审计和原始工作簿均保留。

## 机械错误有所减少，未转化成任务成功

失败响应从 34 个降至 21 个，对应独立轮次从 32 降至 21。按预先明确的分类，格式/参数类错误轮为 9→7，图/引用协调类为 9→5；两类合计为 18→12。合法的就绪、语义回顾和证据边界拒绝单列，不能统称接口故障。验证操作成功但 claim 未通过的轮次仍有 2 次，未因工具 `ok=true` 被隐藏。

新版有 19 轮仅推理内容耗尽 4096 输出 token、没有正文和动作，共 77,824 输出 token；前版为 2 轮。另有一次工具调用截断。较少的机械错误没有抵消这些预算消耗及日历操作失败。三次 HTTP 429 均恢复，因此最终停止原因是 75 轮预算，而不是重试耗尽或任务总时限。

正式复评已知 input/output 分别为 1,090,005 / 127,735，总量 1,217,740，比前版减少 16.2%；输出单项增加 56.0%。计入公开中断的 13 请求、180,330 token 后，全部新尝试已知总量 1,398,070，仅减少 3.8%。另有三次失败请求没有 usage，保持 unknown，不计为零。缓存不从输入总量扣除，没有辅助模型。正式复评约 86.3 分钟，前版约 81.5 分钟，没有时延改善。

## 三步的实际验证范围

结构化 GUI 操作确实进入实际请求；所有已发送请求均包含 `parallel_tool_calls=false`，工具入口仍整体拒绝多函数批次。正式运行未再出现受限 Python 代码错误和多工具限制错误，但仍存在参数、字段归属和图引用错误。通用提交回执修正后，未发现 `graph_committed=true` 同时声称全部任务事实未变的冲突。

第 23 轮因缺少固定目标绑定未通过，第 25 轮因证据范围不足未通过；补充完整范围证据后，第 27 轮通过 Sheet1 局部 M 检查。对应裁剪像素确实出现在第 27 轮的实际 HTTP 输入中，几何/锚点经独立复核。该 M 在后续处理第二张表时保留，但没有自动提升为父任务整体通过。

本轮没有形成已提交的语义修复子树。第 42、67 轮曾以 contradiction 回顾结果，但因未给出所需 finding 被拒；不能把“剩余 repair 节点为零”解释成问题已解决。第 67 轮关于范围输入被弄乱的公开观察仍被钉在节点中；无公开正文而仅存在于被拒工具提案中的语义信息，当前仍不等于已提交图事实。这是残余的交互和状态提交问题。

父节点已有独立证明不被子验证无端撤回、相同材料重复验证拦截、原始帧备用锚点和一次终止工具的正反例均通过离线测试；本次真实轨迹没有完整触发所有这些路径。尤其没有调用备用锚点，也没有出现明确的重复证据拦截，不能把这些功能计作本轮实测收益。流程结束接口可用不等于模型实际使用了它。

## 保留与解释边界

三步源码、差异和测试分别留档；回执冲突的首次尝试在第 13 次响应完成、下一次 HTTP 尚未发送时公开中断，其用量、原始归档和重建轨迹均保留，不赋模型零分。修正后的正式复评没有根据任务得分再改策略、补跑或挑选结果。

原任务、参考、原生评分条件、模型 alias、75 轮及输出/重试预算保留。原始 A/B、B-graph、v4 及其分析的文件清单和哈希校验通过。此次是单题、各次轨迹不同、共享服务负载不同；只能报告这次退化，不能据节点数量、较少错误或 token 下降推断整体 self-evolve 收益。


## 解释边界

- One repeated development case; no generalization or single-cause efficacy claim
- Prompt, planning/schema and termination policy change together: not pure context compression ablation
- Model judgments still supply semantic observation/goal correspondence; M/P guarantees stay bounded
- Same remote project is shared; provider load and stochastic generation remain confounds

本地文本估算不含图片开销、使用不同于 Kimi 的分词口径；服务商 usage 另列。这里只约束实际模型输入，宿主仍保留完整归档。原生通过不等于全部格式保真。
