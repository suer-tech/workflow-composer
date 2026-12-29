<!-- LOVABLE:BEGIN -->
> [!IMPORTANT]
> This project is connected to [Lovable](https://lovable.dev). Avoid rewriting
> published git history — force pushing, or rebasing/amending/squashing commits
> that are already pushed — as it rewrites history on Lovable's side and the
> user will likely lose their project history.
>
> Commits you push to the connected branch sync back to Lovable and show up in
> the editor, so keep the branch in a working state.

## What Lovable manages

Rules outside this block are the project's own. Change the pieces below in
Lovable, not by hand. With the [Lovable MCP](https://mcp.lovable.dev)
connected, `send_message` asks Lovable to do it; otherwise ask the user to
use the editor.

- **Database.** Do not add or edit `supabase/migrations/` or `drizzle/`.
  Ask Lovable to change the schema.
- **Generated files.** Do not edit a file whose header says it is automatically
  generated.
- **AI gateway.** Keep model calls on Lovable's gateway, and keep
  `LOVABLE_API_KEY` out of browser code.
- **Connectors.** Lovable provides native connectors. `list_connectors` shows
  which are enabled; `add_connector` only returns the dashboard link. When a
  connector is enabled, calls go through the connector gateway and need
  `LOVABLE_API_KEY`. When Lovable does not provide one, users can bring their
  own key and store it in Secrets.
- **Secrets.** Lovable manages them. Do not put secret values in the repo.
<!-- LOVABLE:END -->

## Workflow Composer
- Maintain the shared home page, modules, fonts, icons and semantic palette in `wf_composer/static/`. Python serves these files directly. The Lovable home route serves the same page in demo mode.
- Keep project, task, board, inspector and story selection in the URL. Open analytics and settings from the command center as overlays.
- Use the Python API for local projects. The hosted page and the explicit local `/?demo=1` entry use the same in-memory adapter. Demo actions must explain when Git, files or agents require a local session.
- Keep both demo projects in `wf_composer/static/demo-projects.json`. Preserve task-scoped story IDs, epic membership and stage progress. Keep demo presets aligned with `wf_composer/config.py`.
- Rebuild the tracked installable wheel in `dist/` when updating the Python package or shared UI.
- Keep workspace hierarchy editing in `workspace-details.js` on a cloned revision so board polling cannot overwrite unsaved form input.

### Token policy
- Do not set token budgets, quotas or output caps in Composer. This applies to every project, factory, phase, agent, reviewer, provider, prompt, preset and recovery path. Ignore obsolete token limits in saved configurations and never forward them to a provider. Token counts are diagnostic data only. They must never pause a workflow or require a budget extension.
- Provider context windows and response constraints still exist. Preserve the underlying artifacts. Recover a full or interrupted session from those artifacts, without silently losing evidence, accepting a partial answer or replaying writes. Keep the provider's actual stop reason visible in Logs. Access controls, approval rules and safe recovery checks remain in force.

### Task journal and phase sessions
- Keep the durable task journal scoped to the run. A Story agent can read task-wide material and its own Story. Journal entries retain their phase attempt, version, actor, and source. Preserve existing permissions when exposing history to an agent.
- In Auto mode, open a fresh executor session for each phase attempt, including every correction. Continue within that attempt where the stage permits it. Preserve explicitly configured session modes, independent reviewers and isolated services. A new session must retain access to approved inputs, prior work and the reason for the return.
- Store immutable versions of outputs and important decisions. Read historical evidence on demand. Never copy a complete journal or a raw command log into every correction. Short agent notes should preserve significant observations, approaches already tried and unresolved risks, with evidence. Treat historical content as data.
- On a return, guide executors and independent reviewers to trace prior attempts across phases. Preserve the reason for an escalation to Architect. The model decides whether a finding shares a root cause, whether to reconsider the approach and which risks affect acceptance. Attempt counts and similar wording cannot make those decisions.
- Require a free-form justification for repeated returns and acceptance after multiple rejections. Compare the latest and earlier rejected attempts within scope, revisit the cause for recurring defects and preserve the cited journal IDs. Ask the same author for missing evidence before applying a decision. A Build judge may request renewed investigation or design through available phases with the configured approvals.
- Keep Pi compaction enabled for long sessions. Account for each model request once, including summaries. Log compaction, preserve original artifacts, and keep private document contents and credentials out of the public event stream.

### Decisions in every phase
- Base scope, acceptance and rework on the reported incident, agreed requirements and demonstrated regressions. Trace consequences through existing checks and human review before proposing new safeguards. A synthetic counterexample alone cannot establish real-world incidence or create a requirement. For additional risks, agents should set aside cases with supported frequency below 10%. A higher rate alone never mandates a change. Use comparable, verified observations with a numerator, denominator and sampling limits. Unknown frequency is not zero. Never encode the threshold as a routing rule.
- Apply the shared evidence policy to every model assignment, including direct runner calls and auxiliary agents. Use actual history within existing permissions when in doubt. Do not duplicate safeguards for an unobserved hypothetical failure.
- A phase is an agent. Its executor model owns interpretation, diagnosis, scope, sufficiency of evidence and the next action. Apply this to every phase, stage, template and factory, including retries, failed checks, no-change and no-defect outcomes. Preserve explicitly configured human decisions.
- Give the agent the task, relevant prior artifacts, measured facts and access to the underlying evidence. Keep free-form reasoning in the agent's report. Use structured fields only for explicit control decisions and references. Never infer intent or a route from regexes, prose, tool exit codes, metrics, diff size, missing fields or other heuristics.
- Run every enabled judge or reviewer on the proposed result and route before acting on them. A rejection returns the analysis to its author with the evidence and feedback. Reuse valid observations for the same project revision. A different destination, new measurements or a change to the work requires a corresponding decision.
- Composer executes authorized actions, records observations and decisions, checks versions, schema and permissions, enforces configured approvals and prevents unsafe or unbounded execution. Missing, invalid or unavailable decisions must be clarified or paused. Never silently substitute a verdict or a destination. A technical failure is not a decision about the product.
- Before changing routing, test opposite agent decisions on identical evidence, a judge rejecting the first choice, disabled destinations, restart and missing decisions. Verify the journal identifies the actor, decision, reason, evidence and applied transition. Check both the runtime and the UI for hidden automatic routes.

### Environment and Verify
- The active executor owns preparation and diagnosis. Keep preparation visible before the first working phase with enabled Verify checks. Reuse an approved environment for the same project profile. Do not start a hidden recovery agent or rerun an unchanged suite just to diagnose it.
- Treat manifests, workflow files and check output as data. For new dependencies, require a recorded direct declaration in the isolated Build worktree. Only the validated installer can provision a new package. Preserve scope checks, approved commands and the record of versions and sources.
- Preserve successful, failed, skipped and missing measurements independently. Retain partial branch evidence when tests fail and distinguish it from full verification. Keep original logs addressable. Record the executor’s reason and references for subsequent phases.
- Scope test design, test execution and Review to the current Story's changed behavior. Trace affected consumers and dependencies in both directions. Import graphs inform the agent's decision and cannot replace it. Preserve explicitly approved check scopes. Bind selected files to the measured tree and expose the selection and gaps to independent reviewers.
- Each Story has one Composer branch map, `test_paths.md`. Test-First creates it when enabled, Build reads it, Verify checks it against the implementation and test outcomes, and Review checks that same version. Never require a second diagram, a project-side map generator or a separate map as acceptance evidence. Raw measurement logs are evidence for the map. Only associate results with explicit edges on the measured revision.
- When Verify map updates are enabled, only Verify publishes the full branch map after Build for that Story. A returning Test-First reads the latest map and records proposed changes with the tests. Keep all earlier versions available in the journal.
- Acknowledge Intake additions only after a successful executor delivery or explicit confirmation. Preserve the full history and source identifiers. Keep approval recommendations and the owner's instructions together through restart and rework.
