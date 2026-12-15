export async function showPhoneAccess(ctx,runId,trigger) {
  const {el,field,api}=ctx;
  const dialog=el("dialog",undefined,"phone-access");
  dialog.setAttribute("aria-label","Доступ с телефона");
  const heading=el("div",undefined,"phone-title");
  const close=el("button","Закрыть ×");
  close.type="button";
  close.onclick=()=>dialog.close();
  heading.append(el("h2","Доступ с телефона"),close);
  const content=el("div"),error=el("p",undefined,"phone-error");
  error.setAttribute("role","alert");
  dialog.append(heading,el("p",ctx.task.prompt.split("\n")[0].slice(0,120),"muted"),content,error);
  document.body.append(dialog);
  let timer;
  dialog.onclose=()=>{clearTimeout(timer);dialog.remove();};
  dialog.showModal();
  const path="/runs/"+encodeURIComponent(runId)+"/phone";
  function button(label,call,cls) {
    const b=el("button",label,cls);
    b.type="button";
    b.onclick=async()=>{
      error.textContent="";
      b.disabled=true;
      try {await call();}
      catch(e) {error.textContent=e.message;}
      finally {b.disabled=false;}
    };
    return b;
  }
  async function load(body={action:"status"}) {
    const state=await api(path,body);
    trigger.dataset.active=String(state.active);
    trigger.lastChild.textContent=state.active?"Телефон · подключение открыто":"Телефон";
    if(!dialog.open) return;
    clearTimeout(timer);
    content.replaceChildren();
    if(state.active) {
      const mode=state.mode==="control"?"Управление":"Только просмотр";
      const end=new Date(state.expires*1000);
      content.append(el("strong",mode+" · до "+end.toLocaleTimeString("ru-RU",{hour:"2-digit",minute:"2-digit"})),
        el("p","Подключите телефон к тому же Wi-Fi и отсканируйте QR-код камерой."));
      const img=el("img");
      img.alt="QR-код подключения к задаче";
      img.src=state.qr;
      content.append(img,el("code",new URL(state.url).origin),
        el("p","Локальный сертификат временный. Сверьте адрес и отпечаток SHA-256 в браузере телефона перед подключением."),
        el("code",state.fingerprint,"phone-print"));
      const copy=button("Скопировать ссылку",async()=>{
        await navigator.clipboard.writeText(state.url);
        copy.textContent="Скопировано";
      });
      const row=el("div",undefined,"phone-actions");
      row.append(copy,button("Отключить доступ",()=>load({action:"stop"}),"primary"));
      content.append(row);
      timer=setTimeout(()=>load().catch(e=>{error.textContent=e.message;}),Math.max(0,+end-Date.now()+500));
      return;
    }
    if(!state.addresses.length) {
      content.append(el("p","Локальная сеть не найдена. Подключите компьютер к Wi-Fi."));
      return;
    }
    const host=field("Адрес компьютера в локальной сети","select",{items:state.addresses.map(ip=>[ip,ip])});
    const mode=field("Уровень доступа","select",{items:[["view","Только просмотр"],["control","Просмотр и управление"]]});
    const note=el("p");
    const start=button("Показать QR-код",()=>load({action:"start",mode:mode.input.value,address:host.input.value}),"primary");
    mode.input.onchange=()=>{
      const manage=mode.input.value==="control";
      note.textContent=manage?"Владелец ссылки сможет читать ответы, приостанавливать и продолжать задачу, отвечать на вопросы и согласовать контекст.":"Владелец ссылки увидит фазы, канбан, ответы агентов и текст решения только этого запуска.";
      start.textContent=manage?"Открыть управление на час":"Открыть просмотр на час";
    };
    mode.input.onchange();
    content.append(host.wrap,mode.wrap,note,el("p","Используйте доверенную сеть. Доступ закроется через час или по кнопке отключения.","muted"),start);
  }
  try {await load();} catch(e) {error.textContent=e.message;}
}
