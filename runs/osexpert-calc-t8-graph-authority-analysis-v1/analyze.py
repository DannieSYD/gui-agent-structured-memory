"""Offline audit of the new B; never called by the inference capabilities."""
import collections
import base64
import difflib
import hashlib
import html
import io
import json
from pathlib import Path
import sys

HERE=Path(__file__).resolve().parent
PROJECT=HERE.parents[1]
RUN=PROJECT/'runs/osexpert-calc-t8-graph-authority-b-v1'
CASE=RUN/'memory/libreoffice_calc/libreoffice_calc_T8'
sys.path.insert(0,str(HERE))
sys.path.insert(0,str(PROJECT/'OpenVLHarness'))
sys.path.insert(0,'/xuanwu-tank/center/dannie/projects/26summer/projects/self-evolving-agents/harness-repro/benchmarks/OSWorld')
from metrics import episode,read,lines,sha
from examples.desktop_payload_audit import PayloadAudit
from examples.desktop_memory_eval_v2 import verify_previous


def actual_views():
    receipts=lines(CASE/'context_audit/context_compilations.jsonl')
    by_request={r['request']:r for r in receipts if r.get('budget_satisfied')}
    audit=PayloadAudit(CASE/'payload_audit',counter=object()); result={}
    for row in lines(CASE/'payload_audit/http_payloads.jsonl'):
        request=row['request']
        if request in result:continue
        body=json.loads(audit.restore(row['payload_manifest']))
        text=body['messages'][2]['content'][0]['text']
        parsed=json.loads(text.split('>\n',1)[1].split('\n</structured-memory>',1)[0])['working_context']
        receipt=by_request[request]; saved=read(CASE/'context_audit'/receipt['current_view']['file'])
        assert parsed==saved,'Working view file differs from actual HTTP input'
        result[request]={'view':parsed,'recent':body['messages'][3:],
                         'recent_group_source_indices':receipt['recent_group_source_indices'],
                         'omitted_groups':receipt['omitted_groups'],'wire_sha256':row['wire_sha256']}
    return result


