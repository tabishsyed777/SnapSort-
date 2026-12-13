export default {
 async fetch(request,env){
  const url=new URL(request.url),path=url.pathname;
  if(!path.startsWith('/api/')) return env.ASSETS.fetch(request);
  const method=request.method;
  const ok=method==='GET'?['/api/reviews','/api/pro/offer','/api/pro/status']:method==='POST'?['/api/reviews','/api/pro/checkout']:[];
  if(!ok.includes(path))return new Response('Not found',{status:404});
  const origin='https://snapsort.tabzzdev.workers.dev';
  const options={method,redirect:'manual',headers:{accept:'application/json'}};
  if(method==='POST'){
   if(request.headers.get('origin')!==url.origin)return new Response(null,{status:403});
   if(request.headers.get('content-type')?.split(';')[0]!=='application/json')return new Response(null,{status:415});
   if(Number(request.headers.get('content-length'))>8192)return new Response(null,{status:413});
   options.headers.origin=origin;
   options.headers['content-type']='application/json';
   options.body=request.body;
  }
  const response=await fetch(origin+path+url.search,options);
  return new Response(response.body,{status:response.status,headers:{'content-type':'application/json','cache-control':'no-store'}});
 }
}
