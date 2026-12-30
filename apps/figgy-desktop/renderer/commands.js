export const COLORS = Object.freeze({
  coral:'#ed4637', mint:'#54bb94', lavender:'#a286d7', blue:'#619cd9', lemon:'#e7bc45', pink:'#e485a5',
});
export const ACCESSORIES = ['none','glasses','bow tie','star clip','headphones'];
const ONES = ['zero','one','two','three','four','five','six','seven','eight','nine','ten','eleven','twelve','thirteen','fourteen','fifteen','sixteen','seventeen','eighteen','nineteen'];
const TENS = ['','','twenty','thirty','forty','fifty','sixty','seventy','eighty','ninety'];
const COLOR_ALIASES = {red:'coral',green:'mint',purple:'lavender',yellow:'lemon'};

const WAKE_WORD = /^(?:hey\s+)?(?:figgy|figgie|figi)[,\s]+/i;
const PUSH_TO_TALK_TOOLS = new Set(['timer','timerDuration','invalidTimer','reminder','reminderTime','invalidReminder',
  'search','music','musicControl','screen']);

// "Look up the rent in my files" is for the files on this computer, never for the web.
const ON_THIS_COMPUTER = /\b(?:my|the|this) (?:[\w-]+ ){0,3}(?:files?|folders?|documents|downloads|desktop|computer|laptop|to-?do(?:s| list)?)\b/i;

export function hasWakeWord(text) {
  return WAKE_WORD.test(text.trim());
}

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
  'new chat':'newChat','start a new chat':'newChat','open settings':'settings','open my journal':'journalOpen','open the journal':'journalOpen','show my journal':'journalOpen','show me my journal':'journalOpen','pet mode':'pet','become a pet':'pet','open the window':'window','close settings':'close',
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
  'start a pomodoro':'pomodoro', 'start a pomodoro session':'pomodoro', 'start pomodoro':'pomodoro', 'pomodoro':'pomodoro',
  'pause timer':'pause', 'pause the timer':'pause', 'pause the pomodoro':'pause',
  'resume timer':'resume', 'resume the timer':'resume', 'resume the pomodoro':'resume',
  'cancel timer':'cancel', 'cancel the timer':'cancel', 'stop timer':'cancel', 'stop the timer':'cancel',
  'timer status':'status', 'how much time is left':'status',
};
const phraseQuantities = new Map([['a',1],['an',1],['half a',.5],['half an',.5]]);

function timerDuration(text) {
  let seconds=0;
  let previousUnit=Infinity;
  let remaining=text;
  while (remaining) {
    const component=remaining.match(/^(.+?) (hours?|minutes?|mins?|seconds?|secs?)(?: |$)/);
    if (!component) return NaN;
    const unit=component[2].startsWith('h')?3600:component[2].startsWith('m')?60:1;
    const quantity=component[1];
    const value=phraseQuantities.get(quantity)??number(quantity);
    if (!Number.isFinite(value)||unit>=previousUnit) return NaN;
    seconds+=value*unit;
    previousUnit=unit;
    remaining=remaining.slice(component[0].length).replace(/^and /,'');
  }
  return Math.round(seconds);
}

const UNIT = String.raw`(?:hours?|hrs?|h|minutes?|mins?|m|seconds?|secs?|s)`;
const QUANTITY = String.raw`(?:\d+(?:\.\d+)?|half an?|an?|(?:a )?couple(?: of)?|(?:${[...ONES,...TENS.filter(Boolean),'hundred'].join('|')})(?:[ -](?:and[ -])?(?:${[...ONES,...TENS.filter(Boolean),'hundred'].join('|')}))*)`;
const DURATION = String.raw`(?:(?:a )?quarter (?:of an )?hour|${QUANTITY}[ -]?${UNIT}(?: and a half)?\b(?:,? (?:and )?${QUANTITY}[ -]?${UNIT}\b)*)`;
const HOUR = String.raw`(?:\d{1,2}|${ONES.slice(1,13).join('|')})`;
const CLOCK = String.raw`(?:noon|midnight|${HOUR}(?::[0-5]\d)? ?(?:[ap]\.?m\b\.?|o['’]?clock)|\d{1,2}:[0-5]\d)(?: (?:today|tonight|tomorrow))?`;
const WHEN = String.raw`(?:(?:in|after|for) ${DURATION}(?: from now)?|${DURATION} from now|(?:tomorrow )?(?:at|by|around) (?:${CLOCK}|${HOUR}\b(?! ?${UNIT}\b)(?: (?:today|tonight|tomorrow))?)|${CLOCK})`;
const MAX_SECONDS = 86400;

