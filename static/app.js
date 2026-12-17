const menu=document.getElementById('menuToggle'), sidebar=document.getElementById('appSidebar'), scrim=document.getElementById('scrim');
function setMenuOpen(open){
  if(!sidebar||!menu||!scrim)return;
  sidebar.classList.toggle('open',open);
  sidebar.inert=!open;
  sidebar.setAttribute('aria-hidden',String(!open));
  menu.setAttribute('aria-expanded',String(open));
  menu.setAttribute('aria-label',open?'Close navigation':'Open navigation');
  scrim.classList.toggle('show',open);
  document.body.classList.toggle('navigation-open',open);
}
function closeMenu(){setMenuOpen(false)}
menu?.addEventListener('click',()=>setMenuOpen(!sidebar.classList.contains('open')));
scrim?.addEventListener('click',closeMenu);
document.addEventListener('keydown',event=>{if(event.key==='Escape')closeMenu()});
sidebar?.querySelectorAll('a').forEach(link=>link.addEventListener('click',closeMenu));
setMenuOpen(false);
// Keep date fields convenient on mobile while respecting the browser's native picker.
document.querySelectorAll('input[type="date"]').forEach(el=>{if(!el.value && el.name==='reading_date')el.max=new Date().toISOString().slice(0,10)});

const assistantWidget=document.getElementById('assistantWidget');
if(assistantWidget){
  const launcher=document.getElementById('assistantLauncher');
  const panel=document.getElementById('assistantWidgetPanel');
  const close=document.getElementById('assistantWidgetClose');
  const reset=document.getElementById('assistantWidgetReset');
  const log=document.getElementById('assistantWidgetLog');
  const form=document.getElementById('assistantWidgetForm');
  const input=document.getElementById('assistantWidgetInput');
  const send=document.getElementById('assistantWidgetSend');
  const enabled=!input.disabled;
  const apiUrl=form.action;
  const maxMessage=Number(form.dataset.maxMessage);
  const csrfToken=document.querySelector('meta[name="csrf-token"]').content;
  let history=[];
  let busy=false;
  let lastScrollY=window.scrollY;

  function setAssistantOpen(open){
    panel.hidden=!open;
    panel.inert=!open;
    panel.setAttribute('aria-hidden',String(!open));
    launcher.setAttribute('aria-expanded',String(open));
    if(open){
      if(enabled)input.focus();
      else close.focus();
    }else launcher.focus();
  }
  function appendAssistantMessage(role,text){
    const message=document.createElement('div');
    message.className=`assistant-widget-message ${role}`;
    message.textContent=text;
    log.append(message);
    log.scrollTop=log.scrollHeight;
    return message;
  }
  async function askAssistant(question){
    question=question.trim();
    if(busy||!enabled||!question)return;
    busy=true;
    send.disabled=true;
    appendAssistantMessage('user',question);
    input.value='';
    const pending=appendAssistantMessage('pending','Thinking…');
    try{
      const response=await fetch(apiUrl,{
        method:'POST',
        headers:{'Content-Type':'application/json','Accept':'application/json','X-CSRF-Token':csrfToken},
        body:JSON.stringify({message:question,history})
      });
      const result=await response.json().catch(()=>({}));
      pending.remove();
      if(!response.ok)throw new Error(result.error||'The energy planner could not answer. Please try again.');
      appendAssistantMessage('model',result.reply);
      history.push({role:'user',text:question},{role:'model',text:result.reply});
      history=history.slice(-10);
    }catch(error){
      pending.remove();
      appendAssistantMessage('error',error instanceof Error?error.message:'Something went wrong. Please try again.');
    }finally{
      busy=false;
      send.disabled=false;
      if(!panel.hidden)input.focus();
    }
  }

  launcher.addEventListener('click',()=>setAssistantOpen(panel.hidden));
  close.addEventListener('click',()=>setAssistantOpen(false));
  window.addEventListener('scroll',()=>{
    const scrollY=window.scrollY;
    const scrollDelta=scrollY-lastScrollY;
    if(scrollY<=0||scrollDelta<0)launcher.classList.remove('is-compact');
    else if(scrollDelta>0)launcher.classList.add('is-compact');
    lastScrollY=scrollY;
  },{passive:true});
  document.addEventListener('keydown',event=>{
    if(event.key==='Escape'&&!panel.hidden)setAssistantOpen(false);
  });
  form.addEventListener('submit',event=>{
    event.preventDefault();
    if(input.value.length>maxMessage){
      appendAssistantMessage('error',`Questions must be ${maxMessage} characters or fewer.`);
      return;
    }
    askAssistant(input.value);
  });
  input.addEventListener('keydown',event=>{
    if(event.key==='Enter'&&!event.shiftKey){event.preventDefault();form.requestSubmit()}
  });
  reset.addEventListener('click',()=>{
    history=[];
    log.replaceChildren();
    appendAssistantMessage('model',"Hi! I'm your WattWise energy planner. Ask me about your appliances, electricity use, or ways to save.");
    if(enabled)input.focus();
  });
}

