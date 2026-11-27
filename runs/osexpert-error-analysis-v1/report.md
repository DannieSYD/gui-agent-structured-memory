# OSExpert Long-Horizon：错误分析与 self-evolve 复测

本报告分析 `osexpert-long-horizon-kimi-baseline-v1` 的完整 30 题运行。模型为
Kimi K3，通过 FlashFlame API 调用；OpenVLHarness 使用截图、Desktop_Action 和
Zoom_In_Tool。每题最多 50 次桌面动作、75 次模型迭代、4096 输出 token、900 秒
rollout；每次瞬时 API 错误最多追加重试 5 次。初始化和评分不计入 900 秒。

配对复测现已完成 60/60 条记录，用时 11.59 小时。非开发有效配对 14 对，
对照通过 7、经验库通过 6，新增通过 0、回退 1；当前原型未显示净迁移收益。
完整协议、逐题分数、成本和限制见[最终复测报告](../osexpert-self-evolve-paired-v1/comparison_report.md)。

## 结论

原始可用评分为 **11/19 = 57.9%**，覆盖 **19/28 = 67.9%** 个预检通过的任务，
不是完整 30 题成绩。失败不能全部归因于模型：任务路径、评分调用、参考文件和
模型服务均存在已复现的问题。另一方面，工具契约反复违反、执行前空转、局部完成后
未及时保存/结束、以及 Calc 多区域选择造成的数据破坏，提供了可学习的策略改进方向。

**先前“9 道基础设施错误需要重跑”的描述过于笼统。** 具体是 5 道 503 耗尽重试、
1 道响应缺少 choices、2 道评分调用错误、1 道初始化路径错误。
Writer T2 的原生指标在冻结结果上全部通过，属于漏计的通过题。

## 数据与证据

- `evidence.json`：逐题状态、模型/HTTP 统计、工具错误及其 turn、空转 turn、token 和轨迹哈希。
- `tasks.csv`：全部 30 题的可排序表。
- `frozen_cache/`、`cache_manifest.json`：82 个输入、参考及结果文件的只读用途快照，
  共约 97 MB；复测使用独立缓存，避免覆盖 baseline 结果。
- `native_grading_diagnostics.json`：在冻结结果上调用原生评分函数，并拆分 Calc 规则。
- `gold_selfcheck.json`：适用指标的参考对自身诊断。注意：亮度变化、镜像、要求修改
  源文档等指标不是等价关系，自身得零不能单独证明评分器错误；不适用的检查不可作结论。
- 原始轨迹和截图位于 `../osexpert-long-horizon-kimi-baseline-v1/<app>/<task>/`。

## 结果分解

以下类别互斥，描述运行表象，不将所有 native zero 解释为模型能力错误。

| 类别 | 题数 | 解释 |
| --- | ---: | --- |
| 明确结束且通过 | 5 | 正常完成并得到 1 |
| 截止时间到达时通过 | 6 | 超时后原生评分通过，未调用 DONE |
| 截止时间到达时未通过 | 6 | 包含执行不完整、空转及评分缺陷 |
| 声称完成但原生评分为零 | 2 | Calc T6/T9；两题均有已复现的评分/参考问题 |
| 503 耗尽重试 | 5 | GIMP T1/T3/T4、Calc T1、Impress T6 |
| 非法 API 响应 | 1 | Impress T5：缺少 choices，不是 GUI 操作错误 |
| 评分兼容错误 | 2 | Writer T2/T3：expected 列表中 null 被当作 getter 调用 |
| 初始化失败 | 1 | Writer T7：下载目标和打开路径不一致 |
| 缺失上游评分函数 | 2 | GIMP T5/T6，未运行且 score 为 null |

| 应用 | 定义题数 | 原始有效评分 | 通过 | 总耗时（分钟） |
| --- | ---: | ---: | ---: | ---: |
| GIMP | 6 | 1 | 1 | 25.91 |
| Calc | 9 | 8 | 3 | 115.93 |
| Impress | 7 | 5 | 3 | 85.74 |
| Writer | 8 | 5 | 4 | 97.77 |

