import { describe, expect, it } from "vitest";
import { Route } from "../routes/index";
import localPage from "../../wf_composer/static/index.html?raw";

describe("Workflow Composer at /", () => {
  it("serves the shared Python interface with the browser demo selected", async () => {
    const handlers = Route.options.server?.handlers as { GET(): Response };
    const response = handlers.GET();
    expect(response.headers.get("Content-Type")).toContain("text/html");
    const page = new DOMParser().parseFromString(await response.text(), "text/html");
    expect(page.documentElement.hasAttribute("data-composer-demo")).toBe(true);
    page.documentElement.removeAttribute("data-composer-demo");
    const local = new DOMParser().parseFromString(localPage, "text/html");
    expect(page.documentElement.outerHTML).toBe(local.documentElement.outerHTML);
    expect(page.querySelector('script[type="module"]')?.getAttribute("src")).toBe("/static/app.js");
  });
});
