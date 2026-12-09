import {mountGraph} from './graph.js';
const PHASE = {enrich:"Enrich", architect:"Architect", plan:"Plan", test_first:"Test-First", build:"Build", verify:"Verify", review:"Review", approve:"Approve"};
const STATES = {running:"В работе", waiting:"Ожидает решения", done:"Завершён", failed:"Ошибка"};
const COLUMNS = ["Backlog", "Briefing/Design", "Ready", "In Progress", "Testing/Review", "Human Action Needed", "Done"];
const COLUMN_NAMES = ["Бэклог", "Бриф и дизайн", "Готово к работе", "В работе", "Проверка", "Нужно решение", "Завершено"];
const enc = encodeURIComponent;
const idOf = (item) => item?.task_id ?? item?.id ?? item;
const rowsOf = (data, key) => Array.isArray(data) ? data : data?.[key] ?? [];
function node(tag, value, cls) {
  const item = document.createElement(tag);
  if (value !== undefined) item.textContent = String(value ?? "");
  if (cls) item.className = cls;
  return item;
}
function group(cls, ...children) {
  const box = node("div", undefined, cls);
  box.append(...children);
  return box;
}
function button(label, fn) {
  const b = node("button", label, "mon-button");
  b.type = "button";
  b.addEventListener("click", fn);
  return b;
}
function field(name, control) {
  const label = node("label", undefined, "mon-field");
  control.setAttribute("aria-label",name);
  label.append(node("span", name), control);
  return label;
}
function select(options) {
  const sel = node("select");
  for (const [value, name] of options) {
    const opt = node("option", name);
    opt.value = value;
    sel.append(opt);
  }
  return sel;
}
function message(txt) {return node("p", txt, "mon-muted");}
function details(label, text) {
  const box = node("details");
  box.append(node("summary", label), node("pre", pretty(text)));
  return box;
}
function pretty(value) {return typeof value === "string" ? value : JSON.stringify(value, null, 2);}
function summary(title, children) {
  const s = node("section", undefined, "mon-panel");
  s.append(node("h3", title), ...children);
  return s;
}
function status() {
  const box = node("div", undefined, "mon-status");
  box.setAttribute("role", "status");
  return box;
}
function problem(box, err, retry) {
  box.replaceChildren(node("span", err.message || String(err)));
  if (retry) box.append(" ", button("Повторить", retry));
}
const localTime = value => value && Number.isFinite(Date.parse(value)) ? new Date(value).toLocaleString("ru-RU") : value || "";
function monitor(root, ctx, live) {
  const runId = ctx.run?.run_id ?? ctx.run?.id ?? ctx.run ?? ctx.task?.run_id;
  if (!runId) {root.append(message("Выберите задачу с запуском. После старта здесь появятся состояние фаз и события.")); return;}
  const path = "/runs/" + enc(runId);
  const title = node("h2", "Монитор запуска"), banner = status(), facts = group("mon-meta");
  const trace = node("ol", undefined, "mon-trace"), eventList = node("ol", undefined, "mon-list");
  const graphHost = group("mon-graph"); let graph;
  const decisions = group("mon-decisions"), feed = node("ol", undefined, "mon-feed");
  const storyFilter = select([["","Все стори"]]), browserError = status();
  const filterKey = "wf-browser-story:" + runId;
  const rememberedStory = sessionStorage.getItem(filterKey);
  if (rememberedStory) {storyFilter.add(new Option(rememberedStory,rememberedStory));storyFilter.value=rememberedStory;}
  const artifactLinks=group("mon-controls"), artifactView=group("mon-output");
  let artifactKey, artifactRequest=0;
  const showArtifact=async a=>{
    const seq=++artifactRequest;artifactView.replaceChildren(message("Загрузка…"));
    try{
      const data=await ctx.api(path+"/artifact?path="+enc(a.path));
      if(live() && seq===artifactRequest) artifactView.replaceChildren(node("h4",a.name),node("pre",data.content));
    }catch(e){if(live() && seq===artifactRequest)problem(artifactView,e,()=>showArtifact(a));}
  };
  const report = group("mon-report"), reportError = status();
  const readReport = async () => {
    reportError.textContent = "Загрузка…";
    try {
      const result = await ctx.api(path + "/report");
      report.replaceChildren(node("pre", result.content ?? result.text ?? result.report ?? result));
      reportError.textContent = "";
    } catch (e) {problem(reportError,e,readReport);}
  };
  const reportBtn = button("Открыть отчёт", readReport);
  root.append(title, facts, banner, decisions, graphHost, summary("Фактические переходы", [trace]), summary("Журнал исполнения", [eventList]),
    summary("Действия браузера", [field("Стори",storyFilter), browserError,feed]),summary("Артефакты запуска",[artifactLinks,artifactView]),summary("Итоговый отчёт", [reportBtn,reportError,report]));
  const events = new Map(), frames = new Map(), runningFrames = new Set();
  let lastGraphRevision, graphEventCount, decisionKey, historyKey, feedKey, busy = false;
  function showFeed() {
    feed.replaceChildren();
    for (const a of frames.values()) {
      if (storyFilter.value && a.story_id !== storyFilter.value) continue;
      const li = node("li");
      li.append(node("strong", a.action?.op ?? a.operation ?? a.action ?? a.kind), node("span", [a.story_id,localTime(a.created_at)].filter(Boolean).join(" · "),"mon-muted"),
        node("p",[a.status, a.error ?? pretty(a.outcome ?? a.result)].filter(Boolean).join(" · ")));
      const frame = a.frame_url ?? a.screenshot_url;
      if (frame && frame.startsWith("/api/") && !frame.includes("\\")) {
        const img = node("img"); img.loading = "lazy"; img.alt = "Снимок после действия";
        img.onerror = () => img.replaceWith(message("Кадр отсутствует")); img.src = frame; li.append(img);
      } else li.append(message(a.status==="running" ? "Действие выполняется…" : "Кадр отсутствует"));
      feed.append(li);
    }
    if (!feed.children.length) feed.append(node("li","Действий пока нет.","mon-muted"));
  }
  storyFilter.onchange = () => {sessionStorage.setItem(filterKey,storyFilter.value);showFeed();};
  function showHistory() {
    trace.replaceChildren(); eventList.replaceChildren();
    let previous;
    for (const e of events.values()) {
      if (e.phase && (previous?.phase !== e.phase || previous?.story_id !== e.story_id || /phase_started|phase.enter/.test(e.kind))) {
        trace.append(node("li",[PHASE[e.phase] ?? e.phase, e.story_id].filter(Boolean).join(" · "))); previous = e;
      }
      const li = node("li"); li.append(details([localTime(e.created_at),e.kind,PHASE[e.phase] ?? e.phase,e.story_id].filter(Boolean).join(" · "),e.payload)); eventList.append(li);
    }
    if (!trace.children.length) trace.append(node("li","Переходов пока нет.","mon-muted"));
    if (!eventList.children.length) eventList.append(node("li","Журнал пуст.","mon-muted"));
  }
  async function poll() {
    if (busy || !live()) return;
    busy = true;
    try {
      const state = await ctx.api(path);
      if (!live()) return;
      facts.replaceChildren(...[["Запуск",runId],["Состояние",STATES[state.status] || state.status],["Фаза", PHASE[state.phase] ?? state.phase],["Стори",state.story_id]].filter(([,v])=>v).map(([k,v])=>group("mon-fact",node("small",k),node("strong",v))));
      const artifacts=state.artifacts ?? [], signature=JSON.stringify(artifacts);
      if (signature!==artifactKey) {
        artifactKey=signature;
        artifactLinks.replaceChildren(...artifacts.map(a=>button([a.story_id,a.name].filter(Boolean).join(" · "),()=>showArtifact(a))));
        if(!artifacts.length) artifactLinks.append(message("Артефактов пока нет."));
      }
      const d = state.decision;
      const key = d && JSON.stringify([d.decision_id,d.revision]);
      if (key !== decisionKey) {
        decisionKey = key; decisions.replaceChildren();
        if (d) decisions.append(decisionForm(ctx,path,d,poll,state.phase));
      }
      banner.textContent = state.error ? pretty(state.error) : "";
      const pendingCursors = Array.from(runningFrames);
      const [history, actions, ...updates] = await Promise.allSettled([
        ctx.api(path + "/events?after=" + (historyKey || 0)),
        ctx.api(path + "/browser?after=" + (feedKey || 0)),
        ...pendingCursors.map(cursor => ctx.api(path + "/browser?after=" + (cursor - 1) + "&limit=1"))
      ]);
      if (!live()) return;
      if (history.status === "fulfilled") {
        for (const e of rowsOf(history.value,"events")) {events.set(e.id,e); historyKey=e.id;}
        if (!eventList.children.length || rowsOf(history.value,"events").length) showHistory();
      } else problem(banner,history.reason);
      const config = state.config ?? state.snapshot?.config;
      if (!graph && config?.phases) graph = mountGraph(graphHost,{...ctx,config,run:state});
      if (graph && (state.revision !== lastGraphRevision || events.size !== graphEventCount)) {
        graph.updateRun(state,Array.from(events.values()));lastGraphRevision=state.revision;graphEventCount=events.size;
      }
      if (actions.status === "fulfilled") {
        const items = rowsOf(actions.value,"actions");
        if (items.length) feedKey = items[items.length - 1].cursor;
        updates.forEach((result, index) => {
          if (result.status !== "fulfilled") return;
          const [row] = rowsOf(result.value,"actions");
          if (row?.cursor === pendingCursors[index]) items.push(row);
        });
        for (const a of items) {
          const key = a.cursor ?? a.id; frames.set(key,a);
          if (a.status === "running") runningFrames.add(key); else runningFrames.delete(key);
          if (a.story_id && !Array.from(storyFilter.options).some(o=>o.value===a.story_id)) storyFilter.add(new Option(a.story_id,a.story_id));
        }
        if (!feed.children.length || items.length) showFeed();
        browserError.textContent = "";
      } else problem(browserError,actions.reason);
    } catch(e) {if (live()) problem(banner,e,poll);}
    finally {busy=false;}
  }
  poll(); const timer = setInterval(poll,2300); return () => {clearInterval(timer);graph?.destroy?.();};
}

