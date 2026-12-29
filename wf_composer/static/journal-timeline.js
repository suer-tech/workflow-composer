import {modelLabel} from "./text-format.js";
import {phaseNames} from "./transition-plan.js";
import {describe,duration,elapsed,runHistory} from "./journal-history.js";
import {prose,preview,qualityStages} from "./journal-text.js";

function el(tag,text,cls) {
  const item=document.createElement(tag);
  if(text!=null) item.textContent=text;
  if(cls) item.className=cls;
  return item;
}
function button(title,fn) {
  const item=el("button",title);
  item.type="button";item.onclick=fn;
  return item;
}
function time(value) {
  const date=new Date(value);
  const item=el("time",date.toLocaleTimeString("ru-RU"));
  item.title=date.toLocaleString("ru-RU");
  item.dateTime=value;
  return item;
}
function message(text) {
  const body=el("div",null,"talk-text");
  prose(body,text);
  return body;
}

function activity(actions) {
  const box=el("details",null,"trace-tools");
  box.append(el("summary","Действия · "+actions.length));
  box.ontoggle=()=>{
    if(!box.open || box.children.length>1) return;
    for(const action of actions) {
      const row=el("div");
      const name=el("span",[action.text,action.file].filter(Boolean).join(" · "));
      if(action.tool) name.title=action.tool;
      const note=action.exit!=null?"exit "+action.exit:action.duration!=null?action.duration+" мс":"";
      row.append(time(action.time),name,el("small",note));
      if(action.tone || action.exit) row.dataset.tone=action.tone || "error";
      box.append(row);
    }
  };
  return box;
}

