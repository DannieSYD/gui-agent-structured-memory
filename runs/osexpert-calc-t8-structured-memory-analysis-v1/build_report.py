"""Build a private, self-contained audit report from completed evidence only."""
import base64
import collections
import html
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
PROJECT = HERE.parents[1]
RUN = PROJECT / 'runs/osexpert-calc-t8-structured-memory-v1'
CASE = RUN / 'memory/libreoffice_calc/libreoffice_calc_T8'
REPORT = json.loads((HERE / 'report.json').read_text())
assert REPORT['complete']

markdown = """# Calc T8：结构化多模态记忆实跑报告

实验已在 **scai6** 完成。记忆组真正从原始输入和新 VM 开始推理，原生总分 **0**；随后启动的全新对照组因项目 RPM 429 连续耗尽重试而中止，**不能算模型失败，也不能用于有效的配对收益比较**。没有改动原生评分器或历史成绩。

## 结果与预算

| 运行 | 状态 / 原生总分 | wall clock | 记录桌面步骤 | 逻辑模型请求 | HTTP |
| --- | --- | ---: | ---: | ---: | --- |
| 本次结构化记忆组 | 正常结束 / 0 | 37.72 分钟 | 26（含 DONE） | 61 | 61×200、1×503，已恢复 |
| 本次全新对照组 | API 中止 / 有效成绩未定义 | 10.39 分钟 | 2 | 6 | 5×200、1×503、11×429 |
| 历史 75 轮无新记忆补跑 | 正常结束 / 0 | 63.29 分钟 | 30 | 43 | 历史记录，非本次配对对照 |
| 最初 baseline | 900 秒预算耗尽 / 0 | 15.61 分钟 | 11 | 16（15 条轨迹轮次） | 历史记录，非本次新评测 |

本次两组均为 Kimi K3；最多 75 次逻辑请求，4096 输出 token，HTTP 超时 180 秒，最多额外重试 10 次（共 11 次尝试），无任务总时限、无独立桌面步数上限。记忆工具也消耗 75 次请求预算。共用 20 秒准入间隔和 Retry-After；本次两组实测最短 HTTP 起始间隔分别为 19.9988 / 19.9993 秒。两组顺序运行、各用独立新 VM，未用本机 GPU。

总 wall clock **48.23 分钟**，含两组衔接；不含等待先前八题补跑结束的时间。对照第 6 个逻辑请求遇到明确的 project requests-per-minute 限流，11 次尝试全为 429，停止后没有继续打 API 或重启对照。具体共享配额及他人流量未知。原始 summary 中的 control_skipped_reason 是收尾记录错误：对照确实运行了；本报告按逐组轨迹纠正，原始文件保留，未来 runner 已修复。

## 为什么原生总分仍是 0

| 原生规则（保持原样） | 记忆组 | 全新对照的中止产物 | 历史 75 轮补跑 |
| --- | ---: | ---: | ---: |
| Sheet1 数据/公式 | 1 | 1 | 1 |
| Sheet1 行隐藏属性 | 0 | 0 | 0 |
| Sheet2 数据/公式 | 1 | 1 | 1 |
| Sheet2 背景样式 | 1 | 0 | 0 |

表中是规则诊断，**不是 3/4 的部分任务成功率**。中止产物的诊断也不是有效模型成绩。

记忆组将 13 行中的 26 个 #N/A 单元格设置为白色字体和 `;;;` 数字格式，保留了 `=NA()` 等公式，但**没有隐藏任何行**，因此不满足原生 row_props 规则。题面说“hide them”，模型把它解释成隐藏错误文字；原生标准要求行隐藏。这是可复现的目标解释与验证差异，不是这次的 API 失败或超时。未放宽评分，也未把白字隐藏补记为通过。

Sheet2 的 44 个周末日期背景为 #FF0000，原生背景规则通过；两个表的数据/公式改动均为 **0**。最初 baseline 的冻结产物有 **70** 处值/公式变化，例如 Sheet2!B10 从 2022-06-08 变成 2022-06-05；本次未重现这一数据破坏。不过历史 75 轮无新记忆补跑也已有 0 处数据变化，因此不能把数据保全单独归因于新记忆。

原生样式规则包含空白区；另有 302 个单元格的非背景样式原始差异，可能混有 LibreOffice 序列化差异，未逐项证明无关格式完全不变。

## 记忆是否真正参与了推理

- 59 条 I/O 记录和 59 份不可变 JSON/Mermaid 快照；其中 1 条是推理结束后的评分记录。所有 I/O 均包含 text、images、mermaid、refs。
- **61 次真实模型请求**均带有快照；逐请求快照 SHA-256 已核验。评分后的快照没有回传给模型。
- **4 次显式 recall**，实际读取 text 1 次、Mermaid 节点 1 次、图像 ROI 4 次，保存 4 张裁剪图。裁剪与指定源截图的像素、坐标、padding、哈希逐项核验一致。
- 显式 text recall 读的是最初任务输入的切片，不能称为显式读取旧工具输出；近期工具文字和历史图通过后续上下文自动供给。证据证明内容被发送和被工具检索，不测量模型内部注意力。
- 7 个节点，最深 4 层；支持递归父子关系和依赖。此次模型实际采用串行子任务。框架可表达逻辑并行，共享桌面的操作始终串行；没有启动子代理。
- `Task_Memory` 共 29 次，6 条工具错误被保留。其中包括不支持的 tripleClick 和若干新记忆工具的验证/恢复前置条件错误；后者造成额外恢复层级与开销，不能全说成解决了应用操作难题。

## 关键轨迹与失败链

1. 分解为 Sheet1 隐藏、Sheet2 周末标红、保存验证；首次 recall 同时读取文本切片、历史图节点和原截图 ROI。
2. 不支持的 GUI 调用进入错误状态，展开 s1_retry。完成白字隐藏后，因未先 recall 当前截图等协议错误又产生 s1_reverify / s1_reverify2，保留完整恢复链。
3. 桌面步骤 14 的 ROI 用于验证 Sheet1；步骤 24 的 ROI 用于验证周末颜色；步骤 25 的 ROI 用于保存后复查。4 张裁剪均可追溯到精确源帧。
4. 部分自检断言涉及裁剪区外的信息；精确引用和像素一致只证明取回了哪块图，不能证明它支持全部断言。模型据可见上下文将子任务和根任务标为完成；原生评分后根任务被置为 unconfirmed，未显示已验证完成。子节点的 ✅ 只代表**模型视觉自检**，不等同于独立原生评分通过；历史快照保留原始自检状态。

相较最初 baseline，本次绕过了时间截止并保全数据、完成日历背景；相较历史 75 轮补跑，日历背景诊断从 0 变为 1，但**行隐藏失败链仍未解决**。新记忆帮助保留过程、定位引用和组织恢复，尚未证明提升任务总成功率。

## 复现、产物与限制

- 实际实现：`OpenVLHarness/examples/desktop_structured_memory.py`；独立 runner：`desktop_memory_eval.py`；使用说明：`OpenVLHarness/docs/desktop_structured_memory.md`。
- 运行原件：`../osexpert-calc-t8-structured-memory-v1/`，含 manifest、实际 API 参数、源码快照、两组轨迹和各自 VM 保存的工作簿。当前源码的收尾记录修复发生在运行后；实际执行源码以 source_snapshot 及哈希为准。
- 记忆证据：记忆组任务目录下的 `memory/records.jsonl`、`model_input_reads.jsonl`、`reference_reads.jsonl`、`snapshot_*.json/.mmd`、`ref-*.png`。
- 审计：`report.json`；可视化：`report.html`（自包含，本地报告，未加入公开 baseline 成绩）。冻结源码、任务、输入和历史冻结工作簿哈希均已核验。
- 离线测试 12 项通过，相关 Ruff 语法/未定义名称检查通过；未为此启动额外模型请求。

这是单任务各一次 rollout。新记忆组还增加了工具、提示、裁剪和前置条件，不能视为仅更换存储的消融；普通对照仍保留原框架的图像/工具上下文记忆。没有权重训练、跨任务经验库、预先灌入正确行列表或推理期评分器反馈。全新对照因 API 中止，无法给出本次有效配对收益或速度提升结论。
"""
(HERE / 'report.md').write_text(markdown)


