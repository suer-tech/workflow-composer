function element(tag, text, cls) {
  const item = document.createElement(tag);
  if (text) item.textContent = text;
  if (cls) item.className = cls;
  return item;
}
function button(title, action, cls) {
  const control = element("button", title, cls);
  control.type = "button";
  control.onclick = action;
  return control;
}
function dropdown(title, entries) {
  const select = element("select");
  select.setAttribute("aria-label",title);
  for (const [value,label] of entries) select.add(new Option(label,value));
  return select;
}
export function modelOptions(select, entries, current) {
  const groups = new Map();
  select.replaceChildren();
  for (const [id,label] of Object.entries(entries)) {
    const option = new Option(label,id);
    if (id) {
      const provider = id.startsWith("pi/") ? id.split("/")[1] : null;
      if (!groups.has(provider)) {
        const group = element("optgroup");
        group.label = provider ? "Pi SDK · "+provider : "Codex CLI";
        select.append(group);
        groups.set(provider,group);
      }
      groups.get(provider).append(option);
    } else select.append(option);
  }
  if (current && !Object.hasOwn(entries,current)) {
    select.append(new Option(current.startsWith("pi/") ? "Не подключено · "+current : current,current));
  }
  select.value = current || "";
}

export function showConnections(api, demo, refresh) {
  const panel = element("dialog",null,"connections");
  panel.setAttribute("aria-label","Модели и подключения");
  const header = element("header");
  header.append(element("h2","Модели и подключения"),button("Закрыть ×",()=>panel.close()));
  const body = element("div",null,"connection-body");
  const status = element("div",null,"connection-status");
  status.setAttribute("role","status");
  panel.append(header,body,status);
  document.body.append(panel);
  let timer, busy = false, oauthURL, changed = false;
  panel.onclose = () => {
    clearTimeout(timer);
    panel.remove();
    if (changed) refresh();
  };
  panel.showModal();
  if (demo) {
    body.append(element("p","Подключение аккаунтов и выбор реальных моделей доступны в локальном приложении. В демо ключи не используются."));
    if (!document.documentElement.hasAttribute("data-composer-demo")) {
      const link = element("a","Открыть локальное приложение");
      link.href = "/";
      body.append(link);
    }
    return;
  }
  async function update(request = {}) {
    if (busy) return;
    busy = true;
    clearTimeout(timer);
    body.inert = true;
    status.textContent = request.action ? "Обновляем подключения…" : "";
    try {
      const data = await api("/connections",request);
      if (!panel.open) { await refresh(); return; }
      if (request.action || oauthURL) changed = true;
      status.textContent = "";
      if (data.oauth && !data.oauth.error) {
        if (oauthURL !== data.oauth.url || !body.childElementCount || request.action) {
          oauthURL = data.oauth.url;
          body.replaceChildren(element("h3","Вход в OpenAI Codex"));
          if (oauthURL) {
            const link = element("a","Войти через ChatGPT ↗");
            link.href = oauthURL; link.target = "_blank"; link.rel = "noopener noreferrer";
            body.append(link,element("p","Завершите вход в открывшейся вкладке. После подтверждения модели появятся здесь."));
          } else body.append(element("p","Готовим ссылку для входа…"));
          body.append(button("Отменить вход",()=>update({action:"cancel"})));
        }
        timer = setTimeout(()=>update(),900);
        return;
      }
      render(data);
      if (data.oauth?.error) status.textContent = data.oauth.error;
      else if (oauthURL) status.textContent = "Вход в ChatGPT выполнен. Выберите модель по умолчанию или в настройках фазы.";
      else if (request.action === "login") status.textContent = "Ключ сохранён. Доступ к модели проверяется при первом запросе.";
      else if (request.action === "default") status.textContent = "Выбор сохранён для новых запусков.";
      oauthURL = null;
    } catch (err) {
      status.textContent = err.message;
      status.append(button("Обновить",()=>update()));
    } finally {
      busy = false;
      body.inert = false;
    }
  }
  function render({ready,providers,models,default:current}) {
    body.replaceChildren();
    if (!ready) {
      body.append(element("p","Для Pi SDK установите Node.js 22.19 или новее и выполните команду в окружении приложения."),
        element("code","python -m wf_composer --install-pi"),button("Проверить установку",()=>update()));
      return;
    }
    const entries = {"":"Codex CLI · модель окружения"};
    for (const [provider,ids] of Object.entries(models)) {
      for (const id of ids) entries["pi/"+provider+"/"+id] = providers[provider]+" · "+id;
    }
    const choice = dropdown("Модель по умолчанию",[]);
    modelOptions(choice,entries,current);
    const apply = button("Сохранить",()=>update({action:"default",model:choice.value||null}));
    const row = element("div",null,"connection-row");
    row.append(choice,apply);
    body.append(element("h3","Модель по умолчанию"),row,
      element("p","Для всех локальных проектов. На карте можно выбрать другую модель для каждой фазы и каждого ревьюера.","muted"),
      element("h3","Подключения Pi SDK"));
    const codex = "openai-codex";
    for (const [provider,title] of Object.entries(providers)) {
      const ids = models[provider];
      if (provider !== codex && !ids) continue;
      const item = element("div",null,"connection-row");
      const label = element("div",title);
      item.append(label);
      if (ids) {
        label.append(element("small",(provider===codex ? "Вход выполнен" : "Ключ сохранён")+" · моделей "+ids.length));
        item.append(button("Отключить",()=>{
          if (confirm("Удалить локальное подключение "+title+"?")) update({action:"logout",provider});
        }));
      } else item.append(button("Подключить",()=>update({action:"login",provider}),"primary"));
      body.append(item);
    }
    const provider = dropdown("Провайдер API",Object.entries(providers).filter(([id])=>id!==codex));
    const key = element("input");
    key.type = "password"; key.placeholder = "API-ключ"; key.autocomplete = "off";
    key.setAttribute("aria-label","API-ключ");
    const save = button("Сохранить ключ",()=>{
      const value = key.value.trim();
      key.value = "";
      if (value) update({action:"login",provider:provider.value,key:value});
    });
    provider.onchange = ()=>{ key.value = ""; };
    const form = element("div",null,"connection-row api-connection");
    form.append(provider,key,save);
    body.append(element("h3","Подключить по API"),form,
      element("p","Ключи и токены хранятся локально в файле Pi вне проекта. Выбранный провайдер получит запрос и доступный модели контекст проекта.","muted"));
  }
  update();
}
