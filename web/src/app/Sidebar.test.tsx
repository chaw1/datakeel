import { act, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, it, vi } from "vitest";

import { version } from "../../package.json";
import { I18nContext, translator } from "../i18n/context";

import { Sidebar } from "./Sidebar";
import { Topbar } from "./Topbar";

import type { Page } from "./navigation";

it.each(["en", "zh"] as const)(
  "shows only the package version in the %s sidebar",
  (locale) => {
    const { container } = render(
      <I18nContext.Provider
        value={{ locale, setLocale: () => undefined, t: translator(locale) }}
      >
        <Sidebar page="workbench" datasets={[]} error="" />
      </I18nContext.Provider>,
    );
    expect(screen.getByText(`v${version}`, { exact: true })).toBeVisible();
    expect(container.textContent).not.toMatch(/\bP\d+(?:\.\d+)?\b/);
  },
);

it("toggles the sidebar rail and collapses/expands navigation groups", async () => {
  const user = userEvent.setup();
  const { container } = render(
    <I18nContext.Provider
      value={{ locale: "en", setLocale: () => undefined, t: translator("en") }}
    >
      <Sidebar page="workbench" datasets={[]} error="" />
    </I18nContext.Provider>,
  );

  const railToggle = screen.getByRole("button", { name: "Collapse sidebar" });
  expect(railToggle).toHaveAttribute("aria-expanded", "true");
  await user.click(railToggle);
  expect(container.querySelector(".sidebar")).toHaveAttribute(
    "data-collapsed",
    "true",
  );
  expect(
    screen.getByRole("button", { name: "Expand sidebar" }),
  ).toHaveAttribute("aria-expanded", "false");
  await user.click(screen.getByRole("button", { name: "Expand sidebar" }));
  expect(container.querySelector(".sidebar")).not.toHaveAttribute(
    "data-collapsed",
  );

  const dataGroupToggle = screen.getByRole("button", {
    name: "Data Delivery & QA",
  });
  expect(dataGroupToggle).toHaveAttribute("aria-expanded", "true");
  await user.click(dataGroupToggle);
  expect(dataGroupToggle).toHaveAttribute("aria-expanded", "false");
  expect(
    container.querySelector('[data-nav-group="dataGroup"] .nav-group-items'),
  ).toHaveAttribute("hidden");
  await user.click(dataGroupToggle);
  expect(dataGroupToggle).toHaveAttribute("aria-expanded", "true");
});

it.each(["en", "zh"] as const)(
  "shows three %s lanes and persists the focused/all disclosure",
  async (locale) => {
    const t = translator(locale);
    const content = (
      <I18nContext.Provider value={{ locale, setLocale: vi.fn(), t }}>
        <Sidebar page="workbench" datasets={[]} error="" />
      </I18nContext.Provider>
    );
    const user = userEvent.setup();
    const { container, unmount } = render(content);
    const nav = within(
      screen.getByRole("navigation", { name: t("mainNavigation") }),
    );
    expect(container.querySelectorAll("[data-nav-group]")).toHaveLength(3);
    for (const lane of ["dataLane", "knowledgeLane", "agentsLane"] as const)
      expect(nav.getByRole("button", { name: t(lane) })).toBeVisible();
    expect(nav.getAllByRole("link")).toHaveLength(11);
    expect(
      nav.queryByRole("link", { name: t("memoryNav") }),
    ).not.toBeInTheDocument();
    const toggle = screen.getByRole("button", { name: t("focusedView") });
    expect(toggle).toHaveAttribute("aria-expanded", "false");
    expect(toggle).toHaveAttribute("aria-controls", "primary-navigation");
    await user.click(toggle);
    expect(nav.getAllByRole("link")).toHaveLength(19);
    expect(localStorage.getItem("datakeel.sidebar.view")).toBe("all");
    unmount();
    render(content);
    const all = screen.getByRole("button", { name: t("allModules") });
    expect(all).toHaveAttribute("aria-expanded", "true");
    await user.click(all);
    expect(localStorage.getItem("datakeel.sidebar.view")).toBe("focused");
    expect(
      screen.getByRole("button", { name: t("focusedView") }),
    ).toHaveAttribute("aria-expanded", "false");
  },
);

