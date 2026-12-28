// ---------- helpers ----------
const esc=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const inr=n=>'₹'+Math.round(n||0).toLocaleString('en-IN');
const SPECS=[['price_range','Price'],['engine','Engine'],['power','Power'],['mileage','Mileage'],['fuel_types','Fuel'],['transmission','Transmission'],['seats','Seats'],['boot_space','Boot space'],['safety_rating','Safety']];
function shrink(file,max=1024){return new Promise(res=>{const i=new Image();i.onload=()=>{const k=Math.min(1,max/Math.max(i.width,i.height)),c=document.createElement('canvas');c.width=i.width*k;c.height=i.height*k;c.getContext('2d').drawImage(i,0,0,c.width,c.height);c.toBlob(b=>res(b||file),'image/jpeg',.8)};i.onerror=()=>res(file);i.src=URL.createObjectURL(file)})}
// EMI maths shared by home + search pages
function emiCalc(P,D,rate,years){const L=Math.max(P-D,0),r=rate/1200,m=years*12,e=m?(r?L*r*Math.pow(1+r,m)/(Math.pow(1+r,m)-1):L/m):0;return{loan:L,emi:e||0,total:(e||0)*m}}
// Rough 0-100 condition score from the AI damage report (an estimate, not a survey)
function condition(r){const base={none:96,minor:82,moderate:58,severe:30}[r.overall_damage]??70,n=(r.dents||[]).length,score=Math.max(10,base-Math.max(0,n-1)*3);
  const [label,color]=score>=90?['Excellent','#22c55e']:score>=75?['Good','#22c55e']:score>=50?['Fair','#f59e0b']:['Poor','#f43f5e'];return{score,label,color}}
function gaugeHTML(score,color){const R=40,C=2*Math.PI*R;return `<div class="gauge"><svg width="96" height="96" viewBox="0 0 96 96"><circle cx="48" cy="48" r="${R}" fill="none" stroke="rgba(255,255,255,.12)" stroke-width="9"/><circle cx="48" cy="48" r="${R}" fill="none" stroke="${color}" stroke-width="9" stroke-linecap="round" stroke-dasharray="${C*score/100} ${C}" style="filter:drop-shadow(0 0 6px ${color})"/></svg><b>${score}%</b></div>`}

// ---------- upload -> /api/analyze ----------
// render(result) returns HTML for the result box. Options: ids, guard() to stop the upload, after(result) for extra work.
function setupUpload(render,o={}){
  const $=id=>document.getElementById(id),drop=$(o.drop||'drop'),inp=$(o.file||'file'),out=$(o.out||'out'),pv=$(o.preview||'preview');
  async function go(f){
    if(!f)return; if(o.guard&&o.guard()===false)return;
    pv.src=URL.createObjectURL(f); pv.style.display='block'; out.innerHTML='<small>Analyzing… (up to a minute)</small>';
    try{
      const fd=new FormData(); fd.append('image',await shrink(f),'car.jpg');
      const resp=await fetch('/api/analyze',{method:'POST',body:fd});
      if(resp.redirected&&resp.url.includes('/login')){location.href='/login';return}
      const r=await resp.json();
      out.innerHTML = r.error ? `<div class="alert">${esc(r.error)}</div>` : (!r.is_car ? '<div class="alert">No car found in this photo. Try a clearer side or front view.</div>' : render(r));
      if(!r.error&&r.is_car&&o.after)o.after(r);
    }catch(e){out.innerHTML='<div class="alert">Could not analyze the photo. Check your connection and try again.</div>'}
  }
  inp.onchange=()=>go(inp.files[0]);
  drop.ondragover=e=>{e.preventDefault();drop.classList.add('on')}; drop.ondragleave=()=>drop.classList.remove('on');
  drop.ondrop=e=>{e.preventDefault();drop.classList.remove('on');go(e.dataTransfer.files[0])};
  return go;
}
// remove repeated variants (same name listed twice) so the table never shows the same row again
function uniqVariants(a){const seen=new Set();return (a||[]).filter(v=>{const k=squash((v&&v.name)||'')+'|'+squash((v&&v.fuel)||'')+'|'+squash((v&&v.transmission)||'');if(!v||!v.name||seen.has(k))return false;seen.add(k);return true})}
async function getCar(q){const r=await (await fetch('/api/car?q='+encodeURIComponent(q))).json();if(r.error)throw r.error;if(!r.car.found)throw 'Car not found: '+q;return r}