const ACTIONS = {stop:"Остановить запуск",register:"Зарегистрировать команду",pass:"Пропустить дальше",edit:"Редактировать",edit_accept:"Принять исправленную версию",edit_review:"Проверить исправленную версию",accept:"Принять", approve:"Согласовать", reject:"Вернуть на доработку", retry:"Повторить", resume:"Продолжить", answer:"Ответить", submit:"Отправить", rework:"Вернуть на доработку", extend:"Разрешить ещё попытки", architect:"Вернуть в Architect", review:"Отправить на проверку", skip:"Пропустить", continue:"Продолжить"};
function decisionForm(ctx,path,d,refresh,phase) {
  const info = d.details ?? {};
  const prompts = {
    hierarchy:"Примите предложенные стори или отредактируйте их состав.",
    gate:"Принять результат фазы "+(PHASE[phase] ?? phase)+"?",
    attempt_limit:"Попытки проверки исчерпаны. Как поступить с последней версией?",
    correction_limit:"Достигнут лимит исправлений. Выберите дальнейшее действие.",
    context_edit:"Проверьте контекст задачи. Можно добавить файлы проекта, ссылки и заметки.",
    offer_review:"Запустить настроенную проверку?",
    approve:"Принять общий результат всех стори?"
  };
  let prompt=prompts[d.kind] ?? d.prompt;
  if(d.kind?.startsWith("register_")) prompt="Зарегистрировать предложенную команду проверки проекта?";
  if(d.kind?.startsWith("metric_")) prompt=`Показатель ${info.metric} равен ${info.value} и превышает порог ${info.threshold}.`;
  const box=summary("Требуется решение",[node("p",prompt)]);
  if (d.kind === "approve" && info.recommendations?.length) {
    box.append(node("strong","Рекомендации судей"));
    for (const {reviewer,model,verdict,feedback} of info.recommendations) {
      box.append(node("p",[reviewer,model,verdict === "pass" ? "Pass" : "Reject",feedback].filter(Boolean).join(" · ")));
    }
  }
  if(info.feedback) box.append(node("strong","Замечания проверки"),node("p",info.feedback));
  const reviewText=info.result?.text ?? info.text;
  if(reviewText) box.append(details("Текст на согласование",reviewText));
  if (Object.keys(info).length) box.append(details("Данные для решения",info));
  const actions = (d.actions ?? []).map(a => typeof a === "string" ? [a,ACTIONS[a] || a] : [a.action ?? a.id,a.label ?? a.action]);
  const choice = select(actions), inputs = group("mon-inputs"), feedback = status();
  const form = node("form");
  form.append(field("Действие",choice),inputs);
  function render() {
    inputs.replaceChildren(); const action = choice.value;
    const input = (key,label,type="textarea",initial="") => {
      const el = node(type === "textarea" ? type : "input");
      if (type !== "textarea") el.type=type;
      if (type==="number") el.min="1";
      el.name=key; el.value=initial; el.required=true; inputs.append(field(label,el));
    };
    if (/answer|respond/.test(action)) input("answer","Ответ");
    else if (/extend|attempt/.test(action)) input("attempts","Дополнительные попытки","number",info.default_attempts ?? info.limit ?? 1);
    else if (/edit/.test(action)) input("text","Исправленный текст","textarea",info.text ?? "");
    else if (/rework|return|reject/.test(action)) {
      const phases = info.phases ?? info.allowed_phases;
      if (Array.isArray(phases) && phases.length) {const s=select(phases.map(p=>[p,PHASE[p]??p]));s.name="phase";inputs.append(field("Фаза доработки",s));}
      if (action==="rework" && info.stories?.length) {
        const choices=node("fieldset");choices.append(node("legend","Стори на доработку"));
        for(const story of info.stories){
          const check=node("input");check.type="checkbox";check.name="story_ids";check.value=story;check.checked=true;
          const destination=select([["","Как у задачи"],...phases.map(p=>[p,PHASE[p]??p])]);
          destination.dataset.storyPhase=story;
          check.onchange=()=>{destination.disabled=!check.checked;};
          choices.append(group("mon-controls",field(story,check),field("Вернуть "+story+" в фазу",destination)));
        }
        inputs.append(choices);
      }
      const note=node("textarea");note.name="feedback";inputs.append(field("Замечания",note));
    }
  }
  choice.onchange=render; render();
  const send=node("button","Подтвердить решение","mon-primary"); send.type="submit";form.append(send,feedback);
  form.onsubmit=async ev=>{
    ev.preventDefault(); send.disabled=true; const args={};
    const formData=new FormData(form);
    for (const [key,val] of formData) if (val !== "" && key!=="story_ids") args[key]=key==="attempts"?Number(val):val;
    if (choice.value==="rework" && info.stories?.length) {
      args.story_ids=formData.getAll("story_ids");
      if (!args.story_ids.length) {feedback.textContent="Выберите хотя бы одну стори.";send.disabled=false;return;}
      args.return_phases={};
      for (const s of form.querySelectorAll("[data-story-phase]")) if (!s.disabled && s.value) args.return_phases[s.dataset.storyPhase]=s.value;
    }
    try {await ctx.api(path+"/decisions",{decision_id:d.decision_id,revision:d.revision,action:choice.value,args});feedback.textContent="Решение принято.";await refresh();}
    catch(e){problem(feedback,e);await refresh();}
    finally {send.disabled=false;}
  };
  box.append(form);return box;
}

