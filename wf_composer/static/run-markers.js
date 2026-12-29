import {qualityRouteLabel,environmentTitle} from "./transition-plan.js";

// Use the runtime queue for the next step. A previous completion may already
// have been invalidated by a correction or a selective return from Approve.
const states = {
  running:"В работе", waiting:"Ожидает решения", paused:"На паузе",
  queued:"В очереди", rework:"На доработке", done:"Завершено", stopped:"Остановлено",
};

export function preparingEnvironment(stage,decision) {
  return stage==="environment_setup" || decision==="check_scope";
}

// Setup precedes the first enabled component. Keep its actual name in the tooltip
// without turning it into another step or recording the upcoming step as passed.
export function preparationBar(lane) {
  const bar=lane?.querySelector(".workflow-steps > [data-step]:not([data-active=false]):not([hidden])");
  if(bar && !bar.hasAttribute("data-preparing")) {
    bar.dataset.preparing="";
    bar.dataset.detail=[environmentTitle,bar.dataset.detail].filter(Boolean).join(" · ");
    bar.setAttribute("aria-description",environmentTitle);
  }
  return bar;
}

export function activeStep(phase, progress, decision) {
  const {stage,reviewer,check,output}=progress;
  const kind=decision?.kind || "";
  if (preparingEnvironment(stage,kind)) return null;
  if (kind==="hierarchy") return "decomposition_approval";
  if (["route","route_gate","route_research"].includes(stage) || kind==="factory_route") return "route";
  if (kind==="manual_hierarchy" || stage==="decomposition") return "decomposition_mode";
  if (kind==="brief_answer" || kind==="brief_round") return "briefing";
  if (kind==="context_edit") return "enrichment";
  if (kind==="approve" || kind==="gate") return "human";
  if (kind.startsWith("metric_")) return "threshold:"+kind.slice(7);
  if (kind==="manual_review" || kind==="offer_review") return "verdict";
  if (stage==="scope_hierarchy" || stage==="scope_graph") return stage;
  if ((stage==="gate" || stage==="ocr_gate") && reviewer) return "reviewer:"+reviewer;
  if (phase==="verify") {
    if (stage==="incident_replay") return stage;
    if (output || stage==="revision" || stage==="verify_analysis") return "verify_analysis";
    if (check) return "check:"+check;
    if (stage==="update_map" || stage==="verify_scope") return stage;
    if (kind.startsWith("register_")) return "check:"+kind.slice(9);
    if (stage==="tests") return "post_code";
  }
  if (phase==="review") {
    if (stage==="revision" && reviewer) return "role:"+reviewer;
    if (output || stage==="revision" || stage==="review_analysis") return "verdict";
    if (reviewer) return reviewer==="adversarial" ? reviewer : "role:"+reviewer;
  }
  if (phase==="enrich") {
    if (stage==="cause_analysis" || stage==="independent") return "cause_analysis";
    if (stage==="ocr_agent" || kind==="ocr_decision") return "ocr_agent";
    if (stage==="knowledge") return "use_kb";
    if (stage==="research") return "code_research";
    if (stage==="briefing" || stage?.startsWith("panel_") || stage==="synthesis") return "briefing";
    if (output || stage==="revision") return "enrichment";
  }
  if (phase==="architect" && stage) return "design";
  if (phase==="plan") return "engine";
  if (phase==="build") return stage==="classification" ? "classification" : "implementation";
  if (phase==="test_first" && stage) return stage==="cfg" ? "cfg" : "tests";
  return null;
}

function badge(type,item,status,detail,epicId,active,caption) {
  const tag=document.createElement("span");
  tag.className="run-marker";
  tag.tabIndex=0;
  tag.dataset.kind=type;
  tag.dataset.id=item.id;
  tag.dataset.status=status;
  if(active && (status==="running" || status==="rework")) tag.dataset.executing="";
  if(epicId) tag.dataset.epicId=epicId;
  const state=caption ?? (status==="rework" && !active ? "В очереди на доработку" : states[status]);
  const label=type==="task" ? "Задача" : type==="epic" ? "Epic" : "Story";
  tag.textContent=type==="task" ? label : item.id;
  const name=type==="task" ? label : label+" · "+item.id;
  tag.setAttribute("aria-label",[name,item.title,state].filter(Boolean).join(" · "));
  tag.dataset.help=[name+" · "+state,item.title,item.description,detail].filter(Boolean).join("\n");
  return tag;
}

