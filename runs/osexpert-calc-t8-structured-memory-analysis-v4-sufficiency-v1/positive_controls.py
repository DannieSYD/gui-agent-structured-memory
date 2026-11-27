"""Saved bidirectional generic controls. No benchmark references, VM or API."""
import base64,io,json,tempfile
from pathlib import Path
import numpy as np
from PIL import Image,ImageDraw
from examples.desktop_structured_memory_v4 import StructuredMemory,TaskMemoryCapability
from openvlharness.contracts import VirtualCall
HERE=Path(__file__).resolve().parent
GOAL='Make the indicator blue. Preserve only the visible caption pixels.'
A=[10,35,45,70];B=[65,45,125,85];ANCHOR=[85,5,97,17]
def image():
 im=Image.new('RGB',(140,100),'white');d=ImageDraw.Draw(im);d.rectangle([10,35,44,69],fill='blue');d.text((67,60),'caption',fill='black')
 im.paste(Image.fromarray(np.random.default_rng(19).integers(0,255,(12,12,3),dtype=np.uint8)),(85,5));return im
def url(im):
 b=io.BytesIO();im.save(b,'PNG');return 'data:image/png;base64,'+base64.b64encode(b.getvalue()).decode()
def invoke(m,op,**kw):
 r=TaskMemoryCapability().invoke(VirtualCall('control','Task_Memory',{'op':op,**kw}),m);assert r.ok,r.error;return r.data
def requirement(key,kind,scope,mode):
 return {'id':key,'kind':kind,'source':{'kind':'text','record_id':'record_0000','field':'input.text'},'quote':GOAL,
 'expectation':'Indicator is visibly blue' if key=='visual' else 'Only captured caption RGB pixels equal their initial bound',
 'scope':[scope],'verification_mode':mode}
def recall(m,region,source='input_image_1'):
 return invoke(m,'recall',refs=[{'kind':'image','source_image_id':source,'coords':region,'padding':0}])['resolved_refs'][0]['evidence_id']
def claim(e,key,region):
 return {'requirement_id':key,'assertion':'The original bounded proposition holds','verdict':'supported','coverage':'full','basis':'model_visual',
 'scope':['untrusted model label'],'unknowns':[],'evidence':[{'evidence_id':e,'region':region,'observation':'Observed exact bounded area'}]}
def verify(m,claims):return invoke(m,'verify',node_id='task',claims=claims,coverage_review='Both original visible propositions checked at their declared assurance levels')['verification']
with tempfile.TemporaryDirectory(prefix='v4-positive-controls-') as tmp:
 m=StructuredMemory(tmp);m.start([{'type':'text','value':GOAL},{'type':'image','value':url(image())}])
 invoke(m,'decompose',nodes=[{'id':'task','requirements':[requirement('visual','outcome','A','visual'),requirement('keep','preservation','B','visible_pixels_equal')],'effects':['A']}])
 for key,region in [('visual',A),('keep',B)]:invoke(m,'bind_target',node_id='task',requirement_id=key,source_image_id='input_image_1',region=region,
  anchors=[ANCHOR],description='Full bounded synthetic component',coverage_rationale='The actual fixed rectangle contains the entire declared bounded proposition')
 small=[10,35,25,70];item=claim(recall(m,small),'visual',small);negative=verify(m,[item])['claims'][0]
 item['evidence'][0]['scope']=['everything'];relabel=verify(m,[item])['claims'][0]
 full=claim(recall(m,A),'visual',A);positive_M=verify(m,[full])['claims'][0]
 m.action_changed();later=image();ImageDraw.Draw(later).rectangle([0,90,5,95],fill='red')
 source=m.register_image(url(later),provenance='synthetic later capture');m.capture_image(source,'synthetic action')
 final=verify(m,[claim(recall(m,A,source),'visual',A),claim(recall(m,B,source),'keep',B)])
 assert not negative['verified'] and not relabel['verified'] and positive_M['verified']
 assert [c['verification_level'] for c in final['claims']]==['M','P'] and m.nodes['task']['verified']
 result={'synthetic_non_benchmark':True,'new_model_requests':0,'insufficient_area':negative,'same_evidence_relabel':relabel,
  'new_full_observation_passes_M':positive_M,'legal_checked_M_and_P_final':final,'qualified_root_verified':m.nodes['task']['verified'],
  'limits':'M semantic interpretation is model judged; P is bounded RGB comparison. Neither is independent global resource or native evaluation.'}
 (HERE/'positive_controls.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n')
 print(json.dumps({'insufficient_passed':negative['verified'],'relabel_passed':relabel['verified'],'new_observation_passed_M':positive_M['verified'],
  'final_levels':[c['verification_level'] for c in final['claims']],'qualified_root_verified':m.nodes['task']['verified']}))
