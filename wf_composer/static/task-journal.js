import {phaseNames,roleNames,qualityRouteLabel} from "./transition-plan.js";
import {preview,prose} from "./journal-text.js";

const sections={assignment:"Постановка",attempts:"Попытки",artifacts:"Артефакты",checks:"Проверки",notes:"Важные заметки",decision:"Решения",findings:"Замечания",access:"Чтения"};
const states={
  passed:["Пройдено","ok"],pending:["На проверке","wait"],running:["В работе","live"],accepted:["Принято","ok"],
  rejected:["На доработку","error"],open:["Открыто","error"],fixed:["Исправлено","wait"],
  confirmed:["Подтверждено","ok"],waived:["Снято","note"],failed:["Ошибка","error"],
  waiting:["Пауза","wait"],decided:["Решено","ok"],stopped:["Остановлено","note"],superseded:["Заменено","note"],interrupted:["Прервано","error"]
};
const fmt=n=>n.toLocaleString("ru-RU");
function el(tag,text,cls) {
  const node=document.createElement(tag);
  if(text!=null) node.textContent=text;
  if(cls) node.className=cls;
  return node;
}
function button(text,action) {
  const node=el("button",text);
  node.type="button";
  node.onclick=action;
  return node;
}
function picker(label,empty,values={}) {
  const node=el("select");
  node.setAttribute("aria-label",label);
  node.add(new Option(empty,""));
  for(const [key,name] of Object.entries(values)) node.add(new Option(name,key));
  return node;
}
const time=new Intl.DateTimeFormat("ru-RU",{day:"2-digit",month:"short",hour:"2-digit",minute:"2-digit"});
const phaseName=key=>phaseNames[key] || key || "";
const eventKinds=new Set(["phase_started","phase_completed","phase_rejected","artifact","story_access",
  "story_note","finding_changed","waiting","decision","build_route","verify_route","review_route","done","stopped","failed"]);

function renderRecord(content,item,text,complete) {
  if(item.section==="notes" || item.id==="assignment:task" || item.name?.endsWith(".md")) {
    prose(content,text);
    return;
  }
  const raw=el("pre",text);
  if(!complete || item.section==="artifacts" || item.section==="checks") {
    content.replaceChildren(raw);
    return;
  }
  let info;
  try {info=JSON.parse(text);} catch {content.replaceChildren(raw);return;}
  const lines=[info.reason || info.text || item.summary];
  if(info.reviews) for(const review of info.reviews) lines.push([
    roleNames[review.reviewer] || review.reviewer,({pass:"Принято",reject:"На доработку"})[review.verdict] || review.verdict,
    review.feedback].filter(Boolean).join(" · "));
  if(Array.isArray(info.paths) && info.paths.length) lines.push("Файлы · "+info.paths.join(", "));
  if(Array.isArray(info.tests) && info.tests.length) lines.push("Тесты · "+info.tests.join(", "));
  if(info.tree) lines.push("Версия кода · "+info.tree);
  prose(content,lines.filter(Boolean).join("\n\n"));
  const metadata=el("details",null,"trace-tools");
  metadata.append(el("summary","Данные записи"),raw);
  content.append(metadata);
  if(!lines.some(Boolean)) metadata.open=true;
}

