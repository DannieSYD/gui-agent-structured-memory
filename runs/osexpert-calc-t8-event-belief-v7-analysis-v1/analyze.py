"""Read-only post-inference comparison; never available to the evaluated agent."""
import base64
import collections
import hashlib
import html
import io
import json
from pathlib import Path
import sys

sys.dont_write_bytecode=True
HERE=Path(__file__).resolve().parent
PROJECT=HERE.parents[1]
RUN=PROJECT/'runs/osexpert-calc-t8-event-belief-v7-v1'
CASE=RUN/'memory/libreoffice_calc/libreoffice_calc_T8'
sys.path.insert(0,str(PROJECT/'OpenVLHarness'))
sys.path.insert(0,'/xuanwu-tank/center/dannie/projects/26summer/projects/self-evolving-agents/harness-repro/benchmarks/OSWorld')
from PIL import Image
from metrics import episode,read,lines,sha
from graph_audit import actual_views,audit_graph,artifact_styles,file_receipt
from examples.desktop_payload_audit import PayloadAudit
from examples.desktop_event_log import replay
from examples.desktop_memory_eval_v2 import verify_previous
from artifact_dates import audit_dates
from artifact_input_diffs import audit_input_fills


def failure_category(tool,error):
    code=error.get('code','unknown');message=error.get('message','')
    if code=='invalid_tool_arguments_json':return 'format_json'
    if code=='multiple_tool_calls_not_allowed':return 'function_batch_limit'
    if code=='verification_retry_requires_change':return 'valid_repeated_evidence_guard'
    if code=='evidence_setup_rejected'and any(t in message for t in ['Unknown exact reference','requirement_id does not match']):return 'reference_or_operation_prerequisite'
    if code in {'evidence_setup_rejected','finish_review_rejected'}:return 'valid_evidence_or_workflow_guard'
    if code=='retryable_desktop_protocol':
        if'literal arguments'in message or'pyautogui calls'in message:return 'restricted_code_interface'
        return 'valid_reference_or_execution_readiness_guard'
    if code=='invalid_tool_arguments':return 'schema_or_argument'
    if code=='tool_execution_error'and'padding'in message:return 'zoom_parameter'
    if code in {'graph_consistency_rejected','retryable_graph_protocol'}:
        if'quote is absent'in message:return 'valid_original_source_guard'
        if'Additional properties'in message or "execution: 'graph'"in message:return 'schema_or_argument'
        if any(t in message for t in ['Unknown requirement ref','Unknown active goal','unknown goal','pending node IO','pending result','has not yet reached']):return 'graph_reference_selection'
        if'missing_information'in message:return 'graph_information_request'
        if any(t in message for t in ['unfinished leaf','choose a ready leaf']):return 'valid_execution_readiness_guard'
        if any(t in message for t in ['contradiction','finding_ids','goal assessment','goal outcome']):return 'valid_semantic_review_contract_guard'
        return 'graph_consistency_guard'
    if any(w in message for w in ['Anchor matches multiple','Flat anchors','already bound']):return 'valid_evidence_boundary_guard'
    return 'reference_or_operation_prerequisite'


def normalize(value):
    if isinstance(value,list):return [normalize(v)for v in value]
    if isinstance(value,dict):
        return {k:normalize(v)for k,v in value.items()if k not in {
            'assertion','observation','explanation','description','coverage_rationale','next_step','expected_observation'}}
    return value


