"""Free ($0) YouTube Creator tracking via public YouTube RSS feeds.

Uses only Python stdlib (urllib + xml.etree.ElementTree) against:
  https://www.youtube.com/feeds/videos.xml?channel_id=<UC...>

YouTube's public Atom RSS feed includes the 15 most recent uploads, publish timestamps,
video links, full descriptions (<media:description>), and public view counts
(<media:statistics views="...">) with zero API keys and $0 cost.

Tracked flags and snapshots are stored locally in data-cache/tracked-creators.json.
"""
from __future__ import annotations

import json
import os
import re
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlparse

from ..config import CACHE_DIR

TRACKED_FILE = CACHE_DIR / "tracked-creators.json"
RSS_URL = "https://www.youtube.com/feeds/videos.xml?channel_id={channel_id}"
USER_AGENT = "Mozilla/5.0 (compatible; RizqCommandCenter/1.0)"

_NS = {
    "atom": "http://www.w3.org/2005/Atom",
    "yt": "http://www.youtube.com/xml/schemas/2015",
    "media": "http://search.yahoo.com/mrss/",
}

_SOCIAL_DOMAINS = {
    "youtube.com", "youtu.be", "instagram.com", "facebook.com", "fb.com",
    "twitter.com", "x.com", "tiktok.com", "twitch.tv", "discord.gg", "discord.com",
    "patreon.com", "linktr.ee", "beacons.ai", "bit.ly", "goo.gl", "amzn.to",
    "amazon.com", "snapchat.com", "reddit.com", "linkedin.com", "pinterest.com",
    "spotify.com", "apple.com", "music.apple.com", "soundcloud.com",
}

_SPONSOR_RE = re.compile(
    r"(?:sponsored\s+by|brought\s+to\s+you\s+by|thanks\s+to|partnered\s+with|use\s+(?:my\s+)?(?:promo\s+)?code|discount\s+code|coupon\s+code|check\s+out\s+our\s+sponsor)",
    re.IGNORECASE,
)
_URL_RE = re.compile(r'https?://[^\s<>"\')\]}]+', re.IGNORECASE)


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def load_tracked(path: Path | None = None) -> dict:
    p = path or TRACKED_FILE
    try:
        data = json.loads(p.read_text())
        if isinstance(data, dict) and isinstance(data.get("creators"), dict):
            return data
    except Exception:
        pass
    return {"updated_at": None, "creators": {}}


def save_tracked(data: dict, path: Path | None = None) -> dict:
    p = path or TRACKED_FILE
    p.parent.mkdir(parents=True, exist_ok=True)
    data["updated_at"] = _now_iso()
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2))
    os.replace(tmp, p)
    return data


def _domain_of(url: str) -> str:
    try:
        host = (urlparse(url).netloc or "").lower()
        if host.startswith("www."):
            host = host[4:]
        return host
    except Exception:
        return ""


def extract_sponsor_mentions(description: str) -> dict:
    """Pull sponsor cue lines and non-social brand domains from a video description."""
    if not description:
        return {"mentions": [], "links": []}
    mentions: list[str] = []
    links: list[str] = []
    seen_m: set[str] = set()
    seen_d: set[str] = set()

    for raw_line in description.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        if _SPONSOR_RE.search(line):
            clean = re.sub(r"\s+", " ", line)[:160]
            key = clean.lower()
            if key not in seen_m:
                seen_m.add(key)
                mentions.append(clean)
        for u in _URL_RE.findall(line):
            u = u.rstrip(".,;:!?")
            dom = _domain_of(u)
            if not dom or dom in _SOCIAL_DOMAINS or any(dom.endswith("." + s) for s in _SOCIAL_DOMAINS):
                continue
            if dom not in seen_d:
                seen_d.add(dom)
                links.append({"domain": dom, "url": u})
                if len(links) >= 8:
                    break
    return {"mentions": mentions[:5], "links": links[:8]}


