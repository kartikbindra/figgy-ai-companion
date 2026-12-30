import { allowSpoken, commandFromTool, grammarCommands, hasWakeWord, parseCommand, parseReminderFollowUp, parseTimerFollowUp } from './commands.js';
import { detectUtterance, encodeMicrophoneAudio } from './microphone.js';
import { splitSentences } from './sentences.js';
import { createReminders, createTimer, formatClock, formatTime } from './timer.js';
import { RATE, createQueue, readPieces } from './voice.js';
import { closeTurn, dropVoice, markTurn, replied, speechAsked, startTurn, startVoice, transcribed } from './timing.js';
import { drawIdeas } from './ideas.js';
import { createJournal } from './journal-panel.js';
import { createTools, jobStep, toolReply } from './tools.js';
import MarkdownIt from '/vendor/markdown-it.mjs';

const markdown=new MarkdownIt({html:false,breaks:true}).disable('image');
markdown.renderer.rules.link_open=()=>'<span>';
markdown.renderer.rules.link_close=()=>'</span>';

const $ = selector => document.querySelector(selector);
const elements = {
  home:$('.home'), figgy:$('#figgy'), phase:$('#phase strong'), caption:$('#caption'), reply:$('#reply-scroll'), notice:$('#notice'),
  message:$('#message'), send:$('#send'), stop:$('#stop'), microphone:$('#microphone'),
  chat:$('#chat'), messages:$('#messages'), journal:$('#journal'), commands:$('#commands'), settings:$('#settings'), tools:$('#tools'),
  timer:$('#timer'), timerControls:$('#timer-controls'), reminder:$('#reminder-status'),
};
// At most one panel is open, and it stands beside him, so you can keep talking and see what a setting does.
const dialogs=[elements.chat,elements.journal,elements.commands,elements.settings,elements.tools];
const tabs=[...document.querySelectorAll('[data-opens]')];
const mainButtons=[elements.send,elements.stop,elements.microphone]; // One is shown at a time.
const timer=createTimer();
const reminders=createReminders();
const runTool=createTools(elements.tools,{request,openDialog});
const openJournal=createJournal(elements.journal,{request,openDialog});
let builtInJournal=false;
const timerAnnouncements=[];
const timerChimeSeconds=.6;
let timerWake, reminderWake, timerAnnouncementWake;
const fields=[...elements.settings.querySelectorAll('[name]')];
const terminal=new Set(['complete','failed','stopped','interrupted']);
const defaults={hat:'sprout',theme:'system',micMode:'push to talk',motion:true,speaker:true,memory:true,volume:80,rate:1,voice:'bm_puck_fable'};
const darkScreen=window.matchMedia?.('(prefers-color-scheme: dark)');
let prefs={...defaults}, voices={}, turns=[], cube, worn, dark, levels, heard=0, looking;
let greeting=true; // Until something is said or set, the home screen offers a few things to try.
let ready=false, mic, busy=false, active, stopRequested=false, chatTask;
let question;
let audio, gain, playback, playPhase; // The microphone and the timer sounds
let voiceAudio, voiceGain, meter, samples, voiceQueue; // Figgy's voice, at its own rate
let micWorklet;
let lastReply, caption={text:'Hey, I’m Figgy.',kind:'note'}, notice='', settingQueue=Promise.resolve();
let displayedCaption=elements.caption.textContent;
let handheldTurn; // The last handheld chat reply, until the board says when it was first heard.
let activity, observedActivity, observedStop, linkEnabled, linkRequest, linkTimer, speedTimer, handheldTranscribing;

// In pet mode this window is hidden and the pet's window shows what happens here (pet.mjs).
const desktop=window.figgyDesktop;
let petVisible=false, petState='', cutShort=false, alert='';

const newActivity=()=>crypto.randomUUID().replaceAll('-','');

function conversationPhase() {
  return playPhase==='audio'?'speaking':busy||playPhase||handheldTranscribing?'thinking':
    mic?.stream&&!mic.transcribing?'listening':'idle';
}

async function request(path,body,signal) {
  const response=await fetch(path,body===undefined?{signal}:{
    method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body),signal,
  });
  if (!response.ok) {
    const error=await response.json().catch(()=>({}));
    throw new Error(error.error||error.detail||'The Figgy server could not complete this request.');
  }
  return response;
}

function fault(error) {
  notice=error instanceof Error?error.message:String(error);
  render();
}

function tellPet() {
  if(!petVisible) return;
  const phase=conversationPhase();
  const state={phase:ready?phase:'offline',status:elements.phase.textContent,caption:elements.caption.textContent,kind:caption.kind,
    asking:!$('#job-question').hidden&&!busy,problem:notice,alert,busy:busy||Boolean(playback)||Boolean(observedActivity),
    listening:Boolean(mic),...figure()};
  const text=JSON.stringify(state);
  if(text===petState) return;
  petState=text;
  desktop.petState(state);
}

function showPet(visible) {
  petVisible=visible;
  petState='';
  cube?.pause(visible);
  tellPet();
}

// How he looks right now, for the figure in this window and for the pet.
function figure() {
  return {hat:prefs.hat,motion:prefs.motion,muted:!prefs.speaker,working:Boolean(active?.steps),cutShort};
}

