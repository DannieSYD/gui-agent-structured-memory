"""One read-only half-hour watcher; no requests, retries, VM or extra monitors."""
import collections
from datetime import datetime
import json
import os
from pathlib import Path
import time
from zoneinfo import ZoneInfo

root=Path('/xuanwu-tank/center/dannie/projects/vlm-flywheel/runs/osexpert-calc-t8-event-belief-v7-v1')
analysis=root.parent/'osexpert-calc-t8-event-belief-v7-analysis-v1'
job=json.loads(root.with_suffix('.job.json').read_text());due=job['launched_at']+1800
def read(path):return json.loads(path.read_text())if path.exists()else{}
def lines(path):
    if not path.exists():return[]
    result=[]
    for line in path.read_text().splitlines():
        try:result.append(json.loads(line))
        except ValueError:pass
    return result
def snapshot(progress):
    case=root/'memory/libreoffice_calc/libreoffice_calc_T8'
    events=lines(case/'api_requests.jsonl');graphs=lines(case/'memory/events.jsonl')
    return {'time':datetime.now(ZoneInfo('America/Los_Angeles')).isoformat(timespec='seconds'),
        'wall_minutes':round((time.time()-job['launched_at'])/60,1),'progress':progress,
        'valid_responses':sum(e['event']=='model_response'for e in events),
        'HTTP':dict(collections.Counter(str(e.get('status_code'))for e in events if e['event']=='api_attempt')),
        'desktop_records':len(lines(case/'actions.jsonl')),
        'graph_events':dict(collections.Counter(e.get('type', e.get('kind','event'))for e in graphs)),
        'summary':read(case/'summary.json')}
while True:
    progress=read(root/'progress.json');event=None
    if progress.get('state')=='finished':event='finished'
    else:
        try:os.kill(job['pid'],0)
        except ProcessLookupError:event='worker_exited_before_finished_marker'
        if event is None and time.time()>=due:event='half_hour_progress';due+=1800
    if event:
        report={'event':event,**snapshot(progress)}
        with (analysis/'progress_reports.jsonl').open('a')as stream:stream.write(json.dumps(report,ensure_ascii=False)+'\n')
        print(json.dumps(report,ensure_ascii=False),flush=True)
        if event!='half_hour_progress':break
    time.sleep(10)
