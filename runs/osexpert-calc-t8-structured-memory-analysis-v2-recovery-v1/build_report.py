"""Publish private local evidence files after the completed-run audit only."""
import base64
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
PROJECT = HERE.parents[1]
RUN = PROJECT / 'runs/osexpert-calc-t8-structured-memory-v2-rpm-recovery-v1'
CASE = RUN / 'memory/libreoffice_calc/libreoffice_calc_T8'


def read(path):
    return json.loads(path.read_text())


def data_url(path):
    return 'data:image/png;base64,' + base64.b64encode(path.read_bytes()).decode()


def main():
    report = read(HERE / 'report.json')
    assert report['complete'] and read(RUN / 'progress.json')['state'] == 'finished'
    current, previous, interrupted = report['cases']['memory'], report['v1_memory'], report['first_v2_attempt']
    audit = current['memory_audit']
    protocol_label = report['protocol'].replace('goal-claim-evidence-', '')
    rows = [('v1 结构化记忆', previous), ('首次 v2（保留）', interrupted), (protocol_label + ' 独立复评', current)]
    table = ['| 运行 | 有效原生总分 | 推理状态 | 分钟 | 逻辑请求 | 桌面记录 | 记忆调用 |', '| --- | ---: | --- | ---: | ---: | ---: | ---: |']
    for label, row in rows:
        score = row.get('effective_strategy_score')
        valid = str(score) if score is not None else '未定义（API 中断）'
        table.append(f"| {label} | {valid} | {row['status']} | {row['seconds']/60:.2f} | {row['api']['requests']} | {row['steps']} | {row['turn_analysis']['memory_calls']} |")
    native = [f'| 原生分项 | v1 | {protocol_label} 复评 |', '| --- | ---: | ---: |']
    native_labels = ['Sheet1 单元格数据', 'Sheet1 行隐藏属性', 'Sheet2 单元格数据', 'Sheet2 背景颜色（含空白区域）']
    for index, row in enumerate(current['native_rule_scores']):
        before = previous['native_rule_scores'][index]['score']
        native.append(f"| {native_labels[index] if index < len(native_labels) else json.dumps(row['rule'], ensure_ascii=False)} | {before} | {row['score']} |")
    outcome = ('本次推理正常结束，原生指标通过。' if current['status'] == 'completed' and current['score'] == 1 else
               '本次推理结束但原生指标未通过。' if current['strategy_outcome_defined'] else
               '本次因 API/基础设施中断，尚无有效的新策略成绩；原生保存产物的零分不算模型失败。')
    metrics = current['turn_analysis']
    review_path = HERE / 'post_inference_review.json'
    review = read(review_path) if review_path.is_file() else None
    artifact_note = ''
    semantic_review = ''
    if review:
        artifact_note = (f"\n事后读取保存文件：Sheet1 隐藏 {review['hidden_row_count']['Sheet1']} 行；"
                         f"Sheet2 有 {review['direct_red_solid_fills']['Sheet2']} 个纯红背景单元格；"
                         f"值或公式变化 {review['value_or_formula_changes']} 个。"
                         f"非背景样式有 {review['non_background_style_difference_count']} 处原始差异，"
                         "可能包含 LibreOffice 序列化差异，不能据此宣称所有无关格式严格不变。\n")
        semantic_review = '\n## 事后语义复核\n\n' + '\n\n'.join(x['detail'] for x in review['semantic_findings'])
        semantic_review += '\n\n以上是推理结束后的人为复核；不改写模型声明，不回流推理，也不改变原生得分。详情见 `post_inference_review.json`。\n'
    text = f"""# Calc T8：通用 memory 修复与独立复评

{outcome} 所有旧结果保留，没有修改原生评分器，没有预置本题专用答案、动作、GUI 坐标、行号或 gold 提示。

## 运行结果

{chr(10).join(table)}

桌面记录包含 DONE（如实际调用）；API 重试不消耗额外逻辑轮次。首次 v2 因共享项目 RPM 429 中断，没有执行桌面动作，单独留档。v1 的全新无新记忆对照同样因 API 中断，不能当作行为对照。本轮优先单题记忆组，没有追加可选对照，因此不能给出配对收益或纯 memory 因果结论。

{chr(10).join(native)}

原生分项仅用于事后诊断，不是部分任务成功率。实际推理终止原因为 `{current.get('agent_error')}`；模型最终输出 `{current.get('prediction')}`。文件通过原生标准与模型声称完成分别记录。
{artifact_note}

## 改动与实际配置

- 需求出处、可观察结果、保留约束与自由标签/行动计划分开；多种解释记录不同最终状态和选择依据。
- 每条 claim 关联需求、观测/推断、对象范围、未知项以及具体图像区域证据；不完整或过期证据保持 unconfirmed，同源重复引用不算独立验证。
- 协议错误作为可修正事务，归属请求的操作/节点，不污染当前 focus，不强制创建恢复子任务；执行不确定才需要当前证据与恢复。
- 后续动作按声明资源范围和版本使旧证明失效，同时传递给祖先和依赖；未知影响默认失效全图。保留历史证明，不永久沿用完成状态。
- v2.1 改善通用原文字符范围错误反馈；v2.2 进一步按明确原始目标判断节点可执行性，允许合法叶子根节点，提供参数字段路径，明确声明 refs 与实际读取的区别，并支持声明为仅观察的动作。均未增加本题提示；v2.2 的通用 prompt/schema 变化及哈希单独保留。

同为 Kimi K3、75 次逻辑请求、4096 输出 token、HTTP 180 秒、最多额外重试 10 次（11 次尝试）、无任务总时限和独立桌面步数上限。普通桌面/缩放工具和原生 grader 保持一致，均用原始输入与全新 VM。

共享项目持续 RPM 限流，所以补跑的客户端起始间隔从 20 秒改为 **60 秒**，初始冷却 120 秒，429 退避下限 65 秒、指数增长至 300 秒加抖动；更长的服务端 Retry-After 优先。它只控制我们的单路请求，不能改变项目配额或队友流量。实际 HTTP `{current['HTTP']}`，最短起始间隔 {current['minimum_actual_HTTP_start_interval_seconds']} 秒。**wall clock 差异不能单独归因于 memory。**

## 是否实际写入、读取和验证

- {audit['records']} 条 I/O、{audit['snapshots']} 份快照；{audit['model_request_view_receipts']} 次客户端逻辑请求准备了快照标记和对应视图哈希，均已核验，其中 **{audit['accepted_model_requests_with_view']} 次获得有效模型响应**。仅被 API 拒绝的请求不能证明模型读到了记忆。评分后快照没有回流模型。
- {audit['reference_operations']} 次引用读取、{len(audit['crop_checks'])} 张裁剪核验，{audit['unique_evidence_count']} 个去重证据；引用类型 `{audit['reference_kinds']}`。全部裁剪对指定原始截图像素逐项核验。
- 图 {audit['node_count']} 节点、最深 {audit['max_depth']} 层；{audit['claim_verifications']} 次 claim 验证，其中 {audit['incomplete_proof_events']} 次明确保持未确认。版本失效事件 {audit['invalidation_events']} 次。
- 协议错误 {audit['protocol_error_count']} 次，逐次核查节点事实、focus 和桌面版本均未被错误事务改变。执行不确定错误 {audit['uncertain_execution_errors']} 次。

这里的协议错误按工具区分为 `{audit['protocol_errors_by_tool']}`；它们与下方仅统计 Task_Memory 的失败调用不同。HTTP 200 也不等于有效模型响应，本次共 {current['HTTP'].get('200', 0)} 次 200，只有 {current['model_responses']} 次有效响应；无效响应已按同一重试机制处理。

有效响应与实际 recall 才能支持记忆参与推理的结论；零有效响应时，只能确认客户端准备了输入，不能声称完成了真实记忆验证。这些证据不测量模型内部注意力。M 标记是模型按证据作出的判断；N 是推理后整题原生评分。语义支持、目标解释、对象识别和更窄影响范围仍是模型判断，不能把结构检查或自由文本自检包装成外部验证；也不能保证消除歧义或观测到其他进程的异步变化。
{semantic_review}

## Bookkeeping 开销

v1 有 29 次记忆调用，相关 API 时间 741.62 秒；其中 4 次失败记忆调用 108.70 秒。最长连续记忆块为第 25–42 轮、18 次调用、431.42 秒，其中也包含有效验证/工作切换，不能全部叫纯浪费。

本次 {metrics['memory_calls']} 次记忆调用，相关 API 时间 {metrics['memory_call_API_seconds']:.2f} 秒；失败记忆调用 {metrics['failed_memory_calls']} 次、{metrics['failed_memory_call_API_seconds']:.2f} 秒，生成 {metrics['failed_memory_completion_tokens']} 个 completion token。失败协议**调用次数**是可确认的 bookkeeping 预算消耗下限；相应耗时包含配额等待和重试，不能直接当作可省时长。其余记忆操作可能有用。最长连续记忆块 `{metrics['longest_consecutive_memory_block']}`。

## 产物与可复核性

旧 v1 的 196 个文件与首次 v2 的 50 个文件保持不变。新执行源码、任务和输入哈希均已核验；实际源码以本 run 的 source_snapshot 为准。输出工作簿、轨迹、原生分项、claim/evidence、裁剪、版本失效与排队日志全部保留。

- `report.json`：完整审计与逐组统计；`report.html`：本地快照/断言/裁剪浏览器。
- `{RUN.relative_to(PROJECT)}`：实际运行原件，`memory/libreoffice_calc/libreoffice_calc_T8/` 为任务目录。
- `OpenVLHarness/examples/desktop_structured_memory_v2.py`、`desktop_structured_memory_v2_1.py`、`desktop_structured_memory_v2_2.py`：通用机制；`desktop_quota_queue.py`：保守配额退避。
- `OpenVLHarness/docs/desktop_structured_memory_v2.md`：协议及适用边界；v2.2 启动前 44 项相关离线测试通过，含真实 Agent/Adapter 的叶子根节点完整离线循环，Ruff 通过。

本地报告不替换公开 baseline 成绩。没有训练模型权重、跨任务学习库、专用成功检测器或推理期 grader 反馈。本题参与了机制问题诊断，属于开发案例；单题单次可用轨迹不能视为未见集验证，也不能声称普遍能力提升。
"""
    if report.get('readiness_guard_trial'):
        guard = report['readiness_guard_trial']
        text += f"\n## 保留的执行前置检查中断\n\nv2.1 尝试中，已有 5 条目标/保留要求、三种引用都实际读到且 focus(root) 成功，但旧检查仅因没有子节点而阻止桌面动作，错误反馈又混合了多个缺项。该通用限制已在独立 v2.2 中修复。旧尝试保留 {guard['api']['successful_model_responses']} 次有效响应、{guard['api']['requests']} 次逻辑请求、0 桌面动作及全部已保存 I/O；没有原生评分，不能算模型零分。为修复而优雅中止，因此未返回完整原生 trajectory.json，逐步工具与 API 日志仍在。其原件共 73 个文件经过冻结校验，不覆盖或选择性删除。\n"
    (HERE / 'report.md').write_text(text)
    root = CASE / 'memory'
    snapshots = [read(p) for p in sorted(root.glob('snapshot_*.json'))]
    records = [json.loads(s) for s in (root / 'records.jsonl').read_text().splitlines()]
    images = []
    for crop in audit['crop_checks']:
        images.append({**crop, 'image': data_url(PROJECT / crop['crop'])})
    payload = json.dumps({'snapshots': snapshots, 'records': records, 'crops': images}, ensure_ascii=False).replace('<', '\\u003c')
    page = '''<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Memory v2：真实证据与结果</title>
<style>body{max-width:1120px;margin:32px auto;padding:0 22px;background:#f3f6fa;color:#172b43;font:16px/1.7 system-ui}article,section{background:white;padding:22px;border:1px solid #d9e0eb;border-radius:12px;margin:20px 0}pre{white-space:pre-wrap;overflow-wrap:anywhere;font:13px/1.7 monospace;background:#edf2f8;padding:16px}select{font:inherit;max-width:100%;padding:7px}img{max-width:100%;height:auto}.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(240px,1fr));gap:20px}.node{margin:7px;padding:9px;border-left:4px solid #8797ad;background:#f2f5fa}.done{border-color:#12834e}.error{border-color:#c32b44}.unconfirmed{border-color:#c27e10}figcaption{font-size:13px;overflow-wrap:anywhere}a{color:#125da8}</style>
<h1>Memory v2：任务图、断言与证据</h1><p>独立新环境 · 原生指标不变 · 模型自检与外部评分分别保留</p>
<article><pre id="report"></pre><a href="report.json">完整审计 JSON</a> · <a href="report.md">Markdown</a></article>
<section><h2>状态演化</h2><select id="snapshots"></select><div id="graph"></div><details><summary>真实 Mermaid / 节点与证明</summary><pre id="mermaid"></pre><pre id="nodes"></pre></details></section>
<section><h2>真实工具调用</h2><select id="records"></select><pre id="record"></pre></section><h2>实际证据裁剪</h2><div id="crops" class="grid"></div>
<script>const evidence=PAYLOAD;document.getElementById('report').textContent=REPORT;const s=document.getElementById('snapshots'),r=document.getElementById('records');function opt(parent,label,value){const x=document.createElement('option');x.textContent=label;x.value=value;parent.append(x)}evidence.snapshots.forEach((x,i)=>opt(s,x.id+' · '+x.last_record,i));evidence.records.forEach((x,i)=>opt(r,x.id+' · '+x.tool+' · '+(x.ok?'ok':x.error_kind||'error'),i));function graph(){const x=evidence.snapshots[+s.value],g=document.getElementById('graph');g.replaceChildren();Object.values(x.nodes).forEach(n=>{const d=document.createElement('div');d.className='node '+n.status;d.textContent=n.id+' · '+n.label+' · '+n.status+(n.verified?' · M：模型自检通过':'')+(n.native_verification?' · N：原生得分 '+n.native_verification.score:'');g.append(d)});document.getElementById('mermaid').textContent=x.mermaid;document.getElementById('nodes').textContent=JSON.stringify(x.nodes,null,2)}function record(){document.getElementById('record').textContent=JSON.stringify(evidence.records[+r.value],null,2)}s.onchange=graph;r.onchange=record;s.value=evidence.snapshots.length-1;graph();record();evidence.crops.forEach(x=>{const f=document.createElement('figure'),i=document.createElement('img'),c=document.createElement('figcaption');i.src=x.image;i.alt=x.evidence_id;i.loading='lazy';c.textContent=x.evidence_id+' · '+x.root_source+' · '+JSON.stringify(x.root_region)+' · 像素一致';f.append(i,c);document.getElementById('crops').append(f)})</script></html>'''
    page = page.replace('REPORT', json.dumps(text, ensure_ascii=False).replace('<', '\\u003c'), 1).replace('PAYLOAD', payload, 1)
    page = page.replace('Memory v2：', f'Memory {protocol_label}：')
    font_path = HERE / 'report-font.otf'
    if font_path.is_file():
        font_data = base64.b64encode(font_path.read_bytes()).decode()
        font_css = ("<style>@font-face{font-family:ReportCJK;src:url(data:font/otf;base64,"
                    + font_data + ") format('opentype');font-weight:100 900}"
                    "body,select{font-family:system-ui,ReportCJK,sans-serif}"
                    "pre{font-family:monospace,ReportCJK,sans-serif}</style>")
        page = page.replace('<h1>', font_css + '<h1>', 1)
    (HERE / 'report.html').write_text(page)
    print(json.dumps({'report': str(HERE / 'report.html'), 'snapshots': len(snapshots), 'crops': len(images), 'bytes': len(page.encode())}))


if __name__ == '__main__':
    main()
