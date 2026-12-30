// Open the real app once, without a model, and check the window, the menu bar and the pet:
//   node apps/figgy-desktop/tests/real-window.mjs [folder for pictures]
// It needs Node 22 or later, like the app. It uses an empty data folder of its own, so your chats and journal are left alone.
import assert from 'node:assert/strict';
import { spawn } from 'node:child_process';
import { once } from 'node:events';
import { mkdtempSync, rmSync, writeFileSync } from 'node:fs';
import { createRequire } from 'node:module';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { setTimeout as delay } from 'node:timers/promises';
import { fileURLToPath } from 'node:url';

const app=fileURLToPath(new URL('../',import.meta.url));
const electron=createRequire(join(app,'package.json'))('electron');
const data=mkdtempSync(join(tmpdir(),'figgy-window-')), pictures=process.argv[2];
const journal=Object.fromEntries(['URL','TOKEN','SERVER','FOLDER'].map(name=>['FIGGY_JOURNAL_'+name,'']));
const PORT=9377;
const figgy=spawn(electron,[app,'--user-data-dir='+data,'--remote-debugging-port='+PORT],
  {env:{...process.env,...journal,FIGGY_WARM:'0'},stdio:['ignore','pipe','pipe']});
let log='';
for(const output of [figgy.stdout,figgy.stderr]) output.on('data',text=>{log+=text;});

async function until(what,check) {
  for(let tries=0;tries<240;tries++) {
    const found=await check();
    if(found) return found;
    assert.equal(figgy.exitCode,null,'Figgy stopped.\n'+log);
    await delay(250);
  }
  throw new Error('Waited a minute for '+what+'.\n'+log);
}
const pages=async()=>{
  try {return (await (await fetch(`http://127.0.0.1:${PORT}/json`)).json()).filter(({type})=>type==='page');}
  catch {return [];}
};
async function open(target) {
  const socket=new WebSocket(target.webSocketDebuggerUrl), waiting=new Map();
  let count=0;
  await new Promise((done,fail)=>{socket.onopen=done;socket.onerror=fail;});
  socket.onmessage=({data:text})=>{const {id,result}=JSON.parse(text);waiting.get(id)?.(result);waiting.delete(id);};
  const send=(method,params={})=>new Promise(done=>{waiting.set(++count,done);socket.send(JSON.stringify({id:count,method,params}));});
  return {
    async run(expression) {
      const {result,exceptionDetails}=await send('Runtime.evaluate',{expression,awaitPromise:true,returnByValue:true});
      assert(!exceptionDetails,JSON.stringify(exceptionDetails));
      return result.value;
    },
    async picture(name) {
      if(pictures) writeFileSync(join(pictures,name),Buffer.from((await send('Page.captureScreenshot')).data,'base64'));
    },
  };
}

try {
  await until('the window',()=>log.includes('Figgy opened at'));
  const window=await open(await until('the page',async()=>(await pages()).find(({url})=>!url.includes('pet.html'))));
  await until('Figgy to be ready',()=>window.run(`document.querySelector('#open-pet').offsetParent!==null`));
  const place=await window.run(`(()=>{const box=name=>document.querySelector(name).getBoundingClientRect();
    const free=navigator.windowControlsOverlay.getTitlebarAreaRect();
    return {left:box('#home').left,right:box('#open-pet').right,from:free.left,to:free.right,wide:innerWidth,scroll:document.documentElement.scrollWidth};})()`);
  console.log(place);
  // Nothing may lie under the system's own buttons, which are on the left on a Mac and on the right on Windows.
  assert(process.platform==='darwin'?place.from>40:place.to<place.wide-40);
  assert(place.left>=place.from&&place.right<=place.to&&place.scroll<=place.wide);
  // The colours of the bar change with the theme, through a call that a Mac does not have.
  await window.run(`figgyDesktop.setDark(true),figgyDesktop.setDark(false)`);
  await delay(1500);
  await window.picture('window.png');

  await window.run('figgyDesktop.openPet()');
  const pet=await open(await until('the pet',async()=>(await pages()).find(({url})=>url.includes('pet.html'))));
  await delay(2500);
  await pet.picture('pet.png');
  assert.equal(await pet.run('document.visibilityState'),'visible');
  await window.run('figgyDesktop.closePet()');
  await until('the pet to go',async()=>!(await pages()).some(({url})=>url.includes('pet.html')));
  assert(!/TypeError|ReferenceError|Uncaught|not a function/.test(log),log);
  window.run('window.close()').catch(()=>{});
  if(figgy.exitCode===null) await once(figgy,'exit',{signal:AbortSignal.timeout(20000)});
  assert.equal(figgy.exitCode,0,log);
  console.log('The window, the bar and the pet work.');
} finally {
  if(figgy.exitCode===null) figgy.kill();
  await delay(500);
  rmSync(data,{recursive:true,force:true,maxRetries:8,retryDelay:300});
}
process.exit(0);
