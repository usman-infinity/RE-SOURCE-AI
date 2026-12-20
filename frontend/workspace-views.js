(() => {
  const h=(...args)=>window.React.createElement(...args), mode=()=>window.__DATA_MODE__||'real', role=()=>window.__AUTH_USER__?.role;
  async function request(path,data){const r=await fetch(path,data?{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({data})}:{});const j=await r.json();if(!r.ok)throw Error(j.detail||'Unable to complete the request.');return j;}
  const action=(label,fn)=>h('button',{type:'button',className:'workspace-action',onClick:fn},label);
  const open=tab=>window.__setTab?.(tab);
  const loading=()=>h('div',{className:'workspace-skeleton',role:'status','aria-label':'Loading workspace'});
  const failure=(error,retry)=>h('div',{className:'workspace-card',role:'alert'},h('p',null,error),action('Try again',retry));
  const card=(title,body,buttons=[])=>h('article',{className:'workspace-card',key:title},h('h3',null,title),h('p',null,body),...buttons);
  window.WorkspaceDashboard=function WorkspaceDashboard(){
    const R=window.React,[data,setData]=R.useState(null),[error,setError]=R.useState('');
    const load=async()=>{setError('');setData(null);try{
      const inventory=await request('/api/inventory?mode='+mode()),dispatch=await request('/api/dispatch?mode='+mode());
      const requests=role()==='donor'?await request('/api/donor/requests'):role()==='recipient'?await request('/api/my/pickup-requests'):null;
      const admin=role()==='admin'?await request('/api/admin/dashboard?mode='+mode()):null;
      const notices=await request('/api/notifications');const impact=await request('/api/impact?mode='+mode());
      const comparison=role()==='admin'?await request('/api/impact?mode='+(mode()==='demo'?'real':'demo')):null;const runs=dispatch.runs;
      const routes={};
      if(role()==='recipient')await Promise.all(runs.filter(x=>x.record.allocation_status==='CLAIMED').map(async ({record})=>{
        try{routes[record.record_id]=await request('/api/route',{receiver_name:record.claimed_by,allocations:[{record_id:record.record_id}]});}catch{}
      }));
      setData({inventory,dispatch:runs,requests:requests?.requests||[],admin,notices:notices.notifications,impact,comparison,routes});
    }catch(e){setError(e.message)}};
    R.useEffect(()=>{load()},[]);
    if(error)return failure(error,load);if(!data)return loading();
    const available=data.inventory.filter(x=>x.allocation_status==='AVAILABLE'),pending=data.requests.filter(x=>x.status==='pending'),incoming=data.dispatch.filter(x=>x.record.allocation_status==='CLAIMED');
    const expiring=available.filter(x=>x.expires_at&&Date.parse(x.expires_at)-Date.now()<3600000&&Date.parse(x.expires_at)>Date.now());
    let cards;
    if(role()==='donor')cards=[card('Active surplus',`${available.length} available listings`,[action('Post surplus',()=>open('donate'))]),card('Pickup requests',`${pending.length} awaiting your response`,[action('Review requests',()=>open('requests'))]),card('Approaching deadline',`${expiring.length} recorded deadlines within one hour`,[action('Review listings',()=>open('inventory'))]),card('Dispatch',`${incoming.length} assigned batches`,[action('Resume dispatch',()=>open('dispatch'))])];
    else if(role()==='recipient'){const area=String(window.__AUTH_USER__?.location||'').toLowerCase();const nearby=available.filter(x=>area&&String(x.location).toLowerCase().includes(area));const capacity=window.__AUTH_USER__?.capacity||0;
      cards=[card('Nearby listings',`${nearby.length} available in your stated area`,[action('Explore food',()=>open('explore'))]),card('Pickup requests',`${pending.length} awaiting a response`,[action('View requests',()=>open('requests'))]),card('Receiving capacity',`${capacity} people per day`,[action('Update profile',()=>open('profile'))]),card('Incoming dispatch',`${incoming.length} assigned batches. See saved runs for recorded ETA.`,[action('View dispatch',()=>open('dispatch'))])];
    }else{const approvals=(data.admin?.registered_accounts||[]).filter(x=>x.status==='PENDING').length;const exceptions=data.notices.filter(x=>['flagged_listing','dispatch_overdue'].includes(x.type)).length;
      cards=[card('Pending verifications',`${approvals} organization accounts awaiting review`,[action('Review accounts',()=>{window.__noticeAdminSection='accounts';open('admin')})]),card('Operational exceptions',`${exceptions} flagged or overdue notifications`,[action('Review notifications',()=>document.querySelector('.notice-bell')?.click())]),card('Impact',`${data.impact.rescued} completed handovers in ${mode()} mode · ${data.comparison?.rescued??0} in ${mode()==='demo'?'real':'demo'} mode`,[action('View impact',()=>open('impact'))]),card('Dispatch',`${incoming.length} active assignments`,[action('Review dispatch',()=>open('dispatch'))])];}
    const receiverDetails=role()==='recipient'?h('div',{className:'workspace-grid'},
      h('article',{className:'workspace-card'},h('h3',null,'Daily capacity'),
        h('p',null,`${incoming.reduce((n,x)=>n+Number(x.record.estimated_meals||0),0)} meals assigned of ${window.__AUTH_USER__?.capacity||0}`),
        h('progress',{max:Math.max(1,Number(window.__AUTH_USER__?.capacity||0)),value:incoming.reduce((n,x)=>n+Number(x.record.estimated_meals||0),0),'aria-label':'Assigned meals against daily capacity'})),
      ...incoming.map(({record,events})=>{const route=data.routes[record.record_id],accepted=data.requests.find(x=>x.listing_id===record.record_id&&x.status==='accepted');
        return h('article',{className:'workspace-card',key:record.record_id},h('h3',null,record.food_item),
          h('p',null,events.at(-1)?.stage||'Recovery needed'),
          h('p',null,accepted?`Pickup: ${accepted.pickup_location||'Confirm with donor'} · ${accepted.pickup_instructions||''}`:'Pickup details are available on accepted requests.'),
          h('p',null,route?`Estimated ${route.eta_minutes} min · ${route.route_distance_km} km straight-line planning distance`:'ETA unavailable.'),
          action('View dispatch',()=>open('dispatch')));})
    ):null;
    return h('section',{className:'view'},h('h2',null,'Today’s priorities'),h('div',{className:'workspace-grid'},...cards),receiverDetails,
      role()==='donor'?h(SafetyObservations,{rows:available,onSaved:load}):null,action('Refresh dashboard',load));
  };
  function SafetyObservations({rows,onSaved}){
    const R=window.React,[id,setId]=R.useState(''),[form,setForm]=R.useState({unit:'C'}),[message,setMessage]=R.useState(''),[busy,setBusy]=R.useState(false);
    const update=(key,value)=>setForm(v=>({...v,[key]:value}));
    const field=(label,key,type='text')=>h('label',null,label,h('input',{type,step:type==='number'?'any':undefined,value:form[key]??'',onChange:e=>update(key,e.target.value)}));
    const save=async e=>{e.preventDefault();setMessage('');if(!id){setMessage('Select a listing first.');return;}
      const data={};if(form.temperature!==undefined&&form.temperature!==''){data.temperature=Number(form.temperature);data.temperature_unit=form.unit;data.temperature_source=form.tempSource||'';}
      if(form.deadline){data.expires_at=new Date(form.deadline).toISOString();data.deadline_source=form.deadlineSource||'';}
      setBusy(true);try{await request('/api/listings/'+encodeURIComponent(id)+'/observations',data);setMessage('Observation saved.');setForm({unit:'C'});onSaved();}catch(err){setMessage(err.message);}finally{setBusy(false);}};
    return h('details',{className:'workspace-card'},h('summary',null,'Record storage temperature or deadline'),
      !rows.length?h('p',null,'Post an available listing first.'):h('form',{className:'workspace-form',onSubmit:save},
        h('label',null,'Listing',h('select',{value:id,required:true,onChange:e=>setId(e.target.value)},h('option',{value:''},'Choose listing'),...rows.map(r=>h('option',{key:r.record_id,value:r.record_id},r.food_item)))),
        field('Measured temperature','temperature','number'),h('label',null,'Unit',h('select',{value:form.unit,onChange:e=>update('unit',e.target.value)},h('option',{value:'C'},'°C'),h('option',{value:'F'},'°F'))),
        field('Temperature source','tempSource'),field('Deadline (local time)','deadline','datetime-local'),field('Deadline source','deadlineSource'),
        h('button',{className:'workspace-action',disabled:busy},busy?'Saving…':'Save observation')),
      message?h('p',{role:'status'},message):null);
  }
  window.DispatchResume=function DispatchResume(){
    const R=window.React,[runs,setRuns]=R.useState(null),[error,setError]=R.useState(''),[selected,setSelected]=R.useState(''),[values,setValues]=R.useState({}),[map,setMap]=R.useState(null);
    const load=async()=>{try{setError('');const data=await request('/api/dispatch?mode='+mode());setRuns(data.runs);}catch(e){setError(e.message)}};
    R.useEffect(()=>{load()},[]);
    const change=(key,value)=>setValues(v=>({...v,[key]:value}));
    const perform=async(id,path,data)=>{try{setError('');await request(path,data);setSelected('');setValues({});await load();}catch(e){setError(e.message)}};
    const field=(label,key,type='text')=>h('label',{key},label,h('input',{type,value:values[key]??'',onChange:e=>change(key,e.target.value)}));
    if(error)return failure(error,load);if(!runs)return loading();
    return h('section',{className:'workspace-resume'},h('h3',null,'Saved dispatch runs'),!runs.length?h('p',{className:'workspace-note'},'No saved assignments yet. Accept a pickup request to start a run.'):h('div',{className:'workspace-grid'},...runs.map(({record:r,events})=>{
      const last=events.at(-1)?.stage,id=r.record_id,active=selected===id;
      const controls=[];
      if(!last&&r.allocation_status==='CLAIMED')controls.push(action('Recover assignment',()=>perform(id,`/api/dispatch/${encodeURIComponent(id)}/resume`,{})));
      if(last==='Matched'&&['donor','admin'].includes(role()))controls.push(action('Record pickup',()=>setSelected(active?'':id)));
      if(last==='In Transit'&&['recipient','admin'].includes(role()))controls.push(action('Sign handover',()=>setSelected(active?'':id)));
      if(r.claimed_by)controls.push(action('View route',async()=>{try{const route=await request('/api/route',{receiver_name:r.claimed_by,allocations:[{record_id:id}]});setMap({id,points:route.map_points});}catch(e){setError(e.message)}}));
      const form=active?h('div',{className:'workspace-form'},...(last==='Matched'?[field('Courier','courier'),field('Vehicle','vehicle'),action('Confirm transit',()=>perform(id,`/api/transit/${id}`,{driver:values.courier||'Unrecorded',vehicle:values.vehicle||'Unrecorded'}))]:[field('Receiving signer','signed_by'),field('Confirmed weight (kg)','weight','number'),field('Confirmed meals','meals','number'),field('People served','people','number'),h('label',null,h('input',{type:'checkbox',checked:!!values.checked,onChange:e=>change('checked',e.target.checked)}),' Condition and pickup checked'),action('Confirm handover',()=>{if(!values.checked||!values.signed_by){setError('Enter the signer and confirm the checklist.');return;}perform(id,`/api/handover/${id}`,{signed_by:values.signed_by,condition_confirmed:true,pickup_confirmed:true,confirmed_weight_kg:values.weight?Number(values.weight):undefined,confirmed_meals:values.meals?Number(values.meals):undefined,confirmed_beneficiaries:values.people?Number(values.people):undefined});})])):null;
      return h('article',{className:'workspace-card',key:id,'data-entity-id':id},h('h3',null,r.food_item),h('p',null,`${r.claimed_by||'Unassigned'} · ${last||'Recovery needed'}`),...events.map(e=>h('p',{key:e.stage,className:'workspace-note'},`${e.stage} · ${new Date(e.time).toLocaleString()} · ${e.courier||e.signed_by||e.detail}`)),...controls,form,map?.id===id?h(window.ResourceRouteMap,{points:map.points}):null);
    })),action('Refresh runs',load));
  };
  window.ForecastProjection=function ForecastProjection(){
    const R=window.React,[data,setData]=R.useState(null),[error,setError]=R.useState(''),[form,setForm]=R.useState({day:new Date().toISOString().slice(0,10),category:'Hot Meal',kind:'history',supply:0,demand:0});
    const load=()=>request('/api/forecast/project?mode='+mode()).then(setData).catch(e=>setError(e.message));
    R.useEffect(()=>{load()},[]);
    const update=(key,val)=>setForm(v=>({...v,[key]:val}));
    const input=(label,key,type)=>h('label',{key},label,h('input',{type,value:form[key],onChange:e=>update(key,type==='number'?Number(e.target.value):e.target.value)}));
    const save=async e=>{e.preventDefault();try{await request('/api/forecast/inputs',{...form,is_demo:mode()==='demo'});setError('');await load();}catch(err){setError(err.message)}};
    const table = !data ? loading() : !data.rows.length
      ? h('p',null,'No historical observations yet. Add a past date to generate a forecast.')
      : h('div',{className:'forecast-table-wrap'},h('table',{className:'forecast-table'},
          h('thead',null,h('tr',null,...['Date','Category','Estimate','Approx. 95% mean CI','Samples'].map(x=>h('th',{key:x},x)))),
          h('tbody',null,...data.rows.map(x=>h('tr',{key:x.day+x.category},
            ...['day','category','estimate'].map(k=>h('td',{key:k},x[k])),
            h('td',null,x.confidence_low==null?'Insufficient history':`${x.confidence_low}–${x.confidence_high}`),h('td',null,x.samples))))));
    const daily={};for(const row of data?.rows||[])daily[row.day]=(daily[row.day]||0)+row.estimate;
    const max=Math.max(1,...Object.values(daily));
    const chart=Object.keys(daily).length?h('div',{className:'projection-chart',role:'img','aria-label':'Forecast estimates by day'},
      ...Object.entries(daily).map(([day,value])=>h('div',{key:day},h('b',null,Math.round(value)),h('i',{style:{height:Math.max(3,value/max*75)+'px'}}),h('small',null,day.slice(5))))):null;
    return h('section',{className:'workspace-card'},
      h('h3',null,'Future surplus forecast'),
      h('p',null,'Add dated history or scheduled event demand to project the next seven days.'),
      h('form',{className:'workspace-form',onSubmit:save},
        input('Date','day','date'),
        h('label',null,'Category',h('select',{value:form.category,onChange:e=>update('category',e.target.value)},...['Hot Meal','Bakery','Produce','Reusable Supplies'].map(x=>h('option',{key:x},x)))),
        h('label',null,'Input type',h('select',{value:form.kind,onChange:e=>update('kind',e.target.value)},h('option',{value:'history'},'Historical observation'),h('option',{value:'event'},'Scheduled extra demand'))),
        input('Supply','supply','number'),input('Demand / extra demand','demand','number'),
        h('button',{className:'workspace-action',type:'submit'},'Save observation')),
      chart,error?failure(error,load):table,data?h('p',{className:'workspace-note'},data.assumptions):null);

  };
  window.ImpactReport=function ImpactReport(){
    const R=window.React,[data,setData]=R.useState(null),[error,setError]=R.useState(''),[start,setStart]=R.useState(''),[end,setEnd]=R.useState(''),[reportMode,setReportMode]=R.useState(mode()),[applied,setApplied]=R.useState({});
    const load=async()=>{setError('');try{if(start&&end&&start>end)throw Error('Start date must precede end date.');const params=new URLSearchParams({mode:reportMode});if(start)params.set('start',start);if(end)params.set('end',end);setData(await request('/api/impact?'+params));setApplied({start,end,mode:reportMode});}catch(e){setError(e.message)}};
    R.useEffect(()=>{load()},[]);
    const download=(format)=>{if(!data)return;const rows=[['Mode',data.mode],['Start',applied.start||'All time'],['End',applied.end||'All time'],['Confirmed meals',data.meals],['Confirmed kg',data.kg],['Confirmed beneficiaries',data.beneficiaries],['Completed handovers',data.rescued],['Estimated meals',data.estimated_meals],['Estimated kg',data.estimated_kg],['Modeled kg CO2e',data.co2],['Modeled water liters',data.water_liters],...Object.entries(data.formula)];
      const csv=rows.map(row=>row.map(v=>'"'+String(v).replaceAll('"','""')+'"').join(',')).join('\n');const blob=new Blob([format==='json'?JSON.stringify({range:{start:applied.start,end:applied.end},...data},null,2):csv],{type:format==='json'?'application/json':'text/csv'});const url=URL.createObjectURL(blob),a=document.createElement('a');a.href=url;a.download='resource-impact.'+format;a.click();URL.revokeObjectURL(url);};
    const date=(label,value,set)=>h('label',null,label,h('input',{type:'date',value,onChange:e=>set(e.target.value)}));
    return h('section',{className:'view impact-report'},h('h2',null,'Impact report'),h('p',null,'Confirmed handover records and modeled environmental estimates.'),
      h('div',{className:'workspace-form'},date('From',start,setStart),date('To',end,setEnd),h('label',null,'Record mode',h('select',{value:reportMode,onChange:e=>setReportMode(e.target.value)},h('option',{value:'real'},'Real records only'),h('option',{value:'demo'},'Demo records only'))),action('Apply filters',load)),
      error?failure(error,load):!data?loading():h(R.Fragment,null,h('p',{className:'workspace-note'},`Showing ${applied.mode} records · ${applied.start||'Beginning'} to ${applied.end||'Present'}`),h('h3',null,'Confirmed outcomes'),h('div',{className:'workspace-grid'},...[
        ['Completed handovers',data.rescued],['Confirmed meals',data.meals],['Confirmed weight (kg)',data.kg],['Confirmed beneficiaries',data.beneficiaries]].map(([label,value])=>card(label,String(value)))),
      h('h3',null,'Modeled estimates'),h('div',{className:'workspace-grid'},card('Estimated meals',String(data.estimated_meals)),card('Estimated CO₂e avoided',`${data.co2} kg`),card('Estimated water saved',`${data.water_liters} L`)),
      h('div',{className:'workspace-card'},h('strong',null,'Methodology'),...Object.values(data.formula).map((v,i)=>h('p',{key:i},v))),
      h('div',{className:'profile-links'},action('Export CSV',()=>download('csv')),action('Export JSON',()=>download('json')),action('Print report',()=>window.print()))));
  };
})();
