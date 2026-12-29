// Presentation helpers for plain text and the Markdown subset used in Composer reports.
// Rendering always uses text nodes, including content from models and project files.
export const isDigits = text => !!text && [...text].every(c => c >= "0" && c <= "9");
export const modelLabel = id => id?.startsWith("pi/") ? id.slice(3) : id;

export function words(text) {
  const values = [];
  let word = "";
  for (const c of text) {
    if (c.trim()) word += c;
    else if (word) { values.push(word); word = ""; }
  }
  if (word) values.push(word);
  return values;
}

export function jsonBody(text) {
  let value = text.trim();
  if (value.startsWith("```")) {
    value = value.slice(3);
    if (value.slice(0,4).toLowerCase() === "json") value = value.slice(4);
    if (value.endsWith("```")) value = value.slice(0,-3);
  }
  return value.trim();
}

export function markdownHeading(line) {
  if (!line.startsWith("#")) return;
  let depth = 1;
  while (line[depth] === "#") depth++;
  if (depth > 6 || !line[depth] || line[depth].trim()) return;
  const title = line.slice(depth).trim();
  if (title) return {depth, title};
}

export function orderedNumber(line) {
  let end = 0;
  while (line[end] >= "0" && line[end] <= "9") end++;
  if (end && ".:)".includes(line[end]) && line[end+1] && !line[end+1].trim())
    return Number(line.slice(0,end));
}

export function tableDivider(line) {
  const text = line?.trim();
  return text?.startsWith("|") && text.endsWith("|") && text.includes("-") &&
    [...text].every(c => !c.trim() || "|:-".includes(c));
}

export function tableCells(line) {
  const cells = [];
  const text = line.trim();
  let cell = "";
  for (let i=text.startsWith("|") ? 1 : 0; i<text.length; i++) {
    if (text.startsWith("\\|",i)) {cell += "|"; i++;}
    else if (text[i] === "|") {cells.push(cell.trim()); cell="";}
    else cell += text[i];
  }
  if (cell || !text.endsWith("|")) cells.push(cell.trim());
  return cells;
}

export function inline(parent, line) {
  let start = 0;
  for (let i=0; i<line.length; i++) {
    const marker = line[i] === "`" ? "`" : line.startsWith("**",i) ? "**" : null;
    if (!marker) continue;
    const end = line.indexOf(marker,i+marker.length);
    if (end <= i+marker.length) continue;
    if (start < i) parent.append(line.slice(start,i));
    const token = document.createElement(marker === "`" ? "code" : "strong");
    const content = line.slice(i+marker.length,end);
    if (marker === "**") inline(token,content);
    else token.textContent = content;
    parent.append(token);
    start = end+marker.length;
    i = start-1;
  }
  if (start < line.length) parent.append(line.slice(start));
}
