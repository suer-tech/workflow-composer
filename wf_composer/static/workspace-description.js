// Split prose at sentence boundaries, never inside code or a file name.
const breaks = /~~~[\s\S]*?~~~|\x60{3}[\s\S]*?\x60{3}|\x60[^\x60\n]+\x60|[.!?;…][»”"]?[ \t]+|\n+/gu;
const files = /^(?:Файлы(?: и материалы)?|Files):\s*(?=\S)/iu;
const headings = /^(?:Зависимост[ьи]|Последовательность|Проверк[аи]|Критерии при[её]мки|Риски|Результат|Условия допуска|Цель|Шаги|Ограничения|Задачи|Dependencies|Acceptance criteria|Tests?):/iu;
const check = /^(?:Проверка |Критерии при[её]мки|Acceptance criteria)/iu;
const decisions = /^R\d{2,}(?=[–—,: -])/u;

function lines(text) {
  const result = [];
  let start = 0;
  function push(end, gap) {
    const value = text.slice(start, end);
    result.push({value, gap});
    start = end + gap.length;
  }
  for (const match of text.matchAll(breaks)) {
    const [part] = match;
    if (part.startsWith("\n")) {
      push(match.index, part);
      continue;
    }
    if (!/^[.!?;…]/u.test(part)) continue;
    const end = match.index + part.length;
    const before = text.slice(start, match.index + 1);
    if (part[0] === "." && (/^\s*\d+\.$/.test(before) ||
        /(?:^|\s)(?:[A-ZА-ЯЁ]|ул|им|напр|рис|см|стр|др|руб|тыс|т\.е|т\.к|т\.д|e\.g|i\.e)\.$/iu.test(before))) continue;
    if (part[0] === ";" && files.test(before.trimStart())) continue;
    if (part[0] === "." && !files.test(before.trimStart()) &&
        !/^(?:[\p{Lu}\d«"“(]|[a-z]+_)/u.test(text.slice(end,end+40))) continue;
    const gap = part.match(/[ \t]+$/)[0];
    push(end - gap.length, gap);
  }
  push(text.length, "");
  return result;
}

function segments(text) {
  return lines(text).flatMap(({value, gap}) => {
    if (!files.test(value.trimStart())) return [{value, gap}];
    const parts = value.split(/(?<=[,;])([ \t]+)/u);
    const entries = [];
    for (let i=0; i<parts.length; i+=2) {
      entries.push({value:parts[i], gap:parts[i+1] ?? gap, file:true, first:i===0});
    }
    return entries;
  });
}

export function readableText(text, spaces = []) {
  const parts = segments(text);
  let output = "";
  for (const [i, part] of parts.entries()) {
    output += part.value;
    if (!part.gap || part.gap.includes("\n")) {
      output += part.gap;
      continue;
    }
    const next = parts[i+1];
    const section = part.file !== next.file || headings.test(next.value) ||
      check.test(next.value) || decisions.test(next.value);
    const separator = section ? "\n\n" : "\n";
    spaces.push({start:output.length, end:output.length + separator.length, gap:part.gap});
    output += separator;
  }
  return output;
}

export function descriptionView(el, text) {
  const box = el("div", undefined, "workspace-prose");
  let list;
  for (const part of segments(text)) {
    const value = part.value.trim();
    if (!value) continue;
    if (part.file) {
      if (part.first) {
        list = el("details", undefined, "workspace-files");
        list.append(el("summary", value.match(files)[0].trim().slice(0,-1)));
        box.append(list);
      }
      list.append(el("div", value.replace(files,"").replace(/[,;]$/,"")));
      continue;
    }
    const p = el("p");
    const label = value.match(headings)?.[0];
    if (label) p.append(el("strong",label));
    else if (check.test(value) || decisions.test(value)) {
      box.append(el("div", check.test(value) ? "Как проверить" : "Открытые решения", "workspace-prose-label"));
    }
    const content = value.slice(label?.length ?? 0);
    const tokens = content.split(/(\x60[^\x60\n]+\x60|\b(?:S\d+[ab]?|E\d+|T\d+|AC-\d+|R\d+|STR-\d+|EPIC-\d+)\b)/gu);
    for (const [i, token] of tokens.entries()) p.append(i%2 ? el("code",token.replaceAll("\x60","")) : token);
    box.append(p);
  }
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
