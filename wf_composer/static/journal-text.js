import {inline,jsonBody,markdownHeading,orderedNumber,tableCells,tableDivider} from "./text-format.js";
import {sentenceParts} from "./workspace-description.js";
import {qualityRouteLabel,environmentTitle} from "./transition-plan.js";

// Use only the public log excerpt here. Private requests are loaded by the call inspector.
export const diagnoses={no_defect:"Дефект не подтверждён",confirmed:"Дефект подтверждён",uncertain:"Недостаточно данных"};
export const routeNames={normal:"Штатная обработка",model_error:"Ошибка модели",investigate:"Нужно исследование",
  already_fixed:"Уже исправлено",prompt:"Правка промпта",local:"Локальная правка",architecture:"Архитектурное изменение",diagnostics:"Улучшить диагностику"};
export const qualityStages = {build_route:"gate",verify_route:"verify_analysis",review_route:"review_analysis"};
export function compactionInfo(data) {
  const [badge,tone]=({started:["Началось","live"],completed:["Завершено","ok"],failed:["Ошибка","error"],
    aborted:["Прервано","wait"]})[data.status] || ["Сжатие","note"];
  const reason=({threshold:"Окно модели близко к заполнению",overflow:"Контекст вышел за пределы окна модели"})[data.reason];
  const fmt=value=>Number.isFinite(value)?value.toLocaleString("ru-RU"):"—";
  const size=(data.tokens_before!=null || data.tokens_after!=null) &&
    "Контекст · "+fmt(data.tokens_before)+" → "+fmt(data.tokens_after)+" ток.";
  const turns=data.turns?.length && "Запросы Pi · "+data.turns.map(turn=>"№"+turn).join(", ");
  const usage=data.usage;
  const cost=usage && "Сжатие · вход "+fmt(usage.input_tokens)+" · из кэша "+fmt(usage.cached_input_tokens)+" · выход "+fmt(usage.output_tokens);
  const short=[reason,size,data.will_retry && "Запрос будет повторён"].filter(Boolean).join(" · ");
  return {title:"Сжатие контекста Pi",badge,tone,short,text:[short,turns,cost].filter(Boolean).join("\n")};
}
export function qualityRouteInfo({kind,payload:data}) {
  const badge=qualityRouteLabel(data);
  const text=data.reason || data.text || "";
  const title=kind==="build_route" ? (data.actor==="human"?"Решение человека · Build":"Решение судьи Build") :
    kind==="review_route"?"Выбор агента Review":"Выбор агента Verify";
  return {title,badge,text,short:preview(text),
    tone:["review","approve"].includes(data.route)?"ok":data.route==="human"?"wait":"note"};
}
function sampleText(sample) {
  if (!sample.available) return "Сравнение обработок недоступно";
  const legacy=sample.different==null;
  const counts=[
    !legacy ? "Прочитано обработок · "+sample.read : null,
    sample.compared ? `совпадений по признакам ${sample.matching} из ${sample.compared}` :
      legacy && sample.unreadable ? null : "нет сопоставимых обработок",
    sample.different ? `отличаются ${sample.different}` : null,
    sample.incomplete ? `неполные данные у ${sample.incomplete}` : null,
    sample.unreadable ? (legacy?"пропущено при прежнем сравнении ":"без данных ")+sample.unreadable : null
  ];
  const labels={absent:"JEV не нашёл значение у ",present:"JEV нашёл значение у ",
    uncertain:"JEV не дал однозначной оценки у ",unavailable:"JEV недоступен у ",
    blocked:"проверка заблокирована у ",no_text:"нет текста для проверки у "};
  const fields=[sample.filled ? "Поле заполнено у "+sample.filled : null,
    ...Object.entries(sample.presence || {}).filter(([key,n])=>labels[key] && n).map(([key,n])=>labels[key]+n)];
  return [counts,fields].map(row=>row.filter(Boolean).join(" · ")).filter(Boolean).join("\n");
}
export function comparisonText({similar,git,history}={}) {
  const versions=git?.events?.join(", ");
  return [
    git && ("Обработка · "+(versions || "версия неизвестна")+" → база · "+(git.base || "неизвестна")),
    git?.status==="different"?"Изменено файлов · "+git.total:git?.status==="same"?"Версии совпадают":
      git?.status==="unavailable"?"Сравнение версий недоступно":null,
    similar && sampleText(similar),
    history?.previous && ("Других обработок в статистике по этому полю · "+history.previous.reduce((s,v)=>s+v.n,0))
  ].filter(Boolean).join("\n");
}
const sections={route:"Маршрут",diagnosis:"Диагноз",expected:"Ожидалось",actual:"Получено",location:"Первое расхождение",
  reproduction:"Воспроизведение",test_gap:"Проверки",version_check:"Сравнение версий",model_evidence:"Вход и ответ модели",missing:"Чего не хватает",new_evidence:"Новые данные",commit:"Коммит",summary:"Вывод",feedback:"Комментарий",evidence:"Основания",gaps:"Чего не хватает",
  route_decision:"Решение судьи",findings:"Замечания",scope:"Объём работ",questions:"Вопросы",recommendations:"Рекомендации",
  reason:"Причина",answer:"Ответ",description:"Описание",title:"Название",verdict:"Вердикт",decision:"Решение"};
