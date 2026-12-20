const test=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');

class Element {
  constructor(tag){this.tag=tag;this.children=[];this.listeners={};this.value='';this.textContent='';}
  append(...nodes){this.children.push(...nodes);}
  replaceChildren(...nodes){this.children=nodes;}
  setAttribute(k,v){this[k]=v;}
  addEventListener(k,fn){this.listeners[k]=fn;}
  showModal(){this.open=true;}
  close(){this.open=false;this.listeners.close?.();}
  remove(){}
}
function searchEnvironment(fetchOverride){
  const handlers={},body=new Element('body');
  const document={body,createElement:t=>new Element(t),querySelector:()=>null,
    addEventListener:(k,fn)=>handlers['document:'+k]=fn};
  const window={React:{Component:class {}},__DATA_MODE__:'real',addEventListener:(k,fn)=>handlers[k]=fn,
    dispatchEvent:()=>{throw Error('Unexpected navigation event');}};
  const context={window,document,location:{assign:()=>{throw Error('Unexpected navigation');}},
    fetch:fetchOverride|| (async()=>({ok:true,json:async()=>[{record_id:'1',food_item:'Rice',hotel:'Campus',
      location:'Central',category:'Hot Meal',quantity:'10 meals',storage_condition:'Hot Holding',allocation_status:'AVAILABLE'}]})),
    setTimeout,clearTimeout,URL,CustomEvent:class {}};
  vm.runInNewContext(fs.readFileSync('frontend/workspace-upgrade.js','utf8'),context);
  handlers['document:DOMContentLoaded']();
  return {handlers,body,window};
}
function flatten(node){return [node.textContent||'',...(node.children||[]).map(flatten)].join(' ');}

test('search handles non-JSON server responses with a retry message',async()=>{
  const {handlers,body}=searchEnvironment(async()=>({ok:false,json:async()=>{throw SyntaxError('Unexpected token I');}}));
  handlers['resource-search']({detail:{query:'Rice',category:'All food',time:'Any pickup time'}});
  await new Promise(r=>setTimeout(r,0));
  const results=body.children[0].children[1].children[2];
  assert.match(flatten(results),/temporarily unavailable/);
  assert.match(flatten(results),/Retry/);
  assert.doesNotMatch(flatten(results),/Unexpected token/);
});
test('global search debounces without changing navigation and resets on close',async()=>{
  const {handlers,body}=searchEnvironment();
  handlers['resource-search']({detail:{query:'Rice',category:'All food',time:'Any pickup time'}});
  const dialog=body.children[0],section=dialog.children[1],input=section.children[0],results=section.children[2];
  await new Promise(r=>setTimeout(r,0));
  assert.match(flatten(results),/Rice/);
  input.value='Missing';input.oninput();
  await new Promise(r=>setTimeout(r,300));
  assert.match(flatten(results),/No matching listings/);
  dialog.close();assert.equal(dialog.open,false);
});
test('role dashboards render loading, empty and role-specific states',()=>{
  let state=[];
  const React={createElement:(type,props,...children)=>({type,props,children}),
    useState:()=>[state.shift(),()=>{}],useEffect:()=>{},Fragment:'fragment'};
  const window={React,__AUTH_USER__:{role:'donor'},__DATA_MODE__:'real'};
  vm.runInNewContext(fs.readFileSync('frontend/workspace-views.js','utf8'),{window,Date,URLSearchParams});
  const render=()=>window.WorkspaceDashboard();
  const strings=node=>typeof node==='string'?node:node&&node.children?node.children.map(strings).join(' '):'';
  state=[null,''];assert.equal(render().props.role,'status');
  const data={inventory:[],dispatch:[],requests:[],notices:[],impact:{rescued:0}};
  state=[data,''];assert.match(strings(render()),/Active surplus/);
  window.__AUTH_USER__={role:'recipient',capacity:120};
  state=[data,''];assert.match(strings(render()),/Daily capacity/);
  window.__AUTH_USER__={role:'admin'};state=[data,''];assert.match(strings(render()),/Pending verifications/);
  state=[null,'Connection failed'];assert.match(strings(render()),/Try again/);
});
test('narrow layouts provide stacked forms and scrollable tables',()=>{
  const css=fs.readFileSync('frontend/workspace-upgrade.css','utf8');
  assert.match(css,/@media\(max-width:420px\)/);
  assert.match(css,/\.forecast-table-wrap\{[^}]*overflow:auto/);
  assert.match(css,/\.forecast-table th\{[^}]*position:sticky/);
});
