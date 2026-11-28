# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Verify generated internal page, asset and fragment links without network requests."""

from __future__ import annotations

from html.parser import HTMLParser
from typing import TYPE_CHECKING
from urllib.parse import unquote, urljoin, urlsplit

if TYPE_CHECKING:
    from scripts.docs_site.models import SiteConfig


class _PageLinks(HTMLParser):
    def __init__(self, text: str) -> None:
        super().__init__()
        self.anchors: set[str] = set()
        self.links: list[str] = []
        self.feed(text)

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attributes = dict(attrs)
        anchor = attributes.get("id") or (attributes.get("name") if tag == "a" else None)
        if anchor:
            self.anchors.add(anchor)
        for key in ("href", "src"):
            if value := attributes.get(key):
                self.links.append(value)


def _internal_target(link: str, source: str, config: SiteConfig) -> tuple[str, str] | None:
    target = urlsplit(urljoin(config.absolute_url(source), link))
    origin = urlsplit(config.normalized_base_url)
    if target.scheme not in {"http", "https"} or target.netloc != origin.netloc:
        return None
    path = unquote(target.path)
    if not path.startswith(config.base_path):
        return (path, unquote(target.fragment))
    relative = path.removeprefix(config.base_path)
    if not relative or relative.endswith("/"):
        relative += "index.html"
    return (relative, unquote(target.fragment))


def validate_internal_links(config: SiteConfig) -> None:
    """Fail the build for any missing internal target, including encoded heading fragments."""
    pages = {
        page.relative_to(config.output_dir).as_posix(): _PageLinks(page.read_text(encoding="utf-8"))
        for page in config.output_dir.rglob("*.html")
    }
    errors: set[str] = set()
    for source, page in pages.items():
        for link in page.links:
            target = _internal_target(link, source, config)
            if target is None:
                continue
            relative, fragment = target
            path = config.output_dir / relative
            if not path.is_relative_to(config.output_dir) or not path.is_file():
                errors.add(f"{source}: missing internal target {link}")
            elif fragment and relative in pages and fragment not in pages[relative].anchors:
                errors.add(f"{source}: missing internal anchor {link}")
    if errors:
        message = "Broken internal site links:\n" + "\n".join(sorted(errors))
        raise ValueError(message)
