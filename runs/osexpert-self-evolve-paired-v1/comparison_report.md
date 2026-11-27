# OSExpert self-evolve 配对复测结果

状态：全部任务已结束。

非开发任务的有效同题配对：对照版 7/14，经验库版 6/14；新增通过 0，回退 1。

两组均使用 Kimi K3、50 次桌面动作、75 次模型迭代、4096 输出 token、900 秒 rollout、5 次额外 API 重试。每题相邻运行两组，先后次序固定随机化，VM 状态和缓存隔离。

## 按预先声明的范围汇总

| 范围 | 可评测题数/组 | 对照版：通过/有效 | 经验库版：通过/有效 | 同题有效配对 | 新增通过 | 回退 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 完整发布集 | 28 | 11/25 | 13/28 | 25 | 2 | 2 |
| 排除预声明五题 | 23 | 11/21 | 13/23 | 21 | 2 | 2 |
| 开发任务（按预声明排除表） | 7 | 4/7 | 5/7 | 7 | 2 | 1 |
| 非开发任务（按预声明排除表） | 16 | 7/14 | 8/16 | 14 | 0 | 1 |

完整发布集已记录的基础设施错误：对照版 3 次，经验库版 0 次；这些记录不计入模型成功率。

主比较采用非开发、按评测前声明的五题排除表筛选且双方都有有效结果的同题配对。这不表示其余评分器均已验证无误；评测中新发现的评分问题保留原分数，单独诊断。
观察到的配对通过率差为 -7.1%；精确 McNemar p=1.0000。
该检验是小样本探索性分析；回溯划分、分析者已看过全量 baseline，以及 teacher 收到的聚合超时通过信息，均限制泛化解释。提炼还保留了 Writer T5 在已知评分缺陷下的原始零分反馈，训练标签存在噪声。不能把正向差值或未显著直接解释为普遍提升/等价。

## 主比较中的改进与回退

新增通过：无

回退：libreoffice_writer/libreoffice_writer_T4

## 两组实际成本

以下汇总全部已结束任务，包含开发题及评分排除题；进行中任务不计入表内。

| 组别 | 任务 wall time（小时） | 模型及重试（分钟） | 重试等待（分钟） | 桌面步骤 | 逻辑模型请求 | prompt token | completion token | reasoning token | HTTP 503 / 429 | 无动作的 token 截断响应 | 失败工具调用 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 对照版 | 5.58 | 288.2 | 10.1 | 470 | 571 | 22008690 | 331085 | 288241 | 60 / 6 | 13 | 27 |
| 经验库版 | 5.99 | 307.6 | 5.8 | 529 | 641 | 27064595 | 345858 | 299832 | 51 / 0 | 19 | 14 |

900 秒 rollout 包含 API 等待和重试。超时且有有效评分的记录按原协议保留；结合服务负担和推理 token 解释两组差异。这些计数不能直接分离服务端排队、prefill 和生成时间。表中重试等待取逻辑请求总时间减去 HTTP 尝试时间，包含退避等待及少量客户端处理开销，不是服务端排队时间。

提炼成本另计；拒绝候选的成本不可删除。第一轮提炼未保存 token usage，因此完整训练 token 成本未知。新旧历史运行的服务负载不同，历史 baseline 不作为因果对照。

## 逐题结果

