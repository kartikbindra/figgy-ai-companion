// Decides what the pet's speech bubble says, and for how long.
const READING=(text)=>Math.min(16,3+text.length*.055); // Seconds left on screen after he has finished.

export function createBubble() {
  let shown='', until=0, started=false, hello=true;
  return {
    // The main window's state, the time in seconds, and whether the pointer is on the bubble.
    next(state,now,held=false) {
      const {phase,status='',caption='',kind='note',asking=false,problem='',alert=''}=state;
      const message=problem||alert||(kind==='prompt'?'':caption);
      if(!started) { // What was on screen before he became a pet is old news.
        started=true;
        shown=message;
        until=now+6;
      } else if(message!==shown) {
        shown=message;
        hello=false;
        until=now+READING(message);
      }
      // His words stay up while he writes, while the voice is being prepared and while he speaks.
      const talking=phase==='speaking'||phase==='thinking'&&kind==='reply';
      if(talking||held) until=Math.max(until,now+(held?1.5:READING(shown)*.6));
      if(asking) return {kind:'question',text:caption};
      if(phase==='listening') return {kind:'status',text:'Listening'};
      if(phase==='thinking'&&!talking) return {kind:'status',text:status.replace(/…$/,'')||'Thinking'};
      if(hello&&now<until) return {kind:'hello',text:'Click me to talk. Drag me anywhere.'};
      if(!hello&&shown&&now<until) return {kind:problem?'problem':'reply',text:shown};
      return null;
    },
  };
}
