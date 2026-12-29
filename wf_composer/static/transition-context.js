import {modelLabel} from "./text-format.js";
import {estimate, requestUsage, documentDelivery} from "./context-usage.js";
import {mountPhaseOutput} from "./phase-output.js";
import {phaseNames, roleNames, planTransition, environmentTitle} from "./transition-plan.js";

function node(tag, text, cls) {
  const item = document.createElement(tag);
  if (text != null) item.textContent = text;
  if (cls) item.className = cls;
  return item;
}

function control(text, action) {
  const item = node("button", text);
  item.type = "button";
  item.onclick = action;
  return item;
}

const nameOf = key => Object.hasOwn(phaseNames,key) ? phaseNames[key] : key;
const roleOf = key => Object.hasOwn(roleNames,key) ? roleNames[key] : key;
const number = n => n.toLocaleString("ru-RU");


function* placeholdersIn(text) {
  let start=0;
  while ((start=text.indexOf("⟨",start))!==-1) {
    const end=text.indexOf("⟩",start+1);
    if (end===-1) break;
    start=text.lastIndexOf("⟨",end);
    if (end>start+1 && !text.slice(start,end).includes("\n")) yield [start,end+1];
    start=end+1;
  }
}

function textPreview(text, preview) {
  const pre = node("pre");
  let offset=0;
  if (preview) for (const [start,end] of placeholdersIn(text)) {
    pre.append(text.slice(offset,start),node("mark",text.slice(start,end)));
    offset=end;
  }
  pre.append(text.slice(offset));
  return pre;
}

function picker(label, onSelect) {
  const select = node("select");
  select.setAttribute("aria-label",label);
  select.addEventListener("change", () => onSelect(select.value));
  return {select, set(entries, value, always = false) {
    select.hidden = !entries.length || (!always && entries.length < 2);
    select.replaceChildren(...entries.map(([key,caption]) => new Option(caption,key)));
    select.value = value ?? "";
    select.title = select.selectedOptions[0]?.textContent || label;
  }};
}

function overlaps(parts) {
  const texts = parts.map(p => {
    const text=p.text.trim();
    const prefix=["Task: ","Current story: ","Story:\n"].find(key=>text.startsWith(key));
    return prefix ? text.slice(prefix.length) : text;
  });
  return texts.map((text,i)=>texts.flatMap((other,j) =>
    i!==j && (other.length >= 16 || parts[j].label === "Задача" && other.length > 0) && text.length > other.length && text.includes(other) ? [parts[j].label] : []));
}

// Only split the matching user message into parts. Keep each history
// message and tool result in its original position and role.
export function requestBlocks(data, turn) {
  const {pi} = data;
  if (pi?.turns?.[turn]) return pi.turns[turn].map(i => pi.blocks[i]);
  const blocks = [{role:"user",text:data.prompt}];
  if (data.cli?.blocks) blocks.unshift(...data.cli.blocks);
  if (pi?.system) blocks.unshift({role:"system",text:pi.system});
  if (pi?.definitions?.length) blocks.push({role:"tools",text:JSON.stringify(pi.definitions,null,2)});
  return blocks;
}

export function systemSections(text) {
  const sections = [];
  const names = {project_context:"Правила проекта · AGENTS", addendum:"Инструкции Workflow Composer", model:"Модель и рабочая папка"};
  let pos = 0, label = "Инструкции Pi";
  let cursor=0;
  while ((cursor=text.indexOf("<",cursor))!==-1) {
    const start=cursor++;
    const name=Object.keys(names).find(key=>text.startsWith(key+">\n",cursor));
    if (!name) continue;
    if (start>pos) sections.push({label,text:text.slice(pos,start)});
    pos=start;
    label=names[name];
    if (name==="project_context") {
      const header=text.slice(pos,pos+200);
      const file=["AGENTS.md","AGENTS.override.md"].find(path=>header.includes('<project_instructions path="'+path+'">'));
      if (file) label="Правила проекта · "+file;
    }
  }
  sections.push({label,text:text.slice(pos)});
  return sections;
}

