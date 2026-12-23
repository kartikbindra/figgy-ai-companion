import {dialer} from './phone.js';

const PLAYBACK_LABELS = {play:'Play',pause:'Pause',next:'Next track',previous:'Previous track'};
const PLAYBACK_STATUS = {play:'Spotify playback requested.',pause:'Spotify pause requested.',
  next:'Spotify skip requested.',previous:'Spotify previous track requested.'};

const TOOL_REPLIES = {
  dark_comedian:{
    timer:'The clock has one job.',reminder:'One less thing to entrust to human memory.',
    search:'Time for receipts.',journal:'Even the rough drafts count.',
    music:'Silence had a good run.',screen:'Let’s see what the pixels have to say.',call:'Your cue.',
  },
  existentialist:{
    timer:'Give this bit of time a purpose.',reminder:'A small commitment to your future self.',
    search:'Let’s see what we can actually know.',journal:'Making a record can help us notice what matters.',
    music:'Sometimes a song fits where words don’t.',screen:'Let’s start with what we can see.',call:'The next step is yours.',
  },
  first_principles:{
    timer:'One task for this block.',reminder:'That takes one detail out of working memory.',
    search:'Check what each source actually supports.',journal:'A record gives you something concrete to revisit.',
    music:'Use the player controls to adjust playback.',screen:'Start with what is visible.',call:'Check the number before dialing.',
  },
  ted_mosby:{
    timer:'A little time just for this.',reminder:'A small favor for your future self.',
    search:'Let’s follow the clues.',journal:'The small details are worth keeping.',
    music:'This could use a soundtrack.',screen:'Let’s take a look together.',call:'Take it at your own pace.',
  },
  homelander:{
    timer:'Make the time count.',reminder:'Keep it on your radar.',
    search:'Let’s get to the facts.',journal:'The details matter.',
    music:'Set the tone.',screen:'Show me what we’re working with.',call:'You decide when to dial.',
  },
};

export function toolReply(persona, {type,action}, message) {
  if ((type==='timer'||type==='reminder')&&action!=='start'&&action!=='pomodoro') return message;
  const tool=({musicControl:'music',journalStatus:'journal'})[type]??type;
  const line=TOOL_REPLIES[persona]?.[tool];
  return line ? message+' '+line : message;
}

export function spotifySearchUrl(query) {
  return query ? 'https://open.spotify.com/search/'+encodeURIComponent(query) : 'https://open.spotify.com/';
}

async function captureFrame(signal) {
  const stream=await navigator.mediaDevices.getDisplayMedia({video:true,audio:false});
  const video=document.createElement('video');
  let stopped=false;
  const stop=()=>{
    if (stopped) return;
    stopped=true;
    stream.getTracks().forEach(track=>track.stop());
    video.srcObject=null;
  };
  signal.addEventListener('abort',stop,{once:true});
  try {
    signal.throwIfAborted();
    video.muted=true;
    video.srcObject=stream;
    await video.play();
    signal.throwIfAborted();
    if (!video.videoWidth||!video.videoHeight) throw new Error('The display did not provide a frame.');
    const scale=Math.min(1,1440/Math.max(video.videoWidth,video.videoHeight));
    const canvas=document.createElement('canvas');
    for (const size of [scale,scale*.7]) {
      canvas.width=Math.max(1,Math.round(video.videoWidth*size));
      canvas.height=Math.max(1,Math.round(video.videoHeight*size));
      canvas.getContext('2d').drawImage(video,0,0,canvas.width,canvas.height);
      for (const quality of [.82,.65]) {
        const image=canvas.toDataURL('image/jpeg',quality);
        if (image.startsWith('data:image/jpeg;base64,')&&image.length<=900_000) return image;
      }
    }
    throw new Error('The screenshot is too large.');
  } finally {
    signal.removeEventListener('abort',stop);
    stop();
  }
}