function explorer(root, ctx, task) {
  const title = node("h3", "Рабочее дерево задачи");
  const errors = status(), tree = group("mon-tree"), output = group("mon-output");
  const path = "/tasks/" + enc(idOf(task)); let ticket = 0;
  const scoped = endpoint => task.run_id ? endpoint + (endpoint.includes("?")?"&":"?")+"run_id="+enc(task.run_id) : endpoint;
  const show = async (endpoint, heading) => {
    const current = ++ticket;
    output.replaceChildren(message("Загрузка…"));
    try {
      const result = await ctx.api(path + scoped(endpoint));
      if (current !== ticket) return;
      output.replaceChildren(node("h4",heading));
      if (result.available === false) output.append(message("Для этой задачи рабочее дерево недоступно."));
      else if (result.empty) output.append(message("Изменений относительно базы запуска нет."));
      else output.append(node("pre",result.diff ?? result.content ?? ""));
      if (result.base_sha) output.append(node("small","База запуска · " + result.base_sha));
    } catch (e) {if (current===ticket) problem(output,e,()=>show(endpoint,heading));}
  };
  const diff = button("Все изменения",()=>show("/diff","Изменения относительно базы запуска"));
  const header = group("mon-head",title,diff);
  root.replaceChildren(header,errors,group("mon-split",tree,output));
  function drawTree(files) {
    const branches = new Map([["",tree]]);
    for (const path of files) {
      const parts=path.split("/"); let prefix="";
      for (const part of parts.slice(0,-1)) {
        const parent=branches.get(prefix);prefix+=part+"/";
        if (!branches.has(prefix)) {
          const folder=node("details");folder.append(node("summary",part+"/"));
          const inner=group("mon-subtree");folder.append(inner);parent.append(folder);branches.set(prefix,inner);
        }
      }
      const filename = parts.at(-1), query="?path="+enc(path);
      const changed=button("Δ",()=>show("/diff"+query,"Изменения · "+path)); changed.setAttribute("aria-label","Изменения файла "+path);
      branches.get(prefix).append(group("mon-file",button(filename,()=>show("/file"+query,path)),changed));
    }
  }
  async function load() {
    try {
      const result = await ctx.api(path + scoped("/tree"));
      if (result.available === false) {errors.textContent="Для этой задачи рабочее дерево недоступно.";diff.disabled=true;return;}
      tree.replaceChildren();drawTree(result.files ?? []);
      if (!tree.children.length) tree.append(message("Дерево файлов пусто."));
      errors.textContent="";await show("/diff","Изменения относительно базы запуска");
    } catch(e) {problem(errors,e,load);}
  }
  load();
}

