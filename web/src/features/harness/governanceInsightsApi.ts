import { post } from "../../api/client";

import type { components } from "../../api/generated";

export interface TraceTreeSpan {
  id: string;
  correlation_id: string;
  parent_id: string | null;
  links: string[];
  kind: "root" | "agent" | "tool" | "model";
  name: string;
  status: "observed" | "error" | "incomplete" | "ok";
  duration_ms: number;
  events?: {
    name: "datakeel.tool.started" | "datakeel.audit";
    label: string;
    correlation_id: string;
  }[];
  billing?: {
    status: "actual" | "unknown";
    cost_nanos: string;
    accounted_tokens: number;
  };
}
export interface TraceTree {
  spans: TraceTreeSpan[];
}
export function traceTreePath(conversationId: string): string {
  return "/api/harness/trace-tree/" + encodeURIComponent(conversationId);
}

type Trust = "input" | "declaration" | "derived";
type ArgumentRule =
  | {
      kind: "exact";
      path: string[];
      values: (string | number | boolean | string[] | null)[];
    }
  | { kind: "int" | "float"; path: string[]; lower: number; upper: number };
interface TaskCapability {
  tool: string;
  arguments?: ArgumentRule[];
  origins?: Trust[];
  targets?: { id: string; revision: string }[];
}
interface PolicySnapshot {
  schema_version?: "1";
  task_id: string;
  dataset_id: string;
  actor: string;
  capabilities: TaskCapability[];
  expires_at?: string | null;
}
export interface PolicyRequest {
  snapshot: PolicySnapshot;
  call: components["schemas"]["ToolCall"];
  origin: { trust: Trust; sources?: string[]; allowed_sinks: string[] };
  proposal?: PolicySnapshot;
}
export interface PolicyDecision {
  allowed: boolean;
  reason:
    | "allowed"
    | "flow_actor"
    | "flow_dataset"
    | "flow_expired"
    | "flow_tool"
    | "flow_origin"
    | "flow_arguments";
}
export interface CapabilitySummary {
  tools: string[];
  origins: Trust[];
  argument_rules: number;
  targets: number;
}
export interface PolicyPreview {
  decision: PolicyDecision;
  before_decision: PolicyDecision;
  before: CapabilitySummary;
  after: CapabilitySummary;
}
export function previewFlowPolicy(input: PolicyRequest) {
  return post<PolicyPreview>("/api/harness/flow-policy/preview", input);
}

export interface RoutingSample {
  family: string;
  truth: string;
  score: number;
  cheap_prediction: string;
  strong_prediction: string;
  cheap_samples: string[];
  strong_samples: string[];
}
export interface RoutingRequest {
  vocabulary: string[];
  calibration: RoutingSample[];
  evaluation: RoutingSample[];
  alpha: number;
  cheap_cost: number;
  strong_cost: number;
}
export interface RoutingPreview {
  endpoints: number[];
  rates: number[];
  metrics: {
    samples: number;
    abstention_rate: number;
    joint_accepted_error_rate: number;
    brier_score: number | null;
    ece: number | null;
    expected_cost: string;
    always_strong_cost: string;
  };
}
export function previewCalibration(input: RoutingRequest) {
  return post<RoutingPreview>("/api/harness/routing/calibrate-preview", input);
}
