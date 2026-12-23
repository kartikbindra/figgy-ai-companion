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

async function desktopWindow(t) {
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
  return {window,script:bundle.outputFiles[0].text};
}

function submitText(window,text) {
  window.document.querySelector('#message').value=text;
  window.document.querySelector('#composer').dispatchEvent(new window.Event('submit',{cancelable:true}));
}

test('desktop transcribes a handheld reminder and cancels a chat when the handheld stops it',async t=>{
  const {window,script}=await desktopWindow(t);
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
  window.eval(script);
  await waitFor(()=>requests.some(call=>call.url==='/api/speech'));
  const speech=requests.find(call=>call.url==='/api/speech');
  assert.equal(requests.find(call=>call.url==='/api/microphone').body.audio,'AAABAA==');
  assert.match(speech.body.text,/Reminder 1 set/);
  assert.match(speech.body.device_activity,/^[0-9a-f]{32}$/);
  assert.match(window.document.querySelector('#reminders').textContent,/stretch/);
  assert.equal(window.document.querySelector('#handheld-status').textContent,'Handheld connected');
  await waitFor(()=>!window.document.querySelector('#send').disabled);
  submitText(window,"Sure, let's start a Pomodoro session right now for 25 minutes");
  await waitFor(()=>!window.document.querySelector('#timer-controls').hidden);
  assert.match(window.document.querySelector('#timer-clock').textContent,/^Focus (25:00|24:59)$/);
  assert.match(window.document.querySelector('#timer').textContent,/Pomodoro started/);
  assert.match(window.document.querySelector('#reply-scroll').textContent,/Pomodoro started/);
  submitText(window,'Could you pause my Pomodoro?');
  assert.match(window.document.querySelector('#timer-clock').textContent,/Paused/);
  submitText(window,'Could you cancel my Pomodoro?');
  assert.equal(window.document.querySelector('#timer-controls').hidden,true);
  assert.equal(requests.some(call=>call.url==='/api/chat'),false);
  submitText(window,'Hello');
  await waitFor(()=>cancelled);
  await waitFor(()=>!window.document.querySelector('#send').disabled);
  assert.equal(requests.filter(call=>call.url==='/api/chat/fixture/stop').length,1);
  assert.equal(requests.filter(call=>call.url==='/api/speech').length,1);
});

test('desktop chimes at timer expiry and announces it after the current reply',async t=>{
  const {window,script}=await desktopWindow(t);
  const pitches=[], peaks=[], speech=[], sources=[];
  let now=100000;
  window.Date.now=()=>now;
  const preferences={persona:'companion',speaker:true,rate:1,volume:80,theme:'system',captions:true,motion:true};
  window.AudioContext=class {
    state='running';
    currentTime=0;
    createGain(){return {connect(){},disconnect(){},gain:{
      setValueAtTime(){},linearRampToValueAtTime(value){peaks.push(value);},
      exponentialRampToValueAtTime(){},setTargetAtTime(){},
    }};}
    createAnalyser(){return {connect(){}};}
    createOscillator(){return {
      frequency:{setValueAtTime(value){pitches.push(value);}},
      connect(node){return node;},disconnect(){},start(){},stop(){},
    };}
    async decodeAudioData(){return {};}
    createBufferSource(){
      return {connect(){},disconnect(){},start(){sources.push(this);},stop(){this.onended();}};
    }
  };
  window.fetch=async(url,options)=>{
    const body=options?.body?JSON.parse(options.body):undefined;
    switch(url){
      case '/api/bootstrap': return Response.json({personas:{companion:'Companion'},voices:{voices:{}},turns:[],preferences});
      case '/api/preferences': return Response.json(Object.assign(preferences,body));
      case '/api/chat': return Response.json({id:'fixture',persona:'companion',status:'complete',
        request:{prompt:'Hello'},outputs:{reply:'An existing reply.'},error:null});
      case '/api/speech': speech.push(body.text);return new Response(new Uint8Array([1]));
      default: return new Response(null,{status:404});
    }
  };
  window.eval(script);
  await waitFor(()=>!window.document.querySelector('#send').disabled);
  submitText(window,'Set a timer for one second');
  submitText(window,'Hello');
  await waitFor(()=>sources.length===1);

  now+=1000;
  window.document.dispatchEvent(new window.Event('visibilitychange'));
  assert.match(window.document.querySelector('#timer').textContent,/Timer finished/);
  assert.deepEqual(pitches,[523.25,783.99,1046.5]);
  assert.deepEqual(peaks,[.24,.24,.24]);
  window.document.dispatchEvent(new window.Event('visibilitychange'));
  assert.equal(pitches.length,3);
  await new Promise(resolve=>setTimeout(resolve,650));
  assert.deepEqual(speech,['An existing reply.']);
  sources[0].onended();
  await waitFor(()=>sources.length===2);
  assert.deepEqual(speech,['An existing reply.','Timer finished.']);
  sources[1].onended();

  submitText(window,'Figgy, mute');
  await waitFor(()=>preferences.speaker===false);
  submitText(window,'Set a timer for one second');
  now+=1000;
  window.document.dispatchEvent(new window.Event('visibilitychange'));
  assert.match(window.document.querySelector('#timer').textContent,/Timer finished/);
  assert.equal(pitches.length,3);
  assert.equal(speech.length,2);
});

test('a timer follow-up keeps the action the same when the personality changes',async t=>{
  const {window,script}=await desktopWindow(t);
  const calls=[];
  const preferences={persona:'dark_comedian',speaker:false,rate:1,volume:80,theme:'system',captions:true,motion:true};
  window.fetch=async(url,options)=>{
    calls.push(url);
    switch(url){
      case '/api/bootstrap': return Response.json({personas:{dark_comedian:'Dark Comedian',existentialist:'Existentialist'},
        comicModels:{default:'Usual provider',base:'Base',pilot2:'Adapter'},
        voices:{voices:{}},turns:[],preferences});
      case '/api/preferences': return Response.json(Object.assign(preferences,JSON.parse(options.body)));
      default: return new Response(null,{status:404});
    }
  };
  window.eval(script);
  await waitFor(()=>!window.document.querySelector('#send').disabled);
  const adapter=window.document.querySelector('[name="comicModel"]');
  adapter.value='pilot2';
  adapter.dispatchEvent(new window.Event('change'));
  await waitFor(()=>preferences.comicModel==='pilot2' && window.document.querySelector('#caption').textContent.includes('pilot2'));
  submitText(window,'Could you set a timer?');
  assert.equal(window.document.querySelector('#timer-controls').hidden,true);
  assert.match(window.document.querySelector('#caption').textContent,/How long/);
  submitText(window,'For two minutes.');
  assert.match(window.document.querySelector('#caption').textContent,/Timer set for 2:00.*clock has one job/);
  submitText(window,'Figgy, switch to Existentialist.');
  await waitFor(()=>preferences.persona==='existentialist'
    && window.document.querySelector('#caption').textContent.includes('Existentialist'));
  assert.equal(window.document.querySelector('#comic-choice').hidden,true);
  submitText(window,'Could you set a timer for two minutes?');
  assert.match(window.document.querySelector('#caption').textContent,/Timer set for 2:00.*give this bit of time a purpose/i);
  assert.match(window.document.querySelector('#timer').textContent,/^Timer set for 2:00\.$/);
  assert.equal(calls.includes('/api/chat'),false);
});
