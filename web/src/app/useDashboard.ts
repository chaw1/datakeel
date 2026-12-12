import { useCallback, useEffect, useRef, useState } from "react";

import { get } from "../api/client";

import type { components } from "../api/generated";
import type { ActionPlan, ActionRun, Task } from "../api/types";

export type DatasetSummary = components["schemas"]["DatasetQualityView"];
export interface DashboardSnapshot {
  datasets: DatasetSummary[];
  approvals: ActionPlan[];
  tasks: Task[];
  actions: ActionRun[];
}
const empty: DashboardSnapshot = {
  datasets: [],
  approvals: [],
  tasks: [],
  actions: [],
};
export function useDashboard() {
  const [value, setValue] = useState(empty);
  const [pendingCount, setPendingCount] = useState(0);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);
  const refresh = useRef<(() => void) | null>(null);
  const reload = useCallback(() => {
    refresh.current?.();
  }, []);
  useEffect(() => {
    let active = true;
    let inFlight = false;
    let serial = 0;
    async function load(force = false) {
      if (inFlight && !force) return;
      inFlight = true;
      const request = ++serial;
      const current = () => active && request === serial;
      try {
        const [approvals, datasets, tasks, actions] = await Promise.all([
          get<ActionPlan[]>("/api/approvals").then((plans) => {
            // Update the sidebar independently while keeping the dashboard atomic.
            if (current()) setPendingCount(plans.length);
            return plans;
          }),
          get<DatasetSummary[]>("/api/datasets?include=quality"),
          get<Task[]>("/api/tasks"),
          get<ActionRun[]>("/api/actions/runs"),
        ]);
        if (current()) {
          setValue({ datasets, approvals, tasks, actions });
          setError("");
        }
      } catch (reason) {
        if (current())
          setError(reason instanceof Error ? reason.message : String(reason));
      } finally {
        if (current()) {
          inFlight = false;
          setLoading(false);
        }
      }
    }
    // Start the approval request before the dependent views refresh their data.
    refresh.current = () => {
      void load(true);
    };
    void load();
    const timer = window.setInterval(() => void load(), 10_000);
    return () => {
      active = false;
      refresh.current = null;
      window.clearInterval(timer);
    };
  }, []);
  return { value, pendingCount, error, loading, reload };
}
