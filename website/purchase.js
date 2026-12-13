const reference=new URLSearchParams(location.search).get('razorpay_payment_link_reference_id');
async function check(){
 const status=document.getElementById('status');
 if(!reference){status.textContent='Open this page from your checkout receipt.';return}
 try {
  const response=await fetch('/api/pro/status?reference='+encodeURIComponent(reference),{cache:'no-store'});
  if(!response.ok)throw Error();
  const {state}=await response.json();
  if(state==='active'){status.textContent='Payment confirmed. Look for your license in your purchase mailbox.';return}
  if(['refunded','revoked','expired','cancelled'].includes(state)){status.textContent='This purchase is '+state+'.';return}
  status.textContent='Waiting for payment confirmation. You can refresh this page safely.';
 }catch{status.textContent='Confirmation is temporarily unavailable. Checking again shortly.'}
 setTimeout(check,5000);
}
check();
