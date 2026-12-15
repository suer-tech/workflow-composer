const $ = id => document.getElementById(id);

// Each editor compares against the snapshot it opened. Closed dialogs no longer
// participate, even when their DOM is reused by the next form.
const drafts = new WeakMap();
export function trackDraft(root, changed) {
  root.dataset.draft = "";
  drafts.set(root, changed);
}
export function trackFields(form) {
  const inputs = [...form.querySelectorAll("input,textarea,select")];
  const value = input => input.type === "checkbox" ? input.checked : input.value;
  const initial = inputs.map(value);
  trackDraft(form, () => inputs.some((input, i) => value(input) !== initial[i]));
}
export function hasDraft(root = document) {
  return [...root.querySelectorAll("[data-draft]")].some(node => {
    const panel = node.closest("dialog");
    return (!panel || panel.open) && drafts.get(node)?.();
  });
}
window.addEventListener("beforeunload", event => {
  if (!hasDraft()) return;
  event.preventDefault();
  event.returnValue = true;
});

export function confirmAction(host, question, description, label, cancel = "Отмена") {
  if (document.querySelector(".workspace-confirm[open]")) return Promise.resolve(false);
  const panel = document.createElement("dialog");
  panel.className = "workspace-confirm";
  panel.setAttribute("aria-label", question);
  const title = document.createElement("h3"), text = document.createElement("p");
  title.textContent = question;
  text.textContent = description;
  const actions = document.createElement("footer");
  for (const [name, value] of [[cancel, "cancel"], [label, "confirm"]]) {
    const button = document.createElement("button");
    button.type = "button";
    button.textContent = name;
    if (value === "confirm") button.className = "workspace-danger";
    button.onclick = () => panel.close(value);
    actions.append(button);
  }
  panel.append(title, text, actions);
  host.append(panel);
  return new Promise(resolve => {
    panel.addEventListener("close", () => {
      panel.remove();
      resolve(panel.returnValue === "confirm");
    }, {once: true});
    panel.showModal();
  });
}

export function confirmDiscard(host) {
  return confirmAction(host, "Закрыть без сохранения?", "Изменения в форме будут потеряны.",
    "Закрыть без сохранения", "Продолжить редактирование");
}

export function icon(name) {
  const ns="http://www.w3.org/2000/svg";
  const svg=document.createElementNS(ns,"svg"), use=document.createElementNS(ns,"use");
  svg.setAttribute("class","ui-icon");
  svg.setAttribute("aria-hidden","true");
  use.setAttribute("href","/static/icons.svg#"+name);
  svg.append(use);
  return svg;
}

export function setupTheme() {
  const theme=$("theme");
  function apply(light) {
    document.documentElement.classList.toggle("paper-theme",light);
    const label=light?"Включить тему «Графит»":"Включить тему «Инженерная бумага»";
    theme.title=label;
    theme.setAttribute("aria-label",label);
    theme.replaceChildren(icon(light?"moon":"sun"));
  }
  let light=false;
  try { light=localStorage.getItem("composer.theme")==="paper"; } catch {}
  apply(light);
  theme.onclick=()=>{
    light=!light; apply(light);
    try { localStorage.setItem("composer.theme",light?"paper":"graphite"); } catch {}
  };
}

export function setupCommands(onError) {
  const panel=$("command-dialog"), search=$("command-search"), results=$("command-results");
  let commands=()=>[];
  function draw() {
    const query=search.value.trim().toLocaleLowerCase();
    results.replaceChildren();
    for(const command of commands().filter(item=>item.label.toLocaleLowerCase().includes(query))) {
      const option=document.createElement("button");
      option.type="button"; option.textContent=command.label;
      option.onclick=async()=>{
        panel.close();
        try { await command.action(); } catch(error) { onError(error.message); }
      };
      results.append(option);
    }
    if(!results.childElementCount) results.textContent="Совпадений нет.";
  }
  function open() {
    if(document.querySelector("dialog[open]")) return;
    search.value=""; draw(); panel.showModal(); search.focus();
  }
  $("open-commands").onclick=$("footer-commands").onclick=open;
  $("close-commands").onclick=()=>panel.close();
  search.oninput=draw;
  panel.addEventListener("keydown",event=>{
    if(event.key==="Enter" && event.target===search) {
      event.preventDefault();
      results.querySelector("button")?.click();
      return;
    }
    if(!["ArrowDown","ArrowUp"].includes(event.key)) return;
    const options=[search,...results.querySelectorAll("button")];
    const direction=event.key==="ArrowDown"?1:-1;
    options[(options.indexOf(document.activeElement)+direction+options.length)%options.length].focus();
    event.preventDefault();
  });
  document.addEventListener("keydown",event=>{
    if((event.ctrlKey || event.metaKey) && event.code==="KeyK"){
      event.preventDefault();
      if(panel.open) panel.close(); else open();
    }
  });
  return items=>{ commands=items; if(panel.open) draw(); };
}

