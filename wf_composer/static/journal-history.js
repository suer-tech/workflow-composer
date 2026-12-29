import {findingStatus,findingTitle} from "./findings.js";
import {diagnoses,routeNames,comparisonText,decisionText,preview,resultText,followUpText,followUpStatuses,recoveryInfo,isRecoveryEvent,qualityRouteInfo,qualityStages,compactionInfo,setupInfo} from "./journal-text.js";
import {phaseNames,roleNames} from "./transition-plan.js";

const terminal={done:"Запуск завершён",failed:"Ошибка запуска",stopped:"Запуск остановлен"};
const questions={factory_route:"Выбор маршрута",route_required:"Пересмотр маршрута",ocr_decision:"Решение по диагнозу",check_scope:"Выбор проверок",brief_budget:"Продолжение Enrich",
  brief_round:"Продолжение брифинга",operation_failed:"Ошибка выполнения",interrupted:"Выполнение прервано",
  context_edit:"Согласование контекста",hierarchy:"Согласование Epic и Story",manual_pause:"Пауза",
  quality_intervention:"Нужно решение по проверкам",
  test_recovery:"Восстановление тестов",build_recovery:"Восстановление Build",attempt_limit:"Лимит попыток",
  story_approval:"Запуск Story",scope_review:"Согласование требований",approval:"Согласование результата"};
const names={story_access:"Чтение журнала",story_note:"Важная заметка",route_evidence:"Сопоставление обработок",route_proposed:"Предложен маршрут",route_checked:"Проверка маршрута",
  route_selected:"Решение Enrich",route_research:"Доисследование",artifact:"Артефакт",hierarchy_proposed:"Предложено разбиение на Epic и Story",scope_resolved:"Решения по требованиям",
  ocr_diagnosis:"Диагностика",ocr_review:"Проверка диагноза",ocr_revision:"Доработка диагноза",
  context_resumed:"Продолжение с сохранёнными файлами",timeout_resumed:"Продолжение после тайм-аута",tests_restored:"Тесты восстановлены",test_file_restored:"Восстановлен файл",
  tool_preparation:"Подготовка проверок",measurement_saved:"Проверка сохранена",review_policy:"Условия Review",
  brief_skipped:"Брифинг пропущен",review_deferred:"Ревью отложено",resumed:"Запуск продолжен",paused:"Пауза",
  auto_approved:"Согласовано автоматически",pre_commit_started:"Запуск pre-commit",pre_commit_hook:"Результат pre-commit",
  command_started:"Выполняется команда",command_finished:"Команда",agent_message:"Сообщение агента",decision:"Решение",
  phase_started:"Доработка",phase_rejected:"Возврат на доработку"};
const toolNames={find_similar:"Похожие обработки",get_processing:"Данные обработки",get_validation:"Валидация",get_trace:"Трассировка",get_model_calls:"Запросы и ответы моделей",get_document:"Документ",get_fields:"Поля",
  story_overview:"Сводка журнала",story_search:"Поиск по журналу",story_read:"Чтение записи",story_note:"Важная заметка",
  project_journal:"Журнал проекта",
  get_result:"Результат",get_attempts:"Попытки",read:"Чтение",grep:"Поиск по тексту",find:"Поиск файлов",
  ls:"Каталог",write:"Запись",edit:"Правка",run_check:"Проверка",install_dependency:"Установка зависимости"};

export function elapsed(from,to) {
  return duration(Date.parse(to)-Date.parse(from));
}
export function duration(ms) {
  if(!Number.isFinite(ms) || ms<0) return "";
  const s=Math.floor(ms/1000);
  return [s>=3600 && Math.floor(s/3600)+" ч",s>=60 && Math.floor(s/60)%60+" мин",s<3600 && (s%60 || !s) && (s?s%60+" с":"< 1 с")].filter(Boolean).join(" ");
}

function readLabel(tool, info) {
  const title=toolNames[tool] || tool;
  if (!info) return title;
  const source=info.server_reads>0?"сервер"+(info.server_reads>1?" × "+info.server_reads:""):
    info.failed?null:"из памяти";
  if (info.history) {
    const filter={manual_review:"задача сверки", review_completed:"сверка завершена", review_signal:"сигнал сверки",
      correction_failed:"сбой коррекции", attempt_failed:"сбой попытки",
      exhausted:"попытки исчерпаны", recovered:"восстановлено"}[info.signal];
    return [info.history==="stats"?"Сводка по истории OCR":"Поиск по истории OCR",filter,
      info.after?"после ref "+info.after:null,"обработок "+info.matches,source].filter(Boolean).join(" · ");
  }
  return [title, info.call!=null?"вызов №"+info.call:tool==="get_model_calls" && !info.failed?"список":null,
    info.view==="summary"?"сводка":info.view==="full"?"полная пара":info.summaries?"сводок "+info.summaries:null,
    info.snapshot!=null?"снимок №"+info.snapshot:null,info.ref?"ref "+info.ref:null,
    info.page?"стр. "+(info.page+1):null,source,info.failed?"недоступно":null].filter(Boolean).join(" · ");
}

