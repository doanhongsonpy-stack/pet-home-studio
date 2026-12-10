"""Composio & Facebook Graph API helper enforcing {page_id}_{post_id} and paginated page listing."""

from __future__ import annotations

import os
from typing import Any, Dict, List, Optional
from urllib.parse import urlencode

import requests

COMPOSIO_ACTION_URL = "https://backend.composio.dev/api/v2/actions/{action}/execute"
FB_GRAPH_BASE = "https://graph.facebook.com/v21.0"


def format_composite_post_id(page_id: str, post_id: str) -> str:
    """Mandatory Facebook Guard: return '{page_id}_{post_id}' without double-prefixing."""
    pid = str(page_id).strip()
    poid = str(post_id).strip()
    if not pid:
        return poid
    if poid.startswith(f"{pid}_"):
        return poid
    return f"{pid}_{poid}"


def build_utm_article_url(article_url: str, utm_source: str, campaign: str) -> str:
    sep = "&" if "?" in article_url else "?"
    qs = urlencode(
        {
            "utm_source": utm_source,
            "utm_medium": "facebook_comment",
            "utm_campaign": campaign,
        }
    )
    return f"{article_url}{sep}{qs}"


class ComposioFacebookClient:
    def __init__(self) -> None:
        self.api_key = os.environ.get("COMPOSIO_API_KEY", "").strip()
        self.entity_id = os.environ.get("COMPOSIO_ENTITY_ID", "default").strip()
        self.connected_account_id = os.environ.get("COMPOSIO_FB_CONNECTION_ID", "").strip()

    def is_configured(self) -> bool:
        return bool(self.api_key)

    def execute_action(self, action_name: str, params: Dict[str, Any]) -> Dict[str, Any]:
        if not self.api_key:
            raise RuntimeError("COMPOSIO_API_KEY is missing from environment.")
        headers = {
            "x-api-key": self.api_key,
            "Content-Type": "application/json",
        }
        body: Dict[str, Any] = {
            "entityId": self.entity_id,
            "input": params,
        }
        if self.connected_account_id:
            body["connectedAccountId"] = self.connected_account_id

        resp = requests.post(
            COMPOSIO_ACTION_URL.format(action=action_name),
            headers=headers,
            json=body,
            timeout=60,
        )
        resp.raise_for_status()
        return resp.json()

    def list_managed_pages_paginated(self) -> List[Dict[str, Any]]:
        """Mandatory Guard: call FACEBOOK_LIST_MANAGED_PAGES with limit=100 + after_cursor loop."""
        pages: List[Dict[str, Any]] = []
        after_cursor: Optional[str] = None

        while True:
            params: Dict[str, Any] = {"limit": 100}
            if after_cursor:
                params["after_cursor"] = after_cursor

            res = self.execute_action("FACEBOOK_LIST_MANAGED_PAGES", params)
            data = res.get("data", res)
            batch = data.get("data") or data.get("pages") or []
            pages.extend(batch)

            paging = data.get("paging", {})
            cursors = paging.get("cursors", {})
            next_cursor = cursors.get("after") or data.get("next_cursor")
            has_next = bool(paging.get("next")) or bool(next_cursor)
            if not batch or not has_next or next_cursor == after_cursor:
                break
            after_cursor = next_cursor

        return pages

    def post_first_comment_utm(
        self, page_id: str, post_id: str, message: str
    ) -> Dict[str, Any]:
        """Post first comment using composite '{page_id}_{post_id}' so Author badge & blue card render."""
        composite_id = format_composite_post_id(page_id, post_id)
        return self.execute_action(
            "FACEBOOK_CREATE_COMMENT",
            {
                "object_id": composite_id,
                "page_id": page_id,
                "message": message,
            },
        )

    def reply_to_comment_as_page(
        self, page_id: str, comment_id: str, message: str
    ) -> Dict[str, Any]:
        return self.execute_action(
            "FACEBOOK_CREATE_COMMENT",
            {
                "object_id": comment_id,
                "page_id": page_id,
                "message": message,
            },
        )

    def upload_reel(
        self, page_id: str, video_url_or_path: str, description: str
    ) -> Dict[str, Any]:
        return self.execute_action(
            "FACEBOOK_UPLOAD_VIDEO",
            {
                "page_id": page_id,
                "file_url": video_url_or_path,
                "description": description,
                "published": True,
            },
        )

    def publish_photo_post(
        self, page_id: str, image_url: str, caption: str
    ) -> Dict[str, Any]:
        return self.execute_action(
            "FACEBOOK_CREATE_PHOTO_POST",
            {
                "page_id": page_id,
                "url": image_url,
                "caption": caption,
            },
        )


def unlock_page_website_graph_api(
    page_id: str, page_access_token: str, website_url: str
) -> bool:
    """Unlock Page website field via Meta Graph API once 7-day clean warmup completes."""
    if not page_id or not page_access_token:
        return False
    try:
        resp = requests.post(
            f"{FB_GRAPH_BASE}/{page_id}",
            data={"website": website_url, "access_token": page_access_token},
            timeout=20,
        )
        resp.raise_for_status()
        return bool(resp.json().get("success", True))
    except Exception as exc:
        print(f"[composio_fb] Graph API website unlock failed for {page_id}: {exc}")
        return False
