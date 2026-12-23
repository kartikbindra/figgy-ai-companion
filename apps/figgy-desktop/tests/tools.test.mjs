import { readFileSync } from 'node:fs';
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { JSDOM } from 'jsdom';
import { parseCommand } from '../renderer/commands.js';
import { createReminders, createTimer, formatTime } from '../renderer/timer.js';
import { createTools } from '../renderer/tools.js';

const markup = readFileSync(new URL('../renderer/index.html', import.meta.url), 'utf8');
const tick = () => new Promise(resolve => setImmediate(resolve));

function installDom(t, html) {
  const {window} = new JSDOM(html, {url:'http://127.0.0.1/'});
  for (const name of ['window','document','navigator']) {
    const original = Object.getOwnPropertyDescriptor(globalThis,name);
    Object.defineProperty(globalThis,name,{configurable:true,value:name==='window'?window:window[name]});
    t.after(()=>original ? Object.defineProperty(globalThis,name,original) : delete globalThis[name]);
  }
  t.after(()=>window.close());
  return window;
}

function toolWindow(t, request) {
  const window=installDom(t,markup);
  const dialog=window.document.querySelector('#tools');
  return {window,dialog,run:createTools(dialog,{request,openDialog:element=>{element.open=true;}})};
}

test('routes typed and spoken tool commands while preserving search terms and dial targets',()=>{
  const commands = [
    ['set a timer for two minutes and thirty seconds',{type:'timer',action:'start',seconds:150}],
    ['start a 1.5 minute timer',{type:'timer',action:'start',seconds:90}],
    ['start a pomodoro',{type:'timer',action:'pomodoro'}],
    ['pause the timer',{type:'timer',action:'pause'}],
    ['set a timer for -5 minutes',{type:'invalidTimer'}],
    ['set a timer for 25 hours',{type:'invalidTimer'}],
    ['search the web for Beyoncé & Jay-Z',{type:'search',query:'Beyoncé & Jay-Z'}],
    ['fact-check that Venus has no moons.',{type:'search',query:'that Venus has no moons.',factCheck:true}],
    ['what’s on my screen?',{type:'screen'}],
    ['play something romantic.',{type:'music',query:'romantic playlist'}],
    ['play Daft Punk on Spotify',{type:'music',query:'Daft Punk'}],
    ['pause music',{type:'musicControl',action:'pause'}],
    ['change the song',{type:'musicControl',action:'next'}],
    ['previous track',{type:'musicControl',action:'previous'}],
    ['call +1 (202) 555-0100',{type:'call',target:'+1 (202) 555-0100'}],
  ];
  for (const [input,command] of commands) {
    assert.deepEqual(parseCommand(input),command,input);
    assert.deepEqual(parseCommand(`Hey Figgy, ${input}`,{recognized:true}),command,input);
    assert.equal(parseCommand(input,{recognized:true}),null,input);
  }
  assert.equal(parseCommand('next'),null);
  assert.equal(parseCommand('call it a day'),null);
});

test('routes journal and Mindset Vault commands and keeps the note intact',()=>{
  const note='Practiced café vocabulary.\nAnswered 3 questions!';
  assert.deepEqual(parseCommand(`Save progress to my journal: ${note}`),{type:'journal',kind:'progress',content:note});
  assert.deepEqual(parseCommand('Hey Figgy, save a thought to my Mindset Vault. Take small breaks.',{recognized:true}),
    {type:'journal',kind:'thought',content:'Take small breaks.'});
  assert.deepEqual(parseCommand('Check journal connection'),{type:'journalStatus'});
  assert.deepEqual(parseCommand('Save progress to my journal: A private note.',{recognized:true}),{type:'journalWakeWord'});
  assert.equal(parseCommand('I want to save progress to my journal someday.'),null);
});

test('checks the journal and shows the receipt only after a successful save',async t=>{
  const calls=[];
  const {dialog,run}=toolWindow(t,async(path,body)=>{
    assert.equal(path,'/api/tools/journal');
    calls.push(body);
    if (!body) return {json:async()=>({canWrite:true})};
    if (body.kind==='thought') throw new Error('The save was not confirmed. Check your Mindset Vault before retrying.');
    return {json:async()=>({date:'2026-12-03'})};
  });
  await run(parseCommand('Check journal connection'));
  assert.match(dialog.textContent,/Journal connected with write access/);
  await run(parseCommand('Save progress to my journal: Finished my practice set.'));
  assert.match(dialog.textContent,/Saved to your journal for 2026-12-03/);
  await run(parseCommand('Save a thought to my Mindset Vault: Small breaks helped.'));
  assert.match(dialog.textContent,/The save was not confirmed\. Check your Mindset Vault/);
  await run(parseCommand('Save a thought to my Mindset Vault'));
  assert.match(dialog.textContent,/Include what you want to save/);
  assert.deepEqual(calls,[undefined,{kind:'progress',content:'Finished my practice set.'},
    {kind:'thought',content:'Small breaks helped.'}]);
});