function board(root,ctx,live) {
  const errors=status(), board=group("mon-board"), files=group("mon-panel");
  files.hidden=true;let previous, generation=0, loadingGeneration;
  const picker=select([["","Все проекты"]]);
  if(ctx.projectId) picker.add(new Option(ctx.projectId,ctx.projectId));picker.value=ctx.projectId||"";
  ctx.api("/projects").then(projects=>{
    if (!live())return;const wanted=picker.value;picker.replaceChildren(new Option("Все проекты",""));
    for (const p of projects) picker.add(new Option(p.name,p.id));picker.value=wanted;
  }).catch(e=>{if(live()) problem(errors,e);});
  picker.onchange=()=>{generation++;previous=null;files.hidden=true;board.replaceChildren();load();};
  root.append(node("h2","Канбан"),field("Проект на доске",picker),errors,board,files);
  async function load() {
    if (loadingGeneration===generation || !live()) return;const active=generation;loadingGeneration=active;
    try {
      const data = await ctx.api("/board"+(picker.value?"?project_id="+enc(picker.value):""));
      if (!live() || active!==generation) return;
      const snapshot=JSON.stringify(data);errors.textContent="";
      if (snapshot===previous) return; previous=snapshot;
      const columns=data.columns ?? data;
      const cards = rowsOf(data,"tasks");
      board.replaceChildren();
      COLUMNS.forEach((name,index)=>{
        const col=Array.isArray(columns) ? columns.find(c=>c.name===name || c.column===name || c.id===name) : columns[name];
        const entries=Array.isArray(col) ? col : col?.tasks ?? col?.cards ?? cards.filter(c=>c.column===name);
        const section=node("section",undefined,"mon-column");section.dataset.column=name;
        section.append(group("mon-column-head",node("h3",COLUMN_NAMES[index]),node("span",entries.length)),node("small",name));
        for (const row of entries) {
          const task=row.task ?? row;
          const item=node("article",undefined,"mon-card");
          const open=button(task.title ?? task.prompt ?? idOf(task),()=>ctx.onTask?.(idOf(task),task.project_id));
          const caption=!picker.value && task.project_name ? task.project_name+" · "+idOf(task) : idOf(task);
          item.append(node("small",caption),open);
          if(row.phase) item.append(node("span",PHASE[row.phase]??row.phase,"mon-tag"));
          item.append(button("Файлы и diff",()=>{files.hidden=false;explorer(files,ctx,task);files.scrollIntoView({block:"nearest"});}));
          section.append(item);
        }
        board.append(section);
      });
    } catch(e) {if(live() && active===generation) problem(errors,e,load);}
    finally {if(active===loadingGeneration) loadingGeneration=undefined;}
  }
  load(); const timer=setInterval(load,3500); return ()=>clearInterval(timer);
}