// He moves with a voice: his own while he speaks, yours while he listens.
function followVoice(on) {
  if(Boolean(levels)===on) return;
  const show=level=>{if(petVisible) desktop.petLevel(level);else cube?.setLevel(level);};
  clearInterval(levels);
  levels=on?setInterval(()=>show(playPhase==='audio'?audioLevel():mic?.stream?heard:0),33):undefined;
  if(!on) show(0);
}

function obeyPet({type,text}) {
  switch(type) {
    case 'talk': if(mic) closeMic();else startMic();return;
    case 'stop': closeMic();void stopAll().catch(fault);return;
    case 'speaker': void configure({speaker:!prefs.speaker}).catch(fault);return;
    case 'hat': void configure({hat:text}).catch(fault);return;
    case 'say':
      if(!ready) return;
      void unlockAudio().catch(fault);
      void handleInput(text).catch(fault);
  }
}

function setCaption(text,kind='note') {
  alert='';
  caption={text,kind};
}

function isNearEnd(scroller) {
  return scroller.scrollHeight-scroller.clientHeight-scroller.scrollTop<=24;
}

function renderCaption() {
  const {reply,caption:body}=elements;
  const {text,kind}=caption;
  elements.home.dataset.long=String(text.length>360);
  reply.hidden=!ready||Boolean(mic?.single);
  const sameKind=reply.dataset.kind===kind;
  reply.dataset.kind=kind;
  reply.setAttribute('aria-busy',String(busy));
  if(sameKind&&displayedCaption===text) return;
  const continuing=sameKind&&kind==='reply'&&text.startsWith(displayedCaption);
  const follow=continuing&&isNearEnd(reply);
  const previousTop=continuing?reply.scrollTop:0;
  body.className=kind==='reply'?'prose':'';
  if(kind==='reply') body.innerHTML=markdown.render(text);
  else body.textContent=text;
  displayedCaption=text;
  reply.scrollTop=follow?reply.scrollHeight:previousTop;
}

function render() {
  renderTheme();
  $('#voice-missing').hidden=voices[prefs.voice]?.available!==false;
  elements.notice.hidden=!notice;
  elements.notice.textContent=notice;
  const phase=conversationPhase();
  const status={
    speaking:'Speaking', thinking:handheldTranscribing?'Transcribing handheld audio…':playPhase==='loading'?'Preparing voice…':stopRequested?'Stopping…':caption.kind==='reply'?'Writing reply…':active?.steps?'Working on it…':'Thinking…',
    listening:'Listening', idle:mic?(mic.transcribing?'Transcribing…':'Opening microphone…'):ready?'Ready to talk':'Waking up…',
  }[phase];
  if(elements.phase.textContent!==status) elements.phase.textContent=status;
  // Once his words are on screen they say enough, and at rest his face does.
  const told=!ready?notice:phase==='speaking'||!mic&&(phase==='idle'||!handheldTranscribing&&(playPhase||caption.kind==='reply'));
  $('#phase').classList.toggle('sr-only',Boolean(told));
  renderCaption();
  elements.microphone.setAttribute('aria-pressed',String(Boolean(mic)));
  elements.microphone.querySelector('span').textContent=mic?(mic.single?'Cancel':'Turn off mic'):prefs.micMode==='hands free'?'Start listening':'Talk';
  elements.microphone.disabled=!ready;
  elements.send.disabled=!ready||busy||Boolean(observedActivity);
  elements.stop.disabled=!talking();
  renderButton();
  $('#examples').hidden=!ready||!greeting||Boolean(timer.snapshot())||reminders.snapshot().length>0;
  elements.home.dataset.hat=prefs.hat;
  followVoice(phase==='speaking'||phase==='listening');
  if(cube) {
    cube.update({phase:ready?phase:'offline',...figure()});
    if(worn!==prefs.hat) cube.wear(worn=prefs.hat);
  }
  for (const field of fields) {
    const value=prefs[field.name];
    if (field.type==='checkbox') field.checked=value;
    else if (field.type==='radio') field.checked=field.value===value;
    else if (document.activeElement!==field || field.type!=='range') field.value=value;
  }
  $('[data-for="volume"]').textContent=prefs.volume+'%';
  $('[data-for="rate"]').textContent=Number(prefs.rate).toFixed(2)+'×';
  tellPet();
}

const talking=()=>busy||Boolean(playback)||Boolean(observedActivity);

// One button does what makes sense now: stop him, send what you typed, or talk.
function renderButton() {
  const shown=talking()?elements.stop:elements.message.value.trim()?elements.send:elements.microphone;
  const focused=mainButtons.includes(document.activeElement);
  for(const button of mainButtons) button.hidden=button!==shown;
  if(focused&&!shown.disabled) shown.focus();
}

function renderTheme() {
  document.documentElement.dataset.theme=prefs.theme;
  const next=prefs.theme==='dark'||prefs.theme==='system'&&Boolean(darkScreen?.matches);
  if(next===dark) return;
  dark=next;
  desktop?.setDark?.(dark); // On Windows the buttons at the top right take the same colours.
}

function renderTabs() {
  for(const tab of tabs) tab.setAttribute('aria-expanded',String($('#'+tab.dataset.opens).open));
}

// The steps stay on screen until the next message, and so does a question he has not answered.
function renderJob(turn) {
  const steps=turn?.steps??[];
  $('#job-steps').replaceChildren(...steps.map(step=>{
    const item=document.createElement('li');
    item.textContent=jobStep(step);
    if(!step.ok) item.dataset.failed='';
    return item;
  }));
  $('#job-steps').hidden=!steps.length;
  $('#job-question').hidden=!turn?.asking||!terminal.has(turn.status);
}

