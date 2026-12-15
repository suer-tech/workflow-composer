// An editable copy is tied to one engine decision. Polling cannot change the active fields.
function el(tag, text, cls) {
  const x = document.createElement(tag);
  if (text != null) x.textContent = text;
  if (cls) x.className = cls;
  return x;
}
function btn(text, fn, cls="mon-button") {
  const x=el("button",text,cls);
  x.type="button"; x.onclick=fn;
  return x;
}
function list(s) { return s.depends_on || []; }
export function executionOrder(tree) {
  const pending=tree.flatMap(e=>e.stories), done=new Set(), order=[];
  const ids=new Set();
  for (const n of [...tree,...pending]) {
    if (!n.id.trim() || !n.title.trim()) throw Error("Укажите ID и название для "+(n.id || "новой карточки"));
    if(ids.has(n.id)) throw Error("Повторяется ID "+n.id);
    ids.add(n.id);
  }
  if(!pending.length || tree.some(e=>!e.stories.length)) throw Error("Добавьте хотя бы одну Story в каждый Epic.");
  const stories=new Set(pending.map(n=>n.id));
  for (const n of pending) for(const key of list(n))
    if(!stories.has(key)) throw Error(n.id+" — нет Story "+key);
  while (pending.length) {
    const i=pending.findIndex(n=>list(n).every(id=>done.has(id)));
    if(i<0) throw Error("Циклическая зависимость · "+pending.map(x=>x.id).join(", "));
    const [n]=pending.splice(i,1);
    done.add(n.id); order.push(n);
  }
  return order;
}
function prose(parent,text) {
  function paragraph(target,value){
    const p=el("p");
    const tokens=value.split(/(\b(?:S\d{2}[ab]?|T\d{2}|AC-\d{2}|R\d{2})\b|\x60[^\x60]+\x60)/g);
    tokens.forEach((v,i)=>p.append(i%2?el("code",v.replaceAll("\x60","")):document.createTextNode(v)));
    if(value.trim())target.append(p);
  }
  for(const block of (text || "").split(/\n+|(?<=\.\s)(?=Файлы:|Зависимост(?:ь|и):|Критерии приёмки|Проверка |Риски:|Результат:|Условия допуска:|R\d{2}(?:–R\d{2})?[: ,]|S14\.\d )/u)) {
    const source=block.trim();
    if(!source || /^Зависимост(?:ь|и):\s*(?:отсутствуют|нет)\.?$/i.test(source))continue;
    const files=source.match(/^Файлы:\s*(.+?)(?:\.\s+(?=[А-ЯЁA-Z])|$)/u);
    if(files) {
      const fileList=el("details",null,"proposal-files");
      fileList.append(el("summary","Файлы и материалы"));
      for(const path of files[1].split(/,\s+/))fileList.append(el("div",path));
      parent.append(fileList);
      paragraph(parent,source.slice(files[0].length));
    } else {
      if(/^Проверка |^Критерии приёмки/.test(source))parent.append(el("small","КАК ПРОВЕРИТЬ","proposal-label"));
      if(/^R\d\d/.test(source))parent.append(el("small","ОТКРЫТЫЕ РЕШЕНИЯ","proposal-label"));
      paragraph(parent,source);
    }
  }
}
export function proposalView(ctx,path,d,refresh) {
  const box=el("section",null,"mon-panel proposal"), info=d.details;
  const key="plan-draft:"+d.decision_id;
  let tree=structuredClone(info.epics), byOrder=false, busy=false, editing=null;
  try { const saved=JSON.parse(sessionStorage.getItem(key)); if(Array.isArray(saved)) tree=saved; } catch {}
  const head=el("div",null,"proposal-row"), stats=el("small");
  head.append(el("h3","Согласование плана"),stats);
  const toolbar=el("div",null,"proposal-row"), search=el("input");
  search.type="search";search.placeholder="Найти Story, ID или текст";search.setAttribute("aria-label",search.placeholder);
  const groups=btn("По Epic",()=>view(false)), queue=btn("Порядок работы",()=>view(true));
  function view(value) {byOrder=value; editing=null;render();}
  const content=el("div",null,"proposal-tree"), warn=el("p",null,"proposal-warn"), note=el("span");
  warn.setAttribute("role","alert");note.setAttribute("role","status");
  const footer=el("div",null,"proposal-row proposal-actions");
  const save=btn("Сохранить черновик",()=>send("draft"));
  const accept=btn("Утвердить и продолжить",()=>send("edit_accept"),"mon-primary");
  const skip=btn("Без разбиения",()=>send("skip"));
  skip.title="Перейти к выполнению всей задачи как одной Story";
  footer.append(note,skip,save,accept);
  async function send(action) {
    if(busy) return;
    if(action==="skip" && !confirm("Продолжить всю задачу как одну Story? Очередь и контрольные точки предложенного плана будут пропущены."))return;
    if(action==="edit_accept" && !confirm("Утвердить "+tree.length+" Epic и "+tree.flatMap(e=>e.stories).length+" Story? Composer продолжит работу в показанном порядке."))return;
    const body={decision_id:d.decision_id,revision:d.revision};
    busy=true;box.inert=true;
    try {
      if(action==="draft") await ctx.api(path+"/proposal",{...body,epics:tree});
      else await ctx.api(path+"/decisions",{...body,action,args:action==="skip"?{}:{text:JSON.stringify(tree)}});
      sessionStorage.removeItem(key);await refresh();
    } catch(e){warn.textContent=e.message;}
    finally {busy=false;box.inert=false;}
  }
  const expanded=new Set(), folded=new Set(), nav=el("nav",null,"proposal-nav");
  nav.setAttribute("aria-label","Разделы плана");
  function persist(){
    try {sessionStorage.setItem(key,JSON.stringify(tree));note.textContent="Черновик в этой вкладке";}
    catch {note.textContent="Сохраните черновик перед выходом";}
    validate();
  }
  function validate(){
    const all=tree.flatMap(e=>e.stories);
    stats.textContent=tree.length+" Epic   /   "+all.length+" Story   /   "+all.filter(s=>s.requires_approval).length+" с согласованием";
    try {const order=executionOrder(tree);warn.textContent="";accept.disabled=false;return order;}
    catch(e){warn.textContent=e.message;accept.disabled=true;return all;}
  }
  function newItem(parent) {
    const ids=new Set(tree.flatMap(e=>[e.id,...e.stories.map(s=>s.id)]));
    let i=1;while(ids.has((parent?"S":"E")+i))i++;
    editing={id:(parent?"S":"E")+i,title:"",description:""};
    if(parent){parent.stories.push(editing);folded.delete(parent);}
    else {editing.stories=[];tree.push(editing);}
    search.value="";byOrder=false;persist();render();content.querySelector(".proposal-editor input")?.focus();
  }
  function editor(n,siblings){
    const wrap=el("div",null,"proposal-editor");
    function field(label,prop,large=false) {
      const row=el("label",label), input=el(large?"textarea":"input");
      input.value=n[prop] || "";
      input.oninput=()=>{n[prop]=prop==="id"?input.value.trim():input.value;persist();};
      row.append(input);wrap.append(row);
    }
    field("ID","id");field("Название","title");field("Описание","description",true);
    if(!n.stories) {
      const deps=el("label","Выполнить после · ID через запятую"), input=el("input");
      input.value=list(n).join(", ");
      input.oninput=()=>{n.depends_on=[...new Set(input.value.split(/[\s,]+/).filter(Boolean))];persist();};
      const picker=el("div",null,"proposal-deps");
      for(const item of tree.flatMap(e=>e.stories).filter(s=>s!==n)){
        const chip=btn(item.id,()=>{
          const values=new Set(list(n));
          if(values.has(item.id))values.delete(item.id);else values.add(item.id);
          input.value=[...values].join(", ");input.oninput();
        });
        chip.title=item.title;chip.setAttribute("aria-pressed",String(list(n).includes(item.id)));
        picker.append(chip);
      }
      const update=input.oninput;
      input.oninput=()=>{
        update();
        for(const chip of picker.children)chip.setAttribute("aria-pressed",String(list(n).includes(chip.textContent)));
      };
      deps.append(input);
      const approval=el("label","Запросить решение перед началом Story"), check=el("input");
      check.type="checkbox";check.checked=!!n.requires_approval;
      check.onchange=()=>{n.requires_approval=check.checked;persist();};
      approval.prepend(check);wrap.append(deps,picker,approval);
    }
    const actions=el("div",null,"proposal-row");
    actions.append(btn("Удалить",()=>{
      if(!confirm("Удалить "+n.id+(n.stories?" вместе со всеми Story":"")+" из предложения?"))return;
      siblings.splice(siblings.indexOf(n),1);editing=null;persist();render();
    }),btn("Готово",()=>{editing=null;render();}));
    wrap.append(actions);return wrap;
  }
  function row(n, siblings, index, parent){
    const card=el("article",null,parent?"proposal-story":"proposal-epic");
    const opened=parent?expanded.has(n):!folded.has(n);
    const line=el("div",null,"proposal-row");
    const toggle=btn("",()=>{
      const set=parent?expanded:folded;
      if(set.has(n))set.delete(n);else set.add(n);
      render();
    },"proposal-toggle");
    toggle.setAttribute("aria-expanded",String(opened));
    toggle.append(el("code",n.id),el("span",n.title || "Без названия"));
    if(!parent) toggle.append(el("small",n.stories.length+" Story"));
    if(n.requires_approval) toggle.append(el("small","Согласование","proposal-stop"));
    if(parent && byOrder)line.append(el("small",String(index+1).padStart(2,"0")));
    const edit=btn("✎",()=>{editing=editing===n?null:n;render();},"proposal-edit");
    edit.setAttribute("aria-label","Редактировать "+n.id);edit.title=edit.getAttribute("aria-label");
    line.append(toggle,edit);card.append(line);
    if(editing===n)card.append(editor(n,siblings));
    else if(opened) {
      const body=el("div",null,"proposal-copy");
      if(parent)body.append(el("small",parent.id+"   /   "+(list(n).length?"После "+list(n).join(", "):"Без зависимостей")));
      if(parent)prose(body,n.description);
      else if(n.description){
        const more=el("details");
        more.append(el("summary","Описание Epic"));
        prose(more,n.description);body.append(more);
      }
      card.append(body);
    }
    return card;
  }
  function render(){
    const order=validate(), find=search.value.toLowerCase().trim();
    const matches=n=>[n.id,n.title,n.description].join(" ").toLowerCase().includes(find);
    groups.setAttribute("aria-pressed",String(!byOrder));queue.setAttribute("aria-pressed",String(byOrder));
    content.replaceChildren();nav.replaceChildren(el("small",byOrder?"ТОЧКИ СОГЛАСОВАНИЯ":"ПЕРЕЙТИ К EPIC"));
    function shortcut(card,n){
      const link=btn(n.id+"   "+n.title,()=>{
        if(ctx.jump)ctx.jump(card);else card.scrollIntoView({block:"start"});
      },"proposal-link");
      link.title=n.title;nav.append(link);
    }
    if(byOrder){
      order.forEach((s,i)=>{
        const parent=tree.find(e=>e.stories.includes(s));
        if(matches(s)){
          const card=row(s,parent.stories,i,parent);
          content.append(card);
          if(s.requires_approval) shortcut(card,s);
        }
      });
    }else tree.forEach(e=>{
      const children=e.stories.filter(s=>matches(e)||matches(s));
      if(!matches(e)&&!children.length)return;
      const card=row(e,tree);
      if(!folded.has(e)){
        for(const s of children)card.append(row(s,e.stories,order.indexOf(s),e));
        card.append(btn("+ Story",()=>newItem(e),"proposal-add"));
      }
      content.append(card);shortcut(card,e);
    });
    if(!content.children.length)content.append(el("p","Нет карточек для отображения","mon-muted"));
  }
  search.oninput=()=>{folded.clear();render();};
  toolbar.append(groups,queue,search,btn("+ Epic",()=>newItem()));
  if(info.generated) toolbar.append(btn("Версия Plan",()=>{
    if(confirm("Загрузить исходный вариант Plan вместо текущего черновика?")){
      tree=structuredClone(info.generated);persist();render();
    }
  }));
  box.append(head,toolbar);
  if(info.feedback)box.append(el("p",info.feedback,"mon-muted"));
  if(info.previous_edit)box.append(btn("Восстановить несохранённые изменения",()=>{
    try{tree=JSON.parse(info.previous_edit);persist();render();}catch{warn.textContent="Не удалось загрузить правки";}
  }));
  if(!ctx.demo) {
    const checks=el("details",null,"proposal-checks"), summary=el("summary","Проверки перед запуском");
    checks.append(summary);box.append(checks);
    ctx.api(path+"/preflight").then(rows=>{
      if(!rows.length){checks.remove();return;}
      const missing=rows.filter(r=>!r.argv.length).length, risky=rows.filter(r=>r.risks?.length).length;
      summary.textContent="Проверки · "+rows.length+" команд"+(missing?" · выбрать "+missing:"")+(risky?" · требуется внимание":"");
      if(risky)summary.className="proposal-warn";
      for(const row of rows) {
        const card=el("div");
        card.append(el("small",row.purpose+"   /   "+row.cwd),el("code",row.argv.join(" ") || row.source));
        if(row.dependencies)card.append(el("p","Python "+(row.python||"")+" · зависимостей "+row.dependencies+" · отдельное окружение"));
        for(const name of row.risks||[])card.append(el("p","Возможна внешняя интеграция при импорте · "+name,"proposal-warn"));
        for(const name of Object.keys(row.scripts||{}))card.append(el("p","Скрипт из плана · "+name));
        checks.append(card);
      }
      checks.append(el("p","Выбор окружения и скриптов — перед началом работы. Неизвестные команды потребуют согласования в Verify.","mon-muted"));
    }).catch(e=>{summary.textContent="Не удалось проверить окружение · "+e.message;});
  }
  const columns=el("div",null,"proposal-columns");
  columns.append(nav,content);
  box.append(columns,warn,footer);
  render();return box;
}
