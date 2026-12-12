# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Measured workbench source authorization, geometry and lossless interchange anchors."""

from scripts.mutation_models import Mutation

_SAMPLES = "tests/storage/test_workbench_samples.py::"
_ATTRIBUTES = "tests/api/test_workbench_attributes.py::"

WORKBENCH_MUTATIONS = (
    Mutation(
        name="workbench-prelabel-duplicate-multiplicity",
        path="storage/workbench_risk.py",
        before="1 - sum((left & right).values()) / sum(union.values())",
        after="1 - len(left & right) / len(union)",
        case="tests/storage/test_workbench_risk.py::test_prelabel_difference_keeps_shape_attributes_and_excludes_provenance",
        runner="pytest",
    ),
    Mutation(
        name="workbench-prelabel-approved-human-reference",
        path="storage/production_prelabel_refs.py",
        before='if row.id == approved_id and revision.source == "human":',
        after="if row.id == approved_id:",
        case="tests/storage/test_workbench_accuracy.py::test_prelabel_accuracy_requires_approved_human_reference_and_model_history",
        runner="pytest",
    ),
    Mutation(
        name="workbench-prelabel-exact-approved-properties",
        path="storage/production_statistics.py",
        before="exact = sum(prelabel_difference(human, model) == 0 for model, human in references)",
        after="exact = len(references)",
        case="tests/storage/test_workbench_accuracy.py::test_prelabel_accuracy_compares_latest_preceding_model_with_exact_approved_properties",
        runner="pytest",
    ),
    Mutation(
        name="workbench-enabled-template-components",
        path="core/production_keypoints.py",
        before="if isinstance(configured, list)",
        after="if False",
        case="tests/api/test_workbench.py::test_workbench_mixed_template_accepts_its_configured_components",
        runner="pytest",
    ),
    Mutation(
        name="workbench-package-before-pagination",
        path="storage/workbench_reads.py",
        before="ProductionTaskRow.package_id == query.package_id",
        after="ProductionTaskRow.project_id == project.id",
        case="tests/api/test_workbench.py::test_workbench_package_filter_precedes_pagination_and_keeps_project_progress",
        runner="pytest",
    ),
    Mutation(
        name="workbench-exif-coordinate-frame",
        path="api/routes/production.py",
        before="        if upright is not None:",
        after="        if False:",
        case="tests/api/test_workbench.py::test_workbench_exif_media_and_thumbnails_use_the_same_upright_pixel_frame",
        runner="pytest",
    ),
    Mutation(
        name="workbench-model-confidence-after-human-save",
        path="storage/workbench_risk.py",
        before="model_confidence=model.confidence if model else None,",
        after="model_confidence=None,",
        case="tests/storage/test_workbench_risk.py::test_model_risk_survives_human_save_and_review_pagination",
        runner="pytest",
    ),
    Mutation(
        name="workbench-source-query-grant",
        path="storage/workbench_reads.py",
        before=(
            'require_access(db, (AssetRef(asset_type="production_task", asset_id=task_id),), '
            "caller)"
        ),
        after="pass",
        case="tests/api/test_workbench.py::test_workbench_protected_project_and_media_require_current_actor_grant",
        runner="pytest",
    ),
    Mutation(
        name="workbench-polygon-image-bounds",
        path="storage/production_catalog.py",
        before="point.x > annotation.image_width",
        after="False",
        case="tests/api/test_workbench.py::test_workbench_direct_polygon_save_rejects_outside_image_coordinates",
        runner="pytest",
    ),
    Mutation(
        name="workbench-native-record-attributes",
        path="training/native.py",
        before='rows.append(json_text(item.annotation.model_dump(mode="json")))',
        after=(
            'rows.append(json_text(item.annotation.model_copy(update={"attributes": {}})'
            '.model_dump(mode="json")))'
        ),
        case="tests/actions/test_workbench_roundtrip.py::test_all_components_roundtrip_finalization_export_and_reimport[polygon]",
        runner="pytest",
    ),
    Mutation(
        name="workbench-review-prelabel-difference",
        path="storage/workbench_risk.py",
        before="-differences[task.id],",
        after="0,",
        case="tests/storage/test_workbench_risk.py::test_review_order_prioritizes_round_then_confidence_then_difference",
        runner="pytest",
    ),
    Mutation(
        name="workbench-thumbnail-downsample",
        path="dataset_store/image_geometry.py",
        before="            preview.thumbnail((thumbnail, thumbnail))",
        after="            pass",
        case="tests/api/test_workbench.py::test_workbench_large_image_preview_is_downsampled_before_high_resolution_source",
        runner="pytest",
    ),
    Mutation(
        name="workbench-search-before-pagination",
        path="storage/workbench_reads.py",
        before="if matches_search(task, names, query.search)",
        after="if True",
        case=_SAMPLES + "test_workbench_search_filters_file_names_before_paging",
        runner="pytest",
    ),
    Mutation(
        name="workbench-team-review-own-work",
        path="storage/workbench_reads.py",
        before="statement = exclude_own_work(statement, caller.actor)",
        after="pass",
        case=_SAMPLES + "test_team_review_queue_omits_tasks_the_reviewer_annotated",
        runner="pytest",
    ),
    Mutation(
        name="workbench-sample-name-not-server-path",
        path="storage/workbench_samples.py",
        before='identifier, filename = item.get("id"), item.get("filename")',
        after='identifier, filename = item.get("id"), item.get("path")',
        case=_SAMPLES + "test_workbench_names_each_page_task_by_file_name_not_server_path",
        runner="pytest",
    ),
    Mutation(
        name="workbench-status-enforced-deadline",
        path="storage/workbench_samples.py",
        before="deadline = enforced_deadline(row, assignment)",
        after="deadline = assignment.lease_expires_at",
        case=_SAMPLES + "test_task_status_reports_the_deadline_a_team_upgrade_restarted",
        runner="pytest",
    ),
    Mutation(
        name="workbench-status-running-stage",
        path="storage/workbench_samples.py",
        before="if not row.active or task.state not in LEASED_STATES[assignment.stage]:",
        after="if not row.active:",
        case=_SAMPLES + "test_task_status_lists_no_lease_once_the_stage_waits_for_review",
        runner="pytest",
    ),
    Mutation(
        name="workbench-dispatch-preview-current-load",
        path="storage/production_dispatch.py",
        before=(
            "current = dict.fromkeys(pool, 0) | "
            "active_loads(session, project.id, request.stage, pool)"
        ),
        after="current = dict.fromkeys(pool, 0)",
        case=_SAMPLES + "test_dispatch_preview_matches_the_executed_skill_dispatch",
        runner="pytest",
    ),
    Mutation(
        name="workbench-attribute-required",
        path="core/production_attributes.py",
        before="if complete and field.required:",
        after="if False:",
        case=_ATTRIBUTES + "test_direct_saves_name_the_failing_attribute_with_http_422",
        runner="pytest",
    ),
    Mutation(
        name="workbench-attribute-every-shape",
        path="core/production_attributes.py",
        before='_check(shaped, shape.attributes, f"{kind} {index}", complete=complete)',
        after="pass",
        case=_ATTRIBUTES + "test_direct_saves_name_the_failing_attribute_with_http_422",
        runner="pytest",
    ),
    Mutation(
        name="workbench-attribute-number-maximum",
        path="core/production_attributes.py",
        before="high = field.maximum is not None and value > field.maximum",
        after="high = False",
        case="tests/core/test_production_attributes.py::"
        "test_number_range_text_length_and_finite_values_are_enforced",
        runner="pytest",
    ),
    Mutation(
        name="workbench-attribute-default-checked",
        path="core/production_attributes.py",
        before="if self.default is not None and (problem := value_problem(self, self.default)):",
        after="if False:",
        case="tests/core/test_production_attributes.py::"
        "test_inconsistent_definitions_are_rejected[default-outside-options]",
        runner="pytest",
    ),
    Mutation(
        name="workbench-attribute-model-draft",
        path="storage/production_revisions.py",
        before='complete=params.source == "human"',
        after="complete=True",
        case=_ATTRIBUTES + "test_model_drafts_skip_required_fields_but_not_their_types",
        runner="pytest",
    ),
    Mutation(
        name="workbench-attribute-submit-recheck",
        path="storage/production_reviews.py",
        before=(
            "if head is not None:\n"
            "        require_complete_attributes(session, project, head.annotation)"
        ),
        after="pass",
        case=_ATTRIBUTES + "test_submission_rechecks_the_head_against_a_newer_required_field",
        runner="pytest",
    ),
    Mutation(
        name="workbench-assignees-stage-scope",
        path="storage/workbench_assignees.py",
        before='and {required, "*"} & set(effective_scopes(session, user.id, project_id).scopes)',
        after="",
        case="tests/storage/test_workbench_assignees.py::test_assignees_mutation_guard",
        runner="pytest",
    ),
    Mutation(
        name="workbench-assignees-caller-may-assign",
        path="storage/workbench_assignees.py",
        before='if not {"production:assign", "*"} & set(caller_scopes):',
        after="if False:",
        case="tests/storage/test_workbench_assignees.py::test_assignees_mutation_guard",
        runner="pytest",
    ),
    Mutation(
        name="import-records-relative-path",
        path="dataset_store/datasets.py",
        before='metadata["relative_path"] = relative',
        after="pass",
        case="tests/dataset_store/test_import_layout.py::test_relative_path_mutation_guard",
        runner="pytest",
    ),
    Mutation(
        name="import-skips-hidden-entries",
        path="dataset_store/import_sources.py",
        before='or any(part.startswith(".") for part in relative.parts)',
        after="",
        case="tests/dataset_store/test_import_layout.py::test_relative_path_mutation_guard",
        runner="pytest",
    ),
    Mutation(
        name="workbench-sample-name-relative-path",
        path="storage/workbench_samples.py",
        before='path = (_relative_path(item) or filename).replace("\\\\", "/")',
        after='path = filename.replace("\\\\", "/")',
        case="tests/dataset_store/test_import_layout.py::test_relative_path_mutation_guard",
        runner="pytest",
    ),
)
