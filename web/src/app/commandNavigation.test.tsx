import { fireEvent, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, it, vi } from "vitest";

import { CommandPalette } from "../components/CommandPalette";
import { I18nContext, translator } from "../i18n/context";

import { navGroups } from "./navigation";

it("makes every module reachable by keyboard from the palette in Focused view, even offline", async () => {
  vi.stubGlobal(
    "fetch",
    vi.fn(() => Promise.reject(new Error("offline"))),
  );
  localStorage.setItem("datakeel.sidebar.view", "focused");
  const navigate = vi.fn();
  const user = userEvent.setup();
  render(<CommandPalette onNavigate={navigate} />);
  fireEvent.keyDown(window, { key: "k", metaKey: true });
  await screen.findByRole("alert");
  const summary = screen.getByText("Go to a module");
  await user.click(summary);
  const modules = within(
    screen.getByRole("navigation", { name: "Go to a module" }),
  );
  expect(
    modules.getAllByRole("link").map((link) => link.getAttribute("href")),
  ).toEqual(
    navGroups.flatMap((group) => group.items.map((item) => `#/${item.id}`)),
  );
  await user.tab();
  expect(modules.getAllByRole("link")[0]).toHaveFocus();
  await user.keyboard("{Enter}");
  expect(navigate).toHaveBeenCalledWith("#/workbench");
  expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
});

it.each(["en", "zh"] as const)(
  "finds a hidden advanced module in %s and opens it with Enter",
  async (locale) => {
    vi.stubGlobal(
      "fetch",
      vi.fn(() => Promise.resolve(new Response("[]"))),
    );
    const t = translator(locale);
    const navigate = vi.fn();
    render(
      <I18nContext.Provider value={{ locale, setLocale: vi.fn(), t }}>
        <CommandPalette onNavigate={navigate} />
      </I18nContext.Provider>,
    );
    fireEvent.keyDown(window, { key: "k", ctrlKey: true });
    const input = screen.getByRole("combobox");
    fireEvent.change(input, { target: { value: t("memoryNav") } });
    expect(
      await screen.findByRole("link", { name: new RegExp(t("memoryNav")) }),
    ).toHaveAttribute("href", "#/memory");
    fireEvent.keyDown(input, { key: "Enter" });
    expect(navigate).toHaveBeenCalledWith("#/memory");
  },
);

it("blocks module navigation during IME composition and retains keyboard focus inside the dialog", async () => {
  vi.stubGlobal(
    "fetch",
    vi.fn(() => Promise.resolve(new Response("[]"))),
  );
  const navigate = vi.fn();
  const user = userEvent.setup();
  render(<CommandPalette onNavigate={navigate} />);
  fireEvent.keyDown(window, { key: "k", metaKey: true });
  const input = screen.getByRole("combobox");
  fireEvent.change(input, { target: { value: "memory" } });
  const link = await screen.findByRole("link", { name: /Memory/ });
  fireEvent.compositionStart(input);
  await user.click(link);
  expect(navigate).not.toHaveBeenCalled();
  expect(screen.getByRole("dialog")).toBeVisible();
  fireEvent.compositionEnd(input);
  link.focus();
  await user.tab();
  expect(
    within(screen.getByRole("dialog")).getByRole("button", {
      name: "Close search",
    }),
  ).toHaveFocus();
  await user.tab({ shift: true });
  expect(link).toHaveFocus();
  await user.keyboard("{Enter}");
  expect(navigate).toHaveBeenCalledWith("#/memory");
});