function renderChat() {
  const follow=isNearEnd(elements.messages);
  const previousTop=elements.messages.scrollTop;
  const fragment=document.createDocumentFragment();
  function add(tag,className,speaker,text) {
    const element=Object.assign(document.createElement(tag),{className});
    const name=Object.assign(document.createElement('span'),{className:'sr-only',textContent:speaker});
    if(className==='him prose') element.innerHTML=markdown.render(text);
    else element.textContent=text;
    if(speaker) element.prepend(name);
    fragment.append(element);
  }
  for (const turn of turns.slice(-50)) {
    add('p','you','You: ',turn.request.prompt);
    if(turn.outputs.reply) add('div','him prose','Figgy: ',turn.outputs.reply);
    else if(turn.error) add('p','him failed','Figgy: ',turn.error);
    if(turn.status==='stopped') add('small','','','Stopped');
  }
  if (!fragment.childNodes.length) add('p','hint','','Nothing yet. What you and Figgy say to each other shows up here.');
  elements.messages.replaceChildren(fragment);
  elements.messages.scrollTop=follow?elements.messages.scrollHeight:previousTop;
}

function audioLevel() {
  if(!voiceQueue||!meter) return 0;
  meter.getByteTimeDomainData(samples);
  let energy=0;
  for(const value of samples) energy+=((value-128)/128)**2;
  return Math.min(1,Math.sqrt(energy/samples.length)*5);
}

async function unlockAudio() {
  if(!audio) {
    audio=new AudioContext();
    gain=audio.createGain();
    gain.connect(audio.destination);
    gain.gain.value=prefs.volume/100;
    voiceAudio=new AudioContext({sampleRate:RATE});
    voiceGain=voiceAudio.createGain();
    voiceGain.connect(voiceAudio.destination);
    voiceGain.gain.value=prefs.volume/100;
    meter=voiceAudio.createAnalyser();
    meter.fftSize=256;
    samples=new Uint8Array(meter.fftSize);
    meter.connect(voiceGain);
  }
  for(const context of [audio,voiceAudio]) if(context.state==='suspended') await context.resume();
}

function setVolume(percent) {
  for(const [context,output] of [[audio,gain],[voiceAudio,voiceGain]]) output?.gain.setTargetAtTime(percent/100,context.currentTime,.015);
}

function stopPlayback() {
  if(playback) activity=undefined;
  playback?.abort();
  voiceQueue?.stop();
  voiceQueue=undefined;
  playback=undefined;
  playPhase=undefined;
}

function clearTimerAnnouncements() {
  clearTimeout(timerAnnouncementWake);
  timerAnnouncementWake=undefined;
  timerAnnouncements.length=0;
}

function speakTimerAnnouncement() {
  if(timerAnnouncementWake!==undefined||busy||playback||!prefs.speaker) return;
  const message=timerAnnouncements.shift();
  if(message) void speak(message);
}

async function speak(text,handheld=false,replyId=newActivity()) {
  if(!prefs.speaker||!text.trim()) {
    if(activity===replyId) activity=undefined;
    render();
    return;
  }
  const speech=openSpeech(handheld,replyId);
  speech.add(text);
  speech.end();
  return speech.finished;
}

// Speaks sentences in order while later ones are still being written. Call end() after the last one.
function openSpeech(handheld,replyId) {
  stopPlayback();
  activity=replyId;
  const controller=new AbortController();
  cutShort=false;
  playback=controller;
  playPhase='loading';
  render();
  const sentences=[];
  let ended=false, wake=()=>{};
  controller.signal.addEventListener('abort',()=>wake());
  const next=async()=>{
    while(!sentences.length&&!ended&&!controller.signal.aborted) await new Promise(resolve=>{wake=resolve;});
    return controller.signal.aborted?undefined:sentences.shift();
  };
  return {
    add(text){sentences.push(...splitSentences(text));wake();},
    end(){ended=true;wake();},
    finished:play(controller,next,()=>ended&&!sentences.length,handheld,replyId),
  };
}

async function play(controller,next,isLast,handheld,replyId) {
  try {
    if(handheld) {
      await syncLink();
      let open=false;
      for(let sentence;(sentence=await next())!==undefined;) {
        open=!isLast();
        await request('/api/speech',{text:sentence,persona:prefs.voice,rate:prefs.rate,device_activity:replyId,more:open},
          controller.signal);
        markTurn('delivered');
      }
      if(open&&!controller.signal.aborted) await request('/api/link/spoken/'+replyId,{},controller.signal);
      return;
    }
    await unlockAudio();
    if(controller.signal.aborted) return;
    const queue=voiceQueue=createQueue(voiceAudio,meter,ago=>{
      playPhase='audio';
      render();
      markTurn('firstAudio',ago);
    });
    let heard; // When the sentence before this one has been heard. Only one sentence is made ahead.
    for(let sentence;(sentence=await next())!==undefined;) {
      const response=await request('/api/speech',{text:sentence,persona:prefs.voice,rate:prefs.rate,pieces:true},controller.signal);
      queue.nextSentence();
      for await(const piece of readPieces(response.body)) queue.add(piece);
      const done=queue.finished();
      await heard;
      heard=done;
    }
    await heard;
  } catch(error) {
    if(!controller.signal.aborted) fault(error);
  } finally {
    if(playback===controller){
      voiceQueue?.stop(); // After an error, sound that is still waiting to play would otherwise go on.
      playback=voiceQueue=undefined;playPhase=undefined;activity=undefined;render();
      speakTimerAnnouncement();
    }
  }
}