export const routeActions={review_route:"Проверить маршрут в Enrich",investigate:"Продолжить исследование",develop:"Передать в разработку",
  observe:"Наблюдать без правок",diagnostics:"Записать предложение по диагностике",inconclusive:"Завершить без установленной причины"};
const decisions={...routeActions,accept:"Принято",approve:"Согласовано",reject:"Отклонено",rework:"На доработку",skip:"Пропущено",
  edit:"Исправлено",edit_accept:"Исправления приняты",edit_review:"Исправления отправлены на проверку",
  finish_brief:"Брифинг завершён. Оставшиеся вопросы сохранены открытыми.",
  more_questions:"Разрешён ещё один раунд брифинга",answer:"Ответ",register:"Команда подтверждена",
  resume:"Работа возобновлена",retry:"Повторить попытку",stop:"Остановить запуск",continue:"Продолжить",
  close_case:"Закрыть без изменения кода",recheck_ocr:"Повторно проверить диагноз",resolve_scope:"Применить решения",
  isolated_checks:"Изолированные тесты",project_runner:"Скрипт проекта",allow_integration:"Интеграционные тесты разрешены",
  trust_isolated:"Запомнить изолированный профиль",complete_tests:"Продолжить с сохранённых тестов",
  complete_build:"Продолжить текущий Build",accept_generated:"Принять предложение Plan",extend:"Разрешить ещё попытки",
  pass:"Пропустить дальше",review:"Отправить на проверку",architect:"Вернуть в Architect",submit:"Отправлено"};
export function decisionText(action,kind) {
  if(action==="accept" && kind==="ocr_decision") return "Продолжить разбор";
  if(action==="accept" && kind==="story_approval") return "Начать Story";
  if(action==="continue" && kind==="brief_budget") return "Продолжить Enrich";
  return decisions[action] || action;
}

const segments=new Intl.Segmenter("ru",{granularity:"word"});
export function preview(text,limit=190) {
  // Prefer one complete sentence. Keep dots in file names, versions and IDs.
  const lines=String(text || "").split("\n").map(l=>l.trim()).filter(Boolean);
  const line=lines.find(l=>!markdownHeading(l) && !l.startsWith("|") && !l.startsWith("```")) || lines[0] || "";
  const title=markdownHeading(line)?.title ?? line;
  let clean=title.startsWith("- ") || title.startsWith("* ") ? title.slice(2).trimStart() : title;
  clean=clean.replaceAll("**","").replaceAll("`","");
  if(clean.endsWith("]") && clean.at(-10)==="[" && !clean.at(-11)?.trim() &&
     [...clean.slice(-9,-1).toLowerCase()].every(c=>"0123456789abcdef".includes(c)))
    clean=clean.slice(0,-10).trimEnd();
  for(const [key,value] of Object.entries(diagnoses)) {
    if (!clean.includes(key)) continue;
    clean=Array.from(segments.segment(clean),({segment})=>segment===key ? "«"+value.toLowerCase()+"»" : segment).join("");
  }
  const parts=sentenceParts(clean);
  let sentence=parts[0].value;
  if(parts[1] && sentence.length<65 && sentence.length+parts[1].value.length+1<=limit)
    sentence+=parts[0].gap+parts[1].value;
  if(sentence && sentence.length<=limit) return sentence;
  if(clean.length<=limit) return clean;
  const fragment=clean.slice(0,limit);
  const end=segments.segment(fragment).containing(fragment.length-1)?.index;
  return fragment.slice(0,end || limit).trimEnd()+"…";
}

