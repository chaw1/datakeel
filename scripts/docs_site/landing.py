# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Render bilingual editorial landing pages with SoftwareApplication and FAQPage JSON-LD."""

from __future__ import annotations

import html
from collections import defaultdict
from typing import TYPE_CHECKING

from PIL import Image

from scripts.docs_site.content import landing_for
from scripts.docs_site.models import PageMeta
from scripts.docs_site.templates import doc_link, render_shell

if TYPE_CHECKING:
    from collections.abc import Sequence

    from scripts.docs_site.models import (
        DocEntry,
        LanguageCode,
        LocalizedLanding,
        PillarItem,
        SiteConfig,
    )


def _esc(value: str) -> str:
    return html.escape(value, quote=True)


def _render_cards(items: Sequence[PillarItem], config: SiteConfig) -> str:
    cards: list[str] = []
    for item in items:
        bullets = "".join(f"<li>{_esc(b)}</li>" for b in item.bullets)
        href = _esc(config.href(item.doc_href))
        cards.append(
            '<article class="sheet-card">'
            f'<div class="pillar-meta"><span class="pillar-index">{_esc(item.index)}</span>'
            f"<span>{_esc(item.eyebrow)}</span></div>"
            f"<h3>{_esc(item.title)}</h3><p>{_esc(item.summary)}</p>"
            f'<ul class="pillar-list">{bullets}</ul>'
            f'<a class="card-link" href="{href}">{_esc(item.doc_label)}</a>'
            "</article>"
        )
    return "".join(cards)


def _render_docs_grid(docs: Sequence[DocEntry], lang: LanguageCode, config: SiteConfig) -> str:
    by_section: dict[str, list[DocEntry]] = defaultdict(list)
    titles: dict[str, str] = {}
    preferred = {doc.url_path for doc in docs if doc.lang == lang}
    for doc in docs:
        if doc.url_path in {"docs/", "zh/docs/"}:
            continue
        if doc.lang != lang and doc.alternate_url in preferred:
            continue
        by_section[doc.section_id].append(doc)
        titles[doc.section_id] = doc.section_zh if lang == "zh" else doc.section_en

    cards: list[str] = []
    for section_id, items in by_section.items():
        links = "".join(doc_link(doc, lang, config) for doc in items[:6])
        cards.append(
            f'<div class="sheet-card"><h3>{_esc(titles[section_id])}</h3>'
            f'<ul class="doc-group-list">{links}</ul></div>'
        )
    return "".join(cards)


def _render_hero_section(copy: LocalizedLanding, config: SiteConfig) -> str:
    docs_href = _esc(config.href(copy.docs_href))
    tour_href = _esc(config.href(copy.tour_href))
    hero_img = _esc(config.href(copy.hero_img))
    with Image.open(config.output_dir / copy.hero_img) as image:
        width, height = image.size
    source = (
        f"git clone {config.repo_url}.git && cd datakeel"
        " && uv sync --locked && uv run datakeel demo"
    )
    return f"""<section class="hero hero-demo">
    <div class="hero-intro">
      <h1>{_esc(copy.h1)}</h1>
      <p class="hero-lead">{_esc(copy.lead)}</p>
      <div class="hero-actions">
        <a class="btn-primary" href="{docs_href}">{_esc(copy.cta_docs)}</a>
        <a class="btn-secondary" href="{tour_href}">{_esc(copy.cta_tour)}</a>
      </div>
      <div class="quickstart-card" id="{_esc(copy.qs_anchor)}">
        <div class="quickstart-bar">
          <code id="quickstart-code">uvx datakeel demo</code>
          <button type="button" class="copy-btn" data-copy-target="quickstart-code"
                  aria-live="polite" data-copied-label="{_esc(copy.copied_label)}"
                  >{_esc(copy.copy_label)}</button>
        </div>
        <details>
          <summary>{_esc(copy.qs_bar)}</summary>
          <p>Web UI · http://127.0.0.1:8765</p>
          <p>API · http://127.0.0.1:8765/api/docs</p>
          <pre><code>{_esc(source)}</code></pre>
          <a href="{_esc(config.repo_url)}">{_esc(copy.cta_github)}</a>
        </details>
      </div>
      <div class="hero-meta">
        <a href="{_esc(config.repo_url)}/releases/tag/v{_esc(config.version)}"
           >GitHub v{_esc(config.version)}</a>
        <a href="https://pypi.org/project/datakeel/">PyPI</a>
        <span>Apache-2.0</span><span>Python 3.12+</span>
      </div>
    </div>
    <figure class="proof-frame">
      <a href="{hero_img}">
        <img src="{hero_img}" alt="{_esc(copy.hero_caption)}"
             width="{width}" height="{height}" />
      </a>
      <figcaption>{_esc(copy.hero_caption)}</figcaption>
    </figure>
  </section>"""


