import { fireEvent, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, it, vi } from "vitest";

import { I18nContext, translator } from "../../i18n/context";
import { evidenceResult, sample } from "../../test/evidenceFixtures";

import { EvidenceExplorer } from "./EvidenceExplorer";
import { EvidenceSlices } from "./EvidenceSlices";
import { evidenceQuery, exampleFilters } from "./query";
import { sliceStorageKey } from "./sliceStore";

import type { EvidenceFilters } from "./query";

const datasetId = sample.dataset_id;
const sliceName = "巡检 🔎 · cafe\u0301";
const filters: EvidenceFilters = {
  concept: "car",
  presence: "absent",
  scene: "rain",
  sceneState: "unknown",
  gap: "present",
  near: "val",
  split: "test",
  qualityMin: 12.5,
  qualityMax: 93,
  sort: "filename",
};
const button = (name: string) => screen.getByRole("button", { name });
const savedList = () => screen.getByRole("combobox", { name: "Saved slice" });
const checkedSample = () =>
  screen.getByRole("checkbox", { name: `Select ${sample.filename}` });
const combo = (name: string) => screen.getByRole("combobox", { name });
const box = (name: string) => screen.getByRole("textbox", { name });

function serveEvidence() {
  const fetch = vi.fn((path: string, init: RequestInit) => {
    expect([path, init.method]).toEqual(["/api/evidence/query", "POST"]);
    return Promise.resolve(
      Response.json({ ...evidenceResult, next_cursor: "next-sample" }),
    );
  });
  vi.stubGlobal("fetch", fetch);
  return fetch;
}

function visit(id: string = datasetId) {
  return render(
    <EvidenceExplorer
      datasetId={id}
      onDataChanged={vi.fn()}
      onOpenReceipt={vi.fn()}
    />,
  );
}

async function saveCurrent(user: ReturnType<typeof userEvent.setup>) {
  await user.click(button("Save current query"));
  await user.type(box("Slice name"), sliceName);
  await user.click(button("Save slice"));
}

it("restores all filter controls and the identical first-page request after remount", async () => {
  const user = userEvent.setup();
  const fetch = serveEvidence();
  const first = visit();
  await user.click(screen.getByText("Evidence filters"));
  const fields = [
    ["Caption concept", filters.concept],
    ["Caption state", filters.presence],
    ["Scene concept", filters.scene],
    ["Scene state", filters.sceneState],
    ["Annotation gap", filters.gap],
    ["Near duplicate in", filters.near],
    ["Sample split", filters.split],
    ["Sort samples", filters.sort],
  ] as const;
  for (const [label, value] of fields) {
    fireEvent.change(combo(label), { target: { value } });
  }
  for (const [label, value] of [
    ["Minimum quality", filters.qualityMin],
    ["Maximum quality", filters.qualityMax],
  ] as const) {
    fireEvent.change(screen.getByLabelText(label), { target: { value } });
  }
  await screen.findByRole("checkbox", { name: `Select ${sample.filename}` });
  const requestBody = fetch.mock.lastCall?.[1].body;
  expect(requestBody).toBe(
    JSON.stringify(evidenceQuery(datasetId, filters, null)),
  );
  await user.click(button("Saved slices"));
  fetch.mockClear();
  await saveCurrent(user);
  expect(savedList()).toHaveFocus();
  expect(fetch).not.toHaveBeenCalled();

  first.unmount();
  visit();
  await user.click(button("Saved slices"));
  await user.selectOptions(savedList(), sliceName);
  await user.click(button("Next page"));
  await screen.findByText("Page 2");
  await user.click(checkedSample());
  expect(button("Create version")).toBeEnabled();
  expect(fetch.mock.lastCall?.[1].body).toContain('"cursor":"next-sample"');
  fetch.mockClear();
  await user.click(button("Load slice"));
  expect(await screen.findByText("Page 1")).toBeVisible();
  expect(fetch).toHaveBeenCalledTimes(1);
  expect(fetch.mock.lastCall?.[1].body).toBe(requestBody);
  expect(checkedSample()).not.toBeChecked();
  expect(
    screen.queryByRole("button", { name: "Create version" }),
  ).not.toBeInTheDocument();
  await user.click(screen.getByText("Evidence filters"));
  for (const [label, value] of fields) expect(combo(label)).toHaveValue(value);
  expect(screen.getByLabelText("Minimum quality")).toHaveValue(
    filters.qualityMin,
  );
  expect(screen.getByLabelText("Maximum quality")).toHaveValue(
    filters.qualityMax,
  );

  await user.click(checkedSample());
  fetch.mockClear();
  await user.click(button("Load slice"));
  expect(fetch).toHaveBeenCalledTimes(1);
  expect(fetch.mock.lastCall?.[1].body).toBe(requestBody);
  expect(checkedSample()).not.toBeChecked();
});

