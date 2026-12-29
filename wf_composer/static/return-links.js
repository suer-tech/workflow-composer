import {phaseNames, qualityRoutes} from "./transition-plan.js";

const origins = {build:"reviewer:judge", verify:"verify_analysis", review:"verdict", approve:"human"};
const order = Object.keys(phaseNames);

export function transitionSource(event, previous) {
  if (event.payload?.return_from) return event.payload.return_from;
  if (previous && (previous.story_id===event.story_id || previous.phase==="approve" && previous.story_id==null))
    return previous.phase;
}

// Proposals can be rejected or superseded. Only a transition starts a return.
// Older runs have no return_from; match their preceding outcome within the same Story.
export function appliedReturns(run, events) {
  const history = [], reasons = new Map();
  let outcome, approval, last;
  for (const event of events) {
    const {phase,kind,payload,story_id:story} = event;
    if (kind === phase+"_route") reasons.set(phase,event);
    if (phase==="approve" && kind==="decision" && payload?.action==="rework")
      approval = payload.args?.feedback;
    if (kind==="phase_completed" || kind==="phase_rejected") outcome=event;
    if (kind!=="transition") continue;
    const from=transitionSource(event,outcome);
    outcome=null;
    last=null;
    const proposal = reasons.get(from);
    const choice = proposal?.story_id===story ? proposal?.payload : null;
    reasons.clear();
    if (!Object.hasOwn(origins,from) || order.indexOf(phase)<0 || order.indexOf(phase)>=order.indexOf(from)) continue;
    last = {from,to:phase,story,id:event.id,taskOnly:story===run.task_id,
      reason:from==="approve" ? approval : choice?.route===phase ? choice.reason : null};
    history.push(last);
  }
  if (last && run.status==="running" && run.phase===last.to && (run.story_id==null || run.story_id===last.story))
    last.active=true;
  return history;
}

// A factory or draft describes the workflow. A run shows only its own history,
// including the empty history before its first confirmed return.
export function returnLinks(route, phases, history) {
  const edges = new Map();
  const lanes = new Map([...route.children].map(node=>[node.dataset.lane,node]));
  const bar = (phase,step) => lanes.get(phase)?.querySelector(step ?
    '[data-step="'+step+'"]' : '.workflow-steps > li:not([data-active=false])');
  function add(from,to,entry) {
    const key=from+"-"+to;
    if (!edges.has(key)) {
      const source=bar(from,origins[from]), target=bar(to);
      if (!source || !target || source===target) return;
      edges.set(key,{from,to,source,target,visits:[],active:false});
    }
    if (entry) {
      edges.get(key).visits.push(entry);
      if (entry.active) edges.get(key).active=true;
    }
  }
  if (history===null && lanes.has("build")) {
    for (const source of ["verify","review"]) {
      for (const target of qualityRoutes(phases,source))
        if (order.indexOf(target)>=0 && order.indexOf(target)<order.indexOf(source)) add(source,target);
    }
    for (const target of ["enrich","architect"]) add("build",target);
    for (const target of ["enrich","architect","plan","build"]) add("approve",target);
  }
  for (const item of history ?? []) add(item.from,item.to,item);
  const links=[...edges.values()];
  for (const lane of lanes.values()) {
    const inbound=links.filter(link=>link.to===lane.dataset.lane && link.visits.length);
    lane.toggleAttribute("data-has-returns",inbound.length>0);
    inbound.forEach((link,i)=>{link.slot=i;});
  }
  for (const link of links) {
    const {from,to,target,visits}=link;
    const name=phaseNames[from]+" → "+phaseNames[to];
    const destination=target.dataset.step==="update_map" ? " · Обновление карты ветвлений" : "";
    link.state=link.active?"active":visits.length?"past":"possible";
    const label=visits.length ? "Возвратов · "+visits.length+(link.active?" · В работе":"") :
      from==="build" ? "Возможен при повторном отклонении судьёй" :
      from==="approve" ? "Возможен при отправке на доработку" : "Возможный возврат";
    const details=visits.sort((a,b)=>Number(!!b.active)-Number(!!a.active) || b.id-a.id).map(v=>{
      const who=[v.taskOnly?null:v.story, v.active?"В работе":null].filter(Boolean).join(" · ");
      const reason=v.reason ? v.reason+(v.reason.length===480?"…":"") : "Причина не указана в журнале";
      return (who?who+"\n":"")+reason;
    });
    link.help=[name+destination,label,...details].join("\n\n");
  }
  const rank={possible:0,past:1,active:2};
  return links.sort((a,b)=>rank[a.state]-rank[b.state]);
}

