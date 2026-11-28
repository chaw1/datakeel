# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Load offline vocabulary from the same contracts shipped in source and wheels."""

from pathlib import Path

import yaml
from pydantic import ValidationError as ModelValidationError

from datakeel.core.errors import ValidationError
from datakeel.core.metric_models import SemanticLayer
from datakeel.core.models import BoundaryModel
from datakeel.core.standard_models import BusinessSynonyms


class MemoryConcept(BoundaryModel):
    """Bind a canonical phrase to explicit aliases without transitive inference."""

    canonical: str
    aliases: tuple[str, ...] = ()


class _StandardsVocabulary(BoundaryModel):
    synonyms: tuple[BusinessSynonyms, ...] = ()


def contracts_root() -> Path:
    """Prefer wheel resources, falling back to this checkout's bundled contracts."""
    package = Path(__file__).resolve().parents[1] / "_contracts"
    return package if package.is_dir() else Path(__file__).resolve().parents[2] / "contracts"


def _layer_concepts(layer: SemanticLayer) -> list[MemoryConcept]:
    concepts: list[MemoryConcept] = []
    names: dict[str, str] = {}
    for item in (*layer.metrics, *layer.dimensions):
        canonical = item.english_name or item.id.replace("_", " ")
        names[item.id] = canonical
        concepts.append(
            MemoryConcept(canonical=canonical, aliases=(item.id, item.name, *item.synonyms))
        )
    for item in layer.dimensions:
        for value, aliases in item.value_synonyms.items():
            canonical = next((alias for alias in aliases if alias.isascii()), value)
            concepts.append(MemoryConcept(canonical=canonical, aliases=(value, *aliases)))
    for term in layer.terms:
        canonical = names.get(term.means.id, term.means.id.rsplit("/", 1)[-1].replace("_", " "))
        concepts.append(
            MemoryConcept(
                canonical=canonical,
                aliases=(
                    term.term,
                    *term.synonyms,
                    *((term.english_name,) if term.english_name else ()),
                ),
            )
        )
    return concepts


def load_concepts(root: Path | None = None) -> tuple[MemoryConcept, ...]:
    """Validate existing contracts before deriving only their explicit lexical aliases."""
    root = root or contracts_root()
    try:
        standards = _StandardsVocabulary.model_validate(
            yaml.safe_load((root / "standards" / "synonyms.yaml").read_text(encoding="utf-8"))
        )
        concepts = [
            MemoryConcept(canonical=item.canonical, aliases=item.alternatives)
            for item in standards.synonyms
        ]
        documents = [
            SemanticLayer.model_validate(
                yaml.safe_load((root / "semantic-layer" / name).read_text(encoding="utf-8"))
            )
            for name in ("metrics.yaml", "dimensions.yaml", "terms.yaml")
        ]
        layer = SemanticLayer(
            metrics=[item for document in documents for item in document.metrics],
            dimensions=[item for document in documents for item in document.dimensions],
            terms=[item for document in documents for item in document.terms],
        )
    except (OSError, yaml.YAMLError, ModelValidationError) as exc:
        msg = "Invalid bundled memory vocabulary contracts"
        raise ValidationError(msg) from exc
    return (*concepts, *_layer_concepts(layer))
