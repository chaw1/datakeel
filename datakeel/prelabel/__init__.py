# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Cloud vision prelabel adapter: image preparation, prompt, retry-free transport and parsing."""

from datakeel.prelabel.client import ProviderReply, open_client, request_view, use_transport
from datakeel.prelabel.cloud_batch import CloudRequest, call_views, cloud_request
from datakeel.prelabel.coco_segmentation import (
    decode_coco_rle,
    encode_coco_rle,
    extract_coco_shapes,
    mask_to_polygons,
    parse_coco_segmentation,
    validated_box,
)
from datakeel.prelabel.credential_source import resolve_credential, use_keychain
from datakeel.prelabel.estimate import (
    call_input_tokens,
    image_estimate,
    prompt_token_estimate,
    run_estimate,
    token_cost,
)
from datakeel.prelabel.images import SentImage, encode_tile_view, encode_view
from datakeel.prelabel.parse import ParsedReply, parse_reply
from datakeel.prelabel.prompt import PROMPT_VERSION, prelabel_prompt
from datakeel.prelabel.replay import replay_candidate_pool, resolve_cloud_replies_with_evidence
from datakeel.prelabel.tiling import (
    audit_candidate_pool,
    box_containment,
    box_pair_iou,
    build_tiled_views,
    merge_tiled_replies,
    plan_tiles,
    prepare_cloud_views,
    resolve_cloud_replies,
    select_candidates,
    touches_internal_edge,
    touches_outer_edge,
)

__all__ = [
    "PROMPT_VERSION",
    "CloudRequest",
    "ParsedReply",
    "ProviderReply",
    "SentImage",
    "audit_candidate_pool",
    "box_containment",
    "box_pair_iou",
    "build_tiled_views",
    "call_input_tokens",
    "call_views",
    "cloud_request",
    "decode_coco_rle",
    "encode_coco_rle",
    "encode_tile_view",
    "encode_view",
    "extract_coco_shapes",
    "image_estimate",
    "mask_to_polygons",
    "merge_tiled_replies",
    "open_client",
    "parse_coco_segmentation",
    "parse_reply",
    "plan_tiles",
    "prelabel_prompt",
    "prepare_cloud_views",
    "prompt_token_estimate",
    "replay_candidate_pool",
    "request_view",
    "resolve_cloud_replies",
    "resolve_cloud_replies_with_evidence",
    "resolve_credential",
    "run_estimate",
    "select_candidates",
    "token_cost",
    "touches_internal_edge",
    "touches_outer_edge",
    "use_keychain",
    "use_transport",
    "validated_box",
]
