const analysis={research:"Исследование",confirmed:"Дефект подтверждён",uncertain:"Не определено",no_defect:"Нет дефекта",observe:"Без правок",closed:"Закрыто",reopened:"Открыто повторно"};
const observation={unassigned:"Не назначено",pending:"Ожидает выкладки",collecting:"Сбор данных",insufficient:"Мало данных",effective:"Есть эффект",candidate:"Возможный повтор",recurrence:"Повтор подтверждён",paused:"На паузе"};
const delivery={unknown:"Нет данных",not_deployed:"Не выложено",partial:"Частично",deployed:"Выложено",rollback:"Откат"};
const outcomes={unknown:"Не проверено",confirmed:"Ошибка",clear:"Без ошибки",excluded:"Исключено",candidate:"Подозрение"};
const groups={before:"До",after:"После",unassigned:"Версия не установлена"};
const labels={...analysis,...observation,...delivery,develop:"В разработку",close_case:"Закрыто без правок",inconclusive:"Недостаточно данных",
  architecture:"Архитектура",model_error:"Ошибка модели",already_fixed:"Уже исправлено",local:"Локальная правка",investigate:"Исследование",
  new:"Новый",done:"Завершено",stopped:"Остановлено",waiting:"Ждёт решения",
  running:"В работе",failed:"Ошибка",queued:"В очереди",created:"Создано",committed:"Коммит",integrated:"Влито",
  keep:"Оставить",revisit:"Пересмотреть",rollback_requested:"Предложен откат",associate:"Изменение",conclusion:"Итог",
  linked:"Связано",link:"Изменение связей",undo:"Отмена связи",assessment:"Заключение",deployment:"Выкладка",plan:"План наблюдения",
  samples:"Наблюдения",scan:"Чтение OCR",finding:"Наблюдение",improvement:"Предложение",resolve:"Решение",evaluate:"Эффект",
  create_task:"Задача создана",accept:"Принято",reject:"Отклонено",analysis:"Анализ модели",phase_rejected:"Отклонение",
  phase_started:"Начало фазы",phase_completed:"Завершение фазы",decision:"Решение",transition:"Переход",route_proposed:"Предложение маршрута",
  route_checked:"Проверка маршрута",artifact:"Артефакт",story_note:"Запись Story",project_proposal:"Предложение для проекта"};
