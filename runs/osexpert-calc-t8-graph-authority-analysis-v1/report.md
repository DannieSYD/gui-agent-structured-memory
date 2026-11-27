# 任务图作为执行状态：新版 B 与旧 B

## 实际结论

新版 B 的产物通过原生四个分项，分数由旧 B 的 0 变为 1；代理仍在 75 轮结束时耗尽预算，没有完成 finish_review / DONE。图中保留两个未闭环修复节点，最终只有一个局部 M 视觉验证通过，P 为零。这里的产物得分和执行状态必须分开读取。

Sheet1 正确隐藏 13 行，未设置筛选；值和公式变化为零。Sheet2 有效红色背景 44 格，按原生条件格式解析与参考的背景样式差异为零，没有旧 B 的漏红、额外红色和空白范围背景差异。旧 B 第 45 轮的具体问题没有作为提示或坐标规则喂给新模型；新版走了不同轨迹，不能把结果解释为对同一失败现场的受控修复。

## 发现确实改变了图和计划

第 4 轮建立隐藏占位行、标红周末、保留其余内容三个目标分支。第 18 / 26 / 31 轮将查找未命中的观察写成同一图中的必需修复节点，后一个节点递归依赖前一个节点。最后一个分支改用手动选择并隐藏行，实际桌面动作随后发生。19 次成功桌面动作均有执行前图快照中的叶节点计划，未确认子节点和依赖的限制实际生效。

三个发现分别持续出现在后续 57 / 49 / 29 次真实 HTTP 输入中；对应原文已经退出近期对话窗口的见证为 55 / 47 / 27 个，没有发现未闭环时从实际工作视图丢失。旧 B 的原发现从请求 48 起已不在实际输入中。结论依据可重建 wire body 和工作视图逐项相等校验，不能仅由宿主日志仍有记录推出。

第 60 轮，手动隐藏行的修复节点使用状态版本 14 的新证据完成局部 M 检查；发现版本为 10，实际修复后的桌面版本为 14。裁剪像素与原截图一致，四个锚点和固定范围覆盖经独立复核。它仅覆盖该节点的声明范围。父节点此前的 M 结论在子节点验证修改后撤回，未由局部修复自动升级为全任务成功。第 74 轮日历验证因锚点不一致未通过；第 75 轮重新缩改已绑定目标被拒绝，边界没有被放宽。

## 仍存在的成本和限制

本轮有 34 个失败工具响应，包含解析、图协议、参数和多工具调用限制；不能把这些记成服务端 429/503。两轮仅推理内容耗尽输出上限，另有两轮工具调用截断。维护和验证显著占用相同的 75 轮预算。四次 recall 均由活动节点缺失信息驱动并链接回节点，但没有辅助模型替代这些开销。

已知输入 token 为 1,371,226，比旧 B 增加 60.3%；输出 81,887，减少 15.3%。任务耗时约 81.5 分钟，旧 B 约 120.2 分钟；本轮 HTTP 全部 200，旧 B 有十次最终恢复的失败尝试。客户端节流和后端负载不同，不能把时间下降归因于图机制。缺失 usage 或缓存分解仍单列 unknown。

逐轮最高本地文本估算 23,753 token，服务商输入 25,558 token（含图片、分词口径不同）；实际图片最多 2 张、快照标记始终 1 个。宿主仍保留完整历史。有界的是模型输入，不能宣称宿主内存恒定。

原生评分未覆盖完整格式保真。输入与新版产物仍有 302 处非背景样式表示差异；旧 B 有同样 302 处及额外一处对齐差异。样本包括字体 family 默认值、对齐默认值和边框颜色表示变化，见 non_background_style_samples.json；未额外做无操作保存对照，不能证明它们均无视觉影响或完全归因于保存转换。原生评分和范围均未修改。

语义分类、原始目标完整提取、目标与截图的对应关系仍由模型判断。图中不少中间验证及修正成本说明这一版还不能稳定地自行闭环。没有环境检查点恢复，没有把记忆回退当作桌面恢复。本次是单题、各一次；提示、规划字段和结束协议共同变化，不能据此推断总体 self-evolve 收益。


| 版本 | 结束状态 | 原生分数 | 原生分项 | 有效响应 | 桌面步骤 | 已知输入 token | 已知输出 token | usage 未知尝试 | 分钟 |
|---|---|---|---|---|---|---|---|---|---|
| B-bounded | budget_exhausted | 0.0 | [1.0, 1.0, 1.0, 0.0] | 75 | 30 | 855647 | 96717 | 10 | 120.16 |
| B-graph | budget_exhausted | 1.0 | [1.0, 1.0, 1.0, 1.0] | 75 | 19 | 1371226 | 81887 | 0 | 81.54 |

