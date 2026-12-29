import {monitorContext} from "./monitor-context.js";
import {inspectFactory} from "./factory-readiness.js";
import {INTAKE_STEPS,enabledIntakeSteps} from "./graph.js";
import {icon,trackDraft,hasDraft,confirmDiscard,confirmAction} from "./shell.js";

const intakeDrafts=new Map();
export async function showFactory({project,api,demo,el,field,graph,step=null,tools=false}) {
  const base="/projects/"+encodeURIComponent(project.id);
  let state=await api(base+"/factory"), saveMonitor, busy=false, explicit=false,discard=false;
  const draftKey=(demo?"demo":"local")+project.id;
  const dialog=el("dialog",undefined,"factory");
  dialog.setAttribute("aria-label",tools?"Инструменты фабрики":"Настройки Intake");
  const content=el("section",null,"factory-content");
  const error=el("p","","factory-error");
  error.setAttribute("role","alert");
  const note=el("p","","factory-note");
  note.setAttribute("role","status");
  function button(label,fn,cls) {
    const b=el("button",label,cls);
    b.type="button";
    b.onclick=async()=>{
      if(busy) return;
      busy=true;
      b.disabled=true;
      error.textContent=note.textContent="";
      try { await fn(); } catch(e) { error.textContent=e.message; error.scrollIntoView({block:"nearest"}); }
      finally { busy=false; b.disabled=false; }
    };
    return b;
  }
  async function leave() {
    if(discard || explicit) return true;
    if(hasDraft(dialog)) {
      if(saveMonitor) { if(!await saveMonitor()) return false; }
      else if(!await confirmDiscard(dialog)) return false;
    }
    return true;
  }
  const close=button("",async()=>{
    if(!await leave()) return;
    dialog.close();
    dialog.remove();
    if(graph?.isFactoryBoard) {
      graph.updateMonitoring(await api(base+"/factory-phase"));
      await graph.refreshPrompts?.();
    }
  },"factory-close");
  close.title=tools?"Закрыть инструменты фабрики":"Сохранить и закрыть настройки Intake";
  close.setAttribute("aria-label",close.title);
  close.append(icon("x"));
  dialog.oncancel=e=>{e.preventDefault();close.click();};
  dialog.addEventListener("click",event=>{
    if(event.target!==dialog || !dialog.classList.contains("phase-dialog")) return;
    const rect=dialog.getBoundingClientRect();
    if(event.clientX<rect.left || event.clientX>rect.right || event.clientY<rect.top || event.clientY>rect.bottom) close.click();
  });
  function showTools() {
    const header=el("header");
    header.append(icon("workflow"),el("h2","Инструменты фабрики"),close);
    dialog.replaceChildren(header,error,note,content);
    content.replaceChildren();
    if(state.options.description) {
      const about=el("details",null,"factory-about");
      about.append(el("summary",state.options.name || "Описание фабрики"),el("p",state.options.description));
      content.append(about);
    }
    if(!demo) content.append(button("Готовность",()=>inspectFactory(dialog,{api,base,el,btn:button})));
    if(graph?.getConfig && !graph.isFactoryBoard) {
      content.append(button("Взять карту текущей задачи",async()=>{
        if(!await confirmAction(dialog,"Заменить карту проекта?","Эта карта будет применяться к новым задачам.","Заменить")) return;
        state.config=await api(base+"/workflow",{config:graph.getConfig()});
        note.textContent="Карта текущей задачи сохранена для новых задач проекта.";
      }));
    }
    transfer();
  }
  const localHint="Демо · Настройки хранятся в памяти. Для расписания, доступа к файлам и агентам откройте локальный Composer.";
  function monitor(focus=step) {
    dialog.classList.add("phase-dialog","editing-phase");
    close.classList.add("phase-close");
    const form=el("form"), fields={};
    const values={watch_fixes:false,isolated_history:false,automation:"manual",wait_hours:24,wait_limit:10,retention_days:0,sequence:false,
      trust_checks:false,release_waiting:false,ocr_proof:false,auto_slice:false,integrate:false,recover_reads:false,intake:"continuous",batch_size:5,parallel:1,queue_limit:50,phase_enabled:true,rules:[],unmatched:"inherit",...state.options,...intakeDrafts.get(draftKey)};
    const add=(parent,key,label,type="text",options={})=>{
      const {wrap,input}=field(label,type,{...options,value:values[key]});
      if(type==="checkbox") input.checked=values[key];
      if(type==="number") {
        input.min=1; input.max=({limit:10,parallel:8,batch_size:1000,queue_limit:1000})[key] || 43200; input.required=true;
      }
      fields[key]=input;
      parent.append(wrap);
      return input;
    };
    const frame=el("div",null,"phase-form");
    frame.dataset.lane="monitoring";
    frame.dataset.editing="";
    const scroll=el("div",null,"phase-dialog-scroll"), body=el("div",null,"phase-dialog-body");
    const phaseHeader=el("header",null,"phase-dialog-heading"), phaseTitle=el("h2","Intake");
    phaseTitle.prepend(icon("activity"));
    const toggle=el("button",null,"timeline-phase-switch");
    toggle.type="button";
    toggle.setAttribute("role","switch");
    toggle.setAttribute("aria-label","Фаза Intake");
    phaseHeader.append(phaseTitle,toggle,close);
    body.append(content);
    scroll.append(phaseHeader,error,body);
    frame.append(scroll);
    dialog.replaceChildren(frame);
    const general=el("div",null,"timeline-general");
    form.className="timeline-editor";
    form.append(general);
    const sections={};
    function group(name,title) {
      const section=el("div",null,"timeline-group");
      section.dataset.stage=name;
      if(title) section.append(el("div",title,"timeline-stage-title"));
      const list=el("ol",null,"workflow-steps");
      section.append(list);
      form.append(section);
      return list;
    }
    const inputs=group("execution"), routing=group("gate","Обработка");
    function stage(key,channel=null) {
      const li=el("li",null,"intake-stage");
      li.style.setProperty("--indent",Object.keys(sections).length*5+"%");
      li.dataset.intakeStep=li.dataset.step=key;
      if(focus===key) li.dataset.target="";
      if(channel) {
        const input=add(li,channel.key,channel.label,"checkbox");
        input.parentElement.className="graph-field";
        input.previousElementSibling.textContent=INTAKE_STEPS[key];
        input.parentElement.prepend(input);
        input.title=channel.label;
      }
      const area=el("details",null,"timeline-disclosure");
      area.append(el("summary",channel?.detail || INTAKE_STEPS[key]));
      area.open=focus===key;
      li.append(area);
      (channel?inputs:routing).append(li);
      sections[key]=li;
      return area;
    }
    const inbox=stage("notifications",{key:"notifications",label:"Приём уведомлений",detail:"Условия приёма"});
    const check=stage("schedule",{key:"enabled",label:"По расписанию",detail:"Расписание и лимиты"});
    const watch=stage("watch_fixes",{key:"watch_fixes",label:"Контроль исправлений",detail:"Планы наблюдения"});
    watch.append(el("small","Для OCR. Читает метаданные обработок по расписаниям из Journal. Не создаёт задач и не вызывает модель."));
    const rulesPanel=stage("rules"), formation=stage("formation"), launch=stage("intake_action");
    const checkHint=el("small"), checkGrid=el("div",undefined,"factory-grid");
    const launchGrid=el("div",undefined,"factory-grid");
    const master=el("input");
    master.type="checkbox";
    master.checked=values.phase_enabled;
    fields.phase_enabled=master;
    toggle.onclick=()=>{
      master.checked=!master.checked;
      source.onchange();
      refreshContext(true);
    };
    const {enabled:schedule,notifications}=fields;

    const row=el("div",undefined,"factory-grid");
    const intake=add(row,"intake","Режим приёма","select",{items:[["single","До первой задачи"],["batch","Пакетный"],["continuous","Непрерывный"]]});
    const source=add(row,"source","Источник","select",{items:[["project","Файлы проекта"],["ocr","OCR · сервер и уведомления"]]});
    add(launchGrid,"mode","Действие по умолчанию","select",{items:[["create","Создать задачи"],["launch","Создать и запустить"]]});
    add(launchGrid,"parallel","Одновременно в работе","number");
    const amount=add(row,"batch_size","Задач в пакете","number");
    add(launchGrid,"queue_limit","Предел очереди","number");
    const interval=add(checkGrid,"interval","Интервал, мин","number");
    add(checkGrid,"limit","Лимит за проверку","number");
    const hint=el("small","","factory-hint");
    general.append(row);
    inbox.append(hint);
    if(!demo) {
      const delivery=el("details",null,"timeline-disclosure");
      const quote=value=>"'"+value.replaceAll("'","''")+"'";
      const command="py -m wf_composer --port "+(window.location.port || "80")+" --data-dir "+quote(state.data_dir)+" --notify-ocr "+quote(project.path);
      delivery.append(el("summary","Доставка с сервера"),
        el("p","Настройте пересылку сообщений на компьютер с Composer. Передавайте текст каждого уведомления в UTF-8 на стандартный ввод локальной команды PowerShell."),
        el("code",command),el("p","SSH используется только для чтения данных. Для входящих сообщений нужен отдельный отправитель."));
      inbox.append(delivery);
    }
    const activation=el("small",null,"intake-activation");
    general.append(activation);
    check.append(checkHint,checkGrid);
    launch.append(launchGrid);
    rulesPanel.classList.add("factory-rules");
    formation.classList.add("factory-rules");
    const caption=rulesPanel.firstChild;
    const list=el("div",undefined,"notice-list");
    const fallback=el("div");
    const choices=[["inherit","Как в настройках фазы"],["create","Создать без запуска"],["ignore","Пропустить"]];
    add(fallback,"unmatched","Остальные уведомления","select",{items:choices});
    const rows=structuredClone(values.rules);
    // Keep a single editable template per rule, including when rules move.
    const templates=field("Для правила","select");
    const title=field("Название задачи","text",{placeholder:"По умолчанию"});
    const instruction=field("Задание для Enrich","textarea",{placeholder:"Что проверить при этом событии"});
    title.input.maxLength=140;
    instruction.input.maxLength=4000;
    instruction.input.rows=5;
    const templateFields=el("div",undefined,"notice-template");
    templateFields.append(templates.wrap,title.wrap,instruction.wrap,
      el("small","В названии и задании можно использовать {tag}, {id} и {short_id}. Текст уведомления прикладывается автоматически."));
    const templateHint=el("small");
    let selected;
    const ruleName=rule=>rule.match.trim().split("\n")[0] || "Новое правило";
    function selectTemplate(preferred=selected) {
      const available=rows.filter(r=>r.action!=="ignore");
      selected=available.includes(preferred) ? preferred : available[0];
      if(generated) sample.input.value=exampleForRule();
      clearResult();
      templates.input.replaceChildren();
      for(const rule of available) {
        const index=rows.indexOf(rule);
        templates.input.add(new Option((index+1)+" · "+ruleName(rule),index,false,rule===selected));
      }
      templateFields.hidden=!selected;
      templateHint.hidden=!!selected;
      templateHint.textContent="Для своего названия и задания добавьте правило отбора с действием, которое создаёт задачу.";
      title.input.value=selected?.title || "";
      instruction.input.value=selected?.instructions || "";
    }
    templates.input.onchange=()=>selectTemplate(rows[templates.input.value]);
    title.input.oninput=()=>{selected.title=title.input.value;};
    instruction.input.oninput=()=>{selected.instructions=instruction.input.value;};
    let refreshContext=()=>{};
    const clearResult=()=>{previewText.replaceChildren();refreshContext();};
    function drawRules(expand=-1) {
      caption.textContent=INTAKE_STEPS.rules+" · "+rows.length;
      selectTemplate(rows[expand]);
      list.replaceChildren();
      rows.forEach((rule,index)=>{
        const card=el("details"), summary=el("summary"), head=el("span");
        const number=el("small",String(index+1).padStart(2,"0"));
        const body=el("div",undefined,"notice-fields");
        const refresh=()=>{
          head.textContent=ruleName(rule);
          const option=templates.input.querySelector('option[value="'+index+'"]');
          if(option) option.text=(index+1)+" · "+head.textContent;
          if(generated && selected===rule) sample.input.value=exampleForRule();
        };
        summary.append(number,head);
        card.append(summary,body);
        card.open=index===expand;
        const controls=el("div",undefined,"factory-options");
        function input(key,label,type,options={}) {
          const f=field(label,type,{...options,value:rule[key]});
          f.input.oninput=()=>{rule[key]=f.input.value;refresh();};
          body.append(f.wrap);
          return f.input;
        }
        input("match","Любая из фраз, по одной на строку","textarea",{placeholder:"Например, Не заполнено обязательное поле"}).maxLength=512;
        const action=input("action","Действие","select",{items:choices});
        action.onchange=()=>{rule.action=action.value;selectTemplate(rule);};
        const editTemplate=button("Настроить задачу",()=>{
          selectTemplate(rule);
          formation.open=true;
          formation.scrollIntoView({block:"start"});
          title.input.focus({preventScroll:true});
        });
        const sync=()=>{editTemplate.hidden=rule.action==="ignore";};
        action.addEventListener("change",sync);
        controls.append(editTemplate);
        sync();refresh();
        function move(delta) {
          const to=index+delta;
          [rows[to],rows[index]]=[rows[index],rows[to]];
          drawRules(to);
        }
        if(index) controls.append(button("Выше",()=>move(-1)));
        if(index<rows.length-1) controls.append(button("Ниже",()=>move(1)));
        controls.append(button("Удалить правило",async()=>{
          if(!await confirmAction(dialog,"Удалить правило?",head.textContent,"Удалить")) return;
          rows.splice(index,1);
          drawRules();
        }));
        body.append(controls);list.append(card);
      });
    }
    const addRule=button("+ Добавить правило",()=>{
      if(rows.length>=32) throw Error("Допустимо до 32 правил.");
      rows.push({match:"",action:"inherit",title:"",instructions:""});
      drawRules(rows.length-1);
      list.lastElementChild.querySelector("textarea").focus();
    });
    const sample=field("Пример уведомления","textarea",{placeholder:"Вставьте пример для проверки без создания задачи"});
    sample.input.maxLength=16000;
    let generated=false;
    sample.input.oninput=()=>{generated=false;};
    function exampleForRule() {
      const phrase=selected ? ruleName(selected) : "Пример уведомления";
      return source.value==="ocr" ? "#OCR0001 · "+phrase+"\n/trace 00000000-0000-4000-8000-000000000001" : phrase;
    }
    const example=()=>sample.input.value.trim() ? sample.input.value : exampleForRule();
    const previewText=el("div",undefined,"notice-preview");
    previewText.setAttribute("role","status");
    const preview=button("Проверить пример",async()=>{
      if(demo) throw Error(localHint);
      const result=await api(base+"/factory-preview",{options:options(),notification:example()});
      const action={create:"Создать без запуска",launch:"Создать и запустить",ignore:"Пропустить"}[result.action];
      previewText.replaceChildren(el("small","Предпросмотр · действие не выполнено"),el("strong",result.matched+" · "+action),
        ...result.tasks.map(t=>el("p",t.prompt)));
      previewText.scrollIntoView({block:"nearest"});
    });
    const previewTools=el("div",undefined,"factory-options");
    previewTools.append(preview,button("Подставить пример",()=>{
      generated=true;
      sample.input.value=exampleForRule();
      clearResult();
    }));
    const rulesBody=el("div",undefined,"factory-rule-body");
    const filterHint=el("small"), resultHint=el("small");
    rulesPanel.append(filterHint,rulesBody);
    rulesBody.append(el("small","Срабатывает первое совпадение без учёта регистра. Правила применяются только к уведомлениям."),list,addRule,fallback);
    const previewBody=el("div",undefined,"factory-rule-body");
    previewBody.append(templateHint,templateFields,sample.wrap,previewTools,previewText);
    formation.append(resultHint,previewBody);
    drawRules();
    form.addEventListener("input",()=>previewText.replaceChildren());
    source.onchange=()=>{
      if(generated) sample.input.value=exampleForRule();
      toggle.setAttribute("aria-checked",String(master.checked));
      frame.dataset.active=String(master.checked);
      toggle.textContent=master.checked?"Включена":"Выключена";
      toggle.title=master.checked?"Выключить Intake":"Включить Intake";
      notifications.disabled=schedule.disabled=!master.checked;
      fields.watch_fixes.disabled=!master.checked || source.value!=="ocr";
      if(source.value!=="ocr") fields.watch_fixes.checked=false;
      activation.textContent=!master.checked ? "Чтобы настроить каналы, включите Intake в заголовке." :
        demo ? localHint : "Выберите каналы. После изменения каналов нажмите «Запуск» на карте фабрики.";
      amount.closest("label").hidden=intake.value!=="batch";
      const active=enabledIntakeSteps({phase_enabled:master.checked,notifications:notifications.checked,
        enabled:schedule.checked,watch_fixes:fields.watch_fixes.checked,mode:fields.mode.value});
      for(const [key,section] of Object.entries(sections)) section.dataset.active=String(active[key]);
      checkHint.textContent=
        state.next_at && master.checked && schedule.checked && values.interval===interval.valueAsNumber ?
        "Следующая проверка "+new Date(state.next_at*1000).toLocaleString("ru-RU") :
        "После запуска агент сразу проверит источник в режиме чтения и повторит проверку через заданный интервал. Composer должен оставаться запущенным.";
      rulesBody.hidden=previewBody.hidden=!notifications.checked;
      filterHint.hidden=notifications.checked;
      filterHint.textContent="Приём уведомлений выключен. Для проверки источника критерии отбора задаются в инструкции агента мониторинга.";
      resultHint.hidden=!schedule.checked;
      resultHint.textContent="По результатам мониторинга каждая подтверждённая причина становится задачей с доказательствами и критериями приёмки. Пример доступен в контексте перехода.";
      hint.textContent=demo ? "Приём уведомлений можно настроить для просмотра карты. Доставка доступна только в локальном Composer." : "После запуска Composer ждёт входящие сообщения через локальный канал доставки. "+
        (source.value==="ocr" ? "В сообщении нужен pipeline_run_id или /trace с полным ID обработки. Intake передаёт уведомление и ID без вызова модели. Enrich сверит документы и трассировку и определит, есть ли дефект. "+
          (state.connected?"Локальный SSH-адаптер привязан.":"Для чтения данных OCR привяжите SSH.") :
          "Для каждого нового сообщения применяются правила отбора.");
      if(!demo && intake.value==="single") hint.textContent+=" Приём остановится после первой новой задачи.";
      if(!demo && intake.value==="batch") hint.textContent+=" Приём закроется после создания заданного числа новых задач.";
    };
    intake.onchange=source.onchange;
    schedule.onchange=()=>{
      source.onchange();
      if(schedule.checked) check.open=true;
    };
    notifications.onchange=source.onchange;
    fields.watch_fixes.onchange=source.onchange;
    fields.mode.onchange=source.onchange;
    interval.oninput=source.onchange;
    source.onchange();
    const assignment=el("details",undefined,"timeline-disclosure");
    assignment.append(el("summary","Промпт мониторинга"),el("small","Применяется только при самостоятельной проверке источника. Полученные уведомления проходят через правила отбора без вызова модели."));
    const location=add(assignment,"location","Где и как проверять","textarea",{placeholder:"Например, logs/errors.log и связанные изменения в src/"});
    location.rows=2;
    const instructions=add(assignment,"instructions","Задание агенту","textarea",{required:true});
    instructions.rows=8;
    const modelRow=el("div",undefined,"factory-grid");
    const model=add(modelRow,"model","Модель мониторинга","select",{items:[["","Модель окружения"],["cli/default","Codex CLI"]]});
    if(values.model && !model.value) model.add(new Option(values.model,values.model,true,true));
    api("/models").then(items=>{
      if(!model.isConnected) return;
      for(const entry of items) {
        const id=typeof entry==="string" ? entry : entry.id ?? entry.slug ?? entry.model;
        if(!id) continue;
        if(entry.default) model.options[0].text="Авто · "+id.split("/").at(-1);
        if(!Array.from(model.options).some(o=>o.value===id)) model.add(new Option(entry.display_name || id,id));
      }
    }).catch(()=>{});
    check.append(modelRow,assignment);
    add(launchGrid,"branch","Базовая ветка","text",{placeholder:"Текущая ветка Git"});
    add(launchGrid,"isolated_history","Контрольный запуск без истории проекта","checkbox");
    const decisions=el("details",null,"timeline-disclosure factory-decisions");
    const policy=el("div",null,"factory-grid");
    decisions.append(el("summary","Согласования и порядок работы"),policy);
    launch.append(decisions);
    const level=add(policy,"automation","Режим согласований","select",{items:[
      ["manual","Ручной"],["guarded","Авторазбор"],["auto","Автоматический"]]});
    const explanation=el("small");
    decisions.append(explanation);
    const sequence=add(policy,"sequence","Передавать принятый коммит следующей задаче","checkbox");
    const release=add(policy,"release_waiting","Освобождать место для независимых задач","checkbox");
    add(policy,"wait_limit","Предел нерешённых задач","number").max=1000;
    add(policy,"wait_hours","Напомнить об ожидании, ч","number").max=8760;
    add(policy,"trust_checks","Разрешить запоминание проверок","checkbox");
    add(policy,"ocr_proof","Проверять доказательства OCR","checkbox");
    add(policy,"auto_slice","Принимать разбиение без спорных Story","checkbox");
    add(policy,"recover_reads","Возобновлять безопасные этапы чтения","checkbox");
    const integrate=add(policy,"integrate","Обновлять локальную базу после проверок","checkbox");
    const retention=add(policy,"retention_days","Хранить объединённые копии, дней","number");
    retention.min=0;retention.max=3650;
    decisions.append(el("small","При передаче коммита задачи выполняются по одной. Общая ветка меняется только при отдельно включённой интеграции. Срок 0 хранит рабочие копии бессрочно."));
    function policyHint(){
      explanation.textContent=level.value==="manual"?"Маршрут после Enrich выбираете вы. Передача в разработку доступна только при подтверждённом дефекте и согласии судьи.":
        level.value==="guarded"?"Доказанная ложная тревога закрывается без Build. Передача в разработку требует вашего решения.":
        "Маршрут без возражений судьи выбирается автоматически. Approve требует успешных Verify и Review для текущего дерева. Спорные случаи, риски и явно ручные этапы остаются человеку.";
      explanation.textContent+=" Уточните режим в Enrich → Выбор маршрута. При наследовании настроек ручное согласование Enrich сохраняет выбор за вами.";
      if(sequence.checked){fields.parallel.value=1;release.checked=false;}
      fields.parallel.disabled=release.disabled=sequence.checked;
      integrate.disabled=!sequence.checked || level.value!=="auto";
      if(integrate.disabled)integrate.checked=false;
    }
    level.onchange=sequence.onchange=policyHint;
    policyHint();
    if(!demo && state.queue_paused!=null) {
      const queue=el("div",null,"intake-queue");
      const pause=button("",async()=>{
        const result=await api(base+"/factory-control",{action:state.queue_paused?"resume_queue":"pause_queue"});
        state.queue_paused=!!result.runtime.queue_paused;
        updateQueue();
      });
      const description=el("small");
      function updateQueue() {
        pause.textContent=state.queue_paused?"Возобновить очередь":"Пауза очереди";
        description.textContent=state.queue_paused?"Очередь на паузе. После возобновления ожидающие задачи смогут запуститься.":
          "Пауза отложит запуск следующих задач. Приём уведомлений и текущие запуски продолжатся.";
      }
      updateQueue();
      queue.append(description,pause);
      launch.append(queue);
    }
    function options() {
      return {...state.options,...Object.fromEntries(Object.entries(fields).map(([k,f])=>[k,f.type==="checkbox" ? f.checked :
        f.type==="number" ? f.valueAsNumber : f.value.trim()])),rules:rows};
    }
    const initial=JSON.stringify(options());
    const applyRow=el("div",null,"factory-options factory-apply");
    async function exit(){
      dialog.close();dialog.remove();
      if(graph?.isFactoryBoard) graph.updateMonitoring(await api(base+"/factory-phase"));
    }
    const cancel=button("Отменить",async()=>{discard=true;intakeDrafts.delete(draftKey);await exit();});
    const keep=button("Сохранить черновик и закрыть",async()=>{
      intakeDrafts.set(draftKey,options());await exit();
    });
    const commit=button("Применить к новым поступлениям",async()=>{
      if(await saveMonitor()){intakeDrafts.delete(draftKey);await exit();}
    },"primary");
    applyRow.append(cancel,keep,commit);
    function changed(){
      const now=options();
      const routing=rows=>JSON.stringify(rows.map(r=>[r.match,r.action]));
      const moreLaunches=values.unmatched!=="inherit" && now.unmatched==="inherit" ||
        (values.unmatched!=="inherit" || values.rules.some(r=>r.action!=="inherit")) &&
          routing(now.rules)!==routing(values.rules);
      explicit=!!intakeDrafts.has(draftKey) || (now.mode==="launch" && state.options.mode!=="launch") ||
        ["automation","sequence","release_waiting","trust_checks","integrate","auto_slice","recover_reads",
         "retention_days","ocr_proof","watch_fixes","isolated_history"].some(k=>now[k]!==values[k]) ||
        now.parallel>values.parallel || now.batch_size>values.batch_size ||
        (now.mode==="launch" && (now.interval<values.interval ||
          now.intake==="continuous" && values.intake!=="continuous" ||
          now.intake==="batch" && values.intake==="single" ||
          moreLaunches)) ||
        (now.enabled && !values.enabled && now.mode==="launch") ||
        (now.notifications && !values.notifications && now.mode==="launch");
      if(demo)explicit=false;
      applyRow.hidden=!explicit && !error.textContent;
      close.title=explicit?"Закрыть без применения":"Сохранить и закрыть настройки Intake";
      close.setAttribute("aria-label",close.title);
    }
    form.addEventListener("change",changed);
    form.addEventListener("input",changed);
    form.append(applyRow);
    changed();
    trackDraft(form,()=>JSON.stringify(options())!==initial);
    saveMonitor=async()=>{
      if(!form.reportValidity()) return false;
      try {state=await api(base+"/factory",{options:options(),revision:state.policies?.[0]?.revision});}
      catch(e){explicit=true;applyRow.hidden=false;close.title="Закрыть без применения";throw e;}
      return true;
    };
    form.onsubmit=e=>e.preventDefault();
    form.addEventListener("invalid",event=>{
      for(let node=event.target.parentElement;node!==form;node=node.parentElement) {
        if(node.tagName==="DETAILS") node.open=true;
      }
    },true);
    content.append(form);
    refreshContext=monitorContext({dialog,scroll,body,form,options,example,el,api,base,demo,focus});
    const target=sections[focus];
    if(target) requestAnimationFrame(()=>{
      if(!target.isConnected) return;
      target.tabIndex=-1;
      target.focus({preventScroll:true});
      target.scrollIntoView({block:"nearest"});
    });
  }

  function transfer() {
    const file=el("input");
    file.type="file"; file.accept=".json,application/json"; file.hidden=true;
    const strategy=field("Инструкции при импорте","select",{items:[["replace","Заменить полностью"],["merge","Объединить по ролям"]]});
    const load=button("Импортировать JSON",()=>file.click());
    file.onchange=async()=>{
      try {
        if(!file.files[0]) return;
        const template=JSON.parse(await file.files[0].text());
        if(template.format!=="workflow-composer/project-v1") throw Error("Неизвестный формат шаблона.");
        const merge=strategy.input.value==="merge";
        const diff=await api(base+"/factory-template-preview",{...template,import_mode:strategy.input.value});
        const changes=diff.map(({phase,role,before,after})=>phase+" · "+role+"\n− "+before+"\n+ "+after);
        const text="Карта и параметры Intake будут заменены. Приём остановится до запуска. "+
          (merge?"Отсутствующие роли сохранятся.":"Отсутствующие роли будут сброшены.")+
          "\nРежим · "+(template.options?.automation || "manual")+
          (template.options?.integrate?" · интеграция в локальную базу":"")+
          "\nИзменения инструкций · "+changes.length+"\n"+changes.join("\n\n");
        if(!await confirmAction(dialog,"Заменить настройки проекта?",text,"Импортировать")) return;
        state=await api(base+"/factory-template",{...template,import_mode:strategy.input.value});
        intakeDrafts.delete(draftKey);
        project.factory_enabled=state.options.phase_enabled;
        project.factory_name=state.options.name;
        showTools();
        note.textContent="Шаблон загружен. Приём ожидает запуска.";
      } catch(e) {error.textContent=e.message;}
      finally { file.value=""; }
    };
    const download=button("Скачать шаблон",async()=>{
      const data=await api(base+"/factory-template");
      const link=el("a");
      link.download=project.key+"-workflow.json";
      link.href=URL.createObjectURL(new Blob([JSON.stringify(data,null,2)],{type:"application/json"}));
      link.click();
      setTimeout(()=>URL.revokeObjectURL(link.href),1000);
    },"primary");
    const row=el("div",undefined,"factory-options");
    row.append(download,strategy.wrap,load,file);
    content.append(el("h3","Перенос на другой компьютер"),
      el("p","Шаблон включает название и описание фабрики, карту проекта, настройки моделей, промпты, источник и расписание. После импорта нажмите «Запуск», чтобы активировать каналы."),
      el("p","Авторизация Pi, доступ к SSH, содержимое проверок и история задач остаются на этой машине. Перед передачей проверьте свои инструкции на наличие секретов."),row);
    if(demo) { content.append(el("small",localHint));return; }
    const status=el("small","Проверка подключений…");
    content.append(status);
    api("/models").then(models=>{
      const ids=new Set(models.map(m=>m.id || m.slug || m.model || m));
      const enrich=state.config.phases.enrich;
      const required=new Set([state.options.model]);
      if(enrich.settings.ocr_agent && enrich.model_options?.executor?.session!=="continue") required.add(enrich.settings.ocr_model);
      for(const phase of Object.values(state.config.phases)) {
        if(phase.enabled) [phase.model,phase.gate.model,...Object.values(phase.gate.reviewer_models || {}),
          ...Object.values(phase.settings.reviewer_models || {})].forEach(m=>required.add(m));
      }
      const missing=[...required].filter(id=>id?.startsWith("pi/") && !ids.has(id));
      const checks=[missing.length?"Подключите в разделе «Настройки → Модели» · "+missing.join(", "):"Явных ссылок на недоступные модели Pi нет."];
      if(!state.options.model) checks.push("Intake использует модель окружения.");
      if(state.options.source==="ocr") checks.push(state.connected?"Локальный SSH-адаптер привязан.":"Нужна привязка SSH-адаптера OCR.");
      status.textContent=checks.join(" ");
    }).catch(()=>{status.textContent="Проверьте подключения в разделе «Настройки → Модели».";});
  }
  document.body.append(dialog);
  if(tools) showTools(); else monitor();
  dialog.showModal();
  if(!tools) close.focus({preventScroll:true});
}
