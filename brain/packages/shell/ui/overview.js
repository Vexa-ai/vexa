/* Workspace panels use the same caller and record routes as the underlying lists. */
var shellOverview = (function () {
  "use strict";
  function mount(frame, route, brain, w, href, callerOf) {
    const page = route.overview, lane = frame.querySelector(".shell-main");
    if (!lane || !w.hub_calls) return;
    if (page === w.hub_spaces) {
      frame.classList.add("hub-wide");
      return;
    }
    const doc = frame.ownerDocument, win = doc.defaultView;
    let stopped = false;
    const cleanup = [];
    function add(parent, tag, cls, value) {
      const node = doc.createElement(tag);
      if (cls) node.className = cls;
      if (value != null) node.textContent = value;
      parent.appendChild(node);
      return node;
    }
    if (!["home",w.hub_articles].includes(page)) {
      const bar = frame.querySelector(".shell-head > .shell-parts");
      if (!bar || !w.hub_primary) return;
      const primary = w.hub_primary.split(",").map(key => w[key]);
      const tabs = Array.from(bar.children, el => ({
        el, kind: el.href ? new URL(el.href).searchParams.get("t") : route.layoutPage || page,
        current: el.hasAttribute("aria-current")
      }));
      if (!primary.every(kind => tabs.some(tab => tab.kind === kind))) return;
      bar.classList.add("hub-parts");
      const more = add(bar,"details","hub-extra");
      const summary = add(more,"summary","shell-part",w.hub_other_tabs);
      const menu = add(more,"div");
      const narrow = win.matchMedia("(max-width: 760px)");
      function arrange() {
        more.open = false;
        for (const {el,kind,current} of tabs) {
          if (current || (!narrow.matches && primary.includes(kind))) bar.insertBefore(el,more);
          else menu.appendChild(el);
        }
        more.hidden = !menu.childElementCount;
      }
      function outside(e) { if (!more.contains(e.target)) more.open = false }
      more.onkeydown = e => {
        if (e.key !== "Escape" || !more.open) return;
        e.stopPropagation();
        more.open = false;
        summary.focus();
      };
      arrange();
      narrow.addEventListener("change",arrange);
      doc.addEventListener("pointerdown",outside);
      doc.addEventListener("focusin",outside);
      cleanup.push(() => {
        narrow.removeEventListener("change",arrange);
        doc.removeEventListener("pointerdown",outside);
        doc.removeEventListener("focusin",outside);
      });
      for (const {el,kind,current} of tabs) {
        if (!primary.includes(kind)) continue;
        const grouped = kind === w[w.hub_breakdown];
        const by = grouped ? "&by=record."+encodeURIComponent(w.hub_group_field) : "";
        brain.v1("/tally?kind="+encodeURIComponent(kind)+by).then(data => {
          const bucket = data.buckets?.[0];
          if (stopped || !bucket || !Number.isFinite(bucket.n)) return;
          add(el,"small","",bucket.n.toLocaleString()+(data.partial ? "+" : "")).setAttribute("aria-hidden","true");
          if (!current || !grouped || data.partial || !bucket.groups?.length) return;
          const filters = new Map(Array.from(frame.querySelectorAll(".shell-tabs a[href]"),a =>
            [new URL(a.href).searchParams.get("st"),a]));
          const groups = bucket.groups.filter(g => g.value && g.n && filters.has(g.value));
          if (!groups.length) return;
          const row = add(bar.parentElement,"div","hub-distribution");
          add(row,"strong","",w.hub_distribution);
          const track = add(row,"div","hub-track");
          for (const {value,n} of groups) {
            const filter = filters.get(value);
            const segment = add(track,"i");
            segment.style.flexGrow = String(n);
            const a = link(row,filter.href,filter.textContent);
            if (filter.hasAttribute("aria-current") || new URL(win.location.href).searchParams.get("st") === value)
              a.setAttribute("aria-current","page");
            add(a,"b","",n);
          }
        }).catch(() => {});
      }
      return dispose;
    }
    const root = doc.createElement("div");
    root.className = "hub hub-" + page;
    lane.insertBefore(root,lane.firstChild);
    function link(parent, url, title, cls) {
      const a = add(parent,"a",cls,title);
      a.href = url;
      return a;
    }
    function button(parent,title,fn) {
      const b = add(parent,"button","",title);
      b.type = "button";
      b.onclick = fn;
      return b;
    }
    function panel(parent,title,url) {
      const section = add(parent,"section","hub-panel");
      const head = add(section,"header","hub-head");
      add(head,"h2","",title);
      if (url) link(head,url,w.hub_all);
      return add(section,"div","hub-list");
    }
    const list = kind => "?t=" + encodeURIComponent(kind);
    const platform = r => String(r.platform || "").replaceAll("_"," ").replace(/\b[a-z]/g,c=>c.toUpperCase());
    const name = r => r.body.title || r.body.name || r.body.text || r.body.subject || (r.body.kind === w.hub_calls ?
      r.body.goal || [platform(r.body) || w.hub_fallback,date(r.body.started_at)].filter(Boolean).join(" · ") : "");
    const date = value => isFinite(Date.parse(value)) ? new Date(value).toLocaleString(undefined,
      {month:"short",day:"numeric",hour:"2-digit",minute:"2-digit"}) : "";
    const summary = r => String(r.body.lead || r.body.about || "").replace(/\[\[([^|\]]+)\|[^\]]+\]\]/g,"$1").replace(/\*\*|__|`/g,"").replace(/\[([^\]]+)\]\([^)]+\)/g,"$1");
    const excerpt = r => summary(r).slice(0,240);
    function rows(box,records,empty) {
      box.replaceChildren();
      if (!records.length) add(box,"small","",empty || w.hub_none);
      records.forEach(r => {
        const a = link(box,href(r.id),null,"hub-row");
        add(a,"strong","",name(r));
        add(a,"time","",date(r.body.started_at || r.at));
        if (r.labels?.length) add(a,"small","hub-labels",r.labels.join(" · "));
        if (excerpt(r)) add(a,"span","",excerpt(r));
      });
    }
    function load(box,request,render) {
      box.textContent = w.hub_loading;
      request.then(result => { if (!stopped) render(result) }).catch(() => {
        if (!stopped) box.textContent = w.hub_error;
      });
    }
    function browse(parent,kind,title,placeholder,groupKind) {
      const box = panel(parent,title,list(kind)+"&v=all");
      const input = add(box,"input");
      input.type = "search";
      input.placeholder = placeholder;
      input.setAttribute("aria-label",placeholder);
      const filters = groupKind && add(box,"div","hub-refine");
      const count = filters && add(filters,"output");
      if (count) count.tabIndex = -1;
      const target = add(box,"div");
      const items = [];
      let limit = 5, active, partial = false, pending = true;
      const choices = new Map();
      const reset = filters && button(filters,w.hub_reset,() => {
        input.value = "";
        select(null);
        input.focus();
      });
      function select(id) {
        active = id;
        choices.forEach((b,key) => b.setAttribute("aria-pressed",String(key === active)));
        limit = 5;
        draw();
        if (input.getBoundingClientRect().top < 72) {
          input.scrollIntoView({block:"start"});
          count.focus({preventScroll:true});
        }
      }
      const more = button(box,w.hub_more,() => {
        limit += 10;
        draw();
      });
      more.hidden = true;
      if (filters) filters.hidden = true;
      function draw() {
        if (pending && !items.length) return;
        const q = input.value.toLocaleLowerCase().trim();
        const matches = items.filter(r => (!active || r.parents.includes(active)) &&
          (!q || [name(r),summary(r),...(r.labels || [])].join(" ").toLocaleLowerCase().includes(q)));
        if (filters) {
          filters.hidden = false;
          count.textContent = [active ? choices.get(active).dataset.label : w.hub_index_results,
            matches.length + (partial ? "+" : "")].join(" · ");
          reset.hidden = !q && !active;
        }
        rows(target,matches.slice(0,limit),q || active ? w.hub_no_match : w.hub_none);
        more.hidden = matches.length <= limit;
      }
      input.oninput = () => { limit = 5; draw() };
      target.textContent = w.hub_loading;
      const rail = panel(parent,w.hub_topics,list(groupKind));
      rail.textContent = w.hub_loading;
      // Fetch successive projected pages for the index, independent of how
      // many rows are drawn. A short page may still carry a cursor.
      async function index(type,opts) {
        const result = new Map();
        let next;
        do {
          const batch = await brain.find({kind:type,order:"at",desc:true,lim:150,cursor:next,...opts});
          if (stopped) break;
          for (const r of batch.results) if (name(r)) result.set(r.id,r);
          if (batch.left_out) partial = true;
          next = batch.cursor;
        } while (next);
        return result;
      }
      Promise.all([index(kind,{projectFields:w.hub_index_fields,groupLink:w.hub_index_link}),
        index(groupKind,{projectFields:w.hub_listing_fields})]).then(([all,groups]) => {
        if (stopped) return;
        const sizes = new Map();
        for (const r of all.values()) {
          const meta = r.body[w.hub_index_meta] || {};
          const tags = r.parents.filter(id => groups.has(id)).map(id => {
            sizes.set(id,(sizes.get(id)||0)+1);
            return name(groups.get(id));
          });
          if (!tags.length) tags.push(meta[w.hub_index_group]);
          r.labels = [...tags,meta[w.hub_index_owner]].filter(v => typeof v === "string" && v);
          items.push(r);
        }
        rail.replaceChildren();
        const sorted = Array.from(sizes).sort((a,b) => b[1]-a[1]);
        for (const [id,size] of sorted) {
          const title = name(groups.get(id));
          const row = add(rail,"div","hub-facet");
          const b = button(row,"",() => select(active === id ? null : id));
          b.dataset.label = title;
          b.setAttribute("aria-pressed","false");
          add(b,"strong","",title);
          add(b,"small","",size + (partial ? "+" : ""));
          const meter = add(b,"i");
          meter.style.width = 100*size/sorted[0][1]+"%";
          choices.set(id,b);
          link(row,href(id),"↗").setAttribute("aria-label",title);
        }
        if (!sorted.length) rows(rail,Array.from(groups.values()).slice(0,8));
        pending = false;
        draw();
      }).catch(() => {
        if (!stopped) rail.textContent = target.textContent = w.hub_error;
      });
    }
    const start = r => Date.parse(r.body.started_at);
    const valid = r => Number.isFinite(start(r)) && !["cancelled","deleted"].includes(r.body.status);
    const timed = (upcoming,days) => brain.find({kind:w.hub_calls,projectFields:w.hub_call_fields,order:"record.started_at",
      desc:!upcoming,lim:upcoming ? 40 : 100,where:{all:[{path:"record.started_at",
        op:upcoming ? "future_within" : "past_within",value:days*86400}]}});
    const upcoming = () => timed(true,14).then(data =>
      data.results.filter(r=>valid(r) && r.body.status==="scheduled").sort((a,b)=>start(a)-start(b)));
    function preview(box,items) {
      if (!items.length) { box.parentElement.remove(); return }
      rows(box,items.slice(0,3));
    }
    function recent(grid,kind,title) {
      const box = panel(grid,title,list(kind));
      load(box,brain.find({kind,projectFields:w.hub_listing_fields,order:"at",desc:true,lim:3}),data => preview(box,data.results.filter(name)));
      return box;
    }
    if (page === "home") {
      const now = new Date();
      const day = offset => new Date(now.getFullYear(),now.getMonth(),now.getDate()+offset);
      const short = d => d.toLocaleDateString("en-GB",{day:"numeric",month:"short"});
      const title = frame.querySelector(".shell-head h1, .shell-page-title");
      if (title) title.textContent = now.toLocaleDateString("en-GB",{weekday:"long",day:"numeric",month:"long"});
      const grid = add(root,"div","hub-grid");
      const agenda = add(grid,"div","hub-stack");
      const context = add(grid,"div","hub-stack");
      const past = timed(false,15);
      // Match the detail view's linked plan title. A recording keeps its own id and time.
      function linkedNames(targets) {
        if (!targets.length) return;
        const ids=[...new Set(targets.map(t=>t.id))];
        brain.about(ids,[w.hub_calls]).then(data=>{
          if (stopped) return;
          for (const {id,show} of targets) {
            const rec=data[id];
            if (rec?.body?.kind!==w.hub_calls) continue;
            const plan=rec.ends.find(e=>e.dir==="out");
            show({...rec.body,title:rec.body.title || plan?.body.title});
          }
        }).catch(()=>{});
      }
      function callTimes(box,items,describe) {
        const missing=[];
        box.querySelectorAll("time").forEach((time,i)=>{
          const item=items[i];
          function draw(body) {
            time.textContent=describe(body);
            time.hidden=!time.textContent;
          }
          draw(item.body);
          if (!item.body.title) missing.push({id:item.id,show(body) {
            if (!body.title || !time.isConnected) return;
            time.parentElement.querySelector("strong").textContent=body.title;
            draw({...item.body,title:body.title});
          }});
        });
        linkedNames(missing);
      }
      const live = panel(agenda,w.hub_live,list(w.hub_calls));
      live.parentElement.classList.add("hub-live");
      live.parentElement.classList.add("hub-pending");
      load(live,past,data => {
        live.parentElement.classList.remove("hub-pending");
        preview(live,data.results.filter(r => r.body.status==="active" && valid(r)));
      });
      const tasks = panel(agenda,w.hub_tasks,list(w.hub_actions));
      const due = r => r.body[w.hub_task_due];
      const stage = r => r.body[w.hub_group_field];
      const finished = r => stage(r) === w.hub_task_done;
      const localDay = d => [d.getFullYear(),String(d.getMonth()+1).padStart(2,"0"),String(d.getDate()).padStart(2,"0")].join("-");
      const dateOnly = v => /^\d{4}-\d{2}-\d{2}$/.test(v);
      async function readTasks() {
        const open = [w.hub_task_todo,w.hub_task_waiting];
        const stages = [...open,w.hub_task_done];
        const query = {kind:w.hub_actions,projectFields:w.hub_task_fields,order:"at",desc:true};
        const byStage = value => ({path:"record."+w.hub_group_field,op:"in",value});
        // Include dates on either side of midnight in other offsets, then compare in the viewer's time zone.
        const path = "record."+w.hub_task_due;
        const where = {all:[byStage(stages),{path,op:"ge",value:localDay(day(-2))},{path,op:"lt",value:localDay(day(3))}]};
        const today = localDay(now), items = new Map();
        let cursor,partial=false;
        do {
          const data = await brain.find({...query,where,lim:100,cursor});
          if (stopped) return;
          partial ||= !!data.left_out;
          for (const r of data.results) {
            const v = due(r);
            if (v && name(r) && stages.includes(stage(r)) && (dateOnly(v) ? v : localDay(new Date(v))) === today) items.set(r.id,r);
          }
          cursor=data.cursor;
        } while (cursor);
        if (items.size) return {today:true,partial,items:[...items.values()].sort((a,b)=>Number(finished(a))-Number(finished(b)))};
        const data = await brain.find({...query,where:{all:[byStage(open)]},lim:10});
        return {items:data.results.filter(r=>open.includes(stage(r)) && name(r)).slice(0,3)};
      }
      function taskRow(parent,item) {
        const row = add(parent,"div","hub-task");
        if (finished(item)) {
          const mark=add(row,"span","hub-finished","✓");
          mark.setAttribute("role","img");
          mark.setAttribute("aria-label",w.hub_task_complete);
        }
        const details = add(row,"div","hub-task-info");
        const entry = link(details,href(item.id),null,"hub-row");
        add(entry,"strong","",name(item));
        const v=due(item);
        const meta=[stage(item)===w.hub_task_waiting && w.hub_task_wait,dateOnly(v) ? v : date(v),item.body.owner_name].filter(Boolean);
        if (meta.length) add(entry,"small","",meta.join(" · "));
        const id=item.body[w.hub_source_key];
        if (id) return {id,show(body) {
          if (row.isConnected) link(details,href(id),name({body}),"hub-task-source");
        }};
      }
      load(tasks,readTasks(),({items,today,partial}) => {
        if (!items.length) { tasks.parentElement.remove(); return }
        if (today) {
          const title = tasks.parentElement.querySelector("h2");
          title.textContent=w.hub_due;
          if (!partial) {
            const n = items.filter(finished).length;
            const badge = add(title,"span","hub-progress",n+"/"+items.length);
            badge.style.setProperty("--progress",100*n/items.length+"%");
            badge.setAttribute("role","img");
            badge.setAttribute("aria-label",w.hub_task_progress.replace("{done}",n).replace("{total}",items.length));
          }
        }
        tasks.replaceChildren();
        linkedNames(items.slice(0,3).map(item=>taskRow(tasks,item)).filter(Boolean));
        if (items.length <= 3) return;
        const extra = add(tasks,"div");
        extra.hidden = true;
        const more = w.hub_task_expand.replace("{total}",items.length);
        const toggle = button(tasks,more,()=>{
          if (!extra.childElementCount) linkedNames(items.slice(3).map(item=>taskRow(extra,item)).filter(Boolean));
          extra.hidden=!extra.hidden;
          toggle.textContent=extra.hidden ? more : w.hub_task_collapse;
          toggle.setAttribute("aria-expanded",String(!extra.hidden));
        });
        toggle.setAttribute("aria-expanded","false");
      });
      const recentCalls = panel(agenda,w.hub_past,list(w.hub_calls)+"&w=past");
      let truncated = false;
      const completed = past.then(data => {
        truncated = Boolean(data.cursor);
        return data.results.filter(r => valid(r) && r.body.status==="completed").sort((a,b)=>start(b)-start(a));
      });
      load(recentCalls,completed.then(items => items.length ? items :
        brain.find({kind:w.hub_calls,projectFields:w.hub_call_fields,order:"record.started_at",desc:true,lim:3,
          where:{all:[{path:"record.status",op:"in",value:["completed"]}]}}).then(data=>data.results.filter(valid))),items => {
        preview(recentCalls,items);
        callTimes(recentCalls,items,r=>{
          const names=Array.from(new Set((Array.isArray(r.participants)?r.participants:[]).map(p=>p.name).filter(Boolean)));
          const guests=names.slice(0,2).join(", ")+(names.length>2?" +"+(names.length-2):"");
          const minutes=r.duration_seconds>0?Math.ceil(r.duration_seconds/60):Math.ceil((Date.parse(r.ended_at)-Date.parse(r.started_at))/60000);
          return [(r.title || r.goal) && short(new Date(r.started_at)),minutes>0 && minutes+" "+w.hub_minutes,guests || ((r.title || r.goal) && platform(r))].filter(Boolean).join(" · ");
        });
      });
      function selection(box,group,draw) {
        const result=add(box,"div","hub-selection");
        result.setAttribute("aria-live","polite");
        function select(active) {
          for (const cell of group.children) cell.setAttribute("aria-pressed",String(cell===active));
          result.replaceChildren();
          if (active) {
            const head=add(result,"div","hub-head");
            add(head,"strong","",active.title);
            button(head,w.hub_reset,()=>{select(null);active.focus()});
          }
          draw(result,active);
        }
        for (const cell of group.children) cell.onclick=()=>select(cell.getAttribute("aria-pressed")==="true" ? null : cell);
        select(null);
      }
      function week(box,items,history) {
        const days = Array.from({length:history?14:7},(_,i)=>i-(history?13:0));
        const counts = days.map(i=>items.filter(r=>start(r)>=day(i) && start(r)<day(i+1)).length);
        const max = Math.max(1,...counts);
        if (history) {
          const metric=add(box,"div","hub-total");
          add(metric,"b","",counts.reduce((a,b)=>a+b,0));
          add(metric,"small","",w.hub_period);
        }
        const strip=add(box,"div",history?"hub-bars":"hub-week");
        days.forEach((offset,i)=>{
          const d=day(offset), n=counts[i];
          const col=add(strip,"button");
          col.type="button";
          col.title=short(d)+" · "+n;
          col.setAttribute("aria-label",col.title);
          if (history) {
            add(col,"i").style.height=Math.max(3,100*n/max)+"%";
            col.style.opacity=n ? String(.55+.45*n/max) : ".18";
          } else {
            add(col,"small","",d.toLocaleDateString("en-GB",{weekday:"short"}));
            add(col,"b","",d.getDate());
            add(col,"span","","•".repeat(Math.min(3,n)));
          }
        });
        if (history) {
          const range=add(box,"div","hub-head");
          for (const i of [-13,0]) add(range,"small","",short(day(i)));
        }
        selection(box,strip,(target,cell)=>{
          if (!cell && history) return;
          const i=days[Array.from(strip.children).indexOf(cell)];
          const visible=cell ? items.filter(r=>start(r)>=day(i) && start(r)<day(i+1)) : items.slice(0,3);
          const entries=add(target,"div");
          rows(entries,visible,history?w.hub_none:w.hub_ready);
          callTimes(entries,visible,r=>r.title || r.goal ? [date(r.started_at),platform(r)].filter(Boolean).join(" · ") : "");
        });
      }
      const activity=panel(context,w.hub_activity,list(w.hub_calls)+"&w=past");
      load(activity,completed,items=>{
        activity.replaceChildren();
        if (!items.some(r=>start(r)>=day(-13))) {activity.parentElement.remove();return}
        week(activity,items,true);
        if (truncated) activity.querySelector("b").append("+");
      });
      const next=panel(context,w.hub_next,list(w.hub_calls)+"&w=up");
      load(next,upcoming(),items=>{
        next.replaceChildren();
        week(next,items,false);

      });
      const updatesBox=recent(root,w.hub_articles,w.hub_recent_wiki);
      const groupsBox=recent(root,w.hub_spaces,w.hub_teams);
      if (title && brain.tableLayouts && w.layout_kind) {
        const blocks={live,tasks,recent:recentCalls,activity,next,wiki:updatesBox,spaces:groupsBox};
        const widgets=Object.fromEntries(w.hub_widget_keys.split(",").filter(key=>blocks[key]).map(key=>[key,blocks[key]]));
        const columns=Object.entries(widgets).map(([key,box])=>({key,label:box.parentElement.querySelector("h2").textContent}));
        const picker=add(title.parentElement,"select","hub-switch");
        picker.setAttribute("aria-label",w.hub_home_view);
        cleanup.push(()=>picker.remove());
        add(picker,"option","",w.hub_default).value="";
        const presets=add(picker,"optgroup");
        presets.label=w.layout_preview;
        const layouts=w.hub_presets.split("|").map(entry=>{
          const [label,keys]=entry.split(":");
          return [w[label],keys.split(",")];
        });
        const samples=layouts.map(([label],i)=>{
          const option=add(presets,"option","",label);
          option.value="p"+i;
          return option;
        });
        const saved=add(picker,"optgroup");
        saved.label=w.hub_saved_views;
        saved.hidden=true;
        const personal=new Map();
        function register(id,label,data) {
          const option=personal.get(id)?.option || add(saved,"option");
          option.value=id;
          option.textContent=label;
          personal.set(id,{option,label,data});
          saved.hidden=false;
          samples.forEach((sample,i)=>{
            const [name,keys]=layouts[i];
            const matches=Array.from(personal.values()).filter(r=>r.label===name);
            const identical=matches.some(({data})=>data?.density==="default" && Array.isArray(data.hidden) &&
              data.hidden.length===keys.length && keys.every(k=>data.hidden.includes(k)));
            if (identical) sample.remove();
            else {
              sample.textContent=matches.length ? name+" · "+w.layout_preview : name;
              if (!sample.parentElement) presets.appendChild(sample);
            }
          });
          presets.hidden=!presets.children.length;
          if(new URL(win.location.href).searchParams.get("sv")===id) picker.value=id;
        }
        let caller,locked=false,ready=false;
        function lock(value) { locked=value; picker.disabled=locked || !caller || !ready }
        brain.tableLayouts.set(root,{columns,register,lock,focus:()=>picker.focus({preventScroll:true}),
          ready(){ready=true;lock(locked)},apply(data,key){
          root.classList.toggle("hub-compact",data.density==="compact");
          for (const [key,box] of Object.entries(widgets)) box.closest(".hub-panel")?.toggleAttribute("hidden",data.hidden.includes(key));
          const index=layouts.findIndex(([label])=>label===data.name);
          picker.value=key ?? (index>=0 && samples[index].parentElement ? "p"+index : new URL(win.location.href).searchParams.get("sv") || "");
        }});
        picker.onchange=()=>{
          const preset=layouts.find((_,i)=>picker.value==="p"+i);
          const views=brain.openTable;
          if (!views || locked) return;
          if (!preset) return views.select(picker.value);
          return views.preview({page,base:views.context().base,asNew:true,
            name:preset[0],hidden:preset[1],density:"default"},caller);
        };
        picker.disabled=true;
        Promise.all([brain.whoami(),brain.find({kind:w.layout_kind,withAuthor:true,lim:100,
          where:{all:[{path:"record.page",op:"eq",value:page}]}})]).then(([who,data])=>{
          if(stopped) return;
          caller=callerOf(who);
          for(const row of data.results) if(caller && row.by===caller && row.body.page===page && !personal.has(row.id)) register(row.id,row.body.name,row.body);
          lock(locked);
        }).catch(()=>{picker.title=w.hub_error});
      }
    } else if (page === w.hub_articles) {
      const grid = add(root,"div","hub-grid hub-library");
      browse(grid,page,w.hub_library,w.hub_knowledge,w.hub_categories);
    }
    function dispose() {
      stopped = true;
      cleanup.forEach(fn => fn());
    }
    return dispose;
  }
  return {mount};
})();
