import {
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, expect, it, vi } from "vitest";

import * as production from "../api/production";
import * as actions from "../features/labeling/actions";
import { I18nContext, translator } from "../i18n/context";
import { actionRun } from "../test/actionFixtures";
import { labelingIndex, labelingProject } from "../test/labelingFixtures";

import { LabelingPage } from "./LabelingPage";

vi.mock("../api/production", () => ({
  getWorkbench: vi.fn(),
  getProjectWorkbench: vi.fn(),
  getTaskWorkbench: vi.fn(),
}));
vi.mock("../features/labeling/editors/AnnotationEditor", () => ({
  AnnotationEditor: () => null,
}));
beforeEach(() => {
  sessionStorage.clear();
  vi.mocked(production.getWorkbench).mockResolvedValue(labelingIndex);
  vi.mocked(production.getProjectWorkbench).mockResolvedValue(labelingProject);
});
it("shows personal data counts from P29 projections without assignment or review controls", async () => {
  render(<LabelingPage params={new URLSearchParams()} />);
  await screen.findByRole("heading", { name: "My data" });
  expect(screen.getByText("Project progress · 0/2")).toBeVisible();
  expect(
    screen.getByRole("button", { name: "Open task harbor-001.png" }),
  ).toBeVisible();
  expect(screen.queryByRole("button", { name: "Claim next task" })).toBeNull();
  expect(screen.queryByRole("button", { name: "Review queue" })).toBeNull();
});
it("uses effective project scopes for reviewer navigation and hides finalize/manage controls", async () => {
  const project = {
    ...labelingProject,
    project: { ...labelingProject.project, workflow_tier: "group" as const },
    effective_scopes: {
      actor: "reviewer",
      zero_users: false,
      scopes: ["production:review", "production:claim"],
    },
  };
  vi.mocked(production.getWorkbench).mockResolvedValue({
    ...labelingIndex,
    actor: "reviewer",
    zero_users: false,
    projects: [project.project],
    effective_scopes: project.effective_scopes,
  });
  vi.mocked(production.getProjectWorkbench).mockResolvedValue(project);
  render(<LabelingPage params={new URLSearchParams()} />);
  const review = await screen.findByRole("button", { name: "Review queue" });
  fireEvent.click(review);
  expect(
    await screen.findByRole("button", { name: "Claim next review" }),
  ).toBeVisible();
  expect(screen.queryByRole("button", { name: "My tasks" })).toBeNull();
  expect(
    screen.queryByRole("button", { name: "Review finalization plan" }),
  ).toBeNull();
  expect(screen.queryByText("Template configuration")).toBeNull();
  await waitFor(() => {
    expect(production.getProjectWorkbench).toHaveBeenLastCalledWith(
      "project",
      expect.objectContaining({ view: "review" }),
    );
  });
});
it("renders the Chinese personal page", async () => {
  render(
    <I18nContext.Provider
      value={{ locale: "zh", setLocale: () => undefined, t: translator("zh") }}
    >
      <LabelingPage params={new URLSearchParams()} />
    </I18nContext.Provider>,
  );
  expect(
    await screen.findByRole("heading", { name: "我的数据" }),
  ).toBeVisible();
  expect(screen.getByLabelText("生产项目")).toBeVisible();
});
it("renders empty and failed reads without inventing project statistics", async () => {
  vi.mocked(production.getWorkbench).mockResolvedValue({
    ...labelingIndex,
    projects: [],
  });
  render(<LabelingPage params={new URLSearchParams()} />);
  expect(await screen.findByText(/No production projects yet/)).toBeVisible();
});
it("shows the personal project's locked template version beside an upgrade", async () => {
  const template = labelingProject.template;
  if (!template) throw new Error("fixture template");
  vi.mocked(production.getProjectWorkbench).mockResolvedValue({
    ...labelingProject,
    latest_template: { ...template, revision: template.revision + 1 },
  });
  render(<LabelingPage params={new URLSearchParams()} />);
  expect(
    await screen.findByText(
      `Current template v${String(template.revision)}, latest v${String(template.revision + 1)}`,
    ),
  ).toBeVisible();
  expect(screen.getByRole("button", { name: "Prepare upgrade" })).toBeVisible();
});

it("opens the one-sentence entry with the project the page shows", async () => {
  render(<LabelingPage params={new URLSearchParams()} />);
  const entry = await screen.findByRole("link", {
    name: "Do it in one sentence Beta",
  });
  expect(within(entry).getByText("Beta")).toHaveAttribute(
    "title",
    expect.stringContaining("confirm"),
  );
  const query = new URLSearchParams(
    entry.getAttribute("href")?.split("?")[1] ?? "",
  );
  expect(query.get("project")).toBe(labelingProject.project.id);
  expect(query.get("dataset")).toBe(labelingProject.project.dataset_id);
  expect(query.get("version")).toBe(labelingProject.project.version_id);
});

it("offers a copyable example when empty and refreshes to the new project", async () => {
  const user = userEvent.setup();
  vi.mocked(production.getWorkbench).mockResolvedValueOnce({
    ...labelingIndex,
    projects: [],
  });
  render(<LabelingPage params={new URLSearchParams()} />);
  await user.click(await screen.findByRole("button", { name: "Copy command" }));
  expect(await navigator.clipboard.readText()).toBe("datakeel production demo");
  expect(screen.getByText(/three street photos/)).toBeVisible();
  expect(screen.getByRole("status")).toHaveTextContent("Command copied");
  await user.click(screen.getByRole("button", { name: "Refresh projects" }));
  expect(await screen.findByRole("heading", { name: "My data" })).toBeVisible();
});

