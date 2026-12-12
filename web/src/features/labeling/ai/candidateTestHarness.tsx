import { fireEvent, render, screen } from "@testing-library/react";
import { vi } from "vitest";

import { I18nContext, translator } from "../../../i18n/context";
import { labelingProject } from "../../../test/labelingFixtures";
import { TaskDrawer } from "../TaskDrawer";

import { current } from "./candidateFixtures";

import type { TaskWorkbench } from "../../../api/production";
import type { Locale } from "../../../i18n/context";

const t = translator("en");

export function drawer(data: TaskWorkbench = current, locale: Locale = "en") {
  return (
    <I18nContext.Provider
      value={{ locale, setLocale: vi.fn(), t: translator(locale) }}
    >
      <TaskDrawer project={labelingProject} task={data} />
    </I18nContext.Provider>
  );
}
export function button(name: string) {
  return screen.getByRole("button", { name });
}
export function respond(data: unknown) {
  return new Response(JSON.stringify(data));
}
export function mockApi() {
  const fetch = vi.fn<typeof globalThis.fetch>();
  vi.stubGlobal("fetch", fetch);
  return fetch;
}
export function open() {
  const rendered = render(drawer());
  fireEvent.click(button(t("wbHistory")));
  fireEvent.click(button(t("wbPoolTitle")));
  return rendered;
}
export function edit(label: string, value: string) {
  fireEvent.change(screen.getByLabelText(label), { target: { value } });
}
