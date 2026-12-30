import { readFileSync } from 'node:fs';
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { JSDOM } from 'jsdom';
import { grammarCommands, parseCommand } from '../renderer/commands.js';
import { createJournal, dayName, summary } from '../renderer/journal-panel.js';

const markup = readFileSync(new URL('../renderer/index.html', import.meta.url), 'utf8');
const settle = () => new Promise(resolve => setTimeout(resolve, 5));

function page(changes = {}) {
  return {today:'2026-12-29',streak:2,monthDays:9,tags:['Sport'],nextOffset:null,entries:[
    {id:'e1',date:'2026-12-29',content:'Ran <b>5</b> km\nand rested',entry_tags:[{value:4,tags:{name:'Sport'}},{value:null,tags:{name:'Fun'}}]},
    {id:'e2',date:'2026-12-20',content:null,entry_tags:[]},
  ],lists:{shopping:[{id:'i1',content:'Milk',is_completed:false}],books_to_read:[{id:'i2',content:'Dune',is_completed:false}],books_read:[]},...changes};
}

async function panel(t, answer = page) {
  const {window} = new JSDOM(markup, {url:'http://127.0.0.1/'});
  const before = globalThis.document;
  globalThis.document = window.document;
  t.after(()=>{globalThis.document=before;window.close();});
  const calls = [];
  const dialog = window.document.querySelector('#journal');
  const request = async (path, body) => {
    calls.push(body===undefined?path:[path,body]);
    const result = answer(path, body);
    if (result instanceof Error) throw result;
    return {json:async()=>result};
  };
  await createJournal(dialog,{request,openDialog:element=>{element.open=true;}})();
  return {window,dialog,calls,press:element=>element.dispatchEvent(new window.Event('click')),
    send:form=>form.dispatchEvent(new window.Event('submit',{cancelable:true}))};
}

test('opens the journal by voice only with his name in front', () => {
  for (const text of ['Figgy, open my journal','Hey Figgy, show me my journal']) assert.deepEqual(parseCommand(text,{recognized:true}),{type:'journalOpen'});
  assert.equal(parseCommand('open my journal'),null);
  assert.ok(grammarCommands().includes('Figgy open my journal'));
});

test('names days and counts them in plain words', () => {
  assert.deepEqual(['2026-12-29','2026-12-28'].map(day=>dayName(day,'2026-12-29')),['Today','Yesterday']);
  assert.match(dayName('2026-12-20','2026-12-29'),/^Sunday,? 20 December$/);
  assert.match(dayName('2025-03-02','2026-12-29'),/Sunday.*2 March 2025/);
  assert.equal(summary({streak:0,monthDays:0}),'Nothing written this month yet.');
  assert.equal(summary({streak:1,monthDays:1}),'1 day written this month.');
  assert.equal(summary({streak:3,monthDays:9}),'3 days in a row, 9 days written this month.');
});

test('shows entries as plain text with their tags', async t => {
  const {dialog}=await panel(t);
  assert.equal(dialog.querySelector('.journal-text').textContent,'Ran <b>5</b> km\nand rested');
  assert.equal(dialog.querySelector('b'),null);
  assert.deepEqual([...dialog.querySelectorAll('.journal-tags span')].map(tag=>tag.textContent),['Sport 4','Fun']);
  assert.match(dialog.textContent,/2 days in a row, 9 days written this month\./);
  assert.match(dialog.textContent,/Your journal stays on this computer/);
});

test('writes one entry with its day and tags, and keeps the text when saving fails', async t => {
  let broken=true;
  const {dialog,calls,send}=await panel(t,path=>path.endsWith('write')&&broken?new Error('A score goes from 0 to 5.'):page());
  const form=dialog.querySelector('.journal-write');
  const [text,day,tags]=[form.querySelector('textarea'),form.querySelector('[type="date"]'),form.querySelector('[type="text"]')];
  assert.equal(day.value,'2026-12-29');
  text.value='Went for a run';tags.value='Sport 9';
  send(form);send(form);
  await settle();
  assert.equal(calls.filter(call=>call[0]==='/api/journal/write').length,1);
  assert.equal(text.value,'Went for a run');
  assert.match(dialog.querySelector('[role="status"]').textContent,/0 to 5/);
  broken=false;tags.value='Sport 4';
  send(form);
  await settle();
  assert.deepEqual(calls.filter(call=>call[0]==='/api/journal/write').at(-1)[1],{content:'Went for a run',date:'2026-12-29',tags:'Sport 4'});
  assert.equal(text.value,'');
  assert.equal(dialog.querySelector('[role="status"]').textContent,'Saved.');
});

test('deletes only after a second press', async t => {
  const {dialog,calls,press}=await panel(t);
  const button=dialog.querySelector('article .journal-delete');
  press(button);
  await settle();
  assert.equal(button.textContent,'Delete for good?');
  assert.ok(!calls.some(call=>call[0]==='/api/journal/delete'));
  press(button);
  await settle();
  assert.deepEqual(calls.find(call=>call[0]==='/api/journal/delete')[1],{kind:'entry',id:'e1'});
});

test('ticks things off, moves a finished book, adds, searches and saves a copy', async t => {
  const {window,dialog,calls,press,send}=await panel(t,path=>path.endsWith('export')?{path:'C:\\Docs\\Figgy journal.md'}:page({nextOffset:30}));
  for (const kind of ['shopping','books_to_read']) {
    const tick=dialog.querySelector(`[data-list="${kind}"] [type="checkbox"]`);
    tick.checked=true;
    tick.dispatchEvent(new window.Event('change'));
    await settle();
  }
  const add=dialog.querySelector('[data-list="shopping"] form');
  add.querySelector('input').value='Bread';
  send(add);
  await settle();
  assert.deepEqual(calls.filter(call=>Array.isArray(call)),[['/api/journal/change',{id:'i1',completed:true}],
    ['/api/journal/change',{id:'i2',type:'books_read'}],['/api/journal/add',{type:'shopping',content:'Bread'}]]);
  const search=dialog.querySelector('[type="search"]');
  search.value='ran & rested';
  search.dispatchEvent(new window.Event('input'));
  await new Promise(resolve=>setTimeout(resolve,230));
  assert.equal(calls.at(-1),'/api/journal?words=ran+%26+rested&offset=0');
  const [older,copy]=['Show older entries','Save a copy as a text file'].map(name=>[...dialog.querySelectorAll('button')].find(button=>button.textContent===name));
  press(older);
  await settle();
  assert.match(calls.at(-1),/offset=30$/);
  assert.equal(dialog.querySelectorAll('article').length,4);
  press(copy);
  await settle();
  assert.match(dialog.querySelector('[role="status"]').textContent,/Saved a copy: C:\\Docs\\Figgy journal\.md/);
});
