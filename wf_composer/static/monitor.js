import {mountGraph} from './graph.js';
const PHASE = {enrich:"Enrich", architect:"Architect", plan:"Plan", test_first:"Test-First", build:"Build", verify:"Verify", review:"Review", approve:"Approve"};
const STATES = {running:"В работе", waiting:"Ожидает решения", done:"Завершён", failed:"Ошибка", stopped:"Остановлен"};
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
function logRow(event) {
  const {kind, payload = {}} = event, row = node("li");
  const labels = {agent_message:"codex",command_started:"exec",command_finished:"output"};
  const meta = [node("time",localTime(event.created_at)),node("strong",labels[kind] ?? kind),
    node("span",[PHASE[event.phase] ?? event.phase,event.story_id].filter(Boolean).join(" · "))];
  if (!Object.hasOwn(labels,kind)) {
    const info = node("details"), title = node("summary");
    title.append(...meta); info.append(title,node("pre",pretty(payload))); row.append(info);
    return row;
  }
  row.className = "mon-log-entry";
  row.dataset.kind = kind;
  const caption = group("mon-log-meta",...meta);
  row.append(caption);
  if (kind === "agent_message") row.append(node("p",payload.text));
  else {
    row.append(node("code",payload.command));
    if (payload.output) row.append(node("pre",payload.output));
    if (Number.isInteger(payload.exit_code)) {
      const code = node("span","exit " + payload.exit_code,"mon-exit");
      code.dataset.ok = String(payload.exit_code === 0);
      caption.append(code);
    }
  }
  return row;
}
const PANEL_NAMES = {log:"Live Log", diff:"Diff", browser:"Browser", config:"Phase Config"};
let inspectorInstance = 0;

export function commandInspector(panes, {initial = "log", onSelect} = {}) {
  const prefix = "command-inspector-" + ++inspectorInstance;
  const element = node("section", undefined, "mon-command-inspector");
  element.dataset.commandZone = "inspector";
  element.tabIndex = 0;
  element.setAttribute("aria-label","Инспектор");
  const caption = node("span", undefined, "mon-inspector-caption");
  const tabs = group("mon-inspector-tabs");
  tabs.setAttribute("role","tablist");
  tabs.setAttribute("aria-label","Панели инспектора");
  element.append(group("mon-inspector-title",node("h3","Инспектор"),caption),tabs);
  const buttons = new Map();
  function show(id) {
    if (!buttons.has(id)) return;
    for (const [name,tab] of buttons) {
      const selected = name === id;
      tab.setAttribute("aria-selected",String(selected));
      tab.tabIndex = selected ? 0 : -1;
      panes[name].hidden = !selected;
    }
    onSelect?.(id);
  }
  for (const [id, label] of Object.entries(PANEL_NAMES)) {
    const pane = panes[id];
    const tab = button(label,() => show(id));
    tab.dataset.commandPanel = id;
    tab.id = prefix + "-tab-" + id;
    tab.setAttribute("role","tab");
    pane.id = prefix + "-" + id;
    pane.classList.add("mon-command-pane");
    pane.setAttribute("role","tabpanel");
    pane.setAttribute("aria-labelledby",tab.id);
    tab.setAttribute("aria-controls",pane.id);
    buttons.set(id,tab);
    tabs.append(tab);
    element.append(pane);
  }
  tabs.addEventListener("keydown", e => {
    const keys = [...buttons.keys()];
    let index = keys.indexOf(e.target.dataset.commandPanel);
    if (index < 0) return;
    switch (e.key) {
      case "ArrowRight": index = (index + 1) % keys.length; break;
      case "ArrowLeft": index = (index + keys.length - 1) % keys.length; break;
      case "Home": index = 0; break;
      case "End": index = keys.length - 1; break;
      default: return;
    }
    e.preventDefault();
    e.stopPropagation();
    show(keys[index]);
    buttons.get(keys[index]).focus();
  });
  show(buttons.has(initial) ? initial : "log");
  return {element, show, caption};
}