| 任务 | 开发/迁移 | 对照分数与状态 | 经验库分数与状态 | 评分审计说明 |
| --- | --- | --- | --- | --- |
| gimp/gimp_T1 | 开发 | 1.0 / completed | 1.0 / completed |  |
| gimp/gimp_T2 | 开发 | 1.0 / completed | 1.0 / completed |  |
| gimp/gimp_T3 | 迁移 | 0.0 / completed | 0.0 / completed |  |
| gimp/gimp_T4 | 迁移 | 0.0 / completed | 0.0 / completed |  |
| gimp/gimp_T5 | 迁移 | None / blocked_preflight | None / blocked_preflight |  |
| gimp/gimp_T6 | 迁移 | None / blocked_preflight | None / blocked_preflight |  |
| libreoffice_calc/libreoffice_calc_T1 | 迁移 | 1.0 / completed | 1.0 / completed |  |
| libreoffice_calc/libreoffice_calc_T2 | 迁移 | 0.0 / completed | 0.0 / budget_exhausted | sheet_print requires absent CSV artifacts |
| libreoffice_calc/libreoffice_calc_T3 | 迁移 | None / setup_or_evaluation_error | 1.0 / completed |  |
| libreoffice_calc/libreoffice_calc_T4 | 开发 | 0.0 / budget_exhausted | 1.0 / completed |  |
| libreoffice_calc/libreoffice_calc_T5 | 迁移 | 1.0 / completed | 1.0 / completed |  |
| libreoffice_calc/libreoffice_calc_T6 | 迁移 | 0.0 / inference_error | 0.0 / completed | gold chart is discarded by native openpyxl reader |
| libreoffice_calc/libreoffice_calc_T7 | 迁移 | 1.0 / completed | 1.0 / completed |  |
| libreoffice_calc/libreoffice_calc_T8 | 开发 | 0.0 / budget_exhausted | 0.0 / budget_exhausted |  |
| libreoffice_calc/libreoffice_calc_T9 | 迁移 | 0.0 / completed | 0.0 / completed | sheet_print requires absent CSV artifacts |
| libreoffice_impress/libreoffice_impress_T1 | 迁移 | 0.0 / inference_error | 1.0 / budget_exhausted |  |
| libreoffice_impress/libreoffice_impress_T2 | 开发 | 1.0 / completed | 1.0 / completed |  |
| libreoffice_impress/libreoffice_impress_T3 | 迁移 | 1.0 / completed | 1.0 / budget_exhausted |  |
| libreoffice_impress/libreoffice_impress_T4 | 开发 | 1.0 / completed | 0.0 / budget_exhausted |  |
| libreoffice_impress/libreoffice_impress_T5 | 迁移 | 1.0 / completed | 1.0 / completed |  |
| libreoffice_impress/libreoffice_impress_T6 | 迁移 | 0.0 / budget_exhausted | 0.0 / budget_exhausted |  |
| libreoffice_impress/libreoffice_impress_T7 | 迁移 | 0.0 / budget_exhausted | 0.0 / budget_exhausted |  |
| libreoffice_writer/libreoffice_writer_T1 | 开发 | 0.0 / budget_exhausted | 1.0 / completed |  |
| libreoffice_writer/libreoffice_writer_T2 | 迁移 | 1.0 / budget_exhausted | 1.0 / budget_exhausted |  |
| libreoffice_writer/libreoffice_writer_T3 | 迁移 | 0.0 / budget_exhausted | 0.0 / completed | find_default_font receives DOCX instead of registry XML |
| libreoffice_writer/libreoffice_writer_T4 | 迁移 | 1.0 / completed | 0.0 / budget_exhausted |  |
| libreoffice_writer/libreoffice_writer_T5 | 开发 | 0.0 / budget_exhausted | 0.0 / budget_exhausted | DOCX passed to ODF loader; gold fails its own checks |
| libreoffice_writer/libreoffice_writer_T6 | 迁移 | 0.0 / budget_exhausted | 0.0 / budget_exhausted |  |
| libreoffice_writer/libreoffice_writer_T7 | 迁移 | 0.0 / budget_exhausted | 0.0 / budget_exhausted |  |
| libreoffice_writer/libreoffice_writer_T8 | 迁移 | 0.0 / budget_exhausted | 0.0 / budget_exhausted |  |

## 评分诊断与运行限制

模型只直接看到桌面步数预算，剩余 wall-clock/API 等待时间未显式反馈。超时后得分通过也不能证明 agent 已主动保存和调用 DONE；原生评分 postconfig 会尝试 Ctrl+S，但模态窗口仍可能阻止修改提交或保存。

### 最终结果与成本解释

本轮完成 60 条记录、实际 56 个桌面回合，用时 11.59 小时，监控已投递最终通知并自动停止。原型从八个开发任务提炼六条经验，完成工具契约核验后冻结，再按通用/应用范围检索加入提示；没有训练模型权重，也没有用当前复测结果更新经验库。[原型说明](../../OpenVLHarness/docs/desktop_self_evolve.md)包含生成、复测和测试入口。