const GROUPS=[["phase","Фаза"],["agent","Агент"],["story","Стори"],["task","Задача"],["project","Проект"],["model","Модель"],["period","Период"]];
function tariffEditor(ctx, live, reload) {
  const box=node("details"), form=node("form"), fields={}, feedback=status(), history=node("ul");
  box.append(node("summary","Тарифы моделей"));
  for (const [key,label,type] of [
    ["model","Название модели","text"],["effective_from","Действует с (UTC)","date"],
    ["input_usd_per_1k","Ввод, USD за 1000","text"],["output_usd_per_1k","Вывод, USD за 1000","text"],
    ["cached_input_usd_per_1k","Кешированный ввод, USD за 1000 (необязательно)","text"]]) {
    const input=node("input");
    input.type=type;
    input.required=key!=="cached_input_usd_per_1k";
    if(key.endsWith("_1k")) input.inputMode="decimal";
    fields[key]=input;
    form.append(field(label,input));
  }
  const save=node("button","Сохранить тариф","mon-button");
  save.type="submit";form.className="mon-controls";form.append(save);
  async function refresh() {
    const rows=await ctx.api("/tariffs");
    if(live()) history.replaceChildren(...rows.map(r=>node("li",
      r.model+" · "+r.effective_from+" · USD за 1000: ввод "+r.input_usd_per_1k+
      ", вывод "+r.output_usd_per_1k+", кеш "+r.cached_input_usd_per_1k)));
  }
  box.addEventListener("toggle",()=>{if(box.open) refresh().catch(e=>problem(feedback,e));});
  form.addEventListener("submit",async e=>{
    e.preventDefault();save.disabled=true;
    try {
      const payload=Object.fromEntries(Object.entries(fields).map(([k,v])=>[k,v.value.trim()]));
      if(!payload.cached_input_usd_per_1k)delete payload.cached_input_usd_per_1k;
      await ctx.api("/tariffs",payload);
      if(live()){feedback.textContent="Тариф сохранён.";await Promise.all([refresh(),reload()]);}
    } catch(error){if(live())problem(feedback,error);}
    finally{save.disabled=false;}
  });
  box.append(form,feedback,history);return box;
}
function analytics(root,ctx,live) {
  const scope=select([["","Весь проект"]]);
  ctx.api("/projects/"+enc(ctx.projectId)+"/tasks").then(tasks=>{
    if (!live()) return;
    for (const task of tasks) scope.add(new Option(task.id,task.id));
  }).catch(e=>{if(live()) problem(err,e);});
  const by=select(GROUPS), period=select([["day","День"],["week","Неделя с понедельника"],["month","Месяц"]]);
  const start=node("input"),end=node("input");start.type=end.type="date";
  const controls=group("mon-controls",field("Область",scope),field("Группировка",by),field("Период",period),field("С даты",start),field("До даты, исключая",end));
  const err=status(),body=group("mon-results");root.append(node("h2","Расход токенов"),controls,err,body);
  let request=0;
  async function load() {
    const current=++request;
    if (start.value && end.value && start.value>=end.value) {err.textContent="Конец интервала должен быть позже начала.";body.replaceChildren();return;}
    const q=new URLSearchParams({project_id:ctx.projectId,group_by:by.value,period:period.value});
    if (scope.value) q.set("task_id",scope.value);
    if(start.value)q.set("start",start.value);if(end.value)q.set("end",end.value);
    try {
      const data=await ctx.api("/analytics?"+q);
      if (!live() || current!==request) return;
      err.textContent="";body.replaceChildren();
      const columns=["Срез","Вызовы","Входные токены","Выходные токены","Стоимость, USD"];
      const table=node("table"),thead=node("thead"),tr=node("tr");
      for (const name of columns) tr.append(node("th",name));thead.append(tr);table.append(thead);
      const tbody=node("tbody");
      function row(label,r) {
        const el=node("tr"),tokens=(n,unknown)=>(n ?? 0).toLocaleString("ru-RU")+(unknown?" · частично":"");
        const values=[label,r.calls,tokens(r.input_tokens,r.unknown_input_calls),tokens(r.output_tokens,r.unknown_output_calls),(r.known_cost_usd ?? "0")+(r.cost_complete===false?" · неполная стоимость":"")];
        values.forEach((v,i)=>el.append(node(i?"td":"th",v)));return el;
      }
      for(const r of data.groups ?? []) {
        const label=by.value==="phase"?PHASE[r.key] ?? r.key:r.key;
        const fallback=by.value==="model"?"Модель неизвестна":by.value==="story"?"Общие фазы":"Не указано";
        tbody.append(row([r.task_id,label ?? fallback].filter(Boolean).join(" · "),r));
      }
      table.append(tbody);const foot=node("tfoot");foot.append(row("Итого",data.total ?? {}));table.append(foot);
      body.append(group("mon-tablewrap",table));
      if(!data.total?.calls)body.append(message("В этом срезе ещё нет завершённых вызовов."));
    } catch(e){if(live() && current===request) {body.replaceChildren();problem(err,e,load);}}
  }
  root.append(tariffEditor(ctx,live,load));
  controls.addEventListener("change",load);load();
}

