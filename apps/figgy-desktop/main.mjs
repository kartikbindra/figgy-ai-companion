import { app, BrowserWindow, desktopCapturer, dialog, ipcMain, Menu, nativeTheme, session, shell, systemPreferences } from 'electron';
import { spawn } from 'node:child_process';
import { randomBytes } from 'node:crypto';
import { existsSync } from 'node:fs';
import { join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { createInterface } from 'node:readline';
import { setTimeout as delay } from 'node:timers/promises';
import { createPet } from './pet.mjs';

const MAC = process.platform === 'darwin';
const repository = fileURLToPath(new URL('../../',import.meta.url));
// The owner's own name, keys and settings. Anything already set in the environment wins over the file.
const settings = join(repository,'.env');
if (existsSync(settings)) process.loadEnvFile(settings);
const venv = join(repository, process.platform === 'win32' ? '.venv/Scripts/python.exe' : '.venv/bin/python');
const python = process.env.FIGGY_PYTHON || (existsSync(venv) ? venv : process.platform === 'win32' ? 'python' : 'python3');
app.setName('Figgy');
const customDataPath = app.commandLine.getSwitchValue('user-data-dir');
app.setPath('userData', customDataPath ? resolve(customDataPath) : join(app.getPath('appData'), 'Figgy Desktop'));
let server;
let window;
let pet;
// The window's own bar carries the system's buttons. On Windows they take its colours, and a Mac draws its own.
const BAR={light:{color:'#f5f6f2',symbolColor:'#17191e'},dark:{color:'#17191e',symbolColor:'#f4f5f1'}};
const BAR_HEIGHT=56;
let closing = false;

async function startServer() {
  const token = randomBytes(32).toString('hex');
  server = spawn(python,['-u','-m','scripts.figgy_desktop','--owned','--data-dir',app.getPath('userData')],{
    cwd:repository, windowsHide:true, stdio:['pipe','pipe','pipe'],
    env:{...process.env,FIGGY_DESKTOP_TOKEN:token},
  });
  let logs = '';
  server.stderr.setEncoding('utf8');
  server.stderr.on('data',data => { logs = (logs+data).slice(-3200); });
  server.stdin.on('error',() => {});
  const output = createInterface({input:server.stdout});
  const origin = await new Promise((resolve,reject) => {
    const timeout = setTimeout(() => reject(new Error('The local server did not start within 40 seconds.')),40000);
    server.once('error',error => {clearTimeout(timeout);reject(error);});
    server.once('exit',code => {
      clearTimeout(timeout);
      reject(new Error(logs.trim() || ('The local server stopped with code '+code+'.')));
    });
    output.on('line',line => {
      if (!/^FIGGY_URL=http:\/\/127\.0\.0\.1:[0-9]+$/.test(line)) return;
      clearTimeout(timeout);
      resolve(line.slice('FIGGY_URL='.length));
    });
  });
  for (let attempt=0; attempt<70; attempt++) {
    try {
      const response = await fetch(origin+'/health',{headers:{'X-Figgy-Token':token},signal:AbortSignal.timeout(700)});
      if (response.ok && (await response.json()).app==='figgy-desktop') return {origin,token};
    } catch { /* The bound port is announced just before Uvicorn starts accepting requests. */ }
    if (server.exitCode !== null) throw new Error(logs.trim() || 'The local server stopped.');
    await delay(150);
  }
  throw new Error('Figgy could not connect to its local server.');
}

async function createWindow() {
  const {origin,token} = await startServer();
  const isolatedSession = session.fromPartition('figgy-desktop');
  isolatedSession.webRequest.onBeforeSendHeaders({urls:[origin+'/*']},(details,respond) => {
    respond({requestHeaders:{...details.requestHeaders,'X-Figgy-Token':token}});
  });
  const isFiggyFrame = (contents, isMainFrame, url) => contents === window?.webContents && isMainFrame &&
    URL.canParse(url) && new URL(url).origin === origin;
  isolatedSession.setPermissionCheckHandler((contents, permission, requestingOrigin, details) =>
    isFiggyFrame(contents, details.isMainFrame, requestingOrigin) &&
    (permission === 'display-capture'||(permission === 'media' && details.mediaType === 'audio')));
  isolatedSession.setPermissionRequestHandler(async (contents, permission, respond, details) => {
    const microphone = permission === 'media' && details.mediaTypes?.length === 1 && details.mediaTypes[0] === 'audio';
    const allowed = isFiggyFrame(contents, details.isMainFrame, details.requestingUrl) && (permission === 'display-capture'||microphone);
    // A Mac asks its owner once. Without waiting for that, the first recording would be silent.
    respond(allowed && (!MAC||!microphone||await systemPreferences.askForMediaAccess('microphone')));
  });
  isolatedSession.setDisplayMediaRequestHandler(async (request, respond) => {
    const owner = window;
    if (!owner||request.frame!==owner.webContents.mainFrame||!URL.canParse(request.securityOrigin)||
        new URL(request.securityOrigin).origin!==origin||
        !request.userGesture||!request.videoRequested||request.audioRequested) return respond(null);
    let selected;
    try {
      const displays = await desktopCapturer.getSources({types:['screen'],thumbnailSize:{width:0,height:0}});
      if (displays.length && !owner.isDestroyed()) {
        const {response} = await dialog.showMessageBox(owner, {
          type:'question', title:'Choose a display', message:'Which display should Figgy capture?',
          buttons:[...displays.map(source=>source.name),'Cancel'], cancelId:displays.length,
          defaultId:displays.length, noLink:true,
        });
        selected = displays[response];
      }
    } catch (error) {
      console.error('Figgy could not select a display:', error.message);
    }
    // Asking for the displays above makes a Mac offer the permission, which counts from the next start.
    if (MAC && !owner.isDestroyed() && systemPreferences.getMediaAccessStatus('screen')!=='granted') {
      selected = undefined;
      await dialog.showMessageBox(owner, {type:'info', message:'Your Mac does not let Figgy see the screen yet.',
        detail:'In System Settings, open Privacy & Security, then Screen & System Audio Recording, and allow Terminal. Then quit Figgy and start him again.'});
    }
    if (!owner.isDestroyed()) respond(selected ? {video:selected} : null);
  });
  ipcMain.handle('figgy:open-link', (event,value) => {
    const frame = event.senderFrame;
    if (!isFiggyFrame(event.sender, frame===window?.webContents.mainFrame, frame?.url)||
        typeof value!=='string'||value.length>4096||!URL.canParse(value)) throw new Error('Invalid link.');
    const url = new URL(value);
    if (!['https:','http:'].includes(url.protocol)||url.username||url.password) throw new Error('Invalid link.');
    return shell.openExternal(url.href);
  });
  ipcMain.handle('figgy:open-number', (event,number) => {
    const frame = event.senderFrame;
    if (!isFiggyFrame(event.sender, frame===window?.webContents.mainFrame, frame?.url)||
        typeof number!=='string'||!/^\+?[0-9]{3,15}$/.test(number)) throw new Error('Invalid phone number.');
    return shell.openExternal('tel:'+number);
  });
  ipcMain.on('figgy:dark', (event,dark) => {
    if (!isFiggyFrame(event.sender, event.senderFrame===window?.webContents.mainFrame, event.senderFrame?.url)) return;
    const bar = BAR[dark===true?'dark':'light'];
    if (!MAC) window.setTitleBarOverlay({...bar,height:BAR_HEIGHT});
    window.setBackgroundColor(bar.color);
  });
  pet = createPet({session:isolatedSession,origin,dataPath:app.getPath('userData'),getWindow:()=>window,
    isMainFrame:event=>isFiggyFrame(event.sender,event.senderFrame===window?.webContents.mainFrame,event.senderFrame?.url)});
  const bar = BAR[nativeTheme.shouldUseDarkColors?'dark':'light'];
  window = new BrowserWindow({
    title:'Figgy', width:1060,height:790,minWidth:390,minHeight:550,
    show:false,backgroundColor:bar.color,autoHideMenuBar:true,titleBarStyle:'hidden',titleBarOverlay:{...bar,height:BAR_HEIGHT},
    webPreferences:{session:isolatedSession,contextIsolation:true,sandbox:true,nodeIntegration:false,
      // The handheld link polls from this window, so keep its timers running while it is covered or minimized.
      backgroundThrottling:!process.env.FIGGY_LINK_HOST,
      // From the pet you can talk to Figgy without ever having clicked in this window.
      autoplayPolicy:'no-user-gesture-required',
      preload:fileURLToPath(new URL('./preload.cjs',import.meta.url))},
  });
  // On a Mac the menu bar is where Copy, Paste and Quit get their keys.
  if (MAC) Menu.setApplicationMenu(Menu.buildFromTemplate([{role:'appMenu'},{role:'editMenu'},{role:'windowMenu'}]));
  else window.removeMenu();
  window.webContents.setWindowOpenHandler(() => ({action:'deny'}));
  window.webContents.on('will-navigate',(event,url) => {
    if (new URL(url).origin!==origin) event.preventDefault();
  });
  window.once('ready-to-show',()=>window.show());
  window.on('closed',()=>{window=undefined;pet.destroy();});
  server.once('exit',() => {
    if (!closing) {
      dialog.showErrorBox('Figgy server stopped','Close Figgy and launch it again.');
      app.quit();
    }
  });
  await window.loadURL(origin);
  console.log('Figgy opened at '+origin);
}

if (!app.requestSingleInstanceLock()) app.quit();
else {
  const comeBack = () => {
    if (pet?.isOpen()) pet.close();
    if (window?.isMinimized()) window.restore();
    window?.focus();
  };
  app.on('second-instance',comeBack);
  app.on('activate',comeBack); // A click on the Mac's Dock.
  app.whenReady().then(createWindow).catch(error=>{
    dialog.showErrorBox('Figgy could not start',error.message);
    app.quit();
  });
  app.on('window-all-closed',()=>app.quit());
  app.on('before-quit',event=>{
    if (closing || !server || server.exitCode!==null || !server.pid) return;
    event.preventDefault();
    closing=true;
    const fallback=setTimeout(()=>{server.kill();app.exit(0);},5500);
    server.once('exit',()=>{clearTimeout(fallback);app.exit(0);});
    server.stdin.end();
  });
}