test('reviews the exact text of an inferred journal entry and dispatches one save',async t=>{
  const calls=[], replies=[];
  const {dialog,run}=toolWindow(t,async(path,body)=>{
    calls.push([path,body]);
    return {json:async()=>({date:'2026-12-10'})};
  });
  const report=(message)=>replies.push(message);
  await run(parseCommand('Could you save this to my journal: Practiced café vocabulary.'),report);
  assert.match(dialog.textContent,/Practiced café vocabulary/);
  assert.equal(calls.length,0);
  const confirm=dialog.querySelector('.tool-content button');
  assert.equal(confirm.textContent,'Save this entry');
  confirm.click();
  confirm.click();
  await tick();
  assert.deepEqual(calls,[['/api/tools/journal',{kind:'progress',content:'Practiced café vocabulary.'}]]);
  assert.deepEqual(replies,['Review the text before saving it to your journal.','Saved to your journal for 2026-12-10.']);
});

test('preserves timer time while paused and runs all four Pomodoro sessions',()=>{
  let time=0;
  const timer=createTimer(()=>time);
  timer.apply('start',10);
  time+=1_500;
  timer.apply('pause');
  time+=100_000;
  assert.equal(timer.snapshot().remaining,9);
  assert.equal(timer.apply('status'),'0:09 remaining.');
  timer.apply('resume');
  time+=8_500;
  assert.equal(timer.advance(),'Timer finished.');
  assert.equal(timer.advance(),null);

  timer.apply('pomodoro',60);
  for (let session=1;session<=4;session++) {
    assert.equal(timer.snapshot().remaining,60);
    time+=60_000;
    assert.match(timer.advance(),/Focus session finished/);
    const breakSeconds=session===4?900:300;
    assert.equal(timer.snapshot().remaining,breakSeconds);
    assert.equal(timer.snapshot().deadline,null);
    timer.apply('resume');
    time+=breakSeconds*1000;
    assert.match(timer.advance(),session===4?/cycle complete/:/next focus session/);
    if (session<4) timer.apply('resume');
  }
  assert.equal(timer.snapshot(),null);
  timer.apply('pomodoro');
  assert.equal(timer.snapshot().remaining,1500);
  assert.equal(timer.apply('cancel'),'Timer cancelled.');
  assert.equal(timer.snapshot(),null);
});

test('names, repeats, lists, and cancels reminders independently of a timer',()=>{
  let now=0;
  const reminders=createReminders(()=>now);
  const timer=createTimer(()=>now);
  timer.apply('start',20);
  const first=parseCommand('Figgy, remind me to stretch in five seconds and repeat.',{recognized:true});
  assert.deepEqual(first,{type:'reminder',action:'start',message:'stretch',seconds:5,repeat:true});
  assert.deepEqual(parseCommand('remind me to Call Alex in 10 seconds'),
    {type:'reminder',action:'start',message:'Call Alex',seconds:10,repeat:false});
  assert.deepEqual(parseCommand('remind me to stretch in 25 hours'),{type:'invalidReminder'});
  assert.match(reminders.apply(first),/Reminder 1 set/);
  reminders.apply(parseCommand('remind me to drink water in 8 seconds'));
  assert.match(reminders.apply(parseCommand('list reminders')),/Active reminders/);
  now=17_300;
  assert.deepEqual(reminders.advance(),['stretch','drink water']);
  assert.equal(reminders.snapshot()[0].deadline,20_000);
  assert.equal(timer.snapshot().remaining,3);
  assert.equal(reminders.apply(parseCommand('Figgy, cancel reminder one')), 'Reminder 1 cancelled.');
  assert.equal(reminders.snapshot().length,0);
});