function asText(value,depth=0) {
  if(value==null || value==="") return "";
  if(typeof value==="boolean") return value?"Да":"Нет";
  if(typeof value!=="object") return String(value);
  if(depth>4) return JSON.stringify(value);
  if(Array.isArray(value)) return value.map(v=>asText(v,depth+1)).filter(Boolean).map(t=>"- "+t).join("\n");
  return Object.entries(value).map(([k,v])=>{
    const line=asText(v,depth+1);
    return line && "**"+(sections[k] || k)+"** · "+line;
  }).filter(Boolean).join("\n");
}

export const followUpStatuses={created:"Создана задача",queued:"В очереди",existing:"Уже есть задача",
  queue_full:"Очередь заполнена, задача не создана"};

export function setupInfo({status,text=""}) {
  const [badge,tone]=({started:["Начало","note"],completed:["Завершено","ok"],installed:["Пакет установлен","ok"],
    blocked:["Установка заблокирована","error"],failed:["Ошибка установки","error"]})[status] || ["","note"];
  return {title:environmentTitle,badge,tone,text,short:preview(text)};
}

const recoveryStates={
  diagnosing:["Диагностика","live"],installing:["Установка пакета","live"],installed:["Пакет установлен","ok"],
  retrying:["Повтор проверки","live"],passed:["Проверка пройдена","ok"],blocked:["Установка заблокирована","error"],
  failed:["Сбой восстановления","error"],unchanged:["Без изменений","note"]
};
export function isRecoveryEvent({kind,payload}) {
  return kind==="environment_recovery" || kind==="agent_message" && payload?.tool==="install_dependency" && !!payload.status;
}
export function recoveryInfo(data,previous) {
  const [badge,tone]=recoveryStates[data.status] || ["Восстановление","note"];
  const purpose=({test:"Тесты",lint:"Линтер"})[data.purpose] || data.purpose;
  const scope=[purpose,data.project,data.attempt && "Попытка "+data.attempt].filter(Boolean).join(" · ");
  const same=previous?.scope===scope && (!data.package || data.package===previous.package);
  const requirement=data.requirement || (same && previous.requirement) || data.package;
  const source=data.source && "Источник · "+data.source;
  const text=data.text==="install_dependency · "+data.status ? "" : data.text;
  const details=[...new Set([text,data.reason,source].filter(Boolean))].join("\n");
  const update=[...new Set([text,!same && data.reason,!same && source].filter(Boolean))].join("\n");
  return {title:"Окружение проверок",badge,tone,scope,details,update,requirement,package:data.package,
    short:[requirement,scope || preview(text || data.reason)].filter(Boolean).join(" · "),
    text:[requirement,scope,details].filter(Boolean).join("\n")};
}

export function followUpLabel(item) {
  const decision=item.decision==="create"?"Выделить в задачу":item.decision==="skip"?"Не выделять":"Предложение";
  return [followUpStatuses[item.status] || decision,item.title || item.id,item.reason || item.description].filter(Boolean).join(" · ");
}

export function followUpText(payload) {
  const items=Array.isArray(payload?.follow_ups)?payload.follow_ups.filter(item=>item?.title || item?.id):[];
  return items.length ? "## Сопутствующие дефекты\n"+items.map(item=>"– "+followUpLabel(item)).join("\n") : "";
}

