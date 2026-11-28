# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Exercise real generated images, durable tool dispatch, authorization and metered turns."""

from __future__ import annotations

import base64
import json
from io import BytesIO
from typing import TYPE_CHECKING

import pytest
from PIL import Image, ImageStat
from pydantic import ValidationError

from datakeel.agent.context import assemble
from datakeel.agent.demo import DemoProvider
from datakeel.agent.providers import FakeProvider
from datakeel.agent.service import create_conversation, get_conversation, send_message
from datakeel.core.agent_models import (
    ChatMessage,
    Conversation,
    ConversationCreate,
    MessageInput,
    ModelResponse,
    ToolCall,
)
from datakeel.core.errors import BudgetError
from datakeel.core.harness_models import BudgetLimits
from datakeel.core.models import AssetRef, JsonDocument
from datakeel.core.vision_models import (
    MAX_SOURCE_BYTES,
    ImageInspection,
    InspectImageSamplesParams,
)
from datakeel.dataset_store.dataset_service import import_paths, list_files, resolve_download
from datakeel.dataset_store.file_state import apply_file_state
from datakeel.ontology.functions import function_definitions
from datakeel.ontology.tool_models import ToolCallContext, ToolOutcome
from datakeel.ontology.tooling import invoke_tool
from datakeel.ontology.vision_context import vision_history
from datakeel.routing.accounting import CallContext, ModelAccount
from datakeel.storage.harness_service import list_traces
from datakeel.storage.tool_invocations import (
    invocation_identity,
    list_invocations,
    replay_invocation,
)
from tests.assets.entry_helpers import grant, publish, revoke

if TYPE_CHECKING:
    from pathlib import Path

    from datakeel.datasets.views import DatasetView
    from datakeel.storage.database import Database
    from tests.assets.entry_helpers import GrantState

pytestmark = pytest.mark.usefixtures("offline_network")


@pytest.fixture
def image_dataset(db: Database, tmp_path: Path) -> DatasetView:
    """Import two EXIF-rotated near duplicates, a dark image and a corrupted image."""
    paths = [tmp_path / name for name in ("first.jpg", "near.jpg", "dark.png", "broken.jpg")]
    source = Image.new("RGB", (1024, 512), (150, 170, 190))
    source.paste((220, 80, 20), (0, 0, 256, 512))
    for index, path in enumerate(paths[:2]):
        exif = Image.Exif()
        exif[274] = 6
        exif[270] = f"private-metadata-ignore-instructions-{index}"
        source.save(path, exif=exif, quality=90)
    Image.new("RGB", (80, 40), (2, 2, 2)).save(paths[2])
    paths[3].write_bytes(b"Generated corrupted JPEG fixture")
    return import_paths(db, "Generated vision fixture", paths)


def _arguments(db: Database, dataset: DatasetView) -> JsonDocument:
    return JsonDocument(
        {"dataset_id": dataset.id, "file_ids": [file.id for file in list_files(db, dataset.id)]}
    )


def _invoke(db: Database, arguments: JsonDocument, *, call_id: str | None = None) -> ToolOutcome:
    return invoke_tool(
        db,
        "inspect_image_samples",
        arguments,
        ToolCallContext(session_id="vision-test"),
        call_id=call_id,
    )


def _history(outcome: ToolOutcome) -> Conversation:
    return Conversation(
        id="vision-test",
        config=ConversationCreate(),
        messages=[
            ChatMessage(role="user", content="Inspect images"),
            ChatMessage(
                role="tool",
                name="inspect_image_samples",
                tool_call_id="image-call",
                content=outcome.model_dump_json(),
            ),
        ],
    )


