"""Independent local post-inference audit. No API/VM calls or raw-run writes."""
import base64
import collections
import hashlib
import html
import importlib.util
import json
from pathlib import Path

import numpy as np
from PIL import Image

HERE = Path(__file__).resolve().parent
PROJECT = HERE.parents[1]
RUN = PROJECT / 'runs/osexpert-calc-t8-structured-memory-v4-sufficiency-v1'
CASE = RUN / 'memory/libreoffice_calc/libreoffice_calc_T8'


def read(p): return json.loads(Path(p).read_text())
def lines(p): return [json.loads(x) for x in Path(p).read_text().splitlines()] if Path(p).exists() else []
def sha(p): return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def load(name, p):
    spec = importlib.util.spec_from_file_location(name, p)
    module = importlib.util.module_from_spec(spec); spec.loader.exec_module(module)
    return module


def verify_receipt(path):
    receipt = read(path); root = Path(receipt['root'])
    files = {str(p.relative_to(root)) for p in root.rglob('*') if p.is_file()}
    assert files == set(receipt['files'])
    for name, info in receipt['files'].items(): assert sha(root/name) == info['sha256']
    return {'receipt': str(path), 'all_unchanged': True, 'files': len(files)}


def audit():
    assert read(RUN/'progress.json')['state'] == 'finished'
    manifest, summary = read(RUN/'manifest.json'), read(RUN/'summary.json')
    metric=Path('/xuanwu-tank/center/dannie/projects/26summer/projects/self-evolving-agents/harness-repro/benchmarks/OSWorld/desktop_env/evaluators/metrics/table.py')
    assert sha(metric)==read(HERE/'validation.json')['native_metric_sha256']
    for name, checksum in manifest['source_sha256'].items(): assert sha(RUN/'source_snapshot'/name) == checksum
    assert sha(RUN/'task.json') == manifest['task_sha256']
    prior = [verify_receipt(HERE/(v+'_integrity_before.json')) for v in ['v1','v2_2','v3']]
    task = read(RUN/'task.json')
    original = read(PROJECT/'benchmarks/osexpert-long-horizon/tasks/libreoffice_calc/libreoffice_calc_T8.json')
    assert task['instruction'] == original['instruction'] and task['evaluator'] == original['evaluator']
    row = summary['tasks'][0]
    events, records = lines(CASE/'api_requests.jsonl'), lines(CASE/'memory/records.jsonl')
    snapshots = {p.stem: read(p) for p in sorted((CASE/'memory').glob('snapshot_*.json'))}
    latest = list(snapshots.values())[-1]
    image_map = {'input_image_1': CASE/'0000.png'}
    for action in lines(CASE/'actions.jsonl'): image_map[action['image_id']] = CASE/f"{action['step']:04d}.png"
    def frame(key):
        with Image.open(image_map[key]) as im: return np.array(im.convert('RGB'))
    bindings = {b['id']: b for b in lines(CASE/'memory/target_bindings.jsonl')}
    proofs = lines(CASE/'memory/claim_verifications.jsonl')
    evidence = {e['evidence_id']: e['provenance'] for op in lines(CASE/'memory/evidence_reads.jsonl') for e in op['resolved']}
    checked = []
    for proof in proofs:
        assert not proof['external_verification']
        for claim in proof['claims']:
            assert not claim['scope_labels_used_for_coverage'] and not claim['external_verification']
            if claim['verified']:
                assert claim['verification_level'] in {'M','P'} and not claim['runtime_issues']
            for footprint in claim['observation_footprints']:
                e = evidence[footprint['evidence_id']]
                assert e['root_image_id'] == footprint['root_image_id'] and e['sha256'] == footprint['crop_sha256']
                assert sha(CASE/'memory'/e['file']) == e['sha256']
            for view in claim['checked_views']:
                binding = bindings[view['binding_id']]
                source, target = frame(binding['source_image_id']), frame(view['root_image_id'])
                assert hashlib.sha256(source.tobytes()).hexdigest() == binding['source_frame_RGB_sha256']
                dx, dy = view['tracking']['translation']
                for anchor in binding['anchors']:
                    a,b,c,d = anchor['region']; patch = source[b:d,a:c]
                    assert hashlib.sha256(patch.tobytes()).hexdigest() == anchor['RGB_sha256']
                    assert np.array_equal(patch, target[b+dy:d+dy,a+dx:c+dx])
                a,b,c,d = binding['region']; x,y,z,t = view['target_region']
                assert [a+dx,b+dy,c+dx,d+dy] == [x,y,z,t]
                mask = np.zeros((t-y,z-x), dtype=bool)
                for footprint in claim['observation_footprints']:
                    if footprint['root_image_id'] != view['root_image_id']: continue
                    aa,bb,cc,dd = footprint['region']; aa,bb,cc,dd = max(aa,x),max(bb,y),min(cc,z),min(dd,t)
                    if aa<cc and bb<dd: mask[bb-y:dd-y,aa-x:cc-x] = True
                assert mask.all()
                if view.get('comparison'):
                    changed = int(np.count_nonzero(np.any(source[b:d,a:c] != target[y:t,x:z],axis=2)))
                    assert changed == view['comparison']['changed_pixels'] and not changed
                checked.append({'binding_id': binding['id'], 'root_image_id': view['root_image_id'],
                                'actual_anchor_pixels_match': True, 'independent_raster_coverage': True,
                                'P_comparison_checked': bool(view.get('comparison')),
                                'semantic_mapping_remains_model_judged': True})
    rechecks = lines(CASE/'memory/view_rechecks.jsonl')
    for recheck in rechecks:
        for comparison in recheck['comparisons']:
            before, after = frame(comparison['reference_image_id']), frame(comparison['current_image_id'])
            a,b,c,d = comparison['reference_region']; x,y,z,t = comparison['current_region']
            changed = int(np.count_nonzero(np.any(before[b:d,a:c] != after[y:t,x:z],axis=2)))
            assert comparison['changed_pixels'] == changed
        assert recheck['equal'] == all(c['changed_pixels']==0 for c in recheck['comparisons'])
    final = read(CASE/'user_visible_conclusion.json') if (CASE/'user_visible_conclusion.json').exists() else None
    if final and final.get('unverified_requirements'):
        for req in final['unverified_requirements']: assert req['requirement_id'] in final['user_visible_text']
    for snapshot in snapshots.values():
        for key, obligation in snapshot['original_obligations'].items():
            assert latest['original_obligations'][key] == obligation
    turn_module = load('turn_audit_v4', HERE.parent/'osexpert-calc-t8-structured-memory-analysis-v2/analyze.py')
    base = load('artifact_audit_v4', HERE.parent/'osexpert-calc-t8-structured-memory-analysis-v1/analyze.py'); base.RUN = RUN
    diagnostics = read(CASE/'artifact_diagnostics.json') if (CASE/'artifact_diagnostics.json').exists() else {}
    attempts = [e for e in events if e['event']=='api_attempt']
    responses = [e for e in events if e['event']=='model_response']
    assert row['api']['requests'] <= 75 and max((e['attempt'] for e in attempts),default=0) <= 11
    report = {'complete': True, 'run': RUN.name, 'summary': row, 'wall_seconds': summary['wall_seconds'],
              'effective_strategy_score':row.get('score') if row['status']in{'completed','budget_exhausted'}else None,
              'strategy_outcome_defined':row['status']in{'completed','budget_exhausted'},
              'protocol': manifest['protocol'], 'settings': manifest['settings'], 'native_grader_changed': False,
              'changes_from_v3': manifest['changes_from_v3'], 'limits': manifest['limits'],
              'HTTP': dict(collections.Counter(str(e.get('status_code')) for e in attempts)),
              'valid_responses': len(responses), 'turn_analysis': turn_module.turn_metrics(CASE),
              'failed_attempt_usage_unknown':sum(bool(e.get('error'))for e in attempts),
              'artifact_audit': base.data_audit(RUN/'cache/memory'/task['id'],task),
              'artifact_diagnostics': diagnostics, 'proofs': proofs, 'bindings': list(bindings.values()),
              'pixel_rechecks': rechecks, 'checked_views': checked, 'final': final,
              'native_rule_scores': [r['score'] for r in diagnostics.get('native_rules',[])],
              'positive_claim_events': dict(collections.Counter(c['verification_level'] for p in proofs for c in p['claims'] if c['verified'])),
              'final_claim_counts': row.get('memory_evidence',{}).get('claim_assurance_counts',{}),
              'failed_memory_records': [{'record_id':r['id'],'tool':r['tool'],'error_kind':r.get('error_kind'),
                                         'input':r['input']['text'],'exact_error':r['output']['text']}
                                        for r in records if not r['ok']],
              'preserved': prior, 'scope_attack_replay': read(HERE/'scope_attack_replay.json'),
              'positive_controls': read(HERE/'positive_controls.json'), 'validation': read(HERE/'validation.json'),
              'payload_audit_limit': 'This independent run has no full per-attempt HTTP body capture; no retrospective wire-payload claim.',
              'snapshots':len(snapshots), 'records':len(records),
              'v3': read(HERE.parent/'osexpert-calc-t8-structured-memory-analysis-v3-scopeguard-v1/report.json')['cases']['memory']}
    (HERE/'report.json').write_text(json.dumps(report, ensure_ascii=False, indent=2))
    receipt = {'root': str(RUN), 'files': {str(p.relative_to(RUN)): {'sha256':sha(p),'bytes':p.stat().st_size}
                                        for p in RUN.rglob('*') if p.is_file()}}
    (HERE/'v4_integrity_after.json').write_text(json.dumps(receipt,indent=2))
    return report