function configure(patch) {
  const update=settingQueue.then(async ()=>{
    const previousMode=prefs.micMode;
    prefs=await (await request('/api/preferences',patch)).json();
    if(!prefs.speaker) {clearTimerAnnouncements();stopPlayback();}
    setVolume(prefs.volume);
    if(mic&&previousMode!==prefs.micMode){
      closeMic();
      startMic();
    }
    render();
  });
  settingQueue=update.catch(()=>{});
  return update;
}

async function stopAll(fromLink=false) {
  cutShort=Boolean(playback);
  question=undefined;
  const stopped=activity||observedActivity;
  clearTimerAnnouncements();
  stopPlayback();
  activity=undefined;
  observedActivity=undefined;
  if(busy) {
    stopRequested=true;
  }
  render();
  const cancellation=busy&&active&&!terminal.has(active.status) ? request('/api/chat/'+active.id+'/stop',{}) : null;
  const deviceStop=linkEnabled&&stopped&&!fromLink ? request('/api/link/stop/'+stopped,{}) : null;
  await Promise.all([cancellation,deviceStop]);
}

async function chat(text,handheld=false,tools=false) {
  if(!text||busy||observedActivity) return;
  stopPlayback();
  const replyId=newActivity();
  activity=replyId;
  stopRequested=false;
  busy=true;
  setCaption(text,'prompt');
  notice='';
  renderJob();
  render();
  // Timing is only a record, so a failure to save it stays quiet.
  const turn=startTurn((id,timings)=>void request('/api/chat/'+id+'/timings',timings).catch(()=>{}));
  let requested, speech, spoken=0;
  // The server adds whole sentences to a reply, and never before a tool request, so each can be spoken as it arrives.
  const speakNew=()=>{
    const reply=active.outputs.reply;
    if(stopRequested||!prefs.speaker||active.tool||!reply.slice(spoken).trim()) return;
    if(!speech) {
      speechAsked(turn);
      speech=openSpeech(handheld,replyId);
    }
    speech.add(reply.slice(spoken));
    spoken=reply.length;
  };
  try {
    await settingQueue;
    active=await (await request('/api/chat',{text,tools})).json();
    turns.push(active);
    if(stopRequested) await request('/api/chat/'+active.id+'/stop',{});
    renderChat();
    if(!terminal.has(active.status)) speakNew();
    while(!terminal.has(active.status)) {
      await new Promise(resolve=>setTimeout(resolve,160));
      const snapshot=await (await request('/api/chat/'+active.id)).json();
      const changed=snapshot.outputs.reply!==active.outputs.reply||snapshot.status!==active.status||snapshot.error!==active.error
        ||snapshot.steps?.length!==active.steps?.length;
      active=snapshot;
      turns[turns.length-1]=active;
      if(!changed) continue;
      renderJob(active);
      if(active.outputs.reply) setCaption(active.outputs.reply,'reply');
      if(!terminal.has(active.status)) speakNew();
      renderChat();
      render();
    }
    if(active.status==='complete'){
      lastReply=active.outputs.reply;
      setCaption(lastReply,'reply');
    }
    if(active.error) fault(active.error);
    if(active.status==='complete'&&!stopRequested) requested=active.tool;
    if(active.status==='complete') speakNew();
    speech?.end();
    if(handheld) handheldTurn={activity:replyId,id:active.id};
    replied(turn,active.id);
    active=undefined;
    busy=false;
    if(speech) void speech.finished.then(()=>closeTurn(turn));
    else {closeTurn(turn);activity=undefined;}
    render();
  } catch(error) {
    speech?.end();
    active=undefined;
    busy=false;
    activity=undefined;
    fault(error);
  } finally {
    speakTimerAnnouncement();
  }
  return requested;
}

async function receiveHandheld(recording) {
  handheldTranscribing=true;
  render();
  const voice=startVoice({handheld:true});
  try {
    const response=await request('/api/microphone',{audio:recording,commands:grammarCommands()});
    const {text}=await response.json();
    if(text?.trim()) {
      transcribed(voice);
      void handleInput(text.trim(),{spoken:true,handheld:true,pushToTalk:true}).catch(fault);
      dropVoice();
    } else fault('Figgy couldn’t hear clear speech from the handheld.');
  } catch(error) {
    fault(error);
  } finally {
    handheldTranscribing=false;
    render();
  }
}

function showHandheld(text,online) {
  const status=$('#handheld-status');
  if(status.textContent!==text) status.textContent=status.title=text;
  status.dataset.online=String(online);
}