应用间通过率受到服务中断、有效样本数和评分缺陷共同影响，不能直接作为难度排名。

## 1. 模型服务和 wall clock

运行累计约 **5.43 小时**。已结束任务的 API 调用及重试占 **282.37 分钟**，
其中 HTTP 等待约 **256.04 分钟**、重试等待 **26.33 分钟**；桌面执行
**30.25 分钟**，初始化 **10.44 分钟**，评分 **1.41 分钟**。
API 时间约占任务总时间 86.8%，GUI 执行约占 9.3%；这些计时不能进一步区分
服务端排队、prefill 和生成速度。

日志中的 `retry_wait_seconds` 取逻辑请求总时间减去 HTTP 尝试时间，包含退避等待和
少量客户端日志等处理开销；它不是精确的纯等待计时，也不是服务端排队时间。

共 563 次逻辑模型请求，695 次 HTTP 尝试：544 次 HTTP 200、137 次 503、
14 次读取超时。200 只说明 HTTP 成功，不保证响应符合模型协议。
14 次读取超时的 timeout 都小于 180 秒，是在剩余任务预算约束下发生的；不能把它们
全部解释为独立的服务宕机。

配对复测最后的 Calc T3 对照请求出现项目每分钟输入 token 限流，连续 6 次 429 后
结束；未完成的 Sheet3 又使原生评分抛出 NoneType.round 异常，原始分数为 null。
服务错误和后续评分错误保存在同一条记录，不计模型零分或经验库新增通过。
这与原 baseline 的 137 次 503 属于不同运行；复测合计 111 次 503、6 次 429。
见[最后一题的完整诊断](../osexpert-self-evolve-paired-v1/calc_t3_pair_verification.json)。

`budget_exhausted` 且取得有效原生分数的运行保留在统计中。900 秒包含模型请求和重试等待，
因此原始通过率同时受任务策略、服务负载及时间限制影响。配对复测会沿用这个预先确定的
统计口径，并结合各组服务等待与成本解释差异；尤其需要检查超时失败题的服务负担。

累计 prompt token 23,038,849，其中 reported cache token 21,212,672（约 92.1%）；
completion token 287,924，其中 reasoning token 251,038（约 87.2%）。
这表明模型推理和累积截图上下文值得关注，但 token 数和缓存命中并不直接等于
付费金额、GPU 时间或可优化比例。没有 token 价格和服务端时序，不能计算这些量。

## 2. Harness 契约与恢复策略

共 39 个工具错误：29 次受限 GUI Python 拒绝、5 次 Zoom padding 小于 50、
2 个同轮多工具调用错误、3 次 Python 语法错误。错误保留了具体 turn 作为证据。

反复出现 `pyautogui.tripleClick`、`pyautogui.screenshot`、shell 包装或循环。
其中 tripleClick 是正常 GUI 方法，但当前桥接白名单未开放；工具描述没有列出完整
白名单，属于 harness 易用性问题。Impress T7 在连续多轮修改其他参数后仍重复同一个
不支持的 tripleClick，浪费了原本紧张的 rollout 预算。

可迁移经验应教会 agent：收到契约错误后定位具体方法，改用已支持的
`click(..., clicks=3)` 或点击后 Ctrl+A；不要重复同一被拒绝的调用；工具自带截图，
不需要再请求 screenshot；Zoom 使用 0–1000 坐标并满足 padding 下限。
这次对照中保持两组白名单一致，以测量学到这些契约后的收益。

**转义核查：** 轨迹 JSON 中显示的 `\\n` 经 AST literal 解码后是实际换行，
Calc T8/T9 的输入并非在键入字面量反斜杠 n。不能把序列化显示当作执行错误。