def audit_failures(case):
    turns=read(case/'trajectory.json')['extra_records']['trajectory']['chat_history']
    errors=[];negative=[];seen={};repeated=[];successful_gestures=0
    for turn in turns:
        calls={c['id']:c for c in turn['assistant']['tool_calls']}
        viewpath=case/'memory/context_audit'/f"working-view-request-{turn['turn']:04d}.json"
        if not viewpath.exists():viewpath=case/'context_audit'/f"working-view-request-{turn['turn']:04d}.json"
        state=read(viewpath).get('state_version')if viewpath.exists()else None
        for response in turn['tool_responses']:
            call=calls.get(response.get('tool_call_id'),{})
            args=call.get('args')or{}
            if response.get('ok')and response.get('tool_name')=='Desktop_Action':successful_gestures+=len(args.get('steps',[]))
            if not response.get('ok'):
                error=response.get('error')or{};category=failure_category(response.get('tool_name'),error)
                signature=hashlib.sha256(json.dumps({'tool':response.get('tool_name'),'category':category,
                    'material_arguments':normalize(args),'environment_version':state},sort_keys=True).encode()).hexdigest()
                item={'turn':turn['turn'],'tool':response.get('tool_name'),'category':category,
                      'code':error.get('code'),'message':error.get('message'),'details':error.get('details'),
                      'commit':response.get('commit'),'material_signature':signature,'previous_same_material_turn':seen.get(signature)}
                if signature in seen:repeated.append(item)
                seen[signature]=turn['turn'];errors.append(item)
            proof=(response.get('result')or{}).get('verification')or{}
            rejected=[{'requirement_id':c['requirement_id'],'issues':c['runtime_issues']}for c in proof.get('claims',[])if not c['verified']]
            if rejected:negative.append({'turn':turn['turn'],'operation_ok':response['ok'],'rejected_claims':rejected,
                                         'recovery':(response.get('result')or{}).get('evidence_recovery')})
    categories={k:{'responses':sum(e['category']==k for e in errors),
                   'independent_turns':len({e['turn']for e in errors if e['category']==k})}for k in sorted({e['category']for e in errors})}
    mechanical={'format_json','function_batch_limit','restricted_code_interface','schema_or_argument','zoom_parameter'}
    coordination={'graph_reference_selection','graph_information_request','reference_or_operation_prerequisite'}
    return {'failed_responses':len(errors),'independent_failed_turns':len({e['turn']for e in errors}),
            'by_category':categories,'mechanical_failed_responses':sum(e['category']in mechanical for e in errors),
            'mechanical_failed_turns':len({e['turn']for e in errors if e['category']in mechanical}),
            'coordination_failed_turns':len({e['turn']for e in errors if e['category']in coordination}),
            'mechanical_or_coordination_turns':len({e['turn']for e in errors if e['category']in mechanical|coordination}),
            'rows':errors,'unpassed_verification_operations':negative,
            'unpassed_verification_turns':len({r['turn']for r in negative}),
            'independent_turns_with_failure_or_unpassed_verification':len({e['turn']for e in errors}|{r['turn']for r in negative}),
            'unchanged_material_failed_resubmissions':repeated,
            'explicit_same_evidence_retry_blocks':sum(e['code']=='verification_retry_requires_change'for e in errors),
            'successful_structured_gui_gestures':successful_gestures,
            'retry_definition':'Same canonical declared material arguments + environment version + failure class, excluding explanatory wording. Different inputs with the same reason are not automatically called invalid retries.'}


def workflow(case):
    trajectory=read(case/'trajectory.json')['extra_records']['trajectory']
    turns=trajectory['chat_history'];actions=lines(case/'actions.jsonl');finishes=lines(case/'memory/derived/finish_reviews.jsonl')
    if(case/'memory/events.jsonl').exists():state=replay(case/'memory/events.jsonl')
    else:
        finishes=lines(case/'memory/finish_reviews.jsonl')
        state=read(sorted((case/'memory').glob('snapshot_*.json'))[-1])
    endpoint=any(t.get('memory_termination')for t in turns)
    terminal=bool(actions and actions[-1]['command']in {'DONE','FAIL'}and actions[-1]['done'])
    return {'product_native_score':read(case/'summary.json').get('score'),
            'workflow_correctly_ended':bool(endpoint and terminal and finishes and not trajectory.get('error')),
            'explicit_terminal_control':actions[-1]['command']if terminal else None,
            'finish_receipt_count':len(finishes),'graph_all_nodes_verified':all(n['verified']for n in state['nodes'].values()),
            'finish_reviews':finishes,'terminal_qualification':state.get('finish_receipt'),
            'remaining_repairs':[k for k,n in state['nodes'].items()if n.get('kind')=='repair'and not n['verified']],
            'final_claim_assurance':read(case/'summary.json').get('memory_evidence',{}).get('claim_assurance_counts'),
            'agent_error':trajectory.get('error'),'native_score_is_not_model_validation':True}


