/* Car Dekho Aur Kharido — FX layer: background particles, scroll reveal,
   card spotlight, button ripple, hero parallax. Pure visuals: no app logic. */
(function(){
  const RM=matchMedia('(prefers-reduced-motion: reduce)').matches, FINE=matchMedia('(pointer:fine)').matches, d=document;

  // living background
  const bg=d.createElement('div');bg.className='fx-bg';bg.setAttribute('aria-hidden','true');bg.innerHTML='<i></i><i></i><i></i><canvas></canvas>';
  d.body.prepend(bg);
  if(!RM){
    const cv=bg.querySelector('canvas'),cx=cv.getContext('2d');let W=0,H=0,P=[];
    const size=()=>{const r=devicePixelRatio||1;W=innerWidth;H=innerHeight;cv.width=W*r;cv.height=H*r;cx.setTransform(r,0,0,r,0,0);
      const n=Math.min(70,Math.round(W*H/22000));P=Array.from({length:n},()=>({x:Math.random()*W,y:Math.random()*H,r:Math.random()*1.6+.3,vx:(Math.random()-.5)*.15,vy:-(Math.random()*.25+.05),a:Math.random()*.6+.2,t:Math.random()*6}))};
    size();addEventListener('resize',size);
    (function tick(){cx.clearRect(0,0,W,H);for(const p of P){p.x+=p.vx;p.y+=p.vy;p.t+=.02;if(p.y<-5){p.y=H+5;p.x=Math.random()*W}
      const a=p.a*(.6+.4*Math.sin(p.t));cx.beginPath();cx.arc(p.x,p.y,p.r,0,7);cx.fillStyle=`rgba(200,170,255,${a})`;cx.shadowColor='rgba(170,110,255,.9)';cx.shadowBlur=8;cx.fill()}
      if(!d.hidden)requestAnimationFrame(tick);else setTimeout(()=>requestAnimationFrame(tick),500)})();
  }

  // soft glow that follows the mouse
  if(!RM&&FINE){const g=d.createElement('div');g.className='fx-cursor';g.setAttribute('aria-hidden','true');d.body.appendChild(g);
    let tx=-999,ty=-999,x=tx,y=ty;addEventListener('pointermove',e=>{tx=e.clientX;ty=e.clientY;if(x<-900){x=tx;y=ty}},{passive:true});
    (function f(){x+=(tx-x)*.12;y+=(ty-y)*.12;g.style.setProperty('--cx',x+'px');g.style.setProperty('--cy',y+'px');requestAnimationFrame(f)})();}

  // scroll reveal (also for cards the page adds later)
  const SEL='.card,.ucard,.gl,.sbox,.tiles .stat,.note,.trust span,.arow';
  const io=RM?null:new IntersectionObserver(es=>es.forEach(e=>{if(e.isIntersecting){e.target.classList.add('fx-in');io.unobserve(e.target)}}),{threshold:.08,rootMargin:'0px 0px -30px 0px'});
  function scan(root){if(!io)return;(root.querySelectorAll?root.querySelectorAll(SEL):[]).forEach(el=>{
      if(el.dataset.fx||el.closest('.fx-r:not(.fx-in)')&&el.closest('.fx-r')!==el)return;el.dataset.fx=1;
      if(el.closest('.npanel,.pop,.side,.top,.tabbar'))return;
      const sib=[...(el.parentElement?.children||[])].filter(s=>s.matches(SEL));el.style.setProperty('--d',Math.min(sib.indexOf(el),8)*.07+'s');
      el.classList.add('fx-r');io.observe(el)})}
  scan(d);
  const main=d.querySelector('.main');
  if(main&&io)new MutationObserver(ms=>ms.forEach(m=>m.addedNodes.forEach(n=>{if(n.nodeType===1){if(n.matches&&n.matches(SEL))scan(n.parentElement||d);else scan(n)}}))).observe(main,{childList:true,subtree:true});

  // spotlight that follows the mouse inside cards
  if(FINE)d.addEventListener('pointermove',e=>{const c=e.target.closest&&e.target.closest('.card');if(!c)return;const r=c.getBoundingClientRect();
    c.style.setProperty('--mx',e.clientX-r.left+'px');c.style.setProperty('--my',e.clientY-r.top+'px')},{passive:true});

  // ripple on button press
  if(!RM)d.addEventListener('pointerdown',e=>{const b=e.target.closest&&e.target.closest('.btn,button');if(!b||b.matches('.bell,.sbtn'))return;
    const r=b.getBoundingClientRect(),s=Math.max(r.width,r.height),sp=d.createElement('span');sp.className='fx-ripple';
    sp.style.cssText=`width:${s}px;height:${s}px;left:${e.clientX-r.left-s/2}px;top:${e.clientY-r.top-s/2}px`;b.appendChild(sp);setTimeout(()=>sp.remove(),700)});

  // EMI and price numbers "pop" when they change
  if(!RM)['eo','emiOut','emi'].forEach(id=>{const el=d.getElementById(id);if(!el)return;new MutationObserver(()=>{el.classList.remove('fx-pop');void el.offsetWidth;el.classList.add('fx-pop')}).observe(el,{childList:true,characterData:true,subtree:true})});

  // count-up for plain number stats (profile tiles)
  if(!RM)d.querySelectorAll('.stat').forEach(s=>{const t=s.firstChild;if(!t||t.nodeType!==3)return;const v=t.textContent.trim();if(!/^\d{1,6}$/.test(v))return;
    const n=+v;if(!n)return;const t0=performance.now();(function f(now){const k=Math.min(1,(now-t0)/1100),e=1-Math.pow(1-k,3);t.textContent=Math.round(n*e);if(k<1)requestAnimationFrame(f)})(t0)});

  // gentle parallax on the welcome car
  const art=d.querySelector('.w2-art');
  if(art&&!RM&&FINE)addEventListener('pointermove',e=>{const x=(e.clientX/innerWidth-.5),y=(e.clientY/innerHeight-.5);
    art.style.setProperty('--px',(-x*26).toFixed(1)+'px');art.style.setProperty('--py',(-y*16).toFixed(1)+'px')},{passive:true});
})();
