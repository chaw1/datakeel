import { act, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";

import { translator } from "../../../i18n/context";

import { CandidateCrop } from "./CandidateCrop";
import { current, edge, report, source } from "./candidateFixtures";
import {
  button,
  drawer,
  edit,
  mockApi,
  open,
  respond,
} from "./candidateTestHarness";

import type { Locale } from "../../../i18n/context";

afterEach(() => {
  vi.restoreAllMocks();
});

it("distinguishes crop scores on opposite sides of the cutoff", async () => {
  const scores = [0.4999, 0.5, Number.MIN_VALUE, null];
  const candidates = source.pool.candidates.map((candidate, index) => ({
    ...candidate,
    confidence: scores[index] ?? null,
  }));
  mockApi().mockResolvedValueOnce(
    respond({ ...source, pool: { ...source.pool, candidates } }),
  );
  open();
  const title = translator("en")("wbPoolBaseline");
  fireEvent.click(await screen.findByText(title));
  const list = screen.getByRole("list", { name: title });
  expect(list).toHaveTextContent("49.99%");
  expect(list).toHaveTextContent("50%");
  expect(list).toHaveTextContent("5E-322%");
});

function mockPixels() {
  const images: ImageFixture[] = [];
  class ImageFixture {
    src = "";
    naturalWidth = 880;
    naturalHeight = 512;
    onload: (() => void) | null = null;
    onerror: (() => void) | null = null;
    constructor() {
      images.push(this);
    }
  }
  vi.stubGlobal("Image", ImageFixture);
  const drawImage = vi.fn();
  const context = vi.spyOn(HTMLCanvasElement.prototype, "getContext");
  context.mockReturnValue({ drawImage } as unknown as CanvasRenderingContext2D);
  return { images, drawImage, context };
}

const t = translator("en");
const sample = current.sample;

async function compare(locale: Locale = "en") {
  const translate = translator(locale);
  const api = mockApi()
    .mockResolvedValueOnce(respond(source))
    .mockResolvedValueOnce(respond(report));
  const { rerender } = render(drawer(current, locale));
  fireEvent.click(button(translate("wbHistory")));
  fireEvent.click(button(translate("wbPoolTitle")));
  await screen.findByLabelText(translate("wbPoolConfidence"));
  edit(translate("wbPoolConfidence"), "0.8");
  fireEvent.click(screen.getByRole("checkbox"));
  fireEvent.click(button(translate("wbPoolReplay")));
  await screen.findByText(translate("wbPoolPreview"));
  return { api, rerender };
}

it("only draws the selected change, and toggles the overlay without changing pixels or replaying", async () => {
  const { images, drawImage } = mockPixels();
  const { api } = await compare();
  fireEvent.click(screen.getByText(t("wbPoolBaseline")));
  expect(screen.getAllByRole("button", { name: /Inspect crop/ })).toHaveLength(
    2,
  );
  expect(images).toHaveLength(0);
  fireEvent.click(button("Inspect crop · cand-00003"));
  expect(images.map((image) => image.src)).toEqual([sample.content_url]);
  expect(screen.queryByRole("img")).toBeNull();
  act(() => {
    images[0].onload?.();
  });
  expect(screen.getByRole("img")).toHaveAccessibleName(
    "Source crop for Cat · cand-00003 · [480, 200, 511, 240]",
  );
  expect(drawImage).toHaveBeenCalledWith(
    images[0],
    460,
    185,
    70,
    70,
    0,
    0,
    512,
    512,
  );
  const toggle = screen.getByLabelText(t("wbPoolShowBox"));
  expect(toggle).toBeChecked();
  const box = () =>
    screen.getByRole("img").querySelector<HTMLElement>(".wb-pool-box");
  expect(parseFloat(box()?.style.left ?? "")).toBeCloseTo((100 * 20) / 70);
  expect(parseFloat(box()?.style.top ?? "")).toBeCloseTo((100 * 15) / 70);
  expect(parseFloat(box()?.style.width ?? "")).toBeCloseTo((100 * 31) / 70);
  expect(parseFloat(box()?.style.height ?? "")).toBeCloseTo((100 * 40) / 70);
  fireEvent.click(toggle);
  expect(box()).toBeNull();
  expect(screen.getByRole("img")).toBeVisible();
  fireEvent.click(toggle);
  expect(box()).toBeVisible();
  expect(drawImage).toHaveBeenCalledOnce();
  expect(images).toHaveLength(1);
  fireEvent.click(button("Inspect crop · cand-00002"));
  expect(button("Inspect crop · cand-00003")).toHaveAttribute(
    "aria-expanded",
    "false",
  );
  expect(screen.queryByRole("img")).toBeNull();
  act(() => {
    images[1].onload?.();
  });
  expect(screen.getByRole("img")).toHaveAccessibleName(/cand-00002/);
  expect(drawImage).toHaveBeenLastCalledWith(
    images[1],
    375,
    85,
    70,
    70,
    0,
    0,
    512,
    512,
  );
  edit(t("wbPoolConfidence"), "0.75");
  expect(screen.queryByRole("img")).toBeNull();
  expect(api).toHaveBeenCalledTimes(2);
});

it("discards pending crops when closed or when switching workbench tasks", async () => {
  const { images, drawImage } = mockPixels();
  const { rerender } = await compare("zh");
  fireEvent.click(button("核对局部图 · cand-00003"));
  const late = images[0].onload;
  fireEvent.click(button("收起局部图 · cand-00003"));
  expect(images[0].onload).toBeNull();
  fireEvent.click(button("核对局部图 · cand-00002"));
  act(() => {
    late?.();
    images[1].onload?.();
  });
  expect(drawImage).toHaveBeenCalledOnce();
  expect(screen.getByLabelText("显示候选框")).toBeChecked();
  fireEvent.click(button("核对局部图 · cand-00003"));
  const stale = images[2].onload;
  rerender(
    drawer({ ...current, task: { ...current.task, id: "task-2" } }, "zh"),
  );
  act(() => {
    stale?.();
  });
  expect(images[2].onload).toBeNull();
  expect(drawImage).toHaveBeenCalledOnce();
  expect(screen.queryByRole("img")).toBeNull();
});

it("shifts the crop inward at the outer boundary without shifting or truncating the target", () => {
  const { images, drawImage } = mockPixels();
  render(
    <CandidateCrop
      candidate={edge}
      source={source}
      sample={sample}
      name="Cat"
    />,
  );
  act(() => {
    images[0].onload?.();
  });
  expect(drawImage).toHaveBeenCalledWith(
    images[0],
    757,
    51,
    123,
    123,
    0,
    0,
    512,
    512,
  );
  const box = screen
    .getByRole("img")
    .querySelector<HTMLElement>(".wb-pool-box");
  expect(
    parseFloat(box?.style.left ?? "") + parseFloat(box?.style.width ?? ""),
  ).toBeCloseTo(100);
});

it.each([
  { content_url: "/api/production/tasks/other/content" },
  { content_url: sample.content_url + "?thumbnail=true" },
  { content_url: "https://example.invalid/external" },
  { id: "different" },
  { media_type: "video/mp4" },
  { image_width: 512, image_height: 880 },
])(
  "does not load pixels from an unrelated or unverified sample %o",
  (override) => {
    const { images } = mockPixels();
    render(
      <CandidateCrop
        candidate={edge}
        source={source}
        sample={{ ...sample, ...override }}
        name="Cat"
      />,
    );
    expect(images).toHaveLength(0);
    expect(screen.getByRole("alert")).toHaveTextContent(
      t("wbPoolCropUnavailable"),
    );
  },
);

it("rejects an out-of-bounds candidate instead of clipping it", () => {
  const { images } = mockPixels();
  render(
    <CandidateCrop
      candidate={{ ...edge, box: [810, 80, 880.1, 145] }}
      source={source}
      sample={sample}
      name="Cat"
    />,
  );
  expect(images).toHaveLength(0);
  expect(screen.getByRole("alert")).toBeVisible();
});

it.each(["rotated", "missing", "unsupported"])(
  "shows a local error when pixels are %s",
  (reason) => {
    const { images, drawImage, context } = mockPixels();
    render(
      <CandidateCrop
        candidate={edge}
        source={source}
        sample={sample}
        name="Cat"
      />,
    );
    if (reason === "rotated")
      Object.assign(images[0], { naturalWidth: 512, naturalHeight: 880 });
    if (reason === "unsupported") context.mockReturnValue(null);
    act(() => {
      if (reason === "missing") images[0].onerror?.();
      else images[0].onload?.();
    });
    expect(screen.queryByRole("img")).toBeNull();
    expect(screen.getByRole("alert")).toHaveTextContent(
      t("wbPoolCropUnavailable"),
    );
    expect(drawImage).not.toHaveBeenCalled();
  },
);