export function timelineView({logs,filters,label,sessions,chooseSession,jump,decision,openTask,source,live,readFile}) {
  const history=runHistory(), groups=new Map(), rows=new Map();
  const box=el("div",null,"journal-timeline");
  const overview=el("div",null,"trace-overview"), route=el("nav",null,"trace-route");
  const stream=el("div",null,"trace-stream");
  route.setAttribute("aria-label","Переходы по журналу");
  const shortcut=el("select"), focus=el("select");
  shortcut.setAttribute("aria-label","Перейти к этапу запуска");
  focus.setAttribute("aria-label","Тип шага");
  for(const [key,name] of [["","Все шаги"],["decision","Решения"],["issues","Ошибки и возвраты"],["files","Артефакты"],["compaction","Сжатие контекста"]])
    focus.add(new Option(name,key));
  const links=el("div",null,"trace-stops");
  route.append(links,shortcut,focus);
  let current;
  focus.onchange=()=>render(current.visible,current.filtered);
  // Reading documents is opt-in. A retry stays bound to the same run and file.
  function lazyText(details,load) {
    const body=el("div",null,"trace-body");
    async function read() {
      body.textContent="Загрузка…";
      try {
        const text=await load();
        if(live()) body.replaceChildren(message(String(text)));
      } catch(error) {
        if(live()) body.replaceChildren(el("p",error.message),button("Повторить",read));
      }
    }
    details.ontoggle=()=>{
      if(!details.open || body.parentNode) return;
      details.append(body);
      read();
    };
  }
  const input=el("details",null,"trace-input");
  if(source) {
    input.append(el("summary","Исходная запись Intake"));
    lazyText(input,source);
  }
  box.append(overview,input,route,stream);
  function reveal(target) {
    if(!target) return;
    const phase=target.closest(".trace-group");
    if(phase) phase.open=true;
    const summary=target.querySelector("summary");
    summary?.focus({preventScroll:true});
    logs.scrollTop+=target.getBoundingClientRect().top-filters.getBoundingClientRect().bottom-8;
  }
  function showCall(call) {
    const target=rows.get(call.event)?.node;
    if(target && stream.contains(target) && !target.closest("[hidden]")) reveal(target);
  }
  function renderStep(row) {
    const {event,call,answer}=row;
    const prev=rows.get(event);
    const version=[row.last,row.outcome,row.answer,row.finish,row.superseded,row.cancelled];
    if(prev && version.every((v,i)=>prev.version[i]===v)) return prev.node;
    const info=describe(row,label);
    const node=el("article",null,"trace-step"+(call?" journal-call":""));
    node.dataset.tone=info.tone;
    node.dataset.kind=event.kind;
    if(call) node.dataset.stage=call.stage;
    const content=el("div",null,"trace-content");
    const head=el("div",null,"trace-line");
    head.append(el("strong",info.title));
    if(info.round) head.append(el("small","Раунд "+info.round));
    if(info.badge) head.append(el("span",info.badge,"trace-badge"));
    if(row.recovery && call.stage!=="environment_recovery") {
      const {badge,short,tone}=row.recovery;
      const check=el("span",[badge,short].filter(Boolean).join(" · "),"trace-badge");
      check.dataset.tone=tone;
      head.append(check);
    }
    if(info.duration) head.append(el("small",(answer?"Ожидание · ":"")+info.duration,"trace-duration"));
    const more=el("details",null,"trace-more");
    const summary=el("summary");
    summary.append(head);
    if(info.short) {
      if(event.kind==="artifact") head.append(el("span",info.short,"trace-file"));
      else summary.append(el("span",info.short,"trace-preview"));
    }
    const footer=el("div",null,"trace-links");
    if(call) {
      if(call.session) footer.append(button("Сессия "+sessions.get(call.session)+(call.resumed?" · продолжение":" · новая"),
        ()=>chooseSession(call.session)));
      footer.append(button("Запрос и ответ",()=>jump(call)));
      const index=el("small","№"+call.index);
      index.title="Номер вызова";
      footer.append(index);
    }
    const toolsOpen=!!prev?.node.querySelector(".trace-tools[open]");
    const expandable=!!call || info.text!==info.short || !!answer;
    if(event.kind==="artifact" && event.payload.path) {
      more.classList.add("trace-artifact");
      more.append(summary);
      lazyText(more,()=>readFile(event.payload));
      content.append(more);
    } else if(expandable) {
      summary.title="Показать подробности";
      more.append(summary);
      more.ontoggle=()=>{
        summary.title=more.open?"Свернуть подробности":"Показать подробности";
        if(!more.open || more.children.length>1) return;
        const body=el("div",null,"trace-body");
        if(info.text) body.append(message(info.text));
        if(answer) body.append(el("div","Решение принято в "+time(answer.created_at).textContent,"trace-meta"));
        if(call) {
          if(row.messages.length>1) {
            const previous=el("details",null,"trace-tools");
            previous.append(el("summary","Промежуточные сообщения · "+(row.messages.length-1)));
            for(const line of row.messages.slice(0,-1)) previous.append(message(line));
            body.append(previous);
          }
          if(row.actions.length) body.append(activity(row.actions));
          const model=modelLabel(call.model);
          const end=call.finished_at || row.finish?.created_at;
          body.append(el("div",[call.runtime==="pi"?"Pi SDK":"Codex CLI",model,end && "Конец в "+time(end).textContent,
            call.turns && "Запросов · "+call.turns].filter(Boolean).join("  ·  "),"trace-meta"));
        }
        more.append(body);
        if(toolsOpen) {
          const tools=body.querySelector(".trace-tools:last-of-type");
          if(tools) tools.open=true;
        }
      };
      content.append(more);
      more.open=!!prev?.node.querySelector(".trace-more[open]");
    } else {
      content.append(head);
      if(info.short) head.append(el("span",info.short,"trace-file"));
    }
    if(event.kind==="follow_up" && event.payload.task_id && openTask)
      footer.append(button("Открыть задачу",()=>openTask(event.payload.task_id)));
    if(footer.childElementCount) content.append(footer);
    node.append(time(event.created_at),content);
    rows.set(event,{node,version});
    return node;
  }
  function groupNode(group,number) {
    if(!groups.has(group)) {
      const node=el("details",null,"trace-group"), header=el("summary");
      const title=[phaseNames[group.phase] || group.phase || "Запуск",group.story].filter(Boolean).join(" · ");
      const result=el("span",null,"trace-phase-state");
      const body=el("div");
      header.append(el("span",String(number).padStart(2,"0")),el("strong",title),result);
      node.append(header,body);
      node.open=true;
      const link=button(title,()=>reveal(node));
      groups.set(group,{node,link,result,body});
    }
    const item=groups.get(group);
    const {finish}=group;
    const title=[phaseNames[group.phase] || group.phase || "Запуск",group.story,
      group.visit>1 && "Попытка "+group.visit].filter(Boolean).join(" · ");
    if(item.link.textContent!==title) {
      item.link.textContent=title;
      item.node.querySelector("summary strong").textContent=title;
    }
    const state=history.status;
    const last=group===history.groups.at(-1);
    const tone=finish ? (finish.kind==="phase_completed"?"ok":"error") : (last?state.tone:"note");
    const caption=finish ? (tone==="ok"?"Завершена":"На доработку") : last && !state.until ?
      (state.pending?"Ждёт решения":"В работе"):!group.started && group.rows[0]?.event.kind==="waiting"?"До начала фазы":"";
    item.node.dataset.tone=item.link.dataset.tone=tone;
    const total=elapsed((group.started || group.event).created_at,finish?.created_at);
    const wait=total && group.wait>=1000 && "ожидание "+duration(group.wait);
    item.result.textContent=[caption,total,wait].filter(Boolean).join(" · ");
    return item;
  }
  function sync(parent,nodes) {
    // Don't detach expanded rows or the focused control while new events arrive.
    nodes.forEach((node,i)=>{
      if(parent.children[i]!==node) parent.insertBefore(node,parent.children[i] || null);
    });
    while(parent.childElementCount>nodes.length) parent.lastElementChild.remove();
  }
  function render(visible,filtered) {
    const allowed=filtered?new Set(visible):null;
    current={visible,filtered};
    const lanes=[],stops=[];
    history.groups.forEach((group,i)=>{
      const items=group.rows.filter(row=>{
        if(allowed && !allowed.has(row.entry)) return false;
        if(focus.value==="decision") return qualityStages[row.event.kind] || ["waiting","decision","auto_approved","route_selected","follow_up"].includes(row.event.kind);
        if(focus.value==="issues") return qualityStages[row.event.kind] && !["review","approve"].includes(row.event.payload.route) ||
          describe(row,label).tone==="error" || row.actions?.some(a=>a.tone==="error");
        if(focus.value==="files") return row.event.kind==="artifact";
        if(focus.value==="compaction") return !!row.event.payload?.compaction;
        return true;
      });
      if(!items.length && (filtered || focus.value || !group.phase)) return;
      const lane=groupNode(group,i+1);
      const nodes=items.map(renderStep);
      if(!nodes.length) nodes.push(el("p",group.read?"Чтение обработки OCR":"Нет отдельных шагов в журнале.","trace-meta"));
      sync(lane.body,nodes);
      lanes.push(lane.node);stops.push(lane.link);
    });
    sync(stream,lanes);
    const compact=stops.length>6;
    shortcut.hidden=!compact;
    if(compact) {
      const titles=lanes.map(lane=>lane.firstElementChild.textContent);
      const signature=JSON.stringify(titles);
      if(shortcut.dataset.key!==signature) {
        shortcut.replaceChildren(new Option("Перейти к фазе…",""),...lanes.map((lane,i)=>{
          const heading=lane.firstElementChild;
          return new Option([...heading.children].map(c=>c.textContent).filter(Boolean).join(" · "),i);
        }));
        shortcut.dataset.key=signature;
      }
      shortcut.onchange=()=>{
        if(shortcut.value) reveal(lanes[Number(shortcut.value)]);
        shortcut.value="";
      };
    }
    sync(links,compact || stops.length<2 ? [] : stops);
    route.hidden=!history.active;
    const state=history.status;
    const headline=el("div");
    const note=state.text || (state.call && label(state.call.stage));
    headline.append(el("strong",state.title));
    if(note) headline.append(el("p",preview(note,225)));
    const action=state.pending && decision ? button("К решению",decision) :
      button("К последнему шагу ↓",()=>reveal(lanes.at(-1)?.lastElementChild.lastElementChild));
    action.hidden=!lanes.length;
    overview.dataset.tone=state.tone;
    overview.replaceChildren(headline,action);
    overview.hidden=filtered || !history.active;
    input.hidden=!source || filtered;
    if(!lanes.length) stream.append(el("p",filtered || focus.value?"Нет шагов для этого выбора.":"Ожидаем события запуска.","trace-meta"));
  }
  return {box,history,render,showCall,focus};
}
