import { readFileSync } from 'node:fs';
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { fileURLToPath } from 'node:url';
import { build } from 'esbuild';
import { JSDOM } from 'jsdom';

const path=name=>fileURLToPath(new URL(name,import.meta.url));

async function waitFor(predicate) {
  for(let tries=0;tries<120;tries++) {
    if(predicate()) return;
    await new Promise(resolve=>setTimeout(resolve,25));
  }
  assert.fail('The desktop did not finish the simulated step');
}

test('desktop transcribes a handheld reminder and cancels a chat when the handheld stops it',async t=>{
  const bundle=await build({entryPoints:[path('../renderer/app.js')],bundle:true,write:false,format:'iife',
    plugins:[{name:'native-window',setup(plugin){
      plugin.onResolve({filter:/^\/vendor\/markdown-it\.mjs$/},()=>({path:path('../node_modules/markdown-it/dist/browser/markdown-it.esm.min.mjs')}));
      plugin.onResolve({filter:/^\.\/mascot\.js$/},()=>({path:'mascot',namespace:'test'}));
      plugin.onLoad({filter:/./,namespace:'test'},()=>({contents:'export const createMascot = () => ({update(){},setPlaybackMeter(){}})'}));
    }}],
  });
  const {window}=new JSDOM(readFileSync(path('../renderer/index.html'),'utf8'),{
    url:'http://127.0.0.1:8798',runScripts:'outside-only',
  });
  t.after(()=>{
    window.dispatchEvent(new window.Event('pagehide'));
    window.close();
  });
  window.AbortSignal=AbortSignal;
  window.AudioContext=class {
    state='running';
    createGain(){return {connect(){},gain:{}};}
    createAnalyser(){return {connect(){}};}
  };
  const requests=[];
  let recording='AAABAA==', chatStarted=false, cancelled=false;
  const turn=()=>({id:'fixture',persona:'companion',status:cancelled?'stopped':'running',
    request:{prompt:'Hello'},outputs:{reply:''},error:null});
  window.fetch=async(url,options)=>{
    const body=options?.body?JSON.parse(options.body):undefined;
    requests.push({url,body});
    switch(url){
      case '/api/bootstrap': return Response.json({handheldLink:true,personas:{companion:'Companion'},voices:{voices:{}},turns:[],
        preferences:{persona:'companion',speaker:true,rate:1,volume:80,theme:'system',captions:true,motion:true}});
      case '/api/link/sync': {
        const packet=body.ready_for_recording?recording:null;
        if(packet) recording=null;
        return Response.json({recording:packet,device_online:true,device_activity:null,stop:chatStarted?body.activity:null});
      }
      case '/api/microphone': return Response.json({text:'Figgy, remind me to stretch in twenty minutes.'});
      case '/api/speech': return new Response(null,{status:204});
      case '/api/chat': chatStarted=true;return Response.json(turn());
      case '/api/chat/fixture': return Response.json(turn());
      case '/api/chat/fixture/stop': cancelled=true;return Response.json(turn());
      default: return new Response(null,{status:404});
    }
  };
  window.eval(bundle.outputFiles[0].text);
  await waitFor(()=>requests.some(call=>call.url==='/api/speech'));
  const speech=requests.find(call=>call.url==='/api/speech');
  assert.equal(requests.find(call=>call.url==='/api/microphone').body.audio,'AAABAA==');
  assert.match(speech.body.text,/Reminder 1 set/);
  assert.match(speech.body.device_activity,/^[0-9a-f]{32}$/);
  assert.match(window.document.querySelector('#reminders').textContent,/stretch/);
  assert.equal(window.document.querySelector('#handheld-status').textContent,'Handheld connected');
  await waitFor(()=>!window.document.querySelector('#send').disabled);
  window.document.querySelector('#message').value='Hello';
  window.document.querySelector('#composer').dispatchEvent(new window.Event('submit',{cancelable:true}));
  await waitFor(()=>cancelled);
  await waitFor(()=>!window.document.querySelector('#send').disabled);
  assert.equal(requests.filter(call=>call.url==='/api/chat/fixture/stop').length,1);
  assert.equal(requests.filter(call=>call.url==='/api/speech').length,1);
});
