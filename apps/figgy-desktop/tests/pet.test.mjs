import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { BUBBLE, SIZES, clampPet, layoutPet, readPlace } from '../pet-place.mjs';
import { createBubble } from '../renderer/pet-bubble.js';
import { createFacePicker } from '../renderer/faces.js';
import { parseCommand } from '../renderer/commands.js';

const SCREEN={x:0,y:0,width:1536,height:816}, SECOND={x:1536,y:0,width:1920,height:1040};

test('a damaged or missing place falls back to the usual one',()=>{
  const usual={x:null,y:null,size:'medium',hat:'sprout'};
  assert.deepEqual(readPlace(()=>{throw Error('missing');}),usual);
  assert.deepEqual(readPlace(()=>'{"x":"left","y":3,"size":"constructor","hat":"crown"}'),usual);
  assert.deepEqual(readPlace(()=>'{"x":5,"y":6,"size":"large","hat":"beanie"}'),{x:5,y:6,size:'large',hat:'beanie'});
});

test('all of him stays on a screen, also when the screen he stood on is gone',()=>{
  for(const size of Object.values(SIZES)) for(const [x,y] of [[-500,-500],[9000,9000],[700,300],[null,null]]) {
    const at=clampPet({x,y},size,[SCREEN]);
    assert.ok(at.x>=0&&at.y>=0&&at.x+size<=SCREEN.width&&at.y+size<=SCREEN.height,`${size} ${x} ${y}`);
  }
  assert.deepEqual(clampPet({x:1800,y:200},160,[SCREEN,SECOND]),{x:1800,y:200});
  assert.deepEqual(clampPet({x:1800,y:200},160,[SCREEN]),{x:1376,y:200});
});

test('his bubble and buttons fit on the screen wherever he stands',()=>{
  for(const size of Object.values(SIZES)) for(const x of [0,200,700,SCREEN.width-size]) for(const y of [0,150,400,SCREEN.height-size]) {
    const {bounds,bubble}=layoutPet({x,y},size,[SCREEN]);
    assert.ok(bubble.vertical==='above'?y>=BUBBLE.height:y+size+BUBBLE.height<=SCREEN.height,`${size} ${x},${y} ${bubble.vertical}`);
    assert.ok(bubble.controls==='below'?y+size+46<=SCREEN.height:y>=46,`${size} ${x},${y} ${bubble.controls}`);
    assert.equal(bounds.x+(bounds.width-size)/2,x);
  }
  assert.equal(layoutPet({x:0,y:400},160,[SCREEN]).bubble.horizontal,'right');
  assert.equal(layoutPet({x:1376,y:400},160,[SCREEN]).bubble.horizontal,'left');
});

test('he says how to use him first, and not what was on screen before',()=>{
  const bubble=createBubble(), old={phase:'idle',caption:'An old reply.',kind:'reply'};
  assert.equal(bubble.next(old,0).kind,'hello');
  assert.equal(bubble.next(old,7),null);
});

test('a reply stays while the voice is prepared and spoken, then leaves',()=>{
  const bubble=createBubble();
  bubble.next({phase:'idle'},0);
  assert.deepEqual(bubble.next({phase:'thinking',status:'Thinking…',caption:'My question',kind:'prompt'},1),{kind:'status',text:'Thinking'});
  const reply={caption:'Nice try.',kind:'reply'};
  for(const now of [2,12,25]) assert.equal(bubble.next({phase:'thinking',status:'Preparing voice…',...reply},now).text,'Nice try.');
  assert.equal(bubble.next({phase:'speaking',...reply},30).text,'Nice try.');
  assert.equal(bubble.next({phase:'idle',...reply},31).text,'Nice try.');
  assert.equal(bubble.next({phase:'idle',...reply},60),null);
});

test('a question stays until it is answered, and holding the bubble keeps it open',()=>{
  const bubble=createBubble();
  bubble.next({phase:'idle'},0);
  const question={phase:'idle',caption:'Delete it?',kind:'reply',asking:true};
  assert.equal(bubble.next(question,1).kind,'question');
  assert.equal(bubble.next(question,500).kind,'question');
  const held=createBubble();
  held.next({phase:'idle'},0);
  held.next({phase:'idle',caption:'Hi.',kind:'reply'},1);
  for(let now=2;now<40;now++) assert.ok(held.next({phase:'idle',caption:'Hi.',kind:'reply'},now,true));
  assert.equal(held.next({phase:'idle',caption:'Hi.',kind:'reply'},45),null);
});

test('his face follows what he is doing',()=>{
  const picker=createFacePicker();
  assert.equal(picker.update({phase:'idle'},0),'unimpressed');
  assert.equal(picker.update({phase:'listening'},1),'listening');
  assert.equal(picker.update({phase:'thinking'},2),'thinking');
  assert.equal(picker.update({phase:'speaking'},3),'roasting');
  assert.equal(picker.update({phase:'speaking',held:true},3.5),'carried');
  assert.equal(picker.update({phase:'idle'},4),'burn');
  assert.equal(picker.update({phase:'idle'},20),'unimpressed');
  assert.equal(picker.update({phase:'idle'},130),'sleepy');
  picker.wake(131);
  assert.equal(picker.update({phase:'idle'},131),'unimpressed');
  picker.update({phase:'speaking'},140);
  assert.equal(picker.update({phase:'idle',cutShort:true},141),'zipped');
  assert.equal(picker.update({phase:'offline'},150),'lost');
});

test('the 3D model is whole and has every hat',()=>{
  const file=readFileSync(new URL('../renderer/figgy-cube.bin',import.meta.url));
  const size=file.readUInt32LE(0), {parts}=JSON.parse(file.subarray(4,4+size).toString());
  for(const hat of ['sprout','top hat','beanie']) assert.ok(parts.some(part=>part.group===hat),hat);
  assert.ok(file.length>1e6&&file.length<2e6);
});

test('pet mode can be asked for by voice',()=>{
  const said=text=>JSON.stringify(parseCommand(text));
  assert.match(said('Figgy, pet mode'),/"pet"/);
  assert.match(said('Figgy, become a pet.'),/"pet"/);
  assert.match(said('Figgy, open the window'),/"window"/);
});