async function syncLink(poll=false) {
  if(linkRequest) {
    if(poll) return;
    await linkRequest;
    return syncLink();
  }
  const current=timer.snapshot();
  const summary=current?{kind:current.kind,phase:current.phase,paused:current.deadline===null,
    remaining:current.remaining}:null;
  linkRequest=(async()=>{
    const response=await request('/api/link/sync',{phase:conversationPhase(),timer:summary,activity:activity??null,
      ready_for_recording:ready&&!busy&&!playback&&!mic&&!handheldTranscribing},AbortSignal.timeout(2000));
    const update=await response.json();
    showHandheld(update.device_online?'Handheld connected':'Handheld offline',update.device_online);
    const heard=update.first_sound;
    if(heard&&heard.activity===handheldTurn?.activity) {
      const {id}=handheldTurn;
      handheldTurn=undefined;
      void request('/api/chat/'+id+'/timings',{first_audio_seconds:heard.ms/1000}).catch(()=>{});
    }
    const changed=observedActivity!==update.device_activity;
    observedActivity=update.device_activity;
    if(update.stop&&update.stop===activity&&update.stop!==observedStop) {
      observedStop=update.stop;
      void stopAll(true).catch(fault);
    } else if(changed) render();
    if(update.recording&&!busy&&!playback&&!mic&&!handheldTranscribing) void receiveHandheld(update.recording);
  })();
  try {
    await linkRequest;
  } catch(error) {
    if(!poll) throw error;
    showHandheld('Handheld reconnecting',false);
    if(observedActivity){observedActivity=undefined;render();}
  } finally {
    linkRequest=undefined;
  }
}

async function checkSpeed() {
  let slow=null;
  try { slow=(await (await request('/api/speed')).json()).slow; } catch { /* The next check can still tell. */ }
  const status=$('#speed-status');
  status.hidden=!slow;
  if(status.textContent!==(slow||'')) status.textContent=slow||'';
}

function openDialog(dialog) {
  if(petVisible) desktop.closePet(); // A panel needs the window.
  closeDialogs(dialog);
  if(!dialog.open) {
    const writing=document.activeElement===elements.message;
    dialog.show();
    if(writing) elements.message.focus(); // It may open while you type.
  }
  renderTabs();
}

function closeDialogs(except) {
  for(const dialog of dialogs) if(dialog!==except&&dialog.open) dialog.close();
}

function openChat() {
  openDialog(elements.chat);
  elements.messages.scrollTop=elements.messages.scrollHeight;
}

// What a timer or reminder last said. It shows on screen only when one goes off, because his bubble says the rest.
function tell(element,text,ringing=false) {
  element.textContent=text;
  element.className=ringing?'ring':'sr-only';
}

function quietRings() {
  for(const element of [elements.timer,elements.reminder]) if(element.className==='ring') tell(element,'');
}

function ringTimer(finished=false) {
  if (!audio||audio.state!=='running'||!prefs.speaker) return;
  const tone=audio.createOscillator();
  const envelope=audio.createGain();
  const start=audio.currentTime;
  if(finished) {
    for(const [index,pitch] of [523.25,783.99,1046.5].entries()) {
      const note=start+index*.19;
      tone.frequency.setValueAtTime(pitch,note);
      envelope.gain.setValueAtTime(.001,note);
      envelope.gain.linearRampToValueAtTime(.24,note+.016);
      envelope.gain.exponentialRampToValueAtTime(.001,note+.185);
    }
  } else {
    tone.frequency.setValueAtTime(660,start);
    tone.frequency.setValueAtTime(880,start+.18);
    envelope.gain.setValueAtTime(.15,start);
    envelope.gain.exponentialRampToValueAtTime(.001,start+.45);
  }
  tone.connect(envelope).connect(gain);
  tone.onended=()=>{tone.disconnect();envelope.disconnect();};
  tone.start(start);
  tone.stop(start+(finished?timerChimeSeconds:.45));
}

function renderTimer() {
  clearTimeout(timerWake);
  const finished=timer.advance();
  if (finished) {
    const quiet=!busy&&!playback&&!mic?.single; // Then his bubble can say it.
    tell(elements.timer,finished,!quiet);
    if(quiet) {setCaption(finished);render();}
    if(prefs.speaker) {
      ringTimer(true);
      timerAnnouncements.push(finished);
      clearTimeout(timerAnnouncementWake);
      timerAnnouncementWake=setTimeout(()=>{
        timerAnnouncementWake=undefined;
        speakTimerAnnouncement();
      },timerChimeSeconds*1000);
    }
  }
  const current=timer.snapshot();
  elements.timerControls.hidden=!current;
  if (!current) return;
  const paused=current.deadline===null;
  const label=current.kind==='pomodoro'?(current.phase==='focus'?'Focus':'Break'):'Timer';
  $('#timer-clock').textContent=`${label} ${formatTime(current.remaining)}${paused?' · Paused':''}`;
  $('#timer-toggle').textContent=paused?'Resume':'Pause';
  if (!paused) timerWake=setTimeout(renderTimer,250);
}

function applyTimer(action,seconds) {
  renderTimer();
  const message=timer.apply(action,seconds);
  tell(elements.timer,message);
  setCaption(message);
  renderTimer();
  render();
  return message;
}

function renderReminders() {
  clearTimeout(reminderWake);
  const list=$('#reminders');
  const items=reminders.snapshot();
  list.replaceChildren(...items.map(({id,message,repeat,deadline})=>{
    const item=document.createElement('li');
    const text=document.createElement('span');
    const cancel=document.createElement('button');
    text.textContent=text.title=`${id}. ${message}, ${formatClock(deadline)}${repeat?', repeats':''}`;
    cancel.type='button';
    cancel.className='cross';
    cancel.title='Cancel reminder';
    cancel.setAttribute('aria-label',`Cancel reminder ${id}, ${message}`);
    cancel.addEventListener('click',()=>{applyReminder({action:'cancel',id});render();});
    item.append(text,cancel);
    return item;
  }));
  list.hidden=!items.length;
  if(items.length) reminderWake=setTimeout(checkReminders,Math.max(0,Math.min(...items.map(item=>item.deadline))-Date.now()));
}

