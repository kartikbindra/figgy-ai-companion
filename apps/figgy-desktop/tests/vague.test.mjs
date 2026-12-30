import {test} from 'node:test';
import assert from 'node:assert/strict';
import {allowSpoken,commandFromTool,parseCommand,parseReminderFollowUp,whenToSeconds} from '../renderer/commands.js';
import {createReminders} from '../renderer/timer.js';
import {cases,holdout,jobs,matches} from './score.mjs';

test('the parser never misroutes a labelled message, and leaves the rest to the model',()=>{
  for (const {text,expect} of [...cases,...holdout]) {
    const command=parseCommand(text);
    if (command) assert.ok(matches(command,expect),text+' '+JSON.stringify(command));
  }
});

test('understands durations and the next clock time',()=>{
  const noon=new Date(2026,11,22,12,0,0);
  const expected={'half an hour':1800,'an hour and a half':5400,'a couple of minutes':120,'quarter of an hour':900,'1h 20m':4800,'90 sec':90,
    'at 5pm':18000,'at 5:30 pm':19800,'at 9':32400,'at 11 am':82800,'tonight at 8':NaN,'at 8 tonight':28800,'midnight':43200,
    'tomorrow at 9 am':75600,'at 25':NaN,'soon':NaN};
  for (const [text,seconds] of Object.entries(expected)) assert.equal(whenToSeconds(text,noon),seconds,text);
});

test('takes times from the message, never from the model',()=>{
  const call=(name,args)=>({name,arguments:args});
  assert.deepEqual(commandFromTool(call('timer',{action:'start',duration:'10 minutes'}),'start a timer or something'),{type:'timerDuration'});
  assert.equal(commandFromTool(call('timer',{action:'start',duration:'90 minutes'}),'it needs nine minutes').seconds,540);
  assert.deepEqual(commandFromTool(call('reminder',{action:'add',task:'call mom',when:'in 1 hour'}),'I must remember to call mom'),
    {type:'reminderTime',message:'call mom'});
  assert.equal(commandFromTool(call('reminder',{action:'add',task:'buy a yacht',when:'in 1 hour'}),'bug me in an hour'),null);
  assert.deepEqual(commandFromTool(call('reminder',{action:'cancel',id:'4'}),'cancel that reminder'),{type:'reminder',action:'list'});
  assert.equal(commandFromTool(call('phone_call',{who:'the interviewer'}),'my phone died during the interview'),null);
  assert.equal(commandFromTool(call('save_note',{text:'Something invented'}),'write that down'),null);
  assert.equal(commandFromTool(call('save_note',{text:'Comfort is expensive'}),'keep this: comfort is expensive').review,true);
  const insult='You finally cleaned your desk. Everyone saw you struggling.';
  for (const [said,note] of [['write in my diary that I finally cleaned my desk','I finally cleaned my desk'],['keep this: comfort is expensive','comfort is expensive'],
    ['can you jot down that Dev owes me 200','Dev owes me 200'],['Figgy, note that my desk is clean','my desk is clean'],['note my desk is finally clean','note my desk is finally clean']])
    assert.equal(commandFromTool(call('save_note',{text:insult}),said).content,note);
  assert.equal(commandFromTool(call('save_note',{text:insult}),'write that down'),null);
  assert.equal(commandFromTool(call('reminder',{action:'add',task:'stretch'}),'tell me to stretch every hour').seconds,3600);
  const daily=commandFromTool(call('reminder',{action:'add',task:'wake up'}),'wake up at 5 am every day');
  assert.deepEqual([daily.repeat,daily.interval],[true,86400]);
  for (const bad of [null,{},call('timer',null),call('music_control',{action:'explode'}),call('constructor',{})])
    assert.equal(commandFromTool(bad,'hello'),null);
});

test('saves a thought and a log entry in his own words, without the model',()=>{
  assert.deepEqual(parseCommand('Save a thought: rest is not a reward'),{type:'journal',kind:'thought',content:'rest is not a reward',review:true});
  assert.deepEqual(parseCommand('Log that I finally cleaned my desk'),{type:'journal',kind:'progress',content:'I finally cleaned my desk',review:true});
  for (const other of ['Log that call','Save a thought for the planet','Log that I ran, tag it Sport 4']) assert.equal(parseCommand(other),null);
});

test('keeps the spoken wake-word rule for journal and phone tools',()=>{
  assert.deepEqual(allowSpoken({type:'journal',content:'x'}),{type:'journalWakeWord'});
  assert.equal(allowSpoken({type:'call',target:'Alex'}),null);
  assert.deepEqual(allowSpoken({type:'screen'}),{type:'screen'});
});

test('finishes a reminder that had no time',()=>{
  assert.equal(parseReminderFollowUp('in twenty minutes','call mom').seconds,1200);
  assert.equal(parseReminderFollowUp('make it an hour','call mom').message,'call mom');
  assert.equal(parseReminderFollowUp('never mind','call mom'),null);
});

test('repeats a daily reminder a day later, not after the first delay again',()=>{
  let now=0;
  const reminders=createReminders(()=>now);
  reminders.apply({action:'start',message:'wake up',seconds:60,repeat:true,interval:86400});
  now=60_000;
  assert.deepEqual(reminders.advance(),['wake up']);
  assert.equal(reminders.snapshot()[0].deadline,60_000+86_400_000);
});

test('requests about his own files and to-dos go to the model, never to a web search',()=>{
  for (const {text,expect} of jobs) assert.equal(parseCommand(text),null,text+' '+JSON.stringify(expect));
  for (const text of ['look up rent in my files','search for passport on my computer','google the notes in my documents'])
    assert.equal(parseCommand(text),null,text);
  assert.equal(parseCommand('look up the best pasta shape').type,'search');
  assert.equal(parseCommand('search the web for my computer model').type,'search');
});