def audit_graph(views):
    transitions=lines(CASE/'memory/graph_transitions.jsonl')
    records=lines(CASE/'memory/records.jsonl')
    snapshots={p.stem:read(p)for p in (CASE/'memory').glob('snapshot_*.json')}
    final=snapshots[sorted(snapshots)[-1]]
    # Validate the real pre-tool graph snapshot, not a decorative plan counter.
    execution=[];before=None
    for record in records:
        if record['tool']=='Graph_Update':
            before=snapshots[record['output']['mermaid']]
        if record['tool']!='Desktop_Action' or not record['ok']:continue
        args=json.loads(record['input']['text'])
        if args['command']=='DONE':continue
        assert before is not None
        focus=record['node'];node=before['nodes'][focus]
        unfinished_children=[k for k,n in before['nodes'].items()if n['parent']==focus and not n['verified']]
        unverified_dependencies=[k for k in node['depends_on']if not before['nodes'][k]['verified']]
        assert not unfinished_children and not unverified_dependencies
        execution.append({'record_id':record['id'],'node':focus,'actual_pre_tool_snapshot':before['id'],
                          'ready_leaf':True,'plan':node['plan'],'original_requirement_refs':node['source_requirements']})
    failure_rows=[]
    for event in transitions:
        if event['event']!='semantic_failure_committed':continue
        key=event['node'];finding=event['finding'];persisted=[];lost=[];evicted=[]
        superseding=[e['model_request']for e in transitions if e['event']=='semantic_failure_committed'
                     and e['node']==key and e['model_request']>event['model_request']]
        next_discovery=min(superseding)if superseding else None
        for number,entry in views.items():
            if number<=event['model_request']:continue
            if next_discovery is not None and number>next_discovery:continue
            state=next((n for n in entry['view']['goal_frontier']if n['id']==key),None)
            if not state or state['verified']:continue
            detail=entry['view']['active_nodes'].get(key,{})
            exact=detail.get('known_failure',{}).get('summary')==finding['summary']
            (persisted if exact else lost).append(number)
            source_texts=[p['text']for p in finding['source_public_notes']]
            recent=json.dumps(entry['recent'],ensure_ascii=False)
            if exact and number>event['model_request']+2 and source_texts and all(t not in recent for t in source_texts):
                evicted.append({'request':number,'wire_sha256':entry['wire_sha256'],
                                'source_public_texts_absent_from_recent_groups':True,
                                'exact_discovery_present_in_authoritative_view':True})
        failure_rows.append({'node':key,'parent':event['parent'],'discovered_request':event['model_request'],
                             'finding':finding,'persisted_in_actual_inputs':persisted,
                             'superseded_by_request':next_discovery,
                             'missing_from_required_actual_inputs':lost,'history_eviction_witnesses':evicted,
                             'final_node':final['nodes'].get(key)})
    public_rows=[]
    for event in transitions:
        if event['event']!='public_observation_pinned':continue
        note=event['note'];seen=[];evicted=[]
        for number,entry in views.items():
            if number<=event['model_request']:continue
            notes=[p for n in entry['view']['active_nodes'].values()for p in n['pending_public_observations']]
            if any(p['id']==note['id'] and p['text']==note['text']for p in notes):
                seen.append(number)
                if number>event['model_request']+2 and note['text']not in json.dumps(entry['recent'],ensure_ascii=False):
                    evicted.append(number)
        public_rows.append({'node':event['node'],'note':note,'actual_input_requests':seen,
                            'survived_without_original_recent_text':evicted})
    closures=[]
    proofs=lines(CASE/'memory/claim_verifications.jsonl')
    for event in transitions:
        if event['event']!='repair_verified_in_scope':continue
        key=event['node'];node=final['nodes'][key]
        matching=[p for p in proofs if p['node']==key and p['state_version']==event['state_version']]
        assert matching
        closures.append({'event':event,'proofs':matching,'original_failure':node['observed_failure'],
                         'local_scope_only':True,'parent_scope_not_inferred_from_child':True,
                         'semantic_mapping_remains_model_judged':True})
    return {'state_authority':'nodes','event_counts':dict(collections.Counter(e['event']for e in transitions)),
            'execution_ready_leaf_audit':execution,'semantic_failure_updates':failure_rows,
            'pinned_public_observations':public_rows,'actual_repair_closures':closures,
            'recall_links':[e for e in transitions if e['event']=='recall_attached_to_goal'],
            'final_nodes':final['nodes'],'final_snapshot':final['id'],
            'runtime_semantic_oracle':False,'environment_restoration_claimed':False,
            'legacy_context_footer_limitation':'Inherited compiler footer calls past failures historical; typed open graph findings are authoritative and pinned. This text was not changed mid-run.'}


def file_receipt(root):
    return {'root':str(root),'files':{str(p.relative_to(root)):{'sha256':sha(p),'bytes':p.stat().st_size}
            for p in sorted(root.rglob('*'))if p.is_file()}}