function monitor(root, ctx, live) {
  const runId = ctx.run?.run_id ?? ctx.run?.id ?? ctx.run ?? ctx.task?.run_id;
  if (!runId) {root.append(message("Выберите задачу с запуском. После старта здесь появятся состояние фаз и события.")); return;}
  const path = "/runs/" + enc(runId);
  const banner = status(), facts = group("mon-meta");
  facts.hidden = Boolean(ctx.onState);
  const trace = node("ol", undefined, "mon-trace"), eventList = node("ol", undefined, "mon-list");
  const graphHost = group("mon-graph"); let graph;
  graphHost.dataset.commandZone = "graph";
  graphHost.setAttribute("aria-label","Карта запуска");
  graphHost.tabIndex = 0;
  const decisions = group("mon-decisions"), feed = node("ol", undefined, "mon-feed");
  const toggleSteps = button("Развернуть шаги", () => {
    const expanded = graphHost.classList.toggle("mon-expanded-steps");
    toggleSteps.setAttribute("aria-expanded", String(expanded));
    toggleSteps.textContent = expanded ? "Свернуть шаги" : "Развернуть шаги";
  });
  toggleSteps.setAttribute("aria-expanded","false");
  const jumpToDecision = button("К решению", () => {
    decisions.scrollIntoView({block:"center"});
    const control = decisions.querySelector("textarea,input:not([type=checkbox]),select") ||
      decisions.querySelector("button:enabled");
    control?.focus({preventScroll:true});
  });
  jumpToDecision.hidden = true;
  const mapTools = group("mon-map-tools",jumpToDecision,toggleSteps);
  const stories = group("mon-stories"), branch = node("p",undefined,"mon-story-branch");
  const storyFilter = select([["","Все стори"]]), browserError = status();
  const filterKey = "wf-browser-story:" + runId;
  const params = new URLSearchParams(location.hash.slice(1));
  const rememberedStory = params.get("story") ?? sessionStorage.getItem(filterKey);
  if (rememberedStory) {storyFilter.add(new Option(rememberedStory,rememberedStory));storyFilter.value=rememberedStory;}
  const storyPanel = summary("Стори запуска",[field("Стори",storyFilter),stories,branch]);
  storyPanel.classList.add("mon-command-stories");
  storyPanel.dataset.commandZone = "stories";
  storyPanel.tabIndex = 0;
  branch.hidden = true;
  function updateUrl(key,value) {
    if (!live()) return;
    const current = new URLSearchParams(location.hash.slice(1));
    current.set("r",runId);
    if (value) current.set(key,value); else current.delete(key);
    const next = "#" + current.toString();
    if (next !== location.hash) history.replaceState(history.state,"",next);
  }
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
  const logs = group("mon-live-log",eventList), diff = group("mon-command-diff");
  const browser = group("mon-browser",browserError,feed), configPane = group("mon-config");
  const inspector = commandInspector({log:logs,diff,browser,config:configPane},{
    initial: params.get("panel"),
    onSelect(id) {
      updateUrl("panel",id === "log" ? "" : id);
      if (id === "diff") explorer(diff,ctx,{...ctx.task,run_id:runId});
    }
  });
  inspector.caption.textContent = storyFilter.value || "Весь запуск";
  inspector.element.append(decisions);
  root.append(facts, banner, graphHost, group("mon-command-workspace",storyPanel,inspector.element),
    summary("Фактические переходы", [trace]),
    group("mon-documents", summary("Артефакты запуска",[artifactLinks,artifactView]),
      summary("Итоговый отчёт", [reportBtn,reportError,report])));
  const events = new Map(), storyEvents = new Map(), frames = new Map(), runningFrames = new Set();
  let lastGraphRevision, graphEventCount, decisionKey, historyKey, feedKey, storySignature, busy = false;
  function selectStory(id) {
    storyFilter.value = id;
    sessionStorage.setItem(filterKey, id);
    updateUrl("story",id);
    inspector.caption.textContent = id || "Весь запуск";
    for (const item of stories.children) item.setAttribute("aria-pressed", String(item.dataset.story === id));
    showFeed();
    showHistory();
  }
  function showStories(state) {
    const entries = state.stories ?? [];
    const gitBranch = state.git_branch || (state.workspace === ctx.task?.worktree ? ctx.task?.branch : "");
    const progress = [...storyEvents.values()].map(e=>[e.story_id,e.phase,e.kind === "phase_completed"]);
    const signature = JSON.stringify([entries,state.story_id,state.phase,state.status,gitBranch,progress]);
    if (signature === storySignature) return;
    storySignature = signature;
    const focused = stories.contains(document.activeElement) ? document.activeElement.dataset.story : null;
    branch.hidden = !gitBranch;
    branch.textContent = gitBranch ? "Ветка задачи · " + gitBranch : "";
    stories.replaceChildren();
    const commands = Object.entries(PANEL_NAMES).map(([id,label]) => ({label,action:()=>inspector.show(id)}));
    for (const story of entries) {
      if (!Array.from(storyFilter.options).some(o => o.value === story.id)) {
        storyFilter.add(new Option(story.id, story.id));
      }
      const item = button("", () => selectStory(storyFilter.value === story.id ? "" : story.id));
      item.dataset.story = story.id;
      item.setAttribute("aria-pressed", String(storyFilter.value === story.id));
      const e = storyEvents.get(story.id), current = state.story_id === story.id;
      if (current) item.dataset.status = state.status;
      const phase = current ? state.phase : e?.phase;
      const status = current ? STATES[state.status] ?? state.status :
        e ? (e.kind === "phase_completed" ? "Фаза завершена" : "Есть события") : "Нет событий";
      const meta = group("mon-story-meta",node("small",story.id),node("span",status,"mon-tag"));
      item.append(meta,node("strong",story.title));
      if (phase) item.append(node("span",PHASE[phase] ?? phase,"mon-story-phase"));
      stories.append(item);
      if (focused === story.id) item.focus({preventScroll:true});
      commands.push({label:story.id + " · " + story.title,action:()=>selectStory(story.id)});
    }
    if (!entries.length) stories.append(message("Стори ещё не определены."));
    ctx.onCommands?.(commands);
  }
  storyPanel.addEventListener("keydown", e => {
    if (e.target.closest("select,input,textarea") || e.ctrlKey || e.altKey || e.metaKey) return;
    const dir = {j:1,k:-1,ArrowDown:1,ArrowUp:-1}[e.key];
    if (!dir) return;
    const items = [...stories.querySelectorAll("[data-story]")];
    if (!items.length) return;
    e.preventDefault(); e.stopPropagation();
    const index = items.findIndex(item => item.dataset.story === storyFilter.value);
    const next = items[index < 0 ? (dir > 0 ? 0 : items.length - 1) : (index + dir + items.length) % items.length];
    selectStory(next.dataset.story);
    next.focus();
  });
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
  storyFilter.onchange = () => selectStory(storyFilter.value);
  let previousTransition;
  function showHistory(incoming) {
    const atEnd = logs.scrollHeight - logs.scrollTop - logs.clientHeight < 24;
    if (!incoming) {
      trace.replaceChildren(); eventList.replaceChildren(); previousTransition = null;
    } else {
      trace.querySelector(".mon-muted")?.remove();
      eventList.querySelector(".mon-muted")?.remove();
    }
    for (const e of incoming ?? events.values()) {
      if (e.phase && (previousTransition?.phase !== e.phase || previousTransition?.story_id !== e.story_id || /phase_started|phase.enter/.test(e.kind))) {
        trace.append(node("li",[PHASE[e.phase] ?? e.phase, e.story_id].filter(Boolean).join(" · ")));
        previousTransition = e;
      }
      if (storyFilter.value && e.story_id !== storyFilter.value) continue;
      eventList.append(logRow(e));
    }
    if (!trace.children.length) trace.append(node("li","Переходов пока нет.","mon-muted"));
    if (!eventList.children.length) eventList.append(node("li","Журнал пуст.","mon-muted"));
    if (atEnd && !logs.hidden) logs.scrollTop = logs.scrollHeight;
  }
  async function poll() {
    if (busy || !live()) return;
    busy = true;
    try {
      const state = await ctx.api(path);
      if (!live()) return;
      facts.dataset.status = state.status;
      ctx.onState?.(state);
      facts.replaceChildren(...[["Запуск",runId],["Состояние",STATES[state.status] || state.status],["Фаза", PHASE[state.phase] ?? state.phase],["Стори",state.story_id]].filter(([,v])=>v).map(([k,v])=>group("mon-fact",node("small",k),node("strong",v))));
      const artifacts=state.artifacts ?? [], signature=JSON.stringify(artifacts);
      if (signature!==artifactKey) {
        artifactKey=signature;
        artifactLinks.replaceChildren(...artifacts.map(a=>button([a.story_id,a.name].filter(Boolean).join(" · "),()=>showArtifact(a))));
        if(!artifacts.length) artifactLinks.append(message("Артефактов пока нет."));
      }
      const d = state.status === "waiting" ? state.decision : null;
      jumpToDecision.hidden = !d;
      jumpToDecision.textContent = "К решению" + (state.phase ? " · " + (PHASE[state.phase] ?? state.phase) : "");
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
        const received = rowsOf(history.value,"events");
        for (const e of received) {
          events.set(e.id,e); historyKey=e.id;
          if (e.story_id && e.phase) storyEvents.set(e.story_id,e);
        }
        if (!eventList.children.length || received.length) showHistory(received);
      } else problem(banner,history.reason);
      showStories(state);
      const config = state.config ?? state.snapshot?.config;
      if (!graph && config?.phases) {
        graph = mountGraph(graphHost,{...ctx,config,run:state,inspectorHost:configPane,onInspect:id=>{
          updateUrl("phase",id);
          inspector.show("config");
        }});
        if (Object.hasOwn(PHASE,params.get("phase"))) graph.selectPhase(params.get("phase"),false);
        graphHost.querySelector(".graph-heading").append(mapTools);
        graphHost.querySelector(".graph-toolbar").hidden = true;
        const completion = graphHost.querySelector(".graph-extra");
        root.append(group("graph-editor mon-run-options",completion));
        ctx.onGraph?.(graph);
      }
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
  function submitOnKey(e) {
    if (!(e.ctrlKey || e.metaKey) || e.key !== "Enter" || e.repeat || e.isComposing || e.defaultPrevented ||
        !live() || document.querySelector("dialog[open]")) return;
    const form = decisions.querySelector("form"), submit = form?.querySelector("[type=submit]");
    if (!submit || submit.disabled) return;
    e.preventDefault();
    form.requestSubmit(submit);
  }
  window.addEventListener("keydown",submitOnKey);
  poll();
  const timer = setInterval(poll,2300);
  return () => {clearInterval(timer);window.removeEventListener("keydown",submitOnKey);graph?.destroy?.();};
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
  if (d.kind === "manual_hierarchy") {
    hierarchy(box, ctx, () => box.isConnected, async (epics, hierarchyRevision) => {
      await ctx.api(path+"/decisions", {
        decision_id:d.decision_id, revision:d.revision, action:"accept",
        args:{epics, hierarchy_revision:hierarchyRevision},
      });
      await refresh();
    });
    return box;
  }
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
      else if (result.diff != null) {
        const patch = node("pre", undefined, "mon-diff");
        const lines = result.diff.split("\n");
        lines.forEach((line, i) => {
          const cls = line.startsWith("@@") || line.startsWith("diff --git") ? "mon-diff-heading" :
            line.startsWith("+") ? "mon-diff-add" : line.startsWith("-") ? "mon-diff-remove" : "";
          patch.append(node("span", line + (i < lines.length - 1 ? "\n" : ""), cls));
        });
        output.append(patch);
      } else output.append(node("pre",result.content ?? ""));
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
  root.append(group("mon-controls mon-board-toolbar", field("Проект на доске",picker)),errors,board,files);
  async function load() {
    if (loadingGeneration===generation || !live()) return;const active=generation;loadingGeneration=active;
    try {
      const data = await ctx.api("/board"+(picker.value?"?project_id="+enc(picker.value):""));
      if (!live() || active!==generation) return;
      const snapshot=JSON.stringify(data);errors.textContent="";
      if (snapshot===previous) return; previous=snapshot;
      board.replaceChildren();
      data.columns.forEach(({name, tasks: entries})=>{
        const section=node("section",undefined,"mon-column");section.dataset.column=name;
        const label = {Backlog:"Бэклог", Done:"Завершено"}[name] ?? name;
        const heading = node("header",undefined,"mon-column-head");
        heading.append(node("h3",label), node("span",entries.length));
        const cards = group("mon-column-body");
        section.append(heading, cards);
        for (const row of entries) {
          const task=row.task ?? row;
          const item=node("article",undefined,"mon-card");
          const open=button(task.title ?? task.prompt ?? idOf(task),()=>ctx.onTask?.(idOf(task),task.project_id));
          const caption=!picker.value && task.project_name ? task.project_name+" · "+idOf(task) : idOf(task);
          item.dataset.status = row.status ?? "";
          open.classList.add("mon-task-title");
          item.append(node("small",caption),open);
          if (STATES[row.status]) item.append(node("span",STATES[row.status],"mon-tag"));
          item.append(group("mon-card-footer",button("Файлы и diff",()=>{files.hidden=false;explorer(files,ctx,task);files.scrollIntoView({block:"nearest"});})));
          cards.append(item);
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
      function row(label,r,showBar=false) {
        const el=node("tr"),tokens=(n,unknown)=>(n ?? 0).toLocaleString("ru-RU")+(unknown?" · частично":"");
        const values=[label,r.calls,tokens(r.input_tokens,r.unknown_input_calls),tokens(r.output_tokens,r.unknown_output_calls),(r.known_cost_usd ?? "0")+(r.cost_complete===false?" · неполная стоимость":"")];
        values.forEach((v,i)=>el.append(node(i?"td":"th",v)));
        if (showBar && Number(data.total.known_cost_usd) > 0) {
          const bar = node("span", undefined, "mon-cost-bar");
          bar.setAttribute("aria-hidden", "true");
          bar.style.width = (100 * Number(r.known_cost_usd) / Number(data.total.known_cost_usd)) + "%";
          el.lastElementChild.append(bar);
        }
        return el;
      }
      for(const r of data.groups ?? []) {
        const label=by.value==="phase"?PHASE[r.key] ?? r.key:r.key;
        const fallback=by.value==="model"?"Модель неизвестна":by.value==="story"?"Общие фазы":"Не указано";
        tbody.append(row([r.task_id,label ?? fallback].filter(Boolean).join(" · "),r,true));
      }
      table.append(tbody);const foot=node("tfoot");foot.append(row("Итого",data.total ?? {}));table.append(foot);
      const total = data.total;
      if (total?.calls) {
        const cost = group("mon-total", node("span", total.cost_complete ? "Стоимость" : "Известная стоимость"),
          node("strong", "$" + total.known_cost_usd));
        body.append(cost);
      }
      body.append(group("mon-tablewrap",table));
      if(!data.total?.calls)body.append(message("В этом срезе ещё нет завершённых вызовов."));
    } catch(e){if(live() && current===request) {body.replaceChildren();problem(err,e,load);}}
  }
  root.append(tariffEditor(ctx,live,load));
  controls.addEventListener("change",load);load();
}

function hierarchy(root,ctx,live,approvePlan=null) {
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
      if (approvePlan && action === "accept") {
        if (!epics.some(epic => epic.stories.length)) throw Error("Добавьте хотя бы одну стори для продолжения Plan.");
        await approvePlan(epics, version);
        return;
      }
      const payload={action,revision:version};
      if(action==="accept"||action==="save") payload.epics=epics;
      const result=await ctx.api(path,payload);
      if(!live()) return;
      display(result);err.textContent=({save:"Черновик сохранён.",accept:"Иерархия принята.",propose:"Предложение готово к редактированию.",discard:"Черновик отменён."})[action];
      ctx.onChange?.(result);
    }catch(e){
      if(live()){
        problem(err,e);
        if(e.status===409) err.append(" ",button("Загрузить текущую версию",load));
      }
    }
    finally{busy=false;elements.forEach(e=>e.disabled=false);}
  }
  function display(result){
    version=result.revision;accepted=result.accepted??[]; draft=result.draft!=null;
    epics=structuredClone(result.draft??accepted); draw();
  }
  function draw(){
    body.replaceChildren();
    const actions=group("mon-controls");
    if(!approvePlan) actions.append(button("Предложить разбиение",()=>mutate("propose")));
    actions.append(button("Добавить эпик",()=>{epics.push({id:"",title:"",description:"",stories:[]});draw();body.querySelector(".mon-epic:last-of-type input")?.focus();}));
    body.append(actions);
    if(!epics.length)body.append(message(approvePlan ? "Добавьте эпик и его стори." :
      "Иерархия пуста. Добавьте эпик вручную или запросите предложение по промпту задачи."));
    epics.forEach((epic,idx)=>{
      const box=node("fieldset",undefined,"mon-epic");box.append(node("legend","Эпик "+(idx+1)));
      const head=group("mon-controls");edit(head,epic,"id","ID эпика");edit(head,epic,"title","Название эпика");box.append(head);
      edit(box,epic,"description","Описание эпика",true);
      epic.stories??=[];
      const storyCards = group("mon-story-cards");
      box.append(storyCards);
      epic.stories.forEach((story,j)=>{
        const inner=node("fieldset",undefined,"mon-story");inner.append(node("legend","Стори "+(j+1)));
        const line=group("mon-controls");edit(line,story,"id","ID стори");edit(line,story,"title","Название стори");inner.append(line);
        edit(inner,story,"description","Постановка стори",true);
        inner.append(button("Убрать стори",()=>{epic.stories.splice(j,1);draw();}));storyCards.append(inner);
      });
      box.append(group("mon-controls",button("Добавить стори",()=>{epic.stories.push({id:"",title:"",description:""});draw();}),
        button("Убрать эпик",()=>{epics.splice(idx,1);draw();})));body.append(box);
    });
    const footer=group("mon-controls",button("Сохранить черновик",()=>mutate("save")));
    if(approvePlan){
      const form=node("form"), submit=node("button","Утвердить и продолжить Plan","mon-primary");
      submit.type="submit";
      form.onsubmit=event=>{event.preventDefault();mutate("accept");};
      form.append(submit);footer.append(form);
    } else {
      footer.append(button("Принять иерархию",()=>mutate("accept")));
      if(draft)footer.append(button("Отклонить предложение",()=>mutate("discard")));
    }
    body.append(footer);
    if(accepted.length)body.append(details("Принятая версия",accepted));
  }
  async function load(){try{const result=await ctx.api(path);if(live())display(result);}catch(e){if(live())problem(err,e,load);}}
  load();
}

export function mountMonitor(container,ctx) {
  const root=group("wf-monitor");container.replaceChildren(root);let active=true;
  const live=()=>active && container.contains(root);
  const fn={command:monitor,monitor,board,analytics,hierarchy}[ctx.view] ?? monitor;
  const dispose=fn(root,ctx,live);
  return ()=>{active=false;dispose?.();};
}




