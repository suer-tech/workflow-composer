// Readiness is an explicit local inspection, independent of the live polling loop.
export async function inspectFactory(root,{api,base,el,btn}) {
  const panel=el("dialog",null,"factory factory-inspect");
  panel.setAttribute("aria-label","Готовность фабрики");
  const content=el("section");
  const head=el("header");
  const close=btn("Закрыть",()=>panel.close());
  head.append(el("h2","Перед запуском"),close);
  panel.append(head,content);
  panel.onclose=()=>panel.remove();
  root.append(panel);
  panel.showModal();
  function details(title,items,open=false) {
    const group=el("details"), list=el("ul");
    group.append(el("summary",title+" · "+items.length),list);
    group.open=open;
    for(const text of items) list.append(el("li",text));
    if(items.length) content.append(group);
  }
  async function load(){
    content.textContent="Проверяем локальные настройки…";
    try {
      const d=await api(base+"/factory-readiness");
      content.replaceChildren(el("strong",(d.base || "База не выбрана")+" · "+(d.head?.slice(0,12) || "нет коммита")));
      if(d.behind!=null)content.append(el("p","По локальной ссылке на удалённую ветку · позади "+d.behind+" · впереди "+d.ahead+". Сеть не использовалась."));
      details("Требует внимания",d.warnings,true);
      if(!d.git.head && d.first.length){
        const form=el("details");
        form.append(el("summary","Первый коммит · выбрать файлы"));
        const paths=[];
        for(const name of d.first){
          const label=el("label"),input=el("input");
          input.type="checkbox"; input.value=name;
          label.append(input,el("span",name));form.append(label);paths.push(input);
        }
        const error=el("p","","factory-error");
        form.append(error,btn("Создать локальный коммит из выбранных файлов",async()=>{
          try{
            await api(base+"/initial-files",{paths:paths.filter(i=>i.checked).map(i=>i.value)});
            await load();
          }catch(e){error.textContent=e.message;}
        }));
        content.append(form);
        details("Исключены из выбора",d.excluded);
      }
      details("Изменения основной папки вне рабочей копии",d.changes);
      details("Где может понадобиться решение",d.stops,true);
      const time=v=>v?new Date(v*1000).toLocaleString("ru-RU"):"не подтверждено";
      content.append(el("p","Последняя доставка · "+time(d.receipt)));
      if(d.adapter || d.read)content.append(el("p","Адаптер OCR · "+(d.adapter?"привязан":"не подключён")+
        ". Последнее успешное чтение · "+time(d.read)));
      details("Проверки в локальной папке",d.checks.map(c=>[c.cwd,c.argv.join(" ") || c.source,
        c.dependencies && "зависимостей "+c.dependencies,c.risks?.length && "нужна изоляция "+c.risks.join(", ")].filter(Boolean).join(" · ")));
      details("Исполнители",d.roles.map(r=>[r.phase,r.role,r.runtime,r.model,r.thinking].filter(Boolean).join(" · ")));
      details("Принятые исправления",d.fixes.map(f=>f.sha.slice(0,10)+" · "+f.summary));
      content.append(el("small","Фактические команды и их разрешения сверяются ещё раз в рабочей копии. Проверка не обращается к серверу и моделям."));
    }catch(error){content.textContent=error.message;}
  }
  await load();
}