export function setupShortcuts() {
  const help=$("help-dialog"), mode=$("input-mode");
  const editable="input:not([type=checkbox]):not([type=radio]),textarea,select,[contenteditable=true]";
  const entries=[
    ["Ctrl / ⌘ + K","Поиск команд, Story, фаз и пресетов"],
    ["h / l · ← / →","Предыдущая или следующая фаза на карте"],
    ["j / k · ↓ / ↑","Шаг на карте или Story в списке"],
    ["Tab / Shift + Tab","Следующая или предыдущая зона при фокусе на её заголовке"],
    ["F6 / Shift + F6","Перейти между картой, Story и инспектором из любого элемента"],
    ["Space","Переключить выбранную фазу или шаг"],
    ["g","Следующий режим проверки фазы"],
    ["d / b","Открыть Diff или Browser"],
    ["Ctrl / ⌘ + Enter","Отправить заполненное решение человека"],
    ["Esc","Выйти из поля ввода или закрыть диалог"],
    ["?","Открыть справку"],
  ];
  for(const [keys,text] of entries){
    const dt=document.createElement("dt"), dd=document.createElement("dd");
    dt.textContent=keys; dd.textContent=text; $("shortcut-list").append(dt,dd);
  }
  $("open-help").onclick=()=>help.showModal();
  $("close-help").onclick=()=>help.close();
  function reflectMode(){
    const insert=document.activeElement?.matches(editable);
    mode.textContent=insert?"[ INSERT ]":"[ NORMAL ]";
    mode.classList.toggle("insert-mode",insert);
  }
  document.addEventListener("focusin",reflectMode);
  document.addEventListener("focusout",()=>queueMicrotask(reflectMode));
  document.addEventListener("keydown",event=>{
    if(event.defaultPrevented || event.isComposing || document.querySelector("dialog[open]")) return;
    const target=event.target;
    const zones=[...document.querySelectorAll("[data-command-zone]")].filter(el=>el.checkVisibility());
    const inside=target.closest("[data-command-zone]");
    if(zones.length && (event.key==="F6" || (event.key==="Tab" && target===inside))){
      event.preventDefault();
      const next=(zones.indexOf(inside)+(event.shiftKey?-1:1)+zones.length)%zones.length;
      zones[next].focus(); return;
    }
    if(target.matches(editable)){
      if(event.key==="Escape"){
        event.preventDefault();
        if(inside) inside.focus(); else target.blur();
      }
      return;
    }
    if(event.metaKey || event.ctrlKey || event.altKey) return;
    if(event.key==="?" || (event.shiftKey && event.code==="Slash")){ event.preventDefault(); help.showModal(); return; }
    if(!zones.length) return;
    const panel={KeyD:"diff",KeyB:"browser"}[event.code];
    if(panel){
      const button=document.querySelector('[data-command-panel="'+panel+'"]');
      if(button){event.preventDefault();button.click();button.focus();}
    }
    if(!inside && ["KeyH","KeyL","ArrowLeft","ArrowRight"].includes(event.code)){
      const diagram=zones.find(z=>z.dataset.commandZone==="graph");
      if(diagram){
        event.preventDefault(); diagram.focus();
        diagram.dispatchEvent(new KeyboardEvent("keydown",{key:event.key,code:event.code,bubbles:true,cancelable:true}));
      }
    }
  });
}
