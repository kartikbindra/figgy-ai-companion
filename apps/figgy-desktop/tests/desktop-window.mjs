// The main window without a screen: the real page and script, with a stand-in for the 3D figure.
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { build } from 'esbuild';
import { JSDOM } from 'jsdom';

const path=name=>fileURLToPath(new URL(name,import.meta.url));
const cube=`export const createCube=async()=>window.cube={worn:[],states:[],levels:[],pats:0,
  update(state){this.states.push(state);},wear(hat){this.worn.push(hat);},setLevel(level){this.levels.push(level);},
  pat(){this.pats++;},pause(){},lookAt(){}}`;

export async function waitFor(predicate) {
  for(let tries=0;tries<120;tries++) {
    if(predicate()) return;
    await new Promise(resolve=>setTimeout(resolve,25));
  }
  assert.fail('The desktop did not finish the simulated step');
}

export async function desktopWindow(t) {
  const bundle=await build({entryPoints:[path('../renderer/app.js')],bundle:true,write:false,format:'iife',
    plugins:[{name:'native-window',setup(plugin){
      plugin.onResolve({filter:/^\/vendor\/markdown-it\.mjs$/},()=>({path:path('../node_modules/markdown-it/dist/browser/markdown-it.esm.min.mjs')}));
      plugin.onResolve({filter:/^\.\/cube\.js$/},()=>({path:'cube',namespace:'test'}));
      plugin.onLoad({filter:/./,namespace:'test'},()=>({contents:cube}));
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
  // jsdom knows the element but not how to open it.
  Object.assign(window.HTMLDialogElement.prototype,{
    show(){this.open=true;},
    close(){if(this.open){this.open=false;this.dispatchEvent(new window.Event('close'));}},
  });
  return {window,script:bundle.outputFiles[0].text};
}

export function submitText(window,text) {
  window.document.querySelector('#message').value=text;
  window.document.querySelector('#composer').dispatchEvent(new window.Event('submit',{cancelable:true}));
}
