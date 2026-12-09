const $ = id => document.getElementById(id);
const esc = encodeURIComponent;
let token, projects = [], current, graph, cleanup, generation = 0;
const nav = {tasks:"Задачи",board:"Канбан",analytics:"Аналитика",settings:"Настройки проекта"};
const taskTabs = {graph:"Конструктор",hierarchy:"Иерархия",monitor:"Запуски"};
const phases = {enrich:"Enrich",architect:"Architect",plan:"Plan",test_first:"Test-First",build:"Build",verify:"Verify",review:"Review",approve:"Approve"};

function el(tag, text, cls) {
  const node = document.createElement(tag);
  if (text !== undefined) node.textContent = text;
  if (cls) node.className = cls;
  return node;
}
function btn(text, action, cls) {
  const b = el("button", text, cls);
  b.type = "button";
  b.addEventListener("click", async () => {
    b.disabled = true;
    try { await action(); } catch (e) { notice(e.message); }
    finally { b.disabled = false; }
  });
  return b;
}
function notice(msg) { $("notice").textContent=msg; $("notice").hidden=!msg; }
async function api(path, body) {
  const init = body === undefined ? {} : {method:"POST",headers:{"Content-Type":"application/json","X-WF-Token":token},body:JSON.stringify(body)};
  const res = await fetch("/api"+path,{cache:"no-store",...init});
  const data = await res.json();
  if (!res.ok) throw Object.assign(new Error(data.error || "Ошибка сервера"),{code:data.code,status:res.status});
  return data;
}
function head(root,title,desc,action) {
  const row=el("div",undefined,"page-head"), group=el("div");
  group.append(el("h1",title)); if(desc) group.append(el("p",desc));
  row.append(group); if(action) row.append(action); root.append(row);
}
function empty(root,title,desc,action) {
  const box=el("section",undefined,"empty");
  box.append(el("h2",title),el("p",desc)); if(action) box.append(action); root.append(box);
}
function field(name,type="text", options={}) {
  const wrap=el("label",undefined,"field"); wrap.append(el("span",name));
  const tag=type==="textarea" || type==="select" ? type : "input";
  const input=el(tag); input.setAttribute("aria-label",name); if(tag==="input") input.type=type;
  for (const [v,label] of options.items || []) input.add(new Option(label,v));
  if(options.value!==undefined) input.value=options.value;
  input.required=!!options.required;
  if(options.placeholder) input.placeholder=options.placeholder;
  wrap.append(input); if(options.hint) wrap.append(el("small",options.hint));
  return {wrap,input};
}
function dialog(title,fields,submitLabel,onSubmit) {
  const d=$("dialog"), f=$("dialog-form");
  $("dialog-title").textContent=title; d.setAttribute("aria-labelledby","dialog-title");
  $("dialog-error").textContent=""; $("submit").textContent=submitLabel;
  $("fields").replaceChildren(...fields); $("submit").disabled=false; $("cancel").disabled=false;
  d.oncancel=e=>{if($("submit").disabled) e.preventDefault();};
  f.onsubmit=async e=>{
    e.preventDefault(); if($("submit").disabled) return;
    $("submit").disabled=true; $("cancel").disabled=true;
    try { const after=await onSubmit(); d.close(); if(after) await after(); }
    catch(err){ if(d.open) $("dialog-error").textContent=err.message; else notice(err.message); }
    finally { $("submit").disabled=false; $("cancel").disabled=false; }
  };
  d.showModal();
}
$("cancel").onclick=()=>$("dialog").close();
document.querySelector(".skip").onclick=e=>{
  e.preventDefault();
  $("main").focus();
};
function projectDialog(){
  const path=field("Папка проекта","text",{required:true,hint:"Укажите полный путь. Если папки ещё нет, Composer создаст её."});
  const key=field("Ключ проекта","text",{placeholder:"Например, SHOP",hint:"Используется в ID задач. Можно оставить пустым."});
  dialog("Открыть или создать проект",[path.wrap,key.wrap],"Открыть",async()=>{
    const timeZone=Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC";
    const p=await api("/projects",{path:path.input.value.trim(),key:key.input.value.trim()||null,timezone:timeZone});
    return async()=>{projects=await api("/projects"); await go(p.id,"tasks");
      if(p.needs_git_init) gitDialog(p);};
  });
}
function gitDialog(p){
  dialog("Инициализировать Git?",[el("p","Без Git можно создавать задачи и настраивать фазы. Для Build понадобится отдельное рабочее дерево.")],"Инициализировать",async()=>{
    await api("/projects/"+esc(p.id)+"/git",{}); return ()=>notice("Git инициализирован.");
  });
}
$("open-project").onclick=projectDialog;
function taskDialog(p){
  const prompt=field("Постановка задачи","textarea",{required:true,placeholder:"Какой результат должен получить пользователь?"});
  dialog("Новая задача",[prompt.wrap],"Создать задачу",async()=>{
    const task=await api("/projects/"+esc(p.id)+"/tasks",{prompt:prompt.input.value.trim()});
    return ()=>go(p.id,"graph",task.id);
  });
}
function hashFor(p,view,t="",r="") {
  return new URLSearchParams(Object.entries({p,v:view,t,r}).filter(([,v])=>v)).toString();
}
async function go(p,view,t="",r="") {
  if(graph) await graph.flush();
  const hash=hashFor(p,view,t,r);
  if(location.hash.slice(1)!==hash) history.pushState(null,"","#"+hash);
  await render();
}
function sidebar(p, view) {
  const picker=$("project-picker");
  picker.replaceChildren(...projects.map(proj=>new Option(proj.name,proj.id)));
  if(p) picker.value=p.id;
  picker.parentElement.hidden=!p;
  picker.onchange=()=>go(picker.value,"tasks").catch(e=>{picker.value=p.id;notice(e.message);});
  $("projects").replaceChildren(...projects.map(proj=>btn(proj.name,()=>go(proj.id,"tasks"),"side-btn"+(proj.id===p?.id?" active":""))));
  $("nav").replaceChildren(...(p?Object.entries(nav).map(([v,label])=>btn(label,()=>go(p.id,v),"nav-btn"+(v===view||(v==="tasks"&&taskTabs[view])?" active":""))):[]));
}
async function render() {
  const id=++generation;
  if(graph) {try{await graph.flush();}catch(e){if(current) history.replaceState(null,"","#"+current); notice(e.message); return;}}
  if(id!==generation) return;
  if(typeof cleanup==="function") cleanup(); cleanup=null; graph=null;
  notice(""); const params=new URLSearchParams(location.hash.slice(1));
  const p=projects.find(x=>x.id===params.get("p")) || projects[0];
  const view=params.get("v") || "tasks",tid=params.get("t"),rid=params.get("r");
  current=hashFor(p?.id,view,tid,rid);
  sidebar(p,view); const root=el("div");
  $("content").replaceChildren(root);
  try{
    if(!p) {head(root,"Рабочее пространство");
      empty(root,"Откройте первый проект","Выберите каталог с кодом или укажите путь для нового проекта.",btn("Открыть проект",projectDialog,"primary")); return;}
    if(view==="settings"){ await settingsView(root,p); return; }
    if(view==="tasks" || (!tid && taskTabs[view])) { await taskList(root,p); return;}
    if(view==="board"||view==="analytics"){
      head(root,nav[view],p.name);
      const {mountMonitor}=await import("./monitor.js");
      if(id!==generation) return;
      const boardBody=el("div"); root.append(boardBody);
      const release=await mountMonitor(boardBody,{api,projectId:p.id,task:null,run:null,view,onTask:(t,projectId)=>go(projectId||p.id,"monitor",t)});
      if(id===generation) cleanup=release; else if(typeof release==="function") release(); return;
    }
    const task=await api("/tasks/"+esc(tid));
    if(id!==generation) return;
    if(task.project_id!==p.id) throw new Error("Задача относится к другому проекту.");
    root.append(el("div",p.name+" / "+task.id,"eyebrow"));
    const firstLine=task.prompt.split("\n")[0];
    head(root, firstLine.length>100?firstLine.slice(0,100)+"…":firstLine);
    const details=el("details");details.append(el("summary","Постановка задачи"),el("p",task.prompt));root.append(details);
    const tabs=el("nav",undefined,"tabs");tabs.setAttribute("aria-label","Разделы задачи");
    for(const [v,label] of Object.entries(taskTabs)) tabs.append(btn(label,()=>go(p.id,v,tid),v===view?"active":""));
    root.append(tabs);
    const body=el("div");root.append(body);
    if(view==="graph"){
      const [{mountGraph},config,models]=await Promise.all([import("./graph.js"),api("/tasks/"+esc(tid)+"/config"),api("/models")]);
      if(id!==generation)return;
      const controls=el("div",undefined,"actions launch");
      controls.append(btn("Запустить задачу",()=>launchDialog(p,task),"primary")); tabs.before(controls);
      graph=mountGraph(body,{task,config,api,projectId:p.id,run:null,models,onSave:()=>{}});
    } else {
      let run=null;
      if(view==="monitor"){
        const runs=await api("/tasks/"+esc(tid)+"/runs");
        if(!runs.length){empty(body,"Запусков пока нет","Настройте фазы в конструкторе и запустите задачу.",btn("В конструктор",()=>go(p.id,"graph",tid)));return;}
        const picker=field("История запусков","select",{items:runs.map(x=>[x.run_id,[x.created_at,x.run_id].filter(Boolean).join(" · ")])});
        picker.input.value=runs.some(x=>x.run_id===rid)?rid:runs[0].run_id;
        picker.input.onchange=()=>go(p.id,"monitor",tid,picker.input.value).catch(e=>notice(e.message));
        body.before(picker.wrap);run=await api("/runs/"+esc(picker.input.value));
      }
      const {mountMonitor}=await import("./monitor.js");
      if(id!==generation)return;
      const release=await mountMonitor(body,{api,projectId:p.id,task,run,view,onTask:(t,projectId)=>go(projectId||p.id,"monitor",t),onChange:()=>{}});
      if(id===generation) cleanup=release; else if(typeof release==="function") release();
    }
  }catch(e){if(id===generation){notice(e.message); root.append(btn("Повторить загрузку",render));}}
}
async function taskList(root,p){
  const tasks=await api("/projects/"+esc(p.id)+"/tasks");
  head(root,"Задачи",p.path,btn("Новая задача",()=>taskDialog(p),"primary"));
  if(!p.available) root.append(el("p","Папка проекта недоступна. Восстановите её по указанному пути, чтобы запускать задачи.","path-warning"));
  else if(p.git_error) root.append(el("p","Ошибка чтения Git: "+p.git_error,"path-warning"));
  if(!tasks.length){empty(root,"В проекте ещё нет задач","Создайте задачу с постановкой, затем выберите фазы и условия проверки.");return;}
  const search=el("input",undefined,"search"); search.type="search";search.placeholder="Поиск по ID или постановке";search.setAttribute("aria-label",search.placeholder);
  const items=el("div",undefined,"items"); root.append(search,items);
  const filter=()=>{
    items.replaceChildren();
    for(const t of tasks.filter(x=>(x.id+" "+x.prompt).toLocaleLowerCase().includes(search.value.toLocaleLowerCase()))){
      const b=btn("",()=>go(p.id,"graph",t.id),"item"); b.append(el("small",t.id),el("strong",t.prompt.slice(0,180))); items.append(b);
    }
    if(!items.children.length)items.append(el("p","Совпадений нет.","muted"));
  };
  search.oninput=filter;filter();
}
async function launchDialog(p,t){
  const editor=graph;
  await editor.flush();
  const git=await api("/projects/"+esc(p.id)+"/branches");
  const usesBuild=editor.getConfig().phases.build.enabled;
  const branch=field("Базовая ветка","select",{items:(git.branches||[]).map(b=>[b,b]),value:git.branch});
  const nodes=usesBuild&&git.branches?.length?[branch.wrap]:[];
  const merge=field("Слить изменения в базовую ветку после автокоммита","checkbox");
  if(usesBuild && editor.getConfig().completion.auto_commit) nodes.push(merge.wrap);
  const init=usesBuild&&!git.initialized, first=usesBuild&&!git.head;
  if(init) nodes.push(el("p","Для отдельного рабочего дерева потребуется инициализировать Git."));
  if(first)nodes.push(el("p","В репозитории нет коммитов. При запуске будет создан пустой начальный коммит."));
  if(!usesBuild)nodes.push(el("p","Задача запустится с сохранёнными настройками фаз без Build."));
  dialog("Запуск задачи",nodes,init?"Инициализировать Git и запустить":first?"Создать коммит и запустить":"Запустить",async()=>{
    await editor.flush();
    const res=await api("/tasks/"+esc(t.id)+"/runs",{config:editor.getConfig(),base_branch:branch.input.value||null,merge:merge.input.checked,init_git:init,allow_empty_commit:first});
    return ()=>go(p.id,"monitor",t.id,res.run_id);
  });
}