def parse_rss_xml(xml_text: str) -> dict:
    """Parse a YouTube channel Atom RSS feed into structured videos + computed trend metrics."""
    root = ET.fromstring(xml_text)
    feed_title = (root.findtext("atom:title", default="", namespaces=_NS) or "").strip()
    videos: list[dict] = []

    for entry in root.findall("atom:entry", _NS):
        vid = (entry.findtext("yt:videoId", default="", namespaces=_NS) or "").strip()
        title = (entry.findtext("atom:title", default="", namespaces=_NS) or "").strip()
        published = (entry.findtext("atom:published", default="", namespaces=_NS) or "").strip()
        link_el = entry.find("atom:link[@rel='alternate']", _NS)
        link = link_el.attrib.get("href", "") if link_el is not None else (f"https://www.youtube.com/watch?v={vid}" if vid else "")

        group = entry.find("media:group", _NS)
        desc = ""
        views = None
        likes = None
        if group is not None:
            desc = (group.findtext("media:description", default="", namespaces=_NS) or "").strip()
            comm = group.find("media:community", _NS)
            if comm is not None:
                stats = comm.find("media:statistics", _NS)
                if stats is not None and stats.attrib.get("views"):
                    try:
                        views = int(stats.attrib["views"])
                    except ValueError:
                        views = None
                rating = comm.find("media:starRating", _NS)
                if rating is not None and rating.attrib.get("count"):
                    try:
                        likes = int(rating.attrib["count"])
                    except ValueError:
                        likes = None

        sp = extract_sponsor_mentions(desc)
        videos.append({
            "video_id": vid,
            "title": title,
            "link": link,
            "published": published,
            "views": views,
            "likes": likes,
            "description_excerpt": re.sub(r"\s+", " ", desc)[:220] if desc else "",
            "sponsor_mentions": sp["mentions"],
            "sponsor_links": sp["links"],
        })

    metrics = compute_rss_metrics(videos)
    return {
        "feed_title": feed_title,
        "video_count": len(videos),
        "videos": videos,
        **metrics,
    }


def compute_rss_metrics(videos: list[dict]) -> dict:
    """Compute recent avg views, upload pace (avg days between uploads), and view trend %."""
    view_vals = [v["views"] for v in videos if isinstance(v.get("views"), int)]
    avg_views = round(sum(view_vals) / len(view_vals)) if view_vals else None

    trend_pct = None
    if len(view_vals) >= 4:
        mid = len(view_vals) // 2
        newer = sum(view_vals[:mid]) / mid
        older = sum(view_vals[mid:]) / (len(view_vals) - mid)
        if older > 0:
            trend_pct = round(((newer - older) / older) * 100.0, 1)

    dates: list[datetime] = []
    for v in videos:
        p = v.get("published") or ""
        try:
            dates.append(datetime.fromisoformat(p.replace("Z", "+00:00")))
        except ValueError:
            pass
    dates.sort(reverse=True)
    pace_days = None
    if len(dates) >= 2:
        gaps = [(dates[i] - dates[i + 1]).total_seconds() / 86400.0 for i in range(len(dates) - 1)]
        gaps = [g for g in gaps if g >= 0]
        if gaps:
            pace_days = round(sum(gaps) / len(gaps), 1)

    all_sponsors: list[str] = []
    seen_s: set[str] = set()
    for v in videos:
        for l in v.get("sponsor_links") or []:
            d = l.get("domain")
            if d and d not in seen_s:
                seen_s.add(d)
                all_sponsors.append(d)

    best_vid = None
    with_views = [v for v in videos if isinstance(v.get("views"), int)]
    if with_views:
        top = max(with_views, key=lambda x: x["views"])
        best_vid = {
            "title": top["title"],
            "views": top["views"],
            "likes": top.get("likes"),
            "published": (top.get("published") or "")[:10],
            "link": top.get("link", ""),
        }

    return {
        "avg_recent_views": avg_views,
        "views_trend_pct": trend_pct,
        "upload_pace_days": pace_days,
        "latest_upload": dates[0].date().isoformat() if dates else None,
        "best_recent_video": best_vid,
        "sponsor_domains": all_sponsors[:12],
        "view_series": [
            {
                "title": v["title"][:70],
                "published": (v.get("published") or "")[:10],
                "views": v["views"],
                "likes": v.get("likes"),
                "link": v.get("link", ""),
            }
            for v in reversed(videos) if isinstance(v.get("views"), int)
        ],
    }