it("prefers an in-progress personal task to a pending task in the current view", async () => {
  vi.mocked(production.getProjectWorkbench).mockResolvedValue({
    ...labelingProject,
    tasks: labelingProject.tasks.map((task, i) =>
      i ? { ...task, state: "in_progress" as const } : task,
    ),
  });
  vi.mocked(production.getTaskWorkbench).mockRejectedValue(
    new Error("Test task unavailable"),
  );
  render(<LabelingPage params={new URLSearchParams()} />);
  fireEvent.click(
    await screen.findByRole("button", { name: "Continue annotating" }),
  );
  expect(await screen.findByRole("alert")).toHaveTextContent(
    "Test task unavailable",
  );
  expect(vi.mocked(production.getTaskWorkbench).mock.calls.at(-1)?.[0]).toBe(
    "task-2",
  );
});

it.each(["search", "package", "page"])(
  "keeps the previous queue inert until the new %s results arrive",
  async (change) => {
    const read = vi.mocked(production.getTaskWorkbench).mockReset();
    read.mockRejectedValue(new Error("Test task unavailable"));
    const next = {
      ...labelingProject,
      tasks: labelingProject.tasks.slice(1),
    };
    let finish: ((value: typeof next) => void) | undefined;
    const update = new Promise<typeof next>((resolve) => {
      finish = resolve;
    });
    const load = vi.mocked(production.getProjectWorkbench).mockReset();
    load.mockResolvedValueOnce({ ...labelingProject, next_cursor: "next" });
    load.mockReturnValueOnce(update);
    render(<LabelingPage params={new URLSearchParams()} />);
    const start = await screen.findByRole("button", {
      name: "Start annotating",
    });
    const old = screen.getByRole("button", {
      name: "Open task harbor-001.png",
    });
    const page = screen.getByRole("button", { name: "Next task page" });
    expect(start).toBeEnabled();
    if (change === "search") {
      fireEvent.change(screen.getByRole("searchbox"), {
        target: { value: "harbor-002" },
      });
      expect(load).toHaveBeenCalledTimes(1);
      expect(start).toBeDisabled();
      expect(old).toBeDisabled();
      fireEvent.click(start);
    } else if (change === "package") {
      fireEvent.change(screen.getByLabelText("Task package"), {
        target: { value: "package" },
      });
    } else fireEvent.click(page);
    await waitFor(() => {
      expect(load).toHaveBeenCalledTimes(2);
    });
    expect(start).toBeDisabled();
    expect(old).toBeDisabled();
    expect(page).toBeDisabled();
    fireEvent.click(start);
    fireEvent.click(old);
    expect(read).not.toHaveBeenCalled();
    finish?.(next);
    await waitFor(() => {
      expect(start).toBeEnabled();
    });
    expect(old).not.toBeInTheDocument();
    fireEvent.click(start);
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Test task unavailable",
    );
    expect(read.mock.calls[0]?.[0]).toBe("task-2");
  },
);

it("offers retry without re-enabling an unrelated task after a failed queue load", async () => {
  const load = vi.mocked(production.getProjectWorkbench).mockReset();
  load
    .mockResolvedValueOnce({ ...labelingProject, next_cursor: "next" })
    .mockRejectedValueOnce(new Error("Page failed"))
    .mockResolvedValueOnce({ ...labelingProject, tasks: [] });
  render(<LabelingPage params={new URLSearchParams()} />);
  fireEvent.click(
    await screen.findByRole("button", { name: "Next task page" }),
  );
  expect(await screen.findByRole("alert")).toHaveTextContent("Page failed");
  expect(
    screen.getByRole("button", { name: "Start annotating" }),
  ).toBeDisabled();
  fireEvent.click(screen.getByRole("button", { name: "Retry" }));
  expect(await screen.findByText("No tasks in this view.")).toBeVisible();
  expect(load).toHaveBeenLastCalledWith(
    "project",
    expect.objectContaining({ cursor: "next" }),
  );
});

it("does not open a delayed claim after switching task packages", async () => {
  const read = vi.mocked(production.getTaskWorkbench).mockReset();
  const project = {
    ...labelingProject,
    project: { ...labelingProject.project, workflow_tier: "group" as const },
  };
  vi.mocked(production.getProjectWorkbench).mockResolvedValue(project);
  let finish: ((value: typeof actionRun) => void) | undefined;
  const run = new Promise<typeof actionRun>((resolve) => {
    finish = resolve;
  });
  const claim = vi.spyOn(actions, "mutateProduction").mockReturnValue(run);
  const details = vi
    .spyOn(actions, "actionDetails")
    .mockReturnValue({ id: "task-1" });
  try {
    render(<LabelingPage params={new URLSearchParams()} />);
    const button = await screen.findByRole("button", {
      name: "Claim next task",
    });
    await waitFor(() => {
      expect(button).toBeEnabled();
    });
    fireEvent.click(button);
    expect(claim).toHaveBeenCalledTimes(1);
    fireEvent.change(screen.getByLabelText("Task package"), {
      target: { value: "package" },
    });
    await waitFor(() => {
      expect(screen.getByLabelText("Task package")).toHaveValue("package");
    });
    finish?.(actionRun);
    await waitFor(() => {
      expect(button).toBeEnabled();
    });
    expect(read).not.toHaveBeenCalled();
    expect(details).not.toHaveBeenCalled();
  } finally {
    claim.mockRestore();
    details.mockRestore();
  }
});
