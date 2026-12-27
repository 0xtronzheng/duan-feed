#!/usr/bin/env python3
"""Sync latest posts from Xueqiu user 1247347556 (大道无形我有型) to JSON."""

import argparse
from datetime import datetime, timedelta, timezone
import html
from html.parser import HTMLParser
import json
import os
import re
import sys
import time
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

USER_ID = "1247347556"
SCREEN_NAME = "大道无形我有型"
TIMELINE_URL = (
    f"https://www.xueqiu.com/v4/statuses/user_timeline.json?user_id={USER_ID}&type=10&page=1"
)
DETAIL_URL_TMPL = "https://api.xueqiu.com/statuses/show.json?id={sid}"
REFERER_URL = f"https://xueqiu.com/u/{USER_ID}"
USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)
CST = timezone(timedelta(hours=8))
REPLY_PREFIX_RE = re.compile(r"^回复\s*@[^:：\s]+\s*[:：]\s*")
WHITESPACE_RE = re.compile(r"\s+")


class _HTMLStripper(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=False)
        self.parts = []

    def handle_starttag(self, tag, attrs):
        if tag.lower() in ("br", "p", "div", "li"):
            self.parts.append(" ")

    def handle_endtag(self, tag):
        if tag.lower() in ("p", "div", "li", "blockquote"):
            self.parts.append(" ")

    def handle_data(self, data):
        self.parts.append(data)

    def handle_entityref(self, name):
        self.parts.append(html.unescape(f"&{name};"))

    def handle_charref(self, name):
        self.parts.append(html.unescape(f"&#{name};"))


def strip_html(raw):
    if not raw:
        return ""
    stripper = _HTMLStripper()
    stripper.feed(str(raw))
    stripper.close()
    text = html.unescape("".join(stripper.parts))
    return WHITESPACE_RE.sub(" ", text).strip()


def truncate(text, limit=120):
    text = text.strip()
    if len(text) <= limit:
        return text
    return text[:limit].rstrip() + "…"


def normalize_cookie(raw_cookie):
    cookie = (raw_cookie or "").strip()
    if not cookie:
        return ""
    if "=" not in cookie:
        return f"xq_a_token={cookie}"
    return cookie


def _format_timestamp(created_at):
    try:
        ms = int(created_at)
        dt = datetime.fromtimestamp(ms / 1000.0, tz=CST)
    except (TypeError, ValueError, OSError):
        dt = datetime.now(tz=CST)
    return dt.strftime("%Y-%m-%d"), dt.isoformat(timespec="seconds")


def _extract_qa(status):
    raw_text = status.get("text") or status.get("description") or ""
    cleaned = strip_html(raw_text)
    title = strip_html(status.get("title") or "")
    retweet = status.get("retweeted_status") or None

    q = ""
    a = cleaned

    if isinstance(retweet, dict):
        if "//@" in cleaned:
            head, tail = cleaned.split("//@", 1)
            a = REPLY_PREFIX_RE.sub("", head).strip()
            q = tail.strip()
        else:
            a = REPLY_PREFIX_RE.sub("", cleaned).strip()
            rt_text = strip_html(retweet.get("text") or retweet.get("description") or "")
            rt_user = (retweet.get("user") or {}).get("screen_name") or ""
            if rt_text and rt_user and not rt_text.startswith(f"@{rt_user}"):
                q = f"@{rt_user} {rt_text}"
            else:
                q = rt_text
    elif "//@" in cleaned:
        head, tail = cleaned.split("//@", 1)
        a = REPLY_PREFIX_RE.sub("", head).strip()
        q = tail.strip()
    else:
        if title and not a.startswith(title):
            a = f"【{title}】{a}" if a else f"【{title}】"

    if not a and title:
        a = f"【{title}】"

    return truncate(q, 120) if q else "", a


def parse_statuses(statuses, max_items=20):
    items = []
    for s in statuses:
        if not isinstance(s, dict):
            continue
        if s.get("mark") == 1:
            continue
        q, a = _extract_qa(s)
        if not a:
            continue

        sid = str(s.get("id") or "").strip()
        if not sid:
            continue
        target = str(s.get("target") or "").strip()
        if target.startswith("/"):
            url = f"https://xueqiu.com{target}"
        else:
            url = f"https://xueqiu.com/{USER_ID}/{sid}"

        date_str, time_str = _format_timestamp(s.get("created_at"))
        try:
            likes = int(s.get("like_count") or s.get("fav_count") or 0)
        except (TypeError, ValueError):
            likes = 0

        items.append(
            {
                "id": sid,
                "date": date_str,
                "time": time_str,
                "q": q,
                "a": a,
                "likes": max(0, likes),
                "url": url,
            }
        )
        if len(items) >= max_items:
            break
    return items