实际语义修复更新 3 次；修复范围验证闭环 1 次。语义发现的原对话退出近期窗口后，实际 HTTP 输入仍包含该发现的见证 129 个。这里只报告实际发生的链路；未发生的功能不算实测成功。

原始目标和所有原始分数保留。工具执行成功不等于语义成功；子节点局部验证不替代父节点原范围验证。M 为模型视觉判断，P 仅限像素命题，原生 N 在推理后执行。程序不能独立解释任意语义发现。重规划没有恢复环境。

## B-bounded

HTTP：{'200': 75, '503': 1, 'None': 1, '429': 8}；工具失败：{'Task_Memory': 6, 'Desktop_Action': 4, 'Zoom_In_Tool': 2}；记忆操作：{'recall': 5, 'decompose': 4, 'bind_target': 4, 'focus': 2, 'inspect': 1}。

主模型各阶段用量：{"recall+decompose": {"attempts_with_usage": 1, "input": 6373, "output": 1368}, "recall": {"attempts_with_usage": 5, "input": 51751, "output": 1950}, "decompose": {"attempts_with_usage": 4, "input": 36780, "output": 3658}, "bind_target": {"attempts_with_usage": 4, "input": 49058, "output": 8033}, "Desktop_Action": {"attempts_with_usage": 34, "input": 383587, "output": 29049}, "Zoom_In_Tool": {"attempts_with_usage": 14, "input": 171868, "output": 14316}, "answer_or_reasoning_only": {"attempts_with_usage": 8, "input": 97281, "output": 32768}, "recall+Desktop_Action": {"attempts_with_usage": 1, "input": 11979, "output": 259}, "focus": {"attempts_with_usage": 2, "input": 25174, "output": 1168}, "inspect": {"attempts_with_usage": 1, "input": 11700, "output": 115}, "Zoom_In_Tool+Zoom_In_Tool": {"attempts_with_usage": 1, "input": 10096, "output": 4033}}。没有辅助模型；维护与 recall 使用同一主模型预算。

阶段按该次响应的工具操作归类；一次响应内的规划与动作 token 无法由服务商 usage 精确拆分，不另行估造。

轨迹中所有失败工具响应（含解析失败、未知工具和图协议拒绝）：18；分类 {'Task_Memory:multiple_tool_calls_not_allowed': 3, 'Task_Memory:retryable_memory_protocol': 6, 'Desktop_Action:retryable_desktop_protocol': 4, 'Zoom_In_Tool:tool_execution_error': 2, 'Desktop_Action:multiple_tool_calls_not_allowed': 1, 'Zoom_In_Tool:multiple_tool_calls_not_allowed': 2}。截断工具调用轮次：[]。

已知 cached / uncached 输入：252928 / 569542；另有 33177 输入 token 缺少缓存拆分。失败缺 usage 保留未知，不计为零。

结束原因：Reached max_iterations (75) without a final answer.。最终模型侧结论：Native evaluation after inference: 0.0. Work ended with unverified/unfinished requirements. M is model visual judgment, P is a bounded pixel check; neither is native external scoring.
Remaining unverified: req_sheet1_hide: In Sheet1, all rows that contain #N/A placeholder cells are hidden (non-visible) in the table; the #N/A cells themselves are not deleted and no filter is applied. [unassessed or invalidated requirement]; req_sheet2_weekend: In Sheet2's partial calendar, every cell that represents a Saturday or Sunday has background color exactly #ff0000; non-weekend cells are not red-highlighted. [unassessed or invalidated requirement]; req_save: The workbook file is saved in its original xlsx format with the applied changes. [unassessed or invalidated requirement]; req_no_touch_irrelevant: Cells/regions outside the N/A-hiding action and outside the weekend-highlighting action remain unchanged, including blank cells. [unassessed or invalidated requirement]; req_no_delete: No cell content is deleted anywhere in the workbook; no autofilter is applied in Sheet1. [unassessed or invalidated requirement]

## B-graph

HTTP：{'200': 75}；工具失败：{'Graph_Protocol_Error': 18, 'Desktop_Action': 4, 'Task_Memory': 7, 'Zoom_In_Tool': 1}；记忆操作：{'decompose': 1, 'recall': 4, 'bind_target': 11, 'verify': 9}。