def encoded(path):
    return 'data:image/png;base64,' + base64.b64encode(path.read_bytes()).decode()


payload = {
    'snapshots': [json.loads(path.read_text()) for path in sorted((CASE / 'memory').glob('snapshot_*.json'))],
    'records': [json.loads(line) for line in (CASE / 'memory/records.jsonl').read_text().splitlines()],
    'crops': [{**item, 'image': encoded(PROJECT / item['crop_file'])} for item in REPORT['cases']['memory']['memory_audit']['crop_pixel_proof']],
    'screens': [{'step': n, 'image': encoded(CASE / f'{n:04d}.png')} for n in (14, 24, 25)],
}
data = json.dumps(payload, ensure_ascii=False).replace('<', '\\u003c')
page = '''<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Calc T8 结构化记忆实跑审计</title>
<style>body{max-width:1120px;margin:36px auto;padding:0 22px;font:16px/1.7 system-ui;background:#f4f6fa;color:#182337}h1{font-size:30px}h2{margin-top:34px}article,.card{background:white;border:1px solid #d9dfeb;border-radius:12px;padding:20px;margin:16px 0}table{border-collapse:collapse;width:100%}td,th{padding:12px;border-bottom:1px solid #d9dfeb;text-align:left}.note{border-left:4px solid #bb7917;padding-left:14px}.pill{background:#fff0dc;padding:4px 9px;border-radius:4px}select{font:inherit;max-width:100%;padding:6px}pre{white-space:pre-wrap;overflow-wrap:anywhere;background:#edf1f7;padding:14px;border-radius:6px;font-size:13px}.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(240px,1fr));gap:16px}img{max-width:100%;height:auto;background:#eee}figcaption{font-size:13px;overflow-wrap:anywhere}.graph{overflow:auto}.node{border:1px solid #cad4e4;padding:8px;margin:6px;background:#f4f7fc}.done{border-left:5px solid #138555}.unconfirmed{border-left:5px solid #b97000}.error{border-left:5px solid #c33333}summary{cursor:pointer;font-weight:600}a{color:#125cb5}</style>
<h1>Calc T8：结构化多模态记忆</h1><p>scai6 · 全新 VM / 原始输入 · 原生评分规则保持不变</p>
<article><span class="pill">记忆组原生总分 0</span><p>记忆组完成推理；全新对照因项目 RPM 429 耗尽重试而中止，不能算模型失败或有效配对比较。</p>
<table><tr><th>本次组别</th><th>状态</th><th>耗时</th><th>桌面记录 / 模型请求</th></tr><tr><td>结构化记忆</td><td>正常结束，原生 0</td><td>37.72 分钟</td><td>26（含 DONE） / 61</td></tr><tr><td>全新对照</td><td>API 中止，有效成绩未定义</td><td>10.39 分钟</td><td>2 / 6</td></tr></table>
<p>双方最多 75 次逻辑请求、4096 输出 token、额外重试 10 次；无任务总时限。记忆调用计入同一预算。</p>
<p class="note">失败点：白字隐藏了 26 个 N/A 单元格，但未隐藏行；原生 row_props 为 0。两个表的数据/公式保持不变，周末背景规则为 1。无有效配对收益结论。</p>
<p>真实证据：59 份不可变快照（含评分后记录）、61 次请求带入快照、4 次显式 recall、4 张像素级核验裁剪。6 条工具错误和恢复开销完整保留。显式文本 recall 只读取初始任务切片。</p>
<p>✅ 表示模型视觉自检，不代表原生规则通过；评分后根任务为 unconfirmed，评分未回流给模型。历史 75 轮无新记忆补跑同为 0；本次日历背景更好，但行隐藏仍未解决。</p></article>
<h2>任务图演化</h2><label>不可变快照 <select id="snapshots"></select></label><div id="graph" class="card graph"></div><details><summary>原始 Mermaid 与状态 JSON</summary><pre id="mermaid"></pre><pre id="state"></pre></details>
<h2>真实工具 I/O</h2><label>选择记录 <select id="records"></select></label><pre id="record"></pre>
<h2>图像 ROI 与精确来源</h2><div id="crops" class="grid"></div><h2>关键原始截图</h2><div id="screens" class="grid"></div>
<h2>完整离线报告</h2><p><a href="report.md">Markdown 报告</a> · <a href="report.json">审计 JSON</a> · <a href="../osexpert-calc-t8-structured-memory-v1/manifest.json">冻结 manifest</a></p>
<details><summary>完整说明（文本）</summary><pre id="full"></pre></details>
<script>const evidence=PAYLOAD;const full=MARKDOWN;document.getElementById('full').textContent=full;
const s=document.getElementById('snapshots'),r=document.getElementById('records');
function option(parent,text,value){const o=document.createElement('option');o.textContent=text;o.value=value;parent.append(o)}
evidence.snapshots.forEach((x,i)=>option(s,x.id+' · '+x.last_record,i));
evidence.records.forEach((x,i)=>option(r,x.id+' · '+x.tool+' · '+(x.ok?'ok':'error'),i));
function showGraph(){const x=evidence.snapshots[+s.value],target=document.getElementById('graph');target.replaceChildren();Object.values(x.nodes).forEach(n=>{const d=document.createElement('div');let depth=0,p=n.parent;while(p){depth++;p=x.nodes[p]?.parent}d.className='node '+n.status;d.style.marginLeft=depth*22+'px';d.textContent=n.id+' · '+n.label+' · '+n.status+(n.verified?' (模型自检)':'')+(n.depends_on.length?' · 依赖 '+n.depends_on.join(', '):'');target.append(d)});document.getElementById('mermaid').textContent=x.mermaid;document.getElementById('state').textContent=JSON.stringify(x,null,2)}
function showRecord(){document.getElementById('record').textContent=JSON.stringify(evidence.records[+r.value],null,2)}s.addEventListener('change',showGraph);r.addEventListener('change',showRecord);s.value=evidence.snapshots.length-1;showGraph();showRecord();
function figure(parent,src,title,caption){const f=document.createElement('figure'),i=document.createElement('img'),c=document.createElement('figcaption');i.src=src;i.alt=title;i.loading='lazy';c.textContent=caption;f.append(i,c);parent.append(f)}
evidence.crops.forEach((x,i)=>figure(document.getElementById('crops'),x.image,'ROI '+i,'ROI '+i+' · '+x.source_file+' · pixels '+JSON.stringify(x.crop_box_pixels)+' · SHA256 '+x.sha256+' · 像素完全一致'));
evidence.screens.forEach(x=>figure(document.getElementById('screens'),x.image,'步骤 '+x.step,'实际源截图：步骤 '+x.step));
</script></html>'''.replace('PAYLOAD', data).replace('MARKDOWN', json.dumps(markdown, ensure_ascii=False).replace('<', '\\u003c'))
(HERE / 'report.html').write_text(page)
print(json.dumps({'report': str(HERE / 'report.html'), 'bytes': len(page.encode()),
                  'snapshots': len(payload['snapshots']), 'records': len(payload['records']),
                  'crops': len(payload['crops']), 'tool_counts': dict(collections.Counter(r['tool'] for r in payload['records']))}))
