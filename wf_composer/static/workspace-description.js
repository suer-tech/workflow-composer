import {isDigits} from "./text-format.js";

const sentences = new Intl.Segmenter("ru",{granularity:"sentence"});
const fileHeadings = new Set(["файлы","файлы и материалы","files"]);
const abbreviations = new Set(["ул.","им.","напр.","рис.","см.","стр.","др.","руб.","тыс.","т.е.","т.к.","т.д.","e.g.","i.e."]);
const references = ["S","E","T","AC-","R","STR-","EPIC-"];

// Protect code before segmentation. Keep UTF-16 offsets aligned so saving an edited
// paragraph can restore every original separator, including tabs and blank lines.
function maskCode(text) {
  let result="", last=0;
  for(let i=0;i<text.length;i++) {
    const fence = text.startsWith("~~~",i) ? "~~~" : text.startsWith("```",i) ? "```" :
      text[i]==="`" ? "`" : null;
    if(!fence) continue;
    const end=text.indexOf(fence,i+fence.length);
    if(end<0 || (fence.length===1 && text.slice(i,end).includes("\n"))) continue;
    const next=end+fence.length;
    result+=text.slice(last,i)+"x".repeat(next-i);
    last=next;
    i=next-1;
  }
  return result+text.slice(last);
}

function labelOf(text) {
  const pos=text.indexOf(":");
  if(pos<=0 || pos>36 || !text[0].trim()) return "";
  const label=text.slice(0,pos);
  return label.includes("/") || label.includes("\\") || label.includes("\n") ||
    text.startsWith("//",pos+1) ? "" : label;
}
function isFiles(text) {
  return fileHeadings.has(labelOf(text.trimStart()).toLowerCase());
}

export function sentenceParts(text) {
  const source=maskCode(text);
  const result=[];
  let start=0;
  function push(end, next) {
    result.push({value:text.slice(start,end),gap:text.slice(end,next)});
    start=next;
  }
  for(const {segment,index} of sentences.segment(source)) {
    const end=index+segment.length;
    // Keep semicolon-separated prose readable. File lists have their own separators.
    if(segment.includes(";") && !isFiles(segment)) {
      for(let pos=0;pos<segment.length;pos++) {
        if(segment[pos]!==";") continue;
        const split=index+pos+1;
        let next=split;
        while(source[next]===" " || source[next]==="\t") next++;
        if(next>split && next<end) push(split,next);
      }
    }
    const clean=segment.trimEnd();
    const at=Math.max(start,index+clean.length);
    const gap=source.slice(at,end);
    if (gap.includes("\n") || gap.includes("\r")) {
      push(at,end);
      continue;
    }
    if(!gap || end===text.length) continue;
    if(clean.endsWith(".") && !isFiles(segment)) {
      const token=clean.slice(Math.max(clean.lastIndexOf(" "),clean.lastIndexOf("\t"))+1);
      const initial=token.length===2 && token[0].toLowerCase()!==token[0].toUpperCase();
      if(initial || abbreviations.has(token.toLowerCase()) || isDigits(clean.trimStart().slice(0,-1))) continue;
    }
    push(at,end);
  }
  push(text.length,text.length);
  return result;
}

function segments(text) {
  return sentenceParts(text).flatMap(({value, gap}) => {
    if (!isFiles(value)) return [{value, gap}];
    const entries=[];
    let start=0;
    for(let i=0;i<value.length;i++) {
      if(value[i]!=="," && value[i]!==";") continue;
      const end=i+1;
      while(value[i+1]===" " || value[i+1]==="\t") i++;
      if(i+1===end) continue;
      entries.push({value:value.slice(start,end),gap:value.slice(end,i+1),file:true,first:!start});
      start=i+1;
    }
    entries.push({value:value.slice(start),gap,file:true,first:!start});
    return entries;
  });
}

// These labels only style existing paragraphs. The workflow never reads them.
function caption(value) {
  const first=value.split(" ",1)[0].toLowerCase();
  if(first==="проверка" || first==="критерии" || first==="acceptance") return "Как проверить";
  if(value.length>2 && value.startsWith("R") && isDigits(value.slice(1,3))) return "Открытые решения";
}