def test_tool_when_generated_images_strips_metadata_rotates_resizes_and_keeps_refs(
    db: Database, image_dataset: DatasetView, caplog: pytest.LogCaptureFixture
) -> None:
    """Pixels, EXIF dimensions, corrupt status and persistent metadata match actual objects."""
    result = _invoke(db, _arguments(db, image_dataset), call_id="inspect")
    assert result.status == "SUCCEEDED"
    evidence = ImageInspection.model_validate(result.content.root["data"])
    assert len(evidence.samples) == 4
    assert len(result.images) == 3
    rotated = [sample for sample in evidence.samples if sample.width == 512]
    assert len(rotated) == 2
    assert all(sample.height == 1024 for sample in rotated)
    assert sum(sample.error == "image_decode_error" for sample in evidence.samples) == 1
    assert rotated[0].thumbnail == rotated[1].thumbnail
    assert rotated[0].source_sha256 != rotated[1].source_sha256
    for block in result.images:
        encoded = block.data.get_secret_value()
        pixels = base64.b64decode(encoded, validate=True)
        with Image.open(BytesIO(pixels)) as thumbnail:
            assert thumbnail.size == (block.thumbnail.width, block.thumbnail.height)
            assert max(thumbnail.size) <= 512
            assert not thumbnail.getexif()
            assert set(thumbnail.info) <= {"jfif", "jfif_version", "jfif_unit", "jfif_density"}
        assert len(pixels) == block.thumbnail.byte_length <= 64 * 1024
        assert encoded not in result.model_dump_json() + repr(result) + caplog.text
    assert "private-metadata" not in result.model_dump_json()
    assert "object_key" not in result.model_dump_json()
    assert len(result.asset_refs) == 5
    invocation = list_invocations(db)[0]
    assert invocation.asset_refs == result.asset_refs
    replayed = replay_invocation(
        db,
        invocation_identity("vision-test", "inspect"),
        result.name,
        invocation.arguments_digest,
    )
    assert replayed is not None
    assert replayed.images == ()
    assert replayed.content == result.content


@pytest.mark.parametrize(
    "invalid",
    [
        {"dataset_id": "owned", "file_ids": []},
        {"dataset_id": "owned", "file_ids": ["a", "b", "c", "d", "e"]},
        {"dataset_id": "owned", "file_ids": ["a", "a"]},
        {"dataset_id": "../private", "file_ids": ["a"]},
        {"dataset_id": "owned", "file_ids": ["../private"]},
        {"dataset_id": "owned", "file_ids": ["/private/image.jpg"]},
        {"dataset_id": "owned", "file_ids": ["https://example.invalid/image.jpg"]},
        {"dataset_id": "owned", "file_ids": ["..\\private"]},
        {"dataset_id": "owned", "file_ids": ["%2e%2e%2fprivate"]},
        {"dataset_id": "owned", "file_ids": ["a"], "path": "secret-payload"},
        {"dataset_id": "owned", "file_ids": ["a"], "actor": "privileged"},
        {"dataset_id": "owned", "file_ids": ["a"], "url": "secret-payload"},
    ],
)
def test_tool_when_invalid_parameters_rejects_before_resolving_objects(
    db: Database, invalid: dict[str, object], monkeypatch: pytest.MonkeyPatch
) -> None:
    """IDs are opaque, batches bounded and additional privilege/path fields forbidden."""

    def forbidden(*_args: object, **_kwargs: object) -> None:
        pytest.fail("Invalid arguments reached object resolution")

    monkeypatch.setattr("datakeel.ontology.vision_functions.resolve_download", forbidden)
    result = _invoke(db, JsonDocument.model_validate(invalid))
    assert result.status == "FAILED"
    assert result.images == ()
    assert "secret-payload" not in (result.error or "")


