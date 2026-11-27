import { expect, it } from "vitest";

import { objectKinds } from "../object/navigation";

import { derivePageContext } from "./pageContext";
import { getQuickPrompts } from "./quickPrompts";

import type { Page } from "../../app/navigation";
import type { Route } from "../../app/routing";

const pages: Page[] = [
  "datasets",
  "quality",
  "quality-rules",
  "evidence",
  "kg",
  "standards",
  "approvals",
  "runs",
  "traces",
  "labeling",
  "data-assets",
  "catalog",
  "workflows",
  "workbench",
  "agent",
  "ask",
  "ontology",
  "memory",
  "custom-operators",
  "lineage",
];

it.each(pages)("provides three bilingual context prompts for %s", (page) => {
  const route: Route = { page, params: new URLSearchParams("dataset=ds-42") };
  const summary = derivePageContext(route);
  const en = getQuickPrompts(route, summary, "en");
  const zh = getQuickPrompts(route, summary, "zh");
  expect(en).toHaveLength(3);
  expect(new Set(en.map((item) => item.id)).size).toBe(3);
  en.forEach((item, index) => {
    expect(item.label).not.toBe(zh[index].label);
    expect(item.prompt).not.toBe(zh[index].prompt);
    expect(["auto", "agent", "plan"]).toContain(item.mode);
    expect(item.prompt).not.toMatch(/\{\w+\}/);
  });
});

it.each(objectKinds)(
  "handles object kind %s and interpolates bound identities",
  (kind) => {
    const route: Route = {
      page: "object",
      object: { kind, id: "object-9", datasetId: "ds-42" },
      params: new URLSearchParams(),
    };
    const prompts = getQuickPrompts(route, derivePageContext(route), "en");
    expect(prompts).toHaveLength(3);
    if (kind === "dataset") expect(prompts[0].prompt).toContain("object-9");
    if (["file", "version"].includes(kind))
      expect(prompts[0].prompt).toContain("ds-42");
    if (["table", "column", "metric", "term"].includes(kind))
      expect(prompts[0].prompt).toContain("object-9");
  },
);

it("changes prompt sets across navigation and falls back without a selected dataset", () => {
  const route: Route = { page: "datasets", params: new URLSearchParams() };
  const summary = derivePageContext(route);
  expect(getQuickPrompts(route, summary, "zh")[0].prompt).toContain("当前选择");
  expect(getQuickPrompts(route, summary, "en")[0].id).not.toBe(
    getQuickPrompts({ ...route, page: "traces" }, summary, "en")[0].id,
  );
  expect(
    getQuickPrompts({ ...route, page: "object" }, summary, "en")[0].id,
  ).toBe("quickWorkbench1");
});