**接口范围补充：** 白名单限制直接 Python 调用，仍允许通过 GUI 打开来宾机终端并键入
shell 命令。复测 Writer T8 对照版的末帧确认执行了 find/unzip/grep，检查的是自己导出的
DOCX；冻结 student prompt 禁止访问评分器、参考答案、宿主机文件和 API，没有把来宾机
终端输入列为禁止项。描述本轮时应说明这类操作，保留既有规则和分数。原 baseline 和复测
已结束记录的候选扫描见[GUI 终端输入记录](../osexpert-self-evolve-paired-v1/gui_terminal_input_audit.json)，
该扫描是启发式定位，不能从匹配或未匹配推断违规、完整执行情况或全部访问范围。

## 3. 任务执行和终止

- **Calc T4：** 900 秒内桌面动作数为 0。6 个记录 turn 中有多次空文本/无工具调用，
  一次非法 Zoom padding 后恢复；累计 reasoning 16,396 token。
  可以确认未推进桌面任务；因 baseline 没记录逐响应 finish_reason，不能确定每次空转
  都由 token 截断引起。复测已增加响应终止原因记录。
  复测现已在经验库版 Writer T4 的第 6 次请求中直接记录到该机制：HTTP 200，
  请求耗时 203.10 秒，4096 个输出 token 全部报告为 reasoning，`finish_reason=length`，
  最终文本和工具调用均为空；后续请求重新返回了工具调用。证据见
  [复测截断记录](../osexpert-self-evolve-paired-v1/writer_t4_token_limit_observations.json)。
  这证明本轮确实发生过输出截断，不能倒推旧 baseline 的所有空转都有相同原因。
  同题 Calc T4 的新对照版最终记录到三次早期截断，随后执行五步但超时得零。
  Sheet2 的年度变化公式与参考一致；总计却留在 Sheet2，Sheet1 缺少要求的 SUM 行。
  AST 解码确认输入使用真正的 Tab/换行。详见
  [同题复测诊断](../osexpert-self-evolve-paired-v1/calc_t4_control_diagnostics.json)。
- **复测 Calc T2：** 经验库版六次 HTTP 200 响应均在 4096 reasoning token 后以 length 结束，无最终文本或工具调用，累计 810.17 秒，占 900 秒 rollout 约 90%。最终只有 5 步、总计 925.61 秒；无 HTTP 503。这是输出截断和正常请求耗时的直接证据。该题因缺失 CSV 已预声明排除，主比较不计入，完整发布集保留原始零分和成本诊断。见[请求级验证](../osexpert-self-evolve-paired-v1/calc_t2_evolved_latency_verification.json)。
- **Calc T8：** 隐藏行和 Sheet1 数据检查通过，Sheet2 数据及背景色检查失败。
  轨迹包含复杂多区域拖选、选区异常、反复撤销；这支持“选区与焦点管理失败造成
  附带编辑”的判断，而不只是泛泛的“超时”。先在一个区域验证选区，再批量操作更可靠。
- **Impress T2：** 多轮不支持的 tripleClick、一次 padding 错误，以及过多最终检查。
  模型声称已完成各项修改，但整个文件的原生比较为零，且直到超时仍在检查保存状态。
  不能仅凭模型自己的文字确认完成所有要求。
- **Impress T7：** 多次重发相同非法方法，最后仍未完成；同时有明显的 API 重试等待。
  需要同时改善错误恢复和子目标进度管理，不能只增加 token 或 retry。
- **Writer T5：** 最后才开始搜索 cross-reference 标记，未见插入引用交叉链接的完成动作；
  即使修复评分器，也不能据此推断当前结果会通过。
- **六道 deadline success：** Calc T3/T5、Impress T1/T4、Writer T6/T8。
  这六题超时后的原生评分为 1。部分轨迹有重复保存或核查，但本次没有对每个中间状态
  重新评分，无法确定最早可通过的时刻。任务完成分数与正常终止能力需要分开统计，
  这些有效通过仍按预先声明的统计口径保留。