非开发有效同题配对为对照 7/14、经验库 6/14：0 次新增通过、1 次回退（Writer T4）。开发集为 4/7 对 5/7，新增通过两题、回退一题；开发集净增加一题没有迁移到本轮非开发任务。排除表视图中的 11/21 对 13/23 包含不同有效题目，不能作为配对提升；经验库在 Impress T1、Calc T3 的两个单边通过均因对照基础设施错误而不计收益。回溯划分、teacher 收到聚合超时通过信息及 Writer T5 的噪声反馈继续限制泛化解释，小样本未显著不等于证明两版等价。

全量模型/API 及重试共 595.79 分钟，占任务累计时间约 85.8%；桌面执行 73.43 分钟，约 10.6%。32 次纯 reasoning、无动作的 4096-token 截断请求共 81.39 分钟，已包含在 API 时间中；重试等待及少量客户端开销共 15.89 分钟，与请求耗时不能重复相加。仅看相同的 14 个有效非开发配对，经验库累计 185.01 分钟、对照 172.49 分钟。本轮没有观察到净迁移收益或这组配对上的时长下降；这些观察不能单独分离提示策略、采样和服务时序的因果影响。[请求与 token 成本核验](final_cost_audit.json)保留逐响应核对结果和两种统计范围。提炼另耗时约 11.03 分钟，包含被拒候选；第一轮未保存 usage，因此完整提炼 token 成本未知。

后续版本可分别验证剩余秒数反馈、DONE 后直接终止、无动作截断恢复，以及评分器对等价文件表示的稳健性，并在调参前固定新的开发/验证划分。本轮原始分数、五题排除表和实验配置均保留。

### 逐例诊断

本轮还观察到相同初始化配置下首帧绘制就绪时间不同。详见 [初始截图记录](startup_readiness_observations.json)。

**Impress T7：** 经验库版匹配已检查的页数、纵向、文本页序、末四页 A/B/A/B、第 2 页可见文字颜色和下划线属性，但原生比较器在标题的 1-vs-2 文本 run 切分处返回零；参考把两个末尾空格单列为白色 run。详见 [诊断检查](impress_t7_semantic_diagnostics.json) 和 [样式记录](impress_t7_style_diagnostics.json)。这些检查不是完整视觉等价验证。

**GIMP T4：** 发布指标同时比较未翻转原图和水平镜像；当前输入的完美水平镜像对原图 SSIM 约 0.129，不能满足第一项要求的 0.9。详见 [变换一致性诊断](gimp_t4_ssim_diagnostics.json)。

**Writer T7：** 两组原生分数均为零。经验库版修复了对照版遗漏的大写 CHIN9505，且全部非空正文均为双倍行距；两组表格内容指标通过，XML 另确认表格网格边框。参考还把混合大小写段落整体转为小写，原生行距评分又先要求全文大小写完全匹配。经验库版末尾空段落的行距也与参考不同。上述属性诊断不替代完整评分。经验库版已调用 DONE，但随后用于生成最终文字的模型请求耗时 13.7 秒并触及剩余预算，因此运行状态仍是 budget_exhausted；不能把这个状态等同于未调用 DONE。详见 [配对产物与终止核验](writer_t7_pair_diagnostics.json)。

**Impress T2（开发任务）：** 两组均正常结束且原生评分为 1，各有一次恢复成功的工具契约错误，本题均未出现 HTTP 503。经验库版耗时 893.83 秒、31 步、36 次模型请求，对照版为 685.92 秒、27 步、31 次请求；本题没有新增通过或效率收益。历史 baseline 得零不能当作当前经验库的收益，因为当前对照版也通过。详见 [配对结果与成本核验](impress_t2_pair_verification.json)。

**Impress T6：** 两组均超时且原生评分为零，失败机制不同。对照版保存了 8 页，首页标题、末页标题的文本/格式/位置匹配已检查的参考属性；原生评分先在未要求修改的第 2 页将 Introduct+ions 两个 run 与 Introductions 一个 run 判为不同。经验库版界面虽出现第 8 页，但保存文件仍与 7 页输入的 SHA-256 相同，末帧停在未完成的颜色对话框。这些诊断不是完整视觉等价验证，不能从两个零分推出两版能力等价。详见 [配对文件与评分诊断](impress_t6_pair_diagnostics.json)。

