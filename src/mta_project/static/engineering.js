'use strict';
(() => {
  const el = id => document.getElementById(id);
  const groups = [
    ['SYSTEM / STATE', ['state','active_error','free_ram_bytes']],
    ['INPUT — interpreted', ['inputs']],
    ['GPIO — raw levels', ['gpio_levels']],
    ['OUTPUT — commanded', ['motor_command','outputs']],
    ['PAYMENT', ['payment_state','payment_session_open','payment_approved','payment_cycle_finished','payment_sale_accepted','payment_fault_latch','financial_uncertain','payment_phase','pm_max_poll_gap_ms','pm_max_update_us']],
    ['UART', ['uart_hw_available','uart_good_frames','uart_bad_crc','uart_discarded_bytes','uart_raw_rx_bytes','uart_ack_frames','uart_card_frames','uart_auth_frames','uart_other_frames','uart_invalid_length','uart_partial_timeout','uart_hw_break','uart_hw_buffer_full','uart_hw_fifo_overflow','uart_hw_frame','uart_hw_parity','uart_peak_rx_pending']],
    ['FIFO / STOCK', ['local_stock','fifo_count','fifo_sequence','fifo_head_id','fifo_send_pending']],
    ['NVS', ['nvs_ready','nvs_used_entries','nvs_free_entries','nvs_total_entries']],
    ['NETWORK', ['wifi_connected','wifi_rssi','ntp_synced','last_http_code']],
    ['DIAGNOSTICS', ['diagnostic_buffer_count','diagnostic_dropped_events']]
  ];
  const show = v => v == null ? '— (нет данных)' : typeof v === 'object' ? JSON.stringify(v) : String(v);
  const make = (tag, text) => {const node=document.createElement(tag);node.textContent=text;return node;};
  const field = (dl,key,val) => {dl.append(make('dt',key),make('dd',show(val)));};
  let device='MTA-001', selected='', offset=null, knownBoots=[], busy=false, generation=0;
  let nextSeq=null, through=null, latest=true, timer=null, pageBoot=null;
  const maxSeq=9223372036854775807n;
  // Preserve 64-bit JSON integer tokens exactly, without rounding in the browser.
  // JSON strings are scanned as complete tokens before converting integer literals.
  function exactJSON(text) {
    return JSON.parse(text.replace(/"(?:[^"\\]|\\.)*"|-?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?/g, token => {
      if(token[0]==='"'||/[.eE]/.test(token))return token;
      const n=BigInt(token);
      return n>BigInt(Number.MAX_SAFE_INTEGER)||n<BigInt(Number.MIN_SAFE_INTEGER)?JSON.stringify(token):token;
    }));
  }
  async function get(url) {
    const response=await fetch(url,{cache:'no-store',credentials:'same-origin',signal:AbortSignal.timeout(8000)});
    if(response.status===401){el('auto').checked=false;throw new Error('Сессия истекла. Войдите через коммерческий монитор.');}
    if(!response.ok)throw new Error('HTTP '+response.status);
    return exactJSON(await response.text());
  }
  const base=()=>'/api/v1/diagnostics/'+encodeURIComponent(device);
  function message(text,error=false){el('status').textContent=text;el('status').className=error?'error':'';}
  function clearPage(){
    el('events').replaceChildren();el('serial').value='';el('copy').disabled=true;el('next').disabled=true;
    el('export').removeAttribute('href');el('export').setAttribute('aria-disabled','true');
    el('page-info').textContent='Нет данных';nextSeq=null;
  }
  function renderSnapshot(result) {
    const s=result?.snapshot,d=s?.data??{},b=result?.boot,c=result?.coverage;
    el('machine').textContent=show(d.state);el('payment').textContent=show(d.payment_state);
    el('local-stock').textContent=show(d.local_stock);
    el('freshness').textContent=s?'Получено UTC: '+s.received_at+' · '+s.receipt_freshness+' · '+Math.floor(s.receipt_age_seconds)+' с назад':'Нет снимка';
    el('gaps').textContent=c?show(c.missing_through_last):'—';
    el('drops').textContent='Потери контроллера: '+show(b?.dropped_events);
    const dl=el('metadata');dl.replaceChildren();
    for(const k of ['boot_id','firmware_version','reset_reason','first_received_at','last_received_at'])field(dl,k,b?.[k]);
    field(dl,'uptime_ms',s?.uptime_ms);field(dl,'stored_count',c?.stored_count);field(dl,'last_sequence',c?.last_sequence);
    field(dl,'active_boot_confirmed',false);
    const root=el('groups');root.replaceChildren();
    for(const [name,keys] of groups){
      const section=make('section','');section.className='card';const list=make('dl','');
      section.append(make('h2',name),list);
      for(const key of keys)field(list,key,d[key]);
      root.append(section);
    }
  }
  function resetView(){
    renderSnapshot(null);clearPage();el('remote-stock').textContent='Серверный остаток: —';
  }
  function bootOptions(list){
    const select=el('boot');select.replaceChildren(make('option','Последняя впервые наблюдавшаяся'));
    select.options[0].value='';
    for(const b of list){
      const option=make('option',b.first_received_at+' · '+b.boot_id+' · '+show(b.reset_reason));
      option.value=b.boot_id;select.append(option);
    }
    if(selected&&!list.some(b=>b.boot_id===selected)){
      const option=make('option',selected+' (выбранная загрузка)');option.value=selected;select.append(option);
    }
    select.value=selected;
  }
  function query(after,bound,limit=100){
    const q=new URLSearchParams({after_seq:String(after),limit:String(limit)});
    if(bound!==null)q.set('through_seq',String(bound));
    if(el('source').value)q.set('source',el('source').value);
    if(el('level').value)q.set('level',el('level').value);
    return q;
  }
  function renderEvents(page,path){
    const body=el('events');body.replaceChildren();
    const lines=[];
    for(const e of page.events){
      const tr=make('tr','');
      for(const value of [e.diag_seq,e.uptime_ms,e.occurred_at,e.received_at,e.source,e.level,e.event_code,e.data])tr.append(make('td',show(value)));
      body.append(tr);
      lines.push('#'+e.diag_seq+' ['+e.source+']['+e.level+'] '+e.event_code+' uptime='+e.uptime_ms+'ms occurred='+show(e.occurred_at)+' received='+e.received_at+' '+show(e.data));
    }
    el('serial').value=lines.join('\n');el('copy').disabled=!lines.length;
    nextSeq=page.next_after_seq;el('next').disabled=!page.has_more;
    through=page.through_seq;
    el('page-info').textContent='Записей: '+page.events.length+' · диапазон ('+page.after_seq+', '+page.through_seq+'] · '+(page.has_more?'есть продолжение':'конец выбранного диапазона')+' · запоздавшие записи могут поступить позднее';
    const link=el('export');link.href=path+'/export?'+query(page.after_seq,page.through_seq,100);
    link.setAttribute('aria-disabled','false');
  }
  async function refresh(){
    if(busy)return;
    busy=true;const g=generation;
    try{
      const history=await get(base()+'/boots?limit=100');
      if(g!==generation)return;
      const previous=knownBoots.slice(100);
      knownBoots=[...history.boots,...previous.filter(b=>!history.boots.some(x=>x.boot_id===b.boot_id))];
      offset=knownBoots.length>100?offset:history.next_offset;
      el('older').disabled=offset===null;bootOptions(knownBoots);
      if(!history.boots.length&&!selected){resetView();message('Диагностических загрузок пока нет.');return;}
      const snap=await get(base()+'/snapshot'+(selected?'?boot_id='+encodeURIComponent(selected):''));
      if(g!==generation)return;
      if(pageBoot!==snap.boot.boot_id){pageBoot=snap.boot.boot_id;latest=true;through=null;}
      renderSnapshot(snap);
      const last=BigInt(snap.coverage.last_sequence??0);
      if(latest){el('after').value=String(last>100n?last-100n:0n);through=null;}
      const raw=el('after').value;
      if(!/^\d{1,19}$/.test(raw)||BigInt(raw)>maxSeq)throw new Error('Некорректный номер последовательности');
      const path=base()+'/boots/'+encodeURIComponent(pageBoot);
      const page=await get(path+'/events?'+query(raw,through));
      if(g!==generation)return;
      renderEvents(page,path);
      try{
        const remote=await get('/api/v1/monitor/'+encodeURIComponent(device));
        if(g!==generation)return;
        el('remote-stock').textContent='Серверный остаток: '+(remote.inventory?.map(x=>x.product_id+': '+show(x.quantity)).join(' · ')||'—');
      }catch{if(g===generation)el('remote-stock').textContent='Серверный остаток: недоступен';}
      if(g===generation)message('Данные прочитаны: '+new Date().toLocaleTimeString('ru-RU')+' · состояние аппарата не подтверждено');
    }catch(error){if(g===generation){resetView();message('Данные недоступны: '+error.message,true);}}
    finally{busy=false;if(g!==generation)void refresh();}
  }
  function change(){generation++;clearPage();void refresh();}
  el('apply-device').addEventListener('click',()=>{
    const value=el('device').value.trim();
    if(!/^[A-Za-z0-9_.-]{1,32}$/.test(value)){message('Некорректный идентификатор устройства',true);return;}
    device=value;selected='';knownBoots=[];offset=null;pageBoot=null;latest=true;through=null;resetView();change();
  });
  el('boot').addEventListener('change',()=>{selected=el('boot').value;pageBoot=null;latest=true;through=null;resetView();change();});
  for(const id of ['source','level','after'])el(id).addEventListener('change',()=>{latest=false;through=null;change();});
  el('latest').addEventListener('click',()=>{latest=true;through=null;change();});
  el('next').addEventListener('click',()=>{if(nextSeq!==null){el('after').value=String(nextSeq);latest=false;change();}});
  el('refresh').addEventListener('click',()=>void refresh());
  el('older').addEventListener('click',async()=>{
    if(busy||offset===null)return;
    busy=true;const g=generation;
    try{const p=await get(base()+'/boots?limit=100&offset='+offset);
      if(g!==generation)return;
      knownBoots.push(...p.boots.filter(b=>!knownBoots.some(x=>x.boot_id===b.boot_id)));
      offset=p.next_offset;bootOptions(knownBoots);el('older').disabled=offset===null;
    }catch(error){if(g===generation)message('История загрузок недоступна: '+error.message,true);}
    finally{busy=false;if(g!==generation)void refresh();}
  });
  el('copy').addEventListener('click',async()=>{
    try{await navigator.clipboard.writeText(el('serial').value);message('Текст страницы скопирован');}
    catch{el('serial').focus();el('serial').select();message('Выделен текст журнала. Нажмите Ctrl+C.');}
  });
  function schedule(){clearInterval(timer);if(el('auto').checked)timer=setInterval(()=>{if(el('auto').checked&&!document.hidden)void refresh();},5000);}
  el('auto').addEventListener('change',schedule);
  resetView();void refresh();schedule();
})();
