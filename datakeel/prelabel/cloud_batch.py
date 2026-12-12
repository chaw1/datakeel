# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Submit prepared views while preserving provider accounting and primary-only evidence."""

from concurrent.futures import ThreadPoolExecutor
from typing import NamedTuple

import httpx

from datakeel.core.prelabel_models import CloudModelConfig, PrelabelCall, PrelabelDrop
from datakeel.core.prelabel_replay_models import CandidatePoolEvidence
from datakeel.core.prelabel_tiling_models import TileWindow
from datakeel.core.production_catalog_models import ProductionModel
from datakeel.prelabel.client import ProviderReply, request_view
from datakeel.prelabel.estimate import call_input_tokens, prompt_token_estimate, token_cost
from datakeel.prelabel.images import SentImage
from datakeel.prelabel.parse import ParsedReply, parse_reply
from datakeel.prelabel.prompt import prelabel_prompt
from datakeel.prelabel.replay import resolve_cloud_replies_with_evidence
from datakeel.prelabel.tiling import resolve_cloud_replies


class CloudRequest(NamedTuple):
    """Everything fixed for a run: model, kinds, label lookup, prompt and credential."""

    model: ProductionModel
    config: CloudModelConfig
    kinds: frozenset[str]
    lookup: dict[str, str]
    prompt: str
    api_key: str
    single_label: bool = False


class CloudBatch(NamedTuple):
    """Account for every view, even when a mandatory primary view is missing."""

    calls: tuple[PrelabelCall, ...]
    drops: tuple[PrelabelDrop, ...]
    primary: ParsedReply | None
    mirrored: ParsedReply | None
    evidence: CandidatePoolEvidence | None
    failure: str | None


def cloud_request(
    model: ProductionModel,
    kinds: frozenset[str],
    labels: dict[str, str],
    api_key: str,
    *,
    single_label: bool = False,
) -> CloudRequest:
    """Freeze a run's request settings; ``labels`` maps label ids to display names."""
    if model.cloud is None:
        message = "Cloud requests need a cloud model"
        raise ValueError(message)
    model.cloud.validate_kinds(kinds, label_ids=labels)
    lookup = {
        value.casefold(): identifier
        for identifier, name in labels.items()
        for value in (identifier, name)
    }
    prompt = prelabel_prompt(
        tuple(labels.values()), kinds, model.cloud.coordinate_space, single_label=single_label
    )
    return CloudRequest(model, model.cloud, kinds, lookup, prompt, api_key, single_label)


def _call(
    request: CloudRequest, sample_id: str, view: SentImage, reply: ProviderReply
) -> PrelabelCall:
    config = request.config
    input_tokens, output_tokens = reply.input_tokens, reply.output_tokens
    if reply.failure is None and not reply.usage_reported:
        prompt = prompt_token_estimate(request.prompt)
        input_tokens = call_input_tokens(config, view.width, view.height, prompt)
        output_tokens = config.expected_output_tokens
    view_kind = "mirrored" if view.mirrored else ("tile" if view.scale == "tile" else "primary")
    return PrelabelCall(
        sample_id=sample_id,
        view=view_kind,
        tile_id=view.tile_id,
        outcome="failed" if reply.failure else "ok",
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        cost=float(token_cost(config, input_tokens, output_tokens)),
        elapsed_seconds=reply.elapsed_seconds,
    )


def call_views(
    request: CloudRequest,
    sample_id: str,
    views: list[SentImage],
    tiles: tuple[TileWindow, ...],
    client: httpx.Client,
) -> CloudBatch:
    """Send each view once and capture only complete primary candidate pools."""

    def send(view: SentImage) -> ProviderReply:
        return request_view(request.config, view, request.prompt, client, request.api_key)

    with ThreadPoolExecutor(max_workers=min(len(views), 8)) as pool:
        replies = list(pool.map(send, views))
    calls = tuple(
        _call(request, sample_id, view, reply) for view, reply in zip(views, replies, strict=True)
    )
    space = request.config.coordinate_space
    kinds: frozenset[str] = request.kinds if tiles else frozenset()
    parsed = [
        None if reply.failure else parse_reply(reply.text, view, request.lookup, space, kinds)
        for view, reply in zip(views, replies, strict=True)
    ]
    if "box" in request.kinds:
        primary, mirrored, evidence = resolve_cloud_replies_with_evidence(
            request.config, tiles, parsed
        )
    else:
        # Unrequested boxes in a classification reply are not detection candidates.
        if tiles:
            parsed = [r._replace(objects=()) if r is not None else None for r in parsed]
        primary, mirrored = resolve_cloud_replies(request.config, tiles, parsed)
        evidence = None
    if primary is None:
        failure = replies[parsed.index(None)].failure or "invalid_response"
        return CloudBatch(calls, (), None, None, None, failure)
    drops = tuple(
        PrelabelDrop(sample_id=sample_id, reason=reason, detail=detail)  # type: ignore[arg-type]
        for reason, detail in primary.drops
    )
    return CloudBatch(calls, drops, primary, mirrored, evidence, None)
