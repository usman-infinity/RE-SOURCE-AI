(() => {
  document.addEventListener('DOMContentLoaded', () => {
    const host = document.querySelector('.nav-admin') || document.querySelector('.topbar');
    if (!host) return;
    const bell = document.createElement('button');
    bell.type = 'button'; bell.className = 'notice-bell nav-circle';
    bell.setAttribute('aria-label', 'Notifications'); bell.setAttribute('aria-haspopup', 'dialog');
    bell.innerHTML = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" aria-hidden="true"><path d="M18 8a6 6 0 0 0-12 0c0 7-3 7-3 9h18c0-2-3-2-3-9M9 20a3 3 0 0 0 6 0" stroke-linecap="round" stroke-linejoin="round"/></svg><span class="notice-count" hidden></span>';
    host.prepend(bell);
    const dialog = document.createElement('dialog');
    dialog.className = 'notice-drawer'; dialog.setAttribute('aria-labelledby', 'notice-title');
    dialog.innerHTML = '<header><div><small>YOUR WORKSPACE</small><h2 id="notice-title">Notifications</h2></div><button type="button" class="notice-close" aria-label="Close notifications">×</button></header><div class="notice-toolbar"><button type="button" class="notice-refresh">Refresh</button><button type="button" class="notice-read-all">Mark all read</button></div><p class="notice-message" role="status" aria-live="polite"></p><div class="notice-feed"></div>';
    document.body.appendChild(dialog);
    const feed = dialog.querySelector('.notice-feed'), message = dialog.querySelector('.notice-message');
    const badge = bell.querySelector('.notice-count');
    let items = [], loading = false, revision = 0;
    const updateBadge = count => { badge.textContent = count > 99 ? '99+' : String(count); badge.hidden = !count; bell.setAttribute('aria-label', `Notifications${count ? `, ${count} unread` : ''}`); };
    const post = async path => { const response = await fetch(path, {method:'POST'}); if (!response.ok) throw Error('Could not update notifications. Please try again.'); };
    const openEntity = item => {
      if (window.__openEntityDetail) { dialog.close(); window.__openEntityDetail(item); return; }
      const type = item.type;
      const admin = window.__AUTH_USER__?.role === 'admin';
      const tab = admin ? 'admin' : type.startsWith('pickup_') || type.startsWith('dispatch_') ? 'requests' : type === 'listing_match' ? 'explore' : type.startsWith('listing_') ? 'inventory' : 'profile';
      if (tab === 'admin') window.__noticeAdminSection = type === 'flagged_listing' ? 'inventory' : 'accounts';
      window.__openNotice?.(tab, item.entity_id); dialog.close();
      document.querySelector('#content')?.scrollIntoView({behavior:'smooth', block:'start'});
      const find = () => { const node = [...document.querySelectorAll('[data-entity-id]')].find(el=>el.dataset.entityId===item.entity_id); if(node){node.classList.add('notice-target');node.scrollIntoView({behavior:'smooth',block:'center'});setTimeout(()=>node.classList.remove('notice-target'),4000);return true} return false; };
      if (!find()) { const observer = new MutationObserver(()=>{if(find())observer.disconnect()});observer.observe(document.getElementById('content'),{childList:true,subtree:true});setTimeout(()=>observer.disconnect(),5000); }
    };
    const render = () => {
      feed.replaceChildren();
      if (!items.length) { const p = document.createElement('p'); p.className='notice-empty'; p.textContent='No notifications yet. Updates will appear here.'; feed.appendChild(p); }
      for (const item of items) {
        const card = document.createElement('article'); card.className = 'notice-item' + (item.read_at ? '' : ' unread');
        const title = document.createElement('button'); title.type='button'; title.className='notice-item-title'; title.textContent=item.title;
        title.onclick = async () => { if (!item.read_at) { try { await post(`/api/notifications/${encodeURIComponent(item.id)}/read`); await load(); } catch (e) { message.textContent=e.message; return; } } openEntity(item); };
        const body = document.createElement('p'); body.textContent=item.body;
        const date = document.createElement('small'); const time = new Date(item.created_at); date.textContent=Number.isNaN(time.getTime()) ? item.created_at : time.toLocaleString();
        card.append(title, body, date);
        if (!item.read_at) { const read = document.createElement('button'); read.type='button'; read.className='notice-mark'; read.textContent='Mark as read'; read.onclick=async()=>{read.disabled=true;try{await post(`/api/notifications/${encodeURIComponent(item.id)}/read`);await load();}catch(e){message.textContent=e.message;read.disabled=false;}};card.appendChild(read); }
        feed.appendChild(card);
      }
      dialog.querySelector('.notice-read-all').disabled = !items.some(x=>!x.read_at);
    };
    async function load() {
      if (loading) return;
      loading=true; const version=++revision;
      try { const response=await fetch('/api/notifications', {cache:'no-store'}); const data=await response.json(); if(!response.ok)throw Error('Notifications could not be loaded. Please refresh.'); if(version!==revision)return;items=data.notifications||[];updateBadge(data.unread_count||0);message.textContent='';render(); }
      catch(e) { message.textContent=e.message || 'Notifications are unavailable.'; }
      finally { loading=false; }
    }
    bell.onclick=()=>{dialog.showModal();message.textContent='Loading notifications…';load();};
    dialog.querySelector('.notice-close').onclick=()=>dialog.close();
    dialog.addEventListener('click', e=>{if(e.target===dialog && e.clientX<dialog.getBoundingClientRect().left)dialog.close();});
    dialog.querySelector('.notice-refresh').onclick=load;
    dialog.querySelector('.notice-read-all').onclick=async()=>{try{await post('/api/notifications/read-all');await load();}catch(e){message.textContent=e.message;}};
    load();
    if ('EventSource' in window) {
      const stream = new EventSource('/api/notifications/stream');
      stream.addEventListener('notifications', event => { try { const data=JSON.parse(event.data);items=data.notifications||[];updateBadge(data.unread_count||0);message.textContent='';render(); } catch { load(); } });
      window.addEventListener('pagehide',()=>stream.close(),{once:true});
    }
    setInterval(()=>{if(!document.hidden)load();},15000);
    document.addEventListener('visibilitychange',()=>{if(!document.hidden)load();});
  });
})();
