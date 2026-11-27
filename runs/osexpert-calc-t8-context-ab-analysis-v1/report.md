# Calc T8：完整历史与有界工作记忆最小真实对照

实际输入压缩已生效，但本轮没有提高原生分数，也没有缩短 wall clock。两组都收到完整 75 次有效响应；API 错误均重试恢复，最终都因 75 轮上限停止，属于本预算内的有效失败。

已报告输入 token 减少 96.2%（包含 cached 数量）；输出 token 增加 45.2%。任务耗时由 83.93 变为 120.16 分钟。不能把输入数量下降当作相同比例的计算或账单下降。

| 组别 | 原生分数 | 状态 | 模型请求 | 桌面记录 | 输入 token（已知） | 输出 token（已知） | usage 未知尝试 | 任务分钟 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| A-full | 0.0 | budget_exhausted | 75 | 35 | 22667467 | 66614 | 1 | 83.93 |
| B-bounded | 0.0 | budget_exhausted | 75 | 30 | 855647 | 96717 | 10 | 120.16 |

两组保持 v4 的原始题目、验证与结束协议、工具、原生评分、75 轮与重试设置；只有实际请求上下文策略不同。没有辅助模型。独立 v4 充分性复评单独保留。

## A-full

原生分项：[1.0, 0.0, 1.0, 1.0]；记忆调用 22 次（失败 3）；推理输出达到上限且无动作 1 次；HTTP {'200': 75, '503': 1}。

已知输入中 cached / uncached：21914624 / 691430。缓存 token 仍属于输入总量。准备与审计耗时 23.25 秒，已知上下文编译耗时 19.61 秒（均为 wall clock，含 I/O）；无辅助模型请求。全部工具错误：{'Desktop_Action': 5, 'Task_Memory': 3, 'Zoom_In_Tool': 2}。

另有 61413 个已报告输入 token 缺少缓存分解；不把它们记作 uncached=0。完全没有 usage 的失败尝试为 1 次。

HTTP 与响应处理约 44.94 分钟；客户端节流/退避 34.47 分钟。HTTP 阶段混合服务器排队、生成和网络，不能等同纯模型计算时间。

值/公式改变 0；隐藏行 {'Sheet1': [], 'Sheet2': []}。最终显示结论：

Native evaluation after inference: 0.0. Work ended with unverified/unfinished requirements. M is model visual judgment, P is a bounded pixel check; neither is native external scoring.
Remaining unverified: r1: In Sheet1, all cells containing the text 'N/A' are visually hidden (not visible in the table) while the cells and their underlying content are preserved and no filter is applied [Context anchors do not agree on a single translation, not every original required view has sufficient evidence]; r2: In Sheet2, every cell in the partial calendar corresponding to a Saturday or Sunday date has background color exactly #ff0000, and only those cells [proof invalidated: desktop action: Sheet1, Sheet2, workbook]; r3: Regions outside the N/A cells in Sheet1 and the weekend cells in Sheet2 remain unmodified [unassessed or invalidated requirement]; r4: The workbook Date_Budget_Variance_HideNA.xlsx is saved with the changes applied (no unsaved modifications pending) [unassessed or invalidated requirement]; g1: All 'N/A' cells in Sheet1 are visually hidden in the table while their cell content remains intact [unassessed or invalidated requirement]; g2: No cells are deleted from Sheet1 and no data filter is applied to the table [unassessed or invalidated requirement]; g3: Every weekend (Saturday & Sunday) cell of the partial calendar in Sheet2 has background color #ff0000, and no other cells do [unassessed or invalidated requirement]; g4: The workbook is saved with changes and all regions outside the targeted cells remain untouched [unassessed or invalidated requirement]

结束原因：Reached max_iterations (75) without a final answer.。可按既定预算评价本组策略：是；基础设施中断后的原生产物分数仍保留，但不能当作正常完成的质量对照。

## B-bounded

原生分项：[1.0, 1.0, 1.0, 0.0]；记忆调用 16 次（失败 6）；推理输出达到上限且无动作 8 次；HTTP {'200': 75, '503': 1, 'None': 1, '429': 8}。

