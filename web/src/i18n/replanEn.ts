export const replanEn = {
  rejectedPlanTitle: "Rejection and replanning",
  rejectionNoReason: "No rejection reason was provided.",
  rejectionReason: "Rejection reason",
  replanGuidance: "Additional guidance (optional)",
  replanRejected: "Replan with rejection reason",
  rejectAndReplan: "Reject & Replan",
  copilotQuickPrompts: "Suggestions for this page",
  quickDataset1Label: "Inspect dataset",
  quickDataset1Prompt:
    "Inspect dataset {dataset}: summarize files, versions and quality evidence.",
  quickDataset2Label: "Plan cleanup",
  quickDataset2Prompt:
    "Prepare a cleanup plan for dataset {dataset} based on measured quality issues.",
  quickDataset3Label: "Check lineage",
  quickDataset3Prompt:
    "Explain upstream and downstream lineage for dataset {dataset}.",
  quickQuality1Label: "Explain quality issues",
  quickQuality1Prompt:
    "Inspect current quality issues and explain their evidence and severity.",
  quickQuality2Label: "Plan quality rules",
  quickQuality2Prompt:
    "Prepare validation rules for the current dataset without executing changes.",
  quickQuality3Label: "Prioritize fixes",
  quickQuality3Prompt:
    "Rank quality fixes by affected files and expected benefit.",
  quickEvidence1Label: "Inspect evidence",
  quickEvidence1Prompt:
    "Summarize the available evidence and identify unverified claims.",
  quickEvidence2Label: "Explain duplicates",
  quickEvidence2Prompt:
    "Explain duplicate and leakage findings using their source evidence.",
  quickEvidence3Label: "Plan verification",
  quickEvidence3Prompt:
    "Prepare a verification plan for missing or conflicting evidence.",
  quickKg1Label: "Inspect knowledge graph",
  quickKg1Prompt:
    "Summarize graph entities, relationships and their source evidence.",
  quickKg2Label: "Find graph conflicts",
  quickKg2Prompt:
    "Find unresolved assertions and explain conflicting evidence.",
  quickKg3Label: "Plan extraction",
  quickKg3Prompt: "Prepare a scoped extraction plan with estimated impact.",
  quickStandards1Label: "Inspect standards",
  quickStandards1Prompt:
    "Inspect applicable standards and explain current coverage gaps.",
  quickStandards2Label: "Review mappings",
  quickStandards2Prompt:
    "Review field mappings and identify unsupported suggestions.",
  quickStandards3Label: "Plan standard checks",
  quickStandards3Prompt:
    "Prepare a standards validation plan before changing mappings.",
  quickApprovals1Label: "Review pending approvals",
  quickApprovals1Prompt:
    "Explain pending approval plans, affected objects and irreversible effects.",
  quickApprovals2Label: "Explain rejections",
  quickApprovals2Prompt:
    "Summarize rejected plans and the recorded human reasons.",
  quickApprovals3Label: "Compare safer plans",
  quickApprovals3Prompt:
    "Prepare safer alternatives to the current pending plans.",
  quickRuns1Label: "Inspect runs",
  quickRuns1Prompt:
    "Summarize recent runs and distinguish queued, failed and successful work.",
  quickRuns2Label: "Explain failed runs",
  quickRuns2Prompt: "Explain failed runs using receipts and recorded errors.",
  quickRuns3Label: "Plan recovery",
  quickRuns3Prompt:
    "Prepare a recovery plan without retrying irreversible actions automatically.",
  quickTraces1Label: "Inspect model costs",
  quickTraces1Prompt:
    "Summarize model token usage, cache hits and measured cost.",
  quickTraces2Label: "Explain slow calls",
  quickTraces2Prompt:
    "Identify slow or failed tool and model calls from traces.",
  quickTraces3Label: "Plan cost reduction",
  quickTraces3Prompt:
    "Prepare cost reductions supported by current trace evidence.",
  quickLabeling1Label: "Inspect labeling progress",
  quickLabeling1Prompt: "Inspect current project, packages and task progress.",
  quickLabeling2Label: "Find labeling blockers",
  quickLabeling2Prompt:
    "Identify blocked tasks and explain assignment or review issues.",
  quickLabeling3Label: "Plan labeling work",
  quickLabeling3Prompt:
    "Prepare the next labeling and review steps for the current project.",
  quickAssets1Label: "Inspect data assets",
  quickAssets1Prompt:
    "Summarize available data assets and their publication state.",
  quickAssets2Label: "Explain asset access",
  quickAssets2Prompt:
    "Explain current asset access requirements and application status.",
  quickAssets3Label: "Plan asset publication",
  quickAssets3Prompt: "Prepare asset publication steps with required checks.",
  quickCatalog1Label: "Inspect catalog object",
  quickCatalog1Prompt:
    "Inspect catalog object {object}: explain fields, definitions and ownership.",
  quickCatalog2Label: "Trace catalog sources",
  quickCatalog2Prompt:
    "Trace the current catalog object to its source and dependencies.",
  quickCatalog3Label: "Plan metadata updates",
  quickCatalog3Prompt:
    "Prepare metadata improvements supported by catalog evidence.",
  quickWorkflows1Label: "Inspect workflows",
  quickWorkflows1Prompt:
    "Explain available workflows and their input and approval requirements.",
  quickWorkflows2Label: "Explain workflow runs",
  quickWorkflows2Prompt: "Summarize workflow run progress and blocked steps.",
  quickWorkflows3Label: "Choose a workflow",
  quickWorkflows3Prompt:
    "Suggest a workflow for this context and explain the proposed steps.",
  quickWorkbench1Label: "Inspect workspace",
  quickWorkbench1Prompt:
    "Inspect the current workspace and summarize actionable findings.",
  quickWorkbench2Label: "Find blockers",
  quickWorkbench2Prompt:
    "Identify unfinished work and explain the evidence behind each blocker.",
  quickWorkbench3Label: "Plan next steps",
  quickWorkbench3Prompt:
    "Prepare a concrete next-step plan for the current view.",
};
