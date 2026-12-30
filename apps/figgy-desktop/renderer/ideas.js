// The panel "What he can do": things to say, in groups. The welcome page has the full list (apps/figgy-welcome/can.js).
// [title, lines, note]
const JOURNAL=['Journal and lists',['Write in my journal: went for a run, tag it Sport 4','What did I write last week?','Add milk to my shopping list','Which books do I still have to read?']];
const OWN_JOURNAL=['Journal and Mindset Vault',['Save progress to my journal. Finished my practice set.','Save a thought to my Mindset Vault. Small breaks helped me focus.',
  'What did I write in my journal last week?','Check journal connection']];

export const ideas=builtInJournal=>[
  ['Time',['Set a timer for ten minutes','Start a Pomodoro','Remind me to call home at 6 pm']],
  ['To-do list',['Add a task to call the dentist, due Friday','Which of my tasks are overdue?','I paid the rent, tick it off']],
  ['Files',['Where is my resume?','Make a folder called Taxes in Documents','Add up my invoices and save the total'],
    'He asks before he replaces, moves or deletes anything. You have five minutes to say yes.'],
  builtInJournal?JOURNAL:OWN_JOURNAL,
  ['The web',['Search the web for meteor showers this week','Fact-check that Venus has no moons']],
  ['Music',['Play something romantic','Pause the music','Skip this song'],'Pause and skip work in the Spotify desktop app.'],
  ['Screen and calls',['What’s on my screen?','Call Alex'],'You see the screenshot or the number first.'],
  ['Himself',['Figgy, put on the beanie','Figgy, set volume to fifty percent','Figgy, use dark theme','Figgy, turn memory off','Figgy, start a new chat','Figgy, pet mode'],
    'These need his name in front, also when you type them.'],
];

export function drawIdeas(place,builtInJournal,pick) {
  const make=(tag,text)=>Object.assign(document.createElement(tag),{textContent:text});
  const about=make('p','Say it your own way, out loud or in writing. Press a line to put it in the box, then change it or send it.');
  about.className='hint';
  place.replaceChildren(about,...ideas(builtInJournal).map(([title,lines,note])=>{
    const section=document.createElement('section');
    section.append(make('h3',title),...lines.map(line=>{
      const button=make('button',line);
      button.type='button';
      button.addEventListener('click',()=>pick(line));
      return button;
    }));
    if(note) section.append(Object.assign(make('p',note),{className:'hint'}));
    return section;
  }));
}
