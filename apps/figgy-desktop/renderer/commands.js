export const COLORS = Object.freeze({
  coral:'#ed4637', mint:'#54bb94', lavender:'#a286d7', blue:'#619cd9', lemon:'#e7bc45', pink:'#e485a5',
});
export const ACCESSORIES = ['none','glasses','bow tie','star clip','headphones'];
const PERSONAS = {
  'companion':'companion', 'default':'companion', 'dark comedian':'dark_comedian',
  'existentialist':'existentialist', 'first principles thinker':'first_principles',
  'first principles':'first_principles', 'first principle':'first_principles',
  'hopeless romantic':'ted_mosby', 'romantic':'ted_mosby',
  'unhinged villain':'homelander', 'villain':'homelander',
};
const ONES = ['zero','one','two','three','four','five','six','seven','eight','nine','ten','eleven','twelve','thirteen','fourteen','fifteen','sixteen','seventeen','eighteen','nineteen'];
const TENS = ['','','twenty','thirty','forty','fifty','sixty','seventy','eighty','ninety'];
const COLOR_ALIASES = {red:'coral',green:'mint',purple:'lavender',yellow:'lemon'};

export function normalize(text) {
  return text.toLowerCase().replace(/%/g,' percent ').replace(/(?<!\d)\.|\.(?!\d)/g,' ')
    .replace(/[^a-z0-9. ]/g,' ').trim().replace(/\s+/g,' ');
}

function number(text) {
  if (/^\d+(?:\.\d+)?$/.test(text)) return +text;
  const [whole,decimal] = text.split(' point ');
  let value = 0;
  for (const word of whole.split(' ')) {
    if (word === 'and') continue;
    if (word === 'hundred') { value *= 100; continue; }
    const one = ONES.indexOf(word);
    const ten = word ? TENS.indexOf(word) : -1;
    if (one < 0 && ten < 2) return NaN;
    value += one >= 0 ? one : ten * 10;
  }
  if (!decimal) return value;
  const digits = decimal.split(' ').map(word => ONES.indexOf(word));
  return digits.some(digit=>digit<0||digit>9) ? NaN : value + Number('0.'+digits.join(''));
}

const exact = {
  'help':'help','what can i change':'help','show commands':'help',
  'stop':'stop','stop talking':'stop','cancel reply':'stop','repeat':'repeat','say that again':'repeat',
  'new chat':'newChat','start a new chat':'newChat','open settings':'settings','close settings':'close',
  'close commands':'close','turn off the microphone':'micOff','turn off microphone':'micOff',
  'reset my settings':'reset','reset appearance':'resetAppearance',
  'turn left':'turnLeft','turn right':'turnRight','face forward':'faceForward',
  'volume up':'louder','volume down':'quieter',
};
const flags = {
  'show captions':{captions:true}, 'hide captions':{captions:false},
  'show transcript':{transcript:true}, 'hide transcript':{transcript:false},
  'mute':{speaker:false}, 'unmute':{speaker:true},
  'turn speaker off':{speaker:false}, 'turn speaker on':{speaker:true},
  'reduce motion':{motion:false}, 'enable motion':{motion:true},
  'turn memory on':{memory:true}, 'turn memory off':{memory:false},
  'use hands free':{micMode:'hands free'}, 'use push to talk':{micMode:'push to talk'},
  'take off your accessories':{accessory:'none'}, 'remove accessories':{accessory:'none'},
};
const apply = patch => ({type:'apply',patch});

const timerCommands = {
  'start a pomodoro':'pomodoro', 'start pomodoro':'pomodoro', 'pomodoro':'pomodoro',
  'pause timer':'pause', 'pause the timer':'pause', 'resume timer':'resume', 'resume the timer':'resume',
  'cancel timer':'cancel', 'cancel the timer':'cancel', 'stop timer':'cancel', 'stop the timer':'cancel',
  'timer status':'status', 'how much time is left':'status',
};

