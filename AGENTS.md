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
- Keep the composer in the home route with URL-based inspector and story selection; secondary tools open as overlays to preserve task context.
- Keep client-safe phase rules and demo fixtures in src/lib/workflow.ts and cover dependency and gate rules in src/test/workflow.test.ts.
- Prototype operations use in-memory session state only and must be labeled as demonstrations; never imply local Git, files, or agents are connected.
- Use semantic engineering palette tokens from src/styles.css; compact rectangular surfaces distinguish states without gradients or shadows.
- Keep project/task/epic demo data and progress rules in src/lib/projects.ts; story stage progress is averaged per epic so the board and hierarchy agree.
- Keep the project overview in src/components/project-workspace.tsx as a home-route overlay; project, task, view, kind and task search live in URL state to preserve context.
- Mutate only the selected project's selected task and preserve its epic assignments so switching projects never mixes stories.
