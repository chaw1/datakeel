# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Disclosed offline image inspection using real bounded thumbnails and pixel measurements."""

import base64
from io import BytesIO

from PIL import Image, ImageChops, ImageStat

from datakeel.core.agent_models import ChatMessage, ModelRequest, ModelResponse, ToolCall
from datakeel.core.models import JsonDocument
from datakeel.core.vision_models import ImageBlock, ImageInspection
from datakeel.ontology.models import FrozenManifest
from datakeel.ontology.tool_models import ToolOutcome

_DARK_MEAN = 40
_BRIGHT_MEAN = 220
_NEAR_DIFFERENCE = 8


def _call(name: str, arguments: JsonDocument) -> ModelResponse:
    return ModelResponse(tool_calls=[ToolCall(name=name, arguments=arguments)])


def _measure(images: tuple[ImageBlock, ...]) -> str:
    samples: list[tuple[str, Image.Image]] = []
    findings: list[str] = []
    for block in images:
        with Image.open(BytesIO(base64.b64decode(block.data.get_secret_value()))) as pixels:
            gray = pixels.convert("L").resize((32, 32))
        mean = ImageStat.Stat(gray).mean[0]
        state = "偏暗" if mean < _DARK_MEAN else "偏亮" if mean > _BRIGHT_MEAN else "亮度正常"
        findings.append(f"{block.asset_ref.asset_id}: {state} (均值 {mean:.1f}/255)")
        for identifier, other in samples:
            difference = ImageStat.Stat(ImageChops.difference(gray, other)).mean[0]
            if difference <= _NEAR_DIFFERENCE:
                findings.append(f"{identifier} 与 {block.asset_ref.asset_id}: 疑似近重复")
        samples.append((block.asset_ref.asset_id, gray))
    return "; ".join(findings)


def _next_call(request: ModelRequest, dataset_id: str, found: ToolOutcome | None) -> ModelResponse:
    if "inspect_image_samples" not in {tool.name for tool in request.tools}:
        return _call("tool_search", JsonDocument({"query": "inspect_image_samples"}))
    if found is None:
        return _call(
            "search_files",
            JsonDocument({"dataset_id": dataset_id, "modality": "image", "limit": 4}),
        )
    manifest = FrozenManifest.model_validate(found.content.root.get("data"))
    if not manifest.objects:
        return ModelResponse(content="没有找到可检查的图片。")
    return _call(
        "inspect_image_samples",
        JsonDocument(
            {"dataset_id": dataset_id, "file_ids": [o.asset_ref.asset_id for o in manifest.objects]}
        ),
    )


def respond_vision(
    request: ModelRequest, text: str, facts: JsonDocument, tools: list[ChatMessage]
) -> ModelResponse | None:
    """Discover, select and inspect images; label deterministic pixel checks as an offline demo."""
    if not any(
        word in text
        for word in ("inspect_image_samples", "检查图片", "看看图片", "视觉检查", "inspect images")
    ):
        return None
    outcomes = {item.name: ToolOutcome.model_validate_json(item.content) for item in tools}
    if any(item.status == "FAILED" for item in outcomes.values()):
        return ModelResponse(content="图片检查失败。请检查所选文件和资产授权。")
    inspected = outcomes.get("inspect_image_samples")
    if inspected is not None:
        evidence = ImageInspection.model_validate(inspected.content.root.get("data"))
        images = tuple(image for message in request.messages for image in message.images)
        failed = sum(sample.error is not None for sample in evidence.samples)
        return ModelResponse(
            content=f"离线视觉演示: 收到 {len(images)} 张安全缩略图, {failed} 张解码失败。"
            + _measure(images)
            + "。像素测量仅供初筛, 近重复和标注语义需要复核。"
        )
    dataset_id = facts.root.get("dataset_id")
    if not isinstance(dataset_id, str):
        return ModelResponse(content="请先选择要检查图片的数据集。")
    return _next_call(request, dataset_id, outcomes.get("search_files"))