const svg = name=>document.createElementNS("http://www.w3.org/2000/svg",name);

export function drawReturn(link,box,zoom,marker,obstacles) {
  const {source,target,from,to,visits,state}=link;
  const start=source.getBoundingClientRect(), end=target.getBoundingClientRect();
  const column=node=>node.closest(".lane-content").getBoundingClientRect().left;
  const origin=column(source), dest=column(target);
  // Bundle potential routes into one rail per destination. Separate actual
  // routes so that their counters and the moving line remain distinguishable.
  const track=visits.length ? Object.keys(origins).indexOf(from) : 1.5;
  const x=start.left-box.left, y=start.top+start.height/2-box.top;
  const endY=end.top+end.height/2-box.top+(track-1.5)*5*zoom;
  const rail=dest-box.left+(track*2-3)*zoom;
  // Leave the left side, move up in the gutter if an intervening card or
  // queue blocks this row, then cross to the destination. Never turn down.
  const between=obstacles.filter(r=>r.width && r.left<origin-1 && r.right>dest+zoom);
  let cross=y;
  while (true) {
    const blocked=between.filter(r=>r.top<box.top+cross+zoom && r.bottom>box.top+cross-zoom);
    if (!blocked.length) break;
    cross=Math.min(...blocked.map(r=>r.top))-box.top-3*zoom;
  }
  const gutter=origin-box.left;
  const d="M "+x+" "+y+(cross<y?" H "+gutter+" V "+cross:"")+
    " H "+rail+" V "+endY+" H "+(end.left-box.left);
  const group=svg("g");
  group.classList.add("return-link");
  Object.assign(group.dataset,{from,to,state,kind:"defect",count:visits.length,help:link.help});
  group.setAttribute("role","img");
  group.setAttribute("aria-label",link.help);
  if (visits.length) group.setAttribute("tabindex","0");
  const path=svg("path"), hit=svg("path");
  path.setAttribute("d",d);
  path.setAttribute("marker-end","url(#"+marker+")");
  // Align dashes in shared left/up segments so overlapping paths keep their gaps.
  if (!visits.length) path.setAttribute("stroke-dashoffset",-(x+y)%8);
  path.dataset.state=state;
  path.classList.add("return-ink");
  hit.setAttribute("d",d);
  hit.classList.add("return-hit");
  group.append(hit);
  for (const [type,value] of [["pointerenter",true],["pointerleave",false],["focus",true],["blur",false]])
    group.addEventListener(type,()=>path.toggleAttribute("data-highlight",value));
  if (visits.length) {
    const badge=svg("g"), rect=svg("rect"), text=svg("text");
    const width=Math.max(16,8+String(visits.length).length*6);
    const center=Math.min(y,end.bottom-box.top+(link.slot*19-3)*zoom);
    badge.setAttribute("transform","translate("+(dest-box.left+4*zoom)+" "+center+") scale("+zoom+")");
    rect.setAttribute("x",-width/2);
    rect.setAttribute("y",-8);
    rect.setAttribute("width",width);
    rect.setAttribute("height",16);
    rect.setAttribute("rx",7);
    text.setAttribute("text-anchor","middle");
    text.setAttribute("dy","0.35em");
    text.textContent=visits.length;
    badge.append(rect,text);
    group.append(badge);
  }
  return {path,group};
}
