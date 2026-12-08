(() => {
  'use strict';

  const get = id => document.getElementById(id);
  const storageKey = 'figgy-style-picker.v1';
  const approaches = ['direct', 'warm', 'expressive'];
  const permutations = [[0, 1, 2], [0, 2, 1], [1, 0, 2], [1, 2, 0], [2, 0, 1], [2, 1, 0]];
  const items = conversations.flatMap(scenario => scenario.turns.map((turn, index) => ({
    ...turn, scenario, turn: index, key: `${scenario.id}:${index + 1}`,
  })));
  const itemsByKey = new Map(items.map(item => [item.key, item]));
  const groups = [...new Set(conversations.map(scenario => scenario.group))];
  const personaInput = get('persona');
  const topicInput = get('topic');
  const emptyReview = { pick: null, rewrite: '', note: '' };
  const storageNotice = get('storage-notice');
  let state = { persona: 'all', topic: 'all', cursor: null, reviews: {} };
  let queue = [];
  let currentIndex = 0;

  function noteStorageFailure() {
    storageNotice.hidden = false;
    storageNotice.textContent = 'This browser blocked local saving. Download your ratings before closing.';
  }

  try {
    const saved = JSON.parse(localStorage.getItem(storageKey));
    if (saved?.reviews && typeof saved.reviews === 'object') state = saved;
  } catch {
    noteStorageFailure();
  }

  for (const group of groups) topicInput.add(new Option(group, group));
  personaInput.value = state.persona;
  topicInput.value = state.topic;
  state.persona = personaInput.value || 'all';
  state.topic = topicInput.value || 'all';
  personaInput.value = state.persona;
  topicInput.value = state.topic;

  function save() {
    try {
      localStorage.setItem(storageKey, JSON.stringify(state));
    } catch {
      noteStorageFailure();
    }
  }

  function reviewFor(item, persona = state.persona) {
    return state.reviews[persona]?.[item.key] ?? emptyReview;
  }

  function selectedReply(item, review) {
    if (review.pick === 'rewrite') return review.rewrite;
    return item.options[approaches.indexOf(review.pick)] ?? null;
  }

  function setReview(review) {
    const records = state.reviews[state.persona] ??= {};
    records[queue[currentIndex].key] = review;
    save();
    renderSelection();
    renderProgress();
  }

  function renderProgress() {
    const reviews = Object.values(state.reviews[state.persona] ?? {});
    const reviewed = reviews.filter(review => review.pick !== null).length;
    const pickedInChat = items.some(item => !item.scenario.tool && selectedReply(item, reviewFor(item)));
    get('progress').max = items.length;
    get('progress').value = reviewed;
    get('progress-label').textContent = `${reviewed} of ${items.length} reviewed`;
    get('build-prompt').disabled = !pickedInChat;
    get('export').disabled = !Object.values(state.reviews).some(records =>
      Object.values(records).some(review => review.pick !== null || review.note));
    get('unreviewed').disabled = queue.every(item => reviewFor(item).pick !== null);
  }

  function renderSelection() {
    const review = reviewFor(queue[currentIndex]);
    for (const button of get('choices').children) {
      button.setAttribute('aria-pressed', String(button.dataset.approach === review.pick));
    }
    get('none').setAttribute('aria-pressed', String(review.pick === 'none'));
    get('clear').hidden = review.pick === null;
    const status = get('status');
    if (review.pick === 'rewrite') status.textContent = 'Your reply is selected.';
    else if (review.pick === 'none') status.textContent = 'Marked as none of these.';
    else if (review.pick) status.textContent = 'Reply selected.';
    else status.textContent = review.note ? 'Note saved.' : '';
  }

  function renderChoices(item) {
    const originalIndex = items.indexOf(item);
    const order = permutations[(originalIndex * 5 + Math.floor(originalIndex / 6)) % permutations.length];
    get('choices').replaceChildren(...order.map((optionIndex, position) => {
      const button = document.createElement('button');
      button.type = 'button';
      button.className = 'choice';
      button.dataset.approach = approaches[optionIndex];
      const marker = document.createElement('span');
      marker.textContent = 'ABC'[position];
      marker.setAttribute('aria-hidden', 'true');
      const text = document.createElement('span');
      text.textContent = item.options[optionIndex];
      button.append(marker, text);
      return button;
    }));
  }

  function showPrompt(index, moveFocus = false) {
    currentIndex = index;
    const item = queue[index];
    const review = reviewFor(item);
    state.cursor = item.key;
    save();
    get('topic-name').textContent = item.scenario.group;
    get('turn-number').textContent = `${index + 1} of ${queue.length} · ${item.turn ? 'Follow-up' : 'First turn'}`;
    const previous = get('previous-turn');
    previous.hidden = !item.turn;
    previous.open = Boolean(item.turn);
    if (item.turn) {
      const first = itemsByKey.get(`${item.scenario.id}:1`);
      const picked = selectedReply(first, reviewFor(first));
      get('previous-prompt').textContent = `You · ${first.prompt}`;
      get('previous-choice').textContent = picked ? `Figgy · ${picked}` : 'No reply selected for the first turn.';
    }
    get('prompt').textContent = item.prompt;
    const context = get('tool-context');
    context.hidden = !item.context;
    context.querySelector('span').textContent = item.context ?? '';
    get('editor').open = Boolean(review.rewrite || review.note);
    get('rewrite').value = review.rewrite;
    get('note').value = review.note;
    get('previous').disabled = index === 0;
    get('next').disabled = index === queue.length - 1;
    renderChoices(item);
    renderSelection();
    renderProgress();
    if (moveFocus) get('prompt').focus();
  }

  function filterQueue() {
    queue = state.topic === 'all' ? items : items.filter(item => item.scenario.group === state.topic);
    const cursorIndex = queue.findIndex(item => item.key === state.cursor);
    showPrompt(Math.max(0, cursorIndex));
  }

  topicInput.addEventListener('change', () => {
    state.topic = topicInput.value;
    filterQueue();
  });
  personaInput.addEventListener('change', () => {
    state.persona = personaInput.value;
    showPrompt(currentIndex);
  });
  get('previous').addEventListener('click', () => showPrompt(currentIndex - 1, true));
  get('next').addEventListener('click', () => showPrompt(currentIndex + 1, true));
  get('unreviewed').addEventListener('click', () => {
    const index = queue.findIndex((item, index) => index > currentIndex && reviewFor(item).pick === null);
    const next = index < 0 ? queue.findIndex(item => reviewFor(item).pick === null) : index;
    if (next >= 0) showPrompt(next, true);
  });
  get('choices').addEventListener('click', event => {
    const button = event.target.closest('button[data-approach]');
    if (button) setReview({ ...reviewFor(queue[currentIndex]), pick: button.dataset.approach });
  });
  get('none').addEventListener('click', () => {
    setReview({ ...reviewFor(queue[currentIndex]), pick: 'none' });
  });
  get('clear').addEventListener('click', () => {
    setReview({ ...reviewFor(queue[currentIndex]), pick: null });
    get('choices').firstElementChild.focus();
  });
  get('save-edit').addEventListener('click', () => {
    const previous = reviewFor(queue[currentIndex]);
    const rewrite = get('rewrite').value.trim();
    const note = get('note').value.trim();
    const pick = rewrite ? 'rewrite' : previous.pick === 'rewrite' ? null : previous.pick;
    setReview({ pick, rewrite, note });
  });

  function makeExamples() {
    const chosen = [];
    for (const scenario of conversations) {
      if (scenario.tool) continue;
      const first = itemsByKey.get(`${scenario.id}:1`);
      const second = itemsByKey.get(`${scenario.id}:2`);
      const firstReply = selectedReply(first, reviewFor(first));
      const secondReply = selectedReply(second, reviewFor(second));
      if (!firstReply && !secondReply) continue;
      const firstLine = firstReply ? `Me: ${first.prompt}\nFiggy: ${firstReply}` : `Earlier, I said: ${first.prompt}`;
      const lines = secondReply ? `${firstLine}\nMe: ${second.prompt}\nFiggy: ${secondReply}` : firstLine;
      chosen.push({ group: scenario.group, lines, paired: Boolean(firstReply && secondReply) });
    }
    chosen.sort((left, right) => Number(right.paired) - Number(left.paired));
    const diverse = new Map();
    for (const example of chosen) {
      if (!diverse.has(example.group)) diverse.set(example.group, example);
    }
    const ordered = [...diverse.values(), ...chosen.filter(example => diverse.get(example.group) !== example)];
    return ordered.slice(0, 4).map(example => example.lines).join('\n\n');
  }

  function preferenceDraft() {
    const votes = { direct: 0, warm: 0, expressive: 0 };
    for (const item of items) {
      const { pick } = reviewFor(item);
      if (!item.scenario.tool && Object.hasOwn(votes, pick)) votes[pick]++;
    }
    const ranked = Object.entries(votes).sort((left, right) => right[1] - left[1]);
    const [approach, count] = ranked[0];
    const common = 'Reply to the detail I actually brought up. Match the energy of the moment and follow my corrections as the conversation moves.';
    if (count < 3 || count === ranked[1][1]) return common;
    const tone = {
      direct: 'Keep casual replies brief and concrete. Start with the answer or the most relevant detail.',
      warm: 'Sound attentive and warm. Show that you heard the specific thing I said, especially if I am venting.',
      expressive: 'Give your wording some character. A dry line or vivid detail is welcome when it fits the moment.',
    };
    return `${tone[approach]} ${common}`;
  }

  get('build-prompt').addEventListener('click', () => {
    const preference = preferenceDraft();
    get('short-prompt').value = preference;
    get('full-prompt').value = [
      'Please use this as a guide for how to speak with me.',
      preference,
      'These are fictional style examples. Apply the delivery to our current conversation in your own words.',
      makeExamples(),
    ].join('\n\n');
    get('copy-status').textContent = '';
    get('prompt-dialog').showModal();
  });

  async function copyFrom(id) {
    const input = get(id);
    const status = get('copy-status');
    try {
      await navigator.clipboard.writeText(input.value);
      status.textContent = 'Copied.';
    } catch {
      input.focus();
      input.select();
      status.textContent = 'Text selected. Press Ctrl+C or use your device’s Copy command.';
    }
  }

  get('copy-short').addEventListener('click', () => copyFrom('short-prompt'));
  get('copy-full').addEventListener('click', () => copyFrom('full-prompt'));

  function exportRecord(item, persona, review) {
    const first = itemsByKey.get(`${item.scenario.id}:1`);
    const previous = item.turn ? {
      prompt: first.prompt,
      chosen_reply: selectedReply(first, reviewFor(first, persona)),
      simulated_tool_state: first.context,
    } : null;
    const chosen = selectedReply(item, review);
    return {
      schema_version: 1,
      persona,
      scenario_id: item.scenario.id,
      turn: item.turn + 1,
      topic: item.scenario.group,
      previous_turn: previous,
      prompt: item.prompt,
      simulated_tool_state: item.context,
      candidates: item.options.map((text, index) => ({ id: approaches[index], text })),
      rating: review.pick,
      chosen_reply: chosen,
      note: review.note,
    };
  }

  get('export').addEventListener('click', () => {
    const lines = [];
    for (const [persona, reviews] of Object.entries(state.reviews)) {
      for (const [key, review] of Object.entries(reviews)) {
        const item = itemsByKey.get(key);
        if (item && (review.pick !== null || review.note)) {
          lines.push(JSON.stringify(exportRecord(item, persona, review)));
        }
      }
    }
    const file = new Blob([lines.join('\n'), '\n'], { type: 'application/x-ndjson;charset=utf-8' });
    const link = document.createElement('a');
    link.download = 'figgy-style-ratings.jsonl';
    link.href = URL.createObjectURL(file);
    document.body.append(link);
    link.click();
    link.remove();
    setTimeout(() => URL.revokeObjectURL(link.href), 1000);
  });

  filterQueue();
})();