def _fetch_json(url, cookie, timeout=15):
    req = Request(
        url,
        headers={
            "Cookie": cookie,
            "Referer": REFERER_URL,
            "User-Agent": USER_AGENT,
            "Accept": "application/json, text/plain, */*",
            "X-Requested-With": "XMLHttpRequest",
        },
    )
    try:
        with urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
    except HTTPError as exc:
        if exc.code in (400, 401, 403):
            raise RuntimeError(
                f"Xueqiu returned HTTP {exc.code}. XUEQIU_COOKIE is likely invalid, expired, or blocked by WAF. "
                "Please refresh the XUEQIU_COOKIE repository secret."
            ) from None
        raise RuntimeError(f"Xueqiu HTTP error: {exc.code}") from None
    except URLError as exc:
        raise RuntimeError(f"Network error contacting Xueqiu: {exc.reason}") from None

    stripped = raw.lstrip()
    if not stripped.startswith("{"):
        raise RuntimeError(
            "Xueqiu returned a non-JSON response (likely WAF/login page). "
            "Please refresh the XUEQIU_COOKIE repository secret."
        )

    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        raise RuntimeError(
            "Failed to decode JSON from Xueqiu. Please refresh the XUEQIU_COOKIE repository secret."
        ) from None

    if isinstance(data, dict) and data.get("error_code") is not None:
        code = data.get("error_code")
        desc = data.get("error_description") or ""
        raise RuntimeError(
            f"Xueqiu API error (code={code}: {desc}). "
            "Please refresh the XUEQIU_COOKIE repository secret if this is an auth error."
        )
    return data


def _enrich_truncated(statuses, cookie, max_items):
    enriched = []
    checked = 0
    for s in statuses:
        if not isinstance(s, dict):
            continue
        if s.get("mark") == 1:
            continue
        checked += 1
        if s.get("truncated") is True and not s.get("legal_user_visible"):
            sid = s.get("id")
            if sid:
                time.sleep(0.5)
                try:
                    detail = _fetch_json(DETAIL_URL_TMPL.format(sid=sid), cookie)
                    merged = dict(s)
                    if detail.get("text"):
                        merged["text"] = detail["text"]
                    if detail.get("description"):
                        merged["description"] = detail["description"]
                    if isinstance(detail.get("retweeted_status"), dict):
                        merged["retweeted_status"] = detail["retweeted_status"]
                    s = merged
                except RuntimeError:
                    pass
        enriched.append(s)
        if checked >= max_items + 5:
            break
    return enriched


def main():
    parser = argparse.ArgumentParser(description="Sync Xueqiu latest posts to JSON.")
    parser.add_argument("--output", default="latest.json", help="Output JSON path")
    parser.add_argument("--max-items", type=int, default=20, help="Maximum posts to keep")
    args = parser.parse_args()

    cookie = normalize_cookie(os.environ.get("XUEQIU_COOKIE", ""))
    if not cookie:
        print(
            "ERROR: XUEQIU_COOKIE environment variable is not set. "
            "Add your Xueqiu browser Cookie as the XUEQIU_COOKIE GitHub Actions secret.",
            file=sys.stderr,
        )
        return 1

    try:
        timeline = _fetch_json(TIMELINE_URL, cookie)
    except RuntimeError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    statuses = timeline.get("statuses")
    if not isinstance(statuses, list):
        print("ERROR: Unexpected Xueqiu timeline payload (missing 'statuses' list).", file=sys.stderr)
        return 1

    enriched = _enrich_truncated(statuses, cookie, args.max_items)
    items = parse_statuses(enriched, max_items=args.max_items)
    if not items:
        print("ERROR: Parsed 0 posts from Xueqiu timeline; refusing to overwrite output.", file=sys.stderr)
        return 1

    payload = {
        "source": "xueqiu",
        "user_id": USER_ID,
        "screen_name": SCREEN_NAME,
        "updated_at": datetime.now(tz=CST).isoformat(timespec="seconds"),
        "items": items,
    }

    # Avoid unnecessary git churn if only updated_at changed.
    if os.path.isfile(args.output):
        try:
            existing = json.loads(open(args.output, "r", encoding="utf-8").read())
            if existing.get("items") == items:
                print(f"No content changes ({len(items)} items already up to date).")
                return 0
        except (OSError, ValueError):
            pass

    out_dir = os.path.dirname(os.path.abspath(args.output))
    os.makedirs(out_dir, exist_ok=True)
    with open(args.output, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)
        f.write("\n")

    print(f"Synced {len(items)} posts to {args.output} (latest date: {items[0]['date']}).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
