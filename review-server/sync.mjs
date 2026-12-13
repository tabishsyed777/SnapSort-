import {cp,readFile,writeFile,mkdir} from 'node:fs/promises';
import {fileURLToPath} from 'node:url';
process.chdir(fileURLToPath(new URL('.',import.meta.url)));
await mkdir('public',{recursive:true});
for(const name of ['purchase.js','reviews.js','reviews.css','styles.css','translations','app.js','SnapSort-Brand/Icons']){
 await cp('../website/'+name,'public/'+name,{recursive:true});
}
const home=await readFile('../website/index.html','utf8');
await writeFile('public/website.html',home.replaceAll('href="/SnapSort.dmg"','href="https://getsnapsort.pages.dev/SnapSort.dmg"'));
for(const page of ['purchase','reviews']){
const html=await readFile('../website/'+page+'.html','utf8');
await writeFile('public/'+page+'.html',html.replaceAll('href="index.html"','href="website.html"'));
}
