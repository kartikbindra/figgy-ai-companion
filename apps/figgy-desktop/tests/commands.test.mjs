import {test} from 'node:test';
import assert from 'node:assert/strict';
import {parseCommand,grammarCommands} from '../renderer/commands.js';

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