test('says the time of day for reminders an hour or more away',()=>{
  const noon=new Date(2026,11,23,12,0,0).getTime();
  const reminders=createReminders(()=>noon);
  assert.equal(reminders.apply({action:'start',message:'gym',seconds:6*3600}),'Reminder 1 set for 6:00 PM.');
  assert.equal(reminders.apply({action:'start',message:'tea',seconds:20*60}),'Reminder 2 set for 20:00.');
  assert.equal(formatTime(3599),'59:59');
  assert.equal(formatTime(64_858),'18:00:58');
});

test('shows search sources and a fact check with numbered citations',async t=>{
  const source={title:'Venus facts',url:'https://science.nasa.gov/venus/',snippet:'Venus has no moons.'};
  const {dialog,run}=toolWindow(t,async(path,body)=>{
    assert.equal(path,'/api/tools/search');
    assert.equal(body.query,'Venus has no moons');
    return {json:async()=>({results:[source],assessment:body.factCheck?'NASA confirms the claim [1].':undefined})};
  });
  await run(parseCommand('Search the web for Venus has no moons'));
  assert.equal(dialog.querySelector('a').textContent,source.title);
  await run(parseCommand('Fact-check Venus has no moons'));
  assert.match(dialog.textContent,/NASA confirms the claim \[1\]/);
  assert.equal(dialog.querySelector('a').textContent,'1. Venus facts');
  assert.equal(dialog.querySelector('a').href,source.url);
});

test('captures a single screenshot and sends it only after review',async t=>{
  const screenshot='data:image/jpeg;base64,/9j//9k=';
  let stopped=0;
  const calls=[];
  const {window,dialog,run}=toolWindow(t,async(path,body)=>{
    calls.push([path,body]);
    return {json:async()=>({description:'A Figgy test card.'})};
  });
  Object.defineProperty(window.navigator,'mediaDevices',{value:{
    getDisplayMedia:async options=>{
      assert.deepEqual(options,{video:true,audio:false});
      return {getTracks:()=>[{stop:()=>stopped++}]};
    },
  }});
  window.HTMLMediaElement.prototype.play=async()=>{};
  Object.defineProperties(window.HTMLVideoElement.prototype,{
    videoWidth:{value:1920},videoHeight:{value:1080},
  });
  window.HTMLCanvasElement.prototype.getContext=()=>({drawImage:()=>{}});
  window.HTMLCanvasElement.prototype.toDataURL=function(type){
    assert.equal(type,'image/jpeg');
    assert.equal(this.width,1440);
    return screenshot;
  };
  run(parseCommand('What’s on my screen?'));
  dialog.querySelector('.tool-content button').click();
  await tick();
  assert.equal(stopped,1);
  assert.equal(dialog.querySelector('img').src,screenshot);
  assert.deepEqual(calls,[]);
  dialog.querySelector('.tool-content button').click();
  await tick();
  assert.deepEqual(calls,[['/api/tools/screen',{image:screenshot}]]);
  assert.match(dialog.textContent,/A Figgy test card/);
  assert.equal(dialog.querySelector('img'),null);
});

test('releases a display selected after the screenshot dialog closes',async t=>{
  let chooseDisplay;
  let stopped=false;
  const {window,dialog,run}=toolWindow(t,async()=>assert.fail('Screenshot was not approved'));
  Object.defineProperty(window.navigator,'mediaDevices',{value:{
    getDisplayMedia:()=>new Promise(resolve=>{chooseDisplay=resolve;}),
  }});
  run(parseCommand('What’s on my screen?'));
  dialog.querySelector('.tool-content button').click();
  dialog.open=false;
  dialog.dispatchEvent(new window.Event('close'));
  chooseDisplay({getTracks:()=>[{stop:()=>{stopped=true;}}]});
  await tick();
  assert.equal(stopped,true);
  assert.equal(dialog.querySelector('img'),null);
});

test('links Spotify searches and dispatches exact playback controls',async t=>{
  const actions=[];
  const {dialog,run}=toolWindow(t,async(path,{action})=>{
    assert.equal(path,'/api/tools/spotify');
    actions.push(action);
    if (action==='previous') throw new Error('Start a track in Spotify.');
    return {ok:true};
  });
  await run(parseCommand('Play Simon & Garfunkel on Spotify'));
  assert.equal(dialog.querySelector('a').href,'https://open.spotify.com/search/Simon%20%26%20Garfunkel');
  assert.deepEqual(actions,[]);
  await run(parseCommand('Pause music'));
  assert.match(dialog.textContent,/Spotify pause requested/);
  const buttons=Array.from(dialog.querySelectorAll('.tool-content button'));
  buttons.find(button=>button.textContent==='Previous track').click();
  await tick();
  assert.deepEqual(actions,['pause','previous']);
  assert.match(dialog.textContent,/Start a track in Spotify/);
  assert.ok(buttons.every(button=>!button.disabled));
});

