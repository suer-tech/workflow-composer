import {icon} from "./shell.js";

// Share the phase editor's side tab and scroll area. Only draft values are sent
// to the preview endpoint. It never reads the server or invokes a model.
export function monitorContext({dialog,scroll,body,form,options,example,el,api,base,demo,focus}) {
  const side=el("div",null,"phase-side");
  const panel=el("aside",null,"transition-context"), head=el("header");
  const channel=el("select"), content=el("div",null,"context-content request-content");
  channel.setAttribute("aria-label","Канал Intake");
  head.append(el("strong","Контекст перехода"),channel);
  panel.append(head,content);
  panel.setAttribute("aria-label","Контекст Intake");
  side.append(panel);
  side.hidden=true;
  body.append(side);
  const tab=el("button",null,"phase-context-toggle");
  tab.type="button";
  tab.title="Контекст перехода";
  tab.setAttribute("aria-label",tab.title);
  tab.setAttribute("aria-expanded","false");
  tab.append(icon("panel-right"),el("span",tab.title));
  dialog.prepend(tab);
  let current=focus==="schedule" ? "check" : "notification";
  let revision=0,timer,top=0,reveal=false;
  const expanded=new Map();
  function section(parent,name,text,open=false) {
    const details=el("details"), summary=el("summary");
    const key=current+"/"+name;
    details.open=expanded.get(key) ?? open;
    details.ontoggle=()=>{if(details.isConnected) expanded.set(key,details.open);};
    summary.append(el("span",null,"context-tick"),el("span",name));
    details.append(summary,el("pre",text));
    parent.append(details);
  }
  async function render(version) {
    if(!side.isConnected || side.hidden) return;
    const values=options();
    channel.replaceChildren();
    if(values.notifications) channel.add(new Option("Уведомление","notification"));
    channel.add(new Option(values.enabled?"Расписание":"Мониторинг · выключен","check"));
    if(!values.notifications) current="check";
    channel.value=current;
    channel.hidden=channel.options.length===1;
    const alert=current==="notification";
    try {
      if(demo) {
        content.replaceChildren(el("p","Демо · Точная сборка запроса и проверка правил доступны локально."));
        if(alert) section(content,"Входящее сообщение",example(),true);
        else section(content,"Инструкция агента",values.instructions,true);
        return;
      }
      const result=await api(base+"/factory-context",{options:values,channel:current,notification:example()});
      if(!side.isConnected || version!==revision) return;
      content.replaceChildren();
      if(!values.phase_enabled) content.append(el("p","Фаза выключена. Ниже показан пример после включения.","context-note"));
      const target=({enrich:"Enrich",architect:"Architect",plan:"Plan",test_first:"Test-First",
        build:"Build",verify:"Verify",review:"Review",approve:"Approve"})[result.target];
      const action={create:"Создать без запуска",launch:"Создать и запустить",ignore:"Пропустить"}[result.action];
      const description=alert ? "Пример можно изменить в разделе «Формирование задачи»."+
        " Сопоставление правил выполняется без модели." :
        "Только чтение · "+(result.model || "Модель окружения")+" · без запуска в предпросмотре";
      content.append(el("p",description,"context-note"),el("strong",alert?"Вход и правило":"Состав запроса"));
      for(const [name,text] of result.layers) section(content,name,text,alert || name==="Задание агенту");
      if(!alert) section(content,"Полный запрос агента",result.layers.map(pair=>pair[1]).join("\n\n"));
      const out=el("div",null,"phase-output context-content");
      out.append(el("div","Ожидаемый результат","output-title"),el("p",action+
        (result.action==="launch" && target?" → "+target:""),"context-route"));
      if(alert) {
        result.tasks.forEach((task,i)=>section(out,"Текст задачи"+(result.tasks.length>1?" · "+(i+1):""),task.prompt,true));
        if(!result.tasks.length) out.append(el("p","Задача не будет создана."));
        if(result.enrich) {
          out.append(el("small","Диагностика · "+(result.model || "Модель Enrich")));
          section(out,"Запрос Enrich для первой задачи",result.enrich);
        }
      } else {
        out.append(el("p","Сводка и подтверждённые дефекты. Каждая новая причина становится отдельной задачей. Если дефектов нет, запусков не будет."));
        section(out,"Текст задачи","⟨Название⟩\n\nНаблюдения\n⟨Доказательства⟩\n\nПричина\n⟨Первое расхождение⟩\n\nКритерии приёмки\n⟨Проверки⟩"+
          (values.source==="ocr"?"\n\nОбработки · ⟨ID⟩":""),true);
      }
      content.append(out);
    } catch(e) {
      if(version===revision) content.replaceChildren(el("p",e.message,"factory-error"));
    } finally {
      if(version===revision && reveal && side.isConnected) {
        reveal=false;
        if(dialog.clientWidth<850) side.scrollIntoView({block:"start"});
        else scroll.scrollTop=0;
      }
    }
  }
  function refresh(immediate=false) {
    clearTimeout(timer);
    const version=++revision;
    if(side.hidden) return;
    if(immediate) render(version);
    else timer=setTimeout(()=>render(version),200);
  }
  channel.onchange=()=>{current=channel.value;refresh(true);};
  form.addEventListener("input",()=>refresh());
  tab.onclick=()=>{
    const open=side.hidden;
    if(open) top=scroll.scrollTop;
    side.hidden=!open;
    dialog.classList.toggle("with-context",open);
    tab.setAttribute("aria-expanded",String(open));
    reveal=open;
    refresh(true);
    if(!open) scroll.scrollTop=top;
  };
  return refresh;
}
