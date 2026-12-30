// The window's own page for the journal that is built into Figgy. services/storage/journal.py keeps what is written here.

const LISTS={shopping:['Shopping list','Add something to buy'],books_to_read:['Books to read','Add a book'],books_read:['Books read','Add a book you finished']};

function make(tag,text='',settings={}) {
  const element=document.createElement(tag);
  if (text) element.textContent=text;
  for (const [name,value] of Object.entries(settings)) {
    if (name in element) element[name]=value;
    else element.setAttribute(name,value);
  }
  return element;
}

export function dayName(date,today) {
  const [day,now]=[date,today].map(value=>new Date(value+'T12:00:00'));
  const back=Math.round((now-day)/86_400_000);
  if (back===0) return 'Today';
  if (back===1) return 'Yesterday';
  return day.toLocaleDateString('en-GB',{weekday:'long',day:'numeric',month:'long',...(day.getFullYear()!==now.getFullYear()&&{year:'numeric'})});
}

export function summary({streak,monthDays}) {
  if (!monthDays&&!streak) return 'Nothing written this month yet.';
  const month=`${monthDays} ${monthDays===1?'day':'days'} written this month`;
  return streak>1 ? `${streak} days in a row, ${month}.` : month+'.';
}

export function createJournal(dialog,{request,openDialog}) {
  const content=dialog.querySelector('.journal-content');
  const status=make('p','',{role:'status',className:'journal-status'});
  const text=make('textarea','',{rows:4,maxLength:10000,required:true,placeholder:'What happened today?'});
  const date=make('input','',{type:'date',required:true});
  const tags=make('input','',{type:'text',maxLength:300,placeholder:'Sport 4, Reading'});
  const save=make('button','Save entry',{type:'submit',className:'quiet-button journal-save'});
  const count=make('p','',{className:'journal-count'});
  const search=make('input','',{type:'search',maxLength:200,placeholder:'Search your entries','aria-label':'Search your entries'});
  const entries=make('div');
  const more=make('button','Show older entries',{type:'button',className:'quiet-button',hidden:true});
  const lists=make('div','',{className:'journal-lists'});
  let today, next=null, turn=0, typing;

  function labelled(name,field) {
    const label=make('label',name);
    label.append(field);
    return label;
  }

  function say(message) { status.textContent=message; }

  async function change(action,body,done) {
    try {
      const result=await (await request('/api/journal/'+action,body)).json();
      say(done?.(result)??'');
      return result;
    } catch(error) {
      say(error.message);
      return null;
    }
  }

  // Deleting takes two presses, because nothing can bring the text back.
  function remover(what,kind,id) {
    const button=make('button','Delete',{type:'button',className:'journal-delete','aria-label':`Delete ${what}`});
    let calm;
    button.addEventListener('click',async()=>{
      clearTimeout(calm);
      if (!button.classList.contains('sure')) {
        button.classList.add('sure');
        button.textContent='Delete for good?';
        calm=setTimeout(()=>{button.classList.remove('sure');button.textContent='Delete';},4000);
        return;
      }
      button.disabled=true;
      if (await change('delete',{kind,id},()=>'Deleted.')) await load();
      else button.disabled=false;
    });
    return button;
  }

  function showEntry(entry) {
    const article=make('article');
    const top=make('div','',{className:'journal-top'});
    top.append(make('h4',dayName(entry.date,today)),remover(`the entry for ${dayName(entry.date,today)}`,'entry',entry.id));
    article.append(top,make('p',entry.content??'(no text)',{className:'journal-text'}));
    if (entry.entry_tags.length) {
      const row=make('p','',{className:'journal-tags'});
      row.append(...entry.entry_tags.map(({value,tags})=>make('span',tags.name+(value===null?'':' '+value))));
      article.append(row);
    }
    return article;
  }

  function showList(kind,items) {
    const [title,hint]=LISTS[kind];
    const section=make('section');
    const form=make('form','',{className:'journal-add'});
    const field=make('input','',{type:'text',maxLength:1000,required:true,placeholder:hint,'aria-label':hint});
    form.append(field,make('button','Add',{type:'submit',className:'quiet-button'}));
    form.addEventListener('submit',async event=>{
      event.preventDefault();
      if (!field.value.trim()) return;
      if (await change('add',{type:kind,content:field.value})) {
        await load();
        lists.querySelector(`[data-list="${kind}"] input[type="text"]`)?.focus();
      }
    });
    section.dataset.list=kind;
    const rows=make('ul');
    for (const item of items) {
      const row=make('li');
      if (kind==='books_read') row.append(make('span',item.content));
      else {
        const tick=make('input','',{type:'checkbox',checked:item.is_completed});
        const label=make('label');
        label.append(tick,make('span',item.content));
        tick.addEventListener('change',async()=>{
          // A finished book moves to the books read, as it does when Figgy is told.
          await change('change',kind==='books_to_read'?{id:item.id,type:'books_read'}:{id:item.id,completed:tick.checked});
          await load();
        });
        row.append(label);
      }
      row.append(remover(item.content,'item',item.id));
      rows.append(row);
    }
    section.append(make('h3',title),rows,form);
    return section;
  }

  async function load(offset=0) {
    const mine=++turn;
    try {
      const query=new URLSearchParams({words:search.value.trim(),offset});
      const page=await (await request('/api/journal?'+query)).json();
      if (mine!==turn) return; // Something newer was asked for meanwhile.
      today=page.today;
      date.max=today;
      if (!date.value) date.value=today;
      count.textContent=summary(page);
      if (!offset) {
        const none=search.value.trim()?'No entry has those words.':'No entries yet. Write one here, or tell Figgy: “Write in my journal: went for a run, tag it Sport 4.”';
        entries.replaceChildren(...(page.entries.length?[]:[make('p',none,{className:'journal-count'})]));
        lists.replaceChildren(...Object.keys(LISTS).map(kind=>showList(kind,page.lists[kind])));
      }
      entries.append(...page.entries.map(showEntry));
      next=page.nextOffset;
      more.hidden=next===null;
    } catch(error) {
      if (mine===turn) say(error.message);
    }
  }

  const write=make('form','',{className:'journal-write'});
  const row=make('div','',{className:'journal-row'});
  row.append(labelled('Day',date),labelled('Tags, with a score from 0 to 5 if you like',tags),save);
  write.append(labelled('New entry',text),row);
  write.addEventListener('submit',async event=>{
    event.preventDefault();
    if (save.disabled||!text.value.trim()) return;
    save.disabled=true;
    const saved=await change('write',{content:text.value,date:date.value,tags:tags.value},()=>'Saved.');
    save.disabled=false;
    if (!saved) return;
    text.value=tags.value=search.value='';
    date.value=today;
    await load();
    text.focus();
  });
  search.addEventListener('input',()=>{
    clearTimeout(typing);
    typing=setTimeout(()=>void load(),200);
  });
  more.addEventListener('click',()=>void load(next));

  const copy=make('button','Save a copy as a text file',{type:'button',className:'quiet-button'});
  copy.addEventListener('click',()=>void change('export',{},({path})=>`Saved a copy: ${path}`));
  const foot=make('div','',{className:'journal-foot'});
  foot.append(copy,make('p','Your journal stays on this computer. Nothing is uploaded.',{className:'journal-count'}));
  content.append(write,status,make('h3','Your entries'),count,search,entries,more,lists,foot);

  return async function open() {
    say('');
    openDialog(dialog);
    await load();
    text.focus();
  };
}
