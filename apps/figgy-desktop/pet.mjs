// The desktop pet: a small see-through window that stays on top while the main window, which does the work, is hidden.
import { BrowserWindow, Menu, ipcMain, screen } from 'electron';
import { readFileSync, writeFileSync } from 'node:fs';
import { join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { SIZES, clampPet, layoutPet, readPlace } from './pet-place.mjs';
import { HATS } from './renderer/faces.js';

const COMMANDS=new Set(['talk','stop','say','speaker']);
const MAC=process.platform==='darwin';

export function createPet({session,origin,dataPath,getWindow,isMainFrame}) {
  const file=join(dataPath,'pet.json');
  let place=readPlace(()=>readFileSync(file,'utf8'));
  let pet, state={}, drag, layout, typing=false;

  const areas=()=>screen.getAllDisplays().map(({workArea})=>workArea);
  const save=()=>{try {writeFileSync(file,JSON.stringify(place));} catch(error) {console.error('Figgy could not save the pet’s place:',error.message);}};
  const send=(channel,value)=>{if(pet&&!pet.isDestroyed()) pet.webContents.send(channel,value);};
  const fromPet=event=>pet&&!pet.isDestroyed()&&event.senderFrame===pet.webContents.mainFrame;
  const tell=command=>getWindow()?.webContents.send('figgy:pet-command',command);

  // Always with a size, because Windows slowly grows a window that is only moved on a scaled display.
  function put() {
    if(!pet||pet.isDestroyed()) return;
    Object.assign(place,clampPet(place,SIZES[place.size],areas()));
    const next=layoutPet(place,SIZES[place.size],areas());
    pet.setBounds(next.bounds);
    const shown=JSON.stringify([next.bubble,place.size]);
    if(shown!==layout) {
      layout=shown;
      send('figgy:pet-place',{...next.bubble,size:SIZES[place.size]});
    }
  }

  function endDrag() {
    if(!drag) return;
    clearInterval(drag.timer);
    drag=undefined;
    save();
  }

  function startDrag() {
    endDrag();
    const from=screen.getCursorScreenPoint(), start={x:place.x,y:place.y};
    let last=from;
    drag={timer:setInterval(()=>{
      if(!pet||pet.isDestroyed()) return endDrag();
      const point=screen.getCursorScreenPoint();
      if(point.x===last.x&&point.y===last.y) return;
      send('figgy:pet-moved',{x:point.x-last.x,y:point.y-last.y});
      last=point;
      Object.assign(place,{x:start.x+point.x-from.x,y:start.y+point.y-from.y});
      put();
    },12)};
  }

  // He takes the keyboard only while you type to him, so clicking him never interrupts another program.
  function setTyping(on) {
    if(!pet||pet.isDestroyed()||typing===on) return;
    typing=on;
    pet.setFocusable(on);
    pet.setAlwaysOnTop(true);
    if(on) pet.focus();
    else {
      pet.blur();
      if(MAC) pet.showInactive(); // There, giving the keyboard back also sends the window behind the others.
    }
  }

  function showMenu() {
    const choose=(name,checked,click)=>({label:name[0].toUpperCase()+name.slice(1),type:'radio',checked,click});
    Menu.buildFromTemplate([
      {label:state.listening?'Stop listening':'Talk',click:()=>tell({type:'talk'})},
      {label:'Type a message',click:()=>send('figgy:pet-type')},
      {label:'Stop',enabled:Boolean(state.busy),click:()=>tell({type:'stop'})},
      {label:'Speak replies',type:'checkbox',checked:!state.muted,click:()=>tell({type:'speaker'})},
      {type:'separator'},
      {label:'Size',submenu:Object.keys(SIZES).map(name=>choose(name,place.size===name,()=>{place.size=name;put();save();}))},
      {label:'On his head',submenu:HATS.map(name=>choose(name,state.hat===name,()=>tell({type:'hat',text:name})))},
      {type:'separator'},
      {label:'Open Figgy',click:close},
      {label:'Quit Figgy',click:()=>getWindow()?.close()},
    ]).popup({window:pet});
  }

  async function open() {
    const window=getWindow();
    if(!window) return;
    if(!pet||pet.isDestroyed()) {
      layout=undefined;
      typing=false;
      state={};
      pet=new BrowserWindow({
        ...layoutPet(clampPet(place,SIZES[place.size],areas()),SIZES[place.size],areas()).bounds,
        title:'Figgy pet',show:false,frame:false,transparent:true,backgroundColor:'#00000000',hasShadow:false,thickFrame:false,
        resizable:false,maximizable:false,minimizable:false,fullscreenable:false,skipTaskbar:true,alwaysOnTop:true,focusable:false,
        ...(MAC&&{type:'panel'}), // Follows him to every desktop, and a click leaves the other program in front.
        webPreferences:{session,contextIsolation:true,sandbox:true,nodeIntegration:false,backgroundThrottling:false,
          preload:fileURLToPath(new URL('./pet-preload.cjs',import.meta.url))},
      });
      const mine=pet;
      mine.setIgnoreMouseEvents(true,{forward:true});
      mine.webContents.setWindowOpenHandler(()=>({action:'deny'}));
      mine.webContents.on('will-navigate',event=>event.preventDefault());
      mine.webContents.on('render-process-gone',close);
      mine.on('blur',()=>{if(typing) {setTyping(false);send('figgy:pet-typed');}});
      mine.on('closed',()=>{endDrag();if(pet===mine) {pet=undefined;reveal();}});
      try {
        await mine.loadURL(origin+'/pet.html');
      } catch(error) {
        if(!mine.isDestroyed()) mine.destroy();
        throw error;
      }
      if(mine.isDestroyed()) return;
    }
    put();
    if(state.phase) send('figgy:pet-state',state); // An empty first state would make an old reply look new.
    pet.showInactive();
    // The hidden window still listens, speaks and keeps the timers, so Chromium must not slow it down.
    window.webContents.setBackgroundThrottling(false);
    window.webContents.send('figgy:pet-visible',true);
    window.hide();
  }

  function reveal() {
    const window=getWindow();
    if(!window||window.isDestroyed()) return;
    window.webContents.send('figgy:pet-visible',false);
    window.webContents.setBackgroundThrottling(!process.env.FIGGY_LINK_HOST);
    if(window.isMinimized()) window.restore();
    window.show();
    window.focus();
  }

  function close() {
    endDrag();
    const old=pet;
    pet=undefined;
    if(old&&!old.isDestroyed()) old.destroy();
    reveal();
  }

  ipcMain.handle('figgy:pet-open',event=>{
    if(!isMainFrame(event)) throw new Error('Invalid request.');
    return open();
  });
  ipcMain.on('figgy:pet-close',event=>{if(isMainFrame(event)&&pet) close();});
  ipcMain.on('figgy:pet-state',(event,next)=>{
    if(!isMainFrame(event)||!next||typeof next!=='object') return;
    state=next;
    send('figgy:pet-state',state);
  });
  ipcMain.on('figgy:pet-level',(event,level)=>{if(isMainFrame(event)&&Number.isFinite(level)) send('figgy:pet-level',level);});
  ipcMain.on('figgy:pet-command',(event,command)=>{
    if(!fromPet(event)||!command) return;
    if(command.type==='open') close();
    else if(COMMANDS.has(command.type)&&(command.type!=='say'||typeof command.text==='string'&&command.text.length<=4000))
      tell({type:command.type,text:command.text});
  });
  ipcMain.on('figgy:pet-touch',(event,on)=>{
    if(!fromPet(event)) return;
    if(on) pet.setIgnoreMouseEvents(false);
    else pet.setIgnoreMouseEvents(true,{forward:true});
  });
  ipcMain.on('figgy:pet-drag',(event,on)=>{if(fromPet(event)) on?startDrag():endDrag();});
  ipcMain.on('figgy:pet-typing',(event,on)=>{if(fromPet(event)) setTyping(Boolean(on));});
  ipcMain.on('figgy:pet-menu',event=>{if(fromPet(event)) showMenu();});
  for(const change of ['display-removed','display-metrics-changed']) screen.on(change,put);

  return {close, isOpen:()=>Boolean(pet&&!pet.isDestroyed()), destroy() {endDrag();const old=pet;pet=undefined;if(old&&!old.isDestroyed()) old.destroy();}};
}