const tableCollator=new Intl.Collator(undefined,{numeric:true,sensitivity:'base'});
document.querySelectorAll('.table-wrap table').forEach(table=>{
  const body=table.tBodies[0];
  const wrapper=table.closest('.table-wrap');
  if(!body||!wrapper||!body.rows.length)return;

  const rows=Array.from(body.rows);
  const sectionTitle=table.closest('.panel')?.querySelector('h2')?.textContent.trim()||'table';
  const toolbar=document.createElement('div');
  toolbar.className='table-tools';
  const search=document.createElement('input');
  search.type='search';
  search.className='table-search';
  search.placeholder='Search visible rows';
  search.setAttribute('aria-label',`Search ${sectionTitle}`);
  const status=document.createElement('span');
  status.className='table-result-count';
  status.setAttribute('role','status');
  status.setAttribute('aria-live','polite');
  toolbar.append(search,status);
  wrapper.parentElement.insertBefore(toolbar,wrapper);

  const emptyMessage=document.createElement('p');
  emptyMessage.className='table-filter-empty';
  emptyMessage.textContent='No rows match your search.';
  emptyMessage.hidden=true;
  wrapper.after(emptyMessage);

  function updateFilter(){
    const query=search.value.trim().toLocaleLowerCase();
    let visibleCount=0;
    rows.forEach(row=>{
      const matches=row.textContent.toLocaleLowerCase().includes(query);
      row.hidden=!matches;
      if(matches)visibleCount+=1;
    });
    status.textContent=query?`Showing ${visibleCount} of ${rows.length} rows`:`${rows.length} rows`;
    emptyMessage.hidden=visibleCount!==0;
  }
  search.addEventListener('input',updateFilter);
  updateFilter();

  const headers=Array.from(table.tHead?.rows[0]?.cells||[]);
  headers.forEach((header,columnIndex)=>{
    const label=header.textContent.trim();
    if(!label)return;
    const button=document.createElement('button');
    button.type='button';
    button.className='table-sort-button';
    button.setAttribute('aria-label',`Sort by ${label}`);
    const text=document.createElement('span');
    text.textContent=label;
    const indicator=document.createElement('span');
    indicator.className='table-sort-indicator';
    indicator.setAttribute('aria-hidden','true');
    indicator.textContent='↕';
    button.append(text,indicator);
    header.replaceChildren(button);
    header.setAttribute('aria-sort','none');

    button.addEventListener('click',()=>{
      const ascending=header.dataset.sortDirection!=='asc';
      const direction=ascending?1:-1;
      headers.forEach(otherHeader=>{
        otherHeader.removeAttribute('data-sort-direction');
        otherHeader.setAttribute('aria-sort','none');
        const otherIndicator=otherHeader.querySelector('.table-sort-indicator');
        if(otherIndicator)otherIndicator.textContent='↕';
      });
      header.dataset.sortDirection=ascending?'asc':'desc';
      header.setAttribute('aria-sort',ascending?'ascending':'descending');
      indicator.textContent=ascending?'↑':'↓';
      button.setAttribute('aria-label',`Sort by ${label}, ${ascending?'ascending':'descending'}`);

      const values=rows.map(row=>row.cells[columnIndex]?.textContent.trim()||'');
      const numericValues=values.map(value=>{
        const normalized=value.replace(/,/g,'').replace(/[^\d.-]/g,'');
        return /^-?(?:\d+\.?\d*|\.\d+)$/.test(normalized)?Number(normalized):null;
      });
      const nonEmptyCount=values.filter(Boolean).length;
      const numericColumn=nonEmptyCount>0&&numericValues.filter(value=>value!==null).length===nonEmptyCount;
      const sortedRows=rows.slice().sort((left,right)=>{
        const leftValue=left.cells[columnIndex]?.textContent.trim()||'';
        const rightValue=right.cells[columnIndex]?.textContent.trim()||'';
        if(!leftValue)return rightValue?1:0;
        if(!rightValue)return -1;
        const comparison=numericColumn
          ? Number(leftValue.replace(/,/g,'').replace(/[^\d.-]/g,''))-Number(rightValue.replace(/,/g,'').replace(/[^\d.-]/g,''))
          : tableCollator.compare(leftValue,rightValue);
        return comparison*direction;
      });
      sortedRows.forEach(row=>body.append(row));
    });
  });
});