// Older event logs stored tool names only in the display caption.
export function isActivity(payload) {
  if(payload.compaction) return true;
  if (payload.activity != null) return payload.activity;
  if (payload.tool || payload.ocr_read || payload.check) return true;
  const [source, detail] = (payload.text || "").split(" · ",2);
  return !!detail && ["Pi","OCR","База знаний","run_check"].includes(source);
}

function addActivity(row,event) {
  const p=event.payload, text=p.text || p.command || p.tool || "";
  const [source,label]=text.split(" · ",2);
  const pi=p.tool ? Object.hasOwn(p,"duration") || source==="Pi" : source==="Pi";
  const tool=p.tool || ((pi || source==="OCR") && label && ![...label].some(c=>!c.trim()) ? label : null);
  // Pi emits start + end. Match a finish to one pending invocation, including parallel reads.
  if(tool && p.duration!=null) {
    const start=row.actions.find(a=>a.pending && a.tool===tool && (!p.file || !a.file || a.file===p.file));
    if(start) {
      Object.assign(start,{pending:false,duration:p.duration,file:p.file || start.file});
      if(p.ocr_read) start.text=readLabel(tool,p.ocr_read);
      return;
    }
  }
  if(event.kind==="command_finished") {
    const start=row.actions.find(a=>a.pending && a.text===text);
    if(start) {Object.assign(start,{pending:false,exit:p.exit_code});return;}
  }
  if(text) row.actions.push({time:event.created_at,tool,text:toolNames[tool] ? readLabel(tool,p.ocr_read) : text,file:p.file,
    duration:p.duration,exit:p.exit_code,pending:tool ? pi && p.duration==null : event.kind==="command_started"});
}

