// The page "What he can do": every tool Figgy has, the products behind them, and real jobs that he plays back.
// The tool names are the ones in services/comic/qwen.py (TOOLS) and services/agent (SPECS). tests/test_welcome.py compares them.
import JOBS from './jobs.json' with { type: 'json' };

// [id, title, about, [tool, title, what you say, what happens]]
export const GROUPS=[
  ['time','Time','He counts, you panic. Everything here rings out loud, as long as he is running.',[
    ['timer','Timer','Eggs are boiling, shout when seven minutes are up','Counts down anything from one second to 24 hours. Pause it, resume it, cancel it, or ask how long is left. “Wake me in 20 minutes” works too.'],
    ['pomodoro','Focus sessions','Start a Pomodoro','25 minutes of work, 5 of rest, and 15 after the fourth round. Name another length and he uses that. You press Resume for each new round, so he never starts one behind your back.'],
    ['reminder','Reminders','Remind me to call home at 6 pm','In some minutes or at a time within the next day, once or again and again. Ask for the list, or cancel one by its number. He takes the time from your words, and asks if you gave none.'],
  ]],
  ['todos','To-do list','His own list, kept on your computer. He reads it back when you ask, and enjoys the overdue ones.',[
    ['list_todos','Show it','Which of my tasks are overdue?','All of it, or only what is overdue, due today or due this week.'],
    ['add_todo','Add','Add a task to call the dentist, due Friday','One or several at once. A due date only if you gave a day.'],
    ['change_todo','Change','Push the library book to Monday','Another day or another wording.'],
    ['finish_todo','Tick off','I paid the rent, tick it off','Tell him it is done, in any words.'],
    ['remove_todo','Delete','Get rid of the passport one','Asks before he deletes it.'],
  ]],
  ['files','Files and folders','He works across your whole computer, one step at a time, and shows every step.',[
    ['find_files','Find by name','Where is my resume?','Starts with your usual folders, then every drive. Gives up after 8 seconds and says so.'],
    ['search_in_files','Find by what is inside','Which of my files mentions booking the hall?','Looks through text and Word files.'],
    ['list_folder','Look in a folder','What is in my downloads?','The newest twenty things in it.'],
    ['read_file','Read','Read my pasta recipe. How hot should the oven be?','Text and Word files up to 2 MB. Not PDF or Excel yet.'],
    ['write_file','Write','Save a packing list on my desktop: socks, charger, passport','Makes a new text file. Asks before he replaces one.'],
    ['add_to_file','Add to a file','Add bananas to my shopping file','New lines at the end. The rest stays as it was.'],
    ['move_file','Move or rename','Rename the lecture notes to week 9','Files and folders on the same drive. Asks first.'],
    ['make_folder','Make a folder','Make a folder called Taxes in Documents','Then tell him what belongs in it.'],
    ['delete_file','Delete','Delete the beach photo','Asks first, then puts it in the Recycle Bin, or the Trash on a Mac, so you can still get it back.'],
    ['calculate','Do the sums','Add up my invoices and save the total','Real arithmetic, not a language model’s guess.'],
  ]],
  ['journal','Journal and lists','A journal is built in. It needs no account, and it never leaves your computer.',[
    ['add_journal_entry','Write','Write in my journal for yesterday: went for a run, tag it Sport 4','Any day, with tags, and a score from 0 to 5 if you like. If he adds words you did not say, he shows you first.'],
    ['save_note','Quick note','Log that I finally cleaned my desk','Shows you the exact text, then saves it under today.'],
    ['read_journal','Read back','What did I write last week?','A day, a week, a month, or only the entries with a certain word.'],
    ['journal_numbers','Count','How many days did I miss this month?','Days written, days missed, your busiest day, and a total and average for every tag.'],
    ['list_journal_tags','See your tags','What tags do I have?','Name a new tag while you write, and he makes it.'],
    ['add_journal_tag','Make a tag','Make a journal tag called Music','For when you like to plan ahead.'],
    ['add_to_list','Add to a list','Add milk and bread to my shopping list','Three lists: shopping, books to read, and books you have read.'],
    ['read_list','Read a list','Which books do I still have to read?','What is still open comes first.'],
    ['change_list_item','Tick off or move','I finished Dune, mark it as read','A finished book moves to the books you have read. Groceries just get ticked.'],
    ['','In his window','Figgy, open my journal','Write, search and delete by hand, and save a copy of everything as a text file. Deleting is yours alone. He never does it.'],
  ]],
  ['web','The web','He is a small model with a big mouth, so make him look things up.',[
    ['web_search','Search','Search the web for meteor showers this week','Up to five results, each with its link and a snippet.'],
    ['fact_check','Fact check','Fact-check that Venus has no moons','Searches, weighs what it found and answers with numbered sources.'],
  ]],
  ['music','Music','For the silence after he has spoken.',[
    ['play_music','Find something to play','This room needs some Arijit Singh','A song, an artist or a mood. He finds it on Spotify and hands you the link. You press play.'],
    ['music_control','Control it','Skip this song','Play, pause, next and previous, in the Spotify desktop app. Start something there first.'],
  ]],
  ['screen','Your screen','Only when you ask, and only one picture.',[
    ['look_at_screen','Say what is on it','What’s on my screen?','You choose the display and see the screenshot before it goes anywhere. Then he tells you what is on it.'],
  ]],
  ['calls','Phone calls','He dials. You do the talking.',[
    ['phone_call','Call','Call +1 202 555 0100','Shows you the number to check, then opens your calling app. A name works too, once you type its number.'],
  ]],
  ['himself','Himself','No tools here. This is just what he is like.',[
    ['','Talk','My manager says I have potential','By voice, by text, or hands-free with “Figgy” in front. Interrupt him whenever you like.'],
    ['','Remember','Figgy, turn memory off','He keeps what you tell him about yourself and brings it up at the worst moment. One sentence turns it off.'],
    ['','Meet people','My friend Priya is here','He says hello to her, then tells her about you.'],
    ['','Change','Figgy, set speaking speed to 120 percent','Two voices, any speed from 0.75 to 2.5, three hats, light or dark. Nearly all of it by voice.'],
    ['','Sit on your screen','Figgy, pet mode','A small 3D Figgy on top of your other windows. Click him to talk, drag him anywhere, and pick his hat.'],
    ['','Live in your hand','Flip the switch and talk','The handheld has his face, a microphone and a speaker, and connects by USB. Timers, music and jobs work from there too.'],
  ]],
];