def source_assurance_inputs():
    outcomes=lines(CASE/'memory/derived/verification_outcomes.jsonl')
    payloads={p['request']:p for p in lines(CASE/'payload_audit/http_payloads.jsonl')}
    audit=PayloadAudit(CASE/'payload_audit',counter=object());seen=set();checks=[]
    evidence={e['evidence_id']:e['provenance']for row in lines(CASE/'memory/derived/evidence_reads.jsonl')for e in row['resolved']}
    images={a['image_id']:CASE/f"{a['step']:04d}.png"for a in lines(CASE/'actions.jsonl')};images['input_image_1']=CASE/'0000.png'
    for outcome in outcomes:
        for claim in outcome['verification']['claims']:
            if not claim['verified']:continue
            key=(outcome['node'],claim['requirement_id'],tuple((p['crop_sha256'],tuple(p['region']),p['state_version'])for p in claim['observation_footprints']))
            if key in seen:continue
            seen.add(key);p=payloads[outcome['request']];body=json.loads(audit.restore(p['payload_manifest']));actual=[]
            for message in body['messages']:
                for part in message.get('content',[])if isinstance(message.get('content'),list)else[]:
                    if part.get('type')=='image_url':
                        with Image.open(io.BytesIO(base64.b64decode(part['image_url']['url'].split(',',1)[1])))as im:actual.append(im.convert('RGB').copy())
            for foot in claim['observation_footprints']:
                ev=evidence[foot['evidence_id']]
                with Image.open(CASE/'memory/derived'/ev['file'])as crop:crop_pixels=hashlib.sha256(crop.convert('RGB').tobytes()).hexdigest()
                present=any(hashlib.sha256(im.tobytes()).hexdigest()==crop_pixels for im in actual)
                form='exact_crop'
                if not present:
                    with Image.open(images[foot['root_image_id']])as source:
                        root=source.convert('RGB');root_hash=hashlib.sha256(root.tobytes()).hexdigest()
                        present=any(im.size==root.size and hashlib.sha256(im.tobytes()).hexdigest()==root_hash
                            and hashlib.sha256(im.crop(tuple(foot['region'])).tobytes()).hexdigest()==crop_pixels for im in actual)
                    form='exact_full_frame_contains_fixed_region'
                # A carried prior claim is allowed to reuse its already audited
                # proof. Find its earliest successful assessment, not new pixels
                # in every later aggregation turn.
                checks.append({'node':outcome['node'],'requirement_id':claim['requirement_id'],'assessment_request':outcome['request'],
                    'evidence_id':foot['evidence_id'],'actual_input_contains_scoped_pixels':present,
                    'evidence_form':form,'wire_sha256':p['wire_sha256'],'assurance':claim['verification_level']})
    return checks


