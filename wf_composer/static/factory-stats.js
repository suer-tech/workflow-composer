import {diagnoses} from "./journal-text.js";

export function factoryStats(data,{el,btn,open,page,offset}) {
  const panel=el("section",null,"factory-stats");
  const {counts,rows,groups,routes,outcomes}=data;
  if(!counts.runs) {
    panel.append(el("p","Здесь появятся итоги разбора инцидентов этой фабрики.","stats-note"));
    return panel;
  }
  const metrics=el("div",null,"stats-metrics");
  for(const [key,name] of [["cases","Обработок"],["runs","Разборов"],["observed","Наблюдаем"],
                            ["development","Одобрено для разработки"],["pending","Без решения"]]) {
    const cell=el("div");
    cell.append(el("span",name),el("strong",String(counts[key])));
    metrics.append(cell);
  }
  panel.append(metrics,el("p","В итогах учитывается последний разбор каждой обработки. Предыдущие запуски доступны в истории.","stats-note"));
  const lines=el("div",null,"stats-list");
  for(const item of groups) {
    const row=el("div",null,"stats-line");
    const info=el("div");
    info.append(el("strong",item.field || "Без поля"),el("small",item.profile || "Без профиля"));
    row.append(info,el("span","Обработок · "+item.cases),
      el("span","Ошибка модели · "+item.model_errors),el("span","Недостаточно данных · "+item.uncertain));
    lines.append(row);
  }
  panel.append(el("h4","По профилям и полям"),lines,el("h4","История разборов"));
  const history=el("div",null,"stats-list");
  for(const item of rows) {
    const row=btn("",()=>open(item));
    row.className="stats-line";
    row.title="Открыть журнал этого запуска";
    const source=el("div"),route=el("div"),result=el("div");
    const date=new Date(item.created_at).toLocaleString("ru-RU",{day:"numeric",month:"short",hour:"2-digit",minute:"2-digit"});
    source.append(el("strong","#"+item.number+" · "+date),el("small",item.position>1?"Предыдущий разбор":"Последний разбор"));
    route.append(el("strong",routes[item.route] || diagnoses[item.diagnosis] || "Разбор начат"),
      el("small",[item.profile,item.field].filter(Boolean).join(" · ") || "Без профиля"));
    const signal=item.signal || {};
    const facts=[signal.presence && "JEV "+signal.presence,signal.probability!=null && "оценка "+signal.probability.toLocaleString("ru-RU"),
      signal.threshold!=null && "порог "+signal.threshold.toLocaleString("ru-RU"),signal.retries!=null && "повторов "+signal.retries,
      signal.null===true && "поле пустое"].filter(Boolean);
    if(facts.length) route.append(el("small",facts.join(" · ")));
    const review=item.review==="pass"?"принято":item.review==="reject"?"отклонено":"нет оценки";
    result.append(el("span",outcomes[item.outcome] || (item.legacy?"Без выбора маршрута":"Пока без решения")),
      el("small",(item.route?"Маршрут":"Диагноз")+" · "+review));
    const version=el("div");
    version.append(el("span","Карта "+(item.version?"v"+item.version:"—")),el("small",item.base ? "База · "+item.base : "База неизвестна"));
    if(item.revision) version.append(el("small","Обработка · "+item.revision));
    row.append(source,route,result,version);
    history.append(row);
  }
  panel.append(history);
  if(counts.runs>40) {
    const nav=el("div",null,"flow-filters");
    if(offset) nav.append(btn("Назад",()=>page(offset-40)));
    nav.append(el("span",(offset+1)+"–"+(offset+rows.length)+" из "+counts.runs));
    if(offset+rows.length<counts.runs) nav.append(btn("Далее",()=>page(offset+40)));
    panel.append(nav);
  }
  return panel;
}