function hierarchy(root,ctx,live) {
  root.append(node("h2","Эпики и стори"));
  if(!ctx.task) {root.append(message("Выберите задачу для редактирования её иерархии."));return;}
  const path="/tasks/"+enc(idOf(ctx.task))+"/hierarchy", err=status(), body=group("mon-hierarchy");
  root.append(err,body);let version,epics=[],accepted=[],draft=false,busy=false;
  function edit(parent,data,key,title,long=false) {
    const control=node(long?"textarea":"input");control.value=data[key] ?? "";
    control.oninput=()=>{data[key]=control.value;};parent.append(field(title,control));
  }
  async function mutate(action) {
    if(busy)return; busy=true;
    const elements=Array.from(body.querySelectorAll("button,input,textarea"));elements.forEach(e=>e.disabled=true);
    try{
      const payload={action,revision:version};
      if(action==="accept"||action==="save") payload.epics=epics;
      const result=await ctx.api(path,payload);
      if(!live()) return;
      display(result);err.textContent=({save:"Черновик сохранён.",accept:"Иерархия принята.",propose:"Предложение готово к редактированию.",discard:"Черновик отменён."})[action];
    }catch(e){if(live())problem(err,e);}
    finally{busy=false;elements.forEach(e=>e.disabled=false);}
  }
  function display(result){
    version=result.revision;accepted=result.accepted??[]; draft=result.draft!=null;
    epics=structuredClone(result.draft??accepted); draw();
  }
  function draw(){
    body.replaceChildren();
    const actions=group("mon-controls",
      button("Предложить разбиение",()=>mutate("propose")),
      button("Добавить эпик",()=>{epics.push({id:"",title:"",description:"",stories:[]});draw();body.querySelector("fieldset:last-of-type input")?.focus();}));
    body.append(actions);
    if(!epics.length)body.append(message("Иерархия пуста. Добавьте эпик вручную или запросите предложение по промпту задачи."));
    epics.forEach((epic,idx)=>{
      const box=node("fieldset",undefined,"mon-epic");box.append(node("legend","Эпик "+(idx+1)));
      const head=group("mon-controls");edit(head,epic,"id","ID эпика");edit(head,epic,"title","Название эпика");box.append(head);
      edit(box,epic,"description","Описание эпика",true);
      epic.stories??=[];
      epic.stories.forEach((story,j)=>{
        const inner=node("fieldset",undefined,"mon-story");inner.append(node("legend","Стори "+(j+1)));
        const line=group("mon-controls");edit(line,story,"id","ID стори");edit(line,story,"title","Название стори");inner.append(line);
        edit(inner,story,"description","Постановка стори",true);
        inner.append(button("Убрать стори",()=>{epic.stories.splice(j,1);draw();}));box.append(inner);
      });
      box.append(group("mon-controls",button("Добавить стори",()=>{epic.stories.push({id:"",title:"",description:""});draw();}),
        button("Убрать эпик",()=>{epics.splice(idx,1);draw();})));body.append(box);
    });
    const footer=group("mon-controls",button("Сохранить черновик",()=>mutate("save")),button("Принять иерархию",()=>mutate("accept")));
    if(draft)footer.append(button("Отклонить предложение",()=>mutate("discard")));body.append(footer);
    if(accepted.length)body.append(details("Принятая версия",accepted));
  }
  async function load(){try{const result=await ctx.api(path);if(live())display(result);}catch(e){if(live())problem(err,e,load);}}
  load();
}

export function mountMonitor(container,ctx) {
  const root=group("wf-monitor");container.replaceChildren(root);let active=true;
  const live=()=>active && container.contains(root);
  const fn={monitor,board,analytics,hierarchy}[ctx.view] ?? monitor;
  const dispose=fn(root,ctx,live);
  return ()=>{active=false;dispose?.();};
}




