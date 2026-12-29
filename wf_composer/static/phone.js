const $=s=>document.querySelector(s);
const token=location.hash.slice(1) || sessionStorage.getItem("phone");
if(location.hash) {
  sessionStorage.setItem("phone",token);
  history.replaceState(null,"","/");
}
const names={enrich:"Enrich",plan:"Plan",architect:"Architect",test_first:"Test-First",build:"Build",verify:"Verify",review:"Review",approve:"Approve",complete:"Завершение"};
const stages={revision:"Доработка артефакта",ocr_agent:"Диагностика",ocr_gate:"Проверка диагноза",route:"Выбор маршрута",route_gate:"Проверка маршрута",route_research:"Доисследование",briefing:"Брифинг",panel_engineer:"Инженер",panel_product_owner:"Владелец продукта",panel_tester:"Тестировщик",
  update_map:"Обновление карты ветвлений",verify_scope:"Охват проверок",
  incident_replay:"Воспроизведение инцидента",verify_analysis:"Анализ результатов",review_analysis:"Анализ заключений",environment_setup:"Подготовка окружения",environment_recovery:"Восстановление окружения",scope_check:"Перепроверка замечания",scope_hierarchy:"Проверка объёма Story",scope_graph:"Проверка карты ветвлений",
  synthesis:"Сводка",knowledge:"Отбор правил",research:"Исследование кода",gate:"Проверка результата",classification:"Классификация изменений",tests:"Написание тестов",decomposition:"Разбиение на Epic и Story"};
const status={running:"В работе",waiting:"Ждёт решения",failed:"Ошибка",ok:"Готово",interrupted:"Прервано",stopped:"Остановлено",done:"Завершено"};
const actions={pause:"Приостановить",retry:"Повторить",resume:"Продолжить",answer:"Ответить",accept:"Принять контекст",edit:"Сохранить правки",
  finish_brief:"Завершить с открытыми вопросами",more_questions:"Разрешить ещё один раунд"};