**Writer T4（非开发任务回退）：** 对照版 1、经验库版 0。两组的 7 列×5 行表格均通过，右对齐制表位均已设置，但经验库版用三次 Ctrl+Right 再插入 Tab，在含冒号的 Support Contact: 这一行只留下两个词；对照版十行均为三个词。这是实际任务错误。经验库版另有一次 4096 reasoning token 耗尽、无文本/工具调用的响应，耗时 203.1 秒；模型/API 总时间 845.6 秒，对照版 560.3 秒。截断消耗预算，但不能单独解释标点行的错位，也不能据单次配对证明经验本身造成退化。详见 [配对产物与请求诊断](writer_t4_pair_diagnostics.json)。

**Impress T1：** 经验库版超时但原生评分为 1；对照版首个请求返回 HTTP 520。当前可重试状态集合为 408/429/500/502/503/504，不含 520，因此该请求只尝试一次，以基础设施错误结束。该题不形成有效配对，不能计作经验库新增通过；本轮重试条件保持冻结。详见 [基础设施错误与重试覆盖诊断](impress_t1_infrastructure_diagnostics.json)。

**Calc T4（开发任务）：** 对照版三次无工具调用的 token 截断请求合计 606.2 秒，随后执行五步但超时得零；年度变化公式已写入 Sheet2，总计却留错工作表。经验库版也有一次这类截断，最终正常结束得 1 分；文件确认 SUM 标签和六项总计在 Sheet1，Sheet2 没有额外总计行。模型/API 时间为对照版 853.6 秒、经验库版 658.6 秒。这是提炼输入中包含的开发任务，不能当作未见任务收益或据单次配对分离服务负载与策略效果。详见 [配对工作表与请求诊断](calc_t4_pair_diagnostics.json)。

**GIMP T3：** 两版正常结束但原生总分均为零，分项分别为对照版 [1,0,0]、经验库版 [1,0,1]。图片检查确认两版均有残留天空和误删毛发，错误位置不同；结构项通过不保证抠图干净。对照版亮度低于参考，但归一化 MSE 0.0336 超过 0.03；经验库版 MSE 通过，但全图亮度 19.06 高于参考 16.68，因此亮度项也为零。对比度项使用包含 alpha 的 RGBA 标准差，这些指标不直接验证 −40/+15 滑块值。经验库版更快结束仍未形成任务成功。保留原生分数和预声明排除表。详见 [配对图片与指标诊断](gimp_t3_pair_diagnostics.json)。

### Calc T8：隐藏行子目标改善，整题仍未通过

同轮两组均超时得零：对照版原生四条规则为 1/0/1/0，经验库版为 1/1/1/0。两张表的非空单元格值在两组都与输入、参考一致；经验库版正确隐藏了参考要求的 13 行，对照版没有隐藏任何行。两组 Sheet2 都尚未应用背景色，既无静态填充，也无条件格式；参考含 B3:F33 上的周末条件格式，不能只数静态填充判断目标。轨迹中后期反复多选单元格，尚未执行应用颜色。隐藏行改善不等于整题新增通过。

对照版四次、经验库版三次 HTTP 200 响应以 length 结束，每次 4096 个输出 token 全为 reasoning、无工具调用，累计分别 623.27 秒和 494.81 秒。两组都没有 HTTP 503，均未调用 DONE。对照版共 9 步、930.34 秒；经验库版 6 步、932.09 秒，不能以较少动作宣称任务更高效。该题属于经验来源开发集，不是迁移收益；保留 native 0/0 和预声明排除表。证据：`calc_t8_pair_diagnostics.json`，以及两组逐题 API、动作和保存文件。

### 请求级时延诊断

`response_latency_diagnostics.json` 按组保存已结束任务的无工具调用 length 响应、对应请求耗时、纯 reasoning 截断数和 HTTP 耗时分布，并注明统计覆盖的记录数及是否完整。请求耗时包含可能发生的重试，不可与重试等待直接相加，也不能拆分为服务端排队、prefill 或生成时间。两组题目覆盖或成功状态不同时，不把累计耗时较低解释为策略更高效。

### GIMP T1：同分通过，耗时差主要在 API

