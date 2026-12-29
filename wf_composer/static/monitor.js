import {routeNames,routeActions,diagnoses,comparisonText,followUpLabel,recoveryInfo,isRecoveryEvent,qualityRouteInfo,qualityStages,compactionInfo,setupInfo} from "./journal-text.js";
import {proposalView} from "./proposal.js";
import {sessionJournal} from "./session-journal.js";
import {runReports} from "./run-reports.js";
import {mountGraph, reviewGuidance} from './graph.js';
import {qualityRouteLabel} from "./transition-plan.js";
import {confirmAction, confirmDiscard, hasDraft, trackDraft, trackFields, icon} from './shell.js';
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
const eventsRU = {started:"Запуск", transition:"Переход",phase_started:"Начало фазы",phase_output:"Результат фазы",hierarchy_proposed:"Предложены Epic и Story",
  scope_resolved:"Решения по требованиям",finding_changed:"Статус замечания",
  route_evidence:"Сопоставление обработок",route_proposed:"Предложен маршрут",route_checked:"Проверка маршрута",
  route_research:"Доисследование",route_selected:"Решение Enrich",follow_up:"Сопутствующий дефект",
  ocr_read:"Чтение обработки OCR",ocr_diagnosis:"Диагностика",ocr_review:"Проверка диагноза",ocr_revision:"Доработка диагноза",
  context_resumed:"Продолжение с сохранёнными файлами",timeout_resumed:"Продолжение после тайм-аута",tests_restored:"Тесты восстановлены",test_file_restored:"Дополнен файл тестов",
  model_activity:"Pi · приём ответа",phase_rejected:"Возврат на доработку",phase_completed:"Конец фазы",checkpoint:"Контрольная точка",artifact:"Артефакт",done:"Запуск завершён",
  story_access:"Чтение журнала",story_note:"Важная заметка",waiting:"Ожидает решения", decision:"Решение",stopped:"Запуск остановлен",failed:"Ошибка запуска",
  review_deferred:"Ревью отложено", resumed:"Запуск продолжен",paused:"Пауза"};
