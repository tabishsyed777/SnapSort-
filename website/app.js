(() => {
  const $ = (selector, root = document) => root.querySelector(selector);
  const $$ = (selector, root = document) => [...root.querySelectorAll(selector)];
  const viewer = $('#viewerOverlay'), upgrade = $('#upgradeOverlay'), license = $('#licenseOverlay');
  let toastTimer;
  const open = element => { element.classList.add('open'); element.setAttribute('aria-hidden','false'); document.body.style.overflow='hidden'; const focusable=$('button,input,a',element); if(focusable) setTimeout(()=>focusable.focus(),80); };
  const close = element => { element.classList.remove('open'); element.setAttribute('aria-hidden','true'); if(!$$('.overlay.open').length) document.body.style.overflow=''; };
  const showToast = message => { const toast=$('#toast'); $('span',toast).textContent=message; toast.classList.add('show'); clearTimeout(toastTimer); toastTimer=setTimeout(()=>toast.classList.remove('show'),2400); };
  $$('[data-open-upgrade]').forEach(button=>button.addEventListener('click',()=>open(upgrade)));
  $$('[data-open-viewer]').forEach(button=>button.addEventListener('click',()=>open(viewer)));
  $$('.shot').forEach(button=>button.addEventListener('click',()=>open(viewer)));
  $$('[data-close-viewer]').forEach(button=>button.addEventListener('click',()=>close(viewer)));
  $$('[data-close-upgrade]').forEach(button=>button.addEventListener('click',()=>close(upgrade)));
  $$('[data-close-license]').forEach(button=>button.addEventListener('click',()=>close(license)));
  [viewer,upgrade,license].forEach(layer=>layer.addEventListener('click',event=>{if(event.target===layer)close(layer)}));
  $('#undoRename').addEventListener('click',()=>{close(viewer);showToast('Rename restored');});
  $('#favoriteBtn').addEventListener('click',event=>{const button=event.currentTarget;const selected=button.classList.toggle('selected');button.innerHTML=selected?'♥ <span>Favorited</span>':'♡ <span>Favorite</span>';});
  $('#copyText').addEventListener('click',async event=>{try{await navigator.clipboard.writeText("Payment failed\nWe couldn't process your card.\nTry again");event.currentTarget.textContent='Copied';setTimeout(()=>event.currentTarget.textContent='Copy',1200)}catch{showToast('Select and copy the detected text')}});
  try { localStorage.removeItem('snapsort-demo-license'); } catch { /* Storage can be disabled. */ }
  const buy = $('#getPro');
  const deadline = Date.parse('2026-12-26T00:00:00+05:30');
  let closed = false;
  function endOffer(){
    closed = true;
    buy.disabled = true;
    buy.textContent = 'Checkout paused';
    $('.holiday').hidden = true;
    $('.holiday').style.display='none';
    $('#pricing .section-intro').innerHTML='<h2>SnapSort Pro</h2><p>The Christmas offer has ended. New purchases are paused.</p>';
    $('.pro-pill').textContent='OFFER ENDED';
    $('.pro-plan .plan-price').textContent='Paused';
    $('.pro-plan .plan-price + p').textContent='Existing licenses remain valid.';
    $('.selected-plan strong').textContent='Paused';
    $('.selected-plan small').textContent='Offer ended';
    $('.guarantee').textContent='Existing licenses remain valid.';
    $$('.upgrade-link, .pro-plan button').forEach(el=>el.textContent='Pro details');
    $$('label[for="purchaseEmail"], #purchaseEmail').forEach(el=>el.style.display='none');
  }
  function checkDeadline(){
    if(closed) return;
    const remaining=deadline-Date.now();
    if(remaining<=0) endOffer();
    else setTimeout(checkDeadline,Math.min(remaining,2147483647));
  }
  checkDeadline();
  buy.disabled = true;
  function unavailable(){
    if(closed) return;
    buy.disabled=true;
    buy.textContent='Checkout unavailable';
    $('#purchaseEmail').disabled=true;
    $('.pro-plan button').textContent='View Pro details';
    $('.pro-plan .plan-price + p').textContent='Checkout is currently unavailable.';
  }
  async function offer() {
    if(closed) return;
    try {
      const response = await fetch('/api/pro/offer',{cache:'no-store'});
      if (!response.ok) throw Error();
      const data = await response.json();
      if(closed || data.ended || Date.now()>=deadline) return endOffer();
      if(data.cents!==1000 || !data.available) return unavailable();
      buy.textContent = data.test ? 'TEST checkout · no charge' : 'Get Pro';
      buy.disabled = false;
    } catch { unavailable(); }
  }
  offer();
  buy.onclick = async () => {
    if(closed || Date.now()>=deadline) return endOffer();
    const email = $("#purchaseEmail");
    if (!email.reportValidity()) return;
    buy.disabled = true;
    try {
      const response = await fetch('/api/pro/checkout',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({email:email.value.trim()})});
      if (response.status===410) return endOffer();
      if (!response.ok) throw Error();
      const {url} = await response.json();
      location.assign(url);
    } catch { buy.disabled=closed; showToast('Checkout unavailable. Please try again.'); }
  };
  $('#showLicense').addEventListener('click',()=>{close(upgrade);open(license)});
  const search=$('#searchInput');
  search.addEventListener('input',()=>{
    const term=search.value.trim().toLowerCase();let visible=0;
    $$('.shot').forEach(shot=>{const match=!term||shot.dataset.shot.toLowerCase().includes(term)||shot.textContent.toLowerCase().includes(term);shot.hidden=!match;if(match)visible++});
    let empty=$('#searchEmpty');if(!visible){if(!empty){empty=document.createElement('div');empty.id='searchEmpty';empty.className='search-empty';empty.textContent='No screenshots found. Try another phrase.';$('#shotGrid').after(empty)}}else empty?.remove();
  });
  document.addEventListener('keydown',event=>{
    if(event.key==='Escape'){[viewer,upgrade,license].forEach(layer=>close(layer));return}
    if((event.metaKey||event.ctrlKey)&&event.key.toLowerCase()==='k'){event.preventDefault();search.focus();return}
    if(event.key==='/'&&!['INPUT','TEXTAREA'].includes(document.activeElement.tagName)){event.preventDefault();search.focus();return}
    if(event.key==='f'&&document.activeElement.tagName!=='INPUT'&&!viewer.classList.contains('open')){event.preventDefault();open(viewer)}
  });
  let sequence=0;
  document.addEventListener('keydown',event=>{if(viewer.classList.contains('open')&&(event.key==='ArrowRight'||event.key==='ArrowLeft')){sequence++;$('.viewer-details .eyebrow').textContent=event.key==='ArrowRight'?'SCREENSHOT · YESTERDAY, 5:42 PM':'SCREENSHOT · TODAY, 2:14 PM';$('.viewer-details h2').textContent=event.key==='ArrowRight'?'Q3-campaign-metrics':'Payment-failed-error';}});
  // Demo affordance: search has both / and Command-K shortcuts, matching the app shell.
})();