const stage=k=>stages[k] || names[k] || k;
const clock=time=>new Date(time).toLocaleTimeString("ru-RU",{hour:"2-digit",minute:"2-digit"});
const el=(tag,text,cls)=>{
  const item=document.createElement(tag);
  if(text!=null) item.textContent=text;
  if(cls) item.className=cls;
  return item;
};
async function api(path,body={}) {
  const response=await fetch(path,{method:"POST",headers:{"Content-Type":"application/json","Authorization":"Bearer "+token},
    body:JSON.stringify(body),cache:"no-store",signal:AbortSignal.timeout(12000)});
  if(!response.ok) throw Error(response.status===403?"Доступ закрыт. Отсканируйте новый QR-код на компьютере.":
    response.status===409?"Состояние изменилось. Обновите страницу.":"Не удалось выполнить действие.");
  return response.json();
}
for(const button of document.querySelectorAll("nav button")) button.onclick=()=>{
  for(const tab of document.querySelectorAll("nav button")) {
    tab.setAttribute("aria-pressed",String(tab===button));
    $("#"+tab.dataset.tab).hidden=tab!==button;
  }
  if($("nav").getBoundingClientRect().top<=1) $("nav").scrollIntoView();
};
let selection="",busy=false,polling=false;
function decide(s) {
  const box=$("#decision"), d=s.decision;
  const key=d?.id || [s.control,s.status,s.pending,s.revision].join("/");
  if(key===selection) return;
  selection=key;
  box.replaceChildren();
  box.hidden=!d && !(s.control && s.status==="running");
  if(box.hidden) return;
  const choices=d?.actions || ["pause"];
  if(d) {
    box.append(el("h2","Требуется решение"),el("p",d.kind==="context_edit"?"Проверьте контекст перед продолжением.":d.prompt));
    if(!choices.length) box.append(el("small","Решение доступно на компьютере."));
  } else if(s.pending) {
    box.append(el("p","Запрос принят. Ожидается контрольная точка."));
    return;
  }
  let input;
  if(choices.includes("answer") || choices.includes("edit")) {
    input=el("textarea");
    input.value=d.text || "";
    input.placeholder="Ваш ответ";
    input.setAttribute("aria-label",d.kind==="context_edit"?"Контекст":"Ответ");
    box.append(input);
  } else if(d?.text) box.append(el("pre",d.text));
  for(const action of choices) {
    const button=el("button",actions[action]);
    button.onclick=async()=>{
      if(busy) return;
      if(action==="accept" && input && input.value!==d.text) {
        $("#error").textContent="Чтобы применить изменения, нажмите «Сохранить правки».";return;
      }
      if(["edit","answer"].includes(action) && !input.value.trim()) {input.focus();return;}
      if(!confirm(actions[action]+"?")) return;
      busy=true;
      for(const b of box.querySelectorAll("button")) b.disabled=true;
      try {
        await api("/command",{action,revision:d?.revision ?? s.revision,id:d?.id,text:input?.value});
        $("#error").textContent="";
      } catch(e) {$("#error").textContent=e.message;}
      finally {
        busy=false;
        for(const b of box.querySelectorAll("button")) b.disabled=false;
        refresh();
      }
    };
    box.append(button);
  }
}
function drawLog(s) {
  const log=$("#log");
  for(const c of [...s.calls].reverse()) {
    let details=log.querySelector('[data-num="'+c.num+'"]');
    if(details && details.dataset.status===c.status) continue;
    if(!details) {
      details=el("details");
      details.dataset.num=c.num;
      log.prepend(details);
    }
    details.dataset.status=c.status;
    const head=el("summary"), title=el("strong",stage(c.stage || c.phase));
    title.append(el("small",[clock(c.started_at),names[c.phase],c.story_id,c.agent!=="executor" && c.agent].filter(Boolean).join(" · ")));
    head.append(el("small","№"+c.num),title,el("span",status[c.status],c.status));
    const reply=el("pre");
    details.replaceChildren(head,reply);
    const load=async()=>{
      if(!details.open || reply.textContent) return;
      reply.textContent="Загрузка…";
      try {
        let {text}=await api("/reply",{num:c.num});
        if(c.stage==="briefing") try {
          const list=JSON.parse(text);
          if(Array.isArray(list)) text=list.map((q,i)=>(i+1)+". "+q).join("\n\n") || "Дополнительных вопросов нет.";
        } catch {}
        reply.textContent=text;
      } catch(e) {reply.textContent=e.message;}
    };
    details.ontoggle=load;
    if(details.open) load();
  }
  while(log.childElementCount>100) log.lastChild.remove();
}
function render(s) {
  $("main").hidden=false;
  $("h1").textContent=s.title;
  $("#mode").textContent=s.control?"Управление задачей":"Только просмотр";
  $("#updated").textContent="Обновлено в "+clock(Date.now());
  const line=el("div",null,"line"), stats=el("div",null,"line");
  line.append(el("strong",names[s.phase] || s.phase),el("span",status[s.status]));
  stats.append(el("small","Успешно · "+s.finished+" из "+s.count),el("small","≥ "+s.tokens.toLocaleString("ru-RU")+" ток."));
  $("#progress").replaceChildren(line,el("p",[stage(s.stage),s.story].filter(Boolean).join(" · ")),stats);
  if(s.briefing && s.stage==="synthesis") {
    const bar=el("progress");
    bar.max=s.briefing.total;
    bar.value=s.briefing.done;
    bar.setAttribute("aria-label","Сводки текущего раунда");
    stats.before(el("small","Сводки раунда · "+bar.value+" из "+bar.max),bar);
  }
  decide(s);
  $("#phases").replaceChildren(...s.phases.map((p,i)=>{
    const current=s.phase===p, done=s.completed.includes(p);
    const row=el("div",null,"step "+(current?"current":done?"complete":""));
    row.append(el("i",done && !current?"✓":i+1),el("strong",names[p]),el("small",current?status[s.status]:done?"Готово":"В очереди"));
    return row;
  }));
  const board=$("#board");
  board.replaceChildren();
  if(!s.stories.length) board.append(el("p","Story появятся после разбиения задачи в Plan."));
  for(const phase of [...new Set(s.stories.map(item=>item.phase))]) {
    board.append(el("h2",names[phase] || "Без назначенной фазы"));
    const seen=new Set();
    for(const story of s.stories.filter(item=>item.phase===phase)) {
      const epic=s.epics.find(e=>e.stories.includes(story.id));
      for(const item of [epic,story]) {
        if(!item || seen.has(item)) continue;
        seen.add(item);
        const card=el("article",null,item===epic?"epic":"");
        card.append(el("strong",item.id),el("div",item.title));
        board.append(card);
      }
    }
  }
  drawLog(s);
}
async function refresh() {
  if(polling || busy || document.hidden) return;
  polling=true;
  const connection=$("#connection");
  try {
    const s=await api("/view");
    if(!busy) render(s);
    $("#offline").hidden=true;
    connection.dataset.live="true";
    connection.textContent="● На связи";
  } catch(e) {
    $("main").hidden=true;
    $("#offline").hidden=false;
    $("#offline").textContent=e.message.includes("QR")?e.message:"Нет связи. Проверьте Wi-Fi и доступ на компьютере.";
    connection.dataset.live="false";
    connection.textContent="Нет связи";
  } finally {polling=false;}
}
refresh();
setInterval(refresh,4500);
document.addEventListener("visibilitychange",refresh);