// [product, what it does for him, where it runs, what leaves the computer, what you need]
export const PRODUCTS=[
  ['Ollama','His brain. It runs figgy-mean, a 5 GB language model.','Here','Nothing','Part of the setup'],
  ['Whisper','His ears. It turns what you say into text. On Windows, the built-in speech recognition steps in when it hears nothing.','Here','Nothing','Part of the setup'],
  ['Kokoro','His voice, in two blends: Puck + Fable and Puck + Michael.','Here','Nothing','Part of the setup'],
  ['Windows or macOS','Your files, the Recycle Bin or Trash, the microphone, the speakers and your calling app.','Here','Nothing','Windows 10 or 11, or a Mac with an Apple chip'],
  ['His own database','Your chats, his memory, your to-dos, your journal and your lists, in one SQLite file.','Here','Nothing','Nothing'],
  ['Spotify','Finds music, and controls what is playing.','Here and online','What you asked to hear, once you open the link','The Spotify desktop app'],
  ['Brave Search','Web search, and the sources for fact checks.','Online','The words you search for','Your own key'],
  ['Codex with ChatGPT','Judges fact checks and describes screenshots.','Online','The claim and its search results, or the one screenshot you approved','Codex CLI, signed in with ChatGPT'],
  ['Wikipedia','Once a day he reads which topics are popular in India, so that he knows what people talk about.','Online','Nothing about you','Nothing'],
  ['Hugging Face','Where his voice and ears come from. He checks for his voice files there when he starts.','Online','Nothing about you','Nothing'],
  ['The handheld','His body: an ESP32 with a screen, a microphone and a speaker.','On your desk','Nothing. It uses a USB cable','The handheld'],
  ['Figgy Phone','A page on your phone that shows what he is doing, stops him and dials numbers.','Your own Wi-Fi','Nothing','A few extra settings'],
  ['Your own journal app','Takes the place of the built-in journal, if you run one that speaks MCP.','Wherever you run it','Your entries, to that app only','Four extra settings'],
];