it.each<Page>([
  "labeling",
  "quality-rules",
  "catalog",
  "data-assets",
  "standards",
  "custom-operators",
  "runs",
  "memory",
])(
  "reveals active advanced module %s without changing the focused preference",
  (page) => {
    localStorage.setItem("datakeel.sidebar.view", "focused");
    const { container } = render(
      <Sidebar
        page={page}
        datasets={[]}
        error=""
        collapsedGroups={["dataGroup", "agentsGroup"]}
      />,
    );
    const active = container.querySelector(`a[href="#/${page}"]`);
    expect(active).toBeVisible();
    expect(active).toHaveAttribute("aria-current", "page");
    expect(
      active?.closest(".nav-group")?.querySelector("button"),
    ).toHaveAttribute("aria-expanded", "true");
    expect(localStorage.getItem("datakeel.sidebar.view")).toBe("focused");
  },
);

it.each(["table", "column", "metric", "term", "action_run"] as const)(
  "reveals the parent of a deep-linked %s object and removes it after navigation",
  (objectKind) => {
    const { container, rerender } = render(
      <Sidebar page="object" objectKind={objectKind} datasets={[]} error="" />,
    );
    const active = container.querySelector('nav a[aria-current="page"]');
    expect(active).toBeVisible();
    expect(
      screen.getByRole("button", { name: "Focused view" }),
    ).toHaveAttribute("aria-expanded", "false");
    expect(container.querySelectorAll(".nav-item")).toHaveLength(12);
    rerender(<Sidebar page="workbench" datasets={[]} error="" />);
    expect(container.querySelectorAll(".nav-item")).toHaveLength(11);
  },
);

it("keeps the view toggle usable in the icon rail and without local storage", async () => {
  const getItem = vi
    .spyOn(Storage.prototype, "getItem")
    .mockImplementation(() => {
      throw new Error("Storage blocked");
    });
  const setItem = vi
    .spyOn(Storage.prototype, "setItem")
    .mockImplementation(() => {
      throw new Error("Storage blocked");
    });
  render(<Sidebar page="workbench" datasets={[]} error="" collapsed />);
  await userEvent.click(screen.getByRole("button", { name: "Focused view" }));
  expect(screen.getByRole("button", { name: "All modules" })).toHaveAttribute(
    "aria-expanded",
    "true",
  );
  expect(screen.getByRole("link", { name: "Memory" })).toBeVisible();
  getItem.mockRestore();
  setItem.mockRestore();
});

it("exposes every focused destination on the automatic rail without losing group preferences", () => {
  const listeners = new Set<() => void>();
  let rail = false;
  vi.stubGlobal("matchMedia", (query: string) => ({
    matches: rail && query.includes("880px"),
    addEventListener: (_: string, listener: () => void) =>
      listeners.add(listener),
    removeEventListener: (_: string, listener: () => void) =>
      listeners.delete(listener),
  }));
  const { container } = render(
    <Sidebar
      page="workbench"
      datasets={[]}
      error=""
      collapsedGroups={["knowledgeGroup"]}
    />,
  );
  const visibleLinks = () =>
    within(screen.getByRole("navigation")).getAllByRole("link");
  expect(visibleLinks()).toHaveLength(8);
  act(() => {
    rail = true;
    listeners.forEach((listener) => {
      listener();
    });
  });
  expect(container.querySelector(".sidebar")).toHaveAttribute(
    "data-collapsed",
    "true",
  );
  expect(visibleLinks()).toHaveLength(11);
  act(() => {
    rail = false;
    listeners.forEach((listener) => {
      listener();
    });
  });
  expect(visibleLinks()).toHaveLength(8);
});

it("moves the signed-in identity into the navigation dialog on small screens", () => {
  const listeners = new Set<() => void>();
  let phone = false;
  vi.stubGlobal("matchMedia", () => ({
    matches: phone,
    addEventListener: (_: string, listener: () => void) =>
      listeners.add(listener),
    removeEventListener: (_: string, listener: () => void) =>
      listeners.delete(listener),
  }));
  const identity = {
    actor: "reviewer",
    zeroUsers: false,
    scopes: ["production:review"],
  };
  const { container } = render(
    <>
      <Sidebar identity={identity} page="approvals" datasets={[]} error="" />
      <Topbar identity={identity} page="approvals" navigate={vi.fn()} />
    </>,
  );
  expect(container.querySelector(".topbar .actor-id")).toHaveTextContent(
    "reviewer",
  );
  act(() => {
    phone = true;
    listeners.forEach((listener) => {
      listener();
    });
  });
  expect(container.querySelector(".topbar .actor-id")).toBeNull();
  expect(container.querySelector(".nav-drawer .actor-id")).toHaveTextContent(
    "reviewer",
  );
  act(() => {
    phone = false;
    listeners.forEach((listener) => {
      listener();
    });
  });
  expect(container.querySelector(".topbar .actor-id")).toHaveTextContent(
    "reviewer",
  );
  expect(container.querySelectorAll(".actor-badge")).toHaveLength(1);
});
