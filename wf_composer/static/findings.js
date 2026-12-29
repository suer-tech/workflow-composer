import {phaseNames,roleNames} from "./transition-plan.js";

export const findingStatus={open:"Открыто",fixed:"Исправлено",confirmed:"Подтверждено",waived:"Принято с замечанием"};
const stageNames={scope:"Удаление пункта",scope_check:"Перепроверка",ocr_gate:"Проверка диагноза",route_gate:"Проверка маршрута",
  scope_hierarchy:"Проверка объёма Story",scope_graph:"Проверка карты ветвлений",gate:"Результат",approval:"Согласование",
  code:"Проверка кода",checks:"Проверки"};
const active=row=>["open","fixed"].includes(row.status);
export function findingTitle(row) {
  return [row.id,phaseNames[row.source_phase || row.phase] || row.phase,row.story_id,
    stageNames[row.stage] || row.stage,roleNames[row.reviewer] || row.reviewer].filter(Boolean).join(" · ");
}

export function findingPanel(el) {
  const panel=el("details",null,"report-findings"), heading=el("summary"), list=el("div");
  let signature;
  panel.hidden=true;
  panel.append(heading,list);
  function update(rows=[]) {
    const next=JSON.stringify(rows);
    if(signature===next) return;
    signature=next;
    panel.hidden=!rows.length;
    const opened=new Set([...list.children].filter(c=>c.open).map(c=>c.dataset.id));
    const remaining=rows.filter(active).length;
    heading.replaceChildren(el("strong","Замечания"),el("span","Активные · "+remaining),
      el("span","Всего · "+rows.length));
    list.replaceChildren(...[...rows].sort((a,b)=>Number(active(b))-Number(active(a))).map(row=>{
      const item=el("details"), title=el("summary");
      item.dataset.id=row.id;
      item.dataset.status=row.status;
      item.open=opened.has(row.id);
      title.append(el("small",findingStatus[row.status]),el("strong",findingTitle(row)),
        el("span",(row.severity==="editorial"?"Рекомендация · ":"")+row.text));
      item.append(title,el("p",row.text));
      if(row.stage==="scope" && row.target) item.append(el("blockquote",row.target));
      const steps=el("ol");
      for(const h of row.history) {
        const step=el("li"), time=el("time",new Date(h.at).toLocaleTimeString("ru-RU"));
        time.dateTime=h.at;
        step.append(time,el("b",findingStatus[h.status]),el("span",h.reason));
        steps.append(step);
      }
      item.append(steps);
      return item;
    }));
  }
  return {panel,update};
}
