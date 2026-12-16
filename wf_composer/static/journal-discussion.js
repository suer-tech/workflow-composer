import {phaseNames,roleNames} from "./transition-plan.js";

const panel={panel_product_owner:"Владелец продукта",panel_engineer:"Инженер",panel_tester:"Тестировщик"};
const decisions={accept:"Принято",reject:"Отклонено",rework:"На доработку",skip:"Пропустить",edit:"Исправлено",
  finish_brief:"Брифинг завершён. Оставшиеся вопросы сохранены открытыми.",
  more_questions:"Разрешён ещё один раунд брифинга",
  answer:"Ответ",register:"Команда подтверждена",resume:"Продолжить",retry:"Повторить",stop:"Остановить"};
function el(tag,text,cls) {
  const node=document.createElement(tag);
  if(text!=null) node.textContent=text;
  if(cls) node.className=cls;
  return node;
}
function control(text,fn) {
  const button=el("button",text);
  button.type="button";
  button.onclick=fn;
  return button;
}
// Model text is untrusted. Render a small set of Markdown tokens as text nodes only.
function prose(node,text) {
  node.replaceChildren();
  const inline=(target,line)=>{
    for(const chunk of line.split(/(\*\*[^*\n]+\*\*|\x60[^\x60\n]+\x60)/g)) {
      if(chunk.startsWith("**") && chunk.endsWith("**") && chunk.length>4) {
        const strong=el("strong");
        inline(strong,chunk.slice(2,-2));
        target.append(strong);
      } else if(chunk.startsWith("\x60") && chunk.endsWith("\x60") && chunk.length>2)
        target.append(el("code",chunk.slice(1,-1)));
      else target.append(chunk);
    }
  };
  let fence=false;
  for(const [index,line] of text.split("\n").entries()) {
    if(index) node.append("\n");
    if(line.startsWith("\x60\x60\x60")) {fence=!fence;node.append(line);continue;}
    if(fence) {node.append(line);continue;}
    const heading=line.match(/^#{1,6}\s+(.+)/);
    if(heading) {
      const title=el("strong",null,"talk-heading");
      inline(title,heading[1]);node.append(title);
    } else inline(node,line.replace(/^- /,"• "));
  }
}
function byId(text,id) {
  if(!id)return null;
  try {
    const row=JSON.parse(text.trim().replace(/^\x60{3}json|\x60{3}$/g,"").trim())[id];
    return typeof row==="string"?row:row?.answer;
  }catch{return null;}
}
function questions(text) {
  try {
    const data=JSON.parse(text.trim().replace(/^\x60{3}(?:json)?\s*|\s*\x60{3}$/gi,""));
    if(Array.isArray(data) && data.every(q=>typeof q==="string" && q.trim())) return data;
  } catch { /* An incomplete excerpt stays visible as a regular reply. */ }
}
// Only attribute excerpts when the agent provided an unambiguous numbered series.
function numbered(text,count) {
  for(const depth of [3,2,4,1]) {
    const headings=[...text.matchAll(/^(\x23{1,6})\s+(.+)$/gm)].filter(m=>m[1].length<=depth);
    const numbers=headings.map(m=>m[1].length===depth && m[2].match(/^(?:Вопрос\s+)?(\d+)[.):]\s+/i));
    const indices=numbers.flatMap((m,i)=>m ? [i] : []);
    if(indices.length===count && indices.every((i,n)=>Number(numbers[i][1])===n+1)) {
      return indices.map(i=>text.slice(headings[i].index,headings[i+1]?.index).trim());
    }
  }
}