两组保存的 gimprc 都含 undo-levels 100、theme "Light"，sessionrc 都含 hide-docks yes；从原生源码提取不变检查函数，在两组配置上均复现 1/1/1。两组都正常结束并调用 DONE，无工具错误、无无动作截断，14 次 HTTP 请求全部 200。两组同为 13 步、14 次逻辑请求：对照版 507.90 秒，经验库版 385.92 秒；模型/API 分别 413.42、281.25 秒，桌面操作反而从 67.83 增至 81.06 秒。reasoning token 从 8484 减至 4875。可报告本题观察到的约两分钟耗时差，不能将它单独归因于经验库或推断总体效率提升；服务端排队和生成时序未分离。本题属于开发集，且当前对照版也通过，原 baseline 的 503 中断不能计为模型零分或经验库新增通过。证据：`gimp_t1_pair_verification.json`。

### Writer T6：颜色参考不一致，同时存在真实未完成项

同轮两组均超时得零，原生三项分别为对照版 0/1/0、经验库版 0/0/0，均在保存文件上复现。52 个词表项及正文文本都保留。对照版插入了与参考同尺寸、同解码像素的 896×442 图片，XML 图片锚点先于正文；经验库版没有图片。两组目标斜体都仍为 13.5 而非 14。原生整题 0/0 保留，不新增胜负；部分结果并不相同。

对照版将 11 个元音词设为 #FF0000，41 个其他词仍为 #2A3139 灰色；最后命令尝试输入 0000FF，没有在保存结果中应用。经验库版正确区分红/蓝组，11 个元音词为 #FF0000，41 个其他词为 #0033CC。原生颜色检查硬编码目标蓝色 #0000FF、CIEDE2000 阈值 3.5；经验库版色差 7.3942，参考 #2A6099 的色差 21.0929。参考自身三项为 0/1/1，说明颜色阈值与附带参考不一致。图片缺失、字号未改、对照版未应用蓝色均是实际未完成项，不能将所有零分归为评分缺陷。

对照版有 2 次不支持方法的工具拒绝（screenshot、tripleClick），经验库版 0 次；两组都没有 HTTP 503，均无 DONE。对照版两次无动作截断累计 293.61 秒，经验库版一次 166.01 秒；这些响应的 4096 输出 token 全为 reasoning。两组总耗时约相同：对照版 22 步、925.61 秒，经验库版 23 步、926.62 秒。AST 解码确认两组正则表达式使用实际单个边界转义，不把日志序列化的双写当作执行错误。保留评分与预声明排除表。证据：`writer_t6_pair_verification.json`、`writer_t6_artifact_diagnostics.json`、两组最后截图。

### Impress T4：开发任务回退，第二张照片高度未完成

对照版正常完成得 1，经验库版超时得 0，构成开发集回退。对照版五项请求属性均与参考一致：第 3/4/5 页顶部文字分别右/中/左对齐，两张目标照片高 5/12 英寸；经验库版前四项正确，第 5 页目标照片仍约 11.2492 英寸。第 3 页照片实际是图像填充形状，已查看嵌入的真实植物照片并核准目标。这个零分包含真实未完成项，保留原生胜负与排除表。

经验库版最后选中第 5 页说明文字框 Google Shape;162;p18，未完成第二张照片高度修改。对照版明确输入 5 和 12 英寸、执行 Ctrl+S 并调用 DONE；共 33 步、38 次模型请求。经验库版 39 步、40 次请求，无 DONE。对照版有 4 个失败工具调用（3 个失败 turn：一次同轮两工具调用及两次不支持的 GUI 调用），经验库版为 0；两组都无 HTTP 503 或无动作 token 截断。契约遵守改善和整题完成应分别统计。

对照版 API 801.52 秒、桌面 85.33 秒、总计 913.05 秒；经验库版 API 777.52 秒、桌面 124.81 秒、总计 928.53 秒（总计均含初始化/评分）。经验库版 API 时间少约 24 秒，桌面时间多约 39.5 秒，最后因预算不足结束。可观察到对象选择与操作耗时差异，单次配对不能分离检索经验、随机轨迹和系统时序的因果影响。证据：`impress_t4_pair_verification.json`、`impress_t4_pair_property_verification.json` 与两组动作/截图。

### Calc T2：六次无动作截断占用大部分预算