export function resultText(text,stage) {
  const raw=String(text || "").trim();
  const body=jsonBody(raw);
  if(!body.startsWith("[") && !body.startsWith("{")) return {body:raw};
  let data;
  try {data=JSON.parse(body);}
  catch {return {body:raw,short:raw.startsWith("{")?"Фрагмент ответа. Откройте запрос и ответ для полного текста.":""};}
  if(Array.isArray(data)) return {body:asText(data)};
  if(stage==="verify_scope" && Array.isArray(data.checks)) {
    const choices=data.checks.map(check=>{
      const files=Array.isArray(check?.files)?check.files:[];
      const kind=String(check?.id||"").split(":")[0];
      const name=({test:"Тесты",lint:"Линтер",mutation:"Мутационные тесты",coverage:"Покрытие",complexity:"Сложность",sast:"SAST",dast:"DAST"})[kind]||"Проверка";
      if(check?.mode==="reuse") return "## "+name+" · Из журнала Verify\nПопытка "+asText(check.attempt_id);
      const label=({full:"Весь набор",unrelated:"Проект не затронут",files:"Файлов · "+files.length})[check?.mode];
      return "## "+name+" · "+(label||asText(check?.mode))+"\n"+files.map(f=>"• "+f).join("\n");
    });
    return {title:"Охват проверок",body:[data.reason,...choices].filter(Boolean).join("\n\n")};
  }
  if(stage==="environment_setup") {
    const title=({ready:"Можно продолжать",install:"Предложена установка",human:"Нужна помощь"})[data.action];
    if(title) return {title,body:[data.reason,asText(data.packages)].filter(Boolean).join("\n\n")};
  }
  if(stage==="environment_recovery") {
    const title=({install_dependency:"Предложена установка",retry:"Запрошен повтор проверки",
      report:"Заключение агента"})[data.action];
    if(title) return {title,body:recoveryInfo(data).text || asText(data.summary || data)};
  }
  const {verdict,findings,summary,feedback,finding_kind,follow_ups,...rest}=data;
  const editorial=verdict==="pass" && findings===true && finding_kind==="editorial";
  const title=diagnoses[verdict] || (verdict==="pass" ? (editorial?"Редакторский совет":findings===true?"Принято с замечаниями":"Принято") :
    verdict==="reject" ? "На доработку" : verdict);
  const main=[summary,feedback].filter(Boolean).map(v=>asText(v)).join("\n\n");
  if(typeof findings!=="boolean" && findings!=null) rest.findings=findings;
  const blocks=[main];
  for(const [key,value] of Object.entries(rest)) {
    if(key==="pipeline_run_id") continue;
    const body=key==="route_decision" && ({accept:"Принять маршрут",investigate:"Доисследовать",human:"Передать человеку"})[value] ||
      key==="route" && (["verify_analysis","review_analysis"].includes(stage) ? qualityRouteLabel(data) : routeNames[value]) ||
      key==="diagnosis" && diagnoses[value] || asText(value);
    if(body) blocks.push("## "+(sections[key] || key)+"\n"+body);
  }
  return {body:blocks.filter(Boolean).join("\n\n"),verdict,title,findings,editorial,follow_ups};
}

export function prose(node,text) {
  node.replaceChildren();
  const lines=text.replaceAll("\r\n","\n").split("\n");
  let fence=false;
  for(let i=0;i<lines.length;i++) {
    const line=lines[i];
    if(i) node.append("\n");
    if(line.startsWith("```")) {fence=!fence;node.append(line);continue;}
    if(fence) {node.append(line);continue;}
    if(line.trimStart().startsWith("|") && tableDivider(lines[i+1])) {
      const wrap=document.createElement("div"),table=document.createElement("table");
      wrap.className="journal-table";
      const head=i;
      for(;i<lines.length && lines[i].trimStart().startsWith("|");i++) {
        if(i===head+1) continue;
        const row=table.insertRow();
        for(const value of tableCells(lines[i])) {
          const cell=document.createElement(i===head?"th":"td");
          inline(cell,value);
          row.append(cell);
        }
      }
      i--;
      wrap.append(table);node.append(wrap);
      continue;
    }
    const heading=markdownHeading(line), value=line.trimStart();
    if(heading) {
      const title=document.createElement("strong");
      title.className="talk-heading";
      inline(title,heading.title);node.append(title);
    } else if(line.length>320 && !["|","- ","* "].some(mark=>value.startsWith(mark)) && orderedNumber(value)==null) {
      let paragraph="";
      for(const {value,gap} of sentenceParts(line)) {
        paragraph+=value;
        if(gap && paragraph.length>215) {
          inline(node,paragraph);node.append("\n\n");paragraph="";
        } else paragraph+=gap;
      }
      inline(node,paragraph);
    } else inline(node,line.startsWith("- ") ? "• "+line.slice(2) : line);
  }
}