function blockSummary(role,text) {
  if (role === "tools") {
    const schemas = JSON.parse(text).flatMap(tool => tool.functionDeclarations ?? [tool]);
    return schemas.map(tool => tool.function?.name || tool.name || tool.type).filter(Boolean).join(", ") || "JSON";
  }
  if (role === "parameters") return Object.keys(JSON.parse(text)).join(", ");
  return text.trim().split("\n",1)[0].slice(0,110);
}

const blockNames = {user:"Данные пользователя", assistant:"Ответ модели", tool:"Результат инструмента",
  source:"Источник схем", tools:"Схемы инструментов", parameters:"Параметры запроса", system:"Системные инструкции", developer:"Инструкции разработчика"};

export function mountTransitionContext({api, hasRoute, taskId, projectPath, runs, demo, modelWindow, draft, pending, onSelectStory, onChange, onClose}) {
  const panel = node("aside",null,"transition-context");
  panel.setAttribute("aria-label","Контекст перехода");
  const output = mountPhaseOutput({api,taskId,projectPath,draft,hasRoute});
  panel.hidden = true;
  const path = projectPath || "/tasks/" + encodeURIComponent(taskId);
  let generation = 0, timer, source, storyTree, runId = "", callId, current, view = "parts", run;
  let callCount = 0, lastCallStatus;
  let opened;
  const options = {};
  const head = node("header"), title = node("strong","Контекст");
  const mode = picker("Источник контекста", value => {
    runId = value; callId = null; output.show(source,runId); update();
  });
  const scenario = picker("Сценарий перехода", value => {
    options.scenario = value; options.reviewer = null; update();
  });
  const story = picker("Story для запроса", value => {
    options.storyId = value;
    onSelectStory?.(value);
    update();
  });
  const agent = picker("Получатель запроса", value => {options.reviewer = value; update();});
  const call = picker("Вызов модели", value => {callId = value; update();});
  const turn = picker("Запрос Pi", value => {
    if (current) { opened = null; selectTurn(Number(value)); }
  });
  const badge = node("span",null,"context-phase");
  const pathLine = node("div",null,"context-route");
  const filters = node("div",null,"context-filters");
  const budget = node("div");
  budget.hidden = true;
  const meta = node("div",null,"context-meta");
  const tabs = node("div",null,"context-tabs");
  const listTab = control("Состав", () => switchView("parts"));
  const textTab = control("Текст запроса", () => switchView("text"));
  const copy = control("Копировать", async () => {
    const text = current?.text;
    if (!text) return;
    try {
      await navigator.clipboard.writeText(text);
      copy.textContent = "Скопировано";
      setTimeout(() => {copy.textContent = "Копировать";},1800);
    } catch {
      switchView("text");
      const range = document.createRange();
      range.selectNodeContents(content.querySelector("pre"));
      const selection = window.getSelection();
      selection.removeAllRanges(); selection.addRange(range);
      status.textContent = "Текст выделен. Нажмите Ctrl+C или ⌘C.";
    }
  });
  const content = node("div",null,"context-content request-content");
  const status = node("div",null,"context-notice");
  status.setAttribute("role","status");
  const collapse = control("›", onClose);
  collapse.className = "context-close";
  collapse.setAttribute("aria-label","Свернуть контекст");
  collapse.title = "Свернуть контекст";
  head.append(title,badge,mode.select,collapse);
  filters.append(scenario.select,story.select,agent.select,call.select,turn.select);
  function jumpTo(target) {
    target.scrollIntoView({block:"start",inline:"nearest"});
    target.focus({preventScroll:true});
  }
  head.tabIndex = -1;
  output.panel.tabIndex = -1;
  const jump = control("Результат ↓",()=>jumpTo(output.panel));
  jump.className = "context-jump";
  output.back.onclick = ()=>jumpTo(head);
  tabs.append(listTab,textTab,jump,copy);
  panel.append(head,pathLine,filters,meta,budget,tabs,content,status,output.panel);

  function setExcluded(key, disabled) {
    const phase = draft().phases[source];
    const {recipient} = current.assembly;
    const prefs = phase.input_exclusions ??= {};
    const excluded = new Set(prefs[recipient] ?? []);
    if (!key) excluded.clear();
    else if (disabled) excluded.add(key);
    else excluded.delete(key);
    if (excluded.size) prefs[recipient] = [...excluded];
    else delete prefs[recipient];
    if (!Object.keys(prefs).length) delete phase.input_exclusions;
    onChange();
  }

  function renderParts(parts) {
    const assembly = runId ? null : current.assembly;
    const rows = assembly?.rows || parts.map((p,index)=>({...p,index}));
    const repeats = overlaps(parts);
    const seen = new Set();
    const removed = [];
    const preview = rows.find(r=>r.index != null && r.key === "feedback");
    for (const item of rows) {
      const {key,label,index,duplicate,disabled} = item;
      if (duplicate != null) removed.push(label + " = " + parts[duplicate].label);
      if (key && seen.has(key)) continue;
      if (key) seen.add(key);
      const wrap = node("div",null,"assembly-row");
      if (assembly && key) {
        const check = node("input");
        check.type = "checkbox";
        check.checked = !disabled;
        check.setAttribute("aria-label","Включить · " + label);
        check.addEventListener("change",()=>setExcluded(key,!check.checked));
        wrap.append(check);
      } else if (assembly) {
        const lock = node("span","","assembly-lock");
        lock.title = "Обязательная часть запроса";
        lock.setAttribute("aria-label",lock.title);
        wrap.append(lock);
      }
      if (index == null) {
        const note = duplicate != null ? "Совпадает с «"+parts[duplicate].label+"»" :
          disabled ? "Исключено" : key === "feedback" ? "При возврате" : "Если задана";
        const hint = node("span",label);
        hint.append(node("small",note));
        wrap.classList.add("assembly-inactive");
        wrap.append(hint);
      } else {
        const p = parts[index];
        const row = node("details");
        const summary = node("summary");
        const caption = node("span",p.label);
        if (p.source && p.source !== p.label) caption.append(node("small",nameOf(p.source)));
        if (item.contains_task) caption.append(node("small","Текст задачи остался внутри блока","context-repeat"));
        for (const match of repeats[index]) {
          const flag = node("small","Содержит «"+match+"»","context-repeat");
          flag.title = "Частичное совпадение. Блок содержит дополнительные данные и сохранён целиком.";
          caption.append(flag);
        }
        summary.append(node("span",String(index+1).padStart(2,"0"),"context-order"),caption,
          node("span","≈ " + number(estimate(p.before + p.text)) + " ток.","context-cost"));
        row.append(summary,textPreview(p.text,!runId));
        row.open = opened ? opened.has(label) : item === preview;
        row.dataset.label = label;
        wrap.append(row);
      }
      content.append(wrap);
    }
    if (removed.length) content.append(node("p","Полные дубли исключены · "+removed.join(" · "),"context-note context-duplicates"));
    if (assembly) {
      const reset = control("Восстановить стандартный состав",()=>setExcluded(null));
      reset.className = "assembly-reset";
      reset.disabled = !draft().phases[source].input_exclusions?.[assembly.recipient]?.length;
      content.append(reset);
    }
  }

  content.addEventListener("toggle", event => {
    if (!event.target.dataset.label) return;
    opened = new Set([...content.querySelectorAll("details[open][data-label]")].map(d=>d.dataset.label));
  },true);

  function switchView(next) {
    view = next;
    listTab.setAttribute("aria-pressed",String(view === "parts"));
    textTab.setAttribute("aria-pressed",String(view === "text"));
    content.replaceChildren();
    if (!current) return;
    if (view === "text") {
      content.append(textPreview(current.text, !runId));
    } else {
      const {parts, excluded} = current;
      const match = current.blocks.findLastIndex(b=>b.role === "user" && b.text === current.prompt);
      current.blocks.forEach(({role,text},index) => {
        const heading = node("div",null,"context-role");
        heading.append(node("span",role.toUpperCase()),node("strong",blockNames[role]));
        content.append(heading);
        if (index === match) return renderParts(parts);
        const system = role === "system" || role === "developer";
        const sections = system && current.cli ? [{label:role === "system" ? "Базовые инструкции Codex CLI" : "Инструкции из журнала CLI",text}]
          : system ? systemSections(text) : [{label:null,text}];
        for (const [i,section] of sections.entries()) {
          const row = node("details");
          row.dataset.label = role + "-" + index + "-" + i;
          row.open = opened?.has(row.dataset.label) ?? false;
          const summary = node("summary");
          const excerpt = blockSummary(role,section.text);
          const label = node("span",section.label || excerpt,"context-section");
          if (section.label === "Инструкции Pi") label.append(node("small",excerpt));
          summary.append(node("span","", "context-tick"), label,
            node("span","≈ " + number(estimate(section.text)) + " ток.","context-cost"));
          row.append(summary,textPreview(section.text.trimEnd(),!runId));
          content.append(row);
        }
      });
      if (excluded?.length) {
        const details = node("details",null,"context-excluded");
        details.append(node("summary","Вне текста запроса · " + excluded.length),
          node("div",excluded.join(" · ")));
        content.append(details);
      }
    }
    for (const note of current.notes) content.append(node("p",note,"context-note"));
    if (current.help.length) {
      const help = node("details",null,"context-excluded context-help");
      help.append(node("summary","О предпросмотре"));
      for (const note of current.help) help.append(node("p",note,"context-note"));
      content.append(help);
    }
  }

  function selectTurn(index) {
    const blocks = requestBlocks(current,index);
    current.blocks = blocks;
    current.text = current.pi || current.cli?.blocks?.length ? blocks.map(b => "["+b.role.toUpperCase()+"]\n"+b.text).join("\n\n") : current.prompt;
    requestUsage(budget,current,blocks,index,current.previewLimit);
    copy.textContent = "Копировать";
    switchView(view);
  }

  function show(data, route, actor, notes, actual = null) {
    const text = data.parts.map(p => p.before + p.text).join("");
    current = {...data,prompt:text,help:[],notes:[...notes,...(data.notes ?? [])]};
    if (!actual) current.help.push("Настройки меняют текст текущего запроса. История сессии и доступ инструментов к файлам сохраняются.");
    if (demo) current.help.push("Демонстрационный пример. Для чтения файлов и истории запросов откройте локальный проект.");
    if (data.tools && !data.pi) current.notes.unshift("Инструменты Pi · " + data.tools.join(", "));
    const isPi = data.runtime === "pi" || !!data.pi || !!data.tools;
    if (!isPi) current.notes.push(data.cli?.blocks?.length
      ? "Инструкции из журнала Codex CLI. Полный сетевой запрос недоступен."
      : "Показано сообщение Workflow Composer. Codex CLI загружает AGENTS.md отдельно. Внутренние инструкции CLI в предпросмотр не входят.");
    if (actual && data.tools && !data.pi) current.notes.push("Для этого вызова сохранено только сообщение Workflow Composer.");
    const placeholders = !runId && (demo || !placeholdersIn(text).next().done);
    if (placeholders) current.help.unshift("В ⟨скобках⟩ отмечены данные, которые появятся при выполнении.");
    if (data.resumed && !data.pi?.turns) current.notes.push("Вызов продолжает сессию. История сессии в тексте не показана.");
    current.notes.push(...documentDelivery(data));
    if (actual?.status === "failed") current.notes.unshift("Ошибка вызова. Показан текст, переданный исполнителю.");
    pathLine.textContent = route;
    if (!actual) current.previewLimit = modelWindow?.(data.model);
    const turns = data.pi?.turns || [];
    turn.set(turns.map((_,i)=>[String(i),"Запрос Pi · "+(i+1)+" из "+turns.length]),"0");
    const params = data.parameters || {};
    const model = data.cli?.model || actual?.model || data.model;
    const effort = data.cli?.effort || data.pi?.thinking || params.thinking || "Auto";
    meta.replaceChildren(node("span", [actual && "Фактический запрос",roleOf(actor || "executor"),
      isPi ? "Pi SDK" : "Codex CLI", model && model !== "cli/default" ? modelLabel(model) : "Модель окружения"].filter(Boolean).join(" · ")),
      node("span",data.resumed ? "Продолжение сессии":"Новая сессия"));
    const settings = ["Рассуждения · " + effort, data.limits ? "Всего до "+data.limits.timeout+" с" : params.timeout && params.timeout+" с",
      (data.limits?.idle_timeout || params.idle_timeout) && "Без активности до "+(data.limits?.idle_timeout || params.idle_timeout)+" с",
      params.temperature != null && "Температура " + params.temperature,
      params.transport && "Транспорт · " + params.transport.toUpperCase(),
      params.network_retries != null && "Сетевые повторы · " + params.network_retries,
      params.iterations && "Обращений до " + params.iterations,
      params.session === "continue" && "Продолжать сессию",params.session === "fresh" && "Всегда новая сессия"];
    meta.append(node("span",settings.filter(Boolean).join(" · "),"context-parameters"));
    if (actual?.input_tokens != null) {
      const measured = node("span","Вход модели · " + number(actual.input_tokens) + " ток. за вызов");
      measured.title = "Фактические входные токены всего вызова, включая дополнительный контекст сессии.";
      meta.append(measured);
    }
    meta.hidden = tabs.hidden = false;
    copy.disabled = false;
    copy.textContent = "Копировать";
    status.textContent = "";
    selectTurn(0);
  }

  function empty(route,message) {
    current = null;
    turn.select.hidden = true;
    pathLine.textContent = route;
    content.replaceChildren();
    budget.hidden = meta.hidden = tabs.hidden = true;
    status.textContent = message;
  }

  async function loadActual(id) {
    const result = await api("/runs/" + encodeURIComponent(runId) + "/context",
      {phase:source,call_id:callId,story_id:options.storyId,incoming:!run});
    if (id !== generation) return;
    const {calls,selected,request} = result;
    callCount = calls.length;
    lastCallStatus = selected?.status;
    callId = selected?.call_id;
    const choices = calls.map((c,index) => [c.call_id,
      ["№"+(index+1),nameOf(c.phase),c.stage==="environment_setup" && environmentTitle,roleOf(c.agent),c.story_id,c.runtime === "pi" ? "Pi SDK" : c.runtime === "cli" ? "Codex CLI" : null].filter(Boolean).join(" · ")]);
    if (!selected && calls.length) choices.unshift(["","Выберите вызов запуска"]);
    call.set(choices,callId,true);
    if (!selected || !request) {
      empty(nameOf(source),selected ? "Для этого вызова текст не сохранялся." :
        calls.length ? "У этой фазы нет связанных вызовов модели." : "В этом запуске пока нет вызовов модели.");
      return;
    }
    const from = selected.after.indexOf(source);
    const route = from >= 0 ? [...selected.after.slice(from),selected.phase].map(nameOf).join(" → ") :
      "Запрос в " + nameOf(selected.phase);
    const notes = [];
    if (from < 0 && selected.phase === source && !calls.some(c=>c.after.includes(source))) {
      notes.push("После этой фазы вызовов нет. Показан запрос внутри самой фазы.");
    }
    show(request,run ? route : "Вход в " + nameOf(source),selected.agent,run ? notes : [],selected);
  }

  async function loadPreview(id) {
    const tree = storyTree || (projectPath ? {accepted:[]} : await api(path+"/hierarchy"));
    if (id !== generation) return;
    storyTree = tree;
    const stories = storyTree.accepted.flatMap(epic=>epic.stories);
    const config = draft();
    const plan = planTransition(config,source,options,stories,hasRoute?.());
    scenario.set(plan.scenarios,plan.selection,plan.gate);
    const route = "Вход в " + nameOf(source);
    story.select.hidden = agent.select.hidden = true;
    if (plan.showStory) story.set(stories.map(s=>[s.id,s.id+" · "+s.title]),plan.story?.id,true);
    if (plan.message) {
      empty(route,[plan.message,...plan.notes].join(" "));
      return;
    }
    agent.set(plan.reviewers.map(role=>[role,roleOf(role)]),plan.reviewer,plan.gate);
    const data = await api(path+"/context",{config,source:plan.from || source,target:plan.target,scenario:plan.scenario,
      step:plan.step,gate:plan.gate,reviewer:plan.reviewer,story_id:plan.story?.id,pending:pending()});
    if (id !== generation) return;
    if (data.inactive) return empty(route,data.inactive);
    const notes = plan.notes;
    show(data, "", plan.reviewer, notes);
  }

  function update(delay = 0) {
    const id = ++generation;
    clearTimeout(timer);
    if (!source) return;
    panel.setAttribute("aria-busy","true");
    if (delay && current) {
      copy.disabled = true;
    } else {
      opened = null;
      for (const picker of [scenario,story,agent,call]) picker.select.hidden = true;
      empty(nameOf(source),"Собираем контекст…");
    }
    const available = run ? [run] : runs;
    const entries = available.map(r=>[r.run_id,"Запуск · "+new Date(r.created_at).toLocaleString("ru-RU",{day:"2-digit",month:"2-digit",hour:"2-digit",minute:"2-digit"})+" · "+r.run_id.slice(0,6)]);
    if (!run) entries.unshift(["",demo ? "Пример":"Предпросмотр"]);
    mode.set(entries,runId,true);
    mode.select.disabled = entries.length === 1;
    timer = setTimeout(async () => {
      try {
        if (runId) await loadActual(id);
        else await loadPreview(id);
      } catch (error) {
        if (id !== generation) return;
        empty(nameOf(source),error.message);
        status.append(control("Повторить",()=>update()));
      } finally {
        if (id === generation) panel.removeAttribute("aria-busy");
      }
    },delay);
  }
  function close() {
    generation++; clearTimeout(timer);
    panel.hidden = true;
    output.close();
    source = null; current = null; storyTree = null;
    content.replaceChildren();
  }
  return {panel,close,
    open(phase, snapshot = null, step = null) {
      if (!phase) return close();
      if (source !== phase || run?.run_id !== snapshot?.run_id) {
        source = phase; run = snapshot; runId = run?.run_id || ""; callId = null;
        options.storyId = new URLSearchParams(location.hash.slice(1)).get("story");
        options.scenario = step==="environment_setup" || step==="update_map" || step==="incident_replay" ? step :
          phase==="verify" && draft().phases.verify.settings.update_map ? "update_map" :
          projectPath && phase==="enrich" && draft().phases.enrich.settings.ocr_agent ? "ocr_agent" : "incoming";
        options.reviewer = null;
        view = "parts"; storyTree = null; callCount = 0;
      }
      collapse.hidden = jump.hidden = !!snapshot;
      title.textContent = snapshot ? "Контекст перехода" : "Контекст";
      if (!snapshot) output.show(source,runId);
      badge.textContent = nameOf(phase);
      panel.hidden = false;
      update();
    },
    refresh() {
      if (source && !runId) { update(130); output.refresh(); }
    },
    selectStory(id, tree) {
      if (!source || (!tree && options.storyId === id)) return;
      if (tree) storyTree = tree;
      options.storyId = id;
      callId = null;
      update();
    },
    refreshRun(events) {
      if (!source || !runId || panel.getAttribute("aria-busy") === "true") return;
      const count = events.filter(e=>e.kind === "call_started").length;
      if (count !== callCount || lastCallStatus === "running") update(100);
    },
  };
}
