import {spawn} from 'node:child_process';
import {readFileSync,writeFileSync,mkdtempSync,rmSync} from 'node:fs';
import {tmpdir} from 'node:os';
import path from 'node:path';

const root=process.argv[2];
if(!path.isAbsolute(root))throw new Error('An absolute report directory is required');
const report=JSON.parse(readFileSync(root+'/report.json','utf8'));
const profile=mkdtempSync(path.join(tmpdir(),'sol-pilot-report-'));
const browser=spawn('/home/dannie/.cache/ms-playwright/chromium-1117/chrome-linux/chrome',[
  '--headless=new','--no-sandbox','--disable-gpu','--disable-dev-shm-usage','--no-first-run',
  '--no-default-browser-check','--remote-debugging-port=0',`--user-data-dir=${profile}`,'about:blank'],
  {stdio:['ignore','ignore','pipe']});
const sleep=ms=>new Promise(resolve=>setTimeout(resolve,ms));
const checks=[],errors=[];let socket;
function assert(ok,label){if(!ok)throw new Error(label);checks.push(label)}
try{
  let stderr='';browser.stderr.on('data',s=>stderr+=s);let port;
  for(let i=0;i<150;i++){
    port=stderr.match(/DevTools listening on ws:\/\/127\.0\.0\.1:(\d+)/)?.[1];
    if(port)break;if(browser.exitCode!==null)throw new Error(stderr.slice(-2000));await sleep(100);
  }
  if(!port)throw new Error('Browser did not start');
  const targets=await(await fetch(`http://127.0.0.1:${port}/json/list`)).json();
  socket=new WebSocket(targets.find(t=>t.type==='page').webSocketDebuggerUrl);
  await new Promise((resolve,reject)=>{socket.addEventListener('open',resolve,{once:true});socket.addEventListener('error',reject,{once:true})});
  let sequence=0;const pending=new Map();
  socket.addEventListener('message',event=>{
    const m=JSON.parse(event.data);
    if(m.id){const p=pending.get(m.id);if(p){pending.delete(m.id);m.error?p.reject(new Error(m.error.message)):p.resolve(m.result)}}
    else if(m.method==='Runtime.exceptionThrown')errors.push(m.params.exceptionDetails.text);
  });
  const send=(method,params={})=>new Promise((resolve,reject)=>{
    const id=++sequence;pending.set(id,{resolve,reject});socket.send(JSON.stringify({id,method,params}));
    setTimeout(()=>{if(pending.delete(id))reject(new Error('CDP timeout: '+method))},20000).unref();
  });
  const evaluate=async expression=>{const r=await send('Runtime.evaluate',{expression,returnByValue:true,awaitPromise:true});if(r.exceptionDetails)throw new Error(r.exceptionDetails.text);return r.result.value};
  await send('Page.enable');await send('Runtime.enable');
  await send('Emulation.setDeviceMetricsOverride',{width:1400,height:1000,deviceScaleFactor:1,mobile:false});
  await send('Page.navigate',{url:'file://'+root+'/report.html'});
  let ready=false;for(let i=0;i<100;i++){if(await evaluate('document.querySelectorAll("#tabs button").length===5')){ready=true;break}await sleep(100)}
  assert(ready,'All five tasks load offline');
  assert(await evaluate('document.querySelectorAll("#outcomes tr").length===6'),'All planned tasks remain in the outcomes table');
  assert(await evaluate('document.querySelectorAll(".cards .card").length===4'),'Accuracy, coverage and both cost bounds are visible');
  for(let n=0;n<report.cases.length;n++){
    await evaluate(`selectTask(${n})`);
    assert(await evaluate(`document.querySelector('#task h3').textContent===${JSON.stringify(report.cases[n].name)}`),'Task selector '+n);
    if(report.cases[n].screens.length){
      await evaluate('Promise.all([...document.images].map(x=>x.decode()))');
      assert(await evaluate('[...document.images].every(x=>x.complete&&x.naturalWidth>0)'),'Captured screenshot decodes '+n);
      await evaluate('slider.value=slider.max;slider.dispatchEvent(new Event("input"))');
      assert(await evaluate('caption.textContent.startsWith((Number(slider.max)+1)+"/")'),'Last screenshot reachable '+n);
    }
  }
  await evaluate('selectTask(0)');
  const screenshot=await send('Page.captureScreenshot',{format:'png'});
  writeFileSync(root+'/qa-report.png',Buffer.from(screenshot.data,'base64'));
  await send('Emulation.setDeviceMetricsOverride',{width:390,height:844,deviceScaleFactor:1,mobile:true});
  assert(await evaluate('document.documentElement.scrollWidth<=innerWidth+1'),'Mobile layout has no page overflow');
  assert(errors.length===0,'No browser execution errors');
  writeFileSync(root+'/qa.json',JSON.stringify({passed:true,checks,errors,local_GPU:false},null,2));
  console.log(JSON.stringify({passed:true,checks:checks.length}));
}finally{
  socket?.close();browser.kill();
  if(browser.exitCode===null)await new Promise(resolve=>browser.once('exit',resolve));
  rmSync(profile,{recursive:true,force:true});
}
