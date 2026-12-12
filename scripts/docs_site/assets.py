# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Copy site images/static assets and generate Open Graph social preview PNGs."""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import TYPE_CHECKING
from urllib.parse import urlparse

from PIL import Image, ImageDraw, ImageFont

if TYPE_CHECKING:
    from scripts.docs_site.models import SiteConfig

_STATIC_DIR = Path(__file__).resolve().parent / "static"
_OG_WIDTH = 1200
_OG_HEIGHT = 630


def _load_font(size: int, *, bold: bool = False) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    candidates = (
        "/usr/share/fonts/truetype/dejavu/DejaVuSerif-Bold.ttf"
        if bold
        else "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
        if bold
        else "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/System/Library/Fonts/Supplemental/Georgia Bold.ttf"
        if bold
        else "/System/Library/Fonts/Supplemental/Arial.ttf",
        "/System/Library/Fonts/Helvetica.ttc",
    )
    for candidate in candidates:
        font_path = Path(candidate)
        if font_path.is_file():
            try:
                return ImageFont.truetype(str(font_path), size=size)
            except OSError:
                continue
    return ImageFont.load_default(size=size)


def _draw_logo_mark(draw: ImageDraw.ImageDraw, x: int, y: int) -> None:
    draw.rounded_rectangle((x, y, x + 48, y + 48), radius=10, fill="#E6EEFB", outline="#204FA3")
    for left, top, right, bottom in ((10, 22, 18, 40), (21, 9, 29, 40), (32, 7, 40, 29)):
        draw.rounded_rectangle(
            (x + left, y + top, x + right, y + bottom),
            radius=3,
            fill="#204FA3",
        )


def _paste_preview(canvas: Image.Image, draw: ImageDraw.ImageDraw, screenshot_path: Path) -> None:
    if not screenshot_path.is_file():
        return
    with Image.open(screenshot_path) as raw:
        shot = raw.convert("RGB")
        shot.thumbnail((470, 390))
        box_x = _OG_WIDTH - 84 - shot.width
        box_y = 112
        frame = (box_x - 8, box_y - 8, box_x + shot.width + 8, box_y + shot.height + 8)
        draw.rounded_rectangle(frame, radius=10, fill="#F7F7F4", outline="#ADB6C2", width=2)
        canvas.paste(shot, (box_x, box_y))


def _display_url(url: str) -> str:
    parsed = urlparse(url)
    path = parsed.path.rstrip("/")
    return f"{parsed.netloc}{path}" if parsed.netloc else url.rstrip("/")


def _copy_tree(source_dir: Path, destination_dir: Path) -> int:
    if not source_dir.is_dir():
        return 0
    copied = 0
    for source in sorted(source_dir.rglob("*")):
        if not source.is_file():
            continue
        target = destination_dir / source.relative_to(source_dir)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, target)
        copied += 1
    return copied


def _build_social_card(
    screenshot_path: Path,
    destination: Path,
    version: str,
    footer_line: str,
) -> None:
    canvas = Image.new("RGB", (_OG_WIDTH, _OG_HEIGHT), "#F7F7F4")
    draw = ImageDraw.Draw(canvas)
    draw.rectangle((0, 0, _OG_WIDTH, 10), fill="#204FA3")
    draw.rectangle((48, 44, _OG_WIDTH - 48, _OG_HEIGHT - 44), fill="#FFFEFB", outline="#DCDEDC")
    _draw_logo_mark(draw, 84, 84)

    headline_font = _load_font(34, bold=True)
    body_font = _load_font(22)
    mono_font = _load_font(18)

    draw.text((150, 86), "Datakeel", fill="#192331", font=_load_font(44, bold=True))
    draw.text((84, 166), "Verifiable data &", fill="#192331", font=headline_font)
    draw.text((84, 212), "controlled action plane", fill="#204FA3", font=headline_font)
    draw.text(
        (84, 276),
        "Delivery QA  |  Metrics  |  Governed Agents",
        fill="#58616B",
        font=body_font,
    )

    pills = (
        ("Apache-2.0", "#EBF0DF", "#246249"),
        (f"v{version}", "#E6EEFB", "#204FA3"),
        ("Human Sign-Off", "#F9E6E2", "#B83722"),
    )
    cursor_x = 84
    for label, bg, fg in pills:
        width = len(label) * 11 + 28
        draw.rounded_rectangle((cursor_x, 340, cursor_x + width, 378), radius=6, fill=bg)
        draw.text((cursor_x + 14, 348), label, fill=fg, font=mono_font)
        cursor_x += width + 12

    draw.text((84, 518), footer_line, fill="#58616B", font=mono_font)
    _paste_preview(canvas, draw, screenshot_path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(destination, format="PNG", optimize=True)


def copy_site_assets(config: SiteConfig) -> int:
    """Copy CSS, JS, favicon, docs images and samples, then generate social preview PNGs."""
    assets_dir = config.output_dir / "assets"
    assets_dir.mkdir(parents=True, exist_ok=True)
    copied = 0

    # Ship the same light and dark palette without adding a second stylesheet request.
    palette = config.repo_root / "web/src/styles/palette-pencil.css"
    styles = palette.read_text(encoding="utf-8") + (_STATIC_DIR / "site.css").read_text(
        encoding="utf-8"
    )
    (assets_dir / "site.css").write_text(styles, encoding="utf-8")
    shutil.copy2(_STATIC_DIR / "site.js", assets_dir / "site.js")
    copied += 2

    favicon = config.repo_root / "web/public/favicon.svg"
    if favicon.is_file():
        shutil.copy2(favicon, assets_dir / "favicon.svg")
        copied += 1

    copied += _copy_tree(config.repo_root / "docs/images", assets_dir / "images")
    copied += _copy_tree(config.repo_root / "docs/samples", assets_dir / "samples")

    footer_line = f"{_display_url(config.repo_url)}  |  {_display_url(config.normalized_base_url)}"
    _build_social_card(
        config.repo_root / "docs/images/dataset-delivery-en.png",
        assets_dir / "og-en.png",
        config.version,
        footer_line,
    )
    _build_social_card(
        config.repo_root / "docs/images/dataset-delivery-zh.png",
        assets_dir / "og-zh.png",
        config.version,
        footer_line,
    )
    return copied + 2
