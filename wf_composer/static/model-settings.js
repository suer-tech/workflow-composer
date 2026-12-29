import {storyReadRequiresArtifact,storyTools} from "./story-tools.js";

const levels = {off:"Off", minimal:"Minimal", low:"Low", medium:"Medium", high:"High", xhigh:"XHigh", max:"Max"};
const recommendations = {enrich:"medium", architect:"xhigh", plan:"high", test_first:"high",
  build:"high", review:"high", verify:"medium", approve:"medium"};

function element(tag, cls, text) {
  const item = document.createElement(tag);
  if (cls) item.className = cls;
  if (text) item.textContent = text;
  return item;
}

function allowedTools(phases, id, reviewer) {
  const tools = ["read","ls","find","grep"];
  const quality = ["test_first","build","verify","review","approve"].includes(id);
  if (["build","test_first"].includes(id) ||
    (id === "verify" && phases.verify.settings.post_code && !phases.test_first.enabled)) tools.push("edit","write");
  if (phases.build.enabled && quality && (reviewer || id !== "test_first")) tools.push("project_diff");
  tools.push("read_artifact",...Object.keys(storyTools));
  if ((["test_first","build","verify","review"].includes(id) || reviewer && quality) && phases.build.enabled && phases.verify.enabled &&
    phases.verify.settings.checks.some(key => ["test","lint"].includes(key))) tools.push("run_check");
  if (phases.enrich.enabled && phases.enrich.settings.ocr_agent && (["enrich","verify","review"].includes(id) || reviewer))
    tools.push("get_processing","get_document","get_trace","get_model_calls","get_validation","get_attempts","find_similar");
  else if (phases.enrich.enabled && phases.enrich.settings.ocr_agent && ["test_first","build"].includes(id))
    tools.push("get_model_calls");
  const source = id==="architect" ? phases.architect : phases.enrich;
  if ((reviewer || ["enrich","architect","verify","review"].includes(id)) && source.enabled && source.settings.use_kb)
    tools.push("read_knowledge");
  return tools;
}