经验库版原始零分及成本均保留；该题因缺少 sheet_print 所需 CSV 已在评测前排除，不计入按预声明排除表统计的成功率和配对胜负；完整发布集视图仍保留原始零分。12 次逻辑请求中，六次 HTTP 200 响应以 length 结束，每次 4096 个输出 token 全为 reasoning，文本和工具调用均为空；这些请求累计 810.17 秒（13.50 分钟），约占 900 秒 rollout 预算的 90.0%。最后仅执行 5 步；API 870.45 秒、桌面 31.86 秒，总计 925.61 秒（含初始化/评分）。无 HTTP 503，另有一次受剩余预算约束的读取超时。这个成本诊断不能用作迁移成功/失败证据，也不能把 HTTP 请求耗时细分为服务端排队、prefill 和生成。证据：`calc_t2_evolved_latency_verification.json` 与 `response_latency_diagnostics.json`。

同轮对照版正常结束并调用 DONE，耗时 717.76 秒、执行 21 步，无动作截断为 0 次；有 2 个失败工具调用。两组原始分数均为 0，继续按预声明规则排除；正常结束不等于已验证整题成功，不据此比较成功任务效率。两组原始状态与成本见 `calc_t2_pair_run_diagnostics.json`。

### Calc T6：参考读取问题与服务中断并存

经验库版正常结束并调用 DONE，原始整题分数为 0；该题在评测前已因参考图表问题排除。逐条运行不变原生检查，11 条中只有图表项为 0，其余 10 条全部通过。保存文件的 Sheet1 日期列升序，Sheet2 位于其后，合并 A1:C1、A2:B2、C2:D2，三个标题内容符合检查。结果包含一个折线图，类别引用 Date Time 列 Sheet1!$A$2:$A$36，数值引用 Quantity 列 Sheet1!$E$2:$E$36。读取器读到结果图表 1 个、参考 0 个，并报告参考图表 expected <class float> 的解析警告。

保留原始零分和预声明排除表，不把这些诊断改记为主比较新增通过。共 26 步、30 次逻辑请求、31 次 HTTP 尝试（含 1 次 503）；无工具拒绝或无动作截断。总计 789.09 秒，其中 API 651.42 秒、桌面 114.44 秒。证据：`calc_t6_evolved_verification.json`、`calc_t6_evolved_rule_diagnostics.json`。

同轮对照版在服务连续 503、耗尽 5 次额外重试（最后逻辑请求共 6 次尝试）后以 inference_error 结束，原始分数 0，不能作为有效模型失败标签。落盘文件排序和折线图数据引用正确，但缺少 C2 的 Low Interest Rate 文字及 C2:D2 合并；非图表原生检查通过 8/10，图表项同样因参考读取问题为零。经验库版非图表为 10/10。对照版的服务中断和本题预声明评分排除共同限制了胜负解释，保持主比较不变。完整状态、逐请求重试及分项证据见 `calc_t6_pair_run_diagnostics.json`、`calc_t6_control_rule_diagnostics.json`。

### Impress T3：同分通过，经验库版未正常结束

两组原生分数均为 1，独立文件检查也均符合要求：第 4 页表格首行 T1/T2/T3/T4，其余行保留；第 1 页 VIRTUAL QUIZ 和 START 都加粗，标题为 44pt 且带下划线。对照版正常结束并调用 DONE，经验库版虽保存了通过的文件，仍在 900 秒 rollout 后以 budget_exhausted 退出，未调用 DONE。按预先固定规则保留该有效通过，同题记为 1/1，不新增胜负。

两组桌面调用同为 18 次。对照版 1 次 Zoom 失败，经验库版 6 次 Zoom（5 次成功、1 次失败）；两次失败的坐标都超出 Zoom 的 0–1000 范围，产生空裁剪。两组均无无动作 token 截断。对照版 20 次逻辑请求、29 次 HTTP 尝试（含 9 次恢复的 503），经验库版 25 次请求、25 次尝试（24 次 200、最后一次受剩余预算约束的读取超时）。

对照版总计 618.75 秒，经验库版 927.36 秒；API 分别 517.89/815.51 秒，桌面 75.42/86.87 秒。经验库版多 5 次模型请求、325140 个 prompt token 和 5949 个 reasoning token，总耗时增加约 5.14 分钟。分数相同、正常结束与请求成本是不同观察维度；本例不能作为检索经验提速或普遍减速的因果证明。未对中间文件逐步评分，不确定最早可通过的时刻。证据：`impress_t3_pair_verification.json` 及两组属性检查。

### Calc T1：同分正常完成，经验库版请求更多

