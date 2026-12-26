/* Shell activity: fresh, viewer-scoped reads. The stream only invalidates a
   snapshot. A missing record removes its title and every edge to it. */
var shellActivity=(function(){
'use strict'
// The stream is a notification. Always read current titles and links under
// the viewer's session, including after a cursor expires or a grant changes.
function object(value){
  if(typeof value==='string')try{return JSON.parse(value)}catch{return null}
  return value
}
function activity(kinds,drawable,get){
  return {subscribe(show){
    const controller=new AbortController()
    const {signal}=controller
    const opened=Date.now()
    let timer,cursor,previous=[],events=new Map(),retry=1000,order='at'
    async function refresh(){
      // Mark before the first snapshot so writes arriving during it are seen.
      const page=await get('stream?lim=100&wait='+(cursor?'15&cursor='+encodeURIComponent(cursor):'0'),signal)
      cursor=page.cursor
      for(const event of page.events){
        events.delete(event.node)
        events.set(event.node,Date.parse(event.at))
      }
      const where={all:[{path:'record.kind',op:'in',value:[...kinds.keys()]}]}
      const query='find?fields=kind&lim=36&where='+encodeURIComponent(JSON.stringify(where))+'&order='
      const found=await get(query+order,signal).catch(err=>{
        if(order!=='at'||err.message!=='400')throw err
        order='seq'
        return get(query+'seq',signal)
      })
      const seeds=found.results.filter(r=>!r.ended&&kinds.has(r.kind))
      const recentChanges=Array.from(events.keys()).reverse().slice(0,50)
      const ids=[...new Set([...recentChanges,...seeds.map(r=>r.id),...previous])].slice(0,150)
      const rows=[]
      const seen=new Set(ids)
      for(let i=0;i<ids.length;){
        const context=i>=seen.size
        let batch=ids.slice(i,Math.min(i+50,context?ids.length:seen.size))
        i+=batch.length
        while(batch.length){
          const q='nodes?ids='+batch.map(encodeURIComponent).join(',')+
            '&fields=kind,title,name,subject&include=facts,links&fact_kinds=substrate&facts_limit=5&links_limit=60'
          const result=await get(q,signal)
          for(const node of result.nodes){
            const body=object(node.body)
            if(node.ended||!kinds.has(body?.kind)||node.facts_next||!drawable({...node,body,
              facts:(node.facts||[]).map(f=>({...f,body:object(f.body)}))}))continue
            const names=[body.name,body.title,body.subject]
            const title=names.find(s=>typeof s==='string'&&s.trim())
            // Never let a future-dated head outrank a change observed on this visit.
            const written=Date.parse(node.at)
            const at=events.get(node.id)||written
            const orderAt=at>Date.now()?opened:at
            if(!Number.isFinite(at))continue
            rows.push({id:node.id,kind:body.kind,title:title||body.kind,at,orderAt,
              action:context?'activity_linked':events.has(node.id)?'activity_changed':node.rev>1?'updated':'activity_added',
              links:(node.links||[]).filter(l=>l.readable===true).map(l=>l.id)})
          }
          if(!result.unread?.length||result.unread.length>=batch.length)break
          batch=result.unread
        }
        // Fill sparse snapshots with real, readable neighbours, one hop only.
        if(i===seen.size){
          rows.sort((a,b)=>b.orderAt-a.orderAt)
          rows.splice(36)
          const present=new Set(rows.map(r=>r.id))
          const ends=new Set(rows.flatMap(r=>r.links).filter(id=>!present.has(id)))
          ids.push(...Array.from(ends).slice(0,Math.min(50,80-rows.length)))
        }
      }
      const recent=rows.slice(0,80)
      previous=recent.filter(r=>r.action!=='activity_linked').map(r=>r.id)
      events=new Map([...events].filter(([id])=>previous.includes(id)))
      if(!signal.aborted)show(recent,false)
    }
    async function poll(){
      try{
        await refresh()
        retry=1000
      }catch{
        if(signal.aborted)return
        cursor=null;previous=[];events.clear()
        show([],true)
        retry=Math.min(30000,retry*2)
      }
      if(!signal.aborted)timer=setTimeout(poll,retry)
    }
    if(kinds.size)poll()
    else show([],false)
    return ()=>{controller.abort();clearTimeout(timer)}
  }}
}

const short=s=>s.length>26?s.slice(0,24)+'…':s
function mount(root,brain,menu,ownership,recordHref,scoped) {
  const {LABELS:L,SENTENCES:S}=shellWords()
  const entries=new Map()
  for(const entry of menu.entries){
    if(entry.pin==='shown'&&entry.kind&&!entry.admin&&ownership.owned.has(entry.kind)&&
       !menu.frame?.off_types?.[entry.kind]&&!entries.has(entry.kind))entries.set(entry.kind,entry)
  }
  if(scoped)root.classList.remove('show-list')
  const source=scoped||activity(entries,node=>isDrawable(node,ownership.owned,ownership.installers),brain.activityRead)
  const labelFor=kind=>kind.replace(/([a-z])([A-Z])/g,'$1 $2')
  const age=t=>{
    const stamp=new Date(t).toISOString()
    return Math.abs(Date.now()-t)<5000?L.now:
      shellWhen.dayKey(stamp)===shellWhen.dayKey(new Date().toISOString())?shellWhen.time(stamp):shellWhen.day(stamp)
  }

  const $=s=>root.querySelector(s)
  const bar=element(root,'div','','shell-tabs')
  const graph=element(bar,'button',L.graph,'shell-tab shell-tab-on')
  const updates=element(bar,'button',L.activity_updates,'shell-tab')
  graph.ariaPressed='true'
  updates.ariaPressed='false'
  element(updates,'span','','shell-tc')
  element(bar,'span','','shell-tabs-gap')
  element(bar,'span',L.activity_loading,'state')
  element(bar,'button',L.pause,'pause shell-filter-toggle')
  const filters=element(root,'div','','shell-filters')
  const picker=element(filters,'select','','shell-filter-pick')
  picker.setAttribute('aria-label',L.activity_filter)
  picker.add(new Option(L.activity_all,''))
  element(filters,'span','','summary')
  const controls=element(filters,'div','','tools')
  for(const [mark,label] of [['−',L.activity_zoom_out],['+',L.activity_zoom_in],['⛶',L.activity_fit]]){
    const button=element(controls,'button',mark)
    button.setAttribute('aria-label',label)
    button.title=label
  }
  const views=element(root,'div','','views')
  const graphPane=element(views,'div','','map')
  const surface=element(graphPane,'canvas','')
  surface.tabIndex=0
  surface.setAttribute('aria-label',S.activity_graph)
  element(graphPane,'div','','detail').hidden=true
  const list=element(views,'div','','updates')
  element(list,'div',L.activity_latest,'headline')
  element(list,'div','','feed')
  if(scoped){
    updates.firstChild.textContent=scoped.initial?L.graph_related:L.activity_latest
    graph.textContent=L.graph
    root.querySelector('.pause').hidden=true
    root.querySelector('.state').hidden=true
    surface.setAttribute('aria-label',S.graph_page)
  }
  const themeValues=getComputedStyle(root)
  const styles=new Map()
  function styleFor(kind){
    if(!styles.has(kind)){
      const sample=element(root,'i','','shell-t-'+kind)
      const color=getComputedStyle(sample).getPropertyValue('--shell-tc').trim()||
        themeValues.getPropertyValue('--series-'+(1+styles.size%6)).trim()
      sample.remove()
      const icon=entries.get(kind)?.icon
      const paths=shellIcons()[icon]||shellIcons().default||[]
      styles.set(kind,[color,new Path2D(paths.join(' '))])
    }
    return styles.get(kind)
  }
  const canvas=$('canvas'), c=canvas.getContext('2d'),feed=$('.feed'),detail=$('.detail')
  const reduced=matchMedia('(prefers-reduced-motion: reduce)').matches
  const tabs=[...root.querySelectorAll('.shell-tab')]
  const filter=$('select')
  function view(index){
    root.classList.toggle('show-list',index===1)
    tabs.forEach((tab,i)=>{
      tab.classList.toggle('shell-tab-on',i===index)
      tab.ariaPressed=String(i===index)
    })
  }
  tabs.forEach((tab,i)=>tab.onclick=()=>{dismiss();view(i)})
  filter.onchange=()=>{dismiss();selected=null;layout()}
  let nodes=[],edges=[],records=[],latest=[],selected=scoped?.initial||null,hover=null,paused=false,frame,started=0
  let settled=0
  let overview=false,zoom=1,dx=0,dy=0,w=0,h=0,drag=null,network=L.activity_loading
  const positions=new Map()
  function element(parent,tag,text,cls){
    const e=document.createElement(tag);e.textContent=text
    if(cls)e.className=cls
    return parent.appendChild(e)
  }
  let stopRecord,recordPane,recordId
  function dismiss(){
    stopRecord?.()
    stopRecord=null;recordId=null
    recordPane?.remove()
    recordPane=null
    root.classList.remove('sg-inspecting')
  }
  function inspectNode(id){
    if(recordId===id)return
    dismiss()
    if(!id)return
    recordId=id
    root.classList.add('sg-inspecting')
    recordPane=element(views,'aside','','sg-record')
    const bar=element(recordPane,'div','','shell-peek-bar')
    element(bar,'a',L.open_full,'shell-peek-full').href=recordHref(id)
    const close=element(bar,'button','×','shell-dock-tool')
    close.ariaLabel=L.close
    close.onclick=()=>{dismiss();canvas.focus({preventScroll:true})}
    const body=element(recordPane,'div',L.loading,'shell-peek-body')
    stopRecord=scoped.inspect(body,id)
  }
  function activate(id){
    if(scoped&&id){
      inspectNode(id)
      if(id!==selected)choose(id)
      return
    }
    if(!id){choose(id);return}
    // Follow the same record link as Open record, including the narrow-screen route.
    if(!paused)$('.pause').click()
    selected=id
    hover=null
    panel();draw()
    detail.querySelector('a')?.click()
  }
  function choose(id){
    if(scoped&&!id)dismiss()
    if(scoped&&id&&id!==selected){
      const target=nodes.find(n=>n.id===id)
      if(target){
        // Move immediately using the visible links. The response reconciles
        // this neighborhood with the selected record's own readable links.
        const known=[target,...target.neighbors].map(({id,title,kind,at,role,future,links},i)=>({
          id,title,kind,at,role,future,links,second:false,action:i?'activity_linked':'updated'
        }))
        scoped.explore(target)
        selected=id;filter.value='';zoom=1;dx=0;dy=0;overview=false;view(0)
        records=known
        layout()
        return
      }
    }
    selected=selected===id?null:id
    hover=null
    overview=false;zoom=1;dx=0;dy=0
    if(selected!==null){
      view(0)
      canvas.focus({preventScroll:true})
    }
    if(scoped)started=performance.now()
    panel();draw()
  }
  function panel(){
    const focus=nodes.find(n=>n.id===selected)
    detail.hidden=!!scoped||!focus
    detail.replaceChildren()
    if(focus&&!scoped){
      const close=element(detail,'button','×');close.ariaLabel=S.activity_clear;close.onclick=()=>choose(focus.id)
      element(detail,'small',[labelFor(focus.kind),focus.role].filter(Boolean).join(' · ')+' · '+shellWhen.full(new Date(focus.at).toISOString()))
      element(detail,'h2',focus.title)
      detail.setAttribute('aria-label',S.activity_selected.replace('{links}',focus.neighbors.length).replace('{title}',()=>focus.title))
      if(/^[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}$/i.test(focus.id))element(detail,'a',L.activity_open).href=recordHref(focus.id)
    }
    const current=feed.contains(document.activeElement)?document.activeElement.dataset.id:null
    const scroll=scoped&&feed.dataset.focus!==(selected||'')?0:feed.scrollTop
    feed.dataset.focus=selected||''
    feed.replaceChildren()
    if(!nodes.length)element(feed,'p',scoped?L.no_match:S.activity_empty,'empty')
    const linked=scoped&&focus
    if(scoped){
      updates.firstChild.textContent=linked?L.graph_related:L.activity_latest
      $('.shell-tc').textContent=linked?focus.neighbors.length:nodes.filter(n=>!n.context).length
      $('.headline').textContent=linked?L.graph_related+' · '+focus.neighbors.length:L.activity_latest
      if(linked&&!focus.neighbors.length)element(feed,'p',S.graph_empty,'empty')
    }
    const query=scoped?.search.value.trim().toLowerCase()
    const terms=query?.split(/[^\p{L}\p{N}]+/u).filter(Boolean)
    const items=query?nodes.filter(n=>{
      const words=[n.title,labelFor(n.kind),n.role].join(' ').toLowerCase().split(/[^\p{L}\p{N}]+/u)
      return terms.length&&terms.every(term=>words.some(word=>word.startsWith(term)))
    }):
      linked?focus.neighbors:nodes.filter(row=>!row.context)
    if(query){
      updates.firstChild.textContent=L.search
      $('.shell-tc').textContent=items.length
      $('.headline').textContent=L.search+' · '+items.length
      feed.replaceChildren()
      if(!items.length)element(feed,'p',L.no_match,'empty')
    }
    for(const n of items){
      const [color]=styleFor(n.kind)
      const row=element(feed,'button','','row'+(n===(focus||nodes[0])?' active':''))
      row.setAttribute('aria-pressed',String(n.id===selected))
      row.title=n.title
      row.dataset.id=n.id
      const icon=element(row,'i','','icon');icon.style.color=color
      const glyph=iconEl(document,entries.get(n.kind)?.icon)
      if(glyph)icon.append(glyph)
      const note=scoped&&n.future?L.upcoming:linked&&!query?scoped.relation(focus.id,n.id):scoped?L.graph_link+' × '+n.neighbors.length:L[n.action]
      element(row,'span',labelFor(n.kind)+' · '+note+(n.role?' · '+n.role:''))
      element(row,'time',age(n.at)).dateTime=new Date(n.at).toISOString()
      element(row,'strong',n.title)
      row.onclick=()=>activate(n.id)
      if(current===String(n.id))row.focus({preventScroll:true})
      row.onmouseenter=()=>{hover=n;draw()}
      row.onmouseleave=()=>{hover=null;draw()}
    }
    feed.scrollTop=scroll
  }
  function layout(){
    const old=nodes[0]
    const before=new Map(nodes.map(n=>[n.id,[n.u,n.v]]))
    const types=[...new Set(records.map(n=>n.kind))].sort()
    if(filter.dataset.keys!==JSON.stringify(types)){
      const chosen=filter.value
      filter.length=1
      for(const type of types)filter.add(new Option(labelFor(type),type))
      filter.value=types.includes(chosen)?chosen:''
      filter.dataset.keys=JSON.stringify(types)
    }
    const matches=records.filter(n=>filter.value?n.kind===filter.value:n.action!=='activity_linked')
    const include=new Set(matches.flatMap(n=>[n.id,...n.links]))
    const ids=new Set(matches.map(n=>n.id))
    nodes=records.filter(n=>scoped&&!filter.value||include.has(n.id)||n.links.some(id=>ids.has(id)))
      .map(n=>({...n,context:!ids.has(n.id),neighbors:[]}))
      .sort((a,b)=>Number(a.context)-Number(b.context))
    const byId=new Map(nodes.map(n=>[n.id,n]))
    edges=[]
    for(const a of nodes)for(const id of a.links){
      const b=byId.get(id)
      if(!b||a===b||a.neighbors.includes(b))continue
      edges.push([a,b]);a.neighbors.push(b);b.neighbors.push(a)
    }
    if(!byId.has(selected))selected=null
    if(old?.id!==nodes[0]?.id||old?.at!==nodes[0]?.at)started=performance.now()
    hover=null
    // Keep settled positions. New records enter close to a connected record.
    nodes.forEach((n,i)=>{
      const seed=positions.get(n.id),near=positions.get(n.neighbors[0]?.id)
      const a=i*2.4,r=near?80:60+Math.sqrt(i)*33
      n.x=seed?.x??(near?.x||0)+Math.cos(a)*r
      n.y=seed?.y??(near?.y||0)+Math.sin(a)*r
      n.r=Math.min(17,(scoped&&!n.context?9:4)+1.55*n.neighbors.length)
      if(scoped&&i===0)n.x=n.y=0
    })
    const turns=positions.size?12:nodes.length>300?34:120
    for(let k=0;k<turns;k++){
      const cells=new Map()
      for(const [a,b] of edges)move(a,b,0.065,95)
      for(let i=0;i<nodes.length;i++){
        const a=nodes[i]
        if(nodes.length<180){
          for(let j=0;j<i;j++)move(a,nodes[j],0,0)
        }else{
          const x=Math.floor(a.x/85),y=Math.floor(a.y/85)
          for(let u=x-1;u<=x+1;u++)for(let v=y-1;v<=y+1;v++){
            const others=cells.get(u+','+v)
            if(others)for(const b of others)move(a,b,0,0)
          }
          const key=x+','+y
          if(!cells.has(key))cells.set(key,[])
          cells.get(key).push(a)
        }
        a.x*=.994;a.y*=.989
        if(scoped&&i<5&&!a.context){a.x*=.94;a.y*=.94}
      }
    }
    if(scoped&&nodes.length)nodes[0].x=nodes[0].y=0
    function move(a,b,strength,len){
      const x=b.x-a.x,y=b.y-a.y,d=Math.hypot(x,y)||1
      const f=strength?strength*(d-len)/d:-Math.min(.6,620/(d*d*d)+Math.max(0,65-d)*.2/d)
      a.x+=x*f;a.y+=y*f;b.x-=x*f;b.y-=y*f
    }
    settled=performance.now()
    for(const n of nodes)n.before=before.get(n.id)||(scoped&&before.size?before.get(n.neighbors.find(v=>before.has(v.id))?.id):null)
    positions.clear()
    nodes.forEach(n=>positions.set(n.id,{x:n.x,y:n.y}))
    $('.summary').textContent=S.activity_count.replace('{records}',nodes.length).replace('{links}',edges.length)
    if(!scoped)$('.shell-tc').textContent=matches.length
    panel();draw()
  }
  function draw(){
    c.clearRect(0,0,w,h)
    if(!w||!h)return
    if(!nodes.length){
      if(scoped&&root.getAttribute('aria-busy')==='true'&&!records.length)return
      c.fillStyle=themeValues.getPropertyValue('--text-3').trim()
      c.font='14px system-ui';c.textAlign='center'
      c.fillText(scoped?L.no_match:S.activity_empty,w/2,h/2)
      c.textAlign='start'
      return
    }
    const ageMs=scoped||paused||reduced?5000:performance.now()-started
    const chosen=nodes.find(n=>n.id===selected)
    const focus=chosen||(scoped&&!overview?null:hover)||nodes[0]
    const center=chosen||nodes[0]
    const lens=scoped&&!overview&&center.neighbors.length>0
    const ring=lens?center.neighbors.slice(0,w<420?6:10):[]
    const emphasized=new Set([center,...ring])
    const outer=lens?nodes.filter(n=>n.second).sort((a,b)=>
      ring.findIndex(v=>a.neighbors.includes(v))-ring.findIndex(v=>b.neighbors.includes(v))):[]
    const outerIndex=new Map(outer.map((n,i)=>[n,i]))
    const isolate=(!scoped||overview)&&hover||selected!==null
    const theme=getComputedStyle(root)
    const card=theme.getPropertyValue('--card').trim()
    const ink=theme.getPropertyValue('--text-1').trim()
    const xs=nodes.map(n=>n.x),ys=nodes.map(n=>n.y)
    const l=Math.min(...xs),r=Math.max(...xs),t=Math.min(...ys),b=Math.max(...ys)
    const cx=scoped?(chosen?.x||0):(l+r)/2,cy=scoped?(chosen?.y||0):(t+b)/2
    const sx=zoom*Math.max(.1,(w-Math.min(104,w*.18))/Math.max(chosen?135:200,scoped?2*Math.max(-l,r):r-l))
    const sy=zoom*Math.max(.1,(h-100)/Math.max(chosen?110:150,scoped?2*Math.max(-t,b):b-t))
    const density=scoped?Math.min(1,Math.sqrt(w*h/Math.max(1,nodes.length*4200))*zoom):1
    for(const n of nodes){
      n.u=w/2+dx+(n.x-cx)*sx;n.v=h/2+16+dy+(n.y-cy)*sy
      if(lens&&n!==center){
        // A ring of named neighbours around the most recent or selected
        // record, with the wider network still visible beyond it.
        const index=ring.indexOf(n)
        const rx=Math.min(w*(outer.length?.22:.29),252)*zoom,ry=Math.min(h*(outer.length?.21:.29),184)*zoom
        if(n.second){
          const angle=2*Math.PI*outerIndex.get(n)/outer.length+.18
          n.u=w/2+dx+Math.cos(angle)*(w*.39)*zoom
          n.v=h/2+dy+Math.sin(angle)*(h*.39)*zoom
        }else if(index!==-1){
          const angle=2*Math.PI*index/ring.length+(ring.length<=2?0:Math.PI/6)
          n.u=w/2+dx+Math.cos(angle)*rx
          n.v=h/2+16+dy+Math.sin(angle)*ry
        }else{
          const x=n.u-w/2-dx,y=n.v-h/2-16-dy
          const d=Math.hypot(x/rx,y/ry)||.01
          const scale=(1.19+Math.min(.36,d*.35))/d
          n.u=w/2+dx+x*scale
          n.v=h/2+16+dy+y*scale
        }
      }
      const progress=Math.min(1,(performance.now()-settled)/(scoped?340:700))
      const blend=reduced||paused||(!scoped&&chosen)?0:scoped?1-progress*progress*(3-2*progress):(1-progress)**3
      if(n.before&&blend){
        n.u+=(n.before[0]-n.u)*blend
        n.v+=(n.before[1]-n.v)*blend
      }
      n.bounds=null
      n.color=styleFor(n.kind)[0]
    }
    function circle(x,y,r,color){c.beginPath();c.arc(x,y,r,0,Math.PI*2);c.fillStyle=color;c.fill()}
    for(let [a,z] of edges){
      if(z===focus)[a,z]=[z,a]
      const hot=a===focus
      c.globalAlpha=hot?1:lens&&(a.second||z.second)?.4:lens&&emphasized.has(a)&&emphasized.has(z)?.48:scoped?(isolate?.045:lens?.08:.2):isolate?.12:.49
      const x=(a.u+z.u)/2+(a.v-z.v)*.09,y=(a.v+z.v)/2+(z.u-a.u)*.09
      if(scoped&&(Math.max(a.u,z.u)<0||Math.min(a.u,z.u)>w))continue
      const grad=c.createLinearGradient(a.u,a.v,z.u,z.v)
      grad.addColorStop(0,a.color);grad.addColorStop(1,z.color)
      c.strokeStyle=grad;c.lineWidth=hot?1.9:1
      c.beginPath();c.moveTo(a.u,a.v);c.quadraticCurveTo(x,y,z.u,z.v);c.stroke()
      if(hot&&ageMs<2600){
        const j=ageMs%1300/1300,i=1-j
        circle(i*i*a.u+2*i*j*x+j*j*z.u,i*i*a.v+2*i*j*y+j*j*z.v,3,ink)
      }
    }
    for(const n of nodes){
      const hot=n===focus
      c.globalAlpha=isolate&&!hot&&!focus.neighbors.includes(n)?.2:1
      if(lens&&!emphasized.has(n)&&!hot)c.globalAlpha=n===hover?1:chosen?.22:n.context?.32:.56
      if(lens&&n.second)c.globalAlpha=.85
      const pop=hot&&ageMs<500?1+.35*Math.sin(ageMs/500*Math.PI):1
      const radius=lens&&n.second?9:lens&&!emphasized.has(n)?Math.min(6,n.r*density):pop*(hot?Math.max(11,n.r):lens&&emphasized.has(n)?11:Math.max(2.4,n.r*density))*(w<500?.8:1)
      n.radius=radius
      if(hot&&ageMs<2200){
        const p=ageMs%1100/1100
        c.globalAlpha=(1-p)*.25;circle(n.u,n.v,radius+p*37,n.color);c.globalAlpha=1
      }
      c.shadowColor=n.color;c.shadowBlur=hot?9:0
      circle(n.u,n.v,radius,n.color);c.shadowBlur=0
      if(radius>=8){
        circle(n.u,n.v,radius-1.6,card)
        c.save();c.translate(n.u-8,n.v-8);c.scale(.8,.8)
        c.strokeStyle=n.color;c.lineWidth=1.8;c.stroke(styleFor(n.kind)[1]);c.restore()
      }
      if(hot){c.strokeStyle=n.color;c.lineWidth=1;c.beginPath();c.arc(n.u,n.v,radius+5,0,Math.PI*2);c.stroke()}
    }
    c.globalAlpha=1

    const chip=card

    const used=(lens?[...emphasized,...outer]:nodes).map(n=>[n.u-n.radius-1,n.v-n.radius-1,n.u+n.radius+1,n.v+n.radius+1])
    const labels=lens?[focus,...ring.filter(n=>n!==focus),...outer]:[focus,...nodes.filter(n=>n!==focus&&(!isolate||focus.neighbors.includes(n))).sort((a,b)=>b.r-a.r)]
    for(const n of labels){
      const hot=n===focus
      if(!lens&&!hot&&n.r<6.9&&!isolate&&zoom<1.4)continue
      if(n.u<0||n.u>w||n.v<0||n.v>h)continue
      let label=lens&&w>630&&ring.length<=4&&n.title.length<=42?n.title:short(n.title)
      if(scoped&&n.future)label=L.upcoming+' · '+label
      if(lens&&!hot&&w<480&&label.length>15)label=label.slice(0,14)+'…'
      c.font=(hot?'600 13':n.second?'400 11':'500 12')+'px system-ui'
      while(label.length>3&&c.measureText(label).width>w-26)label=label.slice(0,-2)+'…'
      if(n.second&&label.length>20)label=label.slice(0,19)+'…'
      const relation=lens&&!hot&&!n.second&&ring.length<=6?scoped.relation(center.id,n.id):''
      let sub=relation&&n.role?relation+' · '+n.role:relation
      if(sub&&c.measureText(sub).width>Math.min(w*.36,245))sub=relation
      const width=Math.max(c.measureText(label).width,sub?c.measureText(sub).width:0)+18,height=hot?29:sub?38:22
      const left=Math.max(3,Math.min(w-width-3,n.u-width/2))
      const top=lens&&!hot&&n.v>h/2?Math.min(h-height-2,n.v+n.radius+5):Math.max(2,n.v-(hot?Math.max(11,n.r)+13:n.radius+5)-height)
      if(!hot&&used.some(([x,y,u,v])=>left<u&&top<v&&left+width>x&&top+height>y))continue
      n.bounds=[left,top,left+width,top+height]
      used.push(n.bounds)
      c.fillStyle=hot?n.color:chip
      c.beginPath();c.roundRect(left,top,width,height,7);c.fill()
      c.fillStyle=hot?card:n.second?theme.getPropertyValue('--text-2').trim():ink;c.textBaseline='middle'
      c.textAlign='center'
      c.fillText(label,left+width/2,top+(sub?11:height/2))
      if(sub){
        c.font='500 11px system-ui'
        c.fillStyle=n.color
        c.fillText(sub,left+width/2,top+27)
      }
      c.textAlign='start'
    }
    cancelAnimationFrame(frame)
    if(ageMs<2600||(!reduced&&!paused&&performance.now()-settled<700))frame=requestAnimationFrame(draw)
  }
  const resize=new ResizeObserver(()=>{
    w=canvas.clientWidth;h=canvas.clientHeight
    const ratio=window.devicePixelRatio||1
    canvas.width=w*ratio;canvas.height=h*ratio;c.setTransform(ratio,0,0,ratio,0,0);draw()
  })
  resize.observe(canvas)
  function hit(e){
    {
      const label=nodes.find(({bounds:b})=>b&&e.offsetX>=b[0]&&e.offsetX<=b[2]&&e.offsetY>=b[1]&&e.offsetY<=b[3])
      if(label)return label
    }
    let best,distance=Infinity
    for(const n of nodes){
      const d=Math.hypot(n.u-e.offsetX,n.v-e.offsetY)
      if(d<Math.max(e.pointerType==='touch'?20:12,n.r+4)&&d<distance){
        best=n;distance=d
      }
    }
    return best
  }
  canvas.onpointerdown=e=>{drag=[e.offsetX,e.offsetY,dx,dy,hit(e)?.id];canvas.setPointerCapture(e.pointerId)}
  canvas.onpointermove=e=>{
    if(drag){dx=drag[2]+e.offsetX-drag[0];dy=drag[3]+e.offsetY-drag[1]}
    hover=drag?null:hit(e);canvas.style.cursor=hover?'pointer':drag?'grabbing':'grab';draw()
  }
  canvas.onpointerup=e=>{
    if(e.button===0&&drag&&Math.hypot(dx-drag[2],dy-drag[3])<5)activate(drag[4]??null)
    drag=null;hover=null;draw()
  }
  canvas.onpointercancel=canvas.onpointerleave=()=>{hover=null;drag=null;draw()}
  function magnify(f){zoom=Math.min(4,Math.max(.5,zoom*f));draw()}
  canvas.onwheel=e=>{if(e.ctrlKey||e.metaKey){e.preventDefault();magnify(Math.exp(-e.deltaY*.002))}}
  const tools=root.querySelectorAll('.tools button')
  tools[0].onclick=()=>magnify(.8);tools[1].onclick=()=>magnify(1.25)
  tools[2].onclick=()=>{
    choose(null)
    if(scoped){overview=true;draw()}
  }
  canvas.onkeydown=e=>{
    if(e.key==='Escape'||e.key==='0')choose(null)
    else if(e.key==='+'||e.key==='=')magnify(1.25)
    else if(e.key==='-')magnify(.8)
    else if(e.key==='Enter'){if(scoped)inspectNode(selected||nodes[0]?.id);else detail.querySelector('a')?.click()}
    else if(['ArrowLeft','ArrowUp','ArrowDown','ArrowRight'].includes(e.key)&&nodes.length){
      const offset=['ArrowLeft','ArrowUp'].includes(e.key)?-1:1
      const i=nodes.findIndex(n=>n.id===selected)
      choose(nodes[i<0?0:(i+offset+nodes.length)%nodes.length].id)
    }else return
    e.preventDefault()
  }
  const themeChange=new MutationObserver(()=>{styles.clear();panel();draw()})
  themeChange.observe(document.documentElement,{attributes:true,attributeFilter:['class']})
  function status(){ $('.state').textContent=paused?L.activity_paused:network }
  function apply(){
    const same=JSON.stringify(records)===JSON.stringify(latest)
    records=latest
    if(!same||!nodes.length||scoped)layout()
  }
  $('.pause').onclick=()=>{
    paused=!paused;$('.pause').textContent=paused?L.live_resume:L.pause
    status();if(!paused)apply();else draw()
  }
  if(scoped)scoped.search.oninput=()=>{
    dismiss();panel()
    view(scoped.search.value.trim()&&root.clientWidth<=810?1:0)
  }
  const stop=source.subscribe((rows,failed,center)=>{
    if(scoped){
      if(recordId&&recordId!==center)inspectNode(center)
      selected=center;filter.value='';zoom=1;dx=0;dy=0;overview=false;view(0)
    }
    network=failed?L.activity_retry:L.live;status();latest=rows
    if(!paused||failed||!records.length||scoped)apply()
    else{
      const visible=new Set(rows.map(n=>n.id))
      const current=new Map(rows.map(n=>[n.id,n]))
      if(records.every(n=>visible.has(n.id)&&n.links.every(id=>current.get(n.id).links.includes(id))))return
      records=records.filter(n=>visible.has(n.id)).map(n=>({...n,links:n.links.filter(id=>current.get(n.id).links.includes(id))}))
      layout()
    }
  })
  const clock=scoped?null:setInterval(()=>{
    feed.querySelectorAll('time').forEach(t=>t.textContent=age(Date.parse(t.dateTime)))
  },1000)
  return ()=>{dismiss();stop();themeChange.disconnect();resize.disconnect();clearInterval(clock);cancelAnimationFrame(frame);root.replaceChildren()}
}

// The same reader supplies the page bar, record preview and expanded graph.
// Re-read both directions on every pivot, including links into the new centre.
function pageGraph(trigger,root,brain,name,getRows,record,inspect){
  const doc=root.ownerDocument,{LABELS:L,SENTENCES:S}=shellWords()
  const history=[]
  const rootBatch=20,neighborBatch=60
  let publish,edges,byId
  let modal,panel,back,heading,search,dispose,active,more,pages=1
  function pageRows(){
    const now=Date.now()
    const distance=r=>Number.isFinite(Date.parse(r.date))?Math.abs(now-Date.parse(r.date)):Infinity
    return getRows().slice().sort((a,b)=>distance(a)-distance(b))
  }
  const add=(parent,tag,cls,text)=>{
    const el=doc.createElement(tag)
    el.className=cls
    if(text!=null)el.textContent=text
    return parent.appendChild(el)
  }
  const action=(parent,text,fn)=>{
    const b=add(parent,'button','shell-pin-btn',text)
    b.type='button';b.onclick=fn
    return b
  }
  const pageTitle=()=>name||root.querySelector('h1,.shell-page-title')?.textContent||doc.title
  const allowedLink=l=>l.readable===true&&!['see','change','member','owned_by','keeps'].includes(l.kind)
  const titleOf=n=>[n.name,n.title,n.subject].find(s=>typeof s==='string'&&s.trim())||n.kind
  async function network(seeds,signal,mini,show,depth=1){
    const [menu,scope]=await brain.graphContext()
    if(signal.aborted)return
    const allowed=new Set(menu.entries.filter(e=>!e.admin&&e.kind&&!menu.frame?.off_types?.[e.kind]).map(e=>e.kind))
    const links=new Map(),nodes=new Map(),starters=new Map(seeds.map(r=>[r.id,r]))
    let partial=false
    const single=starters.size===1
    const local=single&&!mini
    async function read(ids,primary,second=false){
      for(let i=0;i<ids.length;i+=50){
        let batch=ids.slice(i,i+50)
        while(batch.length){
          const fields='&fields=kind,name,title,subject,started_at,status&fact_kinds=substrate&facts_limit=5&include=facts'
          const q='nodes?ids='+batch.map(encodeURIComponent).join(',')+fields+
            (primary||local&&!second?',links&links_limit='+(mini?24:primary?Math.min(1000,100*depth):24):'')
          const result=await brain.activityRead(q,signal)
          if(signal.aborted)return
          for(const node of result.nodes){
            const body=object(node.body)
            if(!body||node.ended||node.facts_next||!isDrawable({body,facts:(node.facts||[]).map(f=>({...f,body:object(f.body)}))},scope.owned,scope.installers))continue
            if(!primary&&!allowed.has(body.kind))continue
            const row=starters.get(node.id)
            const when=Date.parse(body.started_at||row?.date)
            const at=Number.isFinite(when)?when:Date.parse(node.at)||Date.now()
            const title=String(row?.title||titleOf(body))
            const role=body.name&&typeof body.title==='string'&&body.title!==title?body.title:''
            nodes.set(node.id,{id:node.id,title,role,kind:body.kind,at,state:body.status,future:when>Date.now()&&(!body.status||body.status==='scheduled'),second,action:primary?'updated':'activity_linked'})
            if(primary&&node.links_next)partial=true
            for(const l of node.links||[]){
              if(!allowedLink(l)||l.id===node.id)continue
              if(!links.has(node.id))links.set(node.id,new Map())
              if(!links.has(l.id))links.set(l.id,new Map())
              links.get(node.id).set(l.id,l)
              links.get(l.id).set(node.id,{kind:l.kind,dir:l.dir==='in'?'out':'in'})
            }
          }
          if(!result.unread?.length)break
          if(result.unread.length>=batch.length)throw Error()
          batch=result.unread
        }
      }
    }
    await read([...starters.keys()],true)
    if(signal.aborted)return
    const rank=id=>[...links.get(id).values()].some(l=>Number(l.kind)===102)?1:0
    const ids=[...links.keys()].filter(id=>!starters.has(id)).sort((a,b)=>rank(b)-rank(a)||links.get(b).size-links.get(a).size)
    const batchSize=mini?10:local?(panel.clientWidth<540?6:12)*depth:neighborBatch*depth
    let hasMore=ids.length>batchSize||(partial&&depth<10)
    ids.splice(batchSize)
    function emit(){
      const now=Date.now()
      const rows=[...nodes.values()].sort((a,b)=>Number(starters.has(b.id))-Number(starters.has(a.id))||
        Number(a.second)-Number(b.second)||(single&&links.has(a.id)&&links.has(b.id)?rank(b.id)-rank(a.id):0)||Math.abs(now-a.at)-Math.abs(now-b.at))
      for(const row of rows)row.links=[...(links.get(row.id)?.keys()||[])].filter(id=>nodes.has(id))
      if(record&&!mini){
        const roles=shellCompose.pageRoles(root)
        for(const row of rows){
          const role=roles.get(row.id)
          if(role&&!row.role)row.role=L.graph_role_source+' · '+role
        }
      }
      show(rows,links,menu,scope,partial,hasMore)
    }
    await read(ids,false)
    if(signal.aborted)return
    if(local&&ids.length<batchSize){
      const next=[...links.keys()].filter(id=>!nodes.has(id)&&!ids.includes(id))
        .sort((a,b)=>links.get(b).size-links.get(a).size||rank(b)-rank(a))
      const room=batchSize-ids.length
      hasMore||=next.length>room
      await read(next.slice(0,room),false,true)
    }
    if(!signal.aborted)emit()
  }
  function close(){
    active?.abort()
    pages=1
    dispose?.();dispose=null
    if(modal){modal.close();modal.remove();modal=null}
    history.length=0
    if(trigger.isConnected){
      trigger.focus({preventScroll:true})

    }
  }
  function display(restore){
    active?.abort()
    active=new AbortController()
    const {signal}=active
    search.value=''
    const pivot=history.at(-1),depth=pivot?.pages||pages
    const candidates=pivot?[pivot]:pageRows()
    const seeds=candidates.slice(0,rootBatch*depth)
    more.hidden=true
    heading.textContent=pivot?.title||pageTitle()
    back.hidden=!pivot
    if(pivot){
      const parent=history.at(-2)?.title||pageTitle()
      back.textContent='‹ '+parent
      back.title=L.back+' · '+parent
      back.setAttribute('aria-label',back.title)
    }
    if(!dispose||!seeds.length){
      dispose?.();dispose=null
      panel.replaceChildren()
      const status=add(panel,'div','sg-message',seeds.length?L.activity_loading:S.graph_empty)
      status.setAttribute('role','status')
    }
    if(!seeds.length){search.disabled=true;return}
    search.disabled=false
    panel.setAttribute('aria-busy','true')
    const source={
      inspect,
      initial:pivot?.id||(record?seeds[0].id:null),
      search,
      subscribe(fn){publish=fn;return ()=>{}},
      explore(node){
        history.push({id:node.id,title:node.title,fromQuery:search.value})
        display()
      },
      relation(a,b){
        const l=edges.get(a)?.get(b)
        if(Number(l?.kind)===105){
          const event=byId.get(l.dir==='in'?a:b)
          if(event?.future||event?.state==='scheduled')return l.dir==='in'?L.graph_invitee:(event.future?L.upcoming:L.graph_link)
          if(event?.state!=='completed')return L.graph_link
        }
        return l?(l.dir==='out'?'→ ':'← ')+(L['graph_rel_'+l.kind]||L.graph_link):L.graph_link
      }
    }
    network(seeds,signal,false,(rows,links,menu,scope,partial,hasMore)=>{
      if(signal.aborted)return
      more.hidden=!(hasMore||(!pivot&&getRows().length>seeds.length))
      more.title=hasMore?L.graph_related:S.graph_page
      edges=links
      byId=new Map(rows.map(row=>[row.id,row]))
      if(!dispose){
        panel.replaceChildren()
        if(!rows.length){panel.removeAttribute('aria-busy');add(panel,'div','sg-message',S.graph_empty);return}
        dispose=mount(panel,brain,menu,scope,id=>brain.href(id),source)
      }
      panel.removeAttribute('aria-busy')
      publish(rows,false,source.initial)
      if(restore){search.value=restore;search.oninput()}
      if(partial||hasMore||candidates.length>seeds.length)panel.querySelector('.summary').textContent+=' · '+S.graph_partial
    },depth).catch(()=>{
      if(signal.aborted)return
      panel.removeAttribute('aria-busy')
      dispose?.();dispose=null
      panel.replaceChildren()
      const error=add(panel,'div','sg-message',S.more_failed)
      action(error,L.try_again,()=>display(restore))
    })
  }
  function open(){
    if(modal)return
    modal=add(doc.body,'dialog','shell-graph-dialog')
    modal.setAttribute('aria-label',L.graph)
    const bar=add(modal,'header','sg-top')
    back=action(bar,'‹ '+L.back,()=>display(history.pop()?.fromQuery))
    add(bar,'span','sg-label',L.graph)
    heading=add(bar,'strong','sg-heading')
    search=add(bar,'input','sg-search')
    search.type='search';search.placeholder=L.search;search.setAttribute('aria-label',L.search)
    more=action(bar,L.more,()=>{
      const pivot=history.at(-1)
      if(pivot)pivot.pages=(pivot.pages||1)+1
      else pages++
      display(search.value)
    })
    action(bar,'×',close).setAttribute('aria-label',L.close)
    panel=add(modal,'div','shell-activity sg-panel')
    modal.oncancel=e=>{e.preventDefault();close()}
    modal.onkeydown=e=>{if(e.key==='Escape')e.stopPropagation()}
    modal.addEventListener('click',e=>{
      if(e.target.closest('a'))close()
    })
    modal.showModal()
    display()
  }
  function updated(){

    // A snapshot stays put as the table reads more rows in the background.
    if(modal&&!history.length){
      const count=getRows().length
      if(search.disabled&&count)display()
      else if(count>pages*rootBatch)more.hidden=false
    }
  }
  trigger.onclick=open
  trigger.title=L.graph
  root.addEventListener('shell-graph-rows',updated)
  return ()=>{
    root.removeEventListener('shell-graph-rows',updated)
    trigger.onclick=null
    if(modal)close()
  }
}
return {mount,pageGraph}
})()
