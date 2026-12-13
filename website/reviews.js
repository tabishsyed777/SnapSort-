(() => {
 const labels={interface:"Website interface",download:"Download experience",clarity:"Clarity of instructions"};
 const summary=document.querySelector(".rv-summary");
 const local=location.protocol==="file:";
 const form=document.querySelector("#review-form");
 const key="snapsort-review-v1";
 const feed=document.querySelector(".rv-feed");
 let signature="";
 function cards(items){
   if(!feed || !Array.isArray(items))return;
   const next=JSON.stringify(items);
   if(signature===next)return;
   signature=next;
   feed.replaceChildren();
   feed.hidden=!items.length;
   if(!items.length)return;
   const list=document.createElement("div");
   list.className="rv-list";
   const add=(parent,tag,text)=>{
     const el=document.createElement(tag);
     el.textContent=text;
     parent.append(el);
     return el;
   };
   const bar=add(feed,"div","");
   bar.className="rv-bar";
   add(bar,"strong","Latest reviews");
   const controls=add(bar,"div","");
   const prev=add(controls,"button","←");
   prev.setAttribute("aria-label","Previous reviews");
   const range=add(controls,"span","");
   range.setAttribute("aria-live","polite");
   const nextBtn=add(controls,"button","→");
   nextBtn.setAttribute("aria-label","Next reviews");
   feed.append(list);
   let start=0;
   function draw(){
     const size=window.innerWidth<740?1:3;
     start=Math.floor(start/size)*size;
     const end=Math.min(start+size,items.length);
     list.replaceChildren();
     for(const item of items.slice(start,end)){
       const card=add(list,"article","");
       const top=add(card,"div","");
       add(top,"strong",item.name);
       add(top,"span","★ "+Number(item.rating).toFixed(1)+" / 5");
       const body=add(card,"p",item.description);
       body.dir="auto";
       if(item.description.length>135){
         const more=add(card,"button","Read more");
         more.setAttribute("aria-expanded","false");
         const toggle=open=>{
           body.textContent=open?item.description:Array.from(item.description).slice(0,135).join("")+"…";
           more.textContent=open?"Show less":"Read more";
           more.setAttribute("aria-expanded",String(open));
         };
         toggle(false);
         more.onclick=()=>toggle(more.getAttribute("aria-expanded")!=="true");
       }
     }
     range.textContent=(size===1?String(end):(start+1)+"–"+end)+" of "+items.length;
     prev.disabled=start===0;
     nextBtn.disabled=end===items.length;
     controls.hidden=items.length<=size;
     prev.onclick=()=>{start-=size;draw()};
     nextBtn.onclick=()=>{start+=size;draw()};
   }
   draw();
   breakpoint.onchange=draw;
 }
 const breakpoint=matchMedia("(max-width:739px)");
 function render(data){
   cards(data?.reviews);
   const total=data?.total;
   const rows=Object.entries(labels).map(([id,label])=>{
     const n=total?Number(data[id]):0;
     return '<div class="rv-score"><span>'+label+'</span><span aria-hidden="true" class="rv-strip" style="--fill:'+n*20+'%">★★★★★</span><b aria-label="'+(n?n.toFixed(1)+' out of 5':'Unrated')+'">'+(n?n.toFixed(1):'—')+'</b></div>';
   }).join("");
   const count=total==null?"Ratings unavailable":total===0?"No reviews yet":total.toLocaleString()+" review"+(total===1?"":"s");
   summary.innerHTML='<strong class="rv-title">'+count+'</strong>'+rows;
   const note=document.createElement("p");
   note.textContent=total==null?(local?"Open the hosted website to see ratings.":"Ratings could not be loaded. Try again later."):total===0?"Be the first to share your experience.":data.users+" of "+total+" submissions report current use of SnapSort. Counts are self-reported.";
   summary.append(note);
 }
 async function refresh(){
   if(local)return render(null);
   try{
     const res=await fetch("/api/reviews",{cache:"no-store"});
     if(!res.ok)throw Error();
     const data=await res.json();
     if(!Number.isInteger(data.total)||!Number.isInteger(data.users))throw Error();
     render(data);
   }catch{render(null)}
 }
 refresh();
 if(feed){
   document.addEventListener("visibilitychange",()=>{if(!document.hidden)refresh()});
   setInterval(()=>{if(!document.hidden && !feed.matches(":focus-within") && !feed.querySelector('[aria-expanded="true"]'))refresh()},60000);
 }
 window.addEventListener("pageshow",e=>{if(e.persisted)refresh()});
 const download=document.querySelector("#download a.button");
 if(download){
   download.addEventListener("click",()=>{
     document.querySelector("#rv-invite").hidden=false;
   });
 }
 if(!form)return;
 const share=document.querySelector(".share-link");
 share.onclick=async()=>{
    if(local){share.textContent="Hosted link required";return}
    const link=new URL("reviews.html",location.href).href;
    try{await navigator.clipboard.writeText(link);share.textContent="Link copied";setTimeout(()=>share.textContent="Copy review link",2200)}
    catch{prompt("Copy this review link",link)}
 };
 const error=document.querySelector("#review-error");
 const submit=form.querySelector("button");
 if(local){error.textContent="File preview only. Open the hosted website to submit.";submit.disabled=true}
 for(const [id,title] of Object.entries(labels)){
   const row=document.createElement("div");
   row.className="rv-field";
   row.innerHTML='<span id="label-'+id+'">'+title+'</span><div class="rv-stars" role="radiogroup" aria-labelledby="label-'+id+'"></div>';
   const stars=row.lastElementChild;
   function paint(n){Array.from(stars.children).forEach((label,i)=>label.classList.toggle("lit",i<n))}
   for(let n=1;n<=5;n++){
     const label=document.createElement("label");
     label.innerHTML='<input required type="radio" name="'+id+'" value="'+n+'" aria-label="'+n+' out of 5"><svg aria-hidden="true" viewBox="0 0 24 24"><path d="M12 1.7 15.25 8.3 22.55 9.36 17.27 14.5 18.52 21.77 12 18.34 5.48 21.77 6.73 14.5 1.45 9.36 8.75 8.3Z"/></svg>';
     label.onpointerenter=()=>paint(n);
     label.onchange=()=>paint(n);
     stars.append(label);
   }
   stars.onpointerleave=()=>paint(Number(form.elements.namedItem(id).value));
   document.querySelector("#review-ratings").append(row);
 }
 let id;
 try{id=localStorage.getItem(key)}catch{}
 form.onsubmit=async e=>{
   e.preventDefault();
   if(local||submit.disabled)return;
   const input=new FormData(form);
   const name=input.get("name").trim(),description=input.get("description").trim();
   if(!name||!description){error.textContent="Please enter your name and a short description.";return}
   error.textContent="";
   submit.disabled=true;
   submit.textContent="Submitting…";
   try{
     if(!id)id=crypto.randomUUID();
     try{localStorage.setItem(key,id)}catch{}
     const res=await fetch("/api/reviews",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({
       name,description,id,publish:input.has("publish"),usesApp:input.has("usesApp"),interface:Number(input.get("interface")),download:Number(input.get("download")),clarity:Number(input.get("clarity"))
     })});
     const data=await res.json();
     if(res.status===409&&data.duplicate){error.textContent="This browser has already submitted a review. It was counted only once.";submit.textContent="Already submitted";return}
     if(!res.ok||!data.saved)throw Error();
     form.hidden=true;
     const done=document.querySelector("#rv-done");
     done.hidden=false;
     done.focus();
     refresh();
   }catch{
     submit.disabled=false;
     submit.textContent="Try again";
     error.textContent="We couldn’t confirm your review. Please try again.";
   }
 };
})();