function timerDuration(text) {
  let seconds=0;
  let previousUnit=Infinity;
  let remaining=text;
  while (remaining) {
    const component=remaining.match(/^(.+?) (hours?|minutes?|mins?|seconds?|secs?)(?: |$)/);
    if (!component) return NaN;
    const unit=component[2].startsWith('h')?3600:component[2].startsWith('m')?60:1;
    const value=number(component[1]);
    if (!Number.isFinite(value)||unit>=previousUnit) return NaN;
    seconds+=value*unit;
    previousUnit=unit;
    remaining=remaining.slice(component[0].length).replace(/^and /,'');
  }
  return Math.round(seconds);
}

export function parseToolCommand(text) {
  const wakeWord = /^(?:hey\s+)?(?:figgy|figgie|figi)[,\s]+/i;
  const addressed = wakeWord.test(text.trim());
  const input = text.trim().replace(wakeWord,'').replace(/^please\s+/i,'');
  const phrase = normalize(input);
  if (/^(?:check|test) (?:my )?journal connection$/.test(phrase)) return {type:'journalStatus'};
  const journal = input.match(/^(?:save|log|add|record)\s+(?:(?:my|a|this|today['’]s)\s+)?(?:(?:daily )?progress|(?:journal )?entry|thought|reflection)(?=\s)/i);
  const destination = journal && input.slice(journal[0].length)
    .match(/^\s+(?:to|in|into|on)\s+(?:(?:my|the)\s+)?(journal|mindset\s+vault)(?=$|[\s:,.!?–—-])\s*(?:[:,.!?–—-]\s*)?/i);
  if (destination) {
    const kind = normalize(destination[1]) === 'mindset vault' ? 'thought' : 'progress';
    return {type:'journal',kind,content:input.slice(journal[0].length+destination[0].length).trim()};
  }
  if (['list reminders','show reminders'].includes(phrase)) return {type:'reminder',action:'list'};
  const cancelReminder=phrase.match(/^(?:cancel|stop|remove) reminder (.+)$/);
  if(cancelReminder) {
    const id=number(cancelReminder[1]);
    return Number.isSafeInteger(id)&&id>0 ? {type:'reminder',action:'cancel',id} : {type:'invalidReminder'};
  }
  const reminder=input.match(/^remind me to\s+(.{1,160}?)\s+in\s+(.+?)(\s+and repeat)?[.!?]?$/i);
  if(reminder) {
    const seconds=timerDuration(normalize(reminder[2]));
    if (/[-−]\s*\d/.test(reminder[2])||!Number.isSafeInteger(seconds)||seconds<1||seconds>86400) return {type:'invalidReminder'};
    return {type:'reminder',action:'start',message:reminder[1],seconds,repeat:Boolean(reminder[3])};
  }
  if (Object.hasOwn(timerCommands,phrase)) return {type:'timer',action:timerCommands[phrase]};
  const duration = phrase.match(/^(?:set|start) (?:a |the )?(timer|pomodoro)(?: (?:for )?(.+))?$/);
  const namedDuration = phrase.match(/^(?:set|start) (?:a )?(.+) timer$/);
  if (duration||namedDuration) {
    const seconds = timerDuration(duration ? duration[2]??'' : namedDuration[1]);
    if (/[-−]\s*\d/.test(input)||!Number.isSafeInteger(seconds)||seconds<1||seconds>86400) return {type:'invalidTimer'};
    return {type:'timer',action:duration?.[1]==='pomodoro'?'pomodoro':'start',seconds};
  }
  if (/^(?:what s|what is|describe what s|describe what is) on my screen$/.test(phrase)) return {type:'screen'};
  const search = input.match(/^(?:search (?:the )?web(?: for)?|look up)\s+(.+)$/i);
  if (search) return {type:'search',query:search[1].trim()};
  const claim = input.match(/^(?:fact[ -]check|verify(?: the claim)?)\s+(.+)$/i);
  if (claim) return {type:'search',query:claim[1].trim(),factCheck:true};
  const spotify = input.match(/^(?:play|find|search for)\s+(.+?)\s+on spotify[.!?]?$/i);
  const mood = input.match(/^play\s+something\s+(.+?)[.!?]?$/i);
  if (spotify||mood) {
    const query = (spotify?.[1]??mood[1]).replace(/^['“"]|['”"]$/g,'').trim();
    return {type:'music',query:mood&&!spotify?`${query} playlist`:query};
  }
  const playback = phrase.match(/^(play|resume|pause|next|skip|change|previous)(?: (?:the )?(?:music|song|track|spotify))?$/);
  if (playback&&(addressed||phrase.includes(' '))) {
    const action = {resume:'play',skip:'next',change:'next'}[playback[1]]??playback[1];
    return {type:'musicControl',action};
  }
  const call = input.match(/^call\s+(.+?)\s*[.!?]?$/i);
  if (call&&!/^(?:me|it|this|that|yourself)(?:\s|$)/i.test(call[1])) return {type:'call',target:call[1].trim()};
  return null;
}

export function parseCommand(text, {recognized = false} = {}) {
  const hasWakeWord = /^(?:hey )?(?:figgy|figgie|figi) /.test(normalize(text));
  const tool = parseToolCommand(text);
  if (tool && (!recognized||hasWakeWord)) return tool;
  if (tool?.type==='journal'||tool?.type==='journalStatus') return {type:'journalWakeWord'};
  const phrase = normalize(text).match(/^(?:hey )?(?:figgy|figgie|figi) (.+)$/)?.[1].replace(/^please /,'');
  if (!phrase) return null;
  const spoken = recognized ? phrase.replace(/^switched to /, 'switch to ') : phrase;
  if (Object.hasOwn(exact,spoken)) return {type:exact[spoken]};
  if (Object.hasOwn(flags,spoken)) return apply(flags[spoken]);
  const persona = spoken.match(/^(?:switch to|be|change personality to|use personality) (?:the )?(.+?)(?: mode)?$/)?.[1];
  if (Object.hasOwn(PERSONAS,persona)) return apply({persona:PERSONAS[persona]});
  const color = spoken.match(/^(?:make yourself|make figgy|change your color to|set color to) (?:a )?([a-z]+)(?: green| red| purple| yellow| blue)?$/)?.[1];
  if (Object.hasOwn(COLORS,color)||Object.hasOwn(COLOR_ALIASES,color)) return apply({color:COLOR_ALIASES[color]||color});
  const accessory = spoken.match(/^(?:put on|wear|add) (?:a |your )?(?:round )?(.+)$/)?.[1];
  if (ACCESSORIES.includes(accessory) && accessory!=='none') return apply({accessory});
  if (/^(?:remove|take off) (?:your |the )?(?:round )?(?:glasses|bow tie|star clip|headphones)$/.test(spoken)) return apply({accessory:'none'});
  const theme = spoken.match(/^(?:use|set theme to) (light|dark|system)(?: mode| theme)?$/)?.[1];
  if (theme) return apply({theme});
  const expression = spoken.match(/^(?:look|set expression to) (auto|idle|listening|thinking|speaking)$/)?.[1];
  if (expression) return apply({expression});
  const level = spoken.match(/^set (?:your )?(volume|speaking speed|speed|rate) to (.+?)( percent| times)?$/);
  if (level) {
    const measured = number(level[2]);
    const volume = level[1]==='volume';
    const value = volume ? measured : level[3]===' percent' || measured>2.5 ? measured/100 : measured;
    const valid = volume ? Number.isInteger(value)&&value>=0&&value<=100 : value>=.75&&value<=2.5;
    return valid ? apply({[volume?'volume':'rate']:value}) : {type:'invalidNumber'};
  }
  return null;
}

export function grammarCommands() {
  return [...Object.keys(exact),...Object.keys(flags),...Object.keys(timerCommands),
    'what is on my screen','pause music','resume music','next track','previous track','list reminders','check journal connection',
    ...Object.keys(PERSONAS).map(name=>'switch to '+name),
    ...Object.keys(COLORS).map(name=>'make yourself '+name),
    ...ACCESSORIES.filter(name=>name!=='none').map(name=>'put on '+name),
    ...['light','dark','system'].map(name=>'use '+name+' theme'),
    ...['auto','idle','listening','thinking','speaking'].map(name=>'set expression to '+name),
  ].map(phrase=>'Figgy '+phrase);
}