// Task and factory Logs share one index per run. It is not part of event polling.
export function taskJournal({api,path,live,selectStory,calls,jump,label}) {
  const box=el("section",null,"task-journal");
  box.hidden=true;
  box.setAttribute("aria-label","Task Journal");
  const form=el("form",null,"task-journal-search");
  const story=picker("Story журнала","Все Story"),phase=picker("Фаза записей","Все фазы",phaseNames);
  const section=picker("Раздел журнала","Все записи",sections);
  const attempt=picker("Попытка","Все попытки");
  const query=el("input");
  query.type="search";
  query.placeholder="Поиск по журналу";
  query.setAttribute("aria-label",query.placeholder);
  const search=el("button","Найти");
  const reset=button("Сбросить",()=>{
    query.value=phase.value=section.value=attempt.value="";
    name="";
    start();
  });
  const file=button("",()=>{name="";start();});
  file.hidden=true;
  const refresh=button("Обновить",()=>start());
  const count=el("span");
  const summary=el("div",null,"task-journal-count");
  summary.append(count,file,refresh);
  const rows=el("div",null,"task-journal-records"), notice=el("div",null,"task-journal-notice");
  notice.setAttribute("role","status");
  const more=button("Загрузить ещё",()=>load(next));
  more.hidden=true;
  form.append(story,phase,section,attempt,query,search,reset);
  box.append(form,summary,rows,notice,more);
  let selected="",name="",next=null,generation=0,loaded=false,dirty=false,request;
  const attempts=new Map();
  const fetchPage=body=>api(path+"/story-journal",body);
  function updateOptions(data) {
    if(data.stories) {
      story.replaceChildren(new Option("Все Story",""),...data.stories.map(s=>
        new Option([s.id,s.title && preview(s.title,80)].filter(Boolean).join(" · "),s.id)));
      story.hidden=data.stories.length<2;
      story.value=selected;
    }
    if(data.attempts) {
      const current=attempt.value;
      attempts.clear();
      const number=new Map();
      attempt.replaceChildren(new Option("Все попытки",""));
      for (const a of data.attempts.slice().reverse()) {
        const key=JSON.stringify([a.phase,a.story_id]);
        const n=(number.get(key) || 0)+1;
        number.set(key,n);
        const title=[phaseName(a.phase),a.story_id,"Попытка "+n].filter(Boolean).join(" · ");
        attempts.set(a.attempt_id,title);
        if(!phase.value || phase.value===a.phase)
          attempt.add(new Option([title,states[a.outcome]?.[0]].filter(Boolean).join(" · "),a.attempt_id));
      }
      if([...attempt.options].some(option=>option.value===current)) attempt.value=current;
      attempt.hidden=attempt.options.length<2;
    }
  }
  function record(item) {
    const row=el("details",null,"trace-more task-entry");
    row.dataset.entry=item.id;
    row.dataset.section=item.section;
    const head=el("summary"),line=el("div",null,"trace-line");
    const status=states[item.outcome] || states[item.status];
    row.dataset.tone=item.available===false ? "note" : status?.[1] || (item.important?"ok":"note");
    const decision=item.kind==="decision";
    const route=decision && ["build_route","verify_route","review_route"].includes(item.stage);
    const routeTitle=item.actor==="human"?"Решение человека":item.actor==="judge"?"Решение судьи":"Выбор агента";
    const title=route ? routeTitle+" "+phaseName(item.phase)+" · "+qualityRouteLabel({route:item.action}) :
      item.section==="attempts" ? attempts.get(item.attempt_id) || phaseName(item.phase) :
      item.name || item.title || sections[item.section];
    line.append(el("strong",title));
    if(item.version!=null) line.append(el("span","v"+item.version,"task-version"));
    if(item.route) line.append(el("span",qualityRouteLabel(item),"task-version"));
    if(item.available===false) line.append(el("span","Нет файла","trace-badge"));
    else if(status) line.append(el("span",status[0],"trace-badge"));
    const date=new Date(item.created_at);
    if(Number.isFinite(date.valueOf())) {
      const stamp=el("time",time.format(date));
      stamp.title=date.toLocaleString("ru-RU");
      line.append(stamp);
    }
    const where=attempts.get(item.attempt_id) || [phaseName(item.phase),item.story_id].filter(Boolean).join(" · ");
    const actor=({agent:"Агент",judge:"Судья",human:"Человек",auto:"Автоматически"})[item.actor];
    const caption=[decision ? "Решение" : item.section!=="attempts" && sections[item.section],where!==title && where,
      roleNames[item.agent] || item.agent || actor,!decision && item.stage && label(item.stage)].filter(Boolean).join(" · ");
    head.append(line);
    if(caption) head.append(el("small",caption));
    if(route && item.reviewed_attempt) head.append(el("small","Связанная попытка · "+(attempts.get(item.reviewed_attempt)||item.reviewed_attempt)));
    if(route && item.proposed_route) head.append(el("small","Предложение · "+qualityRouteLabel({route:item.proposed_route})));
    if(item.summary && item.summary!==title && (item.section!=="artifacts" || item.available===false || query.value.trim()))
      head.append(el("span",preview(item.summary,235),"trace-preview"));
    row.append(head);
    // Keep an expanded record stable while another page loads or new events arrive.
    const body=el("div",null,"trace-body"), content=el("div",null,"talk-text");
    const actions=el("div",null,"trace-links");
    const statusLine=el("span");
    const readMore=button("Читать дальше",()=>read(cursor));
    let text="",cursor=0;
    const copy=button("Копировать",async()=>{
      try {await navigator.clipboard.writeText(text);copy.textContent="Скопировано";}
      catch {copy.textContent="Нет доступа";}
    });
    copy.hidden=readMore.hidden=true;
    actions.append(statusLine,readMore,copy);
    if(item.section==="artifacts" && item.name && !name)
      actions.append(button("Все версии",()=>{
        name=item.name;
        section.value="artifacts";
        attempt.value=query.value=phase.value="";
        start();
      }));
    if(item.attempt_id && attempts.has(item.attempt_id) && item.attempt_id!==attempt.value)
      actions.append(button("Записи попытки",()=>{
        section.value=query.value=name="";
        attempt.value=item.attempt_id;
        start();
      }));
    if(item.call_id && calls.has(item.call_id)) {
      const call=calls.get(item.call_id);
      actions.append(button("К вызову №"+call.index,()=>jump(call)));
    }
    body.append(content,actions);
    async function read(offset) {
      readMore.hidden=true;
      statusLine.textContent="Загрузка…";
      try {
        const data=await fetchPage({action:"read",id:item.id,story_id:selected || undefined,offset,limit:16000});
        if(!live() || !box.contains(row)) return;
        if(data.item?.available===false) {
          statusLine.textContent=data.item.summary || "Эта версия файла недоступна.";
          return;
        }
        text+=data.text;
        cursor=data.next_offset;
        renderRecord(content,item,text,cursor==null);
        const partial=cursor!=null;
        readMore.textContent="Читать дальше";
        readMore.hidden=!partial;
        statusLine.textContent=partial ? fmt(cursor)+" из "+fmt(data.total)+" зн." : text ? "" : "Пустая запись";
        copy.hidden=!text;
        copy.textContent=partial?"Копировать фрагмент":"Копировать";
      } catch(error) {
        if(!live() || !box.contains(row)) return;
        statusLine.textContent=error.message;
        readMore.hidden=false;
        readMore.textContent="Повторить";
      }
    }
    row.ontoggle=()=>{
      if(!row.open || body.parentNode) return;
      row.append(body);
      if(item.available===false) statusLine.textContent=item.summary || "Эта версия файла недоступна.";
      else read(0);
    };
    return row;
  }
  async function load(offset) {
    const revision=++generation;
    notice.textContent="Загрузка…";
    more.hidden=true;
    try {
      const data=await fetchPage({...request,offset,limit:40});
      if(revision!==generation || !live()) return;
      if(!offset) updateOptions(data);
      const seen=new Set([...rows.children].map(node=>node.dataset.entry));
      for(const item of data.items) if(!seen.has(item.id)) rows.append(record(item));
      next=data.next_offset;
      more.hidden=next==null;
      count.textContent="Записей · "+fmt(data.total);
      notice.textContent=rows.children.length ? "" : "Нет записей для этого выбора.";
    } catch(error) {
      if(revision!==generation || !live()) return;
      notice.replaceChildren(el("span",error.message),button("Повторить",()=>load(offset)));
    }
  }
  function start() {
    loaded=true;
    dirty=false;
    refresh.textContent="Обновить";
    const search=query.value.trim();
    const kind=({decision:"decision",notes:"story_note"})[section.value];
    request={action:search?"search":"list",story_id:selected || undefined,phase:phase.value || undefined,
      query:search || undefined,kind,section:kind ? "notes" : section.value || undefined,
      attempt_id:attempt.value || undefined,name:name || undefined};
    file.hidden=!name;
    file.textContent=name+" ×";
    count.textContent="";
    rows.replaceChildren();
    box.closest(".mon-live-log")?.scrollTo(0,0);
    load(0);
  }
  form.onsubmit=e=>{e.preventDefault();start();};
  phase.onchange=()=>{attempt.value="";start();};
  attempt.onchange=start;
  section.onchange=()=>{name="";start();};
  story.onchange=()=>selectStory(story.value);
  return {box,sync(storyId,incoming=[]) {
    if(selected!==storyId) {
      selected=storyId || "";
      attempt.value="";
      name="";
      loaded=false;
      generation++;
    }
    if(!box.hidden && !loaded) start();
    else if(loaded && !dirty && incoming.some(e=>eventKinds.has(e.kind))) {
      dirty=true;
      refresh.textContent="Показать обновления";
    }
  }};
}
