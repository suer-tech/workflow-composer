import {roleNames,isEnabled,environmentPhase,environmentTitle} from "./transition-plan.js";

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

function outputs(config, id, routing=false, diagnosis=false) {
  const s = config.phases[id].settings;
  const items = [];
  const add = (name,title,fields) => items.push({name,title,fields});
  const tests = () => add("test_design.md","Реализованные тесты",["Описание сценариев и проверок","Список новых и изменённых тестовых файлов"]);
  if (id===environmentPhase(config.phases)) {
    add("environment.json",environmentTitle,["Профиль и источники зависимостей","Проверки Verify и доступность команд","Установленные пакеты и ограничения"]);
    add("environment-*.log","Сбор тестов",["Вывод команды сбора тестов при наличии"]);
  }
  switch (id) {
    case "enrich": {
      const fields = ["Постановка задачи"];
      if (s.use_glossary) fields.push("Глоссарий проекта, если заполнен");
      if (s.ocr_agent) fields.push("Диагностика по уведомлению OCR и доказательства причины");
      if (s.briefing) fields.push(s.respondent === "human" ? "Вопросы и ответы пользователя" : "Вопросы и ответы группы агентов");
      if (s.use_kb) fields.push("Требования, фактическое поведение и рекомендации по задаче со ссылками на источники");
      if (s.code_research) fields.push("Исследование кода · пути, символы, зоны DDD и открытые вопросы");
      if (s.code_research || (s.cause_analysis && s.cause_analysis!=="off"))
        fields.push("Для инцидента · схема пути данных, первая потеря информации и варианты исправления у источника");
      if (s.cause_analysis && s.cause_analysis!=="off") {
        fields.push("Причинная цепочка, альтернативы, границы исправления, проверка и маршрут");
        add("research.md","Исследование кода",["Факты, гипотезы и ссылки на код"]);
        if (s.cause_analysis==="independent") add("independent.md","Независимый разбор",["Отдельная сессия до основного диагноза"]);
      }
      if (s.enrichment === "human_edit") fields.push("Правки пользователя перед передачей");
      add("context_pack.md","Контекст задачи",fields);
      if (diagnosis && s.ocr_agent) add("diagnosis.md","Диагностика",["Вердикт и обоснование","Факты и ограничения"]);
      if (routing) add("route.md","Выбор маршрута",["Диагноз и факты","Решение судьи и ограничения","Согласованный следующий шаг"]);
      if (s.briefing) add("brief.md","Брифинг",fields.slice(0,s.use_glossary ? 3 : 2));
      break;
    }
    case "architect":
      add("architecture.md","Техническое решение",["Проектное решение в Markdown с учётом задачи и кода",...(s.mermaid ? ["Диаграмма Mermaid"] : [])]);
      break;
    case "plan":
      add("plan.md", "План реализации · "+s.engine,planSections[s.engine]);
      if (s.decomposition_mode === "manual" || s.auto_slice) add(null,"Разбиение на Epic и Story",["Epic и Story хранятся в иерархии задачи."]);
      break;
    case "test_first":
      if (s.cfg) add("test_paths.md","Карта ветвлений",["Исходные сценарии, условия и ожидаемые результаты до Build"]);
      tests();
      break;
    case "build":
      add("implementation.md","Результат реализации",["Ответ исполнителя · статус, описание работы и подтверждение уже выполненных изменений"]);
      add("changes.json","Классификация изменений",["changed_paths · изменённые файлы","core_changed · затронуто ядро","contract_changed · изменён контракт","status, evidence · если задача уже выполнена"]);
      break;
    case "verify":
      if (s.update_map) add("test_paths.md","Карта ветвлений",["Одна карта Story от Test-First до Review","Переходы по коду, тесты, доступные замеры и пробелы","Предыдущие версии сохраняются в журнале Story"]);
      if (s.post_code && !config.phases.test_first.enabled) tests();
      if (s.checks.some(c=>["test","lint"].includes(c))) {
        add("impact.json","Карта зависимостей",["Изменённые файлы Story, импорты и места использования до и после правок"]);
        add("check-scope.json","Охват проверок",["Для поддерживаемых команд агент выбирает тесты и файлы для линтера и объясняет выбор."]);
      }
      if (s.incident_replay) add("incident-replay.md","Воспроизведение инцидента",["Сопоставление исходного случая и результата исправления","Изменившиеся поля, причины сверки и ограничения"]);
      add("verify.json","Результаты проверок",["checks · "+(s.checks.join(", ") || "нет команд"),"coverage, metrics · покрытие и метрики","scanner_signals · сигналы сканеров"]);
      if (s.checks.length) add("verify-check-*.log","Вывод команд",["Логи команд с непустым выводом"]);
      add("verify-decision.json","Решение исполнителя",["route · следующий шаг","reason · обоснование по результатам проверок"]);
      break;
    case "review":
      add("review.json","Заключение Review",["verdict, defect, feedback · решение и обоснование",
        ...(config.phases.build.enabled ? ["При замечаниях · выбранный маршрут и обоснование исполнителя"] : []),
        "judgments · "+([...s.roles,...(s.adversarial && s.roles.length ? ["adversarial"] : [])].map(k=>roleNames[k]||k).join(", ") || "без агентов"),
        "confirmed_security, dismissed_security · замечания безопасности","thresholds · оценка по порогам",
        ...(!config.phases.build.enabled ? ["scope · project"] : [])]);
      break;
    case "approve":
      add("approval.json","Решение о приёмке",["Решение, рекомендации, комментарий и версия кода","При возврате — выбранные Story и фазы доработки."]);
  }
  return items;
}

export function mountPhaseOutput({api,taskId,projectPath,draft,hasRoute}) {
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
      summary.append(node("span",item.story_id || (item.name?.endsWith(".json") ? "{}" : item.name?.endsWith(".log") ? "LOG" : item.name ? "MD" : "✓"),"artifact-type"),label);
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
        const names = isEnabled(state.config.phases,phase) ? outputs(state.config,phase,state.routing || hasRoute?.(),state.artifacts.some(a=>a.name==="diagnosis.md")) : [];
        const items = state.artifacts.flatMap(a=>{
          const schema=names.find(n=>n.name===a.name ||
            (n.name?.endsWith("*.log") && a.name.startsWith(n.name.slice(0,-5)) && a.name.endsWith(".log")));
          return schema ? [{...a,title:schema.title}] : [];
        });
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
      const sample = phase==="enrich" ? await api((projectPath || "/tasks/"+encodeURIComponent(taskId))+"/context",
        {source:phase,target:phase,scenario:"success",config,output:true}) : {files:{},notes:[]};
      if (id !== revision) return;
      render(outputs(config,phase,hasRoute?.(),sample.files["diagnosis.md"]),sample.files,false,sample.notes);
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
