import schema from "./knowledge-categories.json" with {type:"json"};
import {confirmAction,confirmDiscard,icon,trackDraft} from "./shell.js";

const element = (tag,text,cls) => {
  const node=document.createElement(tag);
  if(text!=null) node.textContent=text;
  if(cls) node.className=cls;
  return node;
};
const {categories}=schema;
const scopeName = rule=>rule.mode==="always" ? "Всегда" : "По запросу";
function normalized({id,category,mode,title,text,sources}) {
  return {id,category,mode,title,text,sources};
}
const same = (a,b)=>JSON.stringify(a)===JSON.stringify(b);

export function openKnowledge({host, api, base, demo, refresh}) {
  const dialog=element("dialog",null,"kb-editor");
  dialog.setAttribute("aria-label","База знаний проекта");
  const head=element("header"), tools=element("div",null,"kb-tools"), grid=element("div",null,"kb-grid");
  const sidebar=element("aside"), list=element("div",null,"kb-list"), pane=element("section",null,"kb-main");
  const foot=element("footer"), status=element("div",null,"kb-status");
  status.setAttribute("role","status");
  const dataPath=base+"/knowledge";
  let book, draft=[], selected, busy=false, proposals=null;
  const verified=new Set(), collapsed=new Set();
  const dirty=()=>!!book && (verified.size>0 || !same(book.rules,draft));
  trackDraft(dialog,dirty);
  const tell=(text="",error=false)=>{
    status.textContent=text;
    status.classList.toggle("kb-error",error);
  };
  function button(text,action,cls) {
    const b=element("button",text,cls);
    b.type="button";
    b.onclick=async()=>{
      if(busy) return;
      try { await action(); } catch(e) { tell(e.message,true); }
    };
    return b;
  }
  async function close() {
    if(!busy && (!dirty() || await confirmDiscard(dialog))) dialog.close();
  }
  const exit=button("",close,"kb-exit");
  exit.append(icon("x"));
  exit.setAttribute("aria-label","Закрыть базу знаний");
  dialog.oncancel=e=>{e.preventDefault();e.stopPropagation();close();};
  dialog.onclose=()=>dialog.remove();
  dialog.addEventListener("keydown",e=>e.stopPropagation());
  dialog.addEventListener("click",e=>e.stopPropagation());
  const title=element("h2","База знаний");
  const caption=element("div",null,"kb-caption");
  caption.append(title,element("small",demo?"Демо · Изменения хранятся до перезагрузки. Для анализа файлов и запуска агента нужен локальный Composer.":"Enrich отбирает правила для задачи · AGENTS.md подключается отдельно"));
  head.append(caption,exit);
  const search=element("input");
  search.type="search";
  search.placeholder="Поиск по правилам";
  search.setAttribute("aria-label",search.placeholder);
  search.oninput=drawList;
  sidebar.append(search,list);
  grid.append(sidebar,pane);
  const save=button("Сохранить",async()=>{
    if(!valid()) return;
    const requirements=draft.filter(r=>r.category==="requirement" && !same(r,book.rules.find(old=>old.id===r.id)));
    if(requirements.length && !await confirmAction(dialog,"Подтвердить требования?",
      "Агенты будут считать эти ограничения обязательными. Убедитесь, что они утверждены в проекте.\n\n"+
        requirements.map(r=>"• "+r.title).join("\n"),"Подтвердить и сохранить")) return;
    await wait("Сохраняем изменения…",async()=>{
      const answer=await api(dataPath,{rules:draft,revision:book.revision,verified:[...verified]});
      load(answer,selected?.id);
      tell(demo?"Изменения применены в демо.":book.changed?.length?"Сохранено. Проверьте отмеченные источники.":"Сохранено. Новые запуски получат эту версию.");
      refresh();
    });
  },"primary");
  const discard=button("Отменить правки",async()=>{
    if(await confirmDiscard(dialog)) {load(book);tell();}
  });
  const add=button("Новое правило",()=>{
    if(!valid()) return;
    selected={id:"rule-"+crypto.randomUUID().slice(0,8),category:"implementation",mode:"topic",title:"",text:"",sources:[]};
    draft.push(selected);
    search.value="";
    render();
    pane.querySelector("input").focus();
  },"kb-add");
  add.prepend(icon("plus"));
  const analyze=button("Предложить правила",async()=>{
    if(!await confirmAction(dialog,"Собрать предложения по проекту?",
      "Модель "+book.model+" получит текущую базу и доступ на чтение к копии кода и документации. Это расходует токены. Вы сможете проверить каждую правку до сохранения.","Начать анализ")) return;
    await wait("Агент проверяет код и документацию…",async()=>{
      const data=await api(base+"/knowledge-proposal",{revision:book.revision,model:book.model});
      proposals=data.rules.length ? data.rules.map(normalized) : null;
      if(proposals) review();
      const tokens=(data.input_tokens??0)+(data.output_tokens??0);
      tell([proposals?"Выберите изменения для черновика.":"Новых предложений нет.",
        "В снимке "+data.files+" файлов.",data.limited?"Достигнут лимит снимка.":"",
        tokens?"Токены · "+tokens.toLocaleString("ru-RU"):"",...data.skipped].filter(Boolean).join(" "));
    });
  });
  analyze.prepend(icon("bookmark"));
  const upload=element("input");
  upload.type="file";upload.accept=".json";upload.hidden=true;
  const bring=button("Импорт",()=>upload.click());
  upload.onchange=async()=>{
    const file=upload.files[0];upload.value="";
    if(!file || busy || dirty()) return;
    try {
      if(file.size>300000) throw Error("Слишком большой файл базы знаний.");
      const data=JSON.parse(await file.text());
      const legacy=data.format===schema.legacy;
      if((!legacy && data.format!==schema.format) || !Array.isArray(data.rules) || data.rules.length>80 ||
        data.rules.some(r=>!r || !["always","topic"].includes(r.mode) ||
          (!(legacy && r.category===undefined) && (typeof r.category!=="string" || !Object.hasOwn(categories,r.category))) ||
          ![r.title,r.id,r.text].every(v=>typeof v==="string") || !Array.isArray(r.sources) ||
          r.sources.some(v=>typeof v!=="string")) || new Set(data.rules.map(r=>r.id)).size!==data.rules.length)
        throw Error("Проверьте формат базы знаний.");
      const changes=data.rules.map(r=>normalized({category:"implementation",...r}))
        .filter(r=>!same(r,draft.find(i=>i.id===r.id)));
      if(!changes.length) return tell("Все правила уже в базе.");
      proposals=changes;
      review();
      tell(legacy?"Записи без категории отнесены к текущей реализации. Проверьте их перед сохранением.":
        "Сверьте категории и выберите нужные записи. Остальные останутся без изменений.");
    } catch(e) {tell(e.message,true);}
  };
  const download=button("Экспорт",()=>{
    const raw=JSON.stringify({format:book.format,rules:draft},null,2);
    const link=element("a");
    link.href=URL.createObjectURL(new Blob([raw],{type:"application/json"}));
    link.download="knowledge.json";
    link.click();
    setTimeout(()=>URL.revokeObjectURL(link.href),1000);
  });
  tools.append(add,analyze,bring,download,upload);
  foot.append(status,discard,save);
  dialog.append(head,tools,grid,foot);
  host.append(dialog);
  dialog.showModal();
  function controls() {
    grid.inert=busy;
    dialog.setAttribute("aria-busy",String(busy));
    exit.disabled=busy;
    add.disabled=busy || !book || !!proposals;
    analyze.disabled=add.disabled || demo || dirty();
    bring.disabled=add.disabled || dirty();
    download.disabled=busy || !book;
    save.disabled=discard.disabled=busy || !dirty() || !!proposals;
    analyze.title=dirty()?"Сначала сохраните изменения":"Предложить дополнения и исправления по коду и документации";
    analyze.lastChild.textContent=book?.rules.length?"Проверить обновления":"Собрать по проекту";
  }
  async function wait(message,action) {
    busy=true;controls();tell(message);
    try { await action(); } catch(e) {tell(e.message,true);}
    finally {busy=false;controls();}
  }
  function load(data,id) {
    if(!book) {
      for(const category of Object.keys(categories)) {
        if(data.rules.filter(r=>r.category===category).length>5) collapsed.add(category);
      }
    }
    book={...data,rules:data.rules.map(normalized)};
    verified.clear();
    proposals=null;
    draft=structuredClone(book.rules);
    selected=draft.find(r=>r.id===id) || draft.find(r=>r.category==="requirement") || draft[0];
    search.value="";
    render();
    if(Object.keys(book.skipped).length) tell("Есть дубли. Эти правила исключены из запросов до исправления.",true);
  }
  function drawList() {
    list.replaceChildren();
    const q=search.value.toLowerCase().trim();
    for(const [category,info] of Object.entries(categories)) {
      const group=draft.filter(r=>r.category===category &&
        [info.group,info.label,r.title,r.id,r.text,...r.sources].join(" ").toLowerCase().includes(q));
      if(!group.length && (q || !draft.length)) continue;
      const heading=button(info.group,()=>{
        if(collapsed.has(category)) collapsed.delete(category);
        else collapsed.add(category);
        drawList();
        list.querySelector('.kb-group[data-category="'+category+'"]')?.focus({preventScroll:true});
      },"kb-group");
      const folded=!q && collapsed.has(category);
      heading.disabled=!!q || !group.length;
      heading.dataset.category=category;
      heading.setAttribute("aria-expanded",String(!folded));
      heading.append(element("span",String(group.length)),icon("chevron-right"));
      list.append(heading);
      for(const rule of group) {
        const row=button(rule.title || "Без названия",()=>{
          if(valid()){selected=rule;render();}
        });
        row.setAttribute("aria-pressed",String(rule===selected));
        row.dataset.category=category;
        row.dataset.kind=info.label;
        row.classList.toggle("kb-folded",folded);
        row.title=info.label+" · "+scopeName(rule);
        if(rule.mode==="always") {
          const pin=icon("bookmark");
          pin.setAttribute("aria-label","Всегда");
          row.append(pin);
        }
        const old=book.rules.find(i=>i.id===rule.id);
        if(book.skipped[rule.id]) row.append(element("small",book.skipped[rule.id],"kb-error"));
        else if(book.changed?.includes(rule.id) && !verified.has(rule.id) && same(old,rule))
          row.append(element("small","Проверить источник"));
        else if(!same(old,rule)) row.append(element("small",old?"Изменено":"Новое"));
        list.append(row);
      }
    }
    if(!list.children.length) list.append(element("small",q?"Нет совпадений":"Правил пока нет"));
  }
  function valid() {
    for(const input of pane.querySelectorAll("input,textarea")) if(!input.reportValidity()) return false;
    return true;
  }
  function render() {
    grid.classList.remove("kb-review");
    pane.replaceChildren();
    pane.scrollTop=0;
    collapsed.delete(selected?.category);
    controls();drawList();
    const r=selected;
    if(!r) {
      const empty=element("div",null,"kb-empty");
      empty.append(element("h3","Добавьте первое правило"),element("p",
        "Выберите категорию и способ подключения. Отделяйте утверждённые требования от поведения кода и советов. Избегайте копирования AGENTS.md."));
      pane.append(empty);return;
    }
    function field(name,key,type="input") {
      const label=element("label",name), input=element(type);
      input.setAttribute("aria-label",name);
      input.required=true;
      if(key==="category") {
        for(const [id,info] of Object.entries(categories)) input.append(new Option(info.label,id));
      } else if(key==="mode") input.append(new Option("По запросу","topic"),new Option("Всегда","always"));
      input.value=key==="sources"?r.sources.join("\n"):r[key];
      input.maxLength=key==="title"?100:key==="id"?48:4000;
      input.oninput=()=>{
        r[key]=key==="sources"?input.value.split("\n").map(v=>v.trim()).filter(Boolean):input.value;
        if(key==="category") collapsed.delete(r.category);
        controls();drawList();tell();
        if(key==="mode" || key==="category") explain();
        if(key==="category") list.querySelector('[aria-pressed=true]')?.scrollIntoView({block:"nearest",inline:"nearest"});
      };
      label.append(input);
      return label;
    }
    const meta=element("div",null,"kb-meta");
    const code=field("ID правила","id");
    const validateCode = () => {
      const id = code.lastChild.value;
      const letters = "abcdefghijklmnopqrstuvwxyz";
      const valid = id.length > 0 && id.length <= 48 && letters.includes(id[0]) &&
        [...id].every(c => (letters+"0123456789_-").includes(c));
      code.lastChild.setCustomValidity(valid ? "" : "Используйте строчные латинские буквы, цифры, дефис и _. Начните с буквы.");
    };
    code.lastChild.addEventListener("input", validateCode);
    validateCode();
    code.lastChild.readOnly=book.rules.some(old=>old.id===r.id);
    meta.append(field("Категория","category","select"),field("Подключение","mode","select"),code);
    const note=element("small");
    function explain() {
      note.textContent=categories[r.category].hint+" "+(r.mode==="always"?
        "Enrich получит текст сразу.":"Enrich увидит название и сможет запросить текст.");
      note.dataset.category=r.category;
    }
    explain();
    const source=field("Источники · один путь от корня проекта на строку","sources","textarea");
    source.lastChild.placeholder="src/service.py#validate";
    source.lastChild.rows=2;
    const text=field("Правило","text","textarea");
    text.lastChild.placeholder="Когда применяется, что должно произойти и как это проверить";
    text.lastChild.rows=7;
    const remove=button("Удалить правило",async()=>{
      if(!await confirmAction(dialog,"Удалить правило?",r.title || r.id,"Удалить")) return;
      draft=draft.filter(v=>v!==r);selected=draft[0];render();tell("Удаление вступит в силу после сохранения.");
    },"kb-remove");
    pane.append(field("Название","title"),meta,note,text,source);
    if(book.changed?.includes(r.id) && !verified.has(r.id)) {
      const alert=element("div",null,"kb-stale");
      alert.append(element("small","Содержимое источника изменилось или файл недоступен. Сверьте правило с кодом."),
        button("Я проверил",()=>{verified.add(r.id);render();tell("Подтверждение вступит в силу после сохранения.");}));
      pane.append(alert);
    }
    pane.append(remove);
  }
  function review() {
    grid.classList.add("kb-review");
    pane.replaceChildren();controls();
    const chosen=new Set();
    const accept=button("В черновик",()=>{
      for(const item of chosen) {
        const idx=draft.findIndex(r=>r.id===item.id);
        if(idx<0) draft.push(item);else draft[idx]=item;
      }
      selected=[...chosen][0];proposals=null;render();
      tell("Проверьте черновик. Для применения нажмите «Сохранить».");
    },"primary");
    accept.disabled=true;
    const header=element("div",null,"kb-actions");
    header.append(element("strong","Предложения · "+proposals.length),button("Отклонить все",()=>{
      proposals=null;render();tell("База не изменена.");
    }),accept);
    pane.append(header);
    for(const item of proposals) {
      const old=draft.find(r=>r.id===item.id);
      const card=element("article"), label=element("label"), pick=element("input");
      pick.type="checkbox";
      pick.onchange=()=>{
        if(pick.checked) chosen.add(item); else chosen.delete(item);
        accept.disabled=!chosen.size;
      };
      label.append(pick,element("strong",item.title));
      card.append(label);
      for(const r of [old,item]) if(r) {
        card.append(element("small",(r===old?"Сейчас":"Предлагается")+" · "+categories[r.category].label+" · "+scopeName(r)+" · "+r.id),
          element("p",(r===old?r.title+"\n":"")+r.text),element("small",r.sources.join(" · ")));
      }
      pane.append(card);
    }
    pane.scrollTop=0;
  }
  wait("Загружаем правила…",async()=>{load(await api(dataPath));if(!Object.keys(book.skipped).length) tell();});
}
