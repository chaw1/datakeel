import type { AgentOpsSummary, EvalReport, EvalRunDiff } from "../api/types";

export const ops: AgentOpsSummary = {
  window_calls: 4,
  cache: {
    total_input_tokens: 100,
    cache_read_tokens: 30,
    cache_write_tokens: 20,
    cache_hit_ratio: 0.3,
  },
  guardrails: {
    loop_guard_blocks: 2,
    canary_blocks: 1,
    budget_blocks: 3,
    max_turn_stops: 1,
    approval_pauses: 4,
  },
  tools: [
    {
      name: "read",
      calls: 4,
      succeeded: 3,
      failed: 1,
      failure_rate: 0.25,
      avg_latency_ms: 12,
      p95_latency_ms: 30,
    },
  ],
};
export const evaluation: EvalReport = {
  id: "new/run",
  provider: "fake",
  suite_digest: "new",
  created_at: "2026-01-02T00:00:00Z",
  passed: 1,
  total: 2,
  cases: [],
  total_tokens: 120,
  total_cost_usd: "0.12",
  previous_id: "old",
};
export const baseline: EvalReport = {
  ...evaluation,
  id: "old",
  created_at: "2026-01-01T00:00:00Z",
  previous_id: null,
};
export const evaluationDiff: EvalRunDiff = {
  current_id: evaluation.id,
  previous_id: baseline.id,
  suite_digest_changed: true,
  passed_delta: -1,
  token_delta: 20,
  cost_delta: "0.02",
  regressed: [
    {
      case_id: "regression",
      status: "regressed",
      previous_passed: true,
      current_passed: false,
      previous_failures: [],
      current_failures: ["expected read tool"],
      token_delta: 25,
      cost_delta: "0.025",
    },
  ],
  fixed: [
    {
      case_id: "repaired",
      status: "fixed",
      previous_passed: false,
      current_passed: true,
      previous_failures: ["missing result"],
      current_failures: [],
      token_delta: -5,
      cost_delta: "-0.005",
    },
  ],
  unchanged_failed: [],
  cases: [],
};