// ---------- car photos (free: Wikipedia + Wikimedia Commons, no key) ----------
// Every photo is VALIDATED: its file name must contain the car's brand + model, it must not be an
// interior/logo/engine/etc. shot, and it must be a reasonably big landscape picture.
const IMG_VER='v3', IMG_INFLIGHT={};
const BAD_IMG=/interior|logo|engine|dashboard|badge|wheel|alloy|seat|cockpit|emblem|headlight|headlamp|taillight|tail light|tail lamp|diagram|steering|infotainment|console|gearbox|gear lever|boot|trunk|sketch|drawing|render|brochure|poster|advert|showroom|dealer|factory|assembly|crash|accident|wreck|burnt|museum|rally|racing|truck|\bbus\b|tractor|motorcycle|scooter|\bmap\b|\bchart\b|\.svg|\.png|\.gif|\.tiff?|\.pdf|\.webm|\.ogv/i;
const squash=t=>String(t||'').toLowerCase().replace(/[^a-z0-9]/g,'');
// "Maruti Suzuki Swift" -> {brand:'maruti', model:'swift'};  "Hyundai Creta N Line" -> {brand:'hyundai', model:'creta'}
function carKey(name){
  const SKIP=new Set(['new','all','suzuki','motors','motor','india','and','the','facelift']);
  const t=String(name||'').toLowerCase().replace(/[^a-z0-9 ]/g,' ').split(/\s+/).filter(Boolean).filter(x=>!['new','all'].includes(x));
  if(!t.length)return null;
  if(t.length===1)return{brand:'',model:t[0],all:t};
  const m=t.slice(1).find(x=>!SKIP.has(x))||t[1];
  return{brand:t[0],model:m,all:t};
}
function titleMatches(title,k){const s=squash(title);return !!k&&s.includes(squash(k.model))&&(!k.brand||s.includes(squash(k.brand)))}
function fileKey(u){try{const parts=decodeURIComponent(u).split('/');const i=parts.indexOf('thumb');return (i>=0?parts[parts.length-2]:parts[parts.length-1]).toLowerCase().replace(/^\d+px-/,'')}catch(e){return u}}
async function jget(url){const r=await fetch(url);if(!r.ok)throw new Error('HTTP '+r.status);return r.json()}

