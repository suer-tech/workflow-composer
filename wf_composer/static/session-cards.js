import {phaseNames,roleNames} from "./transition-plan.js";
import {modelLabel} from "./text-format.js";
import {compactionInfo} from "./journal-text.js";

function el(tag,text,cls) {
  const node=document.createElement(tag);
  if(text!=null) node.textContent=text;
  if(cls) node.className=cls;
  return node;
}

// Keep unbound calls separate. A running provider may only report a session on completion.
export function sessionCards({sessions,label,jump}) {
  const box=el("section",null,"session-cards");
  const states={running:["В работе","live"],failed:["Ошибка","error"],interrupted:["Прерван","wait"],ok:["Завершён","ok"]};
  box.setAttribute("aria-label","Сессии агентов");
  let signature;
  function render(entries) {
    const groups=new Map();
    for (const {event,call} of entries) {
      if(event.kind!=="call_started" || !call) continue;
      const key=call.session || call;
      if(!groups.has(key)) groups.set(key,[]);
      groups.get(key).push(call);
    }
    const next=JSON.stringify([...groups.values()].map(group=>group.map(c=>[c.index,c.session,c.status,c.turns,c.compactions?.length])));
    if(signature===next) return;
    signature=next;
    const expanded=new Map([...box.children].map(node=>[node.dataset.key,node.open]));
    const rows=[];
    for (const group of groups.values()) {
      const first=group[0],last=group.at(-1), active=group.some(c=>c.status==="running");
      const row=el("details",null,"trace-group"),head=el("summary");
      row.dataset.key=String(first.index);
      row.open=expanded.get(row.dataset.key) ?? (active || groups.size===1);
      const title=first.session?"Сессия "+sessions.get(first.session):"Вызов №"+first.index;
      const tags=new Set(group.map(c=>[phaseNames[c.phase] || c.phase,c.event.story_id,roleNames[c.agent] || c.agent].filter(Boolean).join(" · ")));
      const [state,tone]=states[active?"running":last.status] || ["","note"];
      const total=group.reduce((sum,c)=>sum+(c.input_tokens || 0)+(c.output_tokens || 0),0);
      const known=group.every(c=>c.input_tokens!=null && c.output_tokens!=null);
      row.dataset.tone=tone;
      const stats=[state,"Вызовов · "+group.length,total>0 && (known?"":"≥ ")+total.toLocaleString("ru-RU")+" ток."];
      head.append(el("span",title),el("strong",[...tags].join(" → ")),el("span",stats.filter(Boolean).join(" · "),"trace-phase-state"));
      const body=el("div");
      for (const call of group) {
        const node=el("div",null,"session-call");
        const action=el("button","№"+call.index+" · "+label(call.stage));
        action.type="button";
        action.title="Открыть запрос и ответ";
        action.onclick=()=>jump(call);
        const time=new Date(call.event.created_at).toLocaleTimeString("ru-RU");
        const note=[time,call.runtime==="pi"?"Pi SDK":"Codex CLI",modelLabel(call.model),
          call.resumed?"Продолжение":"Новая сессия",states[call.status]?.[0]].filter(Boolean).join(" · ");
        node.append(action,el("span",note));
        for(const data of call.compactions || []) {
          const info=compactionInfo(data);
          const item=el("small",[info.title,info.badge,info.short].filter(Boolean).join(" · "));
          item.title=info.text;
          node.append(item);
        }
        body.append(node);
      }
      row.append(head,body);
      rows.push(row);
    }
    if (!rows.length) rows.push(el("p","Нет вызовов для этого выбора.","trace-meta"));
    box.replaceChildren(...rows);
  }
  return {box,render};
}