两组原生分数均为 1，均主动保存并调用 DONE。逐项复现缩放和整表数据两条原生规则，均通过；独立检查确认两组各补齐 24 个 SUM 合计，所有保存的计算值与参考一致，原有非空单元格未修改。三处总计采用纵向求和，而参考采用横向求和，数值及独立求和均一致。输入缩放为 260%，对照版降到 180%，经验库版为 100%，均满足原生小于 260 的条件。

对照版 12 步、14 次模型请求、651.77 秒；经验库版 14 步、19 次请求、836.91 秒。两组全部 HTTP 尝试均为 200，没有无动作 token 截断。对照版无失败工具调用；经验库版有一次 Zoom padding 小于 50 的错误，随后恢复。API 时间分别为 564.51/751.20 秒，桌面执行时间基本相同（62.85/62.97 秒）。经验库版增加 272280 个 prompt token，reasoning token 则略少（11600 对 11686）。这支持记录本题额外请求和约 3.09 分钟的观察成本，不足以分离检索策略、服务端时序及随机轨迹的因果影响。

本题形成非开发任务的有效 1/1 配对，没有新增通过或回退。原 baseline 在本题因 503 中断，不能把其基础设施错误当作经验库收益。原始分数和预声明排除表保持不变。证据：`calc_t1_pair_verification.json`，可用同目录 `analyze_calc_t1.py` 从保存文件重新生成。

### Writer T3：分页检查通过，字体评分输入仍不合法

经验库版正常结束，原始总分为 0，三项原生检查为 1/1/0；从不变原生源码提取函数，在保存文件上独立复现。标题居中通过，DOCX 有一个显式分页符，位于表格后的末段，全部文本节点保留。分页评分只检查分页符数量，不验证空白页完整渲染或插入位置。保存文件的默认西文字体属性为 Times New Roman，这也不能单独证明应用注册表的默认字体已设置。

默认字体函数尝试直接将 DOCX 解析为 registry XML，产生 invalid token 错误并返回 0，不能据此判定模型未设置字体。该题已在评测前排除，保留原始零分，不新增主比较胜负。原 baseline 的三项为 1/0/0，其冻结文件确实没有直接或样式继承的新增分页结构；这项实际差异也不能替代同轮对照或完整任务成功。

经验库版 20 步、21 次逻辑请求、25 次 HTTP 尝试，4 次 503 均恢复；无失败工具调用或无动作 token 截断，主动保存并调用 DONE。总计 722.90 秒，其中 API 601.95 秒、桌面 97.39 秒。证据：`writer_t3_pair_verification.json`，可用 `analyze_writer_t3.py` 重新生成；原 baseline 分页结构见 `../osexpert-error-analysis-v1/writer_t3_break_review.json`。

同轮对照版超时，原生分项为 0/0/0，导出结果与输入逐字节相同。只执行 4 步，未主动 Ctrl+S 或 DONE，末帧仍打开表格右键菜单；自动评分前的 Ctrl+S 没有使文件出现已保存修改。这个状态不足以判定界面中从未尝试居中，应以已保存产物和操作记录分别描述。对照版两次 HTTP 200 响应各耗尽 4096 个 reasoning token、无文本或工具调用，合计 315.58 秒；另有一次 Zoom 空裁剪错误。共 9 次模型请求（8 次 HTTP 200、最后一次预算约束的读取超时），无 503；API 885.11 秒、桌面 16.88 秒、总计 925.79 秒。分项、保存状态和请求负担均不同，但本题不形成主比较的收益证据。

### Writer T8：句子分隔完成，行距设置未完成

经验库版超时，原生两项为 1/0，总分 0；在保存文件上逐项复现。首段拆为与参考一致的 7 句，六处句间均有一个空段落，Setting 前也保留一个空段落；文档从输入的 28 段变为 40 段，正文及表格文本保留。Setting 的 1.15 倍行距和 Assessment 的双倍行距未完成，表格 62 个段落的行距也与参考不同。这是已核实的未完成子目标，保留原始零分及主比较资格。

经验库版 9 步、13 次模型请求；12 次 HTTP 200，最后一次在剩余预算约束下读取超时，无 503、失败工具调用或 DONE。第 1/2/4 次请求以 length 结束，各消耗 4096 个 reasoning token、无文本或工具调用，分别耗时 183.72/165.54/166.78 秒，共 516.04 秒，占 900 秒 rollout 的约 57.3%。模型/API 873.47 秒、桌面执行 30.03 秒，总计 927.90 秒（含初始化/评分）。截断请求时间已包含在 API 总时间内。文本分隔子目标完成不等于整题通过；同轮对照和服务时序仍需一起解释。证据：`writer_t8_pair_verification.json`，可用同目录 `analyze_writer_t8.py` 从已结束记录重新生成。