async function findCarImages(name,n){
  const k=carKey(name); if(!k)return[];
  const out=[],seen=new Set(),add=u=>{if(!u)return;const f=fileKey(u);if(seen.has(f))return;seen.add(f);out.push(u)};
  let wikiTitle='';
  // 1) Wikipedia article photo - only if the ARTICLE TITLE is really this car
  try{
    const w=await jget('https://en.wikipedia.org/w/api.php?action=query&generator=search&gsrlimit=6&gsrsearch='+encodeURIComponent(name)+'&prop=pageimages&piprop=thumbnail|name&pithumbsize=800&format=json&origin=*');
    const pages=Object.values(w.query?.pages||{}).sort((a,b)=>a.index-b.index);
    const hit=pages.find(p=>titleMatches(p.title,k)&&p.thumbnail&&!BAD_IMG.test(p.pageimage||''));
    if(hit){wikiTitle=hit.title;add(hit.thumbnail.source)}
  }catch(e){}
  // 2) Commons: the car's own category first (cleanest), then a search, both filtered by file name
  const fromCommons=pages=>{
    Object.values(pages||{}).sort((a,b)=>(a.index||0)-(b.index||0)).forEach(p=>{
      const i=p.imageinfo?.[0],t=(p.title||'').replace(/^File:/,'');
      if(!i||!i.thumburl||out.length>=n)return;
      if(!/\.jpe?g$/i.test(t)||BAD_IMG.test(t)||!titleMatches(t,k))return;
      if(i.width<600||i.width<i.height*1.1)return;           // tiny or portrait (people, details)
      add(i.thumburl)});
  };
  const cm='&prop=imageinfo&iiprop=url|size&iiurlwidth=800&format=json&origin=*';
  for(const cat of [...new Set([wikiTitle,name].filter(Boolean))]){
    if(out.length>=n)break;
    try{const c=await jget('https://commons.wikimedia.org/w/api.php?action=query&generator=categorymembers&gcmtype=file&gcmlimit=50&gcmtitle='+encodeURIComponent('Category:'+cat)+cm);fromCommons(c.query?.pages)}catch(e){}
  }
  if(out.length<n){
    try{const c=await jget('https://commons.wikimedia.org/w/api.php?action=query&generator=search&gsrnamespace=6&gsrlimit=40&gsrsearch='+encodeURIComponent(name+' filetype:bitmap')+cm);fromCommons(c.query?.pages)}catch(e){}
  }
  return out.slice(0,n);
}
// Returns up to n photos of exactly this car. Empty list = none found (never a wrong picture).
function carImages(name,n=1){
  const key=IMG_VER+':'+String(name||'').toLowerCase();
  try{const c=JSON.parse(sessionStorage.getItem(key)||'null');if(c&&c.length)return Promise.resolve(c.slice(0,n))}catch(e){}
  if(!IMG_INFLIGHT[key])IMG_INFLIGHT[key]=findCarImages(name,5).then(list=>{
    if(list.length){try{sessionStorage.setItem(key,JSON.stringify(list))}catch(e){}}   // never cache "nothing found"
    delete IMG_INFLIGHT[key];return list});
  return IMG_INFLIGHT[key].then(l=>l.slice(0,n));
}
// fill every <div data-car="Name"> with that car's photo (keeps the placeholder icon if none found)
function fillImgs(){document.querySelectorAll('[data-car]:not([data-done])').forEach(async e=>{e.dataset.done=1;const u=(await carImages(e.dataset.car,1))[0];
  if(u&&e.dataset.car){e.innerHTML=`<img src="${esc(u)}" alt="${esc(e.dataset.car)}" onerror="this.remove()">`}})}
// big photo + thumbnails on the search result page
async function gallery(name){const g0=document.getElementById('gal');if(!g0)return;const im=await carImages(name,5);
  const g=document.getElementById('gal');if(!g||g!==g0)return;            // user searched something else meanwhile
  if(!im.length){g.innerHTML='';return}
  const bad="this.style.display='none'";
  g.innerHTML=`<div class="card"><img id="main" alt="${esc(name)}" src="${esc(im[0])}" style="width:100%;max-height:360px;object-fit:cover;border-radius:16px"><div style="display:flex;gap:8px;margin-top:10px;overflow:auto">${im.map(u=>`<img alt="" src="${esc(u)}" onclick="document.getElementById('main').src=this.src" onerror="${bad}" style="height:64px;border-radius:10px;cursor:pointer;border:1px solid var(--line2)">`).join('')}</div><small>Photos: Wikipedia / Wikimedia Commons (may not match the exact variant)</small></div>`}

// ---------- "Where this information comes from" box (site names only, no long titles) ----------
function srcBox(list){
  const seen={},items=[];
  (list||[]).forEach(x=>{try{let h=new URL(x.url).hostname.replace(/^www\./,'');
    if(/vertexaisearch|googleusercontent|google\./.test(h))h=(x.title||'').replace(/^www\./,'')||'website';
    if(!seen[h]){seen[h]=1;items.push([h,x.url])}}catch(e){}});
  return `<div class="note"><div class="note-t"><svg class="i"><use href="#i-shield"/></svg><div><b>Please confirm before you buy</b><p>Prices and offers change often. Check the final price and offers with the dealer.</p></div></div>`+
   (items.length?`<details><summary>Where this information comes from</summary><div class="chips" style="margin-top:10px">${items.map(([h,u])=>`<a class="src" target="_blank" rel="noopener" href="${esc(u)}">${esc(h)} ↗</a>`).join('')}</div></details>`:'')+`</div>`;
}
