import type { components } from "./generated";

export type Dataset = components["schemas"]["DatasetView"];
export type FileItem = components["schemas"]["FileView"];
export type Version = components["schemas"]["VersionView"];
export type Task = components["schemas"]["TaskView"];
export type GraphNode = components["schemas"]["GraphNode"];
export type GraphEdge = components["schemas"]["GraphEdge"];
export type Graph = components["schemas"]["GraphView"];
export type LineageEvent = components["schemas"]["LineageEvent"];
export type Quality = components["schemas"]["QualityView"];
export type Report = components["schemas"]["ReportView"];
export type DatasetData = {
  files: FileItem[];
  versions: Version[];
  tasks: Task[];
  graph: Graph;
  quality: Quality | null;
  report: Report | null;
  errors: string[];
};
export type ActionPlan = components["schemas"]["ActionPlan"];
export type ActionRun = components["schemas"]["ActionRun"];
export type OntologyRegistry = components["schemas"]["OntologyRegistry"];

export type Conversation = components["schemas"]["ConversationView"];
export type AgentEvent = components["schemas"]["AgentEvent"];
export type ConversationCreate =
  components["schemas"]["ConversationCreate-Input"];
export type ConversationDefaults =
  components["schemas"]["ConversationDefaults"];
export type MessageInput = Omit<components["schemas"]["MessageInput"], "mode"> &
  Partial<Pick<components["schemas"]["MessageInput"], "mode">>;
export type ExecutionMode = NonNullable<MessageInput["mode"]>;
export type RejectReplanInput = components["schemas"]["RejectReplanInput"];
export type ResumeInput = components["schemas"]["ResumeInput"];
export type CallTree = components["schemas"]["CallTree"];
export type ModelCallTrace = components["schemas"]["ModelCallTrace"];
export type CostSummary = components["schemas"]["CostSummary"];
export type EvidenceQuery = components["schemas"]["EvidenceQuery"];
export type EvidenceQueryResult = components["schemas"]["EvidenceQueryResult"];
export type EvidenceSample = components["schemas"]["EvidenceSample"];
export type Assertion = components["schemas"]["Assertion"];
export type DecideAssertionsParams =
  components["schemas"]["DecideAssertionsParams"];

export type MemoryEntry = components["schemas"]["MemoryEntry"];
export type MemoryCreate = components["schemas"]["MemoryCreate"];
export type MemoryDeletion = components["schemas"]["MemoryDeletion"];

export type VectorQuery = components["schemas"]["VectorQuery"];
export type VectorQueryResult = components["schemas"]["VectorQueryResult"];

export type AgentOpsSummary = components["schemas"]["AgentOpsSummary"];
export type EvalReport = components["schemas"]["EvalReport"];
export type EvalRunDiff = components["schemas"]["EvalRunDiff"];