def closure_input_audit(graph):
    from PIL import Image
    receipts=lines(CASE/'payload_audit/http_payloads.jsonl')
    evidence={e['evidence_id']:e['provenance']for r in lines(CASE/'memory/evidence_reads.jsonl')for e in r['resolved']}
    snapshots=[read(p)for p in sorted((CASE/'memory').glob('snapshot_*.json'))]
    audit=PayloadAudit(CASE/'payload_audit',counter=object());checks=[]
    for item in graph['actual_repair_closures']:
        event=item['event'];request=event['model_request'];key=event['node']
        snapshot=next(s for s in snapshots if s['nodes'].get(key,{}).get('resolved_by')and s['nodes'][key]['resolved_by']['request']==request)
        node=snapshot['nodes'][key];floor=node['last_edit_version'];failure=node['observed_failure']['state_version']
        assert floor>failure
        payload=next(p for p in receipts if p['request']==request)
        body=json.loads(audit.restore(payload['payload_manifest']))
        actual_images=[]
        for message in body['messages']:
            for part in message.get('content',[])if isinstance(message.get('content'),list)else[]:
                if part.get('type')=='image_url':
                    with Image.open(io.BytesIO(base64.b64decode(part['image_url']['url'].split(',',1)[1])))as im:
                        actual_images.append(im.convert('RGB').copy())
        for proof in item['proofs']:
            for claim in proof['claims']:
                for foot in claim['observation_footprints']:
                    assert foot['state_version']>=floor
                    ev=evidence[foot['evidence_id']]
                    with Image.open(CASE/'memory'/ev['file'])as im:
                        pixels=hashlib.sha256(im.convert('RGB').tobytes()).hexdigest()
                    method=None
                    for im in actual_images:
                        if hashlib.sha256(im.tobytes()).hexdigest()==pixels:
                            method='exact_crop_pixels';break
                    if method is None:
                        action=next(a for a in lines(CASE/'actions.jsonl')if a['image_id']==foot['root_image_id'])
                        with Image.open(CASE/f"{action['step']:04d}.png")as source:
                            source=source.convert('RGB')
                            root_pixels=hashlib.sha256(source.tobytes()).hexdigest()
                            for im in actual_images:
                                if im.size==source.size and hashlib.sha256(im.tobytes()).hexdigest()==root_pixels:
                                    if hashlib.sha256(im.crop(tuple(foot['region'])).tobytes()).hexdigest()==pixels:
                                        method='full_original_frame_with_exact_same_fixed_subregion';break
                    assert method,'Actual closure input lacks the scoped evidence pixels'
                    checks.append({'node':key,'request':request,'failure_version':failure,'post_discovery_action_version':floor,
                        'evidence_version':foot['state_version'],'evidence_id':foot['evidence_id'],
                        'actual_provider_input_covers_same_scoped_RGB':True,'input_evidence_form':method,
                        'wire_sha256':payload['wire_sha256'],
                        'local_M_only':True,'parent_or_global_completion_inferred':False})
    return checks


def artifact_styles():
    import openpyxl
    from desktop_env.evaluators.metrics.utils import load_xlsx_styles
    task=read(RUN/'task.json');cache=RUN/'cache/memory'/task['id']
    result=cache/task['evaluator']['result']['dest'];gold=cache/task['evaluator']['expected']['dest']
    if not result.exists()or not gold.exists():return {'available':False}
    rule=next(r for r in task['evaluator']['options']['rules']if r['type']=='style')
    # Use exactly the same effective-style extractor as the unchanged native
    # rule, including conditional formatting and blank-region extents.
    sheet=rule['sheet_idx0'][2:]
    if rule['sheet_idx0'].startswith('RI'):
        sheet=openpyxl.load_workbook(result).sheetnames[int(rule['sheet_idx0'][2:])]
    actual=load_xlsx_styles(openpyxl.load_workbook(result),sheet,str(result),**rule)
    expected=load_xlsx_styles(openpyxl.load_workbook(gold),sheet,str(gold),**rule)
    changes=[{'cell':key,'actual':actual.get(key),'expected':expected.get(key)}for key in sorted(set(actual)|set(expected))
             if actual.get(key)!=expected.get(key)]
    return {'available':True,'after_inference_only':True,'effective_style_differences_count':len(changes),
            'effective_style_differences':changes,
            'missing_effective_red':[k for k in expected if expected[k]==['FFFF0000']and actual.get(k)!=['FFFF0000']],
            'extra_effective_red':[k for k in actual if actual[k]==['FFFF0000']and expected.get(k)!=['FFFF0000']],
            'actual_effective_red_count':sum(v==['FFFF0000']for v in actual.values()),
            'method':'unchanged native load_xlsx_styles, including conditional formats; strict scope remains unchanged'}


def old_discovery_audit():
    """Locate the reported old failure offline; never pass it to the new agent."""
    oldcase=PROJECT/'runs/osexpert-calc-t8-context-ab-v1/B-bounded/memory/libreoffice_calc/libreoffice_calc_T8'
    turns=read(oldcase/'trajectory.json')['extra_records']['trajectory']['chat_history']
    text=next(t['assistant']['content']for t in turns if t['turn']==45)
    audit=PayloadAudit(oldcase/'payload_audit',counter=object());found={}
    for p in lines(oldcase/'payload_audit/http_payloads.jsonl'):
        n=p['request']
        if n in found or not 46<=n<=54:continue
        body=json.loads(audit.restore(p['payload_manifest']))
        view=body['messages'][2]['content'][0]['text']
        found[n]={'in_actual_input':text in json.dumps(body,ensure_ascii=False),
                  'in_authoritative_view':text in view,'wire_sha256':p['wire_sha256']}
    return {'source_turn':45,'public_text':text,'actual_requests':found,
            'after_inference_only':True,'injected_into_new_agent':False}


