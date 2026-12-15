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
  if (!reviewer && (["build","test_first"].includes(id) ||
    (id === "verify" && phases.verify.settings.post_code && !phases.test_first.enabled))) tools.push("edit","write");
  if (phases.build.enabled && ["build","verify","review","approve"].includes(id)) tools.push("project_diff");
  if (id !== "enrich" || reviewer) tools.push("read_artifact");
  if (id === "build" && !reviewer && phases.verify.enabled &&
    phases.verify.settings.checks.some(key => ["test","lint"].includes(key))) tools.push("run_check");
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
      if (pi && (!caps.max_tokens || params.max_tokens > caps.max_tokens)) save("max_tokens",null);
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
    const session = choice(fields,"session","Сессия",{"":"Авто",fresh:"Новая",continue:"Продолжать"});
    session.title = "Авто продолжает сессию исполнителя Story. Для ревьюера продолжение действует в рамках его роли и фазы.";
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
      idle.title = "По умолчанию 90 секунд без данных Pi. Пока Composer выполняет run_check, действует только общий лимит вызова Pi.";
      fields.append(element("small",null,"При тайм-ауте Composer проверит сохранённую работу и попробует продолжить до двух раз за этап."));

      if (model.startsWith("pi/openai-codex/")) {
        const mode=choice(fields,"transport","Транспорт Codex",{"":"Авто",websocket:"WebSocket в приоритете",sse:"SSE"});
        mode.title="В режиме «Авто» после обрыва WebSocket сетевой повтор использует SSE.";
      }
      if (!allowedTools(phases,id,role).includes("write")) {
        number("network_retries","Сетевые повторы",0,3);
        const retries=fields.lastElementChild.querySelector("input");
        retries.placeholder="1 по умолчанию";
        retries.title="От 0 до 3 повторов на весь вызов агента. Повторяется только прерванный запрос.";
      } else {
        fields.append(element("small",null,"Автоповтор отключён для вызовов с правом записи."));
      }
      if (caps.max_tokens) number("max_tokens","Токены ответа",16,caps.max_tokens);
      number("iterations","Лимит обращений",1,1000);
      if (caps.temperature) number("temperature","Температура",0,2,"any");
      const tools = element("div","model-tools");
      tools.append(element("span",null,"Инструменты Pi"));
      for (const name of allowedTools(phases,id,role)) {
        const button = element("button",null,name);
        button.type = "button";
        button.setAttribute("aria-pressed",String(!values.disabled_tools?.includes(name)));
        button.addEventListener("click",()=>{
          const disabled = new Set(phase.model_options?.[recipient]?.disabled_tools);
          if (!disabled.delete(name)) disabled.add(name);
          button.setAttribute("aria-pressed",String(!disabled.has(name)));
          save("disabled_tools",disabled.size ? [...disabled] : null);
          update(true);
        });
        tools.append(button);
      }
      fields.append(tools);
    }
    fields.append(element("small",null,hint + (pi ? (caps.temperature ? "" : " Температура недоступна для этой модели.") :
      " Инструментами и лимитами генерации управляет Codex CLI.")));
  }
  refresh();
  return refresh;
}