终止记录复核显示，原 baseline 六道 deadline success 均未调用 Desktop_Action 的 DONE，
因此并非只差最终文本回答。另需区分自动保存：原生 evaluator 的 postconfig 会执行
Ctrl+S，通过分数反映的是该原生评分流程之后的文件状态，不能据此认定 agent 已主动保存
并正常结束。逐题终止证据见 `termination_audit.json`。

**预算可观测性限制：** 初始输入只告知 Action budget，Desktop_Action 反馈当前步数和
单次桌面执行时间；900 秒 deadline 和 API/重试等待没有直接反馈给模型。模型因此缺少
根据服务延迟调整剩余计划的显式时间信息。“及时结束”经验对这一点帮助有限。
这属于两组共享的运行条件；后续版本可单独测试显式剩余秒数反馈，而本轮保留同一设置。

**首帧就绪噪声：** 复测 Impress T7 的对照版 `0000.png` 已显示幻灯片，而经验库版
同名首帧只有窗口标题与空白客户区。当前等待函数只检查全屏图像不是纯色，不能保证
应用文档已经绘制完毕。经验库版先等待并点击画布，第一次模型请求约 29.4 秒；对照版
首请求约 27.5 秒。这个实例说明相同初始化配置下仍有首帧时序噪声，不能把所有动作差异
归因于策略。原 baseline Calc T4 的首帧则已显示可读表格，不能用应用未加载解释该题的零动作。
截图和请求记录保留在对应运行目录，本轮未据此改变已冻结的初始化或任务选择。

## 4. 已确认的初始化、评分和参考问题

### 可保持原有指标语义的兼容修复

- **Writer T2/T3：** OSWorld 列表评分路径对每个 expected getter 无条件调用，即使该项
  为 null。逐项走原生 scalar 路径即可正确调用 unary/binary 指标；保持原函数、参考、
  options 和 and/or 聚合规则。冻结产物重评：T2 为 1/1/1，T3 为 1/0/0。
  后者的 default-font 指标本身还存在下述输入问题。原 baseline 文件不回写分数。
  Writer T3 的分页零分另有保存文件证据：输入和结果均无 run 分页符或有效的直接/样式继承
  段前分页，均只有一个结尾节属性，全文文本节点保留；没有发现新增分页结构。这个检查
  支持将分页未完成与默认字体评分缺陷分开，不能替代渲染页数验证。
  见[冻结文件分页核查](writer_t3_break_review.json)。
- **Writer T7：** 下载到 `/home/user/`，却从 `/home/user/Desktop/` 打开。
  复测仅修正下载目标到实际打开位置，两组一致，文件内容和指令不变。

### 单独标记，不能归入 self-evolve 收益的五道题

1. **Calc T2/T9：** `sheet_print` 查找 `<workbook>-<sheet>.csv`，发布配置和资产只提供
   workbook，既未生成也未下载这些 CSV。原生指标在 result=gold 时仍因缺文件得零。
2. **Calc T6：** 最终结果截图和 XLSX XML 都有 lineChart，其他 10 个规则通过；
   失败的是图表规则。openpyxl 对结果读取出 1 个图表，对参考读出 0 个，并给出
   `expected <class 'float'>` 警告。这里不能用分数证明 agent 没有创建折线图。
   本次复测经验库版也复现 10 项非图表检查通过、图表项为零；保存的折线图引用 Date Time 的 A 列和 Quantity 的 E 列，参考仍被读取器丢弃。见[本轮分项诊断](../osexpert-self-evolve-paired-v1/calc_t6_evolved_rule_diagnostics.json)。
3. **Writer T3：** `find_default_font` 读取 LibreOffice registry XML，任务却传入 DOCX；
   XML 解析失败并返回零。无论模型如何设置默认字体，这个配置都无法检查预期对象。
4. **Writer T5：** `check_highlighted_words` 经文档比较后调用 ODF loader 读取 DOCX；
   gold 对自身触发缺失 `META-INF/manifest.xml`。另一个 strike-through 指标在该 gold
   上也不通过。保留官方指标结果，但不能用它可靠衡量策略收益。

