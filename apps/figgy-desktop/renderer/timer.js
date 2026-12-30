const FOCUS_SECONDS = 25 * 60;
const SHORT_BREAK_SECONDS = 5 * 60;
const LONG_BREAK_SECONDS = 15 * 60;

export function formatTime(seconds) {
  const pad = value => String(value).padStart(2, '0');
  const minutes = Math.floor(seconds / 60);
  if (minutes < 60) return `${minutes}:${pad(seconds % 60)}`;
  return `${Math.floor(minutes / 60)}:${pad(minutes % 60)}:${pad(seconds % 60)}`;
}

// To the nearest minute, because “at 6 pm” is stored as the seconds until then.
export const formatClock = time =>
  new Date(Math.round(time / 60000) * 60000).toLocaleTimeString('en-US', {hour: 'numeric', minute: '2-digit'});

export function createTimer(now = Date.now) {
  let state;

  function snapshot() {
    if (!state) return null;
    return {
      ...state,
      remaining: Math.ceil((state.deadline === null ? state.remainingMs : Math.max(0, state.deadline - now())) / 1000),
    };
  }

  function advance() {
    const current = snapshot();
    if (!current || current.deadline === null || current.remaining > 0) return null;
    state = null;
    if (current.kind === 'timer') return 'Timer finished.';
    if (current.phase === 'focus') {
      const completed = current.completed + 1;
      const longBreak = completed === 4;
      start('pomodoro', longBreak ? LONG_BREAK_SECONDS : SHORT_BREAK_SECONDS, 'break', completed, false, current.focusSeconds);
      return `Focus session finished. Resume the timer to start your ${longBreak ? 'long' : 'short'} break.`;
    }
    if (current.completed === 4) return 'Long break finished. Pomodoro cycle complete.';
    start('pomodoro', current.focusSeconds, 'focus', current.completed, false);
    return 'Break finished. Resume the timer to start your next focus session.';
  }

  function start(kind, seconds, phase = null, completed = 0, running = true, focusSeconds = seconds) {
    state = {kind, phase, completed, focusSeconds, remainingMs: seconds * 1000,
      deadline: running ? now() + seconds * 1000 : null};
  }

  function apply(action, seconds) {
    const expired = advance();
    switch (action) {
      case 'start': start('timer', seconds); return `Timer set for ${formatTime(seconds)}.`;
      case 'pomodoro': {
        const focus = seconds ?? FOCUS_SECONDS;
        start('pomodoro', focus, 'focus');
        return `Pomodoro started. Focus for ${formatTime(focus)}.`;
      }
      case 'status': return expired ?? (state ? `${formatTime(snapshot().remaining)} remaining.` : 'There’s no active timer.');
      case 'cancel': {
        if (!state) return expired ?? 'There’s no active timer.';
        state = null;
        return 'Timer cancelled.';
      }
      case 'pause': {
        if (!state || expired) return expired ?? 'There’s no active timer.';
        if (state.deadline === null) return 'The timer is already paused.';
        state.remainingMs = Math.max(0, state.deadline - now());
        state.deadline = null;
        return 'Timer paused.';
      }
      case 'resume': {
        if (!state || expired) return expired ?? 'There’s no active timer.';
        if (state.deadline !== null) return 'The timer is already running.';
        state.deadline = now() + state.remainingMs;
        return 'Timer resumed.';
      }
    }
  }

  return {apply, advance, snapshot};
}

export function createReminders(now = Date.now) {
  const active = new Map();
  let lastId = 0;

  function apply({action,id,message,seconds,repeat,interval=seconds}) {
    if (action==='list') return active.size ? 'Active reminders are listed below.' : 'There are no active reminders.';
    if (action==='cancel') return active.delete(id) ? `Reminder ${id} cancelled.` : `Reminder ${id} is no longer active.`;
    if (active.size>=20) return 'Cancel a reminder before creating another.';
    const reminder={id:++lastId,message,interval:interval*1000,repeat,deadline:now()+seconds*1000};
    active.set(reminder.id,reminder);
    // An hour or more away, the time of day says more than a countdown.
    const when=seconds<3600 ? formatTime(seconds) : formatClock(reminder.deadline);
    return `Reminder ${reminder.id} set for ${when}${repeat?' and will repeat':''}.`;
  }

  function advance() {
    const current=now();
    const due=[];
    for (const reminder of active.values()) {
      if (reminder.deadline>current) continue;
      due.push(reminder.message);
      if (reminder.repeat) reminder.deadline+=(Math.floor((current-reminder.deadline)/reminder.interval)+1)*reminder.interval;
      else active.delete(reminder.id);
    }
    return due;
  }

  return {apply,advance,snapshot:()=>Array.from(active.values(),item=>({...item}))};
}