function durationSeconds(text) {
  const phrase = normalize(text)
    .replace(/^(?:in|after|for) /,'').replace(/ from now$/,'')
    .replace(/\b(\d+(?:\.\d+)?) ?(h|hrs?|m|s)\b/g,(_,value,unit)=>value+' '+({h:'hour',hr:'hour',hrs:'hours',m:'minute',s:'second'})[unit])
    .replace(/\b(\d+(?:\.\d+)?)(?=mins?\b|secs?\b|hours?\b|minutes?\b|seconds?\b)/g,'$1 ')
    .replace(/\b(?:a )?quarter (?:of an )?hour\b/g,'15 minutes')
    .replace(/\b(?:a )?couple(?: of)?\b/g,'2')
    .replace(/\b(\S+) hours? and a half\b/g,(_,value)=>(value==='an'||value==='a'?'1':value)+' hours 30 minutes')
    .replace(/\b(\S+) minutes? and a half\b/g,(_,value)=>(value==='an'||value==='a'?'1':value)+' minutes 30 seconds')
    .replace(/\bhrs?\b/g,'hours');
  return timerDuration(phrase);
}

// Reminders and timers accept a duration or the next occurrence of a clock time within a day.
export function whenToSeconds(text, now = new Date()) {
  const value = text.trim().toLowerCase().replace(/[.!?,]+$/,'');
  const duration = durationSeconds(value);
  if (Number.isFinite(duration)) return duration;
  const clock = value.replace(/^(?:tomorrow )?(?:at|by|around) /,match=>match.startsWith('tomorrow')?'tomorrow ':'');
  const tomorrow = /\btomorrow\b/.test(clock), tonight = /\btonight\b/.test(clock);
  const time = clock.replace(/\b(?:today|tonight|tomorrow)\b/g,'').trim();
  const parts = time.match(/^([a-z]+|\d{1,2})(?::([0-5]\d))? ?(?:([ap])\.?m\.?|o['’]?clock)?$/);
  if (!parts) return NaN;
  let hour = parts[1]==='noon'?12:parts[1]==='midnight'?0:number(parts[1]);
  const exact = ['noon','midnight'].includes(parts[1])||Boolean(parts[3])||hour>12||hour===0;
  if (!Number.isInteger(hour)||hour>23||(parts[3]&&(hour<1||hour>12))) return NaN;
  if (parts[3]) hour = hour%12+(parts[3]==='p'?12:0);
  else if (tonight&&hour<12&&!exact) hour += 12;
  const target = new Date(now);
  target.setHours(hour,Number(parts[2]??0),0,0);
  if (tomorrow) target.setDate(target.getDate()+1);
  else while (target<=now) {
    if (exact||tonight) target.setDate(target.getDate()+1);
    else target.setHours(target.getHours()+12);
  }
  return Math.round((target-now)/1000);
}

const validSeconds = seconds => Number.isSafeInteger(seconds)&&seconds>=1&&seconds<=MAX_SECONDS;

function phraseTime(text) {
  const found = text.match(new RegExp(String.raw`(?<![\w-])(?:${WHEN}|${DURATION})(?![\w-])`,'i'));
  return found ? found[0] : null;
}

function startReminder(message, when, repeat=false) {
  const task = message.trim().replace(/^(?:to|about|that) /i,'').replace(/[\s,.!?]+$/,'');
  if (!task||task.length>160) return null;
  if (!when) return {type:'reminderTime',message:task};
  const seconds = whenToSeconds(when);
  if (!validSeconds(seconds)) return {type:'invalidReminder'};
  // A repeating clock time comes round daily, however soon the first one is.
  const daily = repeat&&!Number.isFinite(durationSeconds(when));
  return {type:'reminder',action:'start',message:task,seconds,repeat,...(daily?{interval:MAX_SECONDS}:{})};
}

export function parseReminderFollowUp(input, message) {
  const text = input.replace(WAKE_WORD,'').trim().replace(/^(?:make it|let['’]?s say|say|maybe|um+|uh+)[, ]+/i,'').replace(/[.!?]+$/,'');
  if (/[-−]\s*\d/.test(text)||!new RegExp(`^(?:${WHEN}|${DURATION}|${HOUR})$`,'i').test(text)) return null;
  const seconds = whenToSeconds(text);
  return validSeconds(seconds) ? {type:'reminder',action:'start',message,seconds,repeat:false} : null;
}

// Common indirect phrasing. Anything looser goes to the model as a tool request.
function parseIndirect(input) {
  if (/[-−]\s*\d+\s*(?:h|m|s)/i.test(input)) return null;
  const text = input.replace(/[.!?]+$/,'').replace(/,? (?:please|for me|thanks|thank you)$/i,'').trim();
  const match = pattern => text.match(new RegExp(`^${pattern}$`,'i'));
  let found = match(`(?:(?:set|start|give me|put on|run|make) )?(?:an? |the |my )?(?:timer|countdown|alarm)(?: (?:for|of|to|in|at))? (${DURATION}|${CLOCK}|\\d{1,3})`)
    ??match(`(?:(?:set|start|give me|put on|run|make) )?(?:an? )?(${DURATION})[ -](?:timer|countdown|alarm)`)
    ??match(`(?:time me|count ?down|wake me(?: up)?)(?: (?:for|in|from|at))? (${DURATION}|${CLOCK})`);
  if (found) {
    const seconds = /^\d+$/.test(found[1]) ? Number(found[1])*60 : whenToSeconds(found[1]);
    return validSeconds(seconds) ? {type:'timer',action:'start',seconds} : {type:'invalidTimer'};
  }
  found = match("(?:(?:ok(?:ay)?|right|alright)[, ]+)?(?:i['’]m back[,. ]+)?(?:carry on|continue|keep going|go on) with (?:the |my )?(?:timer|countdown|pomodoro)");
  if (found) return {type:'timer',action:'resume'};
  if (match("(?:not|i (?:hate|don['’]t like)) this (?:track|song|one),? (?:give me |play |put on )?(?:another|something else|a different)(?: (?:one|track|song))?")) return {type:'musicControl',action:'next'};
  if (match('(?:is|was) it (?:actually |really )?true (?:that )?.+')||match("(?:is it|isn['’]t it) a myth that .+"))
    return {type:'search',query:text.replace(/^(?:is|was) it (?:actually |really )?true (?:that )?|^(?:is it|isn['’]t it) a myth that /i,''),factCheck:true};
  found = match(`(?:remind|ping|nudge|alert) me (?:again )?(${WHEN}) (?:to|about|that) (.+)`);
  if (found) return startReminder(found[2],found[1]);
  found = match(`(${WHEN}),? (?:remind|ping|nudge|alert) me (?:to|about|that) (.+)`);
  if (found) return startReminder(found[2],found[1]);
  found = match(`every (${DURATION}|hour|minute),? remind me to (.+)`)??match(`remind me every (${DURATION}|hour|minute) to (.+)`);
  if (found) return startReminder(found[2],/^(?:hour|minute)$/i.test(found[1])?'1 '+found[1]:found[1],true);
  found = match(`remind me to (.+?) every (${DURATION}|hour|minute)`);
  if (found) return startReminder(found[1],/^(?:hour|minute)$/i.test(found[2])?'1 '+found[2]:found[2],true);
  found = match(`(?:remind me (?:to|about)|(?:don['’]?t|do not) let me forget(?: to| about)?|make sure I (?:don['’]?t forget to|remember to)) (.+?)(?:,? (${WHEN}))?`);
  if (found) return startReminder(found[1],found[2]);
  found = match('(?:google|search for|search up|look up|web search) (.+)')??match('(?:search|look) (.+) up');
  if (found&&!/ on (?:my |the )?spotify$/i.test(found[1])&&!ON_THIS_COMPUTER.test(text)) return {type:'search',query:found[1]};
  if (match('(?:skip|next)(?: (?:this|that|the))? (?:song|track|one)')||match('skip (?:this|that|it)')||/[,.;!] *next(?: one| song| track)?$/i.test(text)) return {type:'musicControl',action:'next'};
  if (match('(?:stop|pause|kill|turn off|shut off) (?:the |this |that |my )?(?:music|song|spotify|playlist)')||match('turn (?:the |this |that )?(?:music|song) off')||match('(?:enough|done) with (?:the |this )?(?:music|song|playlist)'))
    return {type:'musicControl',action:'pause'};
  if (match('(?:unpause|continue|resume)(?: (?:the |my )?(?:music|song|playlist|spotify))')||match('(?:play|put on) (?:some |the |my )?(?:music|tunes|spotify)')||match('(?:bring|turn|put) (?:the |my )?(?:music|song|playlist) back(?: on)?'))
    return {type:'musicControl',action:'play'};
  if (match('(?:go back|play|back to) (?:a song|(?:to )?the (?:last|previous) (?:song|track|one))(?: again)?')) return {type:'musicControl',action:'previous'};
  found = match("(?:play|put on|i (?:want|wanna|need) (?:to )?(?:listen to|hear))(?: me)?(?: some| a bit of| the song)? (.+)");
  if (found&&!/^(?:with|along|dead|dumb|nice|fair|it|that|this|a (?:game|part|role|joke|trick)|games?|chess|cricket|football|the (?:devil|victim|fool|game|part)|devil|god|your|a brave|some clothes|clothes|weight|pants|shoes|makeup|me\b|(?:your |the )?(?:round )?(?:glasses|bow tie|star clip|headphones)$)/i.test(found[1]))
    return {type:'music',query:found[1].replace(/ (?:on|in|from) (?:my |the )?spotify(?: app)?$/i,'').replace(/^['“"]|['”"]$/g,'').trim()};
  if (match("(?:can you see|read|look at|check out|explain|what['’]s this on) (?:what['’]s on )?(?:my|the) screen")||match('what am i looking at(?: here| right now)?'))
    return {type:'screen'};
  found = input.match(/^(?:note to self|jot (?:this |that )?down|write (?:this|that) down|make a note|take a note|note (?:this|that) down)\s*[,:.–—-]?\s+(?:that\s+)?([\s\S]+)$/i);
  found = found??input.match(/^save (?:an?|this|my) (?:thought|idea)(?:\s*[,:.–—-]\s*|\s+)(?:that\s+)?([\s\S]+)$/i);
  if (found&&!/^(?:for|about|of|to|in|into)\b/i.test(found[1])) return {type:'journal',kind:'thought',content:found[1].trim(),review:true};
  found = input.match(/^(?:journal this|(?:put|log|write|add) (?:this |that )?(?:in|into|to) (?:my |the )?journal(?: that)?|(?:dear|new) (?:diary|journal)(?: entry)?)\s*[,:.–—-]?\s+(?:that\s+)?([\s\S]+)$/i);
  if (found) return DETAILED.test(input) ? null : {type:'journal',kind:'progress',content:found[1].trim(),review:true};
  found = input.match(/^log that (i\b[\s\S]+)$/i);
  if (found) return DETAILED.test(input) ? null : {type:'journal',kind:'progress',content:found[1].trim(),review:true};
  found = match('(?:dial|ring|ring up|call up) (.+)')??match('give (.+?) a (?:call|ring)')??match('get (.+?) on the phone');
  if (found&&!/^(?:me|it|this|that|yourself|us)$/i.test(found[1])) return {type:'call',target:found[1]};
  return null;
}

const words = text => new Set(normalize(text).split(' ').filter(word=>word.length>2));
function sharesWord(value, text) {
  const phrase = words(text);
  return [...words(value)].some(word=>phrase.has(word));
}

// The model likes to write an insult into the note. So the note is what the user said, whenever that can be cut out of the request.
const NOTE_REQUEST = /^(?:please\s+)?(?:(?:can|could|would|will)\s+you\s+)?(?:save|log|add|record|note|write|jot|put|keep|store|stick)\b(?:\s+(?:down|this|that|it|a|an|my|the|new|quick|journal|diary|mindset|vault|thought|idea|note|entry|progress|in|into|to|as))*?(?:\s*[,:.–—-]\s*|\s+(?:that|down)\s+(?!(?:that|down|to|in|into|for|please)\b))(?=\S*\w)/i;
function noteText(proposed, text) {
  const input = text.trim().replace(WAKE_WORD,'');
  const own = input.replace(NOTE_REQUEST,'');
  if (own!==input) return own;
  if (!sharesWord(proposed,text)) return '';
  const phrase = words(text), said = [...words(proposed)];
  return said.filter(word=>phrase.has(word)).length*3>=said.length*2 ? proposed : input;
}

// The model only proposes. Times come from the user's words, and names or notes must echo them.
export function commandFromTool(call, text) {
  const values = call?.arguments&&typeof call.arguments==='object' ? call.arguments : {};
  const read = key => ['string','number'].includes(typeof values[key]) ? String(values[key]).trim().slice(0,2000) : '';
  const when = phraseTime(text);
  const action = read('action').toLowerCase();
  switch (call?.name) {
    case 'timer': {
      if (['pause','resume','cancel','status'].includes(action)) return {type:'timer',action};
      if (action!=='start') return null;
      if (!when) return {type:'timerDuration'};
      const seconds = whenToSeconds(when);
      return validSeconds(seconds) ? {type:'timer',action:'start',seconds} : {type:'invalidTimer'};
    }
    case 'pomodoro': {
      if (!when) return {type:'timer',action:'pomodoro'};
      const seconds = whenToSeconds(when);
      return validSeconds(seconds) ? {type:'timer',action:'pomodoro',seconds} : {type:'invalidTimer'};
    }
    case 'reminder': {
      if (action==='list') return {type:'reminder',action:'list'};
      if (action==='cancel') {
        const id = number(normalize(read('id')));
        const named = Number.isSafeInteger(id)&&id>0&&new RegExp(`\\b(?:${id}|${ONES[id]??id})\\b`,'i').test(text);
        return named ? {type:'reminder',action:'cancel',id} : {type:'reminder',action:'list'};
      }
      const task = read('task');
      if (!task||!sharesWord(task,text)) return null;
      const every = text.match(/\bevery (half )?(hour|minute)\b/i);
      return startReminder(task,when??(every?(every[1]?'half an ':'1 ')+every[2]:null),/\b(?:every|repeat|each|keep reminding)\b/i.test(text)&&read('repeat')!=='no');
    }
    case 'web_search': return read('query') ? {type:'search',query:read('query').slice(0,400)} : null;
    case 'fact_check': return read('claim') ? {type:'search',query:read('claim').slice(0,400),factCheck:true} : null;
    case 'play_music':
      if (/^(?:the )?(?:next|another|something else|a different)(?: (?:one|song|track))?$/i.test(read('query'))) return {type:'musicControl',action:'next'};
      return read('query') ? {type:'music',query:read('query').slice(0,200)} : {type:'musicControl',action:'play'};
    case 'music_control': return Object.hasOwn({play:1,pause:1,next:1,previous:1},action) ? {type:'musicControl',action} : null;
    case 'look_at_screen': return {type:'screen'};
    case 'save_note': {
      const content = noteText(read('text'),text);
      if (!content) return null;
      return {type:'journal',kind:/vault/i.test(read('destination'))?'thought':'progress',content,review:true};
    }
    case 'phone_call': {
      const target = read('who');
      return target&&normalize(text).includes(normalize(target))&&!/^(?:me|it|him|her|them|someone)$/i.test(target)
        ? {type:'call',target:target.slice(0,120)} : null;
    }
  }
  return null;
}

// Without the wake word, a phrase message may only reach the tools push-to-talk already allows.
export function allowSpoken(command) {
  if (command.type==='journal') return {type:'journalWakeWord'};
  return PUSH_TO_TALK_TOOLS.has(command.type) ? command : null;
}

export function parseTimerFollowUp(input) {
  const phrase=normalize(input.replace(WAKE_WORD,'')).replace(/^(?:make it |for )/,'');
  if (/[-−]\s*\d/.test(input)||!/^[a-z\d. ]+ (?:hours?|minutes?|mins?|seconds?|secs?)$/.test(phrase)) return null;
  const seconds=timerDuration(phrase);
  return Number.isSafeInteger(seconds)&&seconds>=1&&seconds<=86400
    ? {type:'timer',action:'start',seconds} : null;
}

function parseTimerCommand(phrase, input) {
  const request = phrase.replace(/^(?:yes|sure|okay|ok|yeah) /,'')
    .replace(/^please /,'')
    .replace(/^(?:(?:can|could|would|will) (?:you|we) |let (?:s|us) )/,'')
    .replace(/^please | (?:for me )?please$| for me$/g,'')
    .replace(/ (?:right )?now(?= for |$)/,'');
  if (Object.hasOwn(timerCommands,request)) return {type:'timer',action:timerCommands[request]};
  const control = request.match(/^(pause|resume|cancel|stop) (?:(?:my|the) )?(?:timer|pomodoro(?: session)?)$/);
  if (control) return {type:'timer',action:control[1]==='stop'?'cancel':control[1]};
  if (/^how much time (?:is )?left (?:on|in) (?:(?:my|the) )?(?:timer|pomodoro(?: session)?)$/.test(request))
    return {type:'timer',action:'status'};

  const target = request.match(/^(?:set|start|begin|run) (?:(?:a|the|my) )?(timer|pomodoro(?: session)?)(?: (?:for |to )?(.+))?$/);
  const named = !target&&request.match(/^(?:set|start|begin|run) (?:a )?(.+) (timer|pomodoro(?: session)?)$/);
  if (!target&&!named) return null;
  const kind = target?target[1]:named[2];
  const duration = target?target[2]:named[1];
  const action = kind==='timer'?'start':'pomodoro';
  if (!duration) return action==='pomodoro'?{type:'timer',action}:{type:'timerDuration'};
  if (!/\b(?:hours?|minutes?|mins?|seconds?|secs?|days?|weeks?)$/.test(duration)) return null;
  const seconds = timerDuration(duration);
  if (/[-−]\s*\d/.test(input)||!Number.isSafeInteger(seconds)||seconds<1||seconds>86400) return {type:'invalidTimer'};
  return {type:'timer',action,seconds};
}

// A note with a day or a tag needs a job. Saving it as plain text would lose them. services/agent/journal.py has the same rule.
const DETAILED = /\btag(?:s|ged)?\b|\bscore\b|\b(?:(?:journal|diary|entry) on|for|under|dated) (?:(?:last |the day before )?(?:yesterday|(?:mon|tues|wednes|thurs|fri|satur|sun)day)|\d)/i;

export function parseToolCommand(text, previous) {
  const addressed = hasWakeWord(text);
  const input = text.trim().replace(WAKE_WORD,'')
    .replace(/^(?:yes|sure|okay|ok|yeah)[,\s]+(?=(?:please\s+)?(?:(?:can|could|would|will)\s+you\b|let['’]s\b|set\b|start\b))/i,'')
    .replace(/^(?:please\s+)?(?:(?:can|could|would|will)\s+you\s+|(?:i['’]d|i would)\s+like\s+you\s+to\s+)/i,'')
    .replace(/^please\s+/i,'');
  const phrase = normalize(input);
  if (/\b(?:if i asked|if i wanted you to)$/.test(phrase)) return null;
  if (/^(?:check|test) (?:my )?journal connection$/.test(phrase)) return {type:'journalStatus'};
  const journal = input.match(/^(?:save|log|add|record)\s+(?:(?:my|a|this|today['’]s)\s+)?(?:(?:daily )?progress|(?:journal )?entry|thought|reflection)(?=\s)/i);
  const destination = journal && input.slice(journal[0].length)
    .match(/^\s+(?:to|in|into|on)\s+(?:(?:my|the)\s+)?(journal|mindset\s+vault)(?=$|[\s:,.!?–—-])\s*(?:[:,.!?–—-]\s*)?/i);
  if (destination&&!DETAILED.test(input)) {
    const kind = normalize(destination[1]) === 'mindset vault' ? 'thought' : 'progress';
    return {type:'journal',kind,content:input.slice(journal[0].length+destination[0].length).trim()};
  }
  const note=input.match(/^(?:save|log|add|record)\s+(?:this\s+)?(?:in|to|into)\s+(?:(?:my|the)\s+)?(journal|mindset\s+vault)\s*[:.]\s*([\s\S]+)$/i);
  if (note) return {type:'journal',kind:normalize(note[1])==='journal'?'progress':'thought',content:note[2],review:true};
  if (/^(?:list|show)(?: me)?(?: my| the| all)? reminders$/.test(phrase)) return {type:'reminder',action:'list'};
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
  const timerRequest=input.match(/^(?:if you )?((?:set|start|begin|run) (?:a |the |my )?timer for .+?) and (?:remind|notify|tell|alert) me when (?:it(?:['’]s| is) (?:over|done)|it (?:ends|finishes|goes off))[.!?]?$/i);
  const timer = timerRequest ? parseTimerCommand(normalize(timerRequest[1]),timerRequest[1]) : parseTimerCommand(phrase,input);
  if (timer) return timer;
  if (/^(?:(?:what s|what is|describe what s|describe what is) on|(?:look at|describe|see|check|take a look at)) my screen$/.test(phrase)) return {type:'screen'};
  if (/^(?:it s|it is|that s|that is|it should be) on my screen(?: now)?$/.test(phrase)
      && /\b(?:screen|spotify|screenshot)\b/i.test(previous?.request?.prompt??'')
      && /\b(?:see|screen|show|screenshot)\b/i.test(previous?.outputs?.reply??'')) return {type:'screen'};
  const search = input.match(/^(?:search (?:the )?(?:web|internet)(?: for)?|look up|find (?:me )?(?:online|on the web))\s+(.+)$/i);
  if (search&&(/^search/i.test(input)||!ON_THIS_COMPUTER.test(input))) return {type:'search',query:search[1].trim()};
  const claim = input.match(/^(?:fact[ -]check|verify(?: the claim)?)\s+(.+)$/i);
  if (claim) return {type:'search',query:claim[1].trim(),factCheck:true};
  if (/^play (?:some |the |my )?music on (?:my |the )?spotify(?: app)?$/.test(phrase))
    return {type:'musicControl',action:'play'};
  const spotify = input.match(/^(?:play|find|search for)\s+(.+?)\s+on (?:my |the )?spotify(?: app)?[.!?]?$/i);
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
  const call = input.replace(/,?\s+please[.!?]?$/i,'').match(/^(?:call|phone)\s+(.+?)\s*[.!?]?$/i);
  if (call&&!/^(?:me|it|this|that|yourself)(?:\s|$)/i.test(call[1])
      && !/\s(?:if|when|unless|after|before)\s/i.test(call[1])) return {type:'call',target:call[1].trim()};
  return parseIndirect(input);
}

export function parseCommand(text, {recognized = false, pushToTalk = false, previous} = {}) {
  const addressed = hasWakeWord(text);
  const tool = parseToolCommand(text,previous);
  if (tool && (!recognized||addressed)) return tool;
  if (pushToTalk&&PUSH_TO_TALK_TOOLS.has(tool?.type)) return tool;
  if (tool?.type==='journal'||tool?.type==='journalStatus') return {type:'journalWakeWord'};
  const phrase = normalize(text).match(/^(?:hey )?(?:figgy|figgie|figi) (.+)$/)?.[1].replace(/^please /,'');
  if (!phrase) return null;
  if (Object.hasOwn(exact,phrase)) return {type:exact[phrase]};
  if (Object.hasOwn(flags,phrase)) return apply(flags[phrase]);
  const color = phrase.match(/^(?:make yourself|make figgy|change your color to|set color to) (?:a )?([a-z]+)(?: green| red| purple| yellow| blue)?$/)?.[1];
  if (Object.hasOwn(COLORS,color)||Object.hasOwn(COLOR_ALIASES,color)) return apply({color:COLOR_ALIASES[color]||color});
  const accessory = phrase.match(/^(?:put on|wear|add) (?:a |your )?(?:round )?(.+)$/)?.[1];
  if (ACCESSORIES.includes(accessory) && accessory!=='none') return apply({accessory});
  if (/^(?:remove|take off) (?:your |the )?(?:round )?(?:glasses|bow tie|star clip|headphones)$/.test(phrase)) return apply({accessory:'none'});
  const theme = phrase.match(/^(?:use|set theme to) (light|dark|system)(?: mode| theme)?$/)?.[1];
  if (theme) return apply({theme});
  const expression = phrase.match(/^(?:look|set expression to) (auto|idle|listening|thinking|speaking)$/)?.[1];
  if (expression) return apply({expression});
  const level = phrase.match(/^set (?:your )?(volume|speaking speed|speed|rate) to (.+?)( percent| times)?$/);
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
    ...Object.keys(COLORS).map(name=>'make yourself '+name),
    ...ACCESSORIES.filter(name=>name!=='none').map(name=>'put on '+name),
    ...['light','dark','system'].map(name=>'use '+name+' theme'),
    ...['auto','idle','listening','thinking','speaking'].map(name=>'set expression to '+name),
  ].map(phrase=>'Figgy '+phrase);
}
