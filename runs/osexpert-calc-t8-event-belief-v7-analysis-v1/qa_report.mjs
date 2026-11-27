import {spawn} from 'node:child_process';
import {writeFileSync,mkdtempSync,rmSync,readFileSync} from 'node:fs';
import {tmpdir} from 'node:os';
import path from 'node:path';
const root=process.argv[2], mode=process.argv[3];
if(!path.isAbsolute(root)||!['v4','ab','graph'].includes(mode))throw new Error('Absolute report path and v4/ab required');
const report=JSON.parse(readFileSync(root+'/report.json','utf8'));
const profile=mkdtempSync(path.join(tmpdir(),'calc8-final-report-'));
const chrome=spawn('/home/dannie/.cache/ms-playwright/chromium-1117/chrome-linux/chrome',[
 '--headless=new','--no-sandbox','--disable-gpu','--disable-dev-shm-usage','--no-first-run',
 '--no-default-browser-check','--remote-debugging-port=0',`--user-data-dir=${profile}`,'about:blank'],{stdio:['ignore','ignore','pipe']});
const sleep=ms=>new Promise(r=>setTimeout(r,ms));let socket;const checks=[],errors=[];
function assert(condition,label){if(!condition)throw new Error(label);checks.push(label)}
try{
 let stderr='';chrome.stderr.on('data',s=>stderr+=s);let port;
 for(let n=0;n<250;n++){port=stderr.match(/DevTools listening on ws:\/\/127\.0\.0\.1:(\d+)/)?.[1];if(port)break;if(chrome.exitCode!==null)throw new Error(stderr.slice(-1000));await sleep(100)}
 if(!port)throw new Error('Browser did not start');
 const targets=await(await fetch(`http://127.0.0.1:${port}/json/list`)).json();socket=new WebSocket(targets.find(t=>t.type==='page').webSocketDebuggerUrl);
 await new Promise((r,j)=>{socket.addEventListener('open',r,{once:true});socket.addEventListener('error',j,{once:true})});
 let sequence=0;const pending=new Map();socket.addEventListener('message',e=>{const m=JSON.parse(e.data);if(m.id){const p=pending.get(m.id);if(p){pending.delete(m.id);m.error?p.j(new Error(m.error.message)):p.r(m.result)}}else if(m.method==='Runtime.exceptionThrown')errors.push(m.params.exceptionDetails.text)});
 const send=(method,params={})=>new Promise((r,j)=>{const id=++sequence;pending.set(id,{r,j});socket.send(JSON.stringify({id,method,params}));setTimeout(()=>{if(pending.delete(id))j(new Error('CDP timeout: '+method))},20000).unref()});
 const evaluate=async expression=>{const r=await send('Runtime.evaluate',{expression,returnByValue:true,awaitPromise:true});if(r.exceptionDetails)throw new Error(r.exceptionDetails.text);return r.result.value};
 await send('Page.enable');await send('Runtime.enable');await send('Emulation.setDeviceMetricsOverride',{width:1400,height:1000,deviceScaleFactor:1,mobile:false});
 await send('Page.navigate',{url:'file://'+root+'/report.html'});
 let ready=false;for(let n=0;n<100;n++){if(await evaluate('!!document.querySelector("select option")')){ready=true;break}await sleep(100)}assert(ready,'Report initialized offline');
 if(mode==='v4'){
  assert(await evaluate(`document.querySelectorAll('#snap option').length===${report.snapshots}`),'All snapshots available');
  assert(await evaluate(`document.querySelectorAll('#record option').length===${report.records}`),'All I/O records available');
  assert(await evaluate("document.querySelector('#summary').textContent.includes('原生分数')"),'Native result explicit');
  await evaluate("snap.value=0;snap.dispatchEvent(new Event('change'))");
  assert(await evaluate("!document.querySelector('#graph').textContent.includes('native_verification')"),'Original pre-grade state remains separate');
  await evaluate("snap.value=DATA.snapshots.length-1;snap.dispatchEvent(new Event('change'))");
  assert(await evaluate("document.querySelector('#graph').textContent.includes('native_verification')"),'Final post-inference grade present');
  assert(await evaluate("document.querySelector('#summary').textContent.includes('M 是模型')&&document.querySelector('#summary').textContent.includes('P 只证明')"),'Evidence limits rendered');
  await evaluate("Promise.all([...document.images].map(x=>x.decode()))");
  assert(await evaluate('[...document.images].every(x=>x.complete&&x.naturalWidth>0)'),'Actual captured images decode');
 }else if(mode==='ab'){
  assert(await evaluate(`document.querySelectorAll('#arm option').length===${report.arms.length}`),'Every actual arm available');
  assert(await evaluate("document.querySelectorAll('#charts svg').length===4"),'Input, cache, image and snapshot curves rendered');
  await evaluate("arm.value=1;arm.dispatchEvent(new Event('change'))");
  assert(await evaluate("document.querySelectorAll('#charts svg').length===4"),'Bounded arm selector works');
  assert(await evaluate("!document.querySelector('#charts').innerHTML.includes('NaN')"),'Curve coordinates valid');
  assert(await evaluate("document.querySelector('#summary').textContent.includes('unknown')"),'Unknown failed-request usage retained');
 }
 if(mode==='graph'){
  assert(await evaluate('document.querySelectorAll("#arm option").length===2'),'Old and new B selectors available');
  assert(await evaluate('document.querySelectorAll("#charts svg").length===3'),'Three actual-payload charts render');
  assert(await evaluate('document.querySelectorAll("#comparison tbody tr").length===2'),'Both outcomes remain visible');
  await evaluate('arm.value=1;arm.dispatchEvent(new Event("change"))');
  assert(await evaluate('!document.querySelector("#charts").innerHTML.includes("NaN")'),'New B curves have valid coordinates');
  assert(await evaluate('document.querySelectorAll("#request option").length===REPORT.new_B.unique_prepared_bodies'),'Every actual model request view is available');
  await evaluate('requestSelect.value=0;requestSelect.dispatchEvent(new Event("change"))');
  assert(await evaluate('document.querySelector("#goal-state").textContent.includes("requirements")'),'Initial original goal state is inspectable');
  await evaluate('requestSelect.value=TRACE.length-1;requestSelect.dispatchEvent(new Event("change"))');
  assert(await evaluate('document.querySelectorAll("#graph rect").length===TRACE.at(-1).goal_frontier.length'),'Final actual-input graph renders');
  assert(await evaluate('document.querySelector("#summary").textContent.includes("未知")'),'Unknown API usage is disclosed');
 }

 await evaluate('document.fonts.ready');
 assert(await evaluate('document.fonts.check("16px ReportCJK","记忆原生评分")'),'Embedded Chinese font loads offline');
 const screenshot=await send('Page.captureScreenshot',{format:'png'});writeFileSync(root+'/qa-report.png',Buffer.from(screenshot.data,'base64'));
 await send('Emulation.setDeviceMetricsOverride',{width:390,height:844,deviceScaleFactor:1,mobile:true});
 assert(await evaluate('document.documentElement.scrollWidth<=window.innerWidth+1'),'Mobile layout without horizontal overflow');
 assert(errors.length===0,'No browser execution errors');
 writeFileSync(root+'/qa.json',JSON.stringify({checks,errors,passed:true,local_GPU:false},null,2));console.log(JSON.stringify({passed:true,checks:checks.length}));
}finally{socket?.close();chrome.kill();await new Promise(r=>chrome.once('exit',r));rmSync(profile,{recursive:true,force:true})}