async function settingsView(root,p){
  head(root,"Настройки проекта",p.name);
  const grid=el("div",undefined,"settings-grid");root.append(grid);
  const tools=el("section",undefined,"panel"),prompts=el("section",undefined,"panel");
  grid.append(tools,prompts); tools.append(el("h2","Команды проверок"));
  const commands=el("div",undefined,"stack"); tools.append(commands);
  const prefix="/projects/"+esc(p.id);
  const purposes={test:"Тесты",lint:"Линтер",mutation:"Мутационные тесты",sast:"Статический анализ безопасности",dast:"Проверка безопасности приложения",coverage:"Покрытие",complexity:"Метрики сложности",cfg:"Граф потока управления"};
  function editCommand(row={}){
    const lang=field("Язык","text",{required:true,value:row.language||"",placeholder:"python"});
    const purpose=field("Назначение","select",{items:Object.entries(purposes),value:row.purpose||"test"});
    const args=field("Команда и аргументы","textarea",{required:true,value:(row.argv||[]).join("\n"),hint:"По одному аргументу на строку. Первая строка — исполняемый файл.",placeholder:"python\n-m\nunittest"});
    const explainPurpose=()=>{
      const passive=purpose.input.value==="dast";
      args.wrap.querySelector("small").textContent=passive?
        "Первая строка — passive-har, вторая — путь к записанному HAR внутри рабочего дерева.":
        "По одному аргументу на строку. Первая строка — исполняемый файл.";
      args.input.placeholder=passive?"passive-har\n.wf-composer/observations/app.har":"python\n-m\nunittest";
    };
    purpose.input.onchange=explainPurpose;explainPurpose();
    dialog("Команда проверки",[lang.wrap,purpose.wrap,args.wrap],"Сохранить команду",async()=>{
      await api(prefix+"/commands",{language:lang.input.value.trim(),purpose:purpose.input.value,argv:args.input.value.replace(/\r/g,"").split("\n")});
      return refreshCommands;
    });
  }
  async function refreshCommands(){
    const rows=await api(prefix+"/commands");commands.replaceChildren();
    if(!rows.length)commands.append(el("p","Команды проверок пока не заданы.","muted"));
    for(const row of rows){
      const b=btn("",()=>editCommand(row),"item");
      b.append(el("small",row.language+" · "+(purposes[row.purpose]||row.purpose)),el("code",row.argv.join(" ")));commands.append(b);
    }
    commands.append(btn("Добавить команду",()=>editCommand()));
  }
  prompts.append(el("h2","Промпты ролей"));
  const phase=field("Фаза","select",{items:Object.entries(phases)});
  const role=field("Роль","select",{items:[
    ["executor","Исполнитель"],["reviewer","Ревьюер · общий промпт"],
    ["reviewer:judge","Судья"],["reviewer:security","Безопасность"],
    ["reviewer:correctness","Корректность"],["reviewer:architecture_compliance","Соответствие архитектуре"],
    ["reviewer:test_completeness","Полнота тестов"],
    ["reviewer:adversarial","Оппонент"],
  ]});
  const hist=field("Сохранённая версия","select");
  const prompt=field("Текст промпта","textarea",{hint:"Новая версия применяется к следующим запускам."});
  let versions=[],request=0,dirty=false,originalPhase=phase.input.value,originalRole=role.input.value;
  const save=btn("Сохранить версию",async()=>{
    await api(prefix+"/prompts",{phase:phase.input.value,role:role.input.value,text:prompt.input.value});
    dirty=false;await reloadPrompts();notice("Версия промпта сохранена.");
  },"primary");
  async function reloadPrompts(){
    const n=++request; save.disabled=true;prompt.input.disabled=true;
    const phaseId=phase.input.value,roleId=role.input.value;
    try{
      const data=await api(prefix+"/prompts?"+new URLSearchParams({phase:phaseId,role:roleId}));
      if(n!==request) return;
      versions=data;hist.input.replaceChildren(...versions.map(x=>new Option("Версия "+x.version,x.version)));
      const latest=versions.at(-1);
      if(!latest) hist.input.add(new Option("Нет сохранённых версий",""));
      else hist.input.value=String(latest.version);
      prompt.input.value=latest?.text || ""; hist.input.disabled=!latest;
      originalRole=roleId;originalPhase=phaseId;dirty=false;
      prompt.input.disabled=false;save.disabled=false;
    } catch(e){notice(e.message);}
  }
  async function changePrompt(){
    if(dirty && !window.confirm("Отменить несохранённую правку промпта?")){
      phase.input.value=originalPhase;role.input.value=originalRole;return;
    }
    await reloadPrompts();
  }
  phase.input.onchange=changePrompt;role.input.onchange=changePrompt;
  hist.input.onchange=()=>{prompt.input.value=versions.find(x=>String(x.version)===hist.input.value)?.text||"";dirty=true;};
  prompt.input.oninput=()=>{dirty=true;};
  prompts.append(phase.wrap,role.wrap,hist.wrap,prompt.wrap,save);
  await Promise.all([refreshCommands(),reloadPrompts()]);
}
window.addEventListener("popstate",()=>render().catch(e=>notice(e.message)));
async function init(){
  try{
    token=(await api("/session")).token;projects=await api("/projects");await render();
  }catch(e){notice(e.message);$("content").replaceChildren(btn("Подключиться повторно",init));}
}
init();