export function modelSettings({select, phases, id, recipient, role, catalog, update, opened}) {
  const phase = phases[id];
  const wrapper = element("div","model-settings");
  const pair = element("div","model-pair");
  const label = select.parentElement;
  if (!label.querySelector("span")) label.prepend(element("span",null,"Модель"));
  label.replaceWith(wrapper);
  pair.append(label);
  const advanced = element("details","model-advanced");
  const key = id + "/model/" + recipient;
  advanced.open = opened.has(key);
  advanced.addEventListener("toggle", () => {
    if (advanced.isConnected) advanced.open ? opened.add(key) : opened.delete(key);
  });
  const fields = element("div","model-fields");
  advanced.append(element("summary",null,"Дополнительные параметры"),fields);
  wrapper.append(pair,advanced);

  function save(key, value) {
    const options = {...phase.model_options?.[recipient]};
    if (value == null || value === "") delete options[key];
    else options[key] = value;
    if (Object.keys(options).length) (phase.model_options ??= {})[recipient] = options;
    else if (phase.model_options) {
      delete phase.model_options[recipient];
      if (!Object.keys(phase.model_options).length) delete phase.model_options;
    }
  }

  function field(parent, title, input) {
    const box = element("label","graph-field");
    input.setAttribute("aria-label", title + (role ? " · " + role : ""));
    box.append(element("span",null,title));
    box.append(input);
    parent.append(box);
    return input;
  }

  function refresh(reset = false) {
    const models = catalog();
    const model = select.value || (role && phase.gate.model) || models.find(m=>m.default)?.id || "cli/default";
    const caps = models.find(m=>m.id === model) || {};
    const pi = model.startsWith("pi/");
    const supported = caps.levels || [];
    select.title = select.selectedOptions[0]?.textContent || model;
    const params = phase.model_options?.[recipient] || {};
    if (reset) {
      if (!supported.includes(params.thinking)) save("thinking",null);
      if (!model.startsWith("pi/openai-codex/")) save("transport",null);
      if (!pi) {save("network_retries",null); save("idle_timeout",null);}
      if (pi && !caps.temperature) save("temperature",null);
    }
    const values = phase.model_options?.[recipient] || {};
    fields.replaceChildren();
    pair.replaceChildren(label);
    function choice(parent,key,title,options) {
      const input = field(parent,title,element("select"));
      for (const [value,name] of Object.entries(options)) input.append(new Option(name,value));
      input.value = values[key] || "";
      input.addEventListener("change",()=>{save(key,input.value); update(true);});
      return input;
    }
    const recommended = ["security","architecture","architect"].includes(recipient.split(":")[1]) ? "xhigh" : recommendations[id];
    const choices = {"":"Auto"};
    for (const level of supported) choices[level] = levels[level] || level;
    const effort = choice(pair,"thinking","Уровень рассуждений",choices);
    effort.parentElement.querySelector("span").textContent = "Рассуждения";
    effort.disabled = !supported.length;
    const hint = !supported.length ? "Для выбора уровня укажите модель с поддержкой рассуждений." :
      "Auto сохраняет настройку среды." + (supported.includes(recommended) ? " Рекомендация для этой роли — " + levels[recommended] + "." : "");
    effort.title = "Уровень рассуждений. " + hint;
    effort.parentElement.dataset.help = effort.title;
    const verifyTests=id==="verify" && !role && phase.settings.post_code && !phases.test_first.enabled;
    if (id==="verify") fields.append(element("small",null,role ? "Проверка результата начинается в новой сессии." :
      "Анализ результатов начинается в новой сессии. Исполнитель не меняет файлы при анализе."));
    if (id==="review" && !role) fields.append(element("small",null,"Анализ заключений начинается в новой сессии."));
    if ((role || !["enrich","review"].includes(id)) && (id!=="verify" || verifyTests)) {
      const session = choice(fields,"session",verifyTests ? "Сессия написания тестов" : "Сессия",{"":"Авто",fresh:"Новая",continue:"Продолжать"});
      session.title = "Авто начинает новую сессию при каждом входе в фазу. Внутри одной попытки агент продолжает свою сессию. У проверяющих отдельные сессии.";
      fields.append(element("small",null,session.title));
    }
    function number(key,title,min,max,step = 1) {
      const input = field(fields,title,element("input"));
      Object.assign(input,{type:"number",min,max,step,placeholder:"Авто",value:values[key] ?? ""});
      input.addEventListener("input",()=>{
        if (input.validity.valid) save(key,input.value === "" ? null : input.valueAsNumber);
        update(input.validity.valid);
      });
    }
    number("timeout",pi ? "Общий тайм-аут, с" : "Тайм-аут, с",1,86400);
    if (pi) {
      const total = fields.lastElementChild.querySelector("input");
      total.placeholder = "3600";
      total.title = "Общий предел на один вызов Pi. По умолчанию 60 минут.";
      number("idle_timeout","Без активности, с",1,86400);
      const idle = fields.lastElementChild.querySelector("input");
      idle.placeholder = "90";
      idle.title = "По умолчанию 90 секунд без данных Pi. Пока Composer выполняет run_check, действует только общий тайм-аут вызова Pi.";
      fields.append(element("small",null,"При тайм-ауте Composer проверит сохранённую работу и попробует продолжить до двух раз за этап."));

      if (model.startsWith("pi/openai-codex/")) {
        const mode=choice(fields,"transport","Транспорт Codex",{"":"Авто",websocket:"WebSocket в приоритете",sse:"SSE"});
        mode.title="В режиме «Авто» после обрыва WebSocket сетевой повтор использует SSE.";
      }
      if (role || !allowedTools(phases,id,role).includes("write")) {
        number("network_retries","Сетевые повторы",0,3);
        const retries=fields.lastElementChild.querySelector("input");
        retries.placeholder="1 по умолчанию";
        retries.title="От 0 до 3 повторов на весь вызов агента. Повторяется только прерванный запрос.";
      } else {
        fields.append(element("small",null,"Автоповтор отключён для вызовов с правом записи."));
      }
      number("iterations","Лимит обращений",1,1000);
      if (caps.temperature) number("temperature","Температура",0,2,"any");
      const tools = element("div","model-tools");
      tools.append(element("span",null,"Инструменты Pi"));
      function syncModelCalls() {
        const disabled = phase.model_options?.[recipient]?.disabled_tools || [];
        for(const button of tools.querySelectorAll("[data-journal-read]")) {
          const tool=button.dataset.journalRead;
          button.disabled=disabled.includes("read_artifact");
          button.title=button.disabled ? "Для чтения журнала включите read_artifact." : storyTools[tool];
          button.setAttribute("aria-pressed",String(!button.disabled && !disabled.includes(tool)));
        }
        const button = tools.querySelector("[data-model-calls]");
        if (!button) return;
        const muted = phase.model_options?.[recipient]?.disabled_tools || [];
        const writer = !role && ["test_first","build"].includes(id);
        const source = phases.enrich.model_options?.executor?.disabled_tools || [];
        const blocked = ["get_document","get_trace","get_processing"];
        button.disabled = blocked.some(key=>muted.includes(key)) || (writer &&
          (muted.includes("read") || [...blocked,"read","get_model_calls"].some(key=>source.includes(key))));
        button.setAttribute("aria-pressed",String(!button.disabled && !muted.includes("get_model_calls")));
        button.title = button.disabled && writer ? "Проверьте доступ к чтению и трассировке в Enrich и текущей фазе." :
          button.disabled ? "Нужны get_document, get_trace и get_processing." :
          writer ? "Только запросы и ответы моделей по исходной обработке после сбора данных OCR в Enrich." :
          "Список вызовов моделей OCR. По номеру вызова доступны запрос и ответ без технических секретов.";
      }
      for (const name of allowedTools(phases,id,role)) {
        const draft = role && ["write","edit"].includes(name);
        const button = element("button",null,draft ? name+" · черновик" : name);
        if (name==="get_model_calls") button.dataset.modelCalls="";
        if (storyTools[name]) button.title=storyTools[name];
        if (storyReadRequiresArtifact(name)) button.dataset.journalRead=name;
        if (draft) button.title = "Временные правки видны только проверяющему. Проверки выполняются на исходном коде.";
        button.type = "button";
        button.setAttribute("aria-pressed",String(!values.disabled_tools?.includes(name)));
        button.addEventListener("click",()=>{
          const disabled = new Set(phase.model_options?.[recipient]?.disabled_tools);
          if (!disabled.delete(name)) disabled.add(name);
          button.setAttribute("aria-pressed",String(!disabled.has(name)));
          save("disabled_tools",disabled.size ? [...disabled] : null);
          syncModelCalls();
          update(true);
        });
        tools.append(button);
      }
      syncModelCalls();
      fields.append(tools);
    }
    fields.append(element("small",null,hint + (pi ? (caps.temperature ? "" : " Температура недоступна для этой модели.") :
      " Инструментами управляет Codex CLI.")));
  }
  refresh();
  return refresh;
}