已知输入中 cached / uncached：252928 / 569542。缓存 token 仍属于输入总量。准备与审计耗时 4.18 秒，已知上下文编译耗时 15.68 秒（均为 wall clock，含 I/O）；无辅助模型请求。全部工具错误：{'Task_Memory': 6, 'Desktop_Action': 4, 'Zoom_In_Tool': 2}。

另有 33177 个已报告输入 token 缺少缓存分解；不把它们记作 uncached=0。完全没有 usage 的失败尝试为 10 次。

HTTP 与响应处理约 57.51 分钟；客户端节流/退避 59.69 分钟。HTTP 阶段混合服务器排队、生成和网络，不能等同纯模型计算时间。

值/公式改变 0；隐藏行 {'Sheet1': [3, 6, 8, 9, 12, 14, 18, 19, 20, 24, 27, 32, 33], 'Sheet2': []}。最终显示结论：

Native evaluation after inference: 0.0. Work ended with unverified/unfinished requirements. M is model visual judgment, P is a bounded pixel check; neither is native external scoring.
Remaining unverified: req_sheet1_hide: In Sheet1, all rows that contain #N/A placeholder cells are hidden (non-visible) in the table; the #N/A cells themselves are not deleted and no filter is applied. [unassessed or invalidated requirement]; req_sheet2_weekend: In Sheet2's partial calendar, every cell that represents a Saturday or Sunday has background color exactly #ff0000; non-weekend cells are not red-highlighted. [unassessed or invalidated requirement]; req_save: The workbook file is saved in its original xlsx format with the applied changes. [unassessed or invalidated requirement]; req_no_touch_irrelevant: Cells/regions outside the N/A-hiding action and outside the weekend-highlighting action remain unchanged, including blank cells. [unassessed or invalidated requirement]; req_no_delete: No cell content is deleted anywhere in the workbook; no autofilter is applied in Sheet1. [unassessed or invalidated requirement]

结束原因：Reached max_iterations (75) without a final answer.。可按既定预算评价本组策略：是；基础设施中断后的原生产物分数仍保留，但不能当作正常完成的质量对照。

## 本次具体失败与推理开销

完整版把 26 处 N/A 改成白色字体，没有隐藏任何行，因此行隐藏分项失败；日历背景分项通过。有界版正确隐藏 13 行，但日历只有 27 个显式红色单元格，背景分项失败。按原生条件格式解析，有界版漏红 19 格，额外染红 ['B26', 'N28']；扩大的空白区域也保留在原生严格比较中。参考含条件格式，直接填充数量不等于完整参考。

完整版有 1 次、有界版有 8 次 API 返回仅推理内容，耗尽 4096 输出上限而没有正文或工具调用；分别消耗 4,096 / 32,768 个输出 token。这些有效响应计入同一 75 轮预算。全部计划、记忆、recall、失败和重试均纳入统计，没有辅助模型开销。

真实完整版轨迹曾出现 2 次 M 视觉检查通过，之后失效，最终 M/P 均为 0；这些来源、裁剪、锚点与像素范围已离线核对。中途的 M 不等于最终任务成功；M 语义仍由模型判断，P 只证明边界内像素，N 为推理后的原生评分。

## 实际 payload 与解释边界

每次 HTTP 尝试都有真实 prepared body 哈希和可重建清单；所有清单重新构建后校验一致。图片块、重复图片、历史快照和最近组来自真正发送的 body。失败或无效 200 的已知 usage 也纳入总量；无 usage 的失败尝试保留 unknown。

下图逐轮展示服务商实际输入 token（含图片）、本地文本估算、实际图片与快照数。两条轨迹动作不同，轮号不表示完成了同一子任务。单题、各一次、顺序执行，不能证明泛化或把时延差都归因于上下文策略。

这里有界的是实际模型输入；宿主代理仍保留完整历史供归档，尚未实现宿主内存常数占用。两组共同修复了响应流中断的重试，独立 v4 原始结果另行保留。
