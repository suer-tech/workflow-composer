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