def main():
    assert read(RUN/'progress.json')['state']=='finished'
    summary=read(RUN/'summary.json');manifest=read(RUN/'manifest.json')
    preserved=[verify_previous(p)for p in sorted(HERE.glob('*.integrity-before.json'))]
    for name,digest in manifest['source_sha256'].items():assert sha(RUN/'source_snapshot'/name)==digest
    previous=read(PROJECT/'runs/osexpert-calc-t8-graph-usability-analysis-v1/report.json')['new_B']
    oldcase=PROJECT/'runs/osexpert-calc-t8-graph-usability-b-v2/memory/libreoffice_calc/libreoffice_calc_T8'
    new=episode('B-event-belief-v7',summary['tasks'][0]);views=actual_views();graph=audit_graph(views)
    request_audit=PayloadAudit(CASE/'payload_audit',counter=object())
    for payload in lines(CASE/'payload_audit/http_payloads.jsonl'):
        actual=json.loads(request_audit.restore(payload['payload_manifest']))
        assert actual['parallel_tool_calls']is False and actual['max_tokens']==4096
    graph.pop('legacy_context_footer_limitation',None)
    graph['program_maintained_aggregation']=[d for e in lines(CASE/'memory/events.jsonl')for d in e['data'].get('decisions',[])]
    graph['original_scope_tracking_methods']=lines(CASE/'memory/derived/tracking_methods.jsonl')
    raw_turns=read(CASE/'trajectory.json')['extra_records']['trajectory']['chat_history']
    graph['rejected_finding_proposals']=[
        {'request':t['turn'],'findings':c['args']['graph']['findings'],'tool_responses':t['tool_responses']}
        for t in raw_turns for c in t['assistant']['tool_calls']
        if(c.get('args')or{}).get('graph',{}).get('findings')
        and any(not r.get('ok')and r.get('tool_call_id')==c['id']for r in t['tool_responses'])]
    failures={'previous_B':audit_failures(oldcase),'new_B':audit_failures(CASE)}
    ending={'previous_B':workflow(oldcase),'new_B':workflow(CASE)}
    comparisons={}
    for field in ['input','output']:
        comparisons[field+'_known_change']=new['known_provider_token_totals'][field]/previous['known_provider_token_totals'][field]-1
    totals=lambda row:row['known_provider_token_totals']['input']+row['known_provider_token_totals']['output']
    comparisons['total_known_tokens_change']=totals(new)/totals(previous)-1
    for node in graph['semantic_failure_updates']:
        resolved=node['final_node'].get('resolved_by')
        node['first_recorded_resolution_requests']=resolved['request']-node['discovered_request']if resolved else None
        node['currently_closed']=node['final_node']['verified']
        node['discovery_to_current_resolution_requests']=resolved['request']-node['discovered_request']if resolved and node['currently_closed']else None
    graph['finding_closure_latency_summary']={
        'committed_findings':len(graph['semantic_failure_updates']),
        'currently_closed_findings':sum(n['currently_closed']for n in graph['semantic_failure_updates']),
        'empty_sample_is_not_zero_latency_or_task_success':not bool(graph['semantic_failure_updates'])}
    assurance=source_assurance_inputs()
    (HERE/'new_raw_integrity_after.json').write_text(json.dumps(file_receipt(RUN),indent=2))
    interrupted=None
    combined_known=totals(new)
    comparisons['all_attempts_known_tokens_change']=combined_known/totals(previous)-1
    report={'complete':True,'previous_B':previous,'new_B':new,'failures':failures,'workflow':ending,
            'interrupted_attempt':interrupted,'all_new_attempts_known_tokens':combined_known,
            'graph_audit':graph,'actual_assurance_input_checks':assurance,'artifact_style_review':artifact_styles(),
            'comparison':comparisons,'old_results_unchanged':preserved,'settings':manifest['settings'],'budgets':manifest['budgets_B'],
            'configuration_changes':manifest['changes_from_old_B'],'limitations':manifest['comparison_limitations'],
            'staged_validation':read(HERE/'validation.json'),'new_run':str(RUN),'analysis':str(HERE)}
    report['date_representation_audit']=audit_dates(RUN,read(RUN/'task.json'))
    report['input_fill_audit']=audit_input_fills(RUN,read(RUN/'task.json'))
    (HERE/'date_representation_audit.json').write_text(json.dumps(report['date_representation_audit'],ensure_ascii=False,indent=2))
    # Spreadsheet diffs may contain native datetime values. The underlying
    # workbooks remain in the raw archive; render their values explicitly.
    report=json.loads(json.dumps(report,ensure_ascii=False,default=str))
    (HERE/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2))
    text='# 事件日志与异常更新：v7 对照 v6\n\n'
    text+='原生产物通过、模型 M/P 验证、任务流程正确结束分开统计。合法的范围、锚点、新鲜度拒绝不算接口故障。\n\n'
    headers=['版本','原生评分','状态','有效响应','操作批次','失败响应/独立轮','格式/参数轮','图/引用协调轮','验证未通过轮','输入 token','输出 token','正确结束']
    rows=[]
    for label,r,key in [('前一版 B-v6',previous,'previous_B'),('新版 B-v7',new,'new_B')]:
        f=failures[key];w=ending[key]
        rows.append([label,r['summary'].get('score'),r['summary']['status'],r['valid_responses'],r['summary'].get('steps'),
                     f'{f["failed_responses"]}/{f["independent_failed_turns"]}',f['mechanical_failed_turns'],f['coordination_failed_turns'],f['unpassed_verification_turns'],
                     r['known_provider_token_totals']['input'],r['known_provider_token_totals']['output'],w['workflow_correctly_ended']])
    text+='| '+' | '.join(headers)+' |\n|'+'---|'*len(headers)+'\n'+'\n'.join('| '+' | '.join(map(str,row))+' |'for row in rows)+'\n\n'
    text+=f'已知总 token 变化 {comparisons["total_known_tokens_change"]:+.1%}。缓存不从输入量扣除，失败缺 usage 单列未知；规划、记忆维护、验证与 recall 均包含在同一主模型预算，没有辅助模型。\n\n'
    text+='本轮 v7 只有一次正式尝试，没有中断后重跑。全部 API 尝试、失败和未知用量均保留。\n\n'
    for label,r,key in [('前一版',previous,'previous_B'),('新版',new,'new_B')]:
        text+=f'## {label}\n\n失败分类：{json.dumps(failures[key]["by_category"],ensure_ascii=False)}。\n\n'
        text+=f'调用失败或验证未通过的独立轮次合计 {failures[key]["independent_turns_with_failure_or_unpassed_verification"]}。验证操作成功但 claim 未通过仍计入拒绝统计；不能凭工具 ok=true 宣称验证成功。\n\n'
        text+=f'原生分项 {r["native_rule_scores"]}；HTTP {r["HTTP"]}；无 usage 尝试 {r["provider_usage_unknown_attempts"]}；缺少缓存拆分的输入 token {r["prompt_tokens_with_unknown_cache_partition"]}。\n\n'
        text+=f'主模型阶段用量：{json.dumps(r["phase_model_usage"],ensure_ascii=False)}。阶段按响应操作分类，不能凭 usage 精确拆分一次响应内的规划与动作 token。\n\n'
        text+=f'流程与模型保证：{json.dumps(ending[key],ensure_ascii=False)}。\n\n'
        text+=f'同材料失败重提 {len(failures[key]["unchanged_material_failed_resubmissions"])} 次；该定义不把换了输入但仍未成功的补证都称为无效重试。\n\n'
    review=HERE/'qualitative_review.md'
    if review.exists():text+=review.read_text()+'\n\n'
    text+='## 解释边界\n\n'+'\n'.join('- '+s for s in manifest['comparison_limitations'])+'\n'
    text+='\n本地文本估算不含图片开销、使用不同于 Kimi 的分词口径；服务商 usage 另列。这里只约束实际模型输入，宿主仍保留完整归档。原生通过不等于全部格式保真。\n'
    (HERE/'report.md').write_text(text)
    data=json.dumps(report,ensure_ascii=False).replace('<','\\u003c')
    page='''<!doctype html><html lang="zh"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>B-v7 event belief comparison</title><style>body{max-width:1200px;margin:30px auto;padding:0 20px;background:#10151d;color:#edf2f8;font:16px/1.65 system-ui}h1{font-size:27px}table{border-collapse:collapse;width:100%;font-variant-numeric:tabular-nums}td,th{padding:9px;border-bottom:1px solid #3a495b;text-align:left}pre{white-space:pre-wrap;overflow-wrap:anywhere;background:#1c2938;border-radius:10px;padding:15px}.overflow{overflow-x:auto}svg{width:100%;background:#192838;border-radius:10px}svg text{fill:#d4e1ee;font-size:12px}select{font:inherit}details{margin:18px 0}</style><h1>事件日志与异常更新：v7 对照 v6</h1><p id="outcome"></p><p>同一开发任务、模型与推理预算；各一次。合法验证拒绝、机械错误和后端错误分别统计。</p><div class="overflow"><table id="comparison"></table></div><h2>实际输入中的任务图</h2><label>模型请求 <select id="request"></select></label><div id="graph" class="overflow"></div><pre id="goal-state"></pre><h2>逐轮实际 HTTP 输入</h2><select id="arm"></select><div id="charts"></div><details><summary>具体修复链路、所有限制与用量</summary><pre id="summary"></pre></details><details><summary>完整审计 JSON</summary><pre id="raw"></pre></details><script>const REPORT=REPORT_DATA,ROWS=ROW_DATA,TRACE=TRACE_DATA,NS='http://www.w3.org/2000/svg';const table=document.getElementById('comparison'),th=table.createTHead().insertRow(),tbody=table.createTBody();HEADER_DATA.forEach(v=>{const x=document.createElement('th');x.textContent=v;th.append(x)});ROWS.forEach(r=>{const row=tbody.insertRow();r.forEach(v=>row.insertCell().textContent=v)});const w=REPORT.workflow.new_B;document.getElementById('outcome').textContent=`产物原生评分 ${w.product_native_score}；流程正确结束 ${w.workflow_correctly_ended}；全部图节点通过验证 ${w.graph_all_nodes_verified}。正式复评已知总 token 变化 ${(REPORT.comparison.total_known_tokens_change*100).toFixed(1)}%。单题结果不能证明总体收益。`;const arm=document.getElementById('arm'),arms=[REPORT.previous_B,REPORT.new_B];arms.forEach((r,i)=>arm.add(new Option(r.label,i)));function chart(title,series){const rows=arms[arm.value].curves,W=1120,H=240,L=65,B=200,M=Math.max(1,...series.flatMap(s=>rows.map(r=>r[s[0]]||0)));const svg=document.createElementNS(NS,'svg');svg.setAttribute('viewBox',`0 0 ${W} ${H}`);function node(t,a,txt){const x=document.createElementNS(NS,t);Object.entries(a).forEach(([k,v])=>x.setAttribute(k,v));if(txt)x.textContent=txt;svg.append(x);return x}node('text',{x:L,y:22},title+' · max '+M.toLocaleString());series.forEach(([k,label,c],i)=>{const d=rows.filter(r=>r[k]!=null).map((r,j)=>`${j?'L':'M'} ${L+(r.turn-1)*(W-L-25)/Math.max(1,rows.length-1)} ${B-r[k]/M*(B-45)}`).join(' ');node('path',{d,stroke:c,fill:'none','stroke-width':2});node('text',{x:L+i*340,y:230,style:'fill:'+c},label)});document.getElementById('charts').append(svg)}function render(){document.getElementById('charts').replaceChildren();chart('实际输入与本地文本估算',[['provider_input','实际输入（含图片）','#75c3ff'],['estimated_text_tokens','文本估算','#82dda7']]);chart('缓存输入',[['cached_input','cached','#b29cfa'],['uncached_input','uncached','#eeb176']]);chart('图片与快照',[['image_count','图片块','#efc070'],['snapshot_count','快照标记','#7fdddd']])}arm.value=1;arm.onchange=render;render();const requestSelect=document.getElementById('request');TRACE.forEach((v,i)=>requestSelect.add(new Option('Turn '+v.request+' · '+v.id,i)));function showGraph(){const v=TRACE[requestSelect.value],nodes=v.goal_frontier,map=Object.fromEntries(nodes.map(n=>[n.id,n]));function depth(n){return n.parent&&map[n.parent]?1+depth(map[n.parent]):0}const width=Math.max(700,...nodes.map(n=>depth(n)*270+260)),height=Math.max(100,nodes.length*66+35);const svg=document.createElementNS(NS,'svg');svg.setAttribute('viewBox',`0 0 ${width} ${height}`);svg.style.minWidth=width+'px';const positions=Object.fromEntries(nodes.map((n,i)=>[n.id,[20+depth(n)*270,20+i*66]]));function node(t,a,txt){const x=document.createElementNS(NS,t);Object.entries(a).forEach(([k,val])=>x.setAttribute(k,val));if(txt)x.textContent=txt;svg.append(x);return x}nodes.forEach(n=>{if(map[n.parent]){const [x,y]=positions[n.id],[px,py]=positions[n.parent];node('path',{d:`M ${px+220} ${py+22} L ${x} ${y+22}`,stroke:'#72889f',fill:'none'})}});nodes.forEach(n=>{const [x,y]=positions[n.id];const rect=node('rect',{x,y,width:220,height:45,rx:7,fill:n.verified?'#275f49':(v.active_nodes[n.id]||{}).finding?'#6d3541':'#2b4a69',stroke:n.id===v.focus?'#ecd487':'#6f869f'});rect.style.cursor='pointer';rect.onclick=()=>document.getElementById('goal-state').textContent=JSON.stringify(v.active_nodes[n.id]||n,null,2);node('text',{x:x+8,y:y+17},n.id.slice(0,30));node('text',{x:x+8,y:y+35},n.work_state+' · '+n.verified)});document.getElementById('graph').replaceChildren(svg);document.getElementById('goal-state').textContent=JSON.stringify(v.active_nodes[v.focus]||v,null,2)}requestSelect.value=TRACE.length-1;requestSelect.onchange=showGraph;showGraph();document.getElementById('summary').textContent=SUMMARY_DATA;document.getElementById('raw').textContent=JSON.stringify(REPORT,null,2);</script></html>'''
    page=page.replace('<p id="outcome">','<p style="color:#ffb3ad"><strong>本轮仍未通过，任务验证和退出未闭环。</strong></p><p id="outcome">',1)
    page=page.replace('同一开发任务、模型与推理预算；各一次。','同一开发任务、模型与推理预算；各一次正式复评。v7 单次尝试的全部开销均保留。',1)
    replacements={'REPORT_DATA':data,'ROW_DATA':json.dumps(rows,ensure_ascii=False),'TRACE_DATA':json.dumps([{'request':n,**e['view']}for n,e in views.items()],ensure_ascii=False).replace('<','\\u003c'),
                  'HEADER_DATA':json.dumps(headers,ensure_ascii=False),'SUMMARY_DATA':json.dumps(text,ensure_ascii=False).replace('<','\\u003c')}
    for key,value in replacements.items():page=page.replace(key,value,1)
    if(HERE/'report-font.otf').exists():page=page.replace('</style>','@font-face{font-family:ReportCJK;src:url(data:font/otf;base64,'+base64.b64encode((HERE/'report-font.otf').read_bytes()).decode()+')}body,pre,select,text{font-family:system-ui,ReportCJK,sans-serif}</style>',1)
    (HERE/'report.html').write_text(page)
    print(json.dumps({'comparison':rows,'total_known_tokens_change':comparisons['total_known_tokens_change'],'workflow':ending,'preserved':preserved},ensure_ascii=False))


if __name__=='__main__':main()
