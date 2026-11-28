# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Small frozen JSON resource contracts without manifests or object-store keys."""

from datetime import datetime

from datakeel.core.models import BoundaryModel
from datakeel.quality.models import QualityView


class DatasetCard(BoundaryModel):
    """Publish only the identity and size required for resource navigation."""

    id: str
    name: str
    file_count: int


class DatasetsResource(BoundaryModel):
    """A bounded dataset directory with an explicit truncation signal."""

    datasets: tuple[DatasetCard, ...]
    total: int
    truncated: bool


class VersionSummary(BoundaryModel):
    """Summarize a saved version without exporting its file manifest."""

    id: str
    created_at: float
    file_count: int


class DatasheetSummary(BoundaryModel):
    """Describe immutable documentation freshness and human publication state."""

    id: str
    version_id: str
    created_at: datetime
    published: bool
    stale: bool
    language: str


class DatasetSummary(BoundaryModel):
    """Combine current quality with bounded version, lineage and documentation summaries."""

    dataset: DatasetCard
    quality: QualityView
    versions: tuple[VersionSummary, ...]
    version_count: int
    lineage_nodes: int
    lineage_edges: int
    lineage_depth: int
    datasheets: tuple[DatasheetSummary, ...]
    datasheet_count: int
