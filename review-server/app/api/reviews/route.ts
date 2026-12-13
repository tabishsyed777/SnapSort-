import {env} from 'cloudflare:workers';
export const dynamic = "force-dynamic";
const reply=(value:unknown,status=200)=>Response.json(value,{status,headers:{"Cache-Control":"no-store"}});
export async function GET(){
  try {
    const summary=await env.DB.prepare(
      'SELECT count(*) AS total, round(avg(interface),1) AS interface, round(avg(download),1) AS download, round(avg(clarity),1) AS clarity, coalesce(sum(uses_app),0) AS users FROM reviews'
    ).first();
    const {results}=await env.DB.prepare(
      'SELECT display_name AS name, description, round((interface+download+clarity)/3.0,1) AS rating FROM reviews WHERE publish_review=1 ORDER BY rowid DESC LIMIT 20'
    ).all();
    return reply({...summary,reviews:results});
  }catch{return reply({error:"Ratings unavailable"},503)}
}
export async function POST(req:Request){
  if(req.headers.get("origin")!==new URL(req.url).origin)return reply({},403);
  if(req.headers.get("content-type")?.split(";")[0]!=="application/json")return reply({},415);
  if(Number(req.headers.get("content-length"))>8192)return reply({},413);
  let data;
  try{
    const body=await req.text();
    if(body.length>8192)return reply({},413);
    data=JSON.parse(body);
  }catch{return reply({},400)}
  if(!data || data.publish !== true || typeof data.name!=="string" || !data.name.trim() || data.name.length>60 ||
    typeof data.description!=="string" || !data.description.trim() || data.description.length>1200 ||
    typeof data.usesApp!=="boolean" || typeof data.id!=="string" ||
    !/^[a-f0-9]{8}-[a-f0-9]{4}-4[a-f0-9]{3}-[89ab][a-f0-9]{3}-[a-f0-9]{12}$/.test(data.id) ||
    ![data.interface,data.download,data.clarity].every(n=>Number.isInteger(n)&&n>=1&&n<=5))
      return reply({},400);
  try{
    const result=await env.DB.prepare('INSERT INTO reviews(submission,display_name,description,interface,download,clarity,uses_app,publish_review) VALUES(?,?,?,?,?,?,?,1) ON CONFLICT(submission) DO NOTHING')
      .bind(data.id,data.name.trim(),data.description.trim(),data.interface,data.download,data.clarity,Number(data.usesApp)).run();
    return result.meta.changes ? reply({saved:true},201) : reply({duplicate:true},409);
  } catch{return reply({},503)}
}
