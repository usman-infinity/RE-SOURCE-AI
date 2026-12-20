(() => {
  const initializeHeader=()=>{
    if(document.querySelector('.single-row-header')) return;
    const header=document.querySelector('.shell > .topbar');
    const brand=header?.querySelector('.brand'),menu=document.getElementById('workspace-menu');
    const search=header?.querySelector('.searchbar'),actions=header?.querySelector('.nav-admin');
    if(!header||!brand||!menu||!search||!actions)return;

    const leading=document.createElement('div');leading.className='header-leading';
    const searchSlot=document.createElement('div');searchSlot.className='header-search';
    const searchTrigger=document.createElement('button');searchTrigger.type='button';
    searchTrigger.className='header-search-trigger';searchTrigger.setAttribute('aria-label','Search listings');
    const searchIcon='<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><circle cx="10.5" cy="10.5" r="6.5"/><path d="m16 16 5 5" stroke-linecap="round"/></svg>';
    searchTrigger.innerHTML=searchIcon;
    searchTrigger.addEventListener('click',()=>document.getElementById('searchgo')?.click());
    search.querySelector('#search')?.setAttribute('aria-label','Search food or area');
    const submit=search.querySelector('#searchgo');if(submit){submit.innerHTML=searchIcon;submit.setAttribute('aria-label','Search listings');}
    const title=brand.lastElementChild;if(title)title.textContent='RE:SOURCE AI';
    leading.append(menu,brand);searchSlot.append(search,searchTrigger);
    header.prepend(leading,searchSlot);header.append(actions);
    actions.classList.add('header-actions');
    const account=actions.querySelector('.workspace-account');
    if(account){
      account.innerHTML='<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" aria-hidden="true"><circle cx="12" cy="8" r="3.5"/><path d="M4.5 20c.7-4.2 3.4-6.5 7.5-6.5s6.8 2.3 7.5 6.5" stroke-linecap="round"/></svg>';
      account.setAttribute('aria-label','Account menu');account.title='Account menu';
    }
    const mode=actions.querySelector('.workspace-mode');
    if(mode){
      const role=window.__AUTH_USER__?.role;
      const label=role==='admin'?'Admin':role==='donor'?'Donor':'NGO';
      const demo=window.__DATA_MODE__==='demo';
      mode.replaceChildren();
      const roleText=document.createElement('span');roleText.textContent=label;
      const modeText=document.createElement('span');modeText.className='header-mode-label';modeText.textContent=demo?' · Demo':' · Live';
      mode.append(roleText,modeText);
      mode.title='Switch to '+(demo?'live':'demo')+' mode';
      mode.setAttribute('aria-label',label+', '+(demo?'demo':'live')+' mode. Switch mode');
    }
    actions.querySelectorAll('.admin-popover,#run-demo-header').forEach(node=>node.remove());
    header.classList.add('single-row-header');
  };
  if(document.readyState==='complete') initializeHeader();
  else {
    document.addEventListener('DOMContentLoaded',initializeHeader,{once:true});
    window.addEventListener('load',initializeHeader,{once:true});
  }
})();
