"""Local standalone result/evidence report; no publication or model requests."""
import base64
import html
import json
from pathlib import Path

HERE=Path(__file__).resolve().parent
PROJECT=HERE.parents[1]
RUN=PROJECT/'runs/osexpert-calc-t8-structured-memory-v3-scopeguard-v1'
CASE=RUN/'memory/libreoffice_calc/libreoffice_calc_T8'


def read(p):return json.loads(p.read_text())
def lines(p):return [json.loads(x) for x in p.read_text().splitlines()] if p.exists() else []
def esc(x):return html.escape(str(x))
def data_url(p):return 'data:image/png;base64,'+base64.b64encode(p.read_bytes()).decode()
def number(x):return '—' if x is None else str(x)


def main():
    report=read(HERE/'report.json');assert report['complete']
    current=report['cases']['memory'];audit=current['memory_audit'];turns=current['turn_analysis']
    old=report['v2_2_memory'];v1=report['v1_memory']
    rows=[('v1',v1),('v2.2',old),('v3',current)]
    headers=['版本','有效原生总分','状态','任务分钟','逻辑请求','桌面记录','记忆调用','HTTP 429 / 503']
    cells=[[name,number(c['effective_strategy_score']),c['status'],f"{c['seconds']/60:.2f}",c['api']['requests'],c['steps'],c['turn_analysis']['memory_calls'],f"{c['HTTP'].get('429',0)} / {c['HTTP'].get('503',0)}"] for name,c in rows]
    mdtable=['| '+' | '.join(headers)+' |','| '+' | '.join(['---']*len(headers))+' |']+['| '+' | '.join(map(str,row))+' |' for row in cells]
    rule_names=['Sheet1 数据','Sheet1 行隐藏','Sheet2 数据','Sheet2 背景（含空白区域）']
    native_rows=[[rule_names[i],v1['native_rule_scores'][i]['score'],old['native_rule_scores'][i]['score'],r['score']] for i,r in enumerate(current.get('native_rule_scores',[]))]
    artifacts=current['artifact_audit']
    hidden={k:len(v) for k,v in artifacts.get('hidden_rows',{}).items()}
    red={k:sum(str(v.get('rgb',''))[-6:].lower()=='ff0000' for v in values) for k,values in (current.get('direct_solid_fills') or {}).items()}
    finishes=audit['finish_reviews'];final=finishes[-1] if finishes else None
    obligations=final['all_obligations'] if final else [
        {'node_id':key,'requirement_id':req['id'],'model_verdict':next((c['verdict'] for c in node.get('verification',{}).get('claims',[]) if c['requirement_id']==req['id']),'unassessed')}
        for key,node in audit['final_nodes'].items() for req in node['requirements']]
    unknown_count=len(obligations)
    claim_count=sum(len(p['claims']) for p in lines(CASE/'memory/claim_verifications.jsonl'))
    outcome=('原生评分通过。' if current['effective_strategy_score']==1 else '原生评分未通过。' if current['strategy_outcome_defined'] else '本轮因基础设施/推理错误中断，暂无有效新策略成绩。')
    diagnostic=''
    review_path=HERE/'post_inference_review.json'
    if review_path.exists():
        diagnostic='''
## 本次失败与机制边界

本轮再次把“隐藏”解释为隐藏单元格显示：26 个原 N/A 单元格实际为白色字体、数字格式 `;;;`，但没有任何隐藏行。因此 Sheet1 行隐藏分项为 0；其余三个原生分项为 1。值/公式变化为 0，日历纯红背景单元格为 44。该原生失败不能归因于 API、预算耗尽或评分器变化。

四条模型 claim 均保留 resource_coverage=unknown；两个保留性要求缺乏初始/当前比较，所有引用也早于最后桌面版本。模型没有尝试改 evidence.scope，也没有使用可选 pixel targets/comparisons；本轮不能声称实际检验了这些比较路径或观测到了一次被拦截的 scope 攻击。攻击防护另有通用回归及真实旧声明的离线回放支持。

两个失败记忆调用分别是裁剪坐标超出 Zoom 图边界、verify 缺少 node_id；均在同一根节点修正，最终任务图只有一个节点，没有恢复递归。最长连续 5 次记忆块包含这两次失败，也包含有效的读取、评估和结束 review。

模型最终回答只有 `Done`，未知项保存在 finish_review 中，没有在最后自然语言回答中展开。v3 关闭了机器端的标签扩权路径，但没有解决本次目标误解，也没有提供全局语义审计。允许带未知结束是明确的策略变化，不能假装保持了旧完成门槛。

原始辅助元数据有一项旧代码恒定写入的 `subtask_completion_is_model_verified=true`，与 v3 实际快照不符。原始文件保留不改，derived report 已纠正为 false/0；未来元数据写入也已修正。该修正发生在推理后，不改变本轮输入、轨迹或评分；实际执行代码仍以 source_snapshot 为准。
'''
    text=f'''# Calc T8：v3 证据范围修复与全新复评

{outcome} 这与 memory 是否证明所有要求分开记录。v2.2 的原生 1 分仍完整保留，不能用该分数证明其验证机制完备。

## 新旧结果

{chr(10).join(mdtable)}

桌面记录包含 DONE。v1 的请求起始间隔约 20 秒；v2.2/v3 为约 60 秒，初始冷却 120 秒。三版均为 Kimi K3、75 次逻辑请求、4096 输出 token、HTTP 180 秒、最多额外重试 10 次（11 次尝试），无任务总时限或额外桌面步数上限。重试不另扣逻辑轮次。不能将跨版耗时差异单独归因于 memory。

原生四分项（v1 / v2.2 / v3）：{json.dumps(native_rows,ensure_ascii=False)}。

保存产物：值/公式变化 {artifacts.get('value_or_formula_changes')} 个；各页隐藏行数 {hidden}；直接纯红填充数 {red}；非背景样式原始差异 {current.get('non_background_style_difference_count')} 处。原始差异可能含 LibreOffice 序列化差异，不能声称所有无关格式严格不变。详见原生分项及保存文件哈希。
{diagnostic}

## 修复保证与能力变化

- 不可变来源、实际像素范围、捕获版本和哈希，与模型填写的 claim/resource scope 分开。首次自报标签也不可信；任何 link.scope 都不参与覆盖计算。
- 精确的同帧矩形并集可检查像素目标覆盖。重复、重叠、嵌套裁剪不增加未观察区域；真实新裁剪可以扩展实际覆盖。
- 可对已有截图作初始/当前 RGBA 比较，逐像素报告差异，不缩放、不推断对应关系。它只保证具体像素，不保证资源身份、隐藏内容或全局未修改。
- 局部最终图不能证明全局保留要求；即使对应像素完全相同，全局保留仍为 unknown。自然语言语义、资源对应和原始需求完整性仍非独立验证。
- v3 有意不在推理期将语义 verified 置 true。finish_review 明确记录所有要求、模型判断、未评估项和未知，随后允许 DONE 结束；它不清除未知。新动作/需求/证明修订后需要重新 review。

这改变了 prompt、memory schema、证明语义、依赖 focus 和结束条件；不是仅更换存储的同策略对照。桌面/缩放工具和环境可观察性不变；没有新增文件读取、状态差异工具、推理期 grader 或 gold。像素比较只使用已有观测。原生评分器及任务定义保持原样。

## scope 漏洞是否仍存在

离线回放 v2.2 的两次原始根节点声明（record_0061 与 record_0063，对应 T62/T64）：v3 均保持 resource_coverage=unknown、verified=false；改成整本文档标签不会清除未知。此回放没有新模型请求，也不是新的原生评测。证据原图、原声明和回放结果均保留在 scope_attack_replay.json。

本轮实际推理：{len(audit['scope_relabel_events'])} 次相同物理证据的标签变化事件；{claim_count} 条 claim 评估；{len(audit['checked_pixel_targets'])} 项像素目标和 {len(audit['checked_pixel_comparisons'])} 项像素比较通过独立离线复算。全部声明的资源覆盖仍为 unknown，没有推理期语义硬验证。

finish_review 次数 {len(finishes)}（若未调用，则按最终任务图记录所有未验证要求）； {unknown_count} 条未独立验证的节点要求（含父子重复要求），其中 {sum(x['model_verdict']=='unassessed' for x in obligations)} 条未评估。结束推理不代表这些要求已被 memory 证明。原生 N 分数来自推理后的整题评分，与 M 的自评/未知分开。

## 实际记忆使用与开销

{audit['records']} 条 I/O、{audit['snapshots']} 份不可变快照；{audit['accepted_model_requests_with_view']} 次有效模型响应带有已核验的客户端快照视图，{audit['reference_operations']} 次实际 recall、{len(audit['crop_checks'])} 张实际裁剪。像素与真实原图逐项相符；这不测量模型内部注意力。

本次 {turns['memory_calls']} 次记忆调用，相关 API 总时间 {turns['memory_call_API_seconds']:.2f} 秒；失败调用 {turns['failed_memory_calls']} 次，相关 API 时间 {turns['failed_memory_call_API_seconds']:.2f} 秒，completion token {turns['failed_memory_completion_tokens']}。最长连续记忆块：{turns['longest_consecutive_memory_block']}。失败调用数只是可确认 bookkeeping 预算消耗的下限；耗时包括限流/重试，不能当作可直接节省的时间，其余连续记忆操作可能有用。

v2.2 为 21 次记忆调用、0 次失败、最长连续 5 次；v1 为 29 次、4 次失败、最长连续 18 次。这是各单次轨迹的观测值，不是稳定效率结论。

实际 HTTP {current['HTTP']}，有效响应 {current['model_responses']}；终止错误 {current.get('agent_error')}。服务错误与预算耗尽分别保留，不归为统一模型能力失败。协议错误 {audit['protocol_error_count']} 次，所有事务均验证任务事实/focus/版本未改变；执行不确定错误 {audit['uncertain_execution_errors']} 次。

## 可复核性与限制

v1 的 196 个文件和 v2.2 的 281 个文件逐项哈希、完整目录清单保持不变；执行源码/输入/任务哈希已核验。原生 grader 与预检源码一致。61 项离线测试（17 项 v3 合成/回归）和 Ruff 通过，包括真实 Agent/Adapter 的 8 次离线请求完整循环；没有 GPU 或联网测试。

原始推理位于 {RUN.relative_to(PROJECT)}；报告、scope_attack_replay.json、claim/evidence、finish_review、保存文件、原生分项、限流日志和冻结清单均保留。公开 baseline 页面与本地开发报告分开。

仅单个开发案例、单次新推理，没有有效新配对对照。不能据此声称泛化提升或 memory 独立因果收益。v3 拒绝伪装硬证明的代价是更保守：它不提供通用文件/资源语义审计，因而保留未知。模型也仍可能遗漏需求或作出错误自然语言判断。
'''
    (HERE/'report.md').write_text(text)
    def table(headers,cells):return '<table><thead><tr>'+''.join('<th>'+esc(x)+'</th>' for x in headers)+'</tr></thead><tbody>'+''.join('<tr>'+''.join('<td>'+esc(x)+'</td>' for x in row)+'</tr>' for row in cells)+'</tbody></table>'
    root=CASE/'memory'
    snapshots=[read(p) for p in sorted(root.glob('snapshot_*.json'))]
    records=lines(root/'records.jsonl');proofs=lines(root/'claim_verifications.jsonl')
    crops=[{**c,'image':data_url(PROJECT/c['crop'])} for c in audit['crop_checks']]
    payload=json.dumps({'snapshots':snapshots,'records':records,'proofs':proofs,'crops':crops},ensure_ascii=False).replace('<','\\u003c')
    page='''<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Calc T8 · v3 scope guard</title><style>body{max-width:1120px;margin:32px auto;padding:0 20px;background:#f3f6fa;color:#172b43;font:16px/1.7 system-ui}section,article{background:white;border:1px solid #d9e0eb;border-radius:12px;margin:20px 0;padding:22px}h1{line-height:1.3}pre{white-space:pre-wrap;overflow-wrap:anywhere;font:13px/1.7 monospace;background:#edf2f8;padding:16px}select{font:inherit;max-width:100%;padding:7px}table{width:100%;border-collapse:collapse;font-size:14px}th,td{padding:9px;border-bottom:1px solid #dde4ed;text-align:left}.scroll{overflow:auto}.node{padding:9px;margin:7px;border-left:4px solid #c27e10;background:#f5f1e8}.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(240px,1fr));gap:20px}img{max-width:100%;height:auto}figcaption{font-size:13px;overflow-wrap:anywhere}a{color:#125da8}.pill{padding:7px 12px;background:#e4eefb;border-radius:8px;display:inline-block;margin:4px}</style>
<h1>Calc T8：证据范围修复与全新复评</h1><p>原生整题评分与 memory 语义未知分别保留 · 原始历史运行不变</p>
<article><div id="summary"></div><div class="scroll">TABLE</div><h3>原生评分分项</h3><div class="scroll">NATIVE</div><p>v3 不把 scope 标签作为覆盖证明，也不以结束推理代表所有要求已验证。新旧策略和结束条件不同，单个开发案例不能证明泛化收益。</p></article>
<section><h2>真实状态快照</h2><select id="snapshots"></select><div id="graph"></div><details><summary>节点、声明与模型判断</summary><pre id="nodes"></pre></details></section>
<section><h2>实际工具 I/O</h2><select id="records"></select><pre id="record"></pre></section>
<section><h2>有界证据评估</h2><select id="proofs"></select><pre id="proof"></pre></section>
<section><h2>完整对比与限制</h2><a href="report.json">审计 JSON</a> · <a href="report.md">Markdown</a> · <a href="scope_attack_replay.json">旧漏洞离线回放</a><pre id="report"></pre></section>
<h2>真实观测裁剪</h2><div id="crops" class="grid"></div>
<script>const evidence=PAYLOAD;const s=document.getElementById('snapshots'),r=document.getElementById('records'),p=document.getElementById('proofs');function opt(parent,label,value){const x=document.createElement('option');x.textContent=label;x.value=value;parent.append(x)}evidence.snapshots.forEach((x,i)=>opt(s,x.id+' · '+x.last_record,i));evidence.records.forEach((x,i)=>opt(r,x.id+' · '+x.tool+' · '+(x.ok?'ok':x.error_kind||'error'),i));evidence.proofs.forEach((x,i)=>opt(p,x.node+' · v'+x.state_version+' · unknown',i));function graph(){const x=evidence.snapshots[+s.value],g=document.getElementById('graph');g.replaceChildren();Object.values(x.nodes).forEach(n=>{const d=document.createElement('div');d.className='node';d.textContent=n.id+' · '+n.label+' · memory语义：'+(n.verification?.semantic_verification?'已验证':'未独立验证')+(n.native_verification?' · N：原生得分 '+n.native_verification.score:'');g.append(d)});document.getElementById('nodes').textContent=JSON.stringify(x.nodes,null,2)}function record(){document.getElementById('record').textContent=JSON.stringify(evidence.records[+r.value],null,2)}function proof(){document.getElementById('proof').textContent=JSON.stringify(evidence.proofs[+p.value]||{note:'没有记录 verify；未知仍保留'},null,2)}s.onchange=graph;r.onchange=record;p.onchange=proof;s.value=evidence.snapshots.length-1;graph();record();proof();evidence.crops.forEach(x=>{const f=document.createElement('figure'),i=document.createElement('img'),c=document.createElement('figcaption');i.src=x.image;i.alt=x.evidence_id;i.loading='lazy';c.textContent=x.evidence_id+' · '+x.root_source+' · '+JSON.stringify(x.root_region)+' · 原图像素一致';f.append(i,c);document.getElementById('crops').append(f)});document.getElementById('report').textContent=REPORT;document.getElementById('summary').textContent=SUMMARY;</script></html>'''
    page=page.replace('TABLE',table(headers,cells)).replace('NATIVE',table(['分项','v1','v2.2','v3'],native_rows)).replace('PAYLOAD',payload).replace('REPORT',json.dumps(text,ensure_ascii=False).replace('<','\\u003c')).replace('SUMMARY',json.dumps(f"{outcome} {current['api']['requests']}/75 次请求 · {current['steps']} 个桌面记录 · {current['seconds']/60:.1f} 分钟 · {unknown_count} 条要求未独立验证",ensure_ascii=False))
    font=HERE/'report-font.otf'
    if font.exists():
        css="<style>@font-face{font-family:ReportCJK;src:url(data:font/otf;base64,"+base64.b64encode(font.read_bytes()).decode()+") format('opentype')}body,select{font-family:system-ui,ReportCJK,sans-serif}pre{font-family:monospace,ReportCJK,sans-serif}</style>"
        page=page.replace('<h1>',css+'<h1>',1)
    (HERE/'report.html').write_text(page)
    print(json.dumps({'html_bytes':len(page.encode()),'snapshots':len(snapshots),'records':len(records),'proofs':len(proofs),'crops':len(crops)}))


if __name__=='__main__':main()
