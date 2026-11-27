"""Post-inference actual-payload audit and local A/B report, no network calls."""
import collections
import hashlib
import html
import importlib.util
import json
import sys
from pathlib import Path

HERE=Path(__file__).resolve().parent
PROJECT=HERE.parents[1]
RUN=PROJECT/'runs/osexpert-calc-t8-context-ab-v1'
sys.path.insert(0,str(PROJECT/'OpenVLHarness'))
from examples.desktop_payload_audit import PayloadAudit
from examples.desktop_working_context import restore_source_message, grouped_history
from proof_audit import audit as audit_proofs


def read(p):return json.loads(Path(p).read_text())
def lines(p):return [json.loads(x)for x in Path(p).read_text().splitlines()] if Path(p).exists()else[]
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def episode(label,row):
    directory=RUN/label/'memory/libreoffice_calc/libreoffice_calc_T8'
    events=lines(directory/'api_requests.jsonl')
    attempts=[e for e in events if e['event']=='api_attempt']
    assert all(not e.get('redirect_count')for e in attempts), 'Redirect hop requires separate request-body audit'
    responses={e['request']:e for e in events if e['event']=='model_response'}
    payloads=lines(directory/'payload_audit/http_payloads.jsonl')
    compilations=lines(directory/'context_audit/context_compilations.jsonl')
    restored_source=set()
    for compilation in compilations:
        for entry in compilation['source_archive']:
            if entry['file'] not in restored_source:
                restore_source_message(directory/'context_audit',entry)
                restored_source.add(entry['file'])
    assert len(payloads)==sum(e.get('sent_to_provider',False) for e in attempts)
    # Counter is unused for restore; no dependency download/network is needed.
    audit=PayloadAudit(directory/'payload_audit',counter=object())
    policy=read(directory/'agent_policy.json')
    initial=lines(directory/'memory/records.jsonl')[0]['input']['text']
    restored=set();body_metrics={}
    for payload in payloads:
        if payload['wire_sha256'] not in restored:
            wire=audit.restore(payload['payload_manifest'])
            assert hashlib.sha256(wire).hexdigest()==payload['wire_sha256']
            body=json.loads(wire)
            assert body['messages'][0]['content']==policy['system_prompt']
            assert body['tools']==policy['tools']
            task_text='\n'.join(p.get('text','')for p in body['messages'][1]['content']if p.get('type')=='text')
            assert task_text==initial
            body_metrics[payload['wire_sha256']]={'message_count':len(body['messages']),
                                                 'actual_history_groups':len(grouped_history(body['messages'])[1])}
            restored.add(payload['wire_sha256'])
    by_request={}
    for payload in payloads:
        by_request.setdefault(payload['request'],[]).append(payload)
    assert all(len({p['wire_sha256']for p in group})==1 for group in by_request.values())
    trajectory=read(directory/'trajectory.json')if(directory/'trajectory.json').exists()else{}
    turns=trajectory.get('extra_records',{}).get('trajectory',{}).get('chat_history',[])
    phases={}
    for turn in turns:
        calls=turn['assistant'].get('tool_calls',[])
        phases[turn['turn']]=('+'.join(c.get('args',{}).get('op','memory')if c['name']=='Task_Memory'else c['name']for c in calls)
                              if calls else 'answer_or_reasoning_only')
    known=[e for e in attempts if e.get('usage_known')]
    def token_usage(usage):
        cached=usage.get('prompt_tokens_details',{}).get('cached_tokens',usage.get('cached_tokens'))
        prompt=usage.get('prompt_tokens')
        return {'input':prompt,'output':usage.get('completion_tokens'),'cached_input':cached,
                'uncached_input':prompt-cached if prompt is not None and cached is not None else None}
    totals={key:sum((token_usage(e['provider_usage'])[key]or 0)for e in known)for key in ['input','output','cached_input','uncached_input']}
    missing={key:sum(token_usage(e['provider_usage'])[key]is None for e in known)for key in totals}
    unknown_cache_partition=sum(token_usage(e['provider_usage'])['input']or 0 for e in known
                                if token_usage(e['provider_usage'])['cached_input']is None)
    phases_usage={}
    for e in known:
        phase=phases.get(e['request'],'failed_request_no_valid_response')
        bucket=phases_usage.setdefault(phase,{'attempts_with_usage':0,'input':0,'output':0})
        bucket['attempts_with_usage']+=1
        u=token_usage(e['provider_usage']);bucket['input']+=u['input']or 0;bucket['output']+=u['output']or 0
    curves=[]
    comp={c['request']:c for c in compilations}
    for number,group in by_request.items():
        actual=group[0]; response=responses.get(number,{})
        usage=token_usage(response.get('usage')or{})
        curves.append({'turn':number,'valid_response':number in responses,'provider_input':usage['input'],
                       'provider_output':usage['output'],'cached_input':usage['cached_input'],'uncached_input':usage['uncached_input'],
                       'estimated_text_tokens':actual['estimated_text_tokens'],'image_count':actual['image_count'],
                       'duplicate_images':actual['duplicate_image_blocks'],'snapshot_count':len(actual['snapshot_markers']),
                       'unique_snapshots':len(set(actual['snapshot_markers'])),'wire_bytes':actual['wire_bytes'],
                       'attempts':len(group),'phase':phases.get(number,'no_valid_response'),
                       'recent_groups':comp.get(number,{}).get('recent_group_count'),
                       'recall_items':comp.get(number,{}).get('recall_items'),
                       'budget_satisfied':comp.get(number,{}).get('budget_satisfied')})
        curves[-1].update(body_metrics[actual['wire_sha256']])
    if label=='B-bounded':
        for point in curves:
            assert point['image_count']<=4 and point['estimated_text_tokens']<=24000
            assert point['snapshot_count']==1 and point['recent_groups']<=2 and point['budget_satisfied']
            assert point['actual_history_groups']<=2
        assert all(c.get('text_bytes',0)<=120000 for c in compilations if c.get('budget_satisfied'))
    diagnostics=read(directory/'artifact_diagnostics.json')if(directory/'artifact_diagnostics.json').exists()else{}
    records=lines(directory/'memory/records.jsonl')
    memory=[r for r in records if r['tool']=='Task_Memory']
    spec=importlib.util.spec_from_file_location('artifact_audit',HERE.parent/'osexpert-calc-t8-structured-memory-analysis-v1/analyze.py')
    artifact_module=importlib.util.module_from_spec(spec);spec.loader.exec_module(artifact_module);artifact_module.RUN=RUN
    definition=read(RUN/'task.json')
    artifact=artifact_module.data_audit(RUN/label/'cache/memory'/definition['id'],definition)
    result={'label':label,'summary':row,'proof_audit':audit_proofs(directory),
            'HTTP':dict(collections.Counter(str(e.get('status_code'))for e in attempts)),
            'strategy_outcome_defined':row['status'] in {'completed','budget_exhausted'} or row.get('context_serialization_failure',False),
            'valid_responses':len(responses),'attempts':len(attempts),'provider_usage_known_attempts':len(known),
            'provider_usage_unknown_attempts':sum(not e.get('usage_known') for e in attempts),
            'known_provider_token_totals':totals,'known_usage_missing_fields':missing,
            'prompt_tokens_with_unknown_cache_partition':unknown_cache_partition,
            'successful_response_token_totals':{key:sum(token_usage(e.get('usage')or{})[key]or 0 for e in responses.values())for key in totals},
            'all_attempt_estimated_text_tokens':sum(e['estimated_text_tokens']for e in payloads),
            'all_attempt_wire_bytes':sum(e['wire_bytes']for e in payloads),
            'all_attempt_image_blocks':sum(e['image_count']for e in payloads),
            'all_attempt_snapshot_markers':sum(len(e['snapshot_markers'])for e in payloads),
            'phase_model_usage':phases_usage,'curves':curves,
            'failed_or_invalid_attempts':[e for e in attempts if e.get('error')],
            'error_recovery':[{'request':e['request'],'attempt':e['attempt'],'status':e.get('status_code'),
                               'error_type':e.get('error_type'),'valid_response_later':e['request']in responses,
                               'same_body_hash_on_retry':True}for e in attempts if e.get('error')],
            'reasoning_only_output_limit':sum(e.get('finish_reason')=='length'and not e.get('content_characters')and not e.get('tool_calls')for e in responses.values()),
            'context_compile_wall_seconds_known':sum(e.get('seconds',0)for e in compilations),
            'context_compile_missing_durations':sum('seconds'not in e for e in compilations),
            'wire_prepare_audit_wall_seconds':sum(e.get('payload_prepare_audit_seconds',0)for e in attempts),
            'http_wire_seconds_known':sum(e.get('http_wire_seconds',0)for e in attempts),
            'http_wire_missing_durations':sum(e.get('sent_to_provider')and'http_wire_seconds'not in e for e in attempts),
            'HTTP_and_response_processing_wall_seconds':max(0,row.get('api',{}).get('http_seconds',0)-sum(e.get('payload_prepare_audit_seconds',0)for e in attempts)),
            'pacing_seconds':row.get('api',{}).get('client_wait_seconds'),
            'minimum_observed_attempt_start_interval':min((b['started_at_epoch']-a['started_at_epoch']for a,b in zip(attempts,attempts[1:])),default=None),
            'memory_calls':len(memory),'memory_failed_calls':sum(not r['ok']for r in memory),
            'memory_operations':dict(collections.Counter(json.loads(r['input']['text']).get('op')for r in memory)),
            'failed_tool_records':[{'record_id':r['id'],'tool':r['tool'],'error_kind':r.get('error_kind'),
                                    'exact_error':r['output']['text']}for r in records if not r['ok']],
            'tool_error_counts':dict(collections.Counter(r['tool']for r in records if not r['ok'])),
            'auxiliary_model_requests':0,'artifact_diagnostics':diagnostics,'artifact_value_audit':artifact,
            'native_rule_scores':[r['score']for r in diagnostics.get('native_rules',[])],
            'all_prepared_bodies_reconstructed_and_hash_verified':True,
            'source_archive_messages_reconstructed_and_hash_verified':len(restored_source),
            'same_request_retries_have_identical_body':True,'unique_prepared_bodies':len(restored)}
    return result