function checkReminders() {
  const due=reminders.advance();
  if(due.length) {
    alert=`Reminder: ${due.join(', ')}`;
    tell(elements.reminder,alert,true);
    tellPet();
    ringTimer();
  }
  renderReminders();
}

function applyReminder(command) {
  checkReminders();
  const result=reminders.apply(command);
  tell(elements.reminder,result);
  renderReminders();
  return result;
}

async function newChat() {
  await stopAll();
  if(chatTask) await chatTask;
  await request('/api/conversation',{});
  turns=[];
  renderJob();
  lastReply=undefined;
  notice='';
  greeting=true;
  setCaption('What’s on your mind?');
  renderChat();
  render();
}

const patchLabels={hat:'Hat',micMode:'Microphone',theme:'Theme',speaker:'Spoken replies',memory:'Memory',motion:'Movement',
  volume:'Volume',rate:'Speaking speed',voice:'Voice'};
function confirmPatch(patch) {
  const [key,value]=Object.entries(patch)[0];
  const detail=key==='volume' ? value+' percent' :
    key==='rate' ? Math.round(value*100)+' percent' : key==='voice' ? voices[value]?.name??value : value;
  setCaption(typeof value==='boolean' ? `${patchLabels[key]} ${value?'on':'off'}.` : `${patchLabels[key]} set to ${detail}.`);
  if(key==='hat') cube?.pat();
  render();
}

async function act(command,spoken,report) {
  notice='';
  switch(command.type) {
    case 'stop': await stopAll();return;
    case 'micOff': closeMic();setCaption('Microphone off.');render();return;
    case 'settings': openDialog(elements.settings);return;
    case 'chat': openChat();return;
    case 'journalOpen': await openJournal();return;
    case 'pet': await desktop?.openPet?.();return;
    case 'window': if(petVisible) desktop.closePet();return;
    case 'close': closeDialogs();return;
    case 'help':
      openDialog(elements.commands);
      if(spoken&&!busy) void speak('Try saying, Figgy, set a timer for five minutes, start a Pomodoro, or search the web. Start each voice command with Figgy.');
      return;
    case 'repeat': if(lastReply&&!busy) void speak(lastReply);return;
    case 'newChat': await newChat();return;
    case 'reset': await configure(defaults);setCaption('Settings are back to normal.');render();return;
    case 'timer': report(applyTimer(command.action,command.seconds));return;
    case 'reminder': report(applyReminder(command));return;
    case 'timerDuration':
      question={kind:'timer',expires:Date.now()+90_000};
      report('How long should I set the timer for?');
      return;
    case 'reminderTime':
      question={kind:'reminder',message:command.message,expires:Date.now()+90_000};
      report('When should I remind you to '+command.message+'?');
      return;
    case 'invalidTimer': throw new Error('Set a timer from 1 second to 24 hours.');
    case 'invalidReminder': throw new Error('Use a reminder ID, or a time within the next 24 hours.');
    case 'journalWakeWord': setCaption(`Start journal ${builtInJournal?'':'or Mindset Vault '}voice commands with Figgy.`);render();return;
    case 'journal': await runTool(builtInJournal?{...command,kind:'progress'}:command,report);return; // The built-in one has no vault.
    case 'journalStatus':
    case 'search':
    case 'music':
    case 'musicControl':
    case 'screen':
    case 'call': await runTool(command,report);return;
    case 'invalidNumber': throw new Error('Use a volume from 0 to 100 percent or a speaking pace from 75 to 250 percent.');
    case 'quieter':
    case 'louder':
      command={type:'apply',patch:{volume:Math.min(100,Math.max(0,prefs.volume+(command.type==='louder'?10:-10)))}};
      break;
  }
  if(command.type==='apply'){
    await configure(command.patch);
    confirmPatch(command.patch);
    if(spoken&&!busy&&!playback&&prefs.speaker&&command.patch.speaker!==false) void speak(caption.text);
    if(command.patch.speaker!==false) return caption.text;
  }
}

async function handleInput(text,{spoken=false,duringPlayback=false,handheld=false,pushToTalk=false}={}) {
  const lastTurn=turns.at(-1);
  let command=parseCommand(text,{recognized:spoken,pushToTalk,previous:lastTurn?.status==='complete'?lastTurn:undefined});
  if(spoken&&(duringPlayback||playPhase==='audio')){
    const canInterrupt=command?.type==='stop'||command?.type==='micOff'||command?.patch?.speaker===false;
    if(!canInterrupt) return;
  }
  if(command?.type==='journalOpen'&&!builtInJournal) command=null; // That journal has an app of its own.
  greeting=false;
  quietRings();
  const addressed=!spoken||pushToTalk||hasWakeWord(text);
  if(!command&&addressed&&question&&Date.now()<question.expires)
    command=question.kind==='timer'?parseTimerFollowUp(text):parseReminderFollowUp(text,question.message);
  if(addressed||command) question=undefined;
  async function run(command) {
    const report=(message,withStyle=true)=>{
      const reply=withStyle?toolReply(command,message):message;
      lastReply=reply;
      setCaption(reply);
      render();
      if(spoken&&!busy&&!playback&&prefs.speaker) void speak(reply,handheld);
    };
    const result=await act(command,spoken&&!handheld,report);
    if(handheld&&result) void speak(result,true);
  }
  if(command) {await run(command);return;}
  if(!busy){
    const message=text.replace(/^(?:hey )?(?:figgy|figgie|figi)[, ]+\s*/i,'').trim();
    chatTask=chat(message,handheld,addressed);
    const requested=await chatTask;
    if(!requested) return;
    command=commandFromTool(requested,message);
    if(command&&spoken&&!hasWakeWord(text)) command=allowSpoken(command);
    if(command) await run(command);
    else {
      const unclear='I could not tell exactly what to do. Say it again with the details.';
      setCaption(unclear);
      render();
      if(spoken&&prefs.speaker) void speak(unclear,handheld);
    }
  }
}

