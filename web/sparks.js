'use strict';
// All compact intraday charts share this queue, cache, session scale and renderer.
const sparkCache=new Map(),sparkPending=new Set(),sparkQueue=[];let sparkActive=0,sparkObserver;
function sparkMarkup(code,name,q,error=false){return `<svg class="watch-spark" data-spark="${esc(code)}" data-name="${esc(name)}" data-date="${esc(q?.date||'')}" data-previous="${Number.isFinite(q?.previous)?q.previous:''}" data-error="${error?'1':''}" viewBox="0 0 120 36" preserveAspectRatio="none" role="img" aria-label="${esc(name)}分时走势"></svg>`}
function paintSpark(svg){const entry=sparkCache.get(svg.dataset.spark),d=entry?.data,host=svg.closest('.watch,.market-card'),label=host?.querySelector('small,[data-spark-label]');let badge=host?.querySelector('.spark-state');
 if(!d){delete svg.dataset.painted;svg.innerHTML='<title>分时暂不可用</title><text x="4" y="24" fill="#8393a7">—</text>';if(badge)badge.remove();return}
 const cachedView=!!(d.stale||entry.error||svg.dataset.error||d.date!==svg.dataset.date);
 if(label){if(!badge){badge=document.createElement('span');badge.className='spark-state';label.append(badge)}badge.textContent=cachedView?' · 缓存':'';badge.title='截至 '+d.date+' '+d.points.at(-1)?.time}
 const previous=d.previous||(svg.dataset.date===d.date?Number(svg.dataset.previous):null);
 const fingerprint=[entry.at,cachedView,previous].join('|');if(svg.dataset.painted===fingerprint)return;svg.dataset.painted=fingerprint;
 const pts=d.points.filter(p=>p.time>='09:30'&&p.time<='15:00');if(!pts.length)return;
 const lo=Math.min(previous||pts[0].price,...pts.map(p=>p.price)),hi=Math.max(previous||pts[0].price,...pts.map(p=>p.price)),span=hi-lo||(previous||pts[0].price)*.002;
 const y=v=>32-(v-lo)/span*28,x=tm=>{const [h,m]=tm.split(':').map(Number),n=h*60+m;return 3+Math.max(0,Math.min(240,n<=690?n-570:120+n-780))/240*114};
 const path=pts.map((p,i)=>(i?'L':'M')+x(p.time).toFixed(1)+','+y(p.price).toFixed(1)).join(' '),color=previous?(pts.at(-1).price>=previous?'#ee6972':'#3bb994'):'#8cb9df';
 svg.innerHTML=`<title>${esc(svg.dataset.name)} ${d.date} 分时${cachedView?'，缓存行情':''}，每只独立纵轴</title><path d="M3,${y(previous||pts[0].price)}H117" vector-effect="non-scaling-stroke" stroke="#637287" stroke-dasharray="2 3" fill="none"/><path d="${path}" vector-effect="non-scaling-stroke" stroke="${color}" stroke-width="1.4" fill="none"/>`;
}
function renderSparks(){sparkObserver?.disconnect();sparkObserver=new IntersectionObserver(entries=>{for(const entry of entries){if(!entry.isIntersecting)continue;const svg=entry.target,code=svg.dataset.spark,cached=sparkCache.get(code);paintSpark(svg);if((!cached||Date.now()-cached.at>30000)&&!sparkPending.has(code)){sparkPending.add(code);sparkQueue.push(code)}}drainSparks()});for(const svg of document.querySelectorAll('[data-spark]')){paintSpark(svg);sparkObserver.observe(svg)}}
async function drainSparks(){while(sparkActive<2&&sparkQueue.length){const code=sparkQueue.shift();sparkActive++;(async()=>{try{const data=await api('/api/intraday?code='+encodeURIComponent(code));sparkCache.set(code,{data,at:Date.now()})}catch(e){sparkCache.set(code,{...sparkCache.get(code),error:e.message,at:Date.now()})}finally{sparkActive--;sparkPending.delete(code);for(const svg of document.querySelectorAll('[data-spark]'))if(svg.dataset.spark===code)paintSpark(svg);drainSparks()}})()}}
