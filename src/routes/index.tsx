import { createFileRoute } from "@tanstack/react-router";
import composerPage from "../../wf_composer/static/index.html?raw";

// Keep the browser at / so legacy query strings and composer hash links both work.
export const Route = createFileRoute("/")({
  server: {
    handlers: {
      GET: () =>
        new Response(composerPage.replace("<html ", "<html data-composer-demo "), {
          headers: { "Content-Type": "text/html; charset=utf-8" },
        }),
    },
  },
});