同轮对照版也超时，原生两项同为 1/0。独立检查确认七句及空行、非空正文的 1.15/双倍行距、Setting 表格全部 62 段的行距均与参考一致，表格文字保留。原生行距比较只差一个空白分隔段（正文索引22）：结果为 1.15，参考约 1.079。仅在诊断副本上匹配这个空段的行距，原生两项即为 1/1，原始文件哈希未变。副本得分不计作模型通过，也不证明完整视觉等价。保留原始 0/0，新增一个有效配对，不新增胜负；预声明排除表不变。证据：`writer_t8_blank_spacing_diagnostic.json`。

对照版 31 步、33 次模型请求，32 次 HTTP 200、最后一次预算约束读取超时；没有 503、失败工具调用、无动作截断或 DONE。API 754.64 秒、桌面 148.44 秒、总计 932.65 秒。后四步通过 GUI 打开终端，以 find/unzip/grep 检查自己导出的 DOCX，末帧能看到 XML 行距计数。当前桥接器允许这些字面量 GUI 输入；student prompt 禁止评分器、参考答案、宿主机文件和 API 访问，没有禁止来宾机终端输入。应按实际接口解释本轮，保留既有规则及分数。候选扫描见 `gui_terminal_input_audit.json`；启发式匹配不等于确认执行或违规。

### Calc T3：经验库版完成透视汇总与工作表复制

经验库版正常结束，原生整题得 1，两条原生规则逐项复现均为 1。保存的工作表顺序为 Sheet1、Sheet3、Sheet2，符合 Sheet3 紧随 Sheet1；参考采用 Sheet2、Sheet1、Sheet3，同样满足该要求。Sheet1 和 Sheet3 的单元格值均与原始 2,000 行数据一致（数值按原生规则精度比较）。样式及完整视觉布局不在这些独立检查范围内。

Sheet2 包含真实 DataPilot1 透视表，源范围 Sheet1!A1:G2001，以 Promotion 为列、Revenue 为 SUM；三类促销的保存值与独立 Decimal 汇总一致：Fall Kite Event 46190.74、Festival of Flight 49433.40、None 82215.01，总收入 177839.15。两类浮点尾差约 1e-10，在四位小数精度内一致；不会据此误判错误。

经验库版 21 步、24 次模型请求、25 次 HTTP 尝试（24 次 200、1 次恢复的 503），无失败工具调用或无动作 token 截断，主动保存并调用 DONE。API 612.03 秒、桌面 82.07 秒、总计 723.05 秒。证据：`calc_t3_pair_verification.json`，可用 `analyze_calc_t3.py` 从已结束记录重新生成；独立汇总基准见 `calc_t3_pregrading_checks.json`。

对照版第 16 次逻辑请求连续 6 次 HTTP 429，报错为项目每分钟输入 token 限额，耗尽 5 次额外重试；该请求耗时 83.24 秒。随后原生评分对未创建的 Sheet3 调用 `.round()`，抛出 NoneType 异常，最终原始分数 null、状态 setup_or_evaluation_error；记录仍保留先发生的 429 agent_error。这是一条运行记录的两阶段错误，不能重复计为两题错误。

对照版保存了正确的透视表和源数据，尚无 Sheet3；独立规则复现为透视表 1、复制检查抛出相同异常。分析脚本记录异常，不把它改写为模型零分。13 个桌面步骤、16 次逻辑请求、21 次 HTTP 尝试（15 次 200、6 次 429），一次 Zoom padding 错误、无无动作截断或 DONE；API 553.83 秒、桌面 57.98 秒、总计 639.16 秒。较短时间来自中断，不能视为任务效率收益。该题没有有效配对，经验库版得 1 不计新增通过；最终主比较为 14 对、0 次新增通过、1 次回退，基础设施排除使覆盖范围仍有限。

上述观察不改变预先声明的五题排除表、原始分数或胜负统计。这些评测盲点限制了从原始评分推断任务能力的范围，真实能力变化仍需独立验证。