it("exchanges a Unicode recipe locally and rejects it in another dataset", async () => {
  const user = userEvent.setup();
  const fetch = serveEvidence();
  const first = visit();
  await user.click(button("Saved slices"));
  const recipe = {
    schemaVersion: 1,
    datasetId,
    name: sliceName,
    filters: { ...filters, concept: "雨🪶", scene: "cafe\u0301" },
  };
  await user.click(checkedSample());
  fetch.mockClear();
  await user.click(button("Import JSON"));
  await user.paste(JSON.stringify(recipe));
  await user.click(button("Import slice"));
  expect(savedList()).toHaveValue(sliceName);
  expect(savedList()).toHaveFocus();
  expect(checkedSample()).toBeChecked();
  await user.click(button("Rename"));
  const renamed = `${sliceName} ✓`;
  await user.clear(box("Slice name"));
  await user.type(box("Slice name"), renamed);
  await user.click(button("Save name"));
  await user.click(button("Export JSON"));
  const json = screen.getByRole<HTMLTextAreaElement>("textbox", {
    name: "Slice JSON",
  });
  expect(json).toHaveFocus();
  const exported = json.value;
  expect(JSON.parse(exported)).toEqual({ ...recipe, name: renamed });
  await user.click(button("Done"));
  expect(fetch).not.toHaveBeenCalled();
  await user.click(button("Load slice"));
  expect(fetch).toHaveBeenCalledTimes(1);
  expect(fetch.mock.lastCall?.[1].body).toBe(
    JSON.stringify(evidenceQuery(datasetId, recipe.filters, null)),
  );
  await user.click(screen.getByText("Evidence filters"));
  expect(combo("Caption concept")).toHaveValue("雨🪶");
  expect(combo("Scene concept")).toHaveValue("cafe\u0301");

  first.unmount();
  const second = visit("another-dataset");
  await user.click(button("Saved slices"));
  expect(
    screen.queryByRole("option", { name: renamed }),
  ).not.toBeInTheDocument();
  await user.click(checkedSample());
  fetch.mockClear();
  await user.click(button("Import JSON"));
  await user.paste(exported);
  await user.click(button("Import slice"));
  expect(await screen.findByRole("alert")).toHaveTextContent(/dataset/i);
  expect(checkedSample()).toBeChecked();
  expect(fetch).not.toHaveBeenCalled();

  second.unmount();
  visit();
  await user.click(button("Saved slices"));
  await user.selectOptions(savedList(), renamed);
  fetch.mockClear();
  await user.click(button("Delete"));
  await user.click(button("Delete slice"));
  expect(
    screen.queryByRole("option", { name: renamed }),
  ).not.toBeInTheDocument();
  expect(fetch).not.toHaveBeenCalled();
});

it.each(["quota", "denied", "corrupt"] as const)(
  "keeps the current page and selection when slice storage is %s",
  async (failure) => {
    const user = userEvent.setup();
    const fetch = serveEvidence();
    visit();
    await user.click(button("Find pedestrian annotation gaps"));
    await user.click(button("Next page"));
    await screen.findByText("Page 2");
    await user.click(checkedSample());
    expect(fetch.mock.lastCall?.[1].body).toBe(
      JSON.stringify(evidenceQuery(datasetId, exampleFilters, "next-sample")),
    );
    await user.click(button("Saved slices"));
    fetch.mockClear();
    if (failure === "corrupt") {
      localStorage.setItem(sliceStorageKey(datasetId), "{broken");
    } else if (failure === "denied") {
      vi.spyOn(Storage.prototype, "getItem").mockImplementation(() => {
        throw new DOMException("Blocked", "SecurityError");
      });
    } else {
      vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
        throw new DOMException("Full", "QuotaExceededError");
      });
    }

    try {
      await saveCurrent(user);
      const recoveryHints = {
        quota: /free space/i,
        denied: /allow site storage/i,
        corrupt: /clear the damaged slices/i,
      };
      expect(
        await screen.findByRole("alert", { name: "Saved slice error" }),
      ).toHaveTextContent(recoveryHints[failure]);
      expect(checkedSample()).toBeChecked();
      expect(button("Create version")).toBeEnabled();
      expect(screen.getByText("Page 2")).toBeVisible();
      expect(fetch).not.toHaveBeenCalled();
      if (failure === "corrupt") {
        await user.click(button("Cancel"));
        await user.click(button("Clear damaged slices"));
        expect(localStorage.getItem(sliceStorageKey(datasetId))).toBe(
          "{broken",
        );
        await user.click(button("Clear damaged slices"));
        expect(localStorage.getItem(sliceStorageKey(datasetId))).toBeNull();
        expect(checkedSample()).toBeChecked();
        expect(screen.getByText("Page 2")).toBeVisible();
        expect(fetch).not.toHaveBeenCalled();
      }
    } finally {
      vi.restoreAllMocks();
    }
  },
);

it("names controls and errors in Chinese and returns keyboard focus after cancellation", async () => {
  const user = userEvent.setup();
  const load = vi.fn();
  render(
    <I18nContext.Provider
      value={{ locale: "zh", setLocale: vi.fn(), t: translator("zh") }}
    >
      <EvidenceSlices datasetId={datasetId} filters={filters} onLoad={load} />
    </I18nContext.Provider>,
  );
  await user.tab();
  expect(button("已保存的切片")).toHaveFocus();
  await user.keyboard("{Enter}");
  expect(screen.getByText(/保存的查询读取当前实时数据/)).toBeVisible();
  await user.tab();
  expect(button("保存当前查询")).toHaveFocus();
  await user.keyboard("{Enter}");
  expect(box("切片名称")).toHaveFocus();
  await user.keyboard("{Enter}");
  const alert = await screen.findByRole("alert", { name: "切片操作失败" });
  expect(alert).toHaveTextContent("非空白名称");
  expect(box("切片名称")).toHaveAccessibleDescription(/非空白名称/);
  await user.keyboard("{Escape}");
  expect(button("保存当前查询")).toHaveFocus();
  expect(load).not.toHaveBeenCalled();
});