五题仍会在复测中执行，保留完整发布集结果；另报排除它们及两道缺评分函数题后的
**23 题 audited 集合**。这个集合是本次审计后的诊断视图，不是官方 benchmark 新版本。
其余任务没有发现这些特定缺陷，并不代表已证明全部评分器完美。

### 复测新增：Writer T8 的空白分隔段行距敏感性

两组原生总分均为零，文本比较均通过。对照版匹配已检查的七句及空行、非空正文和
Setting 表格 62 段的行距，原生行距函数仅在一个空白分隔段（正文索引22）返回不匹配：对照版为
1.15，参考为约 1.079。仅在诊断副本上把该空段行距改成参考值，原生两项即从 1/0
变为 1/1；原文件哈希保持不变。这说明该零分对未指定的空段格式敏感，并非完整视觉
等价验证。经验库版则确实没有完成 Setting/Assessment 行距，不能把两个零分解释为
相同能力表现。保持原始 0/0、预声明排除表及主统计，诊断副本得分不计作模型通过。
见[单空白段诊断](../osexpert-self-evolve-paired-v1/writer_t8_blank_spacing_diagnostic.json)
和[配对文件核验](../osexpert-self-evolve-paired-v1/writer_t8_pair_verification.json)。

### 复测新增：Impress T7 的文本 run 切分敏感性

本例不改变预先声明的五题排除表或主统计。两组原生分数均为零，但保存文件不同：
对照版仍是 24 页横向，经验库版已是 26 页纵向；经验库版全部幻灯片的文本顺序与参考
一致，末四页为 A/B/A/B，第 2 页七个可见文本 run 均为 `#740604` 且带下划线。

原生比较器在第 2 页标题的 run 数量处返回零：参考把末尾两个空格单列为白色 run，
结果把整段统一为深红色后合并为一个 run。段落文字完全相同，但 `1 != 2` 的内部切分
使比较提前失败。这暴露了对文件表示细节的敏感性；原始零分无法表达已核实的子目标进展。

这些六项诊断检查不是完整视觉等价验证，不能替代原生评分，也不计作本轮的 native win。
证据位于复测目录的 `impress_t7_artifact_diagnostics.json`、
`impress_t7_style_diagnostics.json`、`impress_t7_semantic_diagnostics.json`，以及对应评分日志。
后续验证应采用在新样本上预先确定的语义属性检查，避免事后选择有利指标。

### 复测新增：GIMP T4 的方向不一致检查

此例也保留原始分数与预声明排除表。发布配置用 AND 同时要求导出的 `export.jpg`
与未翻转原图 SSIM ≥ 0.9，以及对导出图再做水平翻转后与原图 SSIM ≥ 0.99。
对当前输入，数学上的完美水平镜像与原图 SSIM 仅为 0.12929，因而正确目标变换本身
就被第一项拒绝；第一项不是单纯的“文件存在”检查。

本轮对照版实际导出文件存在、尺寸一致，与目标水平镜像 SSIM 为 0.98529，而与原图、
垂直镜像和 180°旋转的相似度分别约为 0.129、0.092、0.117。它表现为水平镜像，
但两个原生条件都给零；第二项还对 JPEG 重编码差异设置了很高的 0.99 阈值。
证据见复测目录 `gimp_t4_ssim_diagnostics.json` 和所记录的原生函数源码。
这些是变换一致性诊断，不重写 native score，也不计作策略胜利。

### 复测新增：Writer T6 的蓝色阈值与参考不一致

原生颜色指标要求非元音词接近 #0000FF，CIEDE2000 阈值为 3.5；附带参考使用 #2A6099，色差约 21.09，因此参考自身也在颜色项得零。复测经验库版正确区分了 11 个元音词和 41 个非元音词，使用的 #0033CC 蓝色色差约 7.39，亦未通过原生阈值。这个检查对接近纯蓝的要求与参考颜色不一致。