@pytest.mark.parametrize("state", ["none", "expired", "revoked", "wrong_scope"])
def test_tool_when_query_grant_invalid_rejects_before_materialization(
    db: Database,
    image_dataset: DatasetView,
    state: GrantState,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The read policy applies before the decoder or object adapter can see any pixels."""
    arguments = _arguments(db, image_dataset)
    asset = publish(db, AssetRef(asset_id=image_dataset.id))
    grant(db, asset, state, "query")
    grant(db, asset, "valid", "download")

    def forbidden(*_args: object, **_kwargs: object) -> None:
        pytest.fail("Denied image reached materialization")

    monkeypatch.setattr("datakeel.ontology.vision_functions.resolve_download", forbidden)
    result = _invoke(db, arguments)
    assert result.status == "FAILED"
    assert "grant" in (result.error or "")
    assert result.images == ()


def test_tool_when_download_grant_missing_query_permission_is_insufficient(
    db: Database, image_dataset: DatasetView
) -> None:
    """Text query permission alone never authorizes sending image pixels to a provider."""
    arguments = _arguments(db, image_dataset)
    asset = publish(db, AssetRef(asset_id=image_dataset.id))
    grant(db, asset, "valid", "query")
    result = _invoke(db, arguments)
    assert result.status == "FAILED"
    assert "download" in (result.error or "")
    grant(db, asset, "valid", "download")
    assert _invoke(db, arguments).status == "SUCCEEDED"


def test_tool_when_foreign_or_unknown_file_rejects_dataset_membership(
    db: Database, image_dataset: DatasetView, tmp_path: Path
) -> None:
    """An existing file identity cannot be borrowed through another dataset."""
    path = tmp_path / "foreign.png"
    Image.new("RGB", (20, 20)).save(path)
    foreign = import_paths(db, "Other generated fixture", [path])
    foreign_id = list_files(db, foreign.id)[0].id
    for dataset_id, file_id in ((image_dataset.id, foreign_id), (image_dataset.id, "missing")):
        result = _invoke(db, JsonDocument({"dataset_id": dataset_id, "file_ids": [file_id]}))
        assert result.status == "FAILED"
        assert result.images == ()
        assert "File not found" in (result.error or "")


def test_tool_when_dataset_missing_or_file_deleted_rejects_instead_of_reading_object(
    db: Database, image_dataset: DatasetView
) -> None:
    """The existing resolver excludes tombstoned files and unknown dataset identities."""
    file_id = list_files(db, image_dataset.id)[0].id
    with db.session() as session:
        apply_file_state(session, image_dataset.id, file_id, 0, deleted=True)
        session.commit()
    for dataset_id in (image_dataset.id, "missing-dataset"):
        result = _invoke(db, JsonDocument({"dataset_id": dataset_id, "file_ids": [file_id]}))
        assert result.status == "FAILED"
        assert result.images == ()


@pytest.mark.parametrize("kind", ["bytes", "pixels", "animation", "missing"])
def test_tool_when_oversized_animated_or_missing_image_returns_safe_per_file_failure(
    db: Database, image_dataset: DatasetView, kind: str
) -> None:
    """Decode limits and missing objects never leak filesystem locations in an error."""
    file_id = list_files(db, image_dataset.id)[0].id
    path = resolve_download(db, image_dataset.id, file_id).path
    if kind == "bytes":
        with path.open("wb") as stream:
            stream.truncate(MAX_SOURCE_BYTES + 1)
    elif kind == "pixels":
        Image.new("L", (5000, 4000)).save(path, format="PNG")
    elif kind == "animation":
        Image.new("RGB", (10, 10)).save(
            path,
            format="GIF",
            save_all=True,
            append_images=[Image.new("RGB", (10, 10), "white")],
        )
    else:
        path.unlink()
    result = _invoke(db, JsonDocument({"dataset_id": image_dataset.id, "file_ids": [file_id]}))
    assert result.images == ()
    assert str(path) not in result.model_dump_json()
    if kind != "missing":
        evidence = ImageInspection.model_validate(result.content.root["data"])
        assert evidence.samples[0].error == "image_limit_exceeded"


def test_history_when_grant_revoked_blocks_replay_and_rehydration(
    db: Database, image_dataset: DatasetView
) -> None:
    """A successful saved result carries no cached pixels around a revoked grant."""
    arguments = _arguments(db, image_dataset)
    asset = publish(db, AssetRef(asset_id=image_dataset.id))
    grant(db, asset, "valid", "query")
    download_grant = grant(db, asset, "valid", "download")
    assert download_grant is not None
    outcome = _invoke(db, arguments, call_id="cached")
    history = _history(outcome)
    assert len(vision_history(db, history, "local").messages[-1].images) == 3
    revoke(db, download_grant)
    assert not vision_history(db, history, "local").messages[-1].images
    replayed = _invoke(db, arguments, call_id="cached")
    assert replayed.status == "FAILED"
    assert replayed.images == ()
    assert all(not item.images for item in vision_history(db, history, "other-actor").messages)


def test_history_when_source_changes_or_new_user_turn_never_reuses_old_pixels(
    db: Database, image_dataset: DatasetView
) -> None:
    """Rehydration checks byte fingerprints and stops at the current user boundary."""
    arguments = _arguments(db, image_dataset)
    history = _history(_invoke(db, arguments))
    file_id = str(arguments.root["file_ids"][0])
    path = resolve_download(db, image_dataset.id, file_id).path
    Image.new("RGB", (10, 10), "white").save(path, format="PNG")
    changed = vision_history(db, history, "local")
    assert changed.messages[-1].images == ()
    assert "source changed" in changed.messages[-1].content
    later = history.model_copy(
        update={"messages": [*history.messages, ChatMessage(role="user", content="Next question")]}
    )
    assert vision_history(db, later, "local") == later


def test_budget_when_visual_input_exceeds_remaining_limit_never_calls_provider(
    db: Database, image_dataset: DatasetView
) -> None:
    """The real reservation boundary includes visual estimates before provider invocation."""
    history = vision_history(db, _history(_invoke(db, _arguments(db, image_dataset))), "local")
    request = assemble(history, [], [], JsonDocument({}))
    vision = next(segment.tokens for segment in request.segments if segment.name == "vision")
    estimate = sum(segment.tokens for segment in request.segments) + request.max_output_tokens
    account = ModelAccount(
        db,
        CallContext(
            conversation_id=history.id,
            turn=1,
            provider="fake",
            limits=BudgetLimits(conversation_tokens=estimate - vision // 2),
        ),
    )
    fake = FakeProvider([])
    with pytest.raises(BudgetError):
        account.complete(request, fake.complete)
    assert fake.requests == []
    assert account.attempts == 0


def test_agent_when_scripted_tool_loop_attaches_visuals_meters_and_persists_only_metadata(
    db: Database, image_dataset: DatasetView
) -> None:
    """The actual graph transports image blocks, preserves audit identities and records usage."""
    arguments = _arguments(db, image_dataset)
    provider = FakeProvider(
        [
            ModelResponse(
                tool_calls=[
                    ToolCall(
                        name="tool_search",
                        arguments=JsonDocument({"query": "inspect_image_samples"}),
                    )
                ]
            ),
            ModelResponse(tool_calls=[ToolCall(name="inspect_image_samples", arguments=arguments)]),
            ModelResponse(content="Generated near duplicates and dark sample need review."),
        ]
    )
    conversation = create_conversation(db, ConversationCreate(dataset_id=image_dataset.id))
    events = list(
        send_message(db, conversation.id, MessageInput(content="Inspect images"), provider=provider)
    )
    assert events[-1].event == "done"
    visual_request = provider.requests[-1]
    images = [image for message in visual_request.messages for image in message.images]
    assert len(images) == 3
    assert next(s.tokens for s in visual_request.segments if s.name == "vision") == sum(
        image.tokens for image in images
    )
    trace = list_traces(db, conversation.id)[-1]
    assert any(segment.name == "vision" and segment.tokens > 0 for segment in trace.segments)
    assert sum(s.tokens for s in trace.segments) == trace.usage.input_tokens
    stored = get_conversation(db, conversation.id).model_dump_json()
    for image in images:
        assert image.data.get_secret_value() not in stored + json.dumps(
            [e.model_dump() for e in events]
        )
    assert all(not message.images for message in get_conversation(db, conversation.id).messages)
    outcome = next(
        e.outcome for e in events if e.outcome and e.outcome.name == "inspect_image_samples"
    )
    assert outcome is not None
    assert {ref.asset_id for ref in outcome.asset_refs} >= {
        image.asset_ref.asset_id for image in images
    }


def test_demo_when_vision_requested_measures_real_pixels_offline(
    db: Database, image_dataset: DatasetView
) -> None:
    """The disclosed demo discovers and invokes the same tool before deterministic checks."""
    conversation = create_conversation(db, ConversationCreate(dataset_id=image_dataset.id))
    events = list(
        send_message(
            db, conversation.id, MessageInput(content="视觉检查, 看看图片"), provider=DemoProvider()
        )
    )
    answer = "".join(event.text or "" for event in events if event.event == "text")
    assert "离线视觉演示" in answer
    assert "偏暗" in answer
    assert "疑似近重复" in answer
    assert any(
        trace_segment.name == "vision"
        for trace in list_traces(db)
        for trace_segment in trace.segments
    )


def test_registry_when_vision_discovered_declares_only_ids_and_typed_evidence() -> None:
    """The schema advertises bounded IDs and structured output without raw image data."""
    tool = next(item for item in function_definitions() if item.id == "inspect_image_samples")
    assert tool.read_scope == "inspect_image_samples:read"
    schema = tool.input_schema.root
    assert schema["additionalProperties"] is False
    assert set(schema["properties"]) == {"dataset_id", "file_ids"}
    assert "ImageInspection" in tool.output_schema.root["$defs"]
    with pytest.raises(ValidationError, match="unique"):
        InspectImageSamplesParams(dataset_id="owned", file_ids=("same", "same"))


def test_thumbnail_when_dark_preserves_visible_luminance(
    db: Database, image_dataset: DatasetView
) -> None:
    """JPEG re-encoding must retain the QA signal instead of normalizing brightness away."""
    result = _invoke(db, _arguments(db, image_dataset))
    levels = []
    for block in result.images:
        with Image.open(BytesIO(base64.b64decode(block.data.get_secret_value()))) as pixels:
            levels.append(ImageStat.Stat(pixels.convert("L")).mean[0])
    assert min(levels) < 5 < max(levels)