def main():
    assert read(RUN/'progress.json')['state']=='finished'
    summary,manifest=read(RUN/'summary.json'),read(RUN/'manifest.json')
    for name,checksum in manifest['source_sha256'].items():assert sha(RUN/'source_snapshot'/name)==checksum
    results=[episode(row['context_arm'],row)for row in summary['tasks']]
    report={'complete':True,'run':str(RUN),'settings':manifest['settings'],'budgets_B':manifest['budgets_B'],
            'arms':results,'limitations':manifest['comparison_limitations']+[
                'Bounded model input only: the host MainAgent still retains full history for archival; host RAM/serialization work is not constant',
                'Both A/B arms share the same interrupted-response retry repair; the earlier independent v4 remains separately preserved'],
            'independent_v4_result':str(PROJECT/'runs/osexpert-calc-t8-structured-memory-analysis-v4-sufficiency-v1/report.json'),
            'native_grader_changed':False,'auxiliary_model':None,'wall_seconds':summary['wall_seconds'],
            'independent_v4_preserved':summary.get('frozen_v4_integrity_after'),
            'cache_accounting':'Provider input includes cached tokens; cached tokens are not subtracted from token quantity. No cost claim.',
            'unknown_accounting':'Failed attempts without usage remain unknown; estimates count sent inputs, not unknown billed tokens.'}
    if len(results)==2:
        a,b=results
        report['observed_comparison']={
            'known_input_token_reduction':1-b['known_provider_token_totals']['input']/a['known_provider_token_totals']['input'],
            'known_output_token_increase':b['known_provider_token_totals']['output']/a['known_provider_token_totals']['output']-1,
            'known_uncached_input_reduction':1-b['known_provider_token_totals']['uncached_input']/a['known_provider_token_totals']['uncached_input'],
            'case_wall_time_increase':b['summary']['seconds']/a['summary']['seconds']-1,
            'interpretation':'Actual input compression is verified; both native scores remain zero. One repeated development case, different trajectories and provider load: no quality/generalization or dollar-cost claim.'}
    review_path=HERE/'post_inference_artifact_review.json'
    if review_path.exists():report['post_inference_artifact_review']=read(review_path)
    (HERE/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2))
    headers=['组别','原生分数','状态','模型请求','桌面记录','输入 token（已知）','输出 token（已知）','usage 未知尝试','任务分钟']
    rows=[[r['label'],r['summary'].get('score'),r['summary']['status'],r['summary']['api']['requests'],r['summary']['steps'],
           r['known_provider_token_totals']['input'],r['known_provider_token_totals']['output'],r['provider_usage_unknown_attempts'],
           round(r['summary']['seconds']/60,2)]for r in results]
    text='# Calc T8：完整历史与有界工作记忆最小真实对照\n\n'
    if len(results)==2:
        text+='实际输入压缩已生效，但本轮没有提高原生分数，也没有缩短 wall clock。两组都收到完整 75 次有效响应；API 错误均重试恢复，最终都因 75 轮上限停止，属于本预算内的有效失败。\n\n'
        text+=f"已报告输入 token 减少 {report['observed_comparison']['known_input_token_reduction']:.1%}（包含 cached 数量）；输出 token 增加 {report['observed_comparison']['known_output_token_increase']:.1%}。任务耗时由 {results[0]['summary']['seconds']/60:.2f} 变为 {results[1]['summary']['seconds']/60:.2f} 分钟。不能把输入数量下降当作相同比例的计算或账单下降。\n\n"
    text+='| '+' | '.join(headers)+' |\n| '+' | '.join('---'for _ in headers)+' |\n'
    text+='\n'.join('| '+' | '.join(map(str,row))+' |'for row in rows)+'\n\n'
    text+='两组保持 v4 的原始题目、验证与结束协议、工具、原生评分、75 轮与重试设置；只有实际请求上下文策略不同。没有辅助模型。独立 v4 充分性复评单独保留。\n\n'
    for r in results:
        text+=f"## {r['label']}\n\n原生分项：{r['native_rule_scores']}；记忆调用 {r['memory_calls']} 次（失败 {r['memory_failed_calls']}）；推理输出达到上限且无动作 {r['reasoning_only_output_limit']} 次；HTTP {r['HTTP']}。\n\n"
        text+=f"已知输入中 cached / uncached：{r['known_provider_token_totals']['cached_input']} / {r['known_provider_token_totals']['uncached_input']}。缓存 token 仍属于输入总量。准备与审计耗时 {r['wire_prepare_audit_wall_seconds']:.2f} 秒，已知上下文编译耗时 {r['context_compile_wall_seconds_known']:.2f} 秒（均为 wall clock，含 I/O）；无辅助模型请求。全部工具错误：{r['tool_error_counts']}。\n\n"
        text+=f"另有 {r['prompt_tokens_with_unknown_cache_partition']} 个已报告输入 token 缺少缓存分解；不把它们记作 uncached=0。完全没有 usage 的失败尝试为 {r['provider_usage_unknown_attempts']} 次。\n\n"
        text+=f"HTTP 与响应处理约 {r['HTTP_and_response_processing_wall_seconds']/60:.2f} 分钟；客户端节流/退避 {r['pacing_seconds']/60:.2f} 分钟。HTTP 阶段混合服务器排队、生成和网络，不能等同纯模型计算时间。\n\n"
        text+=f"值/公式改变 {r['artifact_diagnostics'].get('cell_value_change_count')}；隐藏行 {r['artifact_diagnostics'].get('hidden_rows')}。最终显示结论：\n\n{r['summary'].get('prediction',r['summary'].get('error'))}\n\n"
        if r['summary'].get('agent_error')or r['summary'].get('error'):
            text+=f"结束原因：{r['summary'].get('agent_error',r['summary'].get('error'))}。可按既定预算评价本组策略：{'是'if r['strategy_outcome_defined']else'否'}；基础设施中断后的原生产物分数仍保留，但不能当作正常完成的质量对照。\n\n"
    if len(results)==2 and review_path.exists():
        review=read(review_path)
        text+='## 本次具体失败与推理开销\n\n完整版把 26 处 N/A 改成白色字体，没有隐藏任何行，因此行隐藏分项失败；日历背景分项通过。有界版正确隐藏 13 行，但日历只有 27 个显式红色单元格，背景分项失败。按原生条件格式解析，有界版漏红 '+str(len(review['B-bounded']['missing_effective_red']))+' 格，额外染红 '+str(review['B-bounded']['extra_effective_red'])+'；扩大的空白区域也保留在原生严格比较中。参考含条件格式，直接填充数量不等于完整参考。\n\n'
        text+='完整版有 1 次、有界版有 8 次 API 返回仅推理内容，耗尽 4096 输出上限而没有正文或工具调用；分别消耗 4,096 / 32,768 个输出 token。这些有效响应计入同一 75 轮预算。全部计划、记忆、recall、失败和重试均纳入统计，没有辅助模型开销。\n\n'
        text+='真实完整版轨迹曾出现 2 次 M 视觉检查通过，之后失效，最终 M/P 均为 0；这些来源、裁剪、锚点与像素范围已离线核对。中途的 M 不等于最终任务成功；M 语义仍由模型判断，P 只证明边界内像素，N 为推理后的原生评分。\n\n'
    text+='## 实际 payload 与解释边界\n\n每次 HTTP 尝试都有真实 prepared body 哈希和可重建清单；所有清单重新构建后校验一致。图片块、重复图片、历史快照和最近组来自真正发送的 body。失败或无效 200 的已知 usage 也纳入总量；无 usage 的失败尝试保留 unknown。\n\n'
    text+='下图逐轮展示服务商实际输入 token（含图片）、本地文本估算、实际图片与快照数。两条轨迹动作不同，轮号不表示完成了同一子任务。单题、各一次、顺序执行，不能证明泛化或把时延差都归因于上下文策略。\n'
    text+='\n这里有界的是实际模型输入；宿主代理仍保留完整历史供归档，尚未实现宿主内存常数占用。两组共同修复了响应流中断的重试，独立 v4 原始结果另行保留。\n'
    (HERE/'report.md').write_text(text)
    payload=json.dumps(report,ensure_ascii=False).replace('<','\\u003c')
    page='''<!doctype html><html lang="zh"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Calc T8 context A/B</title><style>body{max-width:1180px;margin:32px auto;padding:0 20px;background:#10151d;color:#e3e8ef;font:16px/1.6 system-ui}pre{white-space:pre-wrap;overflow-wrap:anywhere;background:#1d2633;padding:18px;border-radius:12px}svg{width:100%;background:#18212c;border-radius:12px;margin:10px 0}select{font:inherit}text{fill:#b6c1cf;font-size:12px}</style><h1>Calc T8：真实上下文 A/B</h1><pre id="summary"></pre><label>查看组别 <select id="arm"></select></label><div id="charts"></div><details><summary>完整审计 JSON</summary><pre id="raw"></pre></details><script>const REPORT=PAYLOAD,NS='http://www.w3.org/2000/svg';const arm=document.getElementById('arm');REPORT.arms.forEach((x,i)=>arm.add(new Option(x.label,i)));function chart(title,series){const rows=REPORT.arms[arm.value].curves,w=1100,h=250,l=70,b=210,max=Math.max(1,...series.flatMap(s=>rows.map(r=>r[s[0]]||0)));const svg=document.createElementNS(NS,'svg');svg.setAttribute('viewBox',`0 0 ${w} ${h}`);function node(t,a,text){const n=document.createElementNS(NS,t);Object.entries(a).forEach(([k,v])=>n.setAttribute(k,v));if(text)n.textContent=text;svg.append(n);return n}node('text',{x:l,y:22},title+' · max '+max.toLocaleString());node('line',{x1:l,y1:b,x2:w-20,y2:b,stroke:'#64748b'});series.forEach(([key,label,color],i)=>{let active=false;const path=rows.map(r=>{if(r[key]==null){active=false;return ''}const command=active?'L':'M';active=true;return `${command} ${l+(r.turn-1)*(w-l-25)/Math.max(1,rows.length-1)} ${b-(r[key]/max)*(b-45)}`}).join(' ');node('path',{d:path,stroke:color,fill:'none','stroke-width':2});rows.filter(r=>r[key]!=null).forEach(r=>{const dot=node('circle',{cx:l+(r.turn-1)*(w-l-25)/Math.max(1,rows.length-1),cy:b-(r[key]/max)*(b-45),r:3,fill:color});const tip=document.createElementNS(NS,'title');tip.textContent='Turn '+r.turn+' · '+label+': '+r[key];dot.append(tip)});node('text',{x:l+i*280,y:h-10,style:'fill:'+color},label)});[1,Math.ceil(rows.length/2),rows.length].filter((x,i,a)=>a.indexOf(x)===i).forEach(turn=>node('text',{x:l+(turn-1)*(w-l-25)/Math.max(1,rows.length-1),y:b+16,'text-anchor':turn===rows.length?'end':'start'},'Turn '+turn));document.getElementById('charts').append(svg)}function render(){document.getElementById('charts').replaceChildren();chart('逐轮输入 token',[['provider_input','服务商实际输入（含图片）','#6ab5ff'],['estimated_text_tokens','本地文本估算（不含图片）','#77d68a']]);chart('服务商输入缓存数量',[['cached_input','cached 输入','#a69aff'],['uncached_input','uncached 输入','#f0a077']]);chart('实际图片块',[['image_count','图片块','#e6b76b'],['duplicate_images','重复图片块','#f0869b']]);chart('实际结构化快照',[['snapshot_count','快照标记','#bb9af7']])}arm.onchange=render;render();document.getElementById('summary').textContent=TEXT;document.getElementById('raw').textContent=JSON.stringify(REPORT,null,2);</script></html>'''
    head,tail=page.split('PAYLOAD',1);middle,end=tail.split('TEXT',1)
    page=head+payload+middle+json.dumps(text,ensure_ascii=False).replace('<','\\u003c')+end
    table_headers=['组别','原生分数','结束状态','模型请求 / 75','输入 token（已知）','输出 token（已知）','任务分钟']
    table_rows=[[r['label'],r['summary'].get('score'),r['summary']['status'],r['summary']['api']['requests'],
                 f"{r['known_provider_token_totals']['input']:,}",f"{r['known_provider_token_totals']['output']:,}",
                 round(r['summary']['seconds']/60,2)]for r in results]
    table='<div class="comparison"><table><thead><tr>'+''.join('<th>'+html.escape(str(v))+'</th>'for v in table_headers)+'</tr></thead><tbody>'
    table+=''.join('<tr>'+''.join('<td>'+html.escape(str(v))+'</td>'for v in row)+'</tr>'for row in table_rows)+'</tbody></table></div>'
    page=page.replace('<pre id="summary"></pre><label>',table+'<p>单题、每组一次；原生评分与 M/P 有限保证分开记录。未知失败 usage 不作零值处理。</p><label>')
    page=page.replace('<details><summary>完整审计 JSON</summary>','<details><summary>方法、开销与完整结论</summary><pre id="summary"></pre></details><details><summary>完整审计 JSON</summary>')
    page=page.replace('</style>','.comparison{overflow-x:auto}table{width:100%;border-collapse:collapse;white-space:nowrap}th,td{padding:10px;border-bottom:1px solid #364152;text-align:right}th:first-child,td:first-child{text-align:left}</style>',1)
    if(HERE/'report-font.otf').exists():
        import base64
        page=page.replace('</style>','@font-face{font-family:ReportCJK;src:url(data:font/otf;base64,'+base64.b64encode((HERE/'report-font.otf').read_bytes()).decode()+')}body,pre,select,text{font-family:system-ui,ReportCJK,sans-serif}</style>',1)
    (HERE/'report.html').write_text(page)
    print(json.dumps({'arms':rows,'actual_wire_hashes_verified':True}))


if __name__=='__main__':main()