const localTime = value => value && Number.isFinite(Date.parse(value)) ? new Date(value).toLocaleString("ru-RU") : value || "";
export function logRow(event,call) {
  const {kind, payload = {}} = event, row = node("li");
  const route=qualityStages[kind];
  const setup=kind==="environment_setup";
  if(isRecoveryEvent(event) || route || payload.compaction || setup) {
    const info=payload.compaction ? compactionInfo(payload.compaction) : route ? qualityRouteInfo(event) :
      setup ? setupInfo(payload) : recoveryInfo(payload);
    const caption=[route || payload.compaction ? info.title : PHASE[event.phase] || event.phase,setup && info.title,
      (route || setup) && (event.story_id ?? payload.story_id), call?.index && "№"+call.index,info.badge,
      info.short!==info.badge && info.short].filter(Boolean).join(" · ");
    const detail=node("details");
    const title=node("summary");
    title.append(node("time",localTime(event.created_at)),node("strong",caption));
    detail.append(title,node("pre",payload.compaction || setup ? info.text : info.details || pretty(payload)));
    row.append(detail);
    return row;
  }
  if (["tool_preparation","measurement_saved","review_policy","brief_skipped"].includes(kind)) {
    row.append(node("time",localTime(event.created_at)),node("strong",PHASE[event.phase] || event.phase),
      node("span",payload.text + (payload.duration != null ? " · "+payload.duration+" мс" : "")));
    return row;
  }
  if (kind === "scope_resolved") {
    row.append(node("time",localTime(event.created_at)),node("strong","Enrich · "+(payload.decider==="agent"?"Судья":"Человек")),
      node("span",`Оставлено ${payload.kept} · исключено ${payload.dropped} · scope-decisions.json`));
    return row;
  }
  const labels = {agent_message:call?.runtime==="pi"?"Pi SDK":"Codex CLI",command_started:"Команда",command_finished:"Вывод"};
  const meta = [node("time",localTime(event.created_at)),node("strong",labels[kind] ?? eventsRU[kind] ?? kind),
    node("span",[PHASE[event.phase] ?? (event.phase==="complete"?"Завершение":event.phase),event.story_id,kind==="artifact" && payload.name].filter(Boolean).join(" · "))];
  if (!Object.hasOwn(labels,kind)) {
    const info = node("details"), title = node("summary");
    title.title = kind; title.append(...meta); info.append(title,node("pre",pretty(payload))); row.append(info);
    return row;
  }
  row.className = "mon-log-entry";
  row.dataset.kind = kind;
  const caption = group("mon-log-meta",...meta);
  row.append(caption);
  if (kind === "agent_message") row.append(node("p",[payload.text,payload.file,payload.duration!=null && payload.duration+" мс",payload.size!=null && payload.size+" симв."].filter(Boolean).join(" · ")));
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
export const PANEL_NAMES = {log:"Live Log", diff:"Diff", browser:"Browser"};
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
  const eventList = node("ol", undefined, "mon-list");
  const graphHost = group("mon-graph"); let graph;
  graphHost.dataset.commandZone = "graph";
  graphHost.setAttribute("aria-label","Карта запуска");
  graphHost.tabIndex = 0;
  const decisions = group("mon-decisions"), feed = node("ol", undefined, "mon-feed");
  function showSteps(expanded) {
    const label=expanded ? "Свернуть шаги" : "Развернуть шаги";
    toggleSteps.setAttribute("aria-expanded", String(expanded));
    toggleSteps.title=label;
    toggleSteps.setAttribute("aria-label",label);
    toggleSteps.replaceChildren(ctx.toolsHost ? icon(expanded?"chevron-up":"chevron-down") : label);
  }
  const toggleSteps = button("",()=>showSteps(!graphHost.classList.toggle("mon-collapsed-steps")));
  showSteps(true);
  const jumpToDecision = button("К решению", () => {
    if(ctx.jump)ctx.jump(decisions);else decisions.scrollIntoView({block:"start"});
    const control = decisions.querySelector("textarea,input:not([type=checkbox]),select") ||
      decisions.querySelector("button:enabled");
    control?.focus({preventScroll:true});
  });
  jumpToDecision.hidden = true;
  const mapTools = group("mon-map-tools",jumpToDecision,toggleSteps);
  const stories = group("mon-stories"), branch = node("p",undefined,"mon-story-branch");
  const storyFilter = select([["","Все Story"]]), browserError = status();
  const filterKey = "wf-browser-story:" + runId;
  const params = new URLSearchParams(location.hash.slice(1));
  const rememberedStory = params.get("story") ?? sessionStorage.getItem(filterKey);
  if (rememberedStory) {storyFilter.add(new Option(rememberedStory,rememberedStory));storyFilter.value=rememberedStory;}
  const storyPanel = summary("Story запуска",[field("Story",storyFilter),stories,branch]);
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
  const reports = runReports(ctx,path,live);
  const logs = group("mon-live-log",eventList), diff = group("mon-command-diff");
  const journal = sessionJournal(logs,eventList,{...ctx,live,updateUrl,selectStory,toDecision:()=>jumpToDecision.click()},path,logRow);
  const browser = group("mon-browser",browserError,feed);
  let selectedPanel, ready=false, diffLoaded=false;
  const inspector = commandInspector({log:logs,diff,browser},{
    initial: params.get("panel"),
    onSelect(id) {
      selectedPanel=id;
      updateUrl("panel",id === "log" ? "" : id);
      if(ready) ctx.showSection?.("log");
    }
  });
  ready=true;
  inspector.caption.textContent = storyFilter.value || "Весь запуск";
  const workspace=group("mon-command-workspace",storyPanel,inspector.element);
  workspace.toggleAttribute("data-filtered",!!storyFilter.value);
  root.append(facts,banner,graphHost,decisions,workspace,reports.section);
  const events=[], storyEvents = new Map(), frames = new Map(), runningFrames = new Set();
  const section=()=>ctx.section?.() || "graph";
  let lastGraphRevision, graphEventCount, decisionKey, historyKey=0, feedKey=0, storySignature, busy=false;
  let latest, logLoaded=false, browserLoaded=false;
  const terminal=()=>["done","failed","stopped"].includes(latest?.status);
  const logStatus=status();
  logs.prepend(logStatus);
  function selectStory(id) {
    storyFilter.value = id;
    workspace.toggleAttribute("data-filtered",!!storyFilter.value);
    sessionStorage.setItem(filterKey, id);
    updateUrl("story",id);
    graph?.selectContextStory(id);
    inspector.caption.textContent = id || "Весь запуск";
    for (const item of stories.children) item.setAttribute("aria-pressed", String(item.dataset.story === id));
    if(browserLoaded) showFeed();
    if(logLoaded) showHistory();
  }
  function showStories(state) {
    const entries = state.stories ?? [];
    const gitBranch = state.git_branch || (state.workspace === ctx.task?.worktree ? ctx.task?.branch : "");
    const progress = [...storyEvents.values()].map(e=>[e.story_id,e.phase,e.kind === "phase_completed"]);
    const signature = JSON.stringify([entries,state.story_id,state.phase,state.status,gitBranch,progress]);
    if (signature === storySignature) return;
    storySignature = signature;
    // Without decomposition the sole synthetic Story repeats the entire task prompt.
    workspace.toggleAttribute("data-whole-task",!entries.length || entries.length===1 && entries[0].id===idOf(ctx.task));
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
    if (!entries.length) stories.append(message("Story ещё не определены."));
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

  function showHistory(incoming) {
    const atEnd = logs.scrollHeight - logs.scrollTop - logs.clientHeight < 24;
    journal.append(incoming,storyFilter.value);
    if (logs.dataset.logView==="events" && incoming && atEnd && facts.dataset.status==="running" && !logs.hidden && !logs.querySelector("details[open]")) logs.scrollTop = logs.scrollHeight;
  }
  async function poll(snapshot) {
    if (busy || !live()) return;
    busy = true;
    try {
      const state = snapshot?.run_id ? snapshot : await ctx.api(path);
      if (!live()) return;
      latest=state;
      facts.dataset.status = state.status;
      journal.updateStatus(state.status);
      ctx.onState?.(state);
      facts.replaceChildren(...[["Запуск",runId],["Состояние",STATES[state.status] || state.status],["Фаза", PHASE[state.phase] ?? state.phase],["Story",state.story_id]].filter(([,v])=>v).map(([k,v])=>group("mon-fact",node("small",k),node("strong",v))));
      if (state.brief_progress?.total) {
        const b=state.brief_progress;
        facts.append(group("mon-fact",node("small","Брифинг · сводки"),node("strong",b.done+" / "+b.total)));
      }
      if (state.activity) {
        const a=state.activity, seconds=v=>Math.max(0,Math.floor((Date.now()-Date.parse(v))/1000));
        const checking = a.active_tool === "run_check";
        const caption = checking ? "Проверка Composer" : a.kind==="model_activity" && seconds(a.last)<20
          ? "Получаем ответ" : "Последнее событие · "+seconds(a.last)+" с назад";
        facts.append(group("mon-fact",node("small",caption),
          node("strong",seconds(a.start)+" с"+(a.timeout?" / "+a.timeout+" с":""))));
        if (checking) facts.append(group("mon-fact",node("small","Выполняется run_check"),
          node("strong",seconds(a.last)+" с")));
        else if (a.idle_timeout) facts.append(group("mon-fact",node("small","Без активности"),
          node("strong",seconds(a.last)+" с / "+a.idle_timeout+" с")));
        if (a.resumes) facts.append(group("mon-fact",node("small","Автопродолжение"),
          node("strong",a.resumes+" / 2")));
      }
      const d = state.status === "waiting" ? state.decision : null;
      jumpToDecision.hidden = !d;
      jumpToDecision.textContent = "К решению" + (state.phase ? " · " + (PHASE[state.phase] ?? state.phase) : "");
      const key = d && JSON.stringify([d.decision_id,d.revision]);
      if (key !== decisionKey) {
        decisionKey = key; decisions.replaceChildren();
        if (d) decisions.append(decisionForm(ctx,path,d,poll,state));
      }
      banner.textContent = state.error ? pretty(state.error) : "";
      const config = state.config ?? state.snapshot?.config;
      if (!graph && config?.phases) {
        graph = mountGraph(graphHost,{...ctx,config,run:state,
          onSelectPhase:id=>updateUrl("phase",id)});
        if (Object.hasOwn(PHASE,params.get("phase"))) graph.selectPhase(params.get("phase"),false);
        (ctx.toolsHost || graphHost.querySelector(".graph-heading")).append(mapTools);
        (ctx.toolsHost || graphHost).querySelector(".graph-toolbar").hidden = true;
        const completion = graphHost.querySelector(".graph-extra");
        reports.completion.append(completion);
        ctx.onGraph?.(graph);
      }
      showStories(state);
      refreshView();
    } catch(e) {if (live()) problem(banner,e,()=>poll());}
    finally {busy=false;}
  }

  // Each pane advances its own cursor. Switching tabs never resets the editor or inspector.
  const loading=new Set(), loaded=new Set();
  async function load(key,job,errorBox) {
    if (loading.has(key) || terminal() && loaded.has(key)) return;
    loading.add(key);
    const state=latest;
    try {
      if(await job(state) !== false && terminal() && latest===state) loaded.add(key);
    } catch(error) {
      if(live()) problem(errorBox,error,refreshView);
    } finally {
      loading.delete(key);
      if(live() && state!==latest) refreshView();
    }
  }
  async function loadMap(state) {
    let rows;
    do {
      rows=rowsOf(await ctx.api(path+"/events?scope=map&after="+(events.at(-1)?.id || 0)),"events");
      if(!live()) return false;
      events.push(...rows);
      rememberStories(rows);
    } while(rows.length===1000);
    if(section()!=="graph" || latest!==state) return false;
    showStories(state);
    banner.textContent=state.error ? pretty(state.error) : "";
    if (!graph || state.revision===lastGraphRevision && events.length===graphEventCount) return;
    graph.updateRun(state,events);
    lastGraphRevision=state.revision;
    if (graphEventCount==null) {
      const focus=new URLSearchParams(location.hash.slice(1)).get("focus");
      if(focus==="phase" && Object.hasOwn(PHASE,params.get("phase"))) graph.selectPhase(params.get("phase"));
      if(focus==="decision" && state.decision) ctx.jump?.(decisions);
    }
    graphEventCount=events.length;
  }
  function rememberStories(rows) {
    for(const event of rows) {
      if(event.story_id && event.phase && (storyEvents.get(event.story_id)?.id ?? -1)<event.id)
        storyEvents.set(event.story_id,event);
    }
  }
  async function loadLog() {
    if(!logLoaded) logStatus.textContent="Загружаем журнал…";
    let rows;
    do {
      rows=rowsOf(await ctx.api(path+"/events?after="+historyKey),"events");
      if(!live()) return false;
      if(rows.length || !logLoaded) {
        rememberStories(rows);
        showHistory(rows);
        historyKey=rows.at(-1)?.id ?? historyKey;
        logLoaded=true;
        showStories(latest);
      }
      logStatus.textContent=rows.length===1000 ? "Загружаем остальные события…" : "";
      if(section()!=="log" || selectedPanel!=="log") return false;
    } while(rows.length===1000);
  }
  async function loadBrowser() {
    const pendingCursors=Array.from(runningFrames);
    const [actions,...updates]=await Promise.allSettled([
      ctx.api(path+"/browser?after="+feedKey),
      ...pendingCursors.map(cursor=>ctx.api(path+"/browser?after="+(cursor-1)+"&limit=1"))
    ]);
    if(!live()) return false;
    browserLoaded=true;
    if (actions.status === "fulfilled") {
      const items = rowsOf(actions.value,"actions");
      const hasMore=items.length===100;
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
      if (hasMore) {
        if(section()==="log" && selectedPanel==="browser") return loadBrowser();
        return false;
      }
      if(runningFrames.size) return false;
    } else throw actions.reason;
  }
  function refreshView() {
    if(!latest || !live()) return;
    if(section()==="reports") reports.update(latest);
    else if(section()==="graph") load("map",loadMap,banner);
    else if(selectedPanel==="log") load("log",loadLog,logStatus);
    else if(selectedPanel==="browser") load("browser",loadBrowser,browserError);
    else if(selectedPanel==="diff" && !diffLoaded) {
      diffLoaded=true;
      explorer(diff,ctx,{...ctx.task,run_id:runId});
    }
  }
  ctx.onView?.(refreshView);
  function submitOnKey(e) {
    if (!(e.ctrlKey || e.metaKey) || e.key !== "Enter" || e.repeat || e.isComposing || e.defaultPrevented ||
        !live() || document.querySelector("dialog[open]")) return;
    if(section()==="log" && !decisions.contains(e.target)) return;
    const form = decisions.querySelector("form"), submit = form?.querySelector("[type=submit]");
    if (!submit || submit.disabled) return;
    e.preventDefault();
    form.requestSubmit(submit);
  }
  window.addEventListener("keydown",submitOnKey);
  poll(ctx.run?.status ? ctx.run : null);
  const timer=setInterval(()=>{if(!terminal()) poll();else if(runningFrames.size) refreshView();},2300);
  return () => {clearInterval(timer);window.removeEventListener("keydown",submitOnKey);graph?.destroy?.();};
}

const ACTIONS = {finish_brief:"Завершить брифинг с открытыми вопросами",more_questions:"Разрешить ещё один раунд",stop:"Остановить запуск",register:"Зарегистрировать команду",pass:"Пропустить дальше",edit:"Редактировать",edit_accept:"Принять исправленную версию",edit_review:"Проверить исправленную версию",accept:"Принять", approve:"Согласовать", reject:"Вернуть на доработку", retry:"Повторить", resume:"Продолжить", answer:"Ответить", submit:"Отправить", rework:"Вернуть на доработку", extend:"Разрешить ещё попытки", architect:"Вернуть в Architect", review:"Отправить на проверку", skip:"Пропустить", continue:"Продолжить"};
function decisionForm(ctx,path,d,refresh,state) {
  if (d.kind==="hierarchy") return proposalView(ctx,path,d,refresh);
  const phase = state.phase;
  const info = d.details ?? {};
  const prompts = {
    hierarchy:"Примите предложенные Story или отредактируйте их состав.",
    manual_hierarchy:"Введите Epic и Story, затем утвердите иерархию.",
    gate:info.result?.decision?.route ? d.prompt : "Принять результат фазы "+(PHASE[phase] ?? phase)+"?",
    attempt_limit:"Попытки проверки исчерпаны. Как поступить с последней версией?",
    correction_limit:"Достигнут лимит исправлений. Выберите дальнейшее действие.",
    context_edit:"Проверьте контекст задачи. Можно добавить файлы проекта, ссылки и заметки.",
    offer_review:"Запустить настроенную проверку?",
    approve:"Принять общий результат всех Story?"
  };
  let prompt=info.ocr_reviews ? d.prompt : prompts[d.kind] ?? d.prompt;
  if(d.kind?.startsWith("register_")) prompt=info.script_revision
    ? "Разрешить команду «"+info.argv.join(" ")+"» в каталоге "+info.cwd+" для этого запуска?"
    : "Зарегистрировать предложенную команду проверки проекта?";
  if(d.kind?.startsWith("metric_")) prompt=`Показатель ${info.metric} равен ${info.value} и превышает порог ${info.threshold}.`;
  const box=summary("Требуется решение",[node("p",prompt)]);
  const proposal = d.kind==="quality_intervention" ? info.result : info.result?.decision;
  if (["build","verify","review"].includes(phase) && proposal?.route) {
    const route=qualityRouteLabel({...proposal,review_enabled:state.config?.phases?.review?.enabled});
    box.append(node("strong",(phase==="build"?"Судья Build · ":"Выбор агента · ")+route));
    if (proposal.reason && prompt!==proposal.reason) box.append(node("p",proposal.reason));
  }
  if (phase === "review" && state.config?.phases &&
      (["gate","manual_review","attempt_limit","correction_limit"].includes(d.kind) || d.kind?.startsWith("metric_"))) {
    box.append(node("p", reviewGuidance(state.config, state), "review-guidance"));
  }
  if (d.kind === "hierarchy" && info.generated) {
    box.append(details("Предложение Plan", info.generated));
  }
  if (d.kind === "hierarchy" && info.previous_edit) {
    box.append(details("Ваша правка до обновления", info.previous_edit));
  }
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
  if(info.routing) {
    const p=info.routing;
    box.append(node("strong",routeNames[p.route]+" · "+diagnoses[p.diagnosis]),node("p",p.reason));
    if(p.evidence.length) {
      const list=node("ul");
      for(const fact of p.evidence) list.append(node("li",fact));
      box.append(list);
    }
    const meta=comparisonText(info.comparison);
    if(meta) for(const line of meta.split("\n")) box.append(node("p",line,"mon-muted"));
    for(const [key,name] of Object.entries({expected:"Ожидалось",actual:"Получено",location:"Первое расхождение",
        reproduction:"Воспроизведение",test_gap:"Проверки",version_check:"Версии",model_evidence:"Вход и ответ модели",commit:"Исправление",new_evidence:"Новые данные",missing:"Чего не хватает"})){
      if(p[key]) box.append(node("strong",name),node("p",p[key]));
    }
    box.append(node("strong","Судья · "+(p.review==="reject"?"отклонено":p.finding_kind==="editorial"?"принято с редакторским советом":p.findings?"есть замечания":"принято")),node("p",p.feedback));
    if(p.follow_ups?.length) {
      const list=node("ul");
      for(const item of p.follow_ups) list.append(node("li",followUpLabel(item)));
      box.append(node("strong","Сопутствующие дефекты"),list);
    }
    for(const message of [...p.blockers,...(info.manual_reasons || [])]) box.append(node("p",message,"proposal-warn"));
  } else if(d.kind==="route_required") {
    box.append(node("p",info.text));
  } else if(info.ocr_reviews) {
    if(info.text) {
      const heading = "## Диагностика OCR · " + info.diagnosis + "\n";
      box.append(node("p",info.text.startsWith(heading) ? info.text.slice(heading.length).trimStart() : info.text));
    }
    for(const gap of info.gaps ?? []) box.append(node("p",gap,"proposal-warn"));
    for(const review of info.ocr_reviews) {
      const who=review.reviewer==="judge" ? "Судья" : review.reviewer;
      const verdict=review.verdict==="reject" ? "Диагноз отклонён" : review.finding_kind==="editorial" ? "Диагноз принят с редакторским советом" : review.findings ? "Есть замечания" : "Диагноз принят";
      box.append(node("strong",who+" · "+verdict));
      if(review.feedback) box.append(node("p",review.feedback));
    }
  } else {
    if(info.feedback) box.append(node("strong","Замечания проверки"),node("p",info.feedback));
    const reviewText=info.result?.text ?? info.text;
    if(reviewText) box.append(details("Текст на согласование",reviewText));
  }
  if (Object.keys(info).length) box.append(details("Данные для решения",info));
  const labels = {...ACTIONS, ...routeActions, close_case:"Закрыть без исправления", recheck_ocr:"Повторить проверку диагноза", trust_isolated:"Запомнить изолированный профиль", project_runner:"Скрипт из плана", isolated_checks:"Изолированные тесты", allow_integration:"Явно разрешить интеграционные тесты", accept_generated:"Заменить текущую версию предложением Plan"};
  if(d.kind==="ocr_decision") labels.accept="Продолжить разбор";
  if(d.kind==="quality_intervention") labels.retry=info.stage==="environment_setup" ?
    "Повторить подготовку" : "Повторить "+(PHASE[info.phase] || PHASE[phase] || "проверку");
  if(d.kind==="gate" && proposal?.route) {
    labels.accept="Подтвердить маршрут";
    labels.reject=phase==="build" ? "Оставить доработку в Build" : "Пересмотреть решение";
  }
  if(d.kind==="attempt_limit" && info.ocr_reviews) labels.accept="Принять диагноз с замечаниями";
  if(d.kind==="check_scope"){
    box.append(node("strong","Проверка · "+info.cwd),node("p","Python "+(info.python||"")+" · зависимостей "+info.dependencies+" · "+info.argv.join(" ")));
    if(info.risks?.length)box.append(node("p","Риск сетевого обращения при импорте. Изолированный запуск pytest пропустит следующие файлы: "+info.risks.join(", "),"proposal-warn"));
    box.append(node("p","Composer готовит окружение для проверок в рабочем дереве. Для установки зависимостей может потребоваться доступ к реестру пакетов."));
  }
  if(d.kind==="story_approval")labels.accept="Начать эту Story";
  labels.resolve_scope="Применить решения";
  if(info.measurement) {
    labels.replace_measurement="Заменить команду и продолжить Verify";
    labels.compare_mutations="Проверить операторы сравнения · Python unittest";
    labels.retry="Повторить после исправления окружения";
    box.append(node("strong","Команда проверки"),node("pre",JSON.stringify(info.measurement.argv)));
    if(info.completed_checks?.length)
      box.append(node("p","На текущем снимке сохранены успешные проверки · "+info.completed_checks.join(", ")));
    box.append(node("p","Замена действует в этом запуске. Результат проверки будет измерен заново."));
  }
  labels.inspect_build="Проверить файлы Build";
  labels.complete_build="Продолжить текущий Build";
  if(d.kind==="build_recovery"){
    box.append(node("strong","Build · изменено файлов: "+Object.keys(info.files).length));
    for (const path of Object.keys(info.files)) box.append(node("div",path));
    if(info.unlogged.length) box.append(node("p","Изменены вне журнала Pi: "+info.unlogged.join(", "),"proposal-warn"));
  }
  labels.inspect_tests="Проверить записанные тесты";
  labels.complete_tests="Продолжить с сохранённых файлов";
  if(d.kind==="test_recovery"){
    box.append(node("strong","Test-First · найдено "+(info.total-info.missing.length)+" из "+info.total+" функций"));
    box.append(node("p","Сверены имена функций и файлы из графа. Результат выполнения проверит Verify."));
    for (const item of info.missing) box.append(node("div",item.path+"::"+item.name,"mon-mono"));
  }
  if (info.script_revision) {
    labels.register="Разрешить в этом запуске";
    labels.reject="Отклонить команду";
  }
  if (state.revision_target && ["operation_failed","interrupted"].includes(d.kind)) {
    labels.retry = "Доработать " + state.revision_target;
    box.append(node("p", "Для доработки будут использованы предыдущая версия и замечания."
      + (phase === "enrich" ? " Повторного брифинга не будет." : "")));
  }
  if (d.kind === "workspace_changed") labels.retry = "Повторить проверки";
  if (d.kind === "manual_review") labels.pass = "Подтвердить успешную проверку";
  if (d.kind === "manual_review" && !state.config?.phases?.build?.enabled) labels.reject = "Записать замечания в отчёт";
  if (d.kind === "hierarchy" && info.generated) labels.accept = "Принять текущую версию";
  const actions = (d.actions ?? []).map(a => typeof a === "string" ? [a,labels[a] || a] : [a.action ?? a.id,a.label ?? a.action]);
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
    if(["replace_measurement","compare_mutations"].includes(action)){
      const save=node("input");
      save.type="checkbox"; save.name="save_after_success";
      inputs.append(field("Сохранить замену для следующих задач проекта после успешной проверки",save));
    }
    if(action==="investigate") {
      const note=node("textarea");
      note.name="note";
      note.maxLength=1200;
      inputs.append(field("Что ещё проверить в Enrich (необязательно)",note));
    } else if(action==="develop") {
      inputs.append(node("p",info.routing?.route==="architecture"?"Сначала будет выполнен Architect.":"Локальная правка пройдёт дальше без Architect."));
    } else if(action==="replace_measurement"){
      inputs.append(node("p","Команда запускается в рабочей папке задачи. Введите JSON-массив аргументов без секретов. Проверьте программу и параметры перед подтверждением."));
      input("argv","Команда и аргументы","textarea",JSON.stringify(info.measurement.argv,null,2));
    } else if(action==="compare_mutations"){
      inputs.append(node("p","Только для проекта с одним модулем и unittest. Composer запустит тесты на временных копиях, заменяя каждый одиночный оператор сравнения пятью альтернативами. Другие виды мутаций в этот профиль не входят."));
    } else if(action==="resolve_scope"){
      for (const [i,item] of info.items.entries()) {
        const group=node("fieldset");
        const pick=select([["","Выберите решение"],["keep","Оставить"],["drop","Исключить"]]);
        pick.name="scope_choice"; pick.required=true;
        group.append(node("legend",(i+1)+". "+item.text),
          node("p","Судья предлагает "+(item.decision==="keep"?"оставить":"исключить")+" · "+item.reason),
          field("Ваше решение",pick));
        inputs.append(group);
      }
    } else if(d.kind==="story_approval" || action==="complete_build"){
      const note=node("textarea");note.name="note";
      inputs.append(field(action==="complete_build" ? "Что осталось завершить" : "Решения по открытым вопросам этой Story",note));
    } else if(action==="project_runner") {
      const scripts=select(Object.keys(info.scripts).map(x=>[x,x]));
      scripts.name="script"; inputs.append(field("Скрипт · отдельное окружение",scripts));
    } else if(action==="allow_integration") {
      inputs.append(node("strong","Запустятся все тесты, включая внешние интеграции."));
    } else if (["answer","respond"].includes(action)) input("answer","Ответ");
    else if (["extend","attempt"].includes(action)) input("attempts","Дополнительные попытки","number",info.default_attempts ?? info.limit ?? 1);
    else if (["edit","edit_accept","edit_review"].includes(action)) input("text","Исправленный текст","textarea",info.text ?? "");
    else if (["rework","return","reject"].includes(action)) {
      const phases = info.phases ?? info.allowed_phases;
      if (Array.isArray(phases) && phases.length) {const s=select(phases.map(p=>[p,PHASE[p]??p]));s.name="phase";inputs.append(field("Фаза доработки",s));}
      if (action==="rework" && info.stories?.length) {
        const choices=node("fieldset");choices.append(node("legend","Story на доработку"));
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
    if(formData.has("save_after_success")){
      args.save_after_success=true;
      formData.delete("save_after_success");
    }
    if(choice.value==="replace_measurement"){
      try {
        args.argv=JSON.parse(formData.get("argv"));
        if(!Array.isArray(args.argv) || !args.argv.length || !args.argv.every(x=>typeof x==="string") || !args.argv[0].trim()) throw Error();
        formData.delete("argv");
      } catch {
        feedback.textContent="Укажите JSON-массив строк с именем программы и аргументами.";
        send.disabled=false;
        return;
      }
    }
    if (choice.value==="resolve_scope") {
      args.choices=formData.getAll("scope_choice");
      formData.delete("scope_choice");
    }
    for (const [key,val] of formData) if (val !== "" && key!=="story_ids") args[key]=key==="attempts"?Number(val):val;
    if (choice.value==="rework" && info.stories?.length) {
      args.story_ids=formData.getAll("story_ids");
      if (!args.story_ids.length) {feedback.textContent="Выберите хотя бы одну Story.";send.disabled=false;return;}
      args.return_phases={};
      for (const s of form.querySelectorAll("[data-story-phase]")) if (!s.disabled && s.value) args.return_phases[s.dataset.storyPhase]=s.value;
    }
    try {await ctx.api(path+"/decisions",{decision_id:d.decision_id,revision:d.revision,action:choice.value,args});feedback.textContent="Решение принято.";await refresh();}
    catch(e){problem(feedback,e);await refresh();}
    finally {send.disabled=false;}
  };
  box.append(form);return box;
}

export function explorer(root, ctx, task) {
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

const GROUPS=[["phase","Фаза"],["agent","Агент"],["story","Story"],["task","Задача"],["project","Проект"],["model","Модель"],["period","Период"]];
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
  trackFields(form);
  async function refresh() {
    const rows=await ctx.api("/tariffs");
    if(live()) history.replaceChildren(...rows.map(r=>node("li",
      r.model+" · "+r.effective_from+" · USD за 1000: ввод "+r.input_usd_per_1k+
      ", вывод "+r.output_usd_per_1k+", кеш "+r.cached_input_usd_per_1k)));
  }
  box.addEventListener("toggle",()=>{if(box.open) refresh().catch(e=>problem(feedback,e));});
  form.addEventListener("submit",async e=>{
    e.preventDefault();save.disabled=true;
    for (const input of Object.values(fields)) input.disabled=true;
    try {
      const payload=Object.fromEntries(Object.entries(fields).map(([k,v])=>[k,v.value.trim()]));
      if(!payload.cached_input_usd_per_1k)delete payload.cached_input_usd_per_1k;
      await ctx.api("/tariffs",payload);
      trackFields(form);
      if(live()){feedback.textContent="Тариф сохранён.";await Promise.all([refresh(),reload()]);}
    } catch(error){if(live())problem(feedback,error);}
    finally{
      save.disabled=false;
      for (const input of Object.values(fields)) input.disabled=false;
    }
  });
  box.append(form,feedback,history);return box;
}
function usageCharts(data, rows) {
  const charts = group("usage-charts");
  function chart(key, title, total, series, note) {
    const panel = node("section", undefined, "usage-chart");
    panel.dataset.chart = key;
    panel.setAttribute("aria-label", title);
    panel.append(node("h3", title), node("strong", total));
    const list = node("ul");
    const max = series.reduce((max, row) => Math.max(max, row.value), 0);
    for (const {label, value, text} of series) {
      const row = node("li"), track = node("div", undefined, "usage-track");
      const fill = node("span");
      fill.style.width = (max ? 100 * value / max : 0) + "%";
      track.setAttribute("aria-hidden", "true");
      track.append(fill);
      row.append(node("span", label), node("b", text), track);
      list.append(row);
    }
    if (series.length) panel.append(list);
    panel.append(message(note));
    charts.append(panel);
  }
  const total = data.total;
  const tokens = row => row.input_tokens + row.output_tokens;
  const tokenText = row => {
    if (!row.calls) return "—";
    const unknown = row.unknown_input_calls || row.unknown_output_calls;
    if (unknown && !tokens(row)) return "—";
    return (unknown ? "≥ " : "") + tokens(row).toLocaleString("ru-RU");
  };
  const cost = row => {
    if (!row.calls || (!row.cost_complete && !Number(row.known_cost_usd))) return "—";
    return "$" + row.known_cost_usd;
  };
  chart("tokens", "Токены", tokenText(total),
    rows.map(row => ({label:row.label, value:tokens(row), text:tokenText(row)})),
    !total.calls ? "Появятся после первого вызова агента." :
      total.unknown_input_calls || total.unknown_output_calls ? "Часть данных о токенах недоступна." : "Входные и выходные токены вместе.");
  chart("cost", total.cost_complete ? "Стоимость" : "Известная стоимость", cost(total),
    rows.map(row => ({label:row.label, value:Number(row.known_cost_usd), text:cost(row)})),
    !total.calls ? "Для расчёта нужны вызовы и тарифы моделей." :
      total.cost_complete ? "По тарифам на момент вызова." : "Для части вызовов нет тарифа или данных о токенах.");
  const returns = Object.entries(data.returns ?? {});
  const count = returns.reduce((sum, [,n]) => sum + n, 0);
  chart("returns", "Возвраты на доработку", returns.length ? String(count) : "—",
    returns.map(([phase, n]) => ({label:PHASE[phase] ?? phase, value:n, text:n})),
    "По исходной фазе. Повторы той же фазы не учитываются.");
  return charts;
}

function analytics(root,ctx,live) {
  const scope=select([["","Весь проект"]]);
  if(ctx.taskId) scope.add(new Option(ctx.taskId,ctx.taskId,true,true));
  ctx.api("/projects/"+enc(ctx.projectId)+"/tasks").then(tasks=>{
    if (!live()) return;
    for (const task of tasks) if(task.id!==ctx.taskId) scope.add(new Option(task.id,task.id));
  }).catch(e=>{if(live()) problem(err,e);});
  const by=select(GROUPS), period=select([["day","День"],["week","Неделя с понедельника"],["month","Месяц"]]);
  const start=node("input"),end=node("input");start.type=end.type="date";
  const controls=group("mon-controls",field("Область",scope),field("Группировка",by),field("Период",period),field("С даты",start),field("До даты, исключая",end));
  const err=status(),body=group("mon-results");
  root.append(controls,err,body);
  let request=0;
  async function load() {
    const current=++request;
    period.disabled = by.value !== "period";
    if (start.value && end.value && start.value>=end.value) {err.textContent="Конец интервала должен быть позже начала.";body.replaceChildren();return;}
    const q=new URLSearchParams({project_id:ctx.projectId,group_by:by.value,period:period.value,include_returns:"1"});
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
        const price = !r.cost_complete && !Number(r.known_cost_usd) ? "—" : r.known_cost_usd;
        const values=[label,r.calls,tokens(r.input_tokens,r.unknown_input_calls),tokens(r.output_tokens,r.unknown_output_calls),price+(r.cost_complete===false?" · неполная стоимость":"")];
        values.forEach((v,i)=>el.append(node(i?"td":"th",v)));
        return el;
      }
      const rows = (data.groups ?? []).map(r => {
        const label=by.value==="phase"?PHASE[r.key] ?? r.key:r.key;
        const fallback=by.value==="model"?"Модель неизвестна":by.value==="story"?"Общие фазы":"Не указано";
        return {...r, label:[r.task_id,label ?? fallback].filter(Boolean).join(" · ")};
      });
      body.append(usageCharts(data, rows));
      for (const r of rows) tbody.append(row(r.label, r));
      table.append(tbody);const foot=node("tfoot");foot.append(row("Итого",data.total ?? {}));table.append(foot);
      if (data.total?.calls) body.append(group("mon-tablewrap",table));
      else body.append(message("В этом срезе ещё нет завершённых вызовов."));
    } catch(e){if(live() && current===request) {body.replaceChildren();problem(err,e,load);}}
  }
  root.append(tariffEditor(ctx,live,load));
  controls.addEventListener("change",load);load();
}

