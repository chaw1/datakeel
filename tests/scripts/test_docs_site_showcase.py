# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Verify bilingual showcase discovery and complete offline site-link validation."""

from pathlib import Path

import pytest

from scripts.docs_site import SiteConfig, build_site
from scripts.docs_site.catalog import discover_docs
from scripts.docs_site.links import validate_internal_links
from scripts.docs_site.markdown_render import slugify_heading

ROOT = Path(__file__).resolve().parents[2]


@pytest.mark.parametrize("base_url", ["https://docs.example/", "https://docs.example/datakeel/"])
def test_showcase_build_has_current_bilingual_features_and_valid_internal_links(
    tmp_path: Path, base_url: str
) -> None:
    """Both root and subpath deployments validate every internal page, asset and fragment."""
    config = SiteConfig(repo_root=ROOT, output_dir=tmp_path / "site", base_url=base_url)
    summary = build_site(config)
    assert summary.docs_written >= 64
    for relative in ("index.html", "zh/index.html", "docs/index.html", "zh/docs/index.html"):
        page = (config.output_dir / relative).read_text(encoding="utf-8")
        for feature in ("v0.30", "streamable-http", "Ollama", "eval-intents", "export-golden"):
            assert feature in page
        assert config.href("docs/mcp/") in page
        assert config.href("docs/evaluation/") in page
        assert "0.30.0" in page
    css = (config.output_dir / "assets/site.css").read_text(encoding="utf-8")
    assert (ROOT / "web/src/styles/palette-pencil.css").read_text(encoding="utf-8") in css
    for prefix, title in (("", "Image duplicates and delivery"), ("zh/", "图片查重与交付验收")):
        local = config.output_dir / prefix
        landing = (local / "index.html").read_text(encoding="utf-8")
        delivery = config.href(f"{prefix}docs/dataset-delivery/")
        assert f'<a class="btn-primary" href="{delivery}' in landing
        assert '<code id="quickstart-code">uvx datakeel demo</code>' in landing
        assert f'href="{config.repo_url}/releases/tag/v{config.version}"' in landing
        assert f">GitHub v{config.version}</a>" in landing
        assert '<a href="https://pypi.org/project/datakeel/">PyPI</a>' in landing
        article = (local / "docs/dataset-delivery/index.html").read_text(encoding="utf-8")
        assert f'aria-current="page">{title}</a>' in article
        assert 'aria-controls="docs-nav"' in article
        assert 'id="docs-nav"' in article
        assert 'href="#site-content"' in article
        assert 'id="site-content"' in article
    for filename in ("llms.txt", "llms-full.txt"):
        content = (config.output_dir / filename).read_text(encoding="utf-8")
        for feature in ("streamable-http", "--profile", "governance prompts", "Ollama"):
            assert feature in content
        for feature in ("eval-intents", "export-golden", "parallel_tools", "prompt caching"):
            assert feature in content
        for feature in ("lerobot", "fiftyone", "hf-imagefolder", "Ed25519", "Flow-Security"):
            assert feature in content
        assert "datakeel audit ./my-dataset --fail-on-leakage --fail-under 80" in content
        assert config.absolute_url("docs/mcp/") in content


def test_mcp_and_evaluation_guides_belong_to_agent_docs_lane() -> None:
    """New gateway and evaluation guides appear alongside Agent and workflow documentation."""
    entries = {entry.source_rel: entry for entry in discover_docs(ROOT)}
    assert entries["docs/MCP.md"].section_id == "agents"
    assert entries["docs/EVALUATION.md"].section_id == "agents"


def test_github_heading_slugs_keep_punctuation_gaps_and_duplicate_suffixes() -> None:
    """Existing bilingual Markdown fragments survive rendering and duplicate disambiguation."""
    counts: dict[str, int] = {}
    assert slugify_heading("CI layout / CI 分片", counts) == "ci-layout--ci-分片"
    assert slugify_heading("CI layout / CI 分片", counts) == "ci-layout--ci-分片-1"


@pytest.mark.parametrize("target", ["missing/", "#missing", "assets/missing.svg"])
def test_link_validation_rejects_missing_internal_targets(tmp_path: Path, target: str) -> None:
    """Missing pages, heading anchors and assets fail the build instead of being skipped."""
    config = SiteConfig(repo_root=ROOT, output_dir=tmp_path)
    (tmp_path / "index.html").write_text(f'<a href="{target}">Broken</a>', encoding="utf-8")
    with pytest.raises(ValueError, match="Broken internal site links"):
        validate_internal_links(config)


def test_link_validation_accepts_encoded_fragments_assets_and_same_origin_urls(
    tmp_path: Path,
) -> None:
    """Relative and absolute internal links work under a base path without network access."""
    config = SiteConfig(
        repo_root=ROOT, output_dir=tmp_path, base_url="https://docs.example/datakeel/"
    )
    (tmp_path / "index.html").write_text(
        '<h2 id="快速上手">Start</h2><a href="#%E5%BF%AB%E9%80%9F%E4%B8%8A%E6%89%8B">Go</a>'
        '<a href="https://docs.example/datakeel/#快速上手">Absolute</a>'
        '<a href="https://external.example/unknown">External</a><img src="sample.svg">',
        encoding="utf-8",
    )
    (tmp_path / "sample.svg").write_text("<svg/>", encoding="utf-8")
    validate_internal_links(config)


def test_link_validation_rejects_same_origin_links_outside_deployment(tmp_path: Path) -> None:
    """Subpath builds cannot accidentally link to a nonexistent host-root landing page."""
    config = SiteConfig(
        repo_root=ROOT, output_dir=tmp_path, base_url="https://docs.example/datakeel/"
    )
    (tmp_path / "index.html").write_text('<a href="/">Wrong root</a>', encoding="utf-8")
    with pytest.raises(ValueError, match="missing internal target"):
        validate_internal_links(config)