export function readableText(text, spaces = []) {
  const parts = segments(text);
  let output = "";
  for (const [i, part] of parts.entries()) {
    output += part.value;
    if (!part.gap || part.gap.includes("\n") || part.gap.includes("\r")) {
      output += part.gap;
      continue;
    }
    const next = parts[i+1];
    const section = part.file !== next.file || labelOf(next.value) || caption(next.value);
    const separator = section ? "\n\n" : "\n";
    spaces.push({start:output.length, end:output.length + separator.length, gap:part.gap});
    output += separator;
  }
  return output;
}

const word = c => !!c && (c==="_" || c.toUpperCase()!==c.toLowerCase() || c>="0" && c<="9");
function appendReferences(el,p,text) {
  let start=0;
  for(let i=0;i<text.length;i++) {
    let end;
    if(text[i]==="`") {
      const close=text.indexOf("`",i+1);
      if(close<=i+1 || text.slice(i,close).includes("\n")) continue;
      end=close+1;
    } else {
      if(word(text[i-1])) continue;
      const prefix=references.find(id=>text.startsWith(id,i) && isDigits(text[i+id.length]));
      if(!prefix) continue;
      end=i+prefix.length;
      while(isDigits(text[end])) end++;
      if(prefix==="S" && (text[end]==="a" || text[end]==="b")) end++;
      if(word(text[end])) continue;
    }
    p.append(text.slice(start,i),el("code",text[i]==="`" ? text.slice(i+1,end-1) : text.slice(i,end)));
    start=end;
    i=end-1;
  }
  if(start<text.length) p.append(text.slice(start));
}

export function appendDescription(el,box,text,proposal=false) {
  let list;
  for (const part of segments(text)) {
    const value = part.value.trim();
    if (!value) continue;
    const label=labelOf(value);
    if (part.file) {
      if (part.first) {
        list = el("details", undefined, proposal ? "proposal-files" : "workspace-files");
        list.append(el("summary", proposal ? "Файлы и материалы" : label));
        box.append(list);
      }
      const path=part.first ? value.slice(label.length+1).trimStart() : value;
      if(path) list.append(el("div",path.endsWith(",") || path.endsWith(";") ? path.slice(0,-1) : path));
      continue;
    }
    const p = el("p");
    const title=caption(value);
    if(title) box.append(proposal ? el("small",title.toUpperCase(),"proposal-label") :
      el("div",title,"workspace-prose-label"));
    if(label && !title) p.append(el("strong",label+":"));
    appendReferences(el,p,label && !title ? value.slice(label.length+1) : value);
    box.append(p);
  }
}

export function descriptionView(el, text) {
  const box = el("div", undefined, "workspace-prose");
  appendDescription(el,box,text);
  return box;
}

// Breaks inserted for reading are virtual. Preserve original separators as
// the user types, including when a title is the only field being changed.
export function descriptionEditor(input, toggle) {
  let initial, previous, spaces, initialSpaces;
  function read() {
    const value = input.value;
    let start = 0, text = "";
    for (const part of spaces) {
      text += value.slice(start,part.start) + part.gap;
      start = part.end;
    }
    return text + value.slice(start);
  }
  function display(text, formatted) {
    initialSpaces = [];
    initial = formatted ? readableText(text, initialSpaces) : text;
    spaces = initialSpaces;
    input.value = previous = initial;
    toggle.textContent = formatted ? "Исходный вид" : "По абзацам";
    toggle.onclick = () => display(read(), !formatted);
  }
  display(input.value, true);
  input.addEventListener("input", () => {
    const value = input.value;
    if (!spaces.length && value !== initial) {
      previous = value;
      return;
    }
    let left = 0, right = 0;
    while (left < previous.length && previous[left] === value[left]) left++;
    while (right < Math.min(previous.length,value.length)-left &&
           previous.at(-1-right) === value.at(-1-right)) right++;
    const next = [], shift = value.length-previous.length;
    for (const {start,end,gap} of spaces) {
      if (end <= left) next.push({start,end,gap});
      else if (start >= previous.length-right) next.push({start:start+shift,end:end+shift,gap});
    }
    spaces = value === initial ? initialSpaces : next;
    previous = value;
  });
  return read;
}
