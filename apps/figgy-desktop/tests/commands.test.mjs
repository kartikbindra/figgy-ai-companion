import {test} from 'node:test';
import assert from 'node:assert/strict';
import {parseCommand,grammarCommands} from '../renderer/commands.js';

test('routes natural timer requests from the text box and push-to-talk',()=>{
  const phrase="Sure, let's start a Pomodoro session right now for 25 minutes";
  const pomodoro={type:'timer',action:'pomodoro',seconds:1500};
  assert.deepEqual(parseCommand(phrase),pomodoro);
  assert.deepEqual(parseCommand(phrase,{recognized:true,pushToTalk:true}),pomodoro);
  assert.deepEqual(parseCommand(`Figgy, ${phrase}`,{recognized:true}),pomodoro);
  assert.equal(parseCommand(phrase,{recognized:true}),null);
  assert.deepEqual(parseCommand('Could you set a 5-minute timer for me, please?'),
    {type:'timer',action:'start',seconds:300});
  assert.deepEqual(parseCommand('Can you pause my Pomodoro session?'),{type:'timer',action:'pause'});
  assert.deepEqual(parseCommand('How much time is left on my timer?'),{type:'timer',action:'status'});
  assert.equal(parseCommand('What is a Pomodoro session?',{recognized:true,pushToTalk:true}),null);
  assert.equal(parseCommand('Could you start a timer if I asked?'),null);
  assert.equal(parseCommand('call Alex',{recognized:true,pushToTalk:true}),null);
});

test('maps spoken commands to the same settings used by the desktop controls',()=>{
  const routes={
    'Figgy, switch to the First Principles Thinker.':{persona:'first_principles'},
    'Figgy, switch to Unhinged Villain':{persona:'homelander'},
    'Figgy, make yourself mint green':{color:'mint'},
    'Figgy, make yourself red':{color:'coral'},
    'Figgy, put on round glasses':{accessory:'glasses'},
    'Figgy, take off your round glasses':{accessory:'none'},
    'Figgy, use dark theme':{theme:'dark'},
    'Figgy, look thinking':{expression:'thinking'},
    'Figgy, hide captions':{captions:false},
    'Figgy, use hands free':{micMode:'hands free'},
    'Figgy, mute':{speaker:false},
    'Figgy, reduce motion':{motion:false},
    'Figgy, set volume to fifty five percent':{volume:55},
    'Figgy, set speaking speed to 90%':{rate:.9},
    'Figgy, set rate to one point two times':{rate:1.2},
  };
  for(const [phrase,patch] of Object.entries(routes)) assert.deepEqual(parseCommand(phrase),{type:'apply',patch},phrase);
});

test('routes requests that reached chat in the saved desktop conversations',()=>{
  const requests=[
    ["If you start a timer for 2 minutes and remind me when it's over",{type:'timer',action:'start',seconds:120}],
    ['Could you set a timer for half a minute?',{type:'timer',action:'start',seconds:30}],
    ['Can you play some music on my Spotify app?',{type:'musicControl',action:'play'}],
    ['Could you look up meteor showers?',{type:'search',query:'meteor showers?'}],
    ['Would you remind me to stretch in twenty minutes?',{type:'reminder',action:'start',message:'stretch',seconds:1200,repeat:false}],
    ['Could you call Alex, please?',{type:'call',target:'Alex'}],
    ['Can you take a look at my screen?',{type:'screen'}],
  ];
  for (const [input,expected] of requests) {
    assert.deepEqual(parseCommand(input),expected,input);
    assert.deepEqual(parseCommand('Figgy, '+input,{recognized:true}),expected,input);
    assert.equal(parseCommand(input,{recognized:true}),null,input);
  }
  for (const input of ['Is there no Spotify integration in your tools?', 'Do not start a timer for 2 minutes',
    'Can you call Alex if I ask you to?', 'Could you look up something if I asked?', 'How does a timer work?',
    "Let's call it a day", 'If you start a timer for 2 minutes, will it ring?']) {
    assert.equal(parseCommand(input),null,input);
  }
});

test('uses a nearby screen exchange to resolve a reference without treating it as an explicit spoken command',()=>{
  const previous={request:{prompt:'Can you help me find Spotify?'},outputs:{reply:'Can you show me what you see?'}};
  assert.deepEqual(parseCommand("It's on my screen",{previous}),{type:'screen'});
  assert.deepEqual(parseCommand("It's on my screen",{previous,recognized:true,pushToTalk:true}),{type:'screen'});
  assert.equal(parseCommand("It's on my screen",{previous,recognized:true}),null);
  assert.equal(parseCommand("It's on my screen"),null);
});

test('guards fixed commands and avoids interpreting arbitrary chat as settings',()=>{
  assert.equal(parseCommand('put on round glasses'),null);
  assert.equal(parseCommand('Figgy tell me to stop'),null);
  assert.deepEqual(parseCommand('Hey Figgy, stop.'),{type:'stop'});
  assert.deepEqual(parseCommand('Figgy set volume to 101 percent'),{type:'invalidNumber'});
  assert.ok(grammarCommands().every(phrase=>parseCommand(phrase)));
});

test('accepts a past-tense transcription of a spoken personality switch',()=>{
  const phrase='Figgy switched to first principles';
  assert.deepEqual(parseCommand(phrase,{recognized:true}),{type:'apply',patch:{persona:'first_principles'}});
  assert.equal(parseCommand(phrase),null);
});
