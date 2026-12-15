import {roleNames,isEnabled} from "./transition-plan.js";

function node(tag, text, cls) {
  const el = document.createElement(tag);
  if (text != null) el.textContent = text;
  if (cls) el.className = cls;
  return el;
}

// Field descriptions, never invented output from a run.
const planSections = {
  "plan.md":["Изменения в порядке выполнения","Целевые файлы","Критерии приёмки и проверки"],
  bmad:["Цель продукта, ограничения и архитектурные решения","Epic и независимо проверяемые Story","Критерии приёмки, задачи, зависимости и проверки каждой Story"],
  openspec:["Предложение об изменении","Проектные решения","Изменения требований и сценарии WHEN / THEN","Список задач в порядке выполнения"],
  speckit:["Принципы проекта, сценарии и требования","Исследование, модели данных и контракты","Реализация и независимые тесты по Story"],
  superpowers:["Цель, архитектура и стек","Небольшие задачи с указанием файлов","Падающий тест, минимальное изменение, команда проверки и ожидаемый результат"],
};

function outputs(config, id) {
  const s = config.phases[id].settings;
  const items = [];
  const add = (name,title,fields) => items.push({name,title,fields});
  const tests = () => add("test_design.md","Реализованные тесты",["Описание сценариев и проверок","Список новых и изменённых тестовых файлов"]);
  switch (id) {
    case "enrich": {
      const fields = ["Постановка задачи"];
      if (s.use_glossary) fields.push("Глоссарий проекта, если заполнен");
      if (s.briefing) fields.push(s.respondent === "human" ? "Вопросы и ответы пользователя" : "Вопросы и ответы группы агентов");
      if (s.use_kb) fields.push("Правила из базы знаний, если есть");
      if (s.code_research) fields.push("Исследование кода · пути, символы, зоны DDD и открытые вопросы");
      if (s.enrichment === "human_edit") fields.push("Правки пользователя перед передачей");
      add("context_pack.md","Контекст задачи",fields);
      if (s.briefing) add("brief.md","Брифинг",fields.slice(0,s.use_glossary ? 3 : 2));
      break;
    }
    case "architect":
      add("architecture.md","Техническое решение",["Проектное решение в Markdown с учётом задачи и кода",...(s.mermaid ? ["Диаграмма Mermaid"] : [])]);
      break;
    case "plan":
      add("plan.md","План работ · "+s.engine,planSections[s.engine]);
      if (s.decomposition_mode === "manual" || s.auto_slice) add(null,"Декомпозиция",["Epic и Story хранятся в иерархии задачи."]);
      break;
    case "test_first":
      if (s.cfg) add("test_paths.md","Схема тестирования",["Граф Mermaid с ветвлениями и проверяемыми путями"]);
      tests();
      break;
    case "build":
      add("implementation.md","Результат реализации",["Ответ исполнителя · статус, описание работы и подтверждение уже выполненных изменений"]);
      add("changes.json","Классификация изменений",["changed_paths · изменённые файлы","core_changed · затронуто ядро","contract_changed · изменён контракт","status, evidence · если задача уже выполнена"]);
      break;
    case "verify":
      add("verify.json","Результаты проверок",["checks · "+(s.checks.join(", ") || "нет команд"),"defect, feedback · ошибки и замечания","coverage, metrics · покрытие и метрики","scanner_signals · сигналы сканеров"]);
      if (s.post_code && !config.phases.test_first.enabled) tests();
      break;
    case "review":
      add("review.json","Заключение Review",["verdict, defect, feedback · решение и обоснование",
        "judgments · "+([...s.roles,...(s.adversarial && s.roles.length ? ["adversarial"] : [])].map(k=>roleNames[k]||k).join(", ") || "без агентов"),
        "confirmed_security, dismissed_security · замечания безопасности","thresholds · оценка по порогам",
        ...(!config.phases.build.enabled ? ["scope · project"] : [])]);
      break;
    case "approve":
      add(null,"Решение о приёмке",["Принять работу или вернуть на доработку","Решение сохраняется в журнале запуска. Отдельный файл не создаётся."]);
  }
  return items;
}