def main():
    assert read(RUN/'progress.json')['state']=='finished'
    summary=read(RUN/'summary.json');manifest=read(RUN/'manifest.json')
    for name,digest in manifest['source_sha256'].items():assert sha(RUN/'source_snapshot'/name)==digest
    integrity=[verify_previous(HERE/n)for n in ['ab_integrity_before.json','v4_integrity_before.json']]
    old=next(a for a in read(PROJECT/'runs/osexpert-calc-t8-context-ab-analysis-v1/report.json')['arms']if a['label']=='B-bounded')
    oldcase=PROJECT/'runs/osexpert-calc-t8-context-ab-v1/B-bounded/memory/libreoffice_calc/libreoffice_calc_T8'
    oldturns=read(oldcase/'trajectory.json')['extra_records']['trajectory']['chat_history']
    olderrors=[{'turn':t['turn'],**r}for t in oldturns for r in t['tool_responses']if not r.get('ok')]
    old['all_tool_response_errors']=olderrors
    old['all_tool_response_error_counts']=dict(collections.Counter(e.get('tool_name','unknown')+':'+e.get('error',{}).get('code','unknown')for e in olderrors))
    old['truncated_tool_call_turns']=[e['request']for e in lines(oldcase/'api_requests.jsonl')if e['event']=='model_response'and e.get('finish_reason')=='length'and e.get('tool_calls')]
    new_row={**summary['tasks'][0]}
    if 'working context exceeds fixed budget' in (new_row.get('agent_error')or'').lower():
        new_row['context_serialization_failure']=True
    new=episode('B-graph',new_row);views=actual_views();graph=audit_graph(views)
    graph['actual_closure_input_checks']=closure_input_audit(graph)
    styles=artifact_styles()
    (HERE/'post_inference_artifact_review.json').write_text(json.dumps(styles,ensure_ascii=False,indent=2))
    policy=read(CASE/'agent_policy.json')
    oldcase=PROJECT/'runs/osexpert-calc-t8-context-ab-v1/B-bounded/memory/libreoffice_calc/libreoffice_calc_T8'
    oldpolicy=read(oldcase/'agent_policy.json')
    for name in ['system_prompt','tools']:
        a=json.dumps(oldpolicy[name],ensure_ascii=False,indent=2)if name=='tools'else oldpolicy[name]
        b=json.dumps(policy[name],ensure_ascii=False,indent=2)if name=='tools'else policy[name]
        (HERE/(name+'.diff')).write_text(''.join(difflib.unified_diff(a.splitlines(True),b.splitlines(True),fromfile='old_B',tofile='new_B')))
    delta={'known_input_change':new['known_provider_token_totals']['input']/old['known_provider_token_totals']['input']-1,
           'known_output_change':new['known_provider_token_totals']['output']/old['known_provider_token_totals']['output']-1,
           'native_score_old':old['summary']['score'],'native_score_new':new['summary']['score'],
           'known_usage_only':True,'single_case_no_generalization':True}
    report={'complete':True,'old_B':old,'new_B':new,'graph_audit':graph,'observed_comparison':delta,
            'old_discovery_input_audit':old_discovery_audit(),
            'post_inference_artifact_review':styles,
            'old_results_unchanged':integrity,'settings':manifest['settings'],'budgets':manifest['budgets_B'],
            'configuration_changes':manifest['changes_from_old_B'],'limitations':manifest['comparison_limitations'],
            'new_run':str(RUN),'analysis':str(HERE),'no_api_headers_or_credentials_archived':True}
    (HERE/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2))
    (HERE/'new_raw_integrity_after.json').write_text(json.dumps(file_receipt(RUN),indent=2))
    rows=[]
    for r in [old,new]:
        rows.append([r['label'],r['summary']['status'],r['summary'].get('score'),r['native_rule_scores'],
                     r['valid_responses'],r['summary'].get('steps'),r['known_provider_token_totals']['input'],
                     r['known_provider_token_totals']['output'],r['provider_usage_unknown_attempts'],round(r['summary']['seconds']/60,2)])
    text='# 任务图作为执行状态：新版 B 与旧 B\n\n'
    if new['summary'].get('score')==old['summary'].get('score'):
        text+='本次原生分数没有改善。状态保留、修复动作和最终产物质量分别核对，不能从图节点数或协议通过次数推断任务成功。\n\n'
    if not graph['actual_repair_closures']:
        text+='真实轨迹没有建立一次通过范围验证的修复闭环；离线合成测试的闭环通过不替代本次真实评测。\n\n'
    review=HERE/'qualitative_review.md'
    if review.exists():
        text+=review.read_text()+'\n\n'
    text+='| 版本 | 结束状态 | 原生分数 | 原生分项 | 有效响应 | 桌面步骤 | 已知输入 token | 已知输出 token | usage 未知尝试 | 分钟 |\n'
    text+='|'+'---|'*10+'\n'+'\n'.join('| '+' | '.join(map(str,row))+' |'for row in rows)+'\n\n'
    failures=graph['semantic_failure_updates'];witnesses=sum(len(f['history_eviction_witnesses'])for f in failures)
    text+=f'实际语义修复更新 {len(failures)} 次；修复范围验证闭环 {len(graph["actual_repair_closures"])} 次。语义发现的原对话退出近期窗口后，实际 HTTP 输入仍包含该发现的见证 {witnesses} 个。这里只报告实际发生的链路；未发生的功能不算实测成功。\n\n'
    text+='原始目标和所有原始分数保留。工具执行成功不等于语义成功；子节点局部验证不替代父节点原范围验证。M 为模型视觉判断，P 仅限像素命题，原生 N 在推理后执行。程序不能独立解释任意语义发现。重规划没有恢复环境。\n\n'
    for r in [old,new]:
        text+=f'## {r["label"]}\n\nHTTP：{r["HTTP"]}；工具失败：{r["tool_error_counts"]}；记忆操作：{r["memory_operations"]}。\n\n'
        text+=f'主模型各阶段用量：{json.dumps(r["phase_model_usage"],ensure_ascii=False)}。没有辅助模型；维护与 recall 使用同一主模型预算。\n\n'
        text+='阶段按该次响应的工具操作归类；一次响应内的规划与动作 token 无法由服务商 usage 精确拆分，不另行估造。\n\n'
        if r.get('all_tool_response_errors')is not None:
            text+=f'轨迹中所有失败工具响应（含解析失败、未知工具和图协议拒绝）：{len(r["all_tool_response_errors"])}；分类 {r["all_tool_response_error_counts"]}。截断工具调用轮次：{r["truncated_tool_call_turns"]}。\n\n'
        text+=f'已知 cached / uncached 输入：{r["known_provider_token_totals"]["cached_input"]} / {r["known_provider_token_totals"]["uncached_input"]}；另有 {r["prompt_tokens_with_unknown_cache_partition"]} 输入 token 缺少缓存拆分。失败缺 usage 保留未知，不计为零。\n\n'
        text+=f'结束原因：{r["summary"].get("agent_error") or r["summary"].get("error") or r["summary"]["status"]}。最终模型侧结论：{r["summary"].get("prediction")}\n\n'
    text+='## 解释边界\n\n'+'\n'.join('- '+s for s in manifest['comparison_limitations'])+'\n\n'
    text+='旧编译器继承的末尾提示把过去错误称为历史；开放图节点仍明确保留并约束执行，本轮未中途改动提示。宿主仍保留完整历史，只有模型输入受限。已知输入 token 包含缓存，不能直接当作账单或计算量下降。\n'
    (HERE/'report.md').write_text(text)
    payload=json.dumps(report,ensure_ascii=False).replace('<','\\u003c')
    page='''<!doctype html><html lang="zh"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Graph authority · B comparison</title><style>body{margin:32px auto;max-width:1200px;padding:0 20px;background:#10151d;color:#edf1f6;font:16px/1.65 system-ui}h1{font-size:28px}table{border-collapse:collapse;width:100%;font-variant-numeric:tabular-nums}td,th{padding:9px;border-bottom:1px solid #3a4659;text-align:left;vertical-align:top}pre{white-space:pre-wrap;overflow-wrap:anywhere;background:#1c2735;padding:16px;border-radius:10px}svg{width:100%;background:#192333;border-radius:12px}text{fill:#cad5e5;font-size:12px}select{font:inherit}details{margin:20px 0}.overflow{overflow-x:auto}</style><h1>任务图作为执行状态：新版 B 与旧 B</h1><p>同一开发任务，各一次；输入、原生评分、75 轮预算保持一致。提示、工具图参数和结束协议共同变化，不能归因于单一因素。</p><div class="overflow"><table id="comparison"></table></div><h2>图的实际行为</h2><div id="graph-summary"></div><details><summary>语义发现、输入保留和修复闭环</summary><pre id="discoveries"></pre></details><h2>实际发送的逐轮输入</h2><select id="arm"></select><div id="charts"></div><details><summary>完整结论与限制</summary><pre id="summary"></pre></details><details><summary>完整审计数据</summary><pre id="raw"></pre></details><script>const REPORT=PAYLOAD,ROWS=ROWS_DATA,NS='http://www.w3.org/2000/svg';const arms=[REPORT.old_B,REPORT.new_B];const table=document.getElementById('comparison');const head=table.createTHead().insertRow();['版本','状态','N','分项','有效响应','桌面步骤','输入 token','输出 token','usage 未知','分钟'].forEach(v=>{const c=document.createElement('th');c.textContent=v;head.append(c)});const tbody=table.createTBody();ROWS.forEach(r=>{const tr=tbody.insertRow();r.forEach(v=>{tr.insertCell().textContent=typeof v==='object'?JSON.stringify(v):v})});const g=REPORT.graph_audit;document.getElementById('graph-summary').textContent=`原生新分数：${REPORT.new_B.summary.score}。实际语义修复更新 ${g.semantic_failure_updates.length} 次，范围验证闭环 ${g.actual_repair_closures.length} 次；桌面就绪叶节点检查 ${g.execution_ready_leaf_audit.length} 次。节点数量不代表完成质量。`;document.getElementById('discoveries').textContent=JSON.stringify({events:g.event_counts,findings:g.semantic_failure_updates,closures:g.actual_repair_closures,public_observations:g.pinned_public_observations},null,2);const select=document.getElementById('arm');arms.forEach((a,i)=>select.add(new Option(a.label,i)));function chart(title,series){const points=arms[select.value].curves;const w=1120,h=240,l=65,b=200,m=Math.max(1,...series.flatMap(s=>points.map(p=>p[s[0]]||0)));const svg=document.createElementNS(NS,'svg');svg.setAttribute('viewBox',`0 0 ${w} ${h}`);function node(t,a,txt){const n=document.createElementNS(NS,t);Object.entries(a).forEach(([k,v])=>n.setAttribute(k,v));if(txt)n.textContent=txt;svg.append(n);return n}node('text',{x:l,y:23},title+' · max '+m.toLocaleString());series.forEach(([k,label,color],i)=>{const d=points.filter(p=>p[k]!=null).map((p,j)=>`${j?'L':'M'} ${l+(p.turn-1)*(w-l-25)/Math.max(1,points.length-1)} ${b-p[k]/m*(b-45)}`).join(' ');node('path',{d,stroke:color,fill:'none','stroke-width':2});node('text',{x:l+i*340,y:230,style:'fill:'+color},label)});document.getElementById('charts').append(svg)}function render(){document.getElementById('charts').replaceChildren();chart('逐轮输入 token',[['provider_input','服务商实际输入（含图片）','#76c5ff'],['estimated_text_tokens','本地文本估算','#84e0a5']]);chart('输入缓存',[['cached_input','cached','#bf9bff'],['uncached_input','uncached','#efad72']]);chart('实际图片与结构化快照',[['image_count','图片块','#efbb70'],['snapshot_count','快照标记','#8edbdb']])}select.onchange=render;render();document.getElementById('summary').textContent=SUMMARY_TEXT;document.getElementById('raw').textContent=JSON.stringify(REPORT,null,2);</script></html>'''
    page=page.replace('PAYLOAD',payload,1).replace('ROWS_DATA',json.dumps(rows,ensure_ascii=False),1).replace('SUMMARY_TEXT',json.dumps(text,ensure_ascii=False).replace('<','\\u003c'),1)
    lead=(f'本轮产物原生评分 {new["summary"].get("score")}；代理仍耗尽 75 轮，'
          f'图中 {sum(n["kind"]=="repair"and not n["verified"]for n in graph["final_nodes"].values())} 个修复节点未闭环。'
          f'已知输入 token 增加 {delta["known_input_change"]:.1%}。单题结果不代表整体效率提升。')
    page=page.replace('</h1>','</h1><p><strong>'+html.escape(lead)+'</strong></p>',1)
    graph_controls='''<h2>实际输入中的任务图</h2><p>选择一次真实 HTTP 请求，点节点查看当时模型收到的计划、未解决发现和验证状态。</p><label>模型请求 <select id="request"></select></label><div class="overflow" id="graph"></div><pre id="goal-state"></pre>'''
    page=page.replace('<h2>实际发送的逐轮输入</h2>',graph_controls+'<h2>实际发送的逐轮输入</h2>',1)
    trace=[{'request':number,**entry['view']}for number,entry in views.items()]
    graph_script='''const TRACE=TRACE_DATA;const requestSelect=document.getElementById('request');TRACE.forEach((v,i)=>requestSelect.add(new Option('Turn '+v.request+' · '+v.id,i)));function showGraph(){const v=TRACE[requestSelect.value],nodes=v.goal_frontier,map=Object.fromEntries(nodes.map(n=>[n.id,n]));function depth(n){return n.parent&&map[n.parent]?1+depth(map[n.parent]):0}const w=Math.max(700,...nodes.map(n=>depth(n)*270+260)),h=Math.max(100,nodes.length*66+35);const svg=document.createElementNS(NS,'svg');svg.setAttribute('viewBox',`0 0 ${w} ${h}`);svg.style.minWidth=w+'px';const positions=Object.fromEntries(nodes.map((n,i)=>[n.id,[20+depth(n)*270,20+i*66]]));function node(t,a,txt){const x=document.createElementNS(NS,t);Object.entries(a).forEach(([k,v])=>x.setAttribute(k,v));if(txt)x.textContent=txt;svg.append(x);return x}nodes.forEach(n=>{if(map[n.parent]){const [x,y]=positions[n.id],[px,py]=positions[n.parent];node('path',{d:`M ${px+220} ${py+22} L ${x} ${y+22}`,stroke:'#70829a',fill:'none'})}});nodes.forEach(n=>{const [x,y]=positions[n.id],color=n.verified?'#245e47':n.kind==='repair'?'#6c343c':'#294663';const rect=node('rect',{x,y,width:220,height:45,rx:7,fill:color,stroke:n.id===v.focus?'#f5d778':'#69829a'});rect.style.cursor='pointer';rect.onclick=()=>document.getElementById('goal-state').textContent=JSON.stringify(v.active_nodes[n.id]||n,null,2);node('text',{x:x+8,y:y+17},n.id.slice(0,30));node('text',{x:x+8,y:y+35},n.work_state+' · '+(n.verified?'verified':'unverified'))});document.getElementById('graph').replaceChildren(svg);document.getElementById('goal-state').textContent=JSON.stringify(v.active_nodes[v.focus]||v,null,2)}requestSelect.value=TRACE.length-1;requestSelect.onchange=showGraph;showGraph();'''.replace('TRACE_DATA',json.dumps(trace,ensure_ascii=False).replace('<','\\u003c'),1)
    page=page.replace('</script>',graph_script+'</script>',1)
    if(HERE/'report-font.otf').exists():
        import base64
        page=page.replace('</style>','@font-face{font-family:ReportCJK;src:url(data:font/otf;base64,'+base64.b64encode((HERE/'report-font.otf').read_bytes()).decode()+')}body,pre,select,text{font-family:system-ui,ReportCJK,sans-serif}</style>',1)
    (HERE/'report.html').write_text(page)
    print(json.dumps({'comparison':rows,'graph_events':graph['event_counts'],'preservation':integrity},ensure_ascii=False))


if __name__=='__main__':main()