function markerPair(entry, parent, taskOnly, caption) {
  const {story,status,active}=entry;
  const pair=document.createElement("span");
  pair.className="marker-pair";
  if(parent) {
    const {epic,detail}=parent;
    const label=badge("epic",epic,status,detail,epic.id,active);
    label.dataset.forStory=story.id;
    pair.append(label);
  }
  pair.append(badge(taskOnly ? "task" : "story",story,status,
    parent && "Epic · "+parent.epic.id+" · "+parent.epic.title,parent?.epic.id,active,caption));
  return pair;
}

function waitingQueue(entries, parents, key, expanded, resize) {
  const panel=document.createElement("span");
  panel.className="story-queue";
  const toggle=document.createElement("button");
  toggle.type="button";
  toggle.className="queue-toggle";
  toggle.dataset.queue=key;
  toggle.textContent="В очереди";
  const total=document.createElement("span");
  total.textContent=String(entries.length);
  toggle.append(total);
  const groups=document.createElement("span");
  groups.className="queue-groups";
  panel.append(toggle,groups);
  const counts=new Map();
  entries.forEach((entry,index)=>{
    const parent=parents.get(entry);
    const caption="В очереди · "+(index+1)+" из "+entries.length;
    groups.append(markerPair(entry,parent,false,caption));
    if(parent) counts.set(parent,(counts.get(parent) ?? 0)+1);
  });
  for (const [{epic,detail},count] of counts) {
    const summary=document.createElement("span");
    summary.className="queue-summary";
    const label=badge("epic",epic,"queued",detail+"\nВ этой очереди · "+count,epic.id,false);
    const total=document.createElement("span");
    total.className="queue-count";
    total.textContent=String(count);
    total.setAttribute("aria-label",count+" Story");
    summary.append(label,total);
    panel.append(summary);
  }
  function show(open) {
    panel.dataset.expanded=String(open);
    toggle.setAttribute("aria-expanded",String(open));
    toggle.setAttribute("aria-label",(open ? "Свернуть" : "Развернуть")+" очередь из "+entries.length+" Story");
  }
  show(expanded.get(key) ?? entries.length<=16);
  toggle.addEventListener("click",event=>{
    event.stopPropagation();
    const open=panel.dataset.expanded!=="true";
    expanded.set(key,open);
    show(open);
    resize();
  });
  return panel;
}

const conditionalSteps=new Set(["classification","update_map","verify_scope","decomposition_mode",
  "decomposition_approval","human","adversarial","incident_replay","ocr_agent","use_kb","code_research","cause_analysis"]);

function markPassed(bars,phase,passed,activeKey,observed,failedChecks) {
  const cursor=bars.findIndex(bar=>bar.dataset.step===activeKey);
  for(const [index,bar] of bars.entries()) {
    const key=bar.dataset.step;
    if(activeKey==="ocr_gate") {
      // The diagnostic judge shares the final judge's row, before research.
      if(!["ocr_agent","use_glossary","use_kb"].includes(key)) continue;
    } else if(!passed && index>=cursor) continue;
    if(bar.dataset.runState) continue;
    if(phase==="verify" && key.startsWith("check:") && failedChecks?.includes(key.slice(6))) continue;
    if(["gate","language","trigger"].includes(key)) continue;
    if(conditionalSteps.has(key) && !observed.has(phase+"/"+key)) continue;
    bar.dataset.progress="passed";
    bar.setAttribute("aria-description","Этап пройден");
  }
}

