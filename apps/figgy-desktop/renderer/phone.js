export function phoneNumber(value) {
  if (typeof value!=='string'||!/^\+?[0-9\s().-]+$/.test(value.trim())) return null;
  const number=value.trim().replace(/[\s().-]/g,'');
  return /^\+?\d{3,15}$/.test(number)?number:null;
}

export function dialer(container, target, {contacts=navigator.contacts, openNumber}={}) {
  const message=document.createElement('p');
  const numbers=document.createElement('div');
  const form=document.createElement('form');
  const field=document.createElement('input');
  field.type='tel';
  field.autocomplete='tel';
  field.placeholder='Phone number';
  field.setAttribute('aria-label','Phone number');
  const confirm=document.createElement('button');
  confirm.type='submit';
  confirm.className='quiet-button';
  confirm.textContent='Review number';
  form.append(field,confirm);
  form.addEventListener('submit',event=>{
    event.preventDefault();
    selection++;
    if (!showNumbers([field.value])) message.textContent='Enter a valid phone number.';
  });

  let selection=0;

  function showNumbers(values, name) {
    const choices=[...new Set(values.map(phoneNumber).filter(Boolean))];
    numbers.replaceChildren();
    if (!choices.length) return false;
    message.textContent=name ? `Selected ${name}.` : 'Choose a number to open the phone dialer.';
    for (const number of choices) {
      const link=document.createElement('a');
      link.href='tel:'+number;
      link.textContent='Dial '+number;
      if (openNumber) link.addEventListener('click',async event=>{
        event.preventDefault();
        try {
          await openNumber(number);
        } catch {
          message.textContent='This computer could not open a calling app. Open Figgy Phone on your phone to dial there.';
        }
      });
      numbers.append(link);
    }
    return true;
  }

  container.append(message,form);
  if (!showNumbers([target])) {
    message.textContent=target ? `Choose a contact or enter a number for ${target}.` : 'Choose a contact or enter a phone number.';
    if (typeof contacts?.select==='function') {
      const pick=document.createElement('button');
      pick.type='button';
      pick.className='quiet-button';
      pick.textContent='Choose contact';
      pick.addEventListener('click',async()=>{
        const attempt=++selection;
        pick.disabled=true;
        numbers.replaceChildren();
        try {
          const [contact]=await contacts.select(['name','tel'],{multiple:false});
          if (attempt!==selection) return;
          if (!showNumbers(contact?.tel??[],contact?.name?.[0])) message.textContent='No phone number selected.';
        } catch {
          if (attempt===selection) message.textContent='Contact selection is unavailable. Enter a phone number.';
        } finally {
          pick.disabled=false;
        }
      });
      container.append(pick);
    } else {
      message.textContent=target ? `Enter a phone number for ${target}.` : 'Enter a phone number.';
    }
  }
  container.append(numbers);
}
