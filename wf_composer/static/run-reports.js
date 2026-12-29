import {inline,markdownHeading,tableCells,tableDivider} from "./text-format.js";
import {findingPanel} from "./findings.js";

function el(tag,text,cls) {
  const item=document.createElement(tag);
  if(text!=null) item.textContent=text;
  if(cls) item.className=cls;
  return item;
}

function button(name,action) {
  const item=el("button",name);
  item.type="button";item.onclick=action;
  return item;
}

// A small read-only renderer for the headings and usage tables produced by phase_delivery.
// Agent-provided HTML, links and scripts always remain plain text.
function reportBody(text) {
  const view=el("div",null,"report-reading");
  let table,code;
  for(const line of text.replaceAll("\r\n","\n").split("\n")) {
    if(line.startsWith('~~~') || line.startsWith(String.fromCharCode(96).repeat(3))) {
      if(code) code=null;
      else {code=el("pre"); view.append(code);}
      continue;
    }
    if(code) {code.append(line+"\n");continue;}
    if(line.startsWith("| ") && line.endsWith(" |")) {
      if(tableDivider(line)) continue;
      const isHeading=!table;
      if(!table) {
        const scroller=el("div",null,"report-table");
        table=el("table");scroller.append(table);view.append(scroller);
      }
      const row=el("tr");
      for(const cell of tableCells(line)) row.append(el(isHeading?"th":"td",cell));
      table.append(row);
      continue;
    }
    table=null;
    const heading=markdownHeading(line);
    if(heading && heading.depth<=4) view.append(el("h"+(heading.depth+2),heading.title));
    else if(line.trim()) {
      const row=el("p");
      inline(row,line);
      view.append(row);
    }
  }
  return view;
}

