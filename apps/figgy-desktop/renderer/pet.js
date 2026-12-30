// The pet's window. The main window does all the work: this one draws Figgy, shows what he says and passes on what you do.
import { createBubble } from './pet-bubble.js';
import { createCube } from './cube.js';

const $=selector=>document.querySelector(selector);
const app=window.figgyPet, root=document.documentElement, page=document.body;
const bubble=$('#bubble'), text=$('#text'), body=$('#body'), message=$('#message');
const talk=createBubble();
let state, cube, touching=false, press, leaving;

const mark=(name,on)=>page.classList.toggle(name,on);

let worn;
function dress() {
  if(!cube||!state) return;
  cube.update(state);
  if(state.hat!==worn) cube.wear(worn=state.hat);
}

function showBubble() {
  if(!state) return;
  const next=talk.next(state,performance.now()/1000,touching&&bubble.matches(':hover'));
  bubble.hidden=!next;
  if(!next) return;
  if(bubble.dataset.kind!==next.kind) bubble.dataset.kind=next.kind;
  $('#answers').hidden=next.kind!=='question';
  if(text.textContent===next.text) return;
  const following=next.text.startsWith(text.textContent);
  text.textContent=next.text;
  bubble.scrollTop=following?bubble.scrollHeight:0;
}

app.onState(next=>{
  state=next;
  dress();
  $('#talk').setAttribute('aria-pressed',String(Boolean(next.listening)));
  $('#stop').hidden=!next.busy;
  showBubble();
});
app.onLevel(level=>cube?.setLevel(level));
app.onMoved(({x,y})=>cube?.carry(x,y));
app.onPlace(({vertical,horizontal,controls,size})=>{
  root.style.setProperty('--size',size+'px');
  for(const name of ['above','below']) {mark('bubble-'+name,vertical===name);mark('controls-'+name,controls===name);}
  for(const name of ['left','middle','right']) mark('bubble-'+name,horizontal===name);
});
setInterval(showBubble,300);

// The window lets clicks through until the pointer is on something that takes them.
function touch(on) {
  if(touching===on) return;
  touching=on;
  app.touch(on);
  clearTimeout(leaving);
  if(on) mark('reaching',true);
  else leaving=setTimeout(()=>mark('reaching',false),450);
}
document.addEventListener('mousemove',event=>{
  const {left,top,width,height}=body.getBoundingClientRect();
  const x=(event.clientX-left-width/2)/width, y=(event.clientY-top-height/2)/height;
  cube?.lookAt(Math.max(-1,Math.min(1,x)),Math.max(-1,Math.min(1,y)),Math.hypot(x,y)<1.3);
  if(!press) touch(Boolean(event.target.closest?.('[data-touch]')));
});
document.addEventListener('mouseleave',()=>{
  cube?.lookAt(0,0,false);
  if(!press) touch(false);
});

// A short press is a click, and a press that moves carries him.
body.addEventListener('pointerdown',event=>{
  if(event.button!==0) return;
  press={x:event.screenX,y:event.screenY,carried:false};
  body.setPointerCapture(event.pointerId);
});
body.addEventListener('pointermove',event=>{
  if(!press||press.carried||Math.hypot(event.screenX-press.x,event.screenY-press.y)<5) return;
  press.carried=true;
  mark('held',true);
  cube?.update({held:true});
  app.drag(true);
});
body.addEventListener('lostpointercapture',()=>{
  const {carried}=press??{carried:true};
  press=undefined;
  if(carried) {
    app.drag(false);
    mark('held',false);
    cube?.update({held:false});
    return;
  }
  cube?.pat();
  app.command({type:state?.busy&&!state.listening?'stop':'talk'});
});
document.addEventListener('contextmenu',event=>{event.preventDefault();app.menu();});

function type(on) {
  mark('typing',on);
  $('#composer').hidden=!on;
  app.typing(on);
  if(on) requestAnimationFrame(()=>message.focus());
  else message.value='';
}
app.onType(()=>type(true));
app.onTyped(()=>type(false));
$('#type').addEventListener('click',()=>type(true));
$('#composer').addEventListener('submit',event=>{
  event.preventDefault();
  const said=message.value.trim();
  if(said) app.command({type:'say',text:said});
  type(false);
});
document.addEventListener('keydown',event=>{if(event.key==='Escape') type(false);});
$('#talk').addEventListener('click',()=>app.command({type:'talk'}));
$('#stop').addEventListener('click',()=>app.command({type:'stop'}));
$('#open').addEventListener('click',()=>app.command({type:'open'}));
for(const answer of document.querySelectorAll('[data-say]'))
  answer.addEventListener('click',()=>app.command({type:'say',text:answer.dataset.say}));

try {
  cube=await createCube($('#cube'));
  dress();
} catch(error) {
  console.error('Figgy 3D',error);
  state={...state,problem:'3D graphics are unavailable, so I am invisible. Right-click here to open Figgy.'};
  showBubble();
}