const tr=x=>labels[x] || x || "—";
const when=x=>x ? new Date(typeof x==="number"?x*1000:x).toLocaleString("ru-RU",{dateStyle:"short",timeStyle:"short"}) : "—";
const dur=x=>x==null?"—":Math.floor(x/60)+" мин "+Math.round(x%60)+" с";
const pct=x=>x==null?"—":(x*100).toLocaleString("ru-RU",{maximumFractionDigits:2})+"%";
const num=x=>x==null?"—":Number(x).toLocaleString("ru-RU");
const uid=()=>Array.from(crypto.getRandomValues(new Uint32Array(4)),x=>x.toString(16)).join("-");
const reason=["reason","Обоснование","area"], evidence=["evidence","Источник / ссылка на доказательство"];
const stamp=()=>new Date().toISOString();
export function mountJournal(host,{el,btn,api,go,pid,demo}) {
  const path="/projects/"+encodeURIComponent(pid)+"/";
  let q={}, generation=0, dialog, rev;
  for(const [k,v] of new URLSearchParams(location.hash.slice(1))) if(k.startsWith("fj_")) q[k.slice(3)]=v;
  const block=(cls,...nodes)=>{const a=el("div",null,cls); a.append(...nodes.filter(x=>x!=null)); return a;};
  const bar=(...x)=>block("fj-bar",...x), small=x=>el("small",x), b=x=>el("strong",x);
  const pill=x=>el("span",tr(x),"fj-pill "+(["effective","done","deployed","confirmed"].includes(x)?"good":""));
  const fold=(title,...nodes)=>{const a=el("details"); a.append(el("summary",title),...nodes); return a;};
  const raw=x=>el("pre",JSON.stringify(x,null,2));
  function select(label,values,value,change) {
    const s=el("select"); s.setAttribute("aria-label",label);
    for(const [k,v] of Object.entries(values)) s.add(new Option(v,k));
    if(value!=null && Object.hasOwn(values,value)) s.value=value;
    if(change) s.onchange=()=>change(s.value);
    return s;
  }
  function navigate(values,reset=false) {
    q={...(reset?{}:q),...values};
    const params=new URLSearchParams(location.hash.slice(1));
    for(const key of [...params.keys()]) if(key.startsWith("fj_")) params.delete(key);
    for(const [key,value] of Object.entries(q)) {
      if(value) params.set("fj_"+key,value); else delete q[key];
    }
    history.replaceState(history.state,"","#"+params);
    return load();
  }
  function pager(data,key="offset") {
    const step=30, back=btn("←",()=>navigate({[key]:Math.max(0,data.offset-step)})),
      next=btn("→",()=>navigate({[key]:data.next_offset}));
    back.disabled=!data.offset;next.disabled=!data.next_offset;
    return data.offset || data.next_offset ? bar(back,small((data.offset+1)+"–"+(data.offset+data.rows.length)+" / "+data.total),next) : null;
  }
  function form(title,fields,save,submit="Сохранить") {
    dialog=el("dialog",null,"fj-modal");
    const box=el("form"), controls={}, error=el("p",null,"fj-error"), d=dialog;
    box.append(el("h2",title));
    for(const [name,label,type="text",value,optional] of fields) {
      const row=el("label",label);
      const input=typeof type==="object"?select(label,type,value):el(type==="area"?"textarea":"input");
      if(typeof type==="string") {
        if(type!=="area") input.type=type;
        if(type==="checkbox") input.checked=!!value;
        else input.value=value??"";
      }
      input.required=!optional && type!=="checkbox";
      controls[name]=input;
      row.append(input); box.append(row);
    }
    const ok=el("button",submit,"primary");ok.type="submit";
    box.append(error,bar(btn("Отмена",()=>d.close()),ok));
    const request_id=uid();
    box.onsubmit=async e=>{
      e.preventDefault();ok.disabled=true;error.textContent="Сохраняем…";
      try {
        const data=Object.fromEntries(Object.entries(controls).map(([k,c])=>[k,c.type==="checkbox"?c.checked:c.value.trim()]));
        await save(data,request_id); d.close();
      } catch(err) {error.textContent=err.message;ok.disabled=false;}
    };
    d.onclose=()=>d.remove();d.append(box);document.body.append(d);d.showModal();
  }
  function action(title,action,fields,id=q.id,extra={},transform=x=>x) {
    return btn(title,()=>form(title,fields,async(data,request_id)=>{
      const result=await api(path+"factory-journal",{...transform(data),...extra,id,action,request_id,revision:rev});
      if(action==="link" || action==="undo") return navigate({id:result.data.target||id,run:null,task:null,plan:null});
      if(action==="plan") return navigate({plan:null,samples_offset:null,group:null,rule:null});
      await load();
    }));
  }
  function filter(quality) {
    const input=el("input");input.type="search";input.placeholder=quality?"Запуск, фаза, модель…":"Уведомление, поле, версия…";
    input.value=q.q||"";input.setAttribute("aria-label","Поиск в журнале");
    const find=()=>navigate({q:input.value.trim(),offset:null});
    input.onkeydown=e=>{if(e.key==="Enter") find();};
    const controls=bar(input,btn("Найти",find));
    const extra=quality?{status:"Статус",phase:"Фаза",model:"Модель",agent:"Агент",role:"Роль",human:"С решениями оператора"}:
      {field:"Поле",profile:"Профиль",route:"Маршрут",source:"Источник",repeat:"Несколько запусков"};
    const yn={"":"Любые",yes:"Да",no:"Нет"};
    const types={human:yn,repeat:yn,source:{"":"Все",followup:"Сопутствующие",intake:"Intake",replay:"Повторы"},since:"date",until:"date"};
    controls.append(btn("Фильтры",()=>form("Фильтры",Object.entries({...extra,version:"Версия фабрики",since:"С даты",until:"По дату"})
        .map(([k,v])=>[k,v,types[k]||"text",q[k],true]),x=>navigate({...x,offset:null}),"Применить")));
    if(!quality) for(const [key,label,values] of [["analysis","Вывод",{...analysis,develop:"В разработку",close_case:"Закрыто без правок",inconclusive:"Недостаточно данных"}],["delivery","Прод",delivery],["observation","Наблюдение",observation]]) {
      controls.append(select(label,{"":label,...values},q[key],v=>navigate({[key]:v,offset:null})));
    }
    if(Object.keys(q).some(k=>!["view","compare"].includes(k))) controls.append(btn("Сбросить",()=>navigate({view:q.view},true)));
    return controls;
  }
  function list(data) {
    host.append(filter(false),bar(b("Инциденты · "+data.total),q.task?small("Фильтр по задаче"):null));
    for(const r of data.rows) {
      const row=btn("",()=>navigate({id:r.id,run:q.task?q.run:null}),"fj-row");
      row.append(block("",b(r.id+"　"+r.title),small([r.profile,r.field].filter(Boolean).join(" · ")),small("Задачи  "+r.tasks.map(n=>"№"+n).join(" · "))),
        block("",small("Сигналы / обработки"),b(r.signals+" / "+r.processings)),
        block("",small("Вывод"),pill(r.analysis)),block("",small("Прод"),pill(r.delivery)),
        block("",small("Наблюдение"),pill(r.observation)),block("",small(when(r.updated)),b("Запуски · "+r.runs)));
      row.dataset.incident=r.id;
      host.append(row);
    }
    if(!data.total) host.append(el("p","Нет инцидентов по выбранным условиям.","muted"));
    const p=pager(data); if(p) host.append(p);
  }
  function historyRows(history) {
    const rows=block("fj-stack");
    for(const h of history.slice().reverse()) {
      const d=h.data;
      const item=fold(when(h.at)+" · "+tr(h.action)+" · "+h.actor+"  #"+h.id,raw(d));
      if(d.sample_count) {
        item.append(btn("Исходные записи · "+d.sample_count,()=>navigate({batch:h.id,batch_offset:null})));
        const nav=d.records && pager(d.records,"batch_offset");if(nav)item.append(nav);
      }
      if(d.reason || d.evidence) item.querySelector("summary").after(el("p",d.reason||d.evidence));
      if(["link","linked"].includes(h.action)) item.append(action("Отменить связь","undo",[reason],d.source||h.subject,{change:d.change||h.id}));
      if(h.action==="create_task") item.append(btn("Открыть №"+d.number,()=>go(pid,"graph",d.task_id)));
      rows.append(item);
    }
    return rows;
  }
  function runLinks(r) {
    return bar(btn("Задача №"+r.number,()=>go(pid,"graph",r.task_id,r.run_id)),
      ...["log","reports"].map(k=>btn(k==="log"?"Logs":"Results",()=>go(pid,"graph",r.task_id,r.run_id,{section:k}))));
  }
  function summary(r) {
    const models=[...new Set(r.calls.map(c=>c.model).filter(Boolean))].join(", ");
    const values={"Статус":tr(r.status),"Всего":dur(r.seconds),"Ожидание решения":dur(r.waiting_seconds),
      "База Git":r.base_sha,"Сборка Composer":r.manifest.build,"Конфигурация":r.manifest.config,
      "Модели":models,"Вызовы":r.calls.length,"Вход / выход":num(r.totals.input_tokens)+" / "+num(r.totals.output_tokens),
      "Из кэша":num(r.totals.cached_input_tokens),"Без полных счётчиков":r.incomplete,
      "Возвраты":Object.entries(r.returns).map(([k,v])=>k+" × "+v).join(", ")||"Нет"};
    return block("fj-card",runLinks(r),...Object.entries(values).map(([k,v])=>block("fj-kv",small(k),el("code",v??"Нет данных"))),
      fold("Паспорт запуска",raw(r.manifest)),fold("Сессии и инструменты · "+r.calls.length,raw(r.calls)),fold("Обращения к журналу",raw(r.reads)));
  }
  function timeline(r) {
    const content=block("fj-stack");
    const redraw=(type)=>{
      content.replaceChildren();
      const events=r.events.filter(e=>type==="all" || (type==="back"?e.back:type==="artifact"?e.kind==="artifact":
        !["phase_started","phase_completed","artifact","story_note"].includes(e.kind)));
      for(const e of events) {
        const caption=[when(e.created_at),e.story_id,e.back||e.phase,tr(e.kind),e.actor==="operator"?"Оператор не установлен":e.actor,e.route||e.action||e.name].filter(Boolean).join(" · ");
        const row=fold(caption,raw(e));row.id="fj-event-"+e.id;
        row.append(btn("Logs · событие #"+e.id,()=>go(pid,"graph",r.task_id,r.run_id,
          {section:"log",log:"events",event:e.id,...(e.story_id?{story:e.story_id}:{})})));
        if(e.reason) row.querySelector("summary").after(el("p",e.reason));
        if(e.back) row.className="fj-back";
        content.append(row);
      }
      if(!events.length) content.append(small("Событий нет"));
    };
    redraw("decisions");
    return block("fj-card",bar(b("Хронология"),select("Тип событий",{decisions:"Решения и переходы",back:"Возвраты",artifact:"Артефакты",all:"Все этапы"},"decisions",redraw)),content);
  }
  function observe(data) {
    const m=data.monitoring,r=data.item,latest=m?.current===m?.plan.version;
    const p={...(m?.plan||{}),...data.templates[q.rule]};
    const plan=action(m?"Новая версия плана":"Создать план","plan",[
      ["environment","Окружение","text",p.environment||"production"],["source","Источник",{manual:"Ручной ввод",ocr:"OCR · чтение метаданных"},p.source],
      ["population","Охват",{signals:"Только уведомления · без оценки частоты",cohort:"Все подходящие обработки",sample:"Проверенная выборка"},p.population],
      ["profile","Профиль для OCR","text",p.profile||r.profile,true],["since","Начало периода (ISO)","text",p.since||stamp()],
      ["before","Версия до","text",p.before||r.latest.affected],["after","Версия после","text",p.after||r.release],
      ["criteria","Сопоставимые обработки, исключения и проверка исхода","area",p.criteria],
      ["sufficiency","Когда данных достаточно","area",p.sufficiency],["interval","Интервал, минут","number",p.interval||60],
      ["scheduled","По расписанию при включённом контроле OCR в Intake","checkbox",false],
      ["portable","Включить критерии, достаточность, охват, профиль и тип источника в экспорт фабрики. Только обезличенные правила.","checkbox",false]
    ]);
    const tools=bar(b("Наблюдение"),plan);
    if(data.templates.length)tools.append(select("Правило для нового плана",{"":"Правило для нового плана",
      ...Object.fromEntries(data.templates.map((t,i)=>[i,(t.profile||t.source)+" · "+t.criteria.slice(0,55)]))},q.rule,rule=>navigate({rule})));
    const pane=block("fj-card",tools);
    if(!m) {pane.append(small("План не задан. Нет данных для оценки эффекта."));return pane;}
    tools.append(select("Версия плана",Object.fromEntries(Array.from({length:m.current},(_,i)=>[i+1,"План v"+(i+1)])),p.version,
      plan=>navigate({plan,samples_offset:null})));
    const sample=(s={})=>action(s.id?"Уточнить":"Добавить исход","samples",[
      ["id","ID обработки","text",s.id],["document","ID документа","text",s.document,true],
      ["at","Время обработки (ISO)","text",s.at||stamp()],["revision","Подтверждённая версия","text",s.revision,true],
      ["instance","Воркер","text",s.instance,true],["outcome","Результат сверки",outcomes,s.outcome],evidence
    ],q.id,{version:p.version},x=>({samples:[x]}));
    if(latest) {
      tools.append(sample(),action("Импорт","samples",[["json","Массив JSON с полями id, document, at, revision, outcome, evidence","area"]],q.id,{version:p.version},x=>({samples:JSON.parse(x.json)})));
      if(m.plan.source==="ocr") tools.append(btn("Прочитать OCR",async()=>{
        const result=await api(path+"journal-scan",{id:q.id});await load();if(result.error) throw Error(result.error);
      }));
    }
    const current=m.plan;
    pane.append(small([current.environment,current.profile,current.source,"с "+when(current.since),current.scheduled?"каждые "+current.interval+" мин":"вручную"].filter(Boolean).join(" · ")),
      el("p",current.criteria),small(current.sufficiency),small(({signals:"Только уведомления. Частота неизвестна.",sample:"Оценка по выборке",cohort:"Все подходящие обработки"})[current.population]||""));
    if(m.error && latest) pane.append(el("p",m.error,"fj-error"));
    pane.append(block("fj-metrics",...Object.entries(m.groups).map(([k,g])=>block("",small(groups[k]+" · "+(p[k]||"—")),
      b(k==="unassigned"?num(g.total):num(g.confirmed)+" / "+num(g.known)+"　"+pct(g.rate)),
      small("Подходят "+g.eligible+" · проверено "+pct(g.coverage)+" · без оценки "+g.unknown+" · исключено "+g.excluded+" · документов "+g.documents)))));
    pane.append(small("Разница "+(m.delta==null?"—":(100*m.delta).toFixed(2)+" п. п.")+" · снижение "+pct(m.reduction)+" · расчёт только по проверенным исходам"),
      bar(select("Группа",{"":"Все обработки",...groups},q.group,group=>navigate({group,samples_offset:null})),small("Обработок · "+m.samples.total)));
    for(const s of m.samples.rows) pane.append(bar(el("code",s.id),small(when(s.at)),b(outcomes[s.outcome]),small(s.revision||"Версия неизвестна"),fold("Источник",raw(s)),latest?sample(s):null));
    const nav=pager(m.samples,"samples_offset");if(nav)pane.append(nav);
    return pane;
  }
  function incident(data) {
    const {item:r,runs,history,run}=data;
    host.append(bar(btn("← Инциденты",()=>navigate({id:null,run:null,plan:null,group:null,samples_offset:null})),small(q.id)));
    if(data.archived) {host.append(b("Связи перенесены"),historyRows(history));return;}
    const last=history.filter(h=>h.action==="assessment").at(-1)?.data;
    const tools=bar(action("Заключение","assessment",[["title","Название","text",r.title],["analysis","Вывод",analysis,r.analysis],
      ["cause","Причина и границы вывода","area",r.cause],reason,evidence,["observation","Наблюдение",observation,r.observation],
      ["published","Открыть это заключение агентам проекта","checkbox",false]]),
      action("Выкладка","deployment",[["environment","Окружение","text","production"],["component","Компонент"],
        ["status","Подтверждённое состояние",delivery],["release","Версия на сервере","text",null,true],
        ["commit","Коммит исправления","text",r.commit,true],["instance","Воркер","text",null,true],
        ["measured_at","Время проверки (ISO)","text",stamp()],evidence]),
      action("Связи","link",[["mode","Действие",{move:"Перенести задачу",share:"Связать ещё с одним инцидентом",merge:"Перенести все задачи",remove:"Убрать связь"}],
        ["task_id","Задача",Object.fromEntries(runs.map(i=>[i.task_id,"№"+i.number]))],["target","ID инцидента · пусто для нового","text",null,true],reason]));
    host.append(bar(el("h2",r.title),tools),block("fj-metrics",...Object.entries({"Вывод":r.analysis,"Код":r.code,"Прод":r.delivery,"Наблюдение":r.observation})
      .map(([k,v])=>block("",small(k),pill(v)))));
    if(last)host.append(block("fj-card",b(last.cause),el("p",last.reason),small(last.evidence+" · "+(last.published?"Доступно агентам":"Только оператор"))));
    const deployment=r.deployment;
    if(deployment?.measured_at)host.append(block("fj-card",bar(b("Production"),pill(r.delivery),small(when(deployment.measured_at))),
      small([deployment.component,deployment.instance,r.release||"Версия не подтверждена"].filter(Boolean).join(" · ")),el("p",deployment.evidence)));
    const source=fold("Источники · сигналов "+r.signals+" · обработок "+r.processings+" · задач "+r.tasks.length,
      ...runs.filter(i=>!i.run_id).map(i=>btn("№"+i.number+" · "+tr(i.status),()=>go(pid,"graph",i.task_id))),
      ...r.receipts.map(e=>fold([e.id,e.status,e.evidence||"Без ID обработки"].join(" · "),raw(e))));
    host.append(block("fj-card",source,fold("История изменений · "+history.length,historyRows(history))));
    const runsById=runs.filter(i=>i.run_id).reverse();
    if(runsById.length) {
      const row=runsById.find(i=>i.run_id===run?.run_id)||runsById[0];
      host.append(bar(b("Запуски · "+runsById.length),select("Запуск инцидента",Object.fromEntries(runsById.map(i=>[i.run_id,
        ["№"+i.number,when(i.created_at),tr(i.status),i.replay?"Повтор":""].filter(Boolean).join(" · ")])),row.run_id,run=>navigate({run})),
        btn("Сравнить",()=>navigate({view:"quality",compare:row.run_id},true))));
      host.append(block("fj-card",runLinks(row),small("Ревизия инцидента · "+(row.affected||"Нет данных")),
        small("База · "+(row.base_sha||"Нет данных")),small("Коммит · "+(row.sha||"Нет данных")),
        small("Фабрика · "+(row.version?"v"+row.version:"—")+"　Решение · "+tr(row.route)+"　Итог · "+tr(row.outcome)),
        run?fold("Время, токены и паспорт запуска",summary(run)):null));
    }
    host.append(observe(data));
    if(run)host.append(timeline(run));
  }
  function finding(records) {
    const first=records[0],last=records.at(-1),id=first.subject,d=first.data;
    const accepted=last.action==="resolve" && last.data.decision==="accept";
    const tools=bar(btn("Факты",()=>navigate({view:"quality",compare:d.runs.join(",")},true)));
    if(last.action==="finding") tools.append(btn("Анализ моделью",()=>form("Отправить модели описание и сводки запусков?",[],async(_,request_id)=>{
      await api(path+"journal-analysis",{id,revision:rev,request_id});await load();
    },"Запустить анализ")));
    if(["finding","analysis","evaluate","resolve"].includes(last.action))tools.append(action("Предложение","improvement",[reason,["check","Что измерить","area"],["rollback","Как отменить изменение","area"]],id));
    if(["improvement","analysis"].includes(last.action))tools.append(action("Принять решение","resolve",[["decision","Решение",{accept:"Принять",reject:"Отклонить"}],reason],id));
    if(accepted && d.scope==="project") tools.append(action("Создать задачу в проекте","create_task",[["reason","Постановка задачи","area",d.title+"\n"+d.reason]],id));
    if(accepted) tools.append(action("Связать изменение","associate",[["version","Версия фабрики","number",null,true],["evidence","Задача, коммит или ссылка"],reason],id));
    if(accepted || ["create_task","associate"].includes(last.action)) tools.append(action("Оценить результат","evaluate",[["result","Итог",{effective:"Улучшение",unchanged:"Без изменений",insufficient:"Мало данных",regression:"Регрессия"}],reason,evidence],id));
    if(last.action==="evaluate") tools.append(action("Итоговое решение","conclusion",[["decision","Действие",{keep:"Оставить",revisit:"Пересмотреть",rollback_requested:"Предложить откат без изменения настроек"}],reason],id));
    return fold(d.title+" · "+tr(last.data.decision||last.action),el("p",d.reason),small(d.scope),tools,historyRows(records));
  }
  function quality(data) {
    const selection=new Set(q.compare?.split(",")||[]);
    const check=btn("Сравнить",()=>navigate({compare:[...selection].join(",")}));
    const update=()=>{check.textContent="Сравнить · "+selection.size+"/2";check.disabled=!selection.size;};
    update();
    host.append(filter(true),block("fj-metrics",...Object.entries({"Запуски":data.total,"Остановлено":data.stopped,"Возвраты":data.returns,"Решения":data.decisions,
      "Медиана завершённых":dur(data.median)}).map(([k,v])=>block("",small(k),b(v)))));
    const detail=fold("Вызовы по фазам, ролям и моделям · "+data.breakdown.length);
    for(const entry of data.breakdown) {
      const {phase,model,role,agent,version,n,inputs,outputs,cached,missing}=entry;
      detail.append(bar(btn(["v"+(version??"—"),phase,role,agent,model||"по умолчанию"].filter(Boolean).join(" · "),
        ()=>navigate({phase,model,role,agent,version,offset:null})),
        small("Вызовов "+n+" · вход "+num(inputs)+" · кэш "+num(cached)+" · выход "+num(outputs)+(missing?" · неполные данные":""))));
    }
    if(data.breakdown.length)host.append(block("fj-card",detail));
    const records=new Map();
    for(const h of data.findings) {if(!records.has(h.subject)) records.set(h.subject,[]); records.get(h.subject).push(h);}
    if(records.size)host.append(block("fj-card",b("Улучшения"),...[...records.values()].reverse().map(finding)));
    if(data.compare.length) host.append(bar(b("Сравнение условий"),btn("Очистить",()=>navigate({compare:null})),
      action("Добавить наблюдение","finding",[["title","Что замечено"],reason,["scope","Уровень",{unknown:"Не определён",factory:"Фабрика",project:"Проект",composer:"Composer"}]],"Q-"+uid(),{runs:data.compare.map(r=>r.run_id)})),
      block("fj-compare",...data.compare.map(summary)),small("Разница в результатах сама по себе не доказывает влияние отдельного изменения."));
    if(data.compare.length===2) {
      const [a,c]=data.compare;
      const diff=[];
      for(const [k,label] of Object.entries({build:"сборка",config:"настройки",prompts:"промпты",knowledge:"база знаний",memory:"доступ к истории"})) {
        diff.push(label+" · "+(a.manifest[k]==null||c.manifest[k]==null?"нет данных":a.manifest[k]===c.manifest[k]?"совпадает":"изменено"));
      }
      if(a.base_sha && c.base_sha) diff.unshift("база Git · "+(a.base_sha===c.base_sha?"совпадает":"изменено"));
      host.append(block("fj-card",b("Условия запусков"),small(diff.join("　"))));
    }
    host.append(bar(b("Запуски"),check));
    for(const r of data.rows) {
      const pick=el("input");pick.type="checkbox";pick.checked=selection.has(r.run_id);
      pick.setAttribute("aria-label","Сравнить №"+r.number);
      pick.onchange=()=>{
        if(pick.checked && selection.size===2) {pick.checked=false;return;}
        if(pick.checked) selection.add(r.run_id); else selection.delete(r.run_id);
        update();
      };
      const m=r.metrics, t=r.totals;
      const row=btn("",()=>navigate({id:r.incident,run:r.run_id},true),"fj-row");
      row.append(block("",b("№"+r.number+"　"+tr(r.status)),small(when(r.created_at)+" · v"+(r.version||"—"))),
        block("",small("Время"),b(dur(r.seconds))),block("",small("Возвраты / отказы"),b((m.returns||0)+" / "+(m.phase_rejected||0))),
        block("",small("Повторы / чистые"),b((m.repeat||0)+" / "+(m.clean||0))),block("",small("Вызовы / сбои"),b(t.n+" / "+(m.call_failed||0))),
        block("",small("Вход / выход"),b(num(t.inputs)+" / "+num(t.outputs)+(t.missing?" *":""))));
      host.append(block("fj-select",pick,row));
    }
    host.append(small("* Неполные счётчики. Вход включает кэш."));
    const nav=pager(data); if(nav)host.append(nav);
  }
  async function load() {
    const id=++generation, mode=q.view==="quality";
    const active=host.contains(document.activeElement)?document.activeElement:null;
    const focused=active?.getAttribute("aria-label")||active?.textContent;
    const expanded=new Set([...host.querySelectorAll("details[open]")].map(x=>x.querySelector("summary")?.textContent));
    const tabs=bar(...["Incidents","Workflow Quality"].map((title,i)=>{
      const button=btn(title,()=>navigate(i?{view:"quality"}:{},true));button.setAttribute("aria-pressed",String(mode===!!i));return button;
    }),btn("Обновить",load));
    host.replaceChildren(tabs,small("Загружаем журнал…"));
    try {
      if(demo) {
        host.replaceChildren(tabs,small("Демо · учебный пример. История, изменения, модели и сервер доступны локально."),
          block("fj-card",b(mode?"№1 · Review → Verify":"I-1 · Сверка номера документа"),small(mode?"Два запуска · один возврат":"Два сигнала · одна обработка · два запуска"),pill("not_deployed")));
        return;
      }
      const data=await api(path+"factory-journal?"+new URLSearchParams(q));
      if(generation!==id)return;
      rev=data.revision;
      host.replaceChildren(tabs);
      if(mode)quality(data);else if(q.id)incident(data);else list(data);
      for(const row of host.querySelectorAll("details")) if(expanded.has(row.querySelector("summary")?.textContent)) row.open=true;
      if(focused) [...host.querySelectorAll("input,select,button,summary")].find(x=>
        (x.getAttribute("aria-label")||x.textContent)===focused)?.focus({preventScroll:true});
    }catch(error){if(generation===id)host.replaceChildren(tabs,el("p",error.message,"fj-error"),btn("К списку",()=>navigate({},true)));}
  }
  load();
  return {destroy(){generation++;dialog?.close();}};
}