test('asks for a selected contact or a valid number before opening the system dialer',async t=>{
  const opened=[];
  const {window,dialog,run}=toolWindow(t);
  window.figgyDesktop={openNumber:async number=>opened.push(number)};
  run(parseCommand('Call +1 (202) 555-0100'));
  assert.deepEqual(opened,[]);
  assert.equal(dialog.querySelector('a').href,'tel:+12025550100');
  dialog.querySelector('a').click();
  assert.deepEqual(opened,['+12025550100']);

  delete window.figgyDesktop;
  Object.defineProperty(window.navigator,'contacts',{value:{select:async(fields,options)=>{
    assert.deepEqual(fields,['name','tel']);
    assert.deepEqual(options,{multiple:false});
    return [{name:['Alex'],tel:['+1-202-555-0101','202 555 0102','tel:bad']}];
  }}});
  run(parseCommand('Call Alex'));
  assert.equal(dialog.querySelector('a'),null);
  [...dialog.querySelectorAll('button')].find(button=>button.textContent==='Choose contact').click();
  await tick();
  assert.deepEqual([...dialog.querySelectorAll('a')].map(link=>link.href),['tel:+12025550101','tel:2025550102']);
  dialog.querySelector('input').value='12#34';
  dialog.querySelector('form').dispatchEvent(new window.Event('submit',{cancelable:true}));
  assert.equal(dialog.querySelector('a'),null);
  assert.match(dialog.textContent,/Enter a valid phone number/);
});

test('the standalone phone page resolves a typed call command locally',async t=>{
  const html=readFileSync(new URL('../renderer/phone.html',import.meta.url),'utf8');
  const {document}=installDom(t,html);
  await import('../renderer/phone-page.js');
  document.querySelector('#call-target').value='Call +1 (202) 555-0100';
  document.querySelector('#call-command button').click();
  assert.equal(document.querySelector('#dialer a').href,'tel:+12025550100');
});

test('phone controls pair, display a handheld timer, stop the displayed reply, and disconnect',async t=>{
  const html=readFileSync(new URL('../renderer/phone.html',import.meta.url),'utf8');
  const window=installDom(t,html.replace('class="phone-link" hidden','class="phone-link"'));
  const {document}=window;
  const fetch=globalThis.fetch;
  const calls=[];
  const reply='1'.repeat(32);
  globalThis.fetch=async(path,options)=>{
    calls.push([path,options]);
    if(path.endsWith('/stop')) return Response.json({requested:true});
    return Response.json({persona:'First Principles',activity:reply,desktop:{online:true,phase:'idle',timer:null},
      device:{online:true,phase:'speaking',timer:{kind:'pomodoro',phase:'focus',remaining:74,paused:false}}});
  };
  t.after(()=>{globalThis.fetch=fetch;});
  await import('../renderer/phone-page.js?paired');
  try {
    const key=document.querySelector('#link-key');
    key.value='ExamplePhonePairingKey123456';
    document.querySelector('#link-form').dispatchEvent(new window.Event('submit',{cancelable:true}));
    await tick();
    assert.equal(key.value,'');
    assert.equal(document.querySelector('#link-controls').hidden,false);
    assert.equal(document.querySelector('#link-device').textContent,'Speaking');
    assert.equal(document.querySelector('#link-device-timer').textContent,'Focus 1:14');
    assert.equal(document.querySelector('#link-desktop-timer').textContent,'None');
    const stop=document.querySelector('#link-stop');
    stop.click();
    await tick();
    assert.equal(document.querySelector('#link-status').textContent,'Stop requested.');
    assert.deepEqual(JSON.parse(calls[1][1].body),{activity:reply});
    assert.equal(calls[0][1].headers.Authorization,'Bearer ExamplePhonePairingKey123456');
    document.querySelector('#link-disconnect').click();
    assert.equal(document.querySelector('#link-controls').hidden,true);
    assert.equal(stop.disabled,true);
  } finally {
    window.dispatchEvent(new window.Event('pagehide'));
  }
});