// Fold by identity, not timestamps: a reviewer and an executor may run simultaneously.
// Preserve separate visits to the same phase and keep decisions across page boundaries.
export function runHistory() {
  const groups=[],calls=new Map(),commands=new Map();
  const visits=new Map();
  let group, pending, end, latest, choice, afterCall, revision, active=false;
  function add(entry) {
    const {event,call}=entry;
    const {kind,phase,payload:p={}}=event;
    const story=event.story_id!==event.task_id ? event.story_id : null;
    latest=event;
    if(["started","call_started","environment_setup","waiting","done","failed","stopped"].includes(kind)) active=true;
    if(Object.hasOwn(terminal,kind)) {
      end=event;
      if(pending) pending.cancelled=true;
      pending=null;
      return;
    }
    if(["checkpoint","model_activity","phase_output"].includes(kind)) return;
    const row=calls.get(call);
    // Installation and the retry may finish after the diagnostic call. Only link by call ID.
    if(row && isRecoveryEvent(event)) {
      row.last=event;
      const previous=row.recovery;
      const info=recoveryInfo(p,previous);
      row.recovery=info;
      row.actions.push({time:event.created_at,tool:p.tool || kind,tone:info.tone,
        text:[info.badge,info.short!==previous?.short && info.short,info.update].filter(Boolean).join(" · ")});
      return;
    }
    if(!row && kind==="agent_message" && p.ocr_read && afterCall && afterCall.event.phase===phase) {
      // The CLI requests an OCR tool in its final reply. The read follows call_completed.
      addActivity(afterCall,event);
      return;
    }
    if(row && !p.compaction && ["agent_message","command_started","command_finished","call_completed"].includes(kind)) {
      row.last=event;
      if(kind==="call_completed") {
        row.finish=event;
        afterCall=row;
      } else if(kind!=="agent_message" || isActivity(p)) {
        addActivity(row,event);
      } else if(p.text) {
        row.messages.push(p.text);
        row.reply=resultText(p.text,call.stage);
      }
      return;
    }
    if(kind==="decision") {
      choice=event;
      if(pending && pending.event.payload.decision_id===p.decision_id) {
        pending.answer=event;
        const ms=Date.parse(event.created_at)-Date.parse(pending.event.created_at);
        if(Number.isFinite(ms) && ms>0) group.wait+=ms;
        pending=null;
        return;
      }
    }
    if(!group || phase && (group.phase!==phase || group.story!==story) ||
       kind==="phase_started" && group.started || kind==="transition" && group.finish) {
      group={event,phase,story,rows:[],wait:0};
      groups.push(group);
      revision=null;
      afterCall=null;
      commands.clear();
    }
    const addRow=props=>{
      const item={entry,event,...props};
      group.rows.push(item);
      return item;
    };
    if(kind==="started" || kind==="transition") return;
    if(kind==="phase_started") {
      group.started=event;
      const key=JSON.stringify([phase,story]);
      group.visit=(visits.get(key) || 0)+1;
      visits.set(key,group.visit);
      if(p.feedback || p.revision_of) addRow({});
    } else if(kind==="phase_completed" || kind==="phase_rejected") {
      group.finish=event;
      if(kind==="phase_rejected") addRow({});
    } else if(kind==="call_started" && call) {
      const diagnosis=call.stage==="ocr_agent";
      // The pre-call notice has no ID yet. Keep one step once the diagnostic call begins.
      const last=group.rows.at(-1)?.event;
      if(call.stage==="environment_setup" && last?.kind==="environment_setup" && last.payload.status==="started") group.rows.pop();
      if(call.stage==="environment_recovery" && last?.kind==="environment_recovery" &&
          last.payload.status==="diagnosing" && !last.payload.call_id) group.rows.pop();
      const item=addRow({call,messages:[],actions:[],revision:diagnosis && revision,
        recheck:call.stage==="ocr_gate" && choice?.payload.action==="recheck_ocr"});
      if(diagnosis) revision=null;
      calls.set(call,item);
      afterCall=null;
    } else if(kind==="ocr_read") {
      group.read=event;
    } else if(kind==="ocr_revision") {
      revision=p.round;
    } else if((kind==="ocr_diagnosis" && afterCall?.call.stage==="ocr_agent" ||
               kind==="ocr_review" && afterCall?.call.stage==="ocr_gate") && afterCall.event.phase===phase) {
      afterCall.outcome=event;
      afterCall=null;
    } else if((kind==="route_proposed" && ["route","route_research"].includes(afterCall?.call.stage) ||
               kind==="route_checked" && afterCall?.call.stage==="route_gate") && afterCall.event.phase===phase) {
      afterCall.outcome=event;
      afterCall=null;
    } else if(kind==="waiting") {
      if(pending) pending.superseded=true;
      pending=addRow({});
    } else if(kind==="command_started") {
      commands.set(p.command,addRow({}));
    } else if(kind==="command_finished" && commands.has(p.command)) {
      commands.get(p.command).finish=event;
      commands.delete(p.command);
    } else addRow({});
  }
  return {groups,add,get active(){return active;},get status(){
    const phase=phaseNames[group?.phase] || group?.phase;
    const where=[phase,group?.story].filter(Boolean).join(" · ");
    if(end) {
      const closed=end.kind==="done" && choice?.payload.action==="close_case";
      const outcome=group?.rows.findLast(r=>r.outcome?.kind==="ocr_diagnosis");
      const summary=closed && outcome && diagnoses[outcome.outcome.payload.verdict];
      return {title:closed?"Закрыто без изменения кода":terminal[end.kind],tone:end.kind==="done"?"ok":"error",
        text:end.payload?.error || end.payload?.message || summary || where,until:end.created_at};
    }
    if(pending) return {title:[where,"Ждёт решения"].filter(Boolean).join(" · "),text:pending.event.payload.prompt,tone:"wait",pending};
    const last=group?.rows.at(-1);
    const recovery=last?.recovery || (last && isRecoveryEvent(last.event) && recoveryInfo(last.event.payload));
    return {title:[where,"В работе"].filter(Boolean).join(" · "),tone:"live",call:last?.call,
      text:latest?.kind==="paused"?"Пауза":recovery ? [recovery.badge,recovery.short].filter(Boolean).join(" · ") : ""};
  }};
}

