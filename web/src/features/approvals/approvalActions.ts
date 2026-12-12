import { actionDeclarations } from "../../api/actionDeclarations";

import type { ActionPlan } from "../../api/types";
import type { Locale, Translate } from "../../i18n/context";
import type { MessageKey } from "../../i18n/en";

export const approvalActions = {
  ...Object.fromEntries<`action.${string}`>(
    Object.keys(actionDeclarations).map((id) => [id, `action.${id}`]),
  ),
  clean_training_data: "llmDataCleanAction",
  manage_users: "productionManageUsers",
  manage_skills: "productionManageSkills",
  define_role: "productionDefineRole",
  update_role: "productionUpdateRole",
  create_label_set: "productionCreateLabelSet",
  publish_label_set: "productionPublishLabelSet",
  draft_label_set: "productionDraftLabelSet",
  register_model: "productionRegisterModel",
  update_model: "productionUpdateModel",
  import_predictions: "productionImportPredictions",
  run_prelabel: "productionRunPrelabel",
  finalize_project: "productionFinalizeProject",
  create_project: "productionCreateProject",
  split_packages: "productionSplitPackages",
  assign_tasks: "productionAssignTasks",
  claim_task: "productionClaimTask",
  release_task: "productionReleaseTask",
  save_revision: "productionSaveRevision",
  submit_task: "productionSubmitTask",
  review_task: "productionReviewTask",
  reopen_task: "productionReopenTask",
  upgrade_project: "productionUpgradeProject",
  heartbeat: "productionHeartbeat",
  revoke_assignment: "productionRevokeAssignment",
  configure_project: "productionConfigureProject",
  accept_package: "productionAcceptPackage",
  upgrade_project_template: "productionUpgradeProjectTemplate",
  submit_custom_operator: "customOperatorReviewAction",
  publish_release: "releaseApproval",
  create_data_asset: "assetNew",
  update_data_asset: "assetEdit",
  publish_data_asset: "assetPublish",
  withdraw_data_asset: "assetWithdraw",
  decide_asset_application: "assetDecision",
  revoke_asset_grant: "assetRevoke",
  annotation_acceptance: "annotationAcceptAction",
  delete_files: "approvalDelete",
  export_dataset: "approvalExport",
  quarantine_files: "approvalQuarantine",
  unquarantine_files: "approvalUnquarantine",
  create_version_from_selection: "approvalVersion",
  run_pipeline: "approvalPipeline",
  run_kg_extraction: "kgExtractAction",
  generate_datasheet: "datasheetGenerationAction",
  publish_datasheet: "datasheetPublicationAction",
  save_metadata: "approvalMetadata",
  decide_assertions: "approvalAssertions",
  import_catalog: "approvalImport",
  confirm_metric_draft: "metadataConfirmAction",
  restore_catalog: "approvalRestore",
  update_metric: "approvalMetricUpdate",
  rollback_metric: "approvalMetricRollback",
  update_term: "approvalTermUpdate",
  rollback_term: "approvalTermRollback",
  update_standard: "stdFieldUpdate",
  update_code_list: "stdCodeUpdate",
  import_standards: "stdImport",
  confirm_standard_mapping: "stdMappingAction",
  rollback_standards: "stdRollbackAction",
  create_quality_rule: "dqCreateAction",
  update_quality_rule: "dqUpdateAction",
  delete_quality_rule: "dqDeleteAction",
  run_quality_rule: "dqRunAction",
  change_quality_issue: "dqIssueAction",
} satisfies Partial<Record<ActionPlan["action_type"], MessageKey>>;

const labels = new Map<string, MessageKey | `action.${string}`>(
  Object.entries(approvalActions),
);

export function actionTitle(id: string, t: Translate, locale: Locale): string {
  const key = labels.get(id);
  return key ? t(key) : (actionDeclarations[id]?.phrases[locale][0] ?? id);
}
