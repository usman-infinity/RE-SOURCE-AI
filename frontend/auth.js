(() => {
  const tabs=[...document.querySelectorAll('[data-mode]')];
  const forms={signin:document.querySelector('#signin-form'),signup:document.querySelector('#signup-form'),admin:document.querySelector('#admin-form')};
  const feedback=document.querySelector('#auth-feedback');
  const category=document.querySelector('#org-category');
  const accountType=document.querySelector('#account-type');
  const categories={donor:['Restaurant','Bakery','University Cafeteria','Catering','Wedding Hall','Grocery Store'],recipient:['NGO','Shelter','Community Kitchen','Food Bank']};
  const updateCategories=()=>{category.replaceChildren(...categories[accountType.value].map(value=>{const option=document.createElement('option');option.value=value;option.textContent=value;return option}));document.querySelector('#category-label').firstChild.textContent=accountType.value==='donor'?'Donor category':'Recipient category'};
  const showMode=mode=>{tabs.forEach(tab=>{const selected=tab.dataset.mode===mode;tab.classList.toggle('selected',selected);tab.setAttribute('aria-selected',String(selected))});Object.entries(forms).forEach(([key,form])=>form.hidden=key!==mode);feedback.hidden=true;feedback.textContent='';feedback.classList.remove('error')};
  tabs.forEach(tab=>tab.addEventListener('click',()=>showMode(tab.dataset.mode)));
  accountType.addEventListener('change',updateCategories);updateCategories();
  async function submit(form,path){
    const button=form.querySelector('.auth-submit');button.disabled=true;button.textContent='Please wait…';feedback.hidden=true;
    const data=Object.fromEntries(new FormData(form).entries());
    try{
      const response=await fetch(path,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({data})});
      const result=await response.json();if(!response.ok)throw Error(result.detail||'Could not complete your request.');
      feedback.textContent=result.message||(result.user?.status==='PENDING'?'Account created. Your organization is waiting for Super Admin approval.':'Signed in successfully.');feedback.classList.remove('error');feedback.hidden=false;
      window.setTimeout(()=>{window.location.assign(result.redirect_to||'/')},result.user?.status==='PENDING'?1100:350);
    }catch(error){feedback.textContent=error.message;feedback.classList.add('error');feedback.hidden=false;button.disabled=false;button.innerHTML=button.dataset.label}
  }
  Object.entries({'#signin-form':'/api/auth/login','#signup-form':'/api/auth/register','#admin-form':'/api/auth/admin-login'}).forEach(([selector,path])=>{const form=document.querySelector(selector);const button=form.querySelector('.auth-submit');button.dataset.label=button.innerHTML;form.addEventListener('submit',event=>{event.preventDefault();submit(form,path)})});
  const params=new URLSearchParams(location.search);if(params.get('mode')==='admin')showMode('admin');
})();
