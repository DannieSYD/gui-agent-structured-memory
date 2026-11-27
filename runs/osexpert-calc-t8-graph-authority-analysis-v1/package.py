"""Verify preserved results and package the reviewed report plus new raw run."""
import gzip
import hashlib
import json
from pathlib import Path
import sys
import tarfile

HERE=Path(__file__).resolve().parent
PROJECT=HERE.parents[1]
RUN=PROJECT/'runs/osexpert-calc-t8-graph-authority-b-v1'
sys.path.insert(0,str(PROJECT/'OpenVLHarness'))
from examples.desktop_memory_eval_v2 import verify_previous

assert json.loads((HERE/'qa.json').read_text())['passed']
assert json.loads((RUN/'progress.json').read_text())['state']=='finished'
checks=[verify_previous(HERE/name)for name in ['ab_integrity_before.json','v4_integrity_before.json','new_raw_integrity_after.json']]
validation=json.loads((HERE/'validation.json').read_text())
for name,digest in validation['source_sha256'].items():
    assert hashlib.sha256((HERE/'validated_sources'/name).read_bytes()).hexdigest()==digest
prefix=b'sk-'+b'01M5G0P'
scanned=0
for root in [RUN,HERE]:
    for path in root.rglob('*'):
        if not path.is_file()or'__pycache__'in path.parts:continue
        data=path.read_bytes()
        assert prefix not in data,'Credential found in an artifact'
        if path.suffix=='.gz':assert prefix not in gzip.decompress(data),'Credential found in compressed artifact'
        scanned+=1
status=json.loads((HERE/'status.json').read_text())
status.update(state='complete',native_artifact_score=1.0,agent_status='budget_exhausted',
              monitor_automatically_stopped=True,offline_browser_checks=12,
              old_results_unchanged=True,files_scanned_for_key_prefix=scanned,
              raw_integrity_checks=checks)
(HERE/'status.json').write_text(json.dumps(status,indent=2))
bundle=PROJECT/'runs/osexpert-calc-t8-graph-authority-b-v1-audit.tar.gz'
assert not bundle.exists()
def include(info):
    if'__pycache__'in Path(info.name).parts or info.name.endswith('.pyc'):return None
    return info
with tarfile.open(bundle,'w:gz',compresslevel=6)as archive:
    archive.add(RUN,arcname=RUN.name,filter=include)
    archive.add(HERE,arcname=HERE.name,filter=include)
    archive.add(RUN.with_suffix('.job.json'),arcname=RUN.with_suffix('.job.json').name)
digest=hashlib.sha256(bundle.read_bytes()).hexdigest()
bundle.with_suffix(bundle.suffix+'.sha256').write_text(digest+'  '+bundle.name+'\n')
print(json.dumps({'bundle':str(bundle),'bytes':bundle.stat().st_size,'sha256':digest,
                  'integrity':checks,'files_scanned':scanned}))