export function discussionView(ctx,path,label,jump) {
  const box=el("div",null,"journal-discussion");
  box.hidden=true;
  const full=new Map();
  let signature="";
  const title=call=>panel[call.stage] || (call.stage==="synthesis" ? "Сводка" :
    [label(call.stage),call.agent!=="executor" && (roleNames[call.agent] || call.agent)].filter(Boolean).join(" · "));
  const time=event=>new Date(event.created_at).toLocaleTimeString("ru-RU");
  const source=call=>control("№"+call.index+" ↗",()=>jump(call));
  function author(call,name=title(call)) {
    const head=el("div",null,"talk-author");
    head.append(el("strong",name),el("time",time(call.event)),source(call));
    return head;
  }
  async function response(call) {
    if(full.has(call.index)) return full.get(call.index);
    const pending=ctx.api(path+"/context",{phase:call.phase,call_id:call.event.payload.call_id,incoming:true})
      .then(result=>result.request?.response || "");
    full.set(call.index,pending);
    try {return await pending;}
    catch(error) {full.delete(call.index);throw error;}
  }
  function message(call,parent,round) {
    const row=el("article",null,"talk-message");
    row.append(author(call));
    const body=el("div",null,"talk-text");
    row.append(body);parent.append(row);
    function show(text) {
      prose(body,text || ({running:"Готовит ответ…",failed:"Ошибка вызова",interrupted:"Вызов прерван"}[call.status] || "Нет текстового ответа"));
    }
    const excerpt=call.fullResponse || call.excerpt || "";
    if(call.questionId){
      body.textContent="Загрузка…";
      response(call).then(text=>{
        const single=call.summary_ids?.length===1 && !text.trimStart().startsWith("{");
        prose(body,byId(text,call.questionId) || (single ? text : "Нет ответа по этому вопросу."));
      }).catch(()=>prose(body,"Не удалось загрузить ответ."));
      return;
    }
    show(excerpt);
    if(!call.fullResponse && call.status==="ok" && (!excerpt || excerpt.includes("… [сокращено] …"))) {
      const more=control("Показать полный ответ",async()=>{
        more.disabled=true;
        try {
          const text=await response(call);
          if(!text) throw new Error("Нет ответа");
          call.fullResponse=text;
          show(text);
          more.remove();
        }
        catch {more.textContent="Повторить загрузку";more.disabled=false;}
      });
      row.append(more);
    }
    if(round) row.dataset.voice=call.stage;
    row.dataset.status=call.status;
  }
  function fold(key,caption) {
    const item=el("details");
    item.dataset.talkKey=key;
    item.append(el("summary",caption));
    return item;
  }
  function renderRound(round,container) {
    const {start,questions:qs,experts,answers}=round;
    const answered=answers.filter(c=>c.status==="ok").length;
    const titleRow=el("div",null,"talk-round-title");
    titleRow.append(el("strong","Enrich · Брифинг "+round.number),el("span","Готово "+answered+" из "+qs.length),source(start));
    container.append(titleRow);
    const positions=el("div",null,"talk-experts");
    for(const expert of experts) {
      const item=fold("panel"+expert.index,panel[expert.stage]+(expert.status==="running" ? " · отвечает…" : ""));
      item.dataset.status=expert.status;
      item.ontoggle=()=>{
        if(item.open && !item.querySelector("article")) message(expert,item,true);
      };
      positions.append(item);
    }
    if(experts.length) container.append(positions);
    for(const [n,q] of qs.entries()) {
      const answer=answers[n];
      const failures=round.failures.get(n) || [];
      const item=fold(start.index+"-"+n);
      item.className="talk-question";
      const head=item.firstChild;
      const question=el("span");
      prose(question,q);
      head.append(el("span",String(n+1).padStart(2,"0")),question);
      const status=answer?.status || failures.at(-1)?.status || "queued";
      item.dataset.status=status;
      head.append(el("small",({ok:"Готово",running:"Сводка…",failed:"Ошибка",interrupted:"Прерван"})[status] || "Ожидает"));
      const details=el("div",null,"talk-replies");
      item.append(details);
      item.ontoggle=()=>{
        if(!item.open || details.childElementCount) return;
        for(const expert of experts) {
          const row=el("article",null,"talk-message");
          row.dataset.voice=expert.stage;
          const body=el("div",expert.status==="running" ? "Готовит ответ…" : "Загрузка…","talk-text");
          row.append(author(expert),body);
          details.append(row);
          if(expert.status!=="ok") {if(expert.status!=="running") body.textContent="Ответ не получен";continue;}
          async function load() {
            try {
              const text=await response(expert);
              if(!ctx.live() || !box.contains(row)) return;
              const section=byId(text,answer?.questionId) || numbered(text,qs.length)?.[n];
              if(section) prose(body,section);
              else {
                body.textContent="В ответе нет однозначной нумерации по вопросам. ";
                body.append(control("Весь ответ роли",()=>{body.textContent=text || "Текст недоступен";}));
              }
            } catch {body.replaceChildren(control("Повторить загрузку",load));}
          }
          load();
        }
        for(const failure of failures) message(failure,details,true);
        if(answer) {
          message(answer,details,true);
          if(experts.length && answer.status==="ok") {
            const summary=details.lastElementChild;
            details.prepend(control("К сводке ↓",()=>summary.scrollIntoView({block:"start"})));
          }
        }
        else if(!experts.length && !failures.length) details.append(el("p","Ответов пока нет.","mon-muted"));
      };
      container.append(item);
    }
  }

  function render(entries) {
    const rows=entries.filter(({node,event})=>!node.hidden && ["call_started","waiting","decision"].includes(event.kind));
    const next=JSON.stringify(rows.map(({event,call})=>[event.id,call?.status,call?.excerpt?.length]));
    if(signature===next) return;
    signature=next;
    const visible=box.parentElement;
    const previousTop=visible?.scrollTop;
    const open=new Set([...box.querySelectorAll("details[open]")].map(d=>d.dataset.talkKey));
    const content=document.createDocumentFragment();
    let round,number=0;
    const groups=[];
    for(const {event,call} of rows) {
      if(event.kind!=="call_started") {groups.push({event});continue;}
      if(call.stage==="briefing") {
        round=null;
        const qs=questions(call.excerpt);
        if(qs?.length) {
          round={start:call,number:++number,questions:qs,experts:[],answers:[],failures:new Map()};
          groups.push({round});
          continue;
        }
        if(call.status==="ok" && !qs && !call.briefLoaded) {
          call.briefLoaded=true;
          response(call).then(text=>{
            if(!ctx.live() || !questions(text)) return;
            call.excerpt=text;
            if(!box.hidden) {signature="";render(entries);}
          }).catch(()=>{call.briefLoaded=false;});
        }
      }
      if(round && call.attempt_id===round.start.attempt_id && call.phase===round.start.phase) {
        if(panel[call.stage]) {round.experts.push(call);continue;}
        if(call.stage==="synthesis" && (call.summary_ids?.length || round.answers.length<round.questions.length)) {
          // Failed attempts are retried at the same question. Only an answer advances the list.
          if(call.summary_ids?.length && call.status==="ok"){
            for(const id of call.summary_ids){
              const index=round.answers.findIndex(a=>a.questionId===id);
              const answer={...call,questionId:id};
              if(index>=0)round.answers[index]=answer;
              else round.answers.push(answer);
            }
            continue;
          }
          const index=round.answers.length;
          if(["failed","interrupted"].includes(call.status)) {
            if(!round.failures.has(index)) round.failures.set(index,[]);
            round.failures.get(index).push(call);
          } else round.answers.push(call);
          continue;
        }
      }
      if(call.phase!=="enrich") round=null;
      groups.push({call});
    }
    for(const {round,call,event} of groups) {
      if(round && (round.experts.length || round.answers.length || round.failures.size)) {
        renderRound(round,content);
      } else if(call || round) {
        const c=call || round.start;
        const text=questions(c.excerpt);
        const item=fold("call"+c.index,[phaseNames[c.phase] || c.phase,c.event.story_id,title(c),
          c.status==="running" && "В работе",c.status==="failed" && "Ошибка"].filter(Boolean).join(" · "));
        item.className="talk-call";
        item.dataset.status=c.status;
        if(text) {
          item.append(author(c),el("div",text.length ? text.map((q,i)=>(i+1)+". "+q).join("\n\n") : "Дополнительных вопросов нет.","talk-text"));
        } else item.ontoggle=()=>{
          if(item.open && !item.querySelector("article")) message(c,item);
        };
        content.append(item);
      } else {
        const p=event.payload || {};
        const waiting=event.kind==="waiting";
        const text=waiting ? p.prompt : [decisions[p.action] || p.action,p.args?.answer,p.args?.feedback].filter(Boolean).join("\n");
        if(!text) continue;
        const row=el("article",null,"talk-message");
        const failed=waiting && ["operation_failed","interrupted"].includes(p.kind);
        row.dataset.voice=failed ? "error" : "human";
        const caption=failed ? "Сбой · требуется решение" : waiting ? "Вопрос человеку" :
          p.action==="answer" ? "Ответ человека" : "Решение";
        row.append(el("strong",caption+" · "+time(event)),el("div",text,"talk-text"));
        content.append(row);
      }
    }
    if(!content.childElementCount) content.append(el("p","Для этого выбора пока нет сообщений.","mon-muted"));
    box.replaceChildren(content);
    for(const item of box.querySelectorAll("details")) if(open.has(item.dataset.talkKey)) {
      item.open=true;
      item.ontoggle?.();
    }
    if(visible && open.size) visible.scrollTop=previousTop;
  }
  return {box,render};
}