主模型各阶段用量：{"memory": {"attempts_with_usage": 1, "input": 9072, "output": 4096}, "decompose": {"attempts_with_usage": 3, "input": 41313, "output": 2699}, "recall": {"attempts_with_usage": 4, "input": 78110, "output": 3239}, "Desktop_Action": {"attempts_with_usage": 31, "input": 513920, "output": 29015}, "Zoom_In_Tool": {"attempts_with_usage": 6, "input": 110718, "output": 5174}, "recover": {"attempts_with_usage": 1, "input": 14030, "output": 895}, "bind_target": {"attempts_with_usage": 17, "input": 346509, "output": 18508}, "verify": {"attempts_with_usage": 9, "input": 195282, "output": 7677}, "bind_target+bind_target+bind_target": {"attempts_with_usage": 1, "input": 20555, "output": 2392}, "answer_or_reasoning_only": {"attempts_with_usage": 2, "input": 41717, "output": 8192}}。没有辅助模型；维护与 recall 使用同一主模型预算。

阶段按该次响应的工具操作归类；一次响应内的规划与动作 token 无法由服务商 usage 精确拆分，不另行估造。

轨迹中所有失败工具响应（含解析失败、未知工具和图协议拒绝）：34；分类 {'Task_Memory:invalid_tool_arguments_json': 1, 'Task_Memory:retryable_graph_protocol': 9, 'Desktop_Action:retryable_desktop_protocol': 4, 'Desktop_Action:retryable_graph_protocol': 8, 'Zoom_In_Tool:retryable_graph_protocol': 1, 'Task_Memory:retryable_memory_protocol': 7, 'Task_Memory:multiple_tool_calls_not_allowed': 3, 'Zoom_In_Tool:tool_execution_error': 1}。截断工具调用轮次：[1, 65]。

已知 cached / uncached 输入：419840 / 906398；另有 44988 输入 token 缺少缓存拆分。失败缺 usage 保留未知，不计为零。

结束原因：Reached max_iterations (75) without a final answer.。最终模型侧结论：Native evaluation after inference: 1.0. Work ended with unverified/unfinished requirements. M is model visual judgment, P is a bounded pixel check; neither is native external scoring.
Remaining unverified: req1: In Sheet1, every cell containing the temporary placeholder 'N/A' is hidden in the table (no longer visibly displayed), while no cell contents are deleted and no filter is applied; all underlying cell data remain. [proof invalidated: child verification revised]; req2: In Sheet2, every calendar cell whose date is a Saturday or a Sunday has cell background color exactly red #ff0000. [unassessed or invalidated requirement]; req3: No regions outside the required edits are modified, including blank regions; all other cell values and formatting remain unchanged. [unassessed or invalidated requirement]; req4: The workbook file is saved so the completed edits persist. [unassessed or invalidated requirement]; goal: Hide all temporary N/A placeholder entries in Sheet1 without deleting cell contents and without applying any filter [proof invalidated: child verification revised]; goal: Highlight every Saturday and Sunday cell in the Sheet2 partial calendar with cell background color red #ff0000 [Context anchors do not agree on a single translation, not every original required view has sufficient evidence]; goal: Leave all irrelevant regions (including blank areas) untouched and save the workbook so the required edits persist [unassessed or invalidated requirement]; goal: Locate all placeholder #N/A cells in Sheet1 (they display '#N/A', not literal 'N/A') and hide them [proof invalidated: child verification revised]; goal: Locate all #N/A error placeholder cells in Sheet1 using Values search mode and hide them [proof invalidated: child verification revised]
Unresolved goal review/dependencies: [{"node_id": "task", "issues": ["child requirements remain unconfirmed", "root original-goal review is missing or incomplete"]}, {"node_id": "sheet1_hide", "issues": ["child requirements remain unconfirmed"]}, {"node_id": "fix_find_na", "issues": ["child requirements remain unconfirmed"]}]
Open graph repair/review nodes: {"repairs": ["fix_find_na", "fix_find_values"], "reviews": ["task", "sheet1_hide", "sheet2_weekend", "fix_find_na", "fix_find_values"]}

## 解释边界

- One repeated development case; no generalization or single-cause efficacy claim
- Prompt, planning/schema and termination policy change together: not pure context compression ablation
- Model judgments still supply semantic observation/goal correspondence; M/P guarantees stay bounded
- Same remote project is shared; provider load and stochastic generation remain confounds

旧编译器继承的末尾提示把过去错误称为历史；开放图节点仍明确保留并约束执行，本轮未中途改动提示。宿主仍保留完整历史，只有模型输入受限。已知输入 token 包含缓存，不能直接当作账单或计算量下降。