该经验库版同时没有插入图片，三处斜体字号仍为 13.5；原生 0/0/0 中包含真实未完成项。保留原始评分与评测前确定的五题排除表，不将颜色诊断计作完整任务通过。证据见[复测文件诊断](../osexpert-self-evolve-paired-v1/writer_t6_artifact_diagnostics.json)和[经验库版记录](../osexpert-self-evolve-paired-v1/writer_t6_evolved_verification.json)。

同轮 Writer T6 对照版也超时得零，分项为 0/1/0：图片已插入，非元音词仍为灰色，斜体字号未改。两组属于整题同分、部分产物不同，不能据此新增配对胜负。详见[配对验证](../osexpert-self-evolve-paired-v1/writer_t6_pair_verification.json)。

## 5. Self-evolve 原型与对照

原型采用 **轨迹反馈 → 自动提炼通用经验 → 冻结版本 → 按应用检索 → 执行新任务**。
不是模型权重训练，也不把 evaluator、参考文件、精确答案或目标任务轨迹放入 agent 输入。
每条经验附开发轨迹的 task/turn 来源；验证器拒绝来源不在开发集中的经验，以及任务文件路径。

开发集固定 8 题：GIMP T1/T2、Calc T4/T8、Impress T2/T4、Writer T1/T5。
Teacher 使用同一 Kimi API，逐题输入只包含这 8 题的指令、有限操作文字、工具反馈和终态分数。
后续 agent 只收到去掉来源任务标识后的通用或当前应用经验。

提炼时还提供了实际白名单探针，以及“超时并不强制得零”的契约说明；该说明带有
全 baseline 六题超时通过的聚合计数。因此，隔离保证覆盖逐题轨迹与逐题反馈，
不能声称 teacher 完全没有接触非开发集的任何聚合信息。这进一步限制了泛化解释。

另一个训练数据局限是 Writer T5：当前 v1 提炼保留了该题的原始零分反馈，尽管本次审计
发现它的评分器存在缺陷。其真实操作和工具反馈仍可用于学习，但这个分数不可靠。
该局限随本轮结果保留；后续提炼应屏蔽已知无效的分数标签，仅使用可验证的操作反馈。

提炼的第一版返回截断 JSON；第二版生成了把 keyword arguments/write 错误判为不支持的
规则，并误称超时必得零。两版均在评测前拒绝。第三版用可执行契约反例反馈修正后冻结，
6 条经验及其来源保存在 `../osexpert-evolve-library-v3/library.json`。
三次提炼合计约 661.52 秒；第一版未捕获 response usage，总训练 token 成本并不完整。
不以第二、三版 token 的小计冒充全部提炼成本。

对照版和经验库版在所有 30 题上逐题成对、随机化任务顺序和组内先后顺序运行，
共 60 个任务记录，其中四个记录是两组各自的 GIMP 预检阻塞。两组同预算、同工具、
同模型、同初始化修复、同原生评分兼容层；每次 reset 恢复独立 VM 状态，缓存分组隔离。
冻结经验库后不依据复测分数修改策略或增加重跑。

报告全发布集、audited 子集、开发集和非开发任务四种视图，重点检查双方都取得有效评分
的同题配对、改进题和回退题，同时报告无效运行和成本。不能比较两个不同分母的比例
就宣称提升，也不能将服务恢复带来的完成率上涨当作策略收益。

**泛化限制：** 这是 baseline 结束后的回溯划分；分析者已经看过全量 baseline 结果。
即使 teacher 严格隔离输入，非开发任务也不能称为完全未见、未受选择影响的外部测试。
若这个原型显示收益，下一步需要新任务/新 seed 的独立验证。

## 复现

从 `OpenVLHarness/` 运行以下离线分析命令；不会访问模型、启动 VM 或使用 GPU：

```bash
python -m examples.desktop_analysis /path/to/baseline --output-dir /path/to/analysis
python -m pytest tests/test_desktop_evolve.py tests/test_osworld.py -q
```