def _ssl_context():
    import ssl
    try:
        import certifi
        return ssl.create_default_context(cafile=certifi.where())
    except Exception:
        return ssl.create_default_context()


def fetch_rss_xml(channel_id: str, timeout: int = 12) -> str:
    url = RSS_URL.format(channel_id=channel_id.strip())
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout, context=_ssl_context()) as resp:
        return resp.read().decode("utf-8", errors="replace")


def toggle_track(
    creator_id: str,
    tracked: bool,
    channel_id: str | None = None,
    name: str | None = None,
    path: Path | None = None,
) -> dict:
    data = load_tracked(path)
    entry = dict(data["creators"].get(creator_id) or {})
    entry["tracked"] = bool(tracked)
    if channel_id:
        entry["channel_id"] = channel_id.strip()
    if name:
        entry["name"] = name.strip()
    entry["updated_at"] = _now_iso()
    data["creators"][creator_id] = entry
    save_tracked(data, path)
    return entry


def refresh_creator(
    creator_id: str,
    channel_id: str | None = None,
    name: str | None = None,
    path: Path | None = None,
    fetcher=None,
) -> dict:
    data = load_tracked(path)
    entry = dict(data["creators"].get(creator_id) or {"tracked": True})
    cid = (channel_id or entry.get("channel_id") or "").strip()
    if name:
        entry["name"] = name.strip()
    if cid:
        entry["channel_id"] = cid
    if not cid:
        entry["error"] = "Missing YouTube channel ID"
        data["creators"][creator_id] = entry
        save_tracked(data, path)
        return entry

    fn = fetcher or fetch_rss_xml
    try:
        xml_text = fn(cid)
        snap = parse_rss_xml(xml_text)
        entry["snapshot"] = snap
        entry["last_refreshed_at"] = _now_iso()
        entry["error"] = None
    except Exception as e:
        entry["error"] = str(e)[:240]
        entry["last_attempt_at"] = _now_iso()

    data["creators"][creator_id] = entry
    save_tracked(data, path)
    return entry


def is_stale(entry: dict, stale_days: int = 7) -> bool:
    ts = entry.get("last_refreshed_at")
    if not ts:
        return True
    try:
        dt = datetime.fromisoformat(ts.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return (datetime.now(timezone.utc) - dt) >= timedelta(days=stale_days)
    except Exception:
        return True


def refresh_all_tracked(
    creators_lookup: dict[str, dict] | None = None,
    stale_only: bool = False,
    stale_days: int = 7,
    path: Path | None = None,
    fetcher=None,
) -> dict:
    data = load_tracked(path)
    refreshed: list[str] = []
    skipped: list[str] = []
    errors: dict[str, str] = {}

    for cid_key, entry in list(data["creators"].items()):
        if not entry.get("tracked"):
            continue
        if stale_only and not is_stale(entry, stale_days=stale_days):
            skipped.append(cid_key)
            continue
        meta = (creators_lookup or {}).get(cid_key) or {}
        ch_id = entry.get("channel_id") or meta.get("channel_id")
        cname = entry.get("name") or meta.get("name")
        res = refresh_creator(cid_key, channel_id=ch_id, name=cname, path=path, fetcher=fetcher)
        if res.get("error"):
            errors[cid_key] = res["error"]
        else:
            refreshed.append(cid_key)

    return {
        "refreshed": refreshed,
        "skipped": skipped,
        "errors": errors,
        "tracked_count": sum(1 for e in load_tracked(path)["creators"].values() if e.get("tracked")),
    }