export function createTools(dialog,{request,openDialog}) {
  const title=dialog.querySelector('h2');
  const content=dialog.querySelector('.tool-content');
  let active;
  let journalSaving=false;

  dialog.addEventListener('close',()=>{
    if (dialog.open) return;
    active?.abort();
    content.replaceChildren();
  });

  function line(parent,text) {
    const paragraph=document.createElement('p');
    paragraph.textContent=text;
    parent.append(paragraph);
    return paragraph;
  }

  function button(parent,label,run) {
    const element=document.createElement('button');
    element.type='button';
    element.className='quiet-button';
    element.textContent=label;
    element.addEventListener('click',run);
    parent.append(element);
    return element;
  }

  function link(parent,label,url) {
    if (!URL.canParse(url)) return;
    const parsed=new URL(url);
    if (!['https:','http:'].includes(parsed.protocol)||parsed.username||parsed.password) return;
    const element=document.createElement('a');
    element.textContent=label;
    element.href=parsed.href;
    element.target='_blank';
    element.rel='noopener noreferrer';
    if (window.figgyDesktop) element.addEventListener('click',event=>{
      event.preventDefault();
      window.figgyDesktop.openLink(parsed.href).catch(()=>line(parent,'The link could not be opened.'));
    });
    parent.append(element);
  }

  function begin(label) {
    active?.abort();
    active=new AbortController();
    title.textContent=label;
    content.replaceChildren();
    openDialog(dialog);
    return active.signal;
  }

  async function search({query,factCheck},report) {
    const signal=begin(factCheck?'Fact check':'Web search');
    line(content,query);
    const status=line(content,'Searching…');
    try {
      const {results,assessment}=await (await request('/api/tools/search',{query,factCheck},signal)).json();
      if (signal.aborted) return;
      if (assessment) status.before(line(content,assessment));
      status.textContent=results.length?'Sources':'No web results found.';
      for (const [index,result] of results.entries()) {
        const article=document.createElement('article');
        link(article,factCheck?`${index+1}. ${result.title}`:result.title,result.url);
        if (result.age) line(article,result.age).className='source-age';
        if (result.snippet) line(article,result.snippet);
        content.append(article);
      }
      if (assessment&&results.length) report('The fact-check results and sources are ready.');
      else if (results.length) report('I found '+results.length+(results.length===1?' source.':' sources.'));
      else report(status.textContent,false);
    } catch(error) {
      if (!signal.aborted) {
        status.textContent=error.message;
        report(error.message,false);
      }
    }
  }

  async function journal(command,report) {
    const checking=command.type==='journalStatus';
    if (journalSaving) return;
    const progress=command.kind==='progress';
    const signal=begin(checking||progress?'Journal':'Mindset Vault');
    if (!checking&&!command.content) {
      const example=progress?'Save progress to my journal. Finished my practice set.':
        'Save a thought to my Mindset Vault. Small breaks helped me focus.';
      line(content,`Include what you want to save. For example, ${example}`);
      return;
    }
    if (command.review) {
      line(content,command.content);
      const confirm=button(content,'Save this entry',()=>{
        confirm.disabled=true;
        void journal({...command,review:false},report);
      });
      confirm.focus();
      report('Review the text before saving it to '+(progress?'your journal.':'your Mindset Vault.'));
      return;
    }
    const status=line(content,checking?'Checking journal connection…':'Saving…');
    journalSaving=!checking;
    try {
      const body=checking?undefined:{kind:command.kind,content:command.content};
      const result=await (await request('/api/tools/journal',body,checking?signal:undefined)).json();
      if (signal.aborted) return;
      status.textContent=checking ? (result.canWrite?'Journal connected with write access.':
        'Journal connected. Add a write token to save entries and thoughts.') :
        (progress?`Saved to your journal for ${result.date}.`:
          `Saved to your ${result.year} Mindset Vault.`);
      report(status.textContent,!checking||result.canWrite);
    } catch(error) {
      if (!signal.aborted) {
        status.textContent=error.message;
        report(error.message,false);
      }
    } finally {
      if (!checking) journalSaving=false;
    }
  }

  function screen(report) {
    const signal=begin('What’s on my screen?');
    if (!navigator.mediaDevices?.getDisplayMedia) {
      const unavailable='Screen sharing is unavailable on this device.';
      line(content,unavailable);
      report(unavailable,false);
      return;
    }
    const status=line(content,'Choose a display to capture one screenshot.');
    const choose=button(content,'Choose display',async()=>{
      choose.disabled=true;
      try {
        const image=await captureFrame(signal);
        if (signal.aborted) return;
        const preview=document.createElement('img');
        preview.src=image;
        preview.alt='Screenshot selected for description';
        choose.remove();
        status.textContent='Review the screenshot before sending it to Codex for a description.';
        content.append(preview);
        const send=button(content,'Describe screenshot',async()=>{
          send.disabled=true;
          status.textContent='Describing screenshot…';
          try {
            const {description}=await (await request('/api/tools/screen',{image},signal)).json();
            if (signal.aborted) return;
            preview.remove();
            send.remove();
            status.textContent=description;
            report(description,false);
          } catch(error) {
            if (signal.aborted) return;
            status.textContent=error.message;
            send.disabled=false;
          }
        });
        send.focus();
      } catch(error) {
        if (signal.aborted) return;
        status.textContent=['NotAllowedError','AbortError'].includes(error.name)
          ? 'No display was shared.' : 'Figgy could not capture the selected display.';
        choose.disabled=false;
      }
    });
    report('Choose a display, then review the screenshot before sending it.');
  }

  async function spotify({query,action},report) {
    const signal=begin('Spotify');
    if (query) {
      line(content,query);
      link(content,'Find in Spotify',spotifySearchUrl(query));
    } else {
      link(content,'Open Spotify',spotifySearchUrl());
    }
    const status=line(content,'Controls use the Spotify desktop player.');
    const controls=document.createElement('div');
    content.append(controls);
    const buttons=[];
    async function control(name) {
      for (const element of buttons) element.disabled=true;
      status.textContent='Contacting Spotify…';
      try {
        await request('/api/tools/spotify',{action:name},signal);
        if (!signal.aborted) {
          status.textContent=PLAYBACK_STATUS[name];
          report(status.textContent);
        }
      } catch(error) {
        if (!signal.aborted) {
          status.textContent=error.message;
          report(error.message,false);
        }
      } finally {
        for (const element of buttons) element.disabled=false;
      }
    }
    for (const [name,label] of Object.entries(PLAYBACK_LABELS)) {
      buttons.push(button(controls,label,()=>void control(name)));
    }
    if (action) await control(action);
    else if (query) report('The Spotify search link is ready.');
  }

  return function runTool(command,report=()=>{}) {
    switch(command.type) {
      case 'journal':
      case 'journalStatus': return journal(command,report);
      case 'search': return search(command,report);
      case 'screen': return screen(report);
      case 'music':
      case 'musicControl': return spotify(command,report);
      case 'call':
        begin('Phone call');
        dialer(content,command.target,{openNumber:window.figgyDesktop?.openNumber});
        report('Review the number in the call panel before dialing.');
    }
  };
}
