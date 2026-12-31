# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Stdlib HTTPS helper for sticky pull-request comments from the Datakeel GitHub Action."""

from __future__ import annotations

import http.client
import json
import re
from http import HTTPStatus
from pathlib import Path
from typing import TYPE_CHECKING
from urllib.parse import urlsplit

if TYPE_CHECKING:
    from collections.abc import Mapping

    # Annotation-only: the Action's python3 may predate the 3.12 ``type`` statement.
    JsonItem = bool | int | float | str | list["JsonItem"] | dict[str, "JsonItem"] | None

MARKER = "<!-- datakeel-ci-report -->"
_REPO_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")


def _parse_json(text: str) -> JsonItem:
    loaded: JsonItem = json.loads(text)
    return loaded


def github_request(
    api_url: str,
    method: str,
    endpoint: str,
    auth_header: str,
    body: dict[str, JsonItem] | None = None,
) -> tuple[int, JsonItem]:
    """Perform one bounded stdlib HTTPS call against the GitHub REST API."""
    parts = urlsplit(api_url)
    if parts.scheme != "https" or not parts.hostname:
        message = f"GitHub API URL must use HTTPS: {api_url!r}"
        raise ValueError(message)
    headers = {
        "Accept": "application/vnd.github+json",
        "Authorization": f"Bearer {auth_header}",
        "User-Agent": "datakeel-github-action",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    encoded = json.dumps(body).encode("utf-8") if body is not None else None
    if encoded is not None:
        headers["Content-Type"] = "application/json"
    conn = http.client.HTTPSConnection(parts.hostname, parts.port or 443, timeout=30)
    try:
        conn.request(method, f"{parts.path.rstrip('/')}{endpoint}", body=encoded, headers=headers)
        response = conn.getresponse()
        raw = response.read().decode("utf-8")
        return response.status, _parse_json(raw) if raw.strip() else None
    finally:
        conn.close()


def _find_sticky_comment(comments: JsonItem) -> int | None:
    if not isinstance(comments, list):
        return None
    for item in comments:
        if not isinstance(item, dict):
            continue
        item_id = item.get("id")
        if (
            isinstance(item_id, int)
            and not isinstance(item_id, bool)
            and MARKER in str(item.get("body", ""))
        ):
            return item_id
    return None


def post_pr_comment(env: Mapping[str, str], markdown: str) -> bool:
    """Create or update one sticky PR comment using only stdlib HTTPS requests."""
    event_path = env.get("GITHUB_EVENT_PATH", "").strip()
    repository = env.get("GITHUB_REPOSITORY", "").strip()
    auth_secret = env.get("GH_API_AUTH", "").strip()
    if not (event_path and repository and auth_secret) or not _REPO_RE.fullmatch(repository):
        return False
    event_file = Path(event_path)
    if not event_file.is_file():
        return False
    event = _parse_json(event_file.read_text(encoding="utf-8"))
    pull = event.get("pull_request") if isinstance(event, dict) else None
    pr_number = pull.get("number") if isinstance(pull, dict) else None
    if not isinstance(pr_number, int) or isinstance(pr_number, bool):
        return False
    api_url = (
        env.get("GITHUB_API_URL", "https://api.github.com").strip() or "https://api.github.com"
    )
    body: dict[str, JsonItem] = {"body": f"{MARKER}\n{markdown}"}
    status, comments = github_request(
        api_url, "GET", f"/repos/{repository}/issues/{pr_number}/comments?per_page=100", auth_secret
    )
    if status != HTTPStatus.OK:
        message = f"GitHub comment lookup returned HTTP {status}"
        raise http.client.HTTPException(message)
    existing_id = _find_sticky_comment(comments)
    if existing_id is not None:
        status, _ = github_request(
            api_url,
            "PATCH",
            f"/repos/{repository}/issues/comments/{existing_id}",
            auth_secret,
            body,
        )
    else:
        status, _ = github_request(
            api_url, "POST", f"/repos/{repository}/issues/{pr_number}/comments", auth_secret, body
        )
    expected = HTTPStatus.OK if existing_id is not None else HTTPStatus.CREATED
    if status != expected:
        message = f"GitHub comment update returned HTTP {status}"
        raise http.client.HTTPException(message)
    return True