export function mountPhaseOutput({api,taskId,draft}) {
  const panel = node("section",null,"phase-output");
  panel.setAttribute("aria-label","Результат фазы");
  const title = node("div",null,"output-title"), content = node("div",null,"context-content");
  const head = node("div",null,"output-heading");
  const back = node("button","К запросу ↑");
  back.type = "button";
  head.append(title,back);
  panel.append(head,content);
  panel.hidden = true;
  let revision = 0, rid = "", phase, timer;
  function render(items,files,actual,notes) {
    const count = items.filter(item=>item.name).length;
    title.textContent = (actual ? "Результат запуска" : "Ожидаемый результат") + (count ? " · "+count : "");
    const initial = !content.children.length;
    const opened = new Set([...content.querySelectorAll("details[open]")].map(d=>d.dataset.artifact));
    content.replaceChildren();
    for (const item of items) {
      const row = node("details",null,"context-output");
      const summary = node("summary");
      const label = node("span",item.name || item.title);
      if (item.name) label.append(node("small",item.title));
      summary.append(node("span",item.story_id || (item.name?.endsWith(".json") ? "{}" : item.name ? "MD" : "✓"),"artifact-type"),label);
      row.append(summary);
      if (item.fields?.length) {
        const list = node("ul");
        for (const field of item.fields) list.append(node("li",field));
        row.append(list);
      }
      if (files[item.name]) row.append(node("pre",files[item.name]));
      row.dataset.artifact = item.name || item.title;
      row.open = initial ? !actual && count <= 1 : opened.has(row.dataset.artifact);
      if (item.path) {
        row.open = false;
        const body = node("pre","Загрузка…");
        row.append(body);
        const url = "/runs/"+encodeURIComponent(rid)+"/artifact?path="+encodeURIComponent(item.path);
        row.addEventListener("toggle",async()=>{
          if (!row.open || body.dataset.loaded) return;
          try {
            const data = await api(url);
            body.textContent = data.content;
            body.dataset.loaded = "true";
          } catch (e) {body.textContent = e.message;}
        });
      }
      content.append(row);
    }
    if (!items.length) content.append(node("p","Сохранённых результатов этой фазы пока нет."));
    for (const note of notes) content.append(node("p",note,"context-note"));
  }
  async function update() {
    const id = ++revision;
    const config = draft();
    title.textContent = rid ? "Результат запуска" : "Ожидаемый результат";
    try {
      if (rid) {
        const path = "/runs/"+encodeURIComponent(rid);
        const state = await api(path);
        if (id !== revision) return;
        const names = isEnabled(state.config.phases,phase) ? outputs(state.config,phase) : [];
        const items = state.artifacts.filter(a=>names.some(n=>n.name===a.name))
          .map(a=>({...a,title:names.find(n=>n.name===a.name).title}));
        if (phase === "approve") {
          let after = 0;
          const events = [];
          while (true) {
            const page = await api(path+"/events?after="+after);
            if (id !== revision) return;
            events.push(...page.filter(e=>e.phase===phase && e.kind==="decision"));
            if (page.length < 1000) break;
            after = page.at(-1).id;
          }
          for (const e of events) {
            items.push({title:"Решение о приёмке",fields:[e.payload.action==="accept"?"Принято":"Возвращено на доработку"]});
          }
        }
        render(items,{},true,[]);
        return;
      }
      if (!isEnabled(config.phases,phase)) {
        content.textContent = "Фаза выключена и не создаёт результатов.";
        return;
      }
      const sample = phase==="enrich" ? await api("/tasks/"+encodeURIComponent(taskId)+"/context",
        {source:phase,target:phase,scenario:"success",config,output:true}) : {files:{},notes:[]};
      if (id !== revision) return;
      render(outputs(config,phase),sample.files,false,sample.notes);
    } catch (e) {if (id === revision) content.textContent = e.message;}
  }
  return {panel,back,
    show(key,runId) {
      clearTimeout(timer);
      phase = key;
      rid = runId;
      panel.hidden = false;
      content.replaceChildren();
      update();
    },
    refresh() {
      if (panel.hidden || rid) return;
      revision++;
      clearTimeout(timer);
      timer = setTimeout(update,120);
    },
    close() {
      revision++;
      clearTimeout(timer);
      panel.hidden = true;
      content.replaceChildren();
    },
  };
}