def render(report):
    v4, v3 = report['summary'], report['v3']
    table = [['v3',v3['status'],v3['score'],v3['api']['requests'],v3['steps'],round(v3['seconds']/60,2),v3['HTTP']],
             ['v4',v4['status'],v4['score'],v4['api']['requests'],v4['steps'],round(v4['seconds']/60,2),report['HTTP']]]
    text = '# Calc T8：v4 证据充分性修复与独立复评\n\n'
    text += f"原生分数：{v4['score']}；状态：{v4['status']}；分项：{report['native_rule_scores']}。\n\n"
    if not report['strategy_outcome_defined']:
        text += ('文件产物的原生评分与完整 rollout 结果分开记录。末次 API 出错，模型没有完成 finish_review/正常结束；'
                 '不能把产物分数记为完整成功。原始失败保留，未重跑或改写。\n\n')
    text += '| 版本 | 状态 | 原生分数 | 模型请求 | 桌面记录 | 分钟 | HTTP |\n|---|---|---|---|---|---|---|\n'
    text += '\n'.join('| '+' | '.join(str(v) for v in row)+' |' for row in table)+'\n\n'
    text += ('## 本次实际采用的保证\n\nM 是模型对固定跟踪区域的视觉判断；程序检查来源、范围和上下文锚点。'
             'P 只证明固定区域 RGB 像素相等。N 是推理结束后运行的原生评分。资源对应、初始目标解释与语义真值仍由模型提出，不能称为独立硬证据。\n\n')
    text += f"真实轨迹中出现的正向 claim：{report['positive_claim_events']}；最终有效等级计数：{report['final_claim_counts']}；程序核对的视图：{len(report['checked_views'])}；像素重检：{len(report['pixel_rechecks'])}。\n\n"
    text += '## 模型最终对用户显示的结论\n\n'+(report['final']['user_visible_text'] if report['final'] else '本轮未形成最终结论，保留中断。')+'\n\n'
    text += '## 实际产物与开销\n\n'
    a = report['artifact_audit']; d = report['artifact_diagnostics']; t = report['turn_analysis']
    text += f"值/公式变化：{a.get('value_or_formula_changes')}；隐藏行：{a.get('hidden_rows')}；非背景样式差异：{d.get('non_background_style_difference_count')}。\n\n"
    text += f"记忆调用 {t['memory_calls']} 次，其中失败 {t['failed_memory_calls']} 次；最长连续记忆段：{t['longest_consecutive_memory_block']}。记忆段可能包含有效工作，不能把整段都算作无效开销。\n\n"
    text += ('## 边界与保留\n\n本轮只有一个开发任务、每版一次轨迹，没有新鲜配对对照，不能支持泛化或因果提升。'
             'v3→v4 同时改变证据与结束策略，并非纯存储消融。通用正反合成验证与旧攻击离线回放单独记录，不算作真实任务成功。'
             '旧 v1/v2.2/v3 全部文件逐一校验保持不变。当前独立 v4 未记录完整逐次 HTTP body，不能事后声称已有该审计。\n')
    (HERE/'report.md').write_text(text)
    e = lambda value: html.escape(str(value))
    final_images = sorted(CASE.glob('[0-9][0-9][0-9][0-9].png'))
    shots = []
    for p in [final_images[0],final_images[-1]] if final_images else []:
        shots.append({'name':p.name,'url':'data:image/png;base64,'+base64.b64encode(p.read_bytes()).decode()})
    payload = json.dumps({'report':report,'snapshots':[read(p) for p in sorted((CASE/'memory').glob('snapshot_*.json'))],
                          'records':lines(CASE/'memory/records.jsonl'),'images':shots}, ensure_ascii=False).replace('<','\\u003c')
    page = '''<!doctype html><html lang="zh"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Calc T8 v4 独立复评</title><style>body{max-width:1180px;margin:32px auto;padding:0 20px;background:#10151d;color:#e3e8ef;font:16px/1.6 system-ui}pre{white-space:pre-wrap;overflow-wrap:anywhere;background:#1d2633;padding:18px;border-radius:12px}img{max-width:100%}select{max-width:100%;font:inherit}h1{font-size:28px}button{font:inherit}details{margin:18px 0}</style><h1>Calc T8 v4：独立复评</h1><pre id="summary"></pre><h2>实际快照</h2><select id="snap"></select><pre id="graph"></pre><h2>实际记录</h2><select id="record"></select><pre id="record-view"></pre><h2>初始 / 最终画面</h2><div id="images"></div><details><summary>完整审计 JSON</summary><pre id="json"></pre></details><script>const DATA=PAYLOAD;const snap=document.getElementById('snap'),rec=document.getElementById('record');DATA.snapshots.forEach((x,i)=>snap.add(new Option(x.id,i)));DATA.records.forEach((x,i)=>rec.add(new Option(x.id+' '+x.tool+' '+x.ok,i)));snap.onchange=()=>document.getElementById('graph').textContent=JSON.stringify(DATA.snapshots[snap.value],null,2);rec.onchange=()=>document.getElementById('record-view').textContent=JSON.stringify(DATA.records[rec.value],null,2);snap.value=DATA.snapshots.length-1;rec.value=DATA.records.length-1;snap.onchange();rec.onchange();document.getElementById('summary').textContent=TEXT;document.getElementById('json').textContent=JSON.stringify(DATA.report,null,2);DATA.images.forEach(x=>{const f=document.createElement('figure'),i=document.createElement('img'),c=document.createElement('figcaption');i.src=x.url;i.alt=x.name;c.textContent=x.name;f.append(i,c);document.getElementById('images').append(f)});</script></html>'''
    head, tail = page.split('PAYLOAD', 1)
    middle, end = tail.split('TEXT', 1)
    page = head + payload + middle + json.dumps(text,ensure_ascii=False).replace('<','\\u003c') + end
    font = HERE/'report-font.otf'
    if font.exists():
        page = page.replace('</style>','@font-face{font-family:ReportCJK;src:url(data:font/otf;base64,'+base64.b64encode(font.read_bytes()).decode()+')}body,pre,select{font-family:system-ui,ReportCJK,sans-serif}</style>',1)
    (HERE/'report.html').write_text(page)


if __name__=='__main__':
    result=audit(); render(result)
    print(json.dumps({'native':result['summary']['score'],'positive_claim_events':result['positive_claim_events'],
                      'preserved':[x['files']for x in result['preserved']]}))