export function describe(row,label) {
  const {event,answer,finish,call,reply}=row;
  const {payload:p={},kind}=event;
  if(call) {
    const role=roleNames[call.agent] || call.agent;
    const stage=call.stage==="ocr_agent" ? (row.revision?"Уточнение диагноза":"Диагностика") :
      call.stage==="ocr_gate" ? (row.recheck?"Повторная проверка диагноза":"Проверка диагноза") : label(call.stage);
    const round=row.revision || row.outcome?.payload.round;
    const verdict=row.outcome?.payload.review || row.outcome?.payload.verdict || finish?.payload.verdict || reply?.verdict;
    let badge=diagnoses[verdict] || (verdict==="reject"?"На доработку":verdict==="pass"?
      (reply?.editorial?"Принято с редакторским советом":reply?.findings===true?"Принято с замечаниями":"Принято"):reply?.title || "Готово");
    let tone=verdict==="reject"?"error":verdict==="uncertain"?"wait":"ok";
    if(call.status==="failed" || call.status==="interrupted") {
      tone="error";badge=call.status==="failed"?"Ошибка вызова":"Вызов прерван";
    } else if(!finish) {tone="live";badge="В работе";}
    if(row.outcome?.kind==="route_proposed") badge=routeNames[row.outcome.payload.route] || badge;
    const current=row.actions.at(-1);
    const outcome=row.outcome?.payload;
    const recovery=call.stage==="environment_recovery" && row.recovery;
    if(recovery && !["failed","interrupted"].includes(call.status)) {
      badge=recovery.badge;tone=recovery.tone;
    }
    const text=[reply?.body || outcome?.feedback || outcome?.reason,followUpText(outcome?.follow_ups ? outcome : reply)]
      .filter(Boolean).join("\n\n");
    return {title:call.stage?.startsWith("panel_")?stage:stage+" · "+role,round,badge,tone,text,
      short:recovery?.short || reply?.short || preview(text) || (!finish && current ? [current.text,current.file].filter(Boolean).join(" · ") : ""),
      duration:elapsed(call.started_at || event.created_at,finish?.created_at || call.finished_at)};
  }
  if(isRecoveryEvent(event)) return recoveryInfo(p);
  if(kind==="environment_setup") return setupInfo(p);
  if(p.compaction) return compactionInfo(p.compaction);
  if(kind==="story_access" || kind==="story_note") {
    const note=kind==="story_note";
    const title=note ? names.story_note : toolNames[p.tool] || names.story_access;
    const text=note ? p.title : [p.name || p.entry_id,p.size>0 ? p.size+" симв." :
      p.count!=null && "Записей · "+p.count].filter(Boolean).join(" · ");
    return {title,badge:roleNames[p.agent] || p.agent,short:preview(text || ""),text:text || "",tone:"note"};
  }
  if(qualityStages[kind]) return qualityRouteInfo(event);
  if(kind==="follow_up") {
    const badge=followUpStatuses[p.status];
    const text=p.title || "";
    return {title:"Сопутствующий дефект",badge,text,short:preview(text),tone:p.status==="queue_full"?"error":"ok"};
  }
  if(kind==="finding_changed") {
    const text=[p.summary,p.text].filter(Boolean).join("\n\n");
    return {title:findingTitle({...p,id:p.finding_id,story_id:event.story_id}),
      badge:findingStatus[p.status],text,short:preview(p.summary || p.text),
      tone:p.status==="confirmed"?"ok":p.status==="open"?"wait":"note"};
  }
  if(kind==="waiting") {
    const a=answer?.payload;
    const badge=a?decisionText(a.action,p.kind):row.superseded?"Запрос обновлён":row.cancelled?"Без решения":"Ждёт решения";
    const text=[p.prompt,a?.args?.answer,a?.args?.feedback,a?.args?.note].filter(Boolean).join("\n\n");
    return {title:questions[p.kind] || "Запрос решения",badge,text,short:preview(text),
      duration:elapsed(event.created_at,answer?.created_at),
      tone:["operation_failed","interrupted"].includes(p.kind)?"error":"wait"};
  }
  const result=finish?.payload || p;
  const code=result.exit_code;
  const title=names[finish?.kind || kind] || kind;
  const text=kind==="route_evidence"?comparisonText(p):
    kind==="route_selected"?[routeNames[p.route],decisionText(p.outcome),
      ({human:"Решение принял пользователь",agent:"Решение принял судья",auto:"Решение принято автоматически"})[p.decided_by],
      p.proof_source==="route" && "Судья подтвердил итоговый вывод при выборе маршрута.",
      p.reason,p.feedback,followUpText(p)].filter(Boolean).join("\n\n"):
    kind==="route_checked" || kind==="route_proposed"?[p.feedback || p.reason,followUpText(p)].filter(Boolean).join("\n\n"):
    kind==="route_research"?p.note || "Раунд "+p.round:
    kind==="scope_resolved"?"Оставлено "+p.kept+" · исключено "+p.dropped :
    kind==="tests_restored"?"Добавлено тестов · "+p.added:
    kind==="decision"?decisionText(p.action):kind==="artifact"?p.name:
    p.command?[p.command,result.output].filter(Boolean).join("\n"):p.text || p.feedback || p.error || p.path || "";
  const bad=p.error || kind==="phase_rejected" || code!=null && code!==0 || p.verdict==="reject";
  const badge=code!=null?"exit "+code:diagnoses[p.verdict] || (p.verdict==="reject"?"На доработку":p.verdict==="pass"?"Принято":"");
  return {title,badge,text:String(text),short:preview(text),tone:bad?"error":code===0?"ok":"note"};
}
