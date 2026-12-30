import { test } from 'node:test';
import assert from 'node:assert/strict';
import { desktopWindow, submitText, waitFor } from './desktop-window.mjs';

async function open(t,{chat,...data}={}) {
  const {window,script}=await desktopWindow(t);
  const calls=[], pet=[], told=[];
  let orders;
  const preferences={hat:'sprout',theme:'dark',micMode:'push to talk',speaker:false,motion:true,memory:true,rate:1,volume:80,voice:'bm_puck_fable'};
  window.figgyDesktop={setDark:dark=>told.push(dark),async openPet(){},closePet(){},petState:state=>pet.push(state),petLevel(){},
    onPetVisible(show){orders={show};},onPetCommand(say){orders.say=say;}};
  window.fetch=async(url,options)=>{
    const body=options?.body?JSON.parse(options.body):undefined;
    calls.push([url,body]);
    switch(url){
      case '/api/bootstrap': return Response.json({voices:{blends:{}},turns:[],preferences,builtInJournal:true,...data});
      case '/api/preferences': return Response.json(Object.assign(preferences,body));
      case '/api/chat': return Response.json(chat());
      default: return new Response(null,{status:404});
    }
  };
  window.eval(script);
  await waitFor(()=>window.cube?.states.at(-1)?.phase==='idle');
  const $=selector=>window.document.querySelector(selector);
  const shown=()=>['send','stop','microphone'].filter(id=>!$('#'+id).hidden).join();
  return {window,$,calls,pet,told,shown,preferences,orders:()=>orders};
}
const turn=(reply,prompt='Hello')=>({id:'t1',status:'complete',request:{prompt},outputs:{reply},error:null});

test('one panel is open at a time, and Escape or its own button closes it',async t=>{
  const {window,$}=await open(t,{turns:[turn('Again?'),{...turn(''),error:'No model.'}]});
  const expanded=()=>[...window.document.querySelectorAll('[aria-expanded="true"]')].map(tab=>tab.dataset.opens).join();
  $('#open-chat').click();
  assert.equal($('#chat').open,true);
  assert.equal(expanded(),'chat');
  assert.deepEqual([...$('#messages').children].map(line=>line.textContent.trim()),['You: Hello','Figgy: Again?','You: Hello','Figgy: No model.']);
  $('#open-settings').click();
  assert.deepEqual([$('#chat').open,$('#settings').open,expanded()],[false,true,'settings']);
  $('#open-settings').click();
  assert.deepEqual([$('#settings').open,expanded()],[false,'']);
  submitText(window,'Figgy, open the chat');
  assert.equal($('#chat').open,true);
  window.document.dispatchEvent(new window.KeyboardEvent('keydown',{key:'Escape'}));
  assert.deepEqual([$('#chat').open,expanded()],[false,'']);
});

test('one button talks, sends or stops, whichever makes sense',async t=>{
  let answer;
  const {window,$,shown}=await open(t,{chat:()=>answer});
  const type=text=>{$('#message').value=text;$('#message').dispatchEvent(new window.Event('input'));};
  assert.equal(shown(),'microphone');
  type('Hel');
  assert.equal(shown(),'send');
  type(' ');
  assert.equal(shown(),'microphone');
  answer=turn('You again.');
  submitText(window,'Hello');
  assert.equal(shown(),'stop');
  await waitFor(()=>shown()==='microphone');
  assert.equal($('#caption').textContent.trim(),'You again.');
});

test('the examples and the ideas put you on your way, and the examples leave after the first message',async t=>{
  const {window,$}=await open(t,{builtInJournal:false});
  assert.equal($('#examples').hidden,false);
  assert.equal($('#open-journal').hidden,true);
  $('#help').click();
  const idea=[...window.document.querySelectorAll('.ideas button')].find(button=>button.textContent==='Where is my resume?');
  window.matchMedia=()=>({matches:false});
  idea.click();
  assert.equal($('#message').value,'Where is my resume?');
  assert.equal(window.document.activeElement,$('#message'));
  $('#message').value='';
  $('#examples button').click();
  assert.match($('#caption').textContent,/^Timer set for 10:00/);
  assert.equal($('#examples').hidden,true);
  $('#timer-cancel').click();
  assert.equal($('#examples').hidden,true);
});

test('a hat chosen by voice, in Settings or on the pet is the same hat',async t=>{
  const {window,$,told,pet,preferences,orders}=await open(t);
  assert.deepEqual(told,[true]); // The window's own buttons follow the theme.
  assert.equal(window.cube.worn.join(),'sprout');
  submitText(window,'Figgy, put on the top hat');
  await waitFor(()=>window.cube.worn.at(-1)==='top hat');
  assert.equal($('[name="hat"]:checked').value,'top hat');
  assert.equal($('#caption').textContent,'Hat set to top hat.');
  $('[name="hat"][value="beanie"]').click();
  await waitFor(()=>window.cube.worn.at(-1)==='beanie');
  orders().show(true);
  assert.equal(pet.at(-1).hat,'beanie');
  orders().say({type:'hat',text:'sprout'});
  await waitFor(()=>pet.at(-1).hat==='sprout');
  assert.equal(preferences.hat,'sprout');
});

test('a reminder shows its time, and its cross cancels it',async t=>{
  const {window,$}=await open(t);
  submitText(window,'Remind me to stretch in twenty minutes');
  assert.match($('#reminders').textContent,/^1\. stretch, \d+:\d\d [AP]M$/);
  $('#reminders button').click();
  assert.equal($('#reminders').hidden,true);
});