export function drawRunMarkers(route,run,events,expanded=new Map(),resize=()=>{}) {
  const info=run.map_progress ?? {};
  const lanes=new Map([...route.querySelectorAll("[data-lane]")].map(lane=>[lane.dataset.lane,lane]));
  const resolve=phase=>phase==="complete" ? "commit" : phase;
  const current=resolve(run.phase);
  const completed=new Map();
  let common;
  let previousStep;
  const lastSteps=new Map();
  const observed=new Set();
  const decisions=new Map();
  for (const event of events) {
    if(["build","verify","review"].includes(event.phase) && (run.story_id==null || (event.story_id ?? event.payload?.story_id)===run.story_id)) {
      if(event.kind==="phase_started") decisions.delete(event.phase);
      if(event.kind===event.phase+"_route") decisions.set(event.phase,event);
    }
    if(event.kind==="transition" || event.kind==="phase_started") previousStep=null;
    if(event.kind==="call_started") previousStep=activeStep(event.phase,{
      stage:event.call?.stage,reviewer:event.payload?.reviewer ?? event.call?.agent,
    });
    if(event.kind==="phase_output" && ["enrich","verify","review"].includes(event.phase))
      previousStep=activeStep(event.phase,{output:true});
    if(event.kind==="waiting") previousStep=activeStep(event.phase,{},event.payload) || previousStep;
    if (previousStep && (event.kind==="waiting" || event.kind==="call_started") &&
        (event.story_id==null || run.story_id==null || event.story_id===run.story_id))
      observed.add(event.phase+"/"+previousStep);
    if(event.kind!=="phase_completed" || !lanes.has(resolve(event.phase))) continue;
    lastSteps.set(event.story_id ?? null,previousStep);
    if(event.story_id!=null) completed.set(event.story_id,event.phase);
    else {
      common=resolve(event.phase);
      if(common==="approve" || common==="commit") completed.clear();
    }
  }
  const taskOnly=info.hierarchical===false || !run.stories?.length ||
    (lanes.has("review") && !lanes.has("build") && (current==="review" || (!lanes.has(current) && common==="review")));
  const [title,...description]=(info.task_text || "").split("\n");
  const items=taskOnly ? [{id:run.task_id,title,description:description.join("\n").trim()}] : run.stories;
  const locations=new Map();
  const grouped=new Map();
  const pending=new Set(info.pending);
  const stepKey=activeStep(current,info,run.decision);
  // Enrich normally selects project rules inside research or the OCR summary.
  // A standalone knowledge call is only used when those stages are absent.
  const excluded=run.config?.phases?.enrich?.input_exclusions?.executor ?? [];
  const embeddedRules=!observed.has("enrich/use_kb") && !excluded.includes("rules") &&
    (info.has_rules!==false || info.knowledge_reads>0) &&
    (observed.has("enrich/code_research") || observed.has("enrich/ocr_agent"));
  const diagnosis=observed.has("enrich/ocr_agent");
  const rulesInDiagnosis=diagnosis && (info.knowledge_reads>0 ||
    run.artifacts?.some(a=>a.name==="diagnosis.md"));
  if(embeddedRules && (rulesInDiagnosis || events.some(e=>e.phase==="enrich" && e.kind==="phase_output")))
    observed.add("enrich/use_kb");
  const preparing=preparingEnvironment(info.stage,run.decision?.kind);
  const activeStatus=run.decision?.kind==="manual_pause" ? "paused" : run.status;
  const steps=new Map();
  for(const [phase,lane] of lanes) {
    const bars=[...lane.querySelectorAll(".workflow-steps > [data-step]:not([data-active=false])")];
    const decision=decisions.get(phase);
    if (decision) {
      const step=bars.find(bar=>bar.dataset.step===(phase==="build"?"reviewer:judge":activeStep(phase,{output:true})));
      const {reason,story_id}=decision.payload;
      const title=decision.payload.actor==="human"?"Решение человека":phase==="build"?"Судья Build":"Выбор агента";
      if (step) step.dataset.detail=[title,decision.story_id ?? story_id,qualityRouteLabel(decision.payload),reason].filter(Boolean).join(" · ");
    }
    steps.set(phase,bars);
    const passed=lane.querySelector("h4")?.matches("[data-progress=passed],[data-story-passed]") ||
      (phase==="commit" && run.status==="done" && run.delivery?.commit);
    const activeKey=lane.hasAttribute("data-editing") && stepKey?.startsWith("threshold:") ? "thresholds" : stepKey;
    if(phase==="enrich" && embeddedRules) {
      const rules=bars.find(bar=>bar.dataset.step==="use_kb");
      if(rules) rules.dataset.detail=[
        diagnosis ? "Правила доступны с диагностики. Отдельный вызов для отбора не требуется." :
          "Отбор правил в ходе исследования кода",
        info.knowledge_reads>0 && "Прочитано по запросу · "+info.knowledge_reads,
      ].filter(Boolean).join(" · ");
    }
    const cursor=info.stage==="ocr_gate" && phase===current ? "ocr_gate" : activeKey;
    markPassed(bars,phase,passed,phase===current ? cursor : null,observed,
      phase===current ? info.failed_checks : null);
  }

  for(const story of items) {
    const id=story.id;
    const active=lanes.has(current) && (taskOnly || (run.story_id!=null ? run.story_id===id : !pending.size || pending.has(id)));
    const next=Object.hasOwn(info.upcoming ?? {},id) ? info.upcoming[id] : null;
    const last=completed.get(id) || common;
    const phase=active ? current : next || last;
    const lane=lanes.get(phase);
    if(!lane) continue;
    const returned=active ? info.return_from : next && Object.hasOwn(info.returns ?? {},id) && info.returns[id];
    let status=active ? activeStatus : next ? "queued" : "done";
    if(returned && (status==="running" || status==="queued")) status="rework";
    const bars=steps.get(phase);
    let target=active ? stepKey : next ? null : lastSteps.get(completed.has(id) ? id : null);
    if(lane.hasAttribute("data-editing") && target?.startsWith("threshold:")) target="thresholds";
    const bar=(active && preparing ? preparationBar(lane) : bars.find(b=>b.dataset.step===target) ||
      (status==="done" ? bars.at(-1) : bars[0])) || lane.querySelector("h4");
    if(!grouped.has(bar)) grouped.set(bar,[]);
    const placement={story,status,active,rank:active ? 0 : next ? 1 : 2};
    grouped.get(bar).push(placement);
    locations.set(id,placement);
  }

  // Each displayed Story carries its own Epic, even when siblings share a step.
  const parents=new Map();
  if(!taskOnly) for(const epic of info.epics ?? []) {
    const members=epic.story_ids.map(id=>locations.get(id)).filter(Boolean);
    const done=members.filter(m=>m.status==="done").length;
    const detail="Завершено Story · "+done+" из "+epic.story_ids.length;
    const parent={epic,detail};
    for(const member of members) parents.set(member,parent);
  }

  for(const entries of grouped.values()) entries.sort((a,b)=>a.rank-b.rank);
  const ordered=[...grouped].sort((a,b)=>a[1][0].rank-b[1][0].rank);
  for(const [bar,entries] of ordered) {
    const lane=bar.closest("[data-lane]");
    const row=document.createElement("div");
    row.className="phase-markers";
    row.dataset.forStep=bar.dataset.step || "phase";
    const waiting=entries.filter(entry=>entry.status==="queued" && !entry.active);
    const compact=waiting.length>=4;
    for(const entry of entries) {
      if(compact && entry.status==="queued" && !entry.active) continue;
      const caption=entry.active && preparing ? states[entry.status]+" · "+environmentTitle : undefined;
      row.append(markerPair(entry,parents.get(entry),taskOnly,caption));
    }
    if(compact) {
      const key=JSON.stringify([run.run_id,lane.dataset.lane,row.dataset.forStep]);
      row.append(waitingQueue(waiting,parents,key,expanded,resize));
    }
    bar.dataset.runState=entries[0].active ? activeStatus : entries[0].status;
    if (entries[0].active && activeStatus==="running") {
      delete bar.dataset.progress;
      bar.setAttribute("aria-description",preparing ? environmentTitle : "Выполняется");
    }
    let markers=lane.querySelector(".lane-markers");
    if(!markers) {
      markers=document.createElement("div");
      markers.className="lane-markers";
      lane.querySelector(".lane-content").append(markers);
    }
    markers.append(row);
  }
}