def _render_visuals_and_compare(copy: LocalizedLanding, config: SiteConfig) -> str:
    compare_rows = "".join(
        f"<tr><td><strong>{_esc(row.capability)}</strong></td>"
        f"<td>{_esc(row.datakeel)}</td><td>{_esc(row.single_purpose)}</td></tr>"
        for row in copy.comparison
    )
    evidence_img = _esc(config.href(copy.evidence_img))
    arch_img = _esc(config.href("assets/images/architecture-overview.svg"))
    return f"""<section class="section" id="visuals">
    <div class="section-head">
      <span class="section-kicker">{_esc(copy.visual_kicker)}</span>
      <h2>{_esc(copy.visual_h2)}</h2>
    </div>
    <div class="visual-grid">
      <figure class="proof-frame">
        <a href="{evidence_img}">
          <img src="{evidence_img}" alt="{_esc(copy.visual_cap1)}" loading="lazy" />
        </a>
        <figcaption>{_esc(copy.visual_cap1)}</figcaption>
      </figure>
      <figure class="proof-frame">
        <img src="{arch_img}" alt="{_esc(copy.visual_cap2)}" loading="lazy" />
        <figcaption>{_esc(copy.visual_cap2)}</figcaption>
      </figure>
    </div>
  </section>
  <section class="section" id="compare">
    <div class="section-head">
      <span class="section-kicker">{_esc(copy.compare_kicker)}</span>
      <h2>{_esc(copy.compare_h2)}</h2>
      <p class="section-lead">{_esc(copy.compare_lead)}</p>
    </div>
    <div class="table-wrap">
      <table class="data-table">
        <thead><tr>
          <th>{_esc(copy.th_cap)}</th><th>{_esc(copy.th_dk)}</th><th>{_esc(copy.th_other)}</th>
        </tr></thead>
        <tbody>{compare_rows}</tbody>
      </table>
    </div>
  </section>"""


def _render_docs_and_faq(
    copy: LocalizedLanding,
    lang: LanguageCode,
    docs: Sequence[DocEntry],
    config: SiteConfig,
) -> str:
    faq_cards = "".join(
        f'<article class="faq-item"><h3>{_esc(item.question)}</h3>'
        f"<p>{_esc(item.answer)}</p></article>"
        for item in copy.faq
    )
    return f"""<section class="section" id="docs">
    <div class="section-head">
      <span class="section-kicker">{_esc(copy.docs_kicker)}</span>
      <h2>{_esc(copy.docs_h2)}</h2>
    </div>
    <div class="docs-grid">{_render_docs_grid(docs, lang, config)}</div>
  </section>
  <section class="section" id="faq">
    <div class="section-head">
      <span class="section-kicker">{_esc(copy.faq_kicker)}</span>
      <h2>{_esc(copy.faq_h2)}</h2>
    </div>
    <div class="faq-list">{faq_cards}</div>
  </section>"""


def _landing_json_ld(
    copy: LocalizedLanding,
    config: SiteConfig,
) -> tuple[dict[str, object], ...]:
    software_ld: dict[str, object] = {
        "@context": "https://schema.org",
        "@type": "SoftwareApplication",
        "name": "Datakeel",
        "applicationCategory": "DeveloperApplication",
        "operatingSystem": "Linux, macOS, Windows",
        "softwareVersion": config.version,
        "license": "https://www.apache.org/licenses/LICENSE-2.0",
        "url": config.absolute_url(copy.url_path),
        "codeRepository": config.repo_url,
        "description": copy.meta_desc,
        "offers": {"@type": "Offer", "price": "0", "priceCurrency": "USD"},
    }
    faq_ld: dict[str, object] = {
        "@context": "https://schema.org",
        "@type": "FAQPage",
        "mainEntity": [
            {
                "@type": "Question",
                "name": item.question,
                "acceptedAnswer": {"@type": "Answer", "text": item.answer},
            }
            for item in copy.faq
        ],
    }
    return (software_ld, faq_ld)


def render_landing_page(
    lang: LanguageCode,
    docs: Sequence[DocEntry],
    config: SiteConfig,
) -> str:
    """Render the English or Chinese landing page with rich SEO/GEO structured data."""
    copy = landing_for(lang)
    hero_html = _render_hero_section(copy, config)
    pillars_html = (
        '<section class="section" id="pillars"><div class="section-head">'
        f'<span class="section-kicker">{_esc(copy.pillars_kicker)}</span>'
        f"<h2>{_esc(copy.pillars_h2)}</h2>"
        f'<p class="section-lead">{_esc(copy.pillars_lead)}</p></div>'
        f'<div class="pillars-grid">{_render_cards(copy.pillars, config)}</div></section>'
    )
    showcase_html = (
        '<section class="section" id="v028"><div class="section-head">'
        f'<span class="section-kicker">{_esc(copy.showcase_kicker)}</span>'
        f"<h2>{_esc(copy.showcase_h2)}</h2>"
        f'<p class="section-lead">{_esc(copy.showcase_lead)}</p></div>'
        f'<div class="pillars-grid">{_render_cards(copy.showcase, config)}</div>'
        f'<pre class="showcase-commands"><code>{_esc(copy.showcase_commands)}</code></pre>'
        "</section>"
    )
    visuals_html = _render_visuals_and_compare(copy, config)
    docs_faq_html = _render_docs_and_faq(copy, lang, docs, config)
    body = (
        '<main id="site-content" class="container">\n'
        f"  {hero_html}\n  {pillars_html}\n  {showcase_html}\n"
        f"  {visuals_html}\n  {docs_faq_html}\n</main>"
    )
    meta = PageMeta(
        lang=lang,
        title=copy.page_title,
        description=copy.meta_desc,
        url_path=copy.url_path,
        alternate_url=copy.alt_url,
        switch_href=config.href(copy.alt_url),
        json_ld_blocks=_landing_json_ld(copy, config),
    )
    return render_shell(config, meta, body)