export function runReports(ctx,path,live) {
  const section=el("section",null,"run-reports");
  section.tabIndex=-1;
  section.setAttribute("aria-label","Отчёты и артефакты");
  const head=el("header"), count=el("span"), completion=el("div",null,"report-completion");
  head.append(el("h3","Отчёты и артефакты"),count,completion);
  if(ctx.taskUsage) head.insertBefore(ctx.btn("Расход по задаче",ctx.taskUsage),completion);
  section.append(head);
  if(!path) {
    section.append(el("p",ctx.demo ? "В демо отчёты не создаются. Запустите задачу в локальном проекте." :
      "После запуска здесь появятся результаты фаз, проверки и итоговый отчёт по задаче.","report-empty"));
    return {section,completion};
  }
  const layout=el("div",null,"report-layout"), list=el("div",null,"report-files");
  const reader=el("div",null,"report-reader"), top=el("div",null,"report-top"), title=el("strong");
  const view=el("div"), filter=el("input"), files=el("div"), report=button("Открыть отчёт",()=>open());
  filter.type="search";filter.placeholder="Найти файл или Story";filter.setAttribute("aria-label","Поиск артефактов");
  let data="",name="",key="",sequence=0,signature,revision,source=false;
  let selectedMap;
  const label=file=>file.name==="test_paths.md"?"Карта ветвлений":
    file.name==="branch-report.json"?"Замеры pytest":file.name;
  const raw=button("Исходник",()=>{source=!source;render();});
  const copy=button("Копировать",async()=>{
    try {await navigator.clipboard.writeText(data);copy.textContent="Скопировано";}
    catch {copy.textContent="Нет доступа";}
  });
  const save=button("Скачать",()=>{
    const link=el("a");
    link.download=name;link.href=URL.createObjectURL(new Blob([data],{type:"text/plain;charset=utf-8"}));
    link.click();setTimeout(()=>URL.revokeObjectURL(link.href),1000);
  });
  function render() {
    raw.textContent=source?"Читать":"Исходник";
    raw.hidden=key!=="report";
    copy.hidden=save.hidden=false;
    view.className=key==="report"?"mon-report":"mon-output";
    view.replaceChildren(key==="report" && !source?reportBody(data):el("pre",data));
  }
  function mark() {
    report.setAttribute("aria-pressed",String(key==="report"));
    for(const item of files.querySelectorAll("button")) item.setAttribute("aria-pressed",String(item.dataset.path===key));
  }
  async function open(file) {
    const current=++sequence;
    key=file?.path || "report";name=file?.name || "summary_report.md";
    selectedMap=name==="test_paths.md"?{...file}:undefined;
    mark();source=false;
    title.textContent=file?[file.story_id,label(file),label(file)!==file.name && file.name].filter(Boolean).join(" · "):"Итоговый отчёт";
    raw.hidden=copy.hidden=save.hidden=true;copy.textContent="Копировать";
    view.replaceChildren(el("p","Загрузка…"));
    try {
      const result=await ctx.api(path+(file?"/artifact?path="+encodeURIComponent(file.path):"/report"));
      if(!live() || sequence!==current) return;
      data=result.content ?? result.text ?? result.report ?? result;
      render();
    } catch(e) {
      if(sequence===current) view.replaceChildren(el("p",e.message),button("Повторить",()=>open(file)));
    }
  }
  if(!ctx.demo) head.append(button("История версий",async()=>{
    const current=++sequence;
    selectedMap=undefined;key="history";mark();title.textContent="Решения и версии";
    raw.hidden=copy.hidden=save.hidden=true;
    view.replaceChildren(el("p","Загрузка…"));
    try {
      const rows=await ctx.api(path+"/versions");
      if(!live() || sequence!==current)return;
      view.replaceChildren();view.className="mon-output";
      for(const row of rows.reverse()) {
        const card=el("details"), label={rejected:"Возврат",pending:"На проверке"}[row.status] || (row.current?"Актуальная":"Архив");
        card.append(el("summary",[row.number,row.phase,row.story,label].filter(Boolean).join(" · ")));
        if(row.reason)card.append(el("p",row.reason));
        for(const r of row.reviews)card.append(el("p",[r.reviewer,r.verdict,r.feedback].join(" · ")));
        if(row.diff)card.append(el("pre",row.diff));
        if(card.children.length===1)card.append(el("p","Дополнительных замечаний нет."));
        view.append(card);
      }
      if(!rows.length)view.append(el("p","Пока нет готовых результатов."));
    } catch(e){if(sequence===current)view.replaceChildren(el("p",e.message));}
  }));
  filter.oninput=()=>{
    const needle=filter.value.trim().toLowerCase();
    let matches=0;
    for(const item of files.querySelectorAll("button")) {
      item.hidden=![item.textContent,item.title].some(value=>value.toLowerCase().includes(needle));
      if(!item.hidden) matches++;
    }
    files.lastChild.hidden=matches>0;
  };
  const findings=findingPanel(el);
  function update(state) {
    findings.update(state.findings);
    const artifacts=state.artifacts || [];
    const next=JSON.stringify([artifacts,state.status]);
    if(signature===next) return;
    signature=next;
    const available=artifacts.some(a=>a.name==="summary_report.md");
    const items=artifacts.filter(a=>a.name!=="summary_report.md");
    const wasAvailable=!report.disabled;
    report.disabled=!available;
    count.textContent="Файлы · "+artifacts.length;
    files.replaceChildren(...items.map(file=>{
      const item=button("",()=>open(file));
      item.dataset.path=file.path;
      item.title=file.name;
      item.append(el("span",label(file)));
      if(file.story_id) item.append(el("small",file.story_id));
      return item;
    }),el("p",items.length?"Ничего не найдено":"Файлов пока нет.","mon-muted"));
    filter.hidden=!items.length;
    filter.oninput();
    const latest=selectedMap && items.find(a=>a.name===selectedMap.name && a.story_id===selectedMap.story_id);
    if(latest && (latest.path!==key || latest.version!==selectedMap.version)) open(latest);
    else if(!key || key==="report" && (revision!==state.revision || !wasAvailable) || key!=="report" && !items.some(a=>a.path===key)) {
      if(available) open();
      else {
        selectedMap=undefined;key="";sequence++;title.textContent="Итоговый отчёт";copy.hidden=raw.hidden=save.hidden=true;
        view.replaceChildren(el("p",["failed","stopped","done"].includes(state.status) ?
          "Для этого запуска итоговый отчёт не создан." : "Отчёт будет доступен после выполнения фаз.","mon-muted"));
      }
    }
    revision=state.revision;mark();
  }
  top.append(title,raw,copy,save);reader.append(top,view);
  list.append(report,filter,files);layout.append(list,reader);section.append(findings.panel,layout);
  return {section,completion,update};
}
