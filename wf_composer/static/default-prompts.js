import catalog from "./default-prompts.json" with {type:"json"};

export function factoryPrompt(phase, role) {
  const name = role.startsWith("reviewer:") ? role.slice(9) : null;
  const kind = name ? "reviewer" : role;
  return [catalog.phases[phase][kind], name && catalog.reviewers[name], catalog[kind+"Rules"]]
    .filter(Boolean).join("\n\n");
}

// Mirror settings.effective_prompts in the filesystem-free demo.
export function effectivePrompts(rows) {
  const snapshot = Object.create(null);
  for (const phase of Object.keys(catalog.phases)) {
    const records = snapshot[phase] = Object.create(null);
    const saved = rows.filter(row => row.phase === phase);
    const roles = ["executor", "reviewer"];
    if (!saved.some(row => row.role === "reviewer")) {
      roles.push(...Object.keys(catalog.reviewers).map(name => "reviewer:" + name));
    }
    for (const role of roles) records[role] = {version:0, text:factoryPrompt(phase,role)};
    for (const {role,version,text} of saved) records[role] = {version,text};
  }
  return snapshot;
}
