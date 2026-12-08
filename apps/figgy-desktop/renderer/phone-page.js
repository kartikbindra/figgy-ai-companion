import {dialer} from './phone.js';
import {formatTime} from './timer.js';

const form=document.querySelector('#call-command');
const field=document.querySelector('#call-target');
const output=document.querySelector('#dialer');

form.addEventListener('submit',event=>{
  event.preventDefault();
  const target=field.value.trim().replace(/^(?:(?:hey )?figgy[, ]+)?call\s+/i,'');
  if (!target) return;
  output.replaceChildren();
  dialer(output,target);
});

const $=selector=>document.querySelector(selector);
const linkForm=$('#link-form');
const keyField=$('#link-key');
const controls=$('#link-controls');
const status=$('#link-status');
const stop=$('#link-stop');
const phaseLabels={idle:'Ready',listening:'Listening',thinking:'Thinking',speaking:'Speaking',
  reconnecting:'Reconnecting',offline:'Offline'};
let session, activity, timer;

function timerLabel(peer) {
  if(!peer.online) return 'Unavailable';
  if(!peer.timer) return 'None';
  const {kind,phase,remaining,paused}=peer.timer;
  const label=kind==='pomodoro'?(phase==='focus'?'Focus':'Break'):'Timer';
  return `${label} ${formatTime(remaining)}${paused?' · Paused':''}`;
}

async function linkRequest(path,current,body) {
  const headers={Authorization:`Bearer ${current.key}`};
  const options={headers,signal:AbortSignal.any([current.controller.signal,AbortSignal.timeout(2500)])};
  if(body){
    headers['Content-Type']='application/json';
    Object.assign(options,{method:'POST',body:JSON.stringify(body)});
  }
  const response=await fetch(`./api/phone/${path}`,options);
  if(!response.ok){
    const error=new Error((await response.json().catch(()=>null))?.detail||'Could not reach Figgy.');
    error.status=response.status;
    throw error;
  }
  return response.json();
}

function disconnect(message='Disconnected.') {
  session?.controller.abort();
  session=activity=undefined;
  clearTimeout(timer);
  stop.disabled=true;
  controls.hidden=true;
  linkForm.hidden=false;
  status.textContent=message;
}

async function poll(current) {
  try {
    const data=await linkRequest('status',current);
    if(session!==current) return;
    linkForm.hidden=true;
    controls.hidden=false;
    activity=data.activity;
    stop.disabled=!activity||current.stopping;
    $('#link-desktop').textContent=phaseLabels[data.desktop.phase];
    $('#link-device').textContent=phaseLabels[data.device.phase];
    $('#link-persona').textContent=data.persona;
    $('#link-desktop-timer').textContent=timerLabel(data.desktop);
    $('#link-device-timer').textContent=timerLabel(data.device);
    status.textContent=current.message||'';
  } catch(error) {
    if(session!==current) return;
    if(error.status===401||error.status===404){
      disconnect(error.status===401?'Pairing key was rejected.':'Handheld controls are off in Figgy Desktop.');
      return;
    }
    activity=undefined;
    stop.disabled=true;
    for(const label of controls.querySelectorAll('dd')) label.textContent='Unavailable';
    status.textContent='Connection lost. Reconnecting…';
  }
  timer=setTimeout(()=>void poll(current),1000);
}

linkForm.addEventListener('submit',event=>{
  event.preventDefault();
  const key=keyField.value.trim();
  if(!key) return;
  disconnect('Connecting…');
  keyField.value='';
  session={key,controller:new AbortController()};
  void poll(session);
});

stop.addEventListener('click',async()=>{
  const current=session;
  if(!activity||!current||current.stopping) return;
  current.stopping=stop.disabled=true;
  try {
    await linkRequest('stop',current,{activity});
    current.message='Stop requested.';
  } catch(error) {
    current.message=error.message;
  } finally {
    if(session===current) status.textContent=current.message;
    current.stopping=false;
  }
});
$('#link-disconnect').addEventListener('click',()=>disconnect());
window.addEventListener('pagehide',()=>disconnect());
