# Calc T8：v4 证据充分性修复与独立复评

原生分数：1.0；状态：inference_error；分项：[1.0, 1.0, 1.0, 1.0]。

文件产物的原生评分与完整 rollout 结果分开记录。末次 API 出错，模型没有完成 finish_review/正常结束；不能把产物分数记为完整成功。原始失败保留，未重跑或改写。

| 版本 | 状态 | 原生分数 | 模型请求 | 桌面记录 | 分钟 | HTTP |
|---|---|---|---|---|---|---|
| v3 | completed | 0.0 | 55 | 38 | 60.42 | {'200': 55} |
| v4 | inference_error | 1.0 | 46 | 25 | 62.4 | {'200': 45, 'None': 1} |

## 本次实际采用的保证

M 是模型对固定跟踪区域的视觉判断；程序检查来源、范围和上下文锚点。P 只证明固定区域 RGB 像素相等。N 是推理结束后运行的原生评分。资源对应、初始目标解释与语义真值仍由模型提出，不能称为独立硬证据。

真实轨迹中出现的正向 claim：{}；最终有效等级计数：{'M': 0, 'P': 0}；程序核对的视图：1；像素重检：0。

## 模型最终对用户显示的结论

Native evaluation after inference: 1.0. Work ended with unverified/unfinished requirements. M is model visual judgment, P is a bounded pixel check; neither is native external scoring.
Remaining unverified: req_sheet1_hide: In Sheet1, every data row whose record contains #N/A values (rows 3,6,8,9,14,18,20,24,27,32,33 of the A1:E36 table) is hidden from view; no #N/A text remains visible in the table. [stale resource observation; recall after the relevant change, not every original required view has sufficient evidence, proof invalidated: desktop action: *]; req_sheet1_preserve: No cell contents in Sheet1 are deleted (hidden rows keep their values) and no AutoFilter/filter is applied to the table. [model assessment is partial, unknown, inferred or contradicted, resource-global preservation needs audited resource/change evidence; local final-state pixels and scope labels are insufficient, proof invalidated: desktop action: *]; req_sheet2_weekends: In Sheet2's partial calendar, every cell holding a Saturday or Sunday date has cell background fill exactly #FF0000, and no weekday (Mon-Fri) date cell has any fill. [model assessment is partial, unknown, inferred or contradicted, proof invalidated: desktop action: *]; req_preserve_irrelevant: Cells and sheets outside the required targets (blank cells, headers, other columns/sheets) are not modified. [model assessment is partial, unknown, inferred or contradicted, resource-global preservation needs audited resource/change evidence; local final-state pixels and scope labels are insufficient, proof invalidated: desktop action: *]; req_save: The workbook Date_Budget_Variance_HideNA.xlsx is saved (xlsx format kept) with all applied changes. [model assessment is partial, unknown, inferred or contradicted, stale resource observation; recall after the relevant change, not every original required view has sufficient evidence, proof invalidated: desktop action: *]
Unresolved goal review/dependencies: [{"node_id": "task", "issues": ["unresolved original-goal interpretations", "root original-goal review is missing or incomplete"]}]

## 实际产物与开销

值/公式变化：0；隐藏行：{'Sheet1': [3, 6, 8, 9, 12, 14, 18, 19, 20, 24, 27, 32, 33], 'Sheet2': []}；非背景样式差异：302。

记忆调用 10 次，其中失败 2 次；最长连续记忆段：{'first_turn': 40, 'last_turn': 43, 'calls': 4, 'failed_calls': 1, 'API_seconds': 369.3477}。记忆段可能包含有效工作，不能把整段都算作无效开销。

## 边界与保留

本轮只有一个开发任务、每版一次轨迹，没有新鲜配对对照，不能支持泛化或因果提升。v3→v4 同时改变证据与结束策略，并非纯存储消融。通用正反合成验证与旧攻击离线回放单独记录，不算作真实任务成功。旧 v1/v2.2/v3 全部文件逐一校验保持不变。当前独立 v4 未记录完整逐次 HTTP body，不能事后声称已有该审计。