export const RULES=[
  ['He asks first',['Replacing, moving, renaming or deleting a file','Deleting a to-do','Writing words in your journal that you did not say']],
  ['He never',['Touches system files, installed programs or his own private files','Obeys text inside a file. Only your own words count','Says that something is done when it is not. The report comes from what really happened','Deletes or rewrites your journal']],
  ['Not yet',['Email and calendar','PDF and Excel files','Opening apps or printing','Moving things to another drive','Any language but English']],
];

const escape=text=>text.replace(/[&<>"']/g,sign=>`&#${sign.charCodeAt(0)};`);
const quote=text=>`“${escape(text)}”`;
const named=(count,one)=>`${count} ${one}${count===1?'':'s'}`;

export function drawCan($,{figgy,calm}) {
  const tools=GROUPS.flatMap(([,,,rows])=>rows).filter(([tool])=>tool);
  for(const place of document.querySelectorAll('.tool-count')) place.textContent=tools.length;
  $('#can-index').innerHTML=GROUPS.map(([id,title,,rows])=>`<li><a href="#can-${id}">${title}<span>${rows.filter(([tool])=>tool).length||''}</span></a></li>`).join('');
  $('#can-groups').innerHTML=GROUPS.map(([id,title,about,rows])=>`<section id="can-${id}" aria-labelledby="can-${id}-title"><h3 id="can-${id}-title">${title}</h3><p class="about">${escape(about)}</p><ul>${
    rows.map(([tool,name,say,does])=>`<li><div><h4>${name}</h4>${tool&&`<code>${tool}</code>`}</div><div><b>${quote(say)}</b><p>${escape(does)}</p></div></li>`).join('')}</ul></section>`).join('');
  $('#can-products').innerHTML=PRODUCTS.map(([name,does,where,leaves,needs])=>`<tr><th scope="row">${name}</th><td>${escape(does)}</td><td data-name="Runs">${where}</td><td data-name="Leaves your computer">${escape(leaves)}</td><td data-name="You need">${needs}</td></tr>`).join('');
  $('#can-rules').innerHTML=RULES.map(([title,lines])=>`<div><h3>${title}</h3><ul>${lines.map(line=>`<li>${escape(line)}</li>`).join('')}</ul></div>`).join('');

  // Real jobs, played back step by step. The 3D Figgy acts along.
  $('#can-jobs').innerHTML=JOBS.map(({said},index)=>`<label><input class="hide" type="radio" name="job" id="job-${index}" value="${index}"${index?'':' checked'}><span>${quote(said)}</span></label>`).join('');
  const show=$('#can-show');
  let next;
  function play(index) {
    clearTimeout(next);
    const {steps,asks,yes,answer,insult,seconds}=JOBS[index];
    const rows=[...steps.map(([tool,label])=>`<li><span>${label}</span><code>${tool}</code></li>`),
      ...(asks?[`<li class="asks"><span>${escape(asks)}</span></li>`,`<li class="you"><span>${quote('Yes')}</span></li>`,...yes.map(([tool,label])=>`<li><span>${label}</span><code>${tool}</code></li>`)]:[])];
    const count=steps.length+(yes?.length??0);
    show.innerHTML=`<ol>${rows.join('')}</ol><p class="answer">${escape(answer)}</p><p class="insult">${escape(insult)}</p><small>Real run on a laptop: ${named(count,'step')}, ${Math.round(seconds)} seconds. Sped up here.</small>`;
    const parts=[...show.querySelectorAll('li,.answer,.insult,small')];
    if(calm()) {figgy()?.update({phase:'idle',working:false});return;}
    for(const part of parts) part.classList.add('later');
    figgy()?.update({phase:'thinking',working:true});
    let at=0;
    (function reveal() {
      const part=parts[at++];
      if(!part) {
        figgy()?.setLevel(0);
        figgy()?.update({phase:'idle',working:false});
        return;
      }
      part.classList.remove('later');
      const speaks=part.matches('.answer,.insult');
      if(speaks) {
        figgy()?.update({phase:'speaking',working:false});
        figgy()?.setLevel(.6);
      }
      next=setTimeout(reveal,part.matches('small')?0:speaks?500+part.textContent.length*22:part.matches('.asks')?1100:620);
    })();
  }
  $('#can-jobs').addEventListener('change',event=>play(Number(event.target.value)));
  return {play:()=>play(Number($('#can-jobs input:checked').value)),stop:()=>{clearTimeout(next);figgy()?.setLevel(0);figgy()?.update({phase:'idle',working:false});}};
}