复测清单、经验库哈希、源码哈希和逐题策略保存在新运行目录的 `run_manifest.json`、
`library.json`、`comparison.json` 和各题 `agent_policy.json` 中。密钥只在进程环境中，
不写入这些产物。实验尚未完成时，不提供推测的结果或提升结论。

## 全部任务索引

| 任务 | 原始状态 | 分数 | 桌面步骤 | 耗时（分钟） | 工具错误 |
| --- | --- | ---: | ---: | ---: | ---: |
| gimp/gimp_T1 | inference_error | 0.0 | 1 | 3.70 | 0 |
| gimp/gimp_T2 | completed | 1.0 | 11 | 6.82 | 2 |
| gimp/gimp_T3 | inference_error | 0.0 | 5 | 9.07 | 0 |
| gimp/gimp_T4 | inference_error | 0.0 | 7 | 6.32 | 0 |
| gimp/gimp_T5 | blocked_preflight | null | 0 | 0.00 | 0 |
| gimp/gimp_T6 | blocked_preflight | null | 0 | 0.00 | 0 |
| libreoffice_calc/libreoffice_calc_T1 | inference_error | 0.0 | 5 | 7.14 | 0 |
| libreoffice_calc/libreoffice_calc_T2 | budget_exhausted | 0.0 | 17 | 15.89 | 4 |
| libreoffice_calc/libreoffice_calc_T3 | budget_exhausted | 1.0 | 19 | 15.52 | 1 |
| libreoffice_calc/libreoffice_calc_T4 | budget_exhausted | 0.0 | 0 | 15.46 | 1 |
| libreoffice_calc/libreoffice_calc_T5 | budget_exhausted | 1.0 | 16 | 15.63 | 5 |
| libreoffice_calc/libreoffice_calc_T6 | completed | 0.0 | 30 | 14.66 | 0 |
| libreoffice_calc/libreoffice_calc_T7 | completed | 1.0 | 13 | 10.11 | 0 |
| libreoffice_calc/libreoffice_calc_T8 | budget_exhausted | 0.0 | 11 | 15.61 | 1 |
| libreoffice_calc/libreoffice_calc_T9 | completed | 0.0 | 9 | 5.90 | 0 |
| libreoffice_impress/libreoffice_impress_T1 | budget_exhausted | 1.0 | 26 | 15.57 | 0 |
| libreoffice_impress/libreoffice_impress_T2 | budget_exhausted | 0.0 | 26 | 15.54 | 4 |
| libreoffice_impress/libreoffice_impress_T3 | completed | 1.0 | 22 | 13.33 | 2 |
| libreoffice_impress/libreoffice_impress_T4 | budget_exhausted | 1.0 | 34 | 15.52 | 5 |
| libreoffice_impress/libreoffice_impress_T5 | inference_error | 0.0 | 11 | 8.12 | 2 |
| libreoffice_impress/libreoffice_impress_T6 | inference_error | 0.0 | 0 | 1.95 | 0 |
| libreoffice_impress/libreoffice_impress_T7 | budget_exhausted | 0.0 | 14 | 15.72 | 5 |
| libreoffice_writer/libreoffice_writer_T1 | completed | 1.0 | 17 | 8.84 | 0 |
| libreoffice_writer/libreoffice_writer_T2 | setup_or_evaluation_error | null | 22 | 15.49 | 0 |
| libreoffice_writer/libreoffice_writer_T3 | setup_or_evaluation_error | null | 19 | 15.47 | 2 |
| libreoffice_writer/libreoffice_writer_T4 | completed | 1.0 | 24 | 11.28 | 2 |
| libreoffice_writer/libreoffice_writer_T5 | budget_exhausted | 0.0 | 31 | 15.65 | 1 |
| libreoffice_writer/libreoffice_writer_T6 | budget_exhausted | 1.0 | 28 | 15.50 | 2 |
| libreoffice_writer/libreoffice_writer_T7 | setup_or_evaluation_error | null | 0 | 0.36 | 0 |
| libreoffice_writer/libreoffice_writer_T8 | budget_exhausted | 1.0 | 28 | 15.18 | 0 |
