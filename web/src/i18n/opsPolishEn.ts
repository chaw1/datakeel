import { harnessEn } from "./harnessEn";

export const opsPolishEn = {
  ...harnessEn,
  wfPolishSteps: "{count} {count, plural, one {step} other {steps}}",
  wfPolishReads: "{count} read-only",
  wfPolishGates: "{count} approval {count, plural, one {gate} other {gates}}",
  wfPolishReadStep: "Read-only tool",
  wfPolishParallel: "Parallel reads",
  wfPolishGate: "Approval gate",
  wfPolishStartOptions: "Start options",
  wfPolishManual: "Manual start",
  wfPolishSuggestion: "Agent suggestion",
  wfPolishDuration: "Step duration",
  wfPolishDistribution: "Run status distribution",
  wfPolishFilter: "Filter run history by status",
  wfPolishAllRuns: "All runs · {count}",
  wfPolishStatusCount: "{status} · {count}",
  wfPolishReadiness: "Release readiness",
  wfPolishReadinessDescription:
    "Review the quality score, report and evidence to check whether the dataset meets the release threshold.",
  tracePolishCallMetrics: "Model call metrics",
  tracePolishReported: "Calculated from reported token usage",
  tracePolishEstimated:
    "Includes {cost} in reserved estimates for {count} {count, plural, one {call} other {calls}}",
  tracePolishLatency: "Model latency",
  tracePolishSamples:
    "{count} measured {count, plural, one {call} other {calls}} · max {max}",
  tracePolishScopeCosts: "Costs across all conversations",
  tracePolishParent: "Parent tool call",
  tracePolishPercentile: "P{percent}",
  tracePolishClassifier: "Intent classification",
  tracePolishExtraction: "Extraction",
  tracePolishTranscription: "Transcription",
  vpSnapshotHash: "Local snapshot JSON · SHA-256",
  vpSnapshotHashHint:
    "Calculated from the complete manifest JSON in this browser, using the field order received.",
  vpIncompleteManifest:
    "The complete manifest is required to calculate this fingerprint.",
  vpHashUnavailable: "This browser could not calculate the fingerprint.",
  vpPartitions: "Partition sizes",
  vpNoBaselineSplit: "This baseline has no saved delivery split.",
  vpReceiptId: "Release ID",
  vpPairCount:
    "{count} cross-partition {count, plural, one {pair} other {pairs}}",
  vpFileHash: "Inspect SHA-256 for {file} in {version}",
  vpComparedPair: "Compared snapshots",
  vpEvidenceEmpty: "No recorded decisions",
} as const;
