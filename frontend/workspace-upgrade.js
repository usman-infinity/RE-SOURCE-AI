(() => {
  const mode = () => window.__DATA_MODE__ || 'real';
  const get = async path => {
    let response;
    try { response=await fetch(path); }
    catch (_) { throw Error('Could not connect. Check your connection and try again.'); }
    let data;
    try { data=await response.json(); }
    catch (_) { throw Error('Listings are temporarily unavailable. Please try again.'); }
    if(!response.ok) throw Error(typeof data?.detail==='string'?data.detail:'Unable to load data. Please try again.');
    return data;
  };
  const text=(tag,value,cls='')=>{const node=document.createElement(tag);node.textContent=value;if(cls)node.className=cls;return node;};
  const button=(label,action)=>{const node=text('button',label,'workspace-action');node.type='button';node.onclick=action;return node;};
  function dialog(title){const node=document.createElement('dialog');node.className='workspace-dialog';const header=document.createElement('header');const close=button('×',()=>node.close());close.setAttribute('aria-label','Close');header.append(text('h2',title),close);node.append(header);node.addEventListener('close',()=>node.remove(),{once:true});document.body.append(node);return node;}
  function listingDetails(row,host){
    host.append(text('h3',row.food_item),text('p',`${row.hotel} · ${row.location}`),text('p',`${row.quantity} · ${row.storage_condition} · ${row.allocation_status}`));
    host.append(text('p',row.temperature!=null?`Recorded temperature ${row.temperature} °${row.temperature_unit} · ${row.temperature_source} · ${row.temperature_verified_at}`:'Temperature not recorded. Verify before collection.'));
    host.append(text('p',row.expires_at?`Recorded deadline ${row.expires_at} · ${row.deadline_source}`:`Estimated / unverified pickup window ${row.pickup_deadline||'Not provided'}`));
  }
  window.__openEntityDetail=async item=>{
    const node=dialog(item.title||'Record details'),body=text('div','Loading record…','workspace-dialog-body');node.append(body);node.showModal();
    try{
      const role=window.__AUTH_USER__?.role,type=item.type||'',id=item.entity_id;let record,tab;
      if(role==='admin'&&(type.startsWith('pickup_')||type.startsWith('dispatch_'))){
        record=await get('/api/admin/pickup-requests/'+encodeURIComponent(id));tab='dispatch';
      }else if(role==='admin'){
        const data=await get('/api/admin/dashboard?mode='+mode());
        if(type==='flagged_listing'){record=data.inventory.find(x=>x.record_id===id);tab='admin';}
        else{record=(data.registered_accounts||[]).find(x=>x.organization_id===id||x.email===id);tab='admin';}
      }else if(type.startsWith('pickup_')||type.startsWith('dispatch_')){
        const data=await get(role==='donor'?'/api/donor/requests':'/api/my/pickup-requests');record=data.requests.find(x=>x.id===id);tab=type.startsWith('dispatch_')?'dispatch':'requests';
      }else if(type.startsWith('listing_')){
        const data=await get('/api/inventory?mode='+mode());record=data.find(x=>x.record_id===id);tab=type==='listing_match'?'explore':'inventory';
      }else{const data=await get('/api/profile');record=data.profile;tab='profile';}
      body.replaceChildren();if(!record){body.append(text('p','This record is archived, removed, or unavailable in the current mode.'));return;}
      if(record.food_item)listingDetails(record,body);
      else if(record.food_title)body.append(text('h3',record.food_title),text('p',`${record.status} · ${record.pickup_window}`),text('p',record.notes||'No additional notes.'));
      else body.append(text('h3',record.org_name||record.name),text('p',`${record.status||''} · ${record.location||''}`));
      body.append(button('Open workspace',()=>{node.close();if(tab==='admin')window.__noticeAdminSection=type==='flagged_listing'?'inventory':'accounts';window.__openNotice?.(tab,tab==='dispatch'?(record.listing_id||id):id);}));
    }catch(error){body.replaceChildren(text('p',error.message),button('Close',()=>node.close()));}
  };
  document.addEventListener('DOMContentLoaded',()=>{
    const host=document.querySelector('.nav-admin');
    if(host){
      const modeButton=button(mode()==='demo'?'Demo mode':'Live mode',()=>{const url=new URL(location.href);if(mode()==='demo')url.searchParams.delete('mode');else url.searchParams.set('mode','demo');location.assign(url);});modeButton.className='workspace-mode';host.append(modeButton);
      const account=button(({admin:'Admin',donor:'Donor',recipient:'NGO'})[window.__AUTH_USER__?.role]||'Account',()=>{const node=dialog('Account'),body=text('div','','workspace-dialog-body'),user=window.__AUTH_USER__||{};body.append(text('strong',user.org_name||'RE:SOURCE AI'),text('p',`${user.name||''} · ${user.role_label||''}`));if(user.role!=='admin')body.append(button('Open profile',()=>{node.close();window.__setTab?.('profile');}));const form=document.createElement('form');form.method='post';form.action='/auth/logout';const sign=text('button','Sign out','workspace-action');sign.type='submit';form.append(sign);body.append(form);node.append(body);node.showModal();});account.className='workspace-account';account.setAttribute('aria-label','Account menu');host.append(account);
    }
    if(mode()==='demo'){const banner=text('div','Demo mode · Displayed records and impact are simulated.','workspace-demo-banner');document.querySelector('.topbar')?.after(banner);}
    window.addEventListener('resource-search',event=>{
      const node=dialog('Search listings'),body=text('div','','workspace-dialog-body');node.append(body);
      const input=document.createElement('input');input.type='search';input.placeholder='Search food, donor or area';input.value=event.detail.query||'';input.setAttribute('aria-label','Search listings');body.append(input);
      const filters=text('div','','workspace-form');body.append(filters);
      const select=(label,options,value)=>{const wrap=text('label',label),el=document.createElement('select');for(const option of options){const o=text('option',option);el.append(o);}el.value=value||options[0];wrap.append(el);filters.append(wrap);return el;};
      const category=select('Category',['All food','Hot Meal','Bakery','Produce','Reusable Supplies'],event.detail.category);
      const time=select('Pickup window',['Any pickup time','Within 2 hours','Today','Tomorrow'],event.detail.time);

      const results=text('div','Loading listings…','workspace-search-results');body.append(results);node.showModal();let rows=[],timer;
      const render=()=>{const q=input.value.trim().toLowerCase(),cat=category.value;const found=rows.filter(r=>{
        const deadline=Date.parse(r.expires_at||''),now=new Date(),tomorrow=new Date(now);tomorrow.setDate(now.getDate()+1);
        const timeMatch=time.value==='Any pickup time'||(Number.isFinite(deadline)&&(time.value==='Within 2 hours'?deadline>=Date.now()&&deadline<=Date.now()+7200000:time.value==='Today'?new Date(deadline).toDateString()===now.toDateString():new Date(deadline).toDateString()===tomorrow.toDateString()));
        return (!q||`${r.food_item} ${r.hotel} ${r.location}`.toLowerCase().includes(q))&&(cat==='All food'||r.category===cat)&&timeMatch;
      });results.replaceChildren();if(!found.length)results.append(text('p','No matching listings. Try another search.'));for(const row of found){const card=text('article','','workspace-search-card');listingDetails(row,card);card.append(button('View listing',()=>{node.close();window.__openEntityDetail({type:'listing_match',entity_id:row.record_id,title:'Listing details'});}));results.append(card);}};
      input.oninput=()=>{clearTimeout(timer);timer=setTimeout(render,250);};category.onchange=render;time.onchange=render;
      get('/api/inventory?mode='+mode()).then(data=>{if(!Array.isArray(data))throw Error('Listings are temporarily unavailable. Please try again.');rows=data.filter(x=>x.allocation_status==='AVAILABLE');render();}).catch(error=>results.replaceChildren(text('p',error.message),button('Retry',()=>{node.close();window.dispatchEvent(new CustomEvent('resource-search',{detail:event.detail}));})));
      node.addEventListener('close',()=>clearTimeout(timer),{once:true});
    });
  });
  function RouteMapCanvas({points=[]}){
    const React=window.React,h=React.createElement,container=React.useRef(null),map=React.useRef(null);
    const [status,setStatus]=React.useState(''),[config,setConfig]=React.useState({}),[road,setRoad]=React.useState(null);
    const key=JSON.stringify(points);
    React.useEffect(()=>{get('/api/map/config').then(setConfig).catch(()=>setStatus('Local map data is unavailable.'));},[]);
    React.useEffect(()=>{
      if(!container.current||!window.L||points.length<2)return;
      const L=window.L,instance=L.map(container.current);map.current=instance;
      const coords=points.map(p=>[Number(p.lat),Number(p.lon)]);
      if(config.tiles){const layer=L.tileLayer('/api/map/tiles/{z}/{x}/{y}',{attribution:'Local map data',maxZoom:18}).addTo(instance);
        layer.on('tileerror',()=>setStatus('Some local map tiles are unavailable. Pins remain visible.'));}
      points.forEach((p,i)=>L.marker(coords[i]).addTo(instance).bindPopup(text('span',`${p.name} · ${p.zone}`)));
      L.polyline(coords,{color:'#24734d',dashArray:'6 6'}).addTo(instance);instance.fitBounds(coords,{padding:[25,25],maxZoom:14});
      return()=>{instance.remove();map.current=null;};
    },[key,config.tiles]);
    const roadRoute=async()=>{setStatus('Requesting local road route…');try{const response=await fetch('/api/map/route',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({data:{points}})});const data=await response.json();if(!response.ok)throw Error(data.detail||'Local routing unavailable.');setRoad(data);if(map.current&&window.L)window.L.geoJSON(data.geometry,{style:{color:'#216c9b',weight:5}}).addTo(map.current);setStatus('Road estimate from local routing service.');}catch(error){setStatus(error.message);}};
    if(points.length<2)return h('p',{className:'workspace-note'},'Map coordinates are unavailable for this route.');
    return h('div',{className:'workspace-map'},h('div',{ref:container,className:'workspace-map-canvas','aria-label':'Pickup and drop-off map'}),h('p',null,points.map(p=>`${p.name} (${p.zone})`).join(' → ')),h('small',null,config.tiles?'Pins may represent area centroids.':'Local basemap unavailable. Pins may represent area centroids.'),config.routing?h('button',{type:'button',className:'workspace-action',onClick:roadRoute},'Get local road route'):null,status?h('p',{role:'status'},status):null,road?h('strong',null,`${road.distance_km} km · ${road.eta_minutes} min estimated`):null);
  }
  class MapBoundary extends window.React.Component {
    constructor(props){super(props);this.state={failed:false};}
    static getDerivedStateFromError(){return {failed:true};}
    render(){
      if(this.state.failed)return window.React.createElement('div',{className:'workspace-card',role:'alert'},
        'The map could not be displayed. Confirm pickup and drop-off details manually. ',
        window.React.createElement('button',{type:'button',className:'workspace-action',onClick:()=>this.setState({failed:false})},'Retry map'));
      return this.props.children;
    }
  }
  window.ResourceRouteMap=function ResourceRouteMap(props){
    return window.React.createElement(MapBoundary,null,window.React.createElement(RouteMapCanvas,props));
  };
})();