function hierarchy(root,ctx,live,approvePlan=null) {
  root.append(node("h2","Epic и Story"));
  if(!ctx.task) {root.append(message("Выберите задачу для редактирования её иерархии."));return;}
  const path="/tasks/"+enc(idOf(ctx.task))+"/hierarchy", err=status(), body=group("mon-hierarchy");
  root.append(err,body);let version,epics=[],accepted=[],draft=false,busy=false;
  function edit(parent,data,key,title,long=false) {
    const control=node(long?"textarea":"input");control.value=data[key] ?? "";
    control.oninput=()=>{data[key]=control.value;};parent.append(field(title,control));
  }
  async function mutate(action) {
    if(ctx.demo && action==="propose") {
      err.textContent="Предложение агента доступно в локальной сессии. В демо можно добавить Epic и Story вручную.";
      return;
    }
    if(busy)return;
    if(["propose","discard"].includes(action) && hasDraft(root) && !await confirmDiscard(document.body)) return;
    busy=true;
    const elements=Array.from(body.querySelectorAll("button,input,textarea"));elements.forEach(e=>e.disabled=true);
    try{
      if (approvePlan && action === "accept") {
        if (!epics.some(epic => epic.stories.length)) throw Error("Добавьте хотя бы одну Story для продолжения Plan.");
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
    const snapshot = JSON.stringify(epics);
    trackDraft(body, () => JSON.stringify(epics) !== snapshot);
  }
  async function removeNode(list, index, isEpic) {
    const entry = list[index];
    const title = isEpic ? "Удалить Epic вместе со всеми его Story?" : "Удалить Story?";
    if (await confirmAction(document.body, title, entry.title || entry.id, "Удалить")) {
      list.splice(index, 1);
      draw();
    }
  }
  function draw(){
    body.replaceChildren();
    const actions=group("mon-controls");
    if(!approvePlan) actions.append(button("Предложить разбиение",()=>mutate("propose")));
    actions.append(button("Добавить Epic",()=>{epics.push({id:"",title:"",description:"",stories:[]});draw();body.querySelector(".mon-epic:last-of-type input")?.focus();}));
    body.append(actions);
    if(!epics.length)body.append(message(approvePlan ? "Добавьте Epic и его Story." :
      "Иерархия пуста. Добавьте Epic вручную или запросите предложение по промпту задачи."));
    epics.forEach((epic,idx)=>{
      const box=node("fieldset",undefined,"mon-epic");box.append(node("legend","Epic "+(idx+1)));
      const head=group("mon-controls");edit(head,epic,"id","ID Epic");edit(head,epic,"title","Название Epic");box.append(head);
      edit(box,epic,"description","Описание Epic",true);
      epic.stories??=[];
      const storyCards = group("mon-story-cards");
      box.append(storyCards);
      epic.stories.forEach((story,j)=>{
        const inner=node("fieldset",undefined,"mon-story");inner.append(node("legend","Story "+(j+1)));
        const line=group("mon-controls");edit(line,story,"id","ID Story");edit(line,story,"title","Название Story");inner.append(line);
        edit(inner,story,"description","Постановка Story",true);
        inner.append(button("Убрать Story",()=>removeNode(epic.stories,j,false)));storyCards.append(inner);
      });
      box.append(group("mon-controls",button("Добавить Story",()=>{epic.stories.push({id:"",title:"",description:""});draw();}),
        button("Убрать Epic",()=>removeNode(epics,idx,true))));body.append(box);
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
  async function load(){
    if(hasDraft(root) && !await confirmDiscard(document.body)) return;
    try{const result=await ctx.api(path);if(live())display(result);}catch(e){if(live())problem(err,e,load);}
  }
  load();
}

export function mountMonitor(container,ctx) {
  const root=group("wf-monitor");container.replaceChildren(root);let active=true;
  const live=()=>active && container.contains(root);
  const fn={command:monitor,monitor,analytics,hierarchy}[ctx.view] ?? monitor;
  const dispose=fn(root,ctx,live);
  return ()=>{active=false;dispose?.();};
}