function stopCapture(session) {
  clearTimeout(session.idleTimer);
  session.input?.disconnect();
  if(session.worklet){
    session.worklet.disconnect();
    session.worklet.port.close();
  }
  session.stream?.getTracks().forEach(track=>track.stop());
  session.input=undefined;
  session.worklet=undefined;
  session.stream=undefined;
  heard=0;
}

function closeMic() {
  if(mic){
    mic.controller.abort();
    stopCapture(mic);
  }
  mic=undefined;
  render();
}

function startMic() {
  if(!ready||mic) return;
  const session={controller:new AbortController(),single:prefs.micMode==='push to talk',peak:0};
  mic=session;
  notice='';
  render();
  void openMic(session);
}

const MAC=/^Mac/.test(navigator.platform);
const SOUND=MAC?'System Settings → Sound':'Windows Sound settings';
function microphoneError(error) {
  switch(error.name) {
    case 'NotAllowedError': return MAC?'Microphone access is blocked. In System Settings → Privacy & Security → Microphone, allow Terminal, then start Figgy again.'
      :'Microphone access is blocked. In Windows Settings → Privacy & security → Microphone, allow desktop apps to use it.';
    case 'NotFoundError': return `No microphone was found. Connect one or select an input in ${SOUND}.`;
    case 'NotReadableError': return `${MAC?'Your Mac':'Windows'} couldn’t open the microphone. Check that it’s enabled and available in ${SOUND}.`;
    default: return error;
  }
}

async function openMic(session) {
  try {
    await unlockAudio();
    if(mic!==session) return;
    const stream=await navigator.mediaDevices.getUserMedia({
      audio:{channelCount:1,echoCancellation:true,noiseSuppression:true,autoGainControl:true},
    });
    if(mic!==session){
      stream.getTracks().forEach(track=>track.stop());
      return;
    }
    session.stream=stream;
    const fail=message=>{
      if(mic!==session) return;
      closeMic();
      fault(message);
    };
    stream.getAudioTracks()[0].addEventListener('ended',()=>fail('The microphone disconnected. Start it again to reconnect.'));
    micWorklet??=audio.audioWorklet.addModule('./mic-worklet.js').catch(error=>{
      micWorklet=undefined;
      throw error;
    });
    await micWorklet;
    if(mic!==session) return;
    session.input=audio.createMediaStreamSource(stream);
    session.worklet=new AudioWorkletNode(audio,'figgy-microphone');
    session.worklet.addEventListener('processorerror',()=>fail('The microphone stopped processing audio. Start it again to reconnect.'));
    const analyze=detectUtterance();
    session.worklet.port.onmessage=({data})=>{
      if(mic!==session) return;
      const {rms,speaking,recording}=analyze(data);
      heard=Math.min(1,rms*12);
      session.peak=Math.max(session.peak,rms);
      session.speaking=speaking;
      if(speaking) session.duringPlayback ||= playPhase==='audio';
      if(recording){
        if(!session.transcribing) void transcribe(session,recording,session.duringPlayback);
      }
      if(!speaking) session.duringPlayback=false;
    };
    session.input.connect(session.worklet).connect(audio.destination);
    if(session.single){
      function checkSilence() {
        if(session.speaking||session.transcribing) {
          session.idleTimer=setTimeout(checkSilence,500);
          return;
        }
        fail(session.peak<.0015
          ? `No audio reached Figgy. Check the input device and input volume in ${SOUND}.`
          : 'Figgy didn’t hear clear speech. Tap the microphone and try again.');
      }
      session.idleTimer=setTimeout(checkSilence,12000);
    }
    render();
  } catch(error) {
    if(mic===session){
      closeMic();
      fault(microphoneError(error));
    }
  }
}

async function transcribe(session,recording,duringPlayback) {
  session.transcribing=true;
  render();
  let accepted=false;
  const voice=startVoice();
  try {
    const pcm=await encodeMicrophoneAudio(recording,audio.sampleRate);
    if(mic!==session) return;
    const response=await request('/api/microphone',{audio:pcm,commands:grammarCommands()},session.controller.signal);
    const {text}=await response.json();
    if(mic!==session) return;
    if(text?.trim()) {
      accepted=true;
      if(session.single) stopCapture(session);
      const input=text.trim();
      const options={spoken:true,duringPlayback,pushToTalk:session.single};
      transcribed(voice);
      // handleInput calls chat() before it first waits, so the timing is claimed or dropped here.
      const handled=handleInput(input,options);
      dropVoice();
      if(parseCommand(input,{recognized:true})?.patch?.micMode) await handled;
      else void handled.catch(fault);
    } else if(session.single) {
      fault('Still listening. Speak a little closer to the microphone, then pause.');
    }
  } catch(error) {
    if(mic===session){
      if(session.single) closeMic();
      fault(error);
    }
  } finally {
    if(mic===session){
      session.transcribing=false;
      if(session.single&&accepted) closeMic();
      else render();
    }
  }
}

