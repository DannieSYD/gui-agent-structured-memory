"""Read-only report builder. Never starts a desktop or contacts a model."""
import base64
from collections import Counter
from datetime import datetime
import json
from pathlib import Path
from zoneinfo import ZoneInfo

HERE = Path(__file__).resolve().parent
RUN = HERE.parent/'osexpert-sol-v7_1-pilot-v1'


def read(path, default=None):
    try:
        return json.loads(path.read_text())
    except (FileNotFoundError, json.JSONDecodeError):
        return default


def lines(path):
    if not path.exists():
        return []
    rows = []
    for line in path.read_text().splitlines():
        try:
            rows.append(json.loads(line))
        except json.JSONDecodeError:
            pass  # A live append may still be in flight; this builder is read-only.
    return rows


def trim(value):
    if isinstance(value, str):
        return '[inline image omitted]' if value.startswith('data:image/') else value[:24000]
    if isinstance(value, list):
        return [trim(v) for v in value]
    if isinstance(value, dict):
        return {k: trim(v) for k, v in value.items() if k not in {'image_parts'}}
    return value


def main():
    manifest = read(RUN/'manifest.json', {})
    progress = read(RUN/'progress.json', {})
    summary = read(RUN/'summary.json', {})
    ledger = read(RUN/'budget.json', {'attempts': [], 'limit_nanos': 100000000000})
    attempts = ledger['attempts']
    known = [r for r in attempts if r['state'] == 'usage_known']
    exposure = sum(r['exposure_nanos'] for r in attempts)/1e9
    budget = {'limit_usd': ledger['limit_nanos']/1e9,
              'known_usage_cost_upper_usd': sum(r['exposure_nanos'] for r in known)/1e9,
              'cost_exposure_upper_usd': exposure, 'physical_attempts': len(attempts),
              'exact_priced_attempts': sum(r['pricing']['price_exact'] for r in known),
              'unknown_usage_attempts': sum(r['state'] == 'usage_unknown' for r in attempts),
              'inflight_reservations': sum(r['state'] == 'reserved' for r in attempts),
              'input_tokens': sum(r['usage']['input_tokens'] for r in known),
              'output_tokens': sum(r['usage']['output_tokens'] for r in known)}
    cases, statuses = [], Counter()
    for name in manifest.get('planned_tasks', []):
        directory = RUN/'cases'/name
        row = read(directory/'summary.json', {'task': name, 'status': 'running' if directory.exists() else 'pending', 'score': None})
        statuses[row['status']] += 1
        trajectory = read(directory/'trajectory.json', {}).get('extra_records', {}).get('trajectory', {})
        turns = trajectory.get('chat_history', [])
        terminal_calls = [call.get('args', {}) for turn in turns
                          for call in turn.get('assistant', {}).get('tool_calls', [])
                          if call.get('args', {}).get('control') in {'DONE', 'FAIL'}]
        terminal = terminal_calls[-1] if terminal_calls else None
        fail_short_circuit = bool(terminal and terminal['control'] == 'FAIL' and row.get('score') == 0)
        failures = [r for turn in turns for r in turn.get('tool_responses', []) if not r.get('ok')]
        events = lines(directory/'memory/events.jsonl')
        owners = Counter(r['node'] for r in events if r['event'] == 'action_intent')
        api = lines(directory/'api_requests.jsonl')
        http = Counter(str(r.get('status_code', 'network')) for r in api if r['event'] == 'api_attempt')
        actions = lines(directory/'actions.jsonl')
        api_seconds = sum(r.get('seconds', 0) for r in api if r['event'] == 'api_attempt')
        retry_seconds = sum(r.get('seconds', 0) for r in api if r['event'] == 'retry_wait')
        desktop_seconds = sum(r.get('step_seconds', 0) for r in actions)
        images = []
        for path in sorted(directory.glob('[0-9][0-9][0-9][0-9].png')):
            images.append({'name': path.name, 'src': 'data:image/png;base64,'+base64.b64encode(path.read_bytes()).decode()})
        cases.append({'name': name, 'row': row, 'turns': trim(turns), 'tool_errors': trim(failures),
                      'terminal': terminal, 'native_score_basis': ('explicit_FAIL_short_circuit' if fail_short_circuit
                         else 'native_metric' if row.get('score') is not None else 'pending'),
                      'action_owners': dict(owners), 'http': dict(http), 'screens': images,
                      'actions': actions, 'timing_seconds': {'api': api_seconds,
                          'retry_wait': retry_seconds, 'desktop': desktop_seconds,
                          'setup_grading_and_harness': max(0, row.get('wall_seconds', 0)-api_seconds-retry_seconds-desktop_seconds)},
                      'grading': read(directory/'grading_components.json', [])})
    metrics = dict(summary.get('metrics', {}))
    valid = [c['row']['score'] for c in cases if c['row']['status'] in {'completed', 'turn_budget_exhausted'}
             and c['row'].get('score') is not None]
    metrics.update(mean_native_score=sum(valid)/len(valid) if valid else None,
                   partial_credit_tasks=sum(0 < score < 1 for score in valid),
                   full_success_definition='Native score equals exactly 1; fractional credit is reported separately.')
    report = {'generated_at': datetime.now(ZoneInfo('America/Los_Angeles')).isoformat(),
              'state': progress.get('state', 'initializing'), 'metrics': metrics,
              'wall_seconds': summary.get('wall_seconds'),
              'settings': manifest.get('settings', {}), 'budget': budget, 'status_counts': dict(statuses),
              'stop_reason': summary.get('stop_reason'), 'cases': cases,
              'limits': ['Five previously inspected development tasks; not a held-out test.',
                         'Full success requires native score exactly 1; fractional native scores remain partial credit. Mean native score is also reported.',
                         'Native grading is separate from model verification.',
                         'OSWorld scores an explicit FAIL as zero before evaluating artifact metrics. Those cases have no artifact-level diagnosis in this run.',
                         'Usage-derived prices are not an account invoice; unknown usage retains a conservative reserve.']}
    # The downloadable JSON keeps complete selected turn records; HTML uses the
    # same data, with screenshots embedded for standalone viewing.
    (HERE/'report.json').write_text(json.dumps(report, ensure_ascii=False, indent=2))
    data = json.dumps(report, ensure_ascii=False).replace('<', '\\u003c')
    template = '''<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>OSExpert · Sol pilot</title>
<style>
*{box-sizing:border-box}body{margin:0;background:#f4f5f7;color:#202735;font:15px/1.55 system-ui,sans-serif}main{max-width:1280px;margin:auto;padding:32px 22px}h1{font-size:30px;margin:0}h2{font-size:21px}p{margin:8px 0}.muted{color:#637083}.cards{display:grid;grid-template-columns:repeat(4,1fr);gap:12px;margin:24px 0}.card,section{background:white;border:1px solid #dce1e7;border-radius:12px;padding:18px;margin-bottom:16px}.number{font-size:28px;font-weight:650;color:#173c68}table{width:100%;border-collapse:collapse}th,td{text-align:left;border-bottom:1px solid #e6eaf0;padding:10px 8px}th{font-size:12px;color:#637083}button,select,input{font:inherit}button{border:1px solid #b9c6d7;border-radius:7px;background:white;padding:7px 12px;cursor:pointer;margin:3px}button.on{background:#173c68;color:white}.badge{display:inline-block;padding:2px 8px;border-radius:5px;background:#e7edf5}.pass{background:#dff4e7;color:#165b32}.fail{background:#f8e4df;color:#84372a}pre{font:12px/1.55 ui-monospace,monospace;white-space:pre-wrap;overflow-wrap:anywhere;background:#f4f6f8;padding:12px;border-radius:6px;max-height:480px;overflow:auto}summary{cursor:pointer;padding:9px 0}details{border-bottom:1px solid #e6eaf0}.screen{max-width:100%;max-height:650px;display:block;margin:12px auto;border:1px solid #dce1e7;border-radius:6px}#slider{width:100%}.bar{height:6px;background:#2e74ac;border-radius:4px;margin-top:4px}.grid{display:grid;grid-template-columns:1.5fr 1fr;gap:18px}a{color:#195d98}@media(max-width:850px){.cards{grid-template-columns:1fr 1fr}.grid{grid-template-columns:1fr}table{font-size:12px}main{padding:20px 12px}}
</style><main><h1>OSExpert · Sol pilot</h1><p class="muted" id="stamp"></p><p>v7.1 · GPT-6.1 Sol · Five development tasks · $100 experiment cap</p><div class="cards" id="cards"></div><section><h2>Outcomes and cost</h2><div style="overflow:auto"><table id="outcomes"></table></div><p class="muted" id="scope"></p></section><section><h2>Inspect a task</h2><nav id="tabs"></nav><div id="task"></div></section><section><h2>Interpretation</h2><div id="limits"></div><details><summary>Evaluation settings and accounting</summary><pre id="accounting"></pre></details><p class="muted">Original native graders are unchanged. No local GPU or auxiliary model. <a href="https://developers.openai.com/api/docs/models/gpt-6.1-sol">Official model pricing</a>.</p></section></main>
<script id="data" type="application/json">__DATA__</script><script>
const D=JSON.parse(document.querySelector('#data').textContent),e=x=>String(x??'—').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c])),j=x=>e(JSON.stringify(x,null,2)),money=x=>'$'+Number(x||0).toFixed(3),m=D.metrics,b=D.budget;
document.querySelector('#stamp').textContent=`${D.state} · ${D.wall_seconds==null?'':(D.wall_seconds/60).toFixed(1)+' min wall clock · '}Generated ${D.generated_at} · ${D.stop_reason||''}`;
const cards=[['Full-score success',m.valid_native_tasks?`${m.passed}/${m.valid_native_tasks} (${(100*m.passed/m.valid_native_tasks).toFixed(1)}%)`:'Pending'],['Task coverage',`${m.valid_native_tasks||0}/5 valid`],['Known-usage cost',money(b.known_usage_cost_upper_usd)],['Maximum exposure',`${money(b.cost_exposure_upper_usd)} / $100`]];
document.querySelector('#cards').innerHTML=cards.map(([k,v])=>`<div class="card"><div class="muted">${e(k)}</div><div class="number">${e(v)}</div></div>`).join('');
const maxCost=Math.max(.001,...D.cases.map(c=>c.row.budget_delta?.known_usage_cost_upper_usd||0));
document.querySelector('#outcomes').innerHTML='<tr><th>Task</th><th>Status</th><th>Native score</th><th>Primary requests</th><th>Wall time</th><th>Known-usage cost</th></tr>'+D.cases.map(c=>{const r=c.row,cost=r.budget_delta?.known_usage_cost_upper_usd;return `<tr><td>${e(c.name)}</td><td><span class="badge">${e(r.status)}</span></td><td><span class="badge ${r.score===1?'pass':r.score===0?'fail':''}">${r.score==null?'—':Number(r.score).toPrecision(6)+(r.score>0&&r.score<1?' (partial)':'')}</span></td><td>${e(r.model_requests)}</td><td>${r.wall_seconds==null?'—':(r.wall_seconds/60).toFixed(1)+' min'}</td><td>${cost==null?'—':money(cost)}<div class="bar" style="width:${100*(cost||0)/maxCost}%"></div></td></tr>`}).join('');
document.querySelector('#scope').textContent=`${m.processed||0}/5 processed; ${m.infrastructure_or_api_errors||0} infrastructure/API errors; ${m.cost_truncated||0} cost-truncated tasks. ${b.unknown_usage_attempts} unknown-usage attempts; ${b.inflight_reservations} requests currently reserved. Full success requires score exactly 1; partial scores are retained. Mean native score: ${m.mean_native_score==null?'pending':m.mean_native_score.toFixed(6)}. Failed infrastructure and unprocessed tasks are excluded from native accuracy.`;
document.querySelector('#limits').innerHTML=D.limits.map(x=>`<p>${e(x)}</p>`).join('');document.querySelector('#accounting').textContent=JSON.stringify({settings:D.settings,budget:b,statuses:D.status_counts},null,2);
function selectTask(n){const c=D.cases[n],r=c.row;document.querySelector('#tabs').innerHTML=D.cases.map((t,i)=>`<button class="${i===n?'on':''}" onclick="selectTask(${i})">${e(t.name.split('/').pop())}</button>`).join('');document.querySelector('#task').innerHTML=`<h3>${e(c.name)}</h3><p>${e(r.finish_receipt?.summary||r.error||r.agent_error||r.prediction||'Awaiting the complete task record.')}</p><div class="grid"><div><h3>Desktop screenshots</h3>${c.screens.length?'<input id="slider" type="range" min="0" max="'+(c.screens.length-1)+'" value="0"><p id="caption" class="muted"></p><img id="screen" class="screen" alt="Desktop screenshot"><pre id="action"></pre>':'<p>Desktop not available yet.</p>'}</div><div><h3>Verification and routing</h3><p>Exit: ${e(c.terminal?.control)} · ${e(c.terminal?.finish_review?.stop_reason)}</p><p class="muted">Score basis: ${e(c.native_score_basis==='explicit_FAIL_short_circuit'?'Explicit failure exit; artifact checks skipped':c.native_score_basis==='native_metric'?'Native metric evaluated':'Pending')}</p><p>${c.tool_errors.length} rejected tool calls · ${c.turns.length} model turns</p><details><summary>Action owners</summary><pre>${j(c.action_owners)}</pre></details><details><summary>Native grading</summary><pre>${j(c.grading)}</pre></details><details><summary>Model verification and exit</summary><pre>${j({model_verification:r.model_verification,finish_receipt:r.finish_receipt,terminal_executed:r.terminal_executed})}</pre></details><details><summary>HTTP results</summary><pre>${j(c.http)}</pre></details><details><summary>Rejected tool calls</summary><pre>${j(c.tool_errors)}</pre></details></div></div><h3>Model turns</h3>${c.turns.length?c.turns.map((t,i)=>`<details><summary>Turn ${i+1} · ${e((t.assistant?.tool_calls||[]).map(x=>x.name||x.function?.name||'tool').join(', ')||'text')}</summary><pre>${j(t)}</pre></details>`).join(''):'<p>The complete trace appears after this task ends.</p>'}`;if(c.screens.length){const show=i=>{document.querySelector('#screen').src=c.screens[i].src;document.querySelector('#caption').textContent=`${i+1}/${c.screens.length} · ${c.screens[i].name}`;document.querySelector('#action').textContent=i?c.actions[i-1]?.command||'':''};document.querySelector('#slider').oninput=x=>show(Number(x.target.value));show(0)}}
if(D.cases.length)selectTask(0);
</script></html>'''
    (HERE/'report.html').write_text(template.replace('__DATA__', data))
    public = {k: v for k, v in report.items() if k != 'cases'}
    (HERE/'status.json').write_text(json.dumps(public, indent=2))
    print(json.dumps({'state': report['state'], 'cases': len(cases), 'budget': budget,
                      'html_bytes': (HERE/'report.html').stat().st_size}))


if __name__ == '__main__':
    main()
