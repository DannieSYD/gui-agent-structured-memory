import getpass, hashlib, json
from pathlib import Path
import requests
root=Path(__file__).resolve().parent
key=getpass.getpass("OpenAI project key (hidden): ")
report={"kind":"read_only_model_access_check","model":"gpt-6.1-sol","credential_fingerprint":hashlib.sha256(key.encode()).hexdigest(),"inference_requests":0}
try:
 r=requests.get("https://api.openai.com/v1/models/gpt-6.1-sol",headers={"Authorization":"Bearer "+key},timeout=20)
 report.update(status=r.status_code,request_id=r.headers.get("x-request-id"))
 body=r.json()
 if r.ok: report["model_id"]=body.get("id")
 else: report["error"]={k:str((body.get("error")or{}).get(k)).replace(key,"[REDACTED]")for k in ["type","code","message"]}
except requests.RequestException as e: report["network_error"]=str(e).replace(key,"[REDACTED]")
(root/"model_access_check.json").write_text(json.dumps(report,indent=2))
print(json.dumps(report))