for(const dialog of dialogs) {
  dialog.querySelector('[data-close]').addEventListener('click',()=>dialog.close());
  dialog.addEventListener('close',renderTabs);
}
for(const tab of tabs) tab.addEventListener('click',()=>{
  const dialog=$('#'+tab.dataset.opens);
  if(dialog.open) dialog.close();
  else if(dialog===elements.chat) openChat();
  else if(dialog===elements.journal) void openJournal().catch(fault);
  else openDialog(dialog);
});
$('#home').addEventListener('click',()=>closeDialogs());
darkScreen?.addEventListener('change',renderTheme);
if(desktop?.openPet) {
  $('#open-pet').hidden=false;
  $('#open-pet').addEventListener('click',()=>{
    void unlockAudio().catch(fault);
    void desktop.openPet().catch(fault);
  });
  desktop.onPetVisible(showPet);
  desktop.onPetCommand(obeyPet);
}
$('#new-chat').addEventListener('click',()=>newChat().catch(fault));
$('#reset').addEventListener('click',()=>act({type:'reset'}).catch(fault));
elements.microphone.addEventListener('click',()=>{
  if(mic) closeMic();
  else startMic();
});
// He is a button too, as he is in pet mode.
elements.figgy.addEventListener('click',()=>{
  cube?.pat();
  (talking()?elements.stop:elements.microphone).click();
});
document.addEventListener('pointermove',({clientX,clientY})=>{
  if(!cube||petVisible) return;
  const {left,top,width,height}=elements.figgy.getBoundingClientRect();
  const limit=value=>Math.max(-1,Math.min(1,value));
  cube.lookAt(limit((clientX-left)/width-.5),limit((clientY-top)/height-.6),true);
  clearTimeout(looking);
  looking=setTimeout(()=>cube.lookAt(0,0,false),2500); // He gets bored.
});
elements.message.addEventListener('input',renderButton);
for(const example of $('#examples').children) example.addEventListener('click',()=>{
  void unlockAudio().catch(fault);
  void handleInput(example.textContent).catch(fault);
});
elements.stop.addEventListener('click',()=>stopAll().catch(fault));
for(const answer of ['yes','no']) $('#job-'+answer).addEventListener('click',()=>{
  void unlockAudio().catch(fault);
  void handleInput(answer).catch(fault);
});
$('#timer-toggle').addEventListener('click',()=>applyTimer(timer.snapshot()?.deadline===null?'resume':'pause'));
$('#timer-cancel').addEventListener('click',()=>applyTimer('cancel'));
document.addEventListener('visibilitychange',renderTimer);
document.addEventListener('visibilitychange',checkReminders);
document.addEventListener('keydown',event=>{
  if(event.key!=='Escape') return;
  if(dialogs.some(dialog=>dialog.open)) closeDialogs();
  else void stopAll().catch(fault);
});
$('#composer').addEventListener('submit',event=>{
  event.preventDefault();
  const text=elements.message.value.trim();
  if(!text||!ready) return;
  elements.message.value='';
  renderButton();
  elements.message.focus();
  void unlockAudio().catch(fault);
  void handleInput(text).catch(fault);
});
for(const field of fields){
  field.addEventListener('change',()=>{
    const value=field.type==='checkbox'?field.checked:field.type==='range'?Number(field.value):field.value;
    void act({type:'apply',patch:{[field.name]:value}},false).catch(fault);
  });
  if(field.type==='range') field.addEventListener('input',()=>{
    const value=Number(field.value);
    if(field.name==='volume') setVolume(value);
    $('[data-for="'+field.name+'"]').textContent=field.name==='volume'?value+'%':value.toFixed(2)+'×';
  });
}
window.addEventListener('pagehide',()=>{followVoice(false);clearInterval(linkTimer);clearInterval(speedTimer);clearTimerAnnouncements();closeMic();stopPlayback();});

async function boot() {
  const data=await (await request('/api/bootstrap')).json();
  prefs=data.preferences;
  voices=data.voices.blends||{};
  turns=data.turns;
  const previous=[...turns].reverse().find(turn=>turn.status==='complete'&&turn.outputs.reply);
  if(previous) lastReply=previous.outputs.reply; // For “say that again”. The chat panel has the rest.
  ready=true;
  builtInJournal=data.builtInJournal;
  $('#open-journal').hidden=!builtInJournal;
  drawIdeas($('.ideas'),builtInJournal,line=>{
    if(matchMedia('(max-width:760px)').matches) closeDialogs(); // There it covers him.
    elements.message.value=line;
    renderButton();
    elements.message.focus();
  });
  linkEnabled=data.handheldLink;
  if(linkEnabled){
    $('#handheld-status').hidden=false;
    void syncLink(true);
    linkTimer=setInterval(()=>void syncLink(true),400);
  }
  void checkSpeed();
  speedTimer=setInterval(checkSpeed,10000);
  renderChat();
  render();
}

// Also when the server did not answer, so there is a face next to the bad news.
async function showFigure() {
  try {
    const {createCube}=await import('./cube.js');
    cube=await createCube(elements.figgy);
    cube.pause(petVisible);
    render();
  } catch(error) {
    console.error('Figgy 3D',error);
    $('#flat').toggleAttribute('hidden',false);
    if(ready) fault('3D graphics are unavailable in this window. Voice and chat are ready.');
  }
}
void boot().catch(fault).then(showFigure);
