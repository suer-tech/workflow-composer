// Character-based estimate for visible layers. Never use session totals as window occupancy.
export function estimate(text) {
  let weight = text.length;
  for (let i=0;i<text.length;i++) if(text.charCodeAt(i)>127) weight++;
  return Math.ceil(weight/4);
}
const valid = n => Number.isSafeInteger(n) && n >= 0;
const fmt = n => n.toLocaleString("ru-RU");
export function documentDelivery(request) {
  const rows = (request.documents || []).map(doc=>{
    const mode = doc.mode === "history"
      ? "из истории сессии · сообщение короче на " + fmt(doc.omitted) + " зн."
      : "целиком · " + fmt(doc.characters) + " зн.";
    return doc.name + " · " + mode + " · SHA-256 " + doc.version.slice(0,12);
  });
  if(request.session_restored) rows.unshift("Продолжить прежнюю сессию не удалось. Composer начал новую и передал документы целиком.");
  return rows;
}
const item = (tag,text) => {
  const el=document.createElement(tag);
  el.textContent=text;
  return el;
};

export function requestUsage(box,request,blocks,index,previewLimit) {
  const usage=request.pi?.usage?.[index] ?? request.cli?.usage;
  const limit=request.pi?.context_window ?? request.cli?.context_window ?? request.demoWindow ?? previewLimit;
  const visible=estimate(blocks.map(b=>b.text).join(""));
  renderUsage(box,{usage,limit,visible,session:request.session_usage,
    title:request.demoWindow ? "Пример окна" : request.cli?.usage ? "Последний запрос CLI" : "Контекстное окно"});
}

export function renderUsage(box,{usage,limit,visible,session,title}) {
  box.className="token-budget";
  box.replaceChildren();
  const measured=valid(usage?.input_tokens);
  const input=measured ? usage.input_tokens : visible;
  const known=valid(limit) && limit>0;
  const prefix=measured ? "" : "≈ ";
  box.hidden=!valid(input) && !valid(session?.input_tokens) && !valid(session?.output_tokens);
  if(box.hidden) return;
  if(valid(input)) {
    const head=item("div","");
    head.append(item("strong",title), item("b",prefix+fmt(input)+(known?" / "+fmt(limit):"")+" ток."));
    box.append(head);
    if(known) {
      const percent=input/limit*100;
      const label=percent>0 && percent<0.1 ? "< 0,1" : percent.toLocaleString("ru-RU",{maximumFractionDigits:1});
      const line=item("div","");
      const bar=item("span","");
      bar.className="token-track";
      bar.setAttribute("role","progressbar");
      bar.setAttribute("aria-label",title+(measured?" на входе":" по видимому тексту"));
      bar.setAttribute("aria-valuemin","0");
      bar.setAttribute("aria-valuemax",limit);
      bar.setAttribute("aria-valuenow",Math.min(input,limit));
      bar.style.setProperty("--filled",Math.min(percent,100)+"%");
      line.append(bar,item("b",prefix+label+"%"));
      line.className=percent>=90 ? "token-high" : "token-fill";
      box.append(line);
    }
    const details=item("div","");
    details.append(item("span",known ? (input>limit?"Сверх окна модели ":"Свободно ")+prefix+fmt(Math.abs(limit-input)) : "Размер окна модели неизвестен"));
    if(measured) {
      details.append(item("span","Из кэша "+(valid(usage.cached_input_tokens)?fmt(usage.cached_input_tokens):"—")));
      if(valid(usage.output_tokens)) details.append(item("span","Выход "+fmt(usage.output_tokens)));
    }
    box.append(details);
    if(!measured) box.append(item("small","Оценка по видимому тексту. Скрытая история и служебные данные не учтены."));
    box.title="Заполнение на входе, до генерации ответа. Кэш уже входит во входные токены. По слоям показана оценка.";
  }
  if(valid(session?.input_tokens) || valid(session?.output_tokens)) {
    const row=item("div","");
    row.className="token-session";
    const total=(session.input_tokens ?? 0)+(session.output_tokens ?? 0);
    row.append(item("strong",session.session_known ? "За сессию" : "За вызов"),
      item("b",(session.partial?"≥ ":"")+fmt(total)+" ток."));
    box.append(row);
    const breakdown=["Вход "+(valid(session.input_tokens)?fmt(session.input_tokens):"—"),
      "Выход "+(valid(session.output_tokens)?fmt(session.output_tokens):"—")];
    if(valid(session.cached_input_tokens)) breakdown.push("Кэш "+fmt(session.cached_input_tokens));
    if(session.partial) breakdown.push("данные неполные");
    box.append(item("small",breakdown.join(" · ")));
  }
}
