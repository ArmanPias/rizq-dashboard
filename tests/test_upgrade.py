"""Tests for the Rizq Command Center upgrade:
- Expanded Creator & Brand fields + Estimated pricing
- Brands from Creators (row-2 header + Spending signal)
- Creator <-> Brand auto cross-linking (ignoring generic email noise)
- Weekly Calendar & Outreach Lab A/B analytics
- Free ($0) YouTube RSS Track Creator ON/OFF + parsing
"""
from datetime import date, datetime
from zoneinfo import ZoneInfo

from app import config, report
from app.adapters import sheets, youtube_rss

TZ = ZoneInfo("America/New_York")
NOW = datetime(2026, 12, 19, 14, 0, tzinfo=TZ)


def _sample_cache():
    creators_rows = [
        [
            "Display name", "Subscribers", "Avg views", "Status", "Priority",
            "Qualification Score", "Outreach Inbox", "Email", "Touch #",
            "Last Email Date", "Next Follow-up Date", "Follow-up", "Do-Not-Contact",
            "Notes / last reply", "Truth status", "YouTube channel link", "YouTube channel ID",
            "Engaged Avg Views", "Engagement", "Upload pace", "Days since upload",
            "Trend", "Stability", "Avg duration", "Lifetime views",
            "Niche", "Content sub-niche", "Bio niche", "Bio niche tags",
            "Promo categories", "Promoted brands", "Country", "Top Audience Countries",
            "Video email", "Alt emails", "IMA display name", "Instagram", "Facebook",
            "Channel tag", "Channel bio", "Managed", "Decision Maker", "Deliverable",
            "Media KIT", "Tier", "Source", "Date added", "ClickUp Task ID",
            "Est. avg views (course method)", "Est. creator price, integration (estimate)",
            "Est. brand quote, integration (estimate)", "Pricing estimate notes",
        ],
        [
            "Danny Lee", "28.9K", "48.8K", "Contacted", "P1",
            "85", "arman@rizqcreation.us", "danny@example.com", "1",
            "2026-12-16", "2026-12-19", "Due today", "",
            "Great auto channel", "Cross-checked", "Danny Lee - YouTube", "UCznsYzZZGJLsGu2KFSRXwAQ",
            "50K", "4.26%", "1x/mo", "13",
            "+39.9% Growth", "HIGH", "37m 58s", "1.2M",
            "Automotive", "Car builds", "Automotive", "Automotive, DIY",
            "Dashcams", "@redtigercam.com, test@example.com, Olsa Tools x3", "US", "US, CA",
            "", "", "Danny Lee", "@dannylee", "",
            "https://www.youtube.com/@realdannylee", "Car enthusiast", "No", "Self", "Integration",
            "", "Micro", "ClickUp", "2026-12-08", "",
            "47,500", "$480–$950", "$950–$1,420", "ESTIMATE ONLY, not a quoted rate.",
        ],
    ]
    brands_rows = [
        [
            "Brand", "Website", "Category", "Products", "Creators fit", "Universal",
            "Why qualified", "Best contact", "Best contact title", "Priority",
            "Public email / route", "Sponsored creators", "Category group",
            "Outreach status (best)", "Creators worked with", "Video links", "Outreach rank",
        ],
        [
            "REDTIGER", "redtigercam.com", "Dash cams", "4K dash cams", "Automotive, DIY", "No",
            "Active YouTube sponsor", "Jane Doe", "Partnerships Manager", "P1",
            "partners@redtigercam.com", "Danny Lee", "Vehicle, dashcams & car care",
            "#REF!", "Danny Lee", "https://youtube.com/watch?v=abc", "10 - Tier 1",
        ],
        [
            "Olsa Tools", "olsatools.com", "Hand tools", "Tool organizers", "Mechanic, Construction", "No",
            "Own sponsorship program", "James Rogers", "Marketing Manager", "P2",
            "support@olsatools.com", "None found", "Hand tools, storage & workshop",
            "#REF!", "", "", "60 - Tier 2",
        ],
    ]
    contacts_rows = [
        [
            "Brand", "Contact name", "Title", "Priority", "LinkedIn", "Email",
            "Route / notes", "Truth status", "Source", "Outreach Status",
            "Outreach Inbox", "Touch #", "Last Email Date", "Next Follow-up Date",
            "Follow-up", "Do-Not-Contact", "Notes / last reply",
        ],
        [
            "REDTIGER", "Jane Doe", "Partnerships Manager", "P1", "https://linkedin.com/in/janedoe",
            "jane@redtigercam.com", "Direct", "Cross-checked", "https://redtigercam.com",
            "Contacted", "pias@rizqcreation.us", "1", "2026-12-15", "2026-12-18",
            "Overdue", "", "",
        ],
        [
            "Olsa Tools", "James Rogers", "Marketing Manager", "P2", "", "",
            "Form", "Cross-checked", "https://olsatools.com",
            "Not started", "", "#REF!", "#REF!", "#REF!", "#REF!", "", "",
        ],
    ]
    bfc_rows = [
        ["BRAND", "", "", "", "CREATOR & VIDEO", "", "", "", "", "", "EVIDENCE"],
        [
            "Brand", "Website", "Category", "Product shown", "Creator", "Creator channel link",
            "Video title", "Video link", "Video date", "Timestamp", "Evidence type",
            "Repeat count (this creator)", "Spending signal", "Found by", "Date found",
            "Already in Brands tab?", "Rep status", "Rep name", "Rep title", "Rep email",
            "Rep LinkedIn", "Rep source URL", "Rep truth status", "Promoted to Brands (date)", "Notes",
        ],
        [
            "REDTIGER", "redtigercam.com", "Dash cams", "F7N Dash Cam", "Danny Lee",
            "https://www.youtube.com/@realdannylee", "Dash cam test", "https://youtube.com/watch?v=abc",
            "2026-12-01", "2:10", "Paid ad (spoken)", "3", "Strong", "Crew Manager", "2026-12-13",
            "Yes", "Promoted", "Jane Doe", "Partnerships Manager", "jane@redtigercam.com",
            "", "", "Cross-checked", "2026-12-14", "",
        ],
    ]
    log_rows = [
        ["Date", "Inbox", "Creator", "Creator ID", "Touch #", "Type", "Subject", "Gmail thread link", "Logged by", "CTA variant"],
        ["2026-12-16", "arman@rizqcreation.us", "Danny Lee", "c1", "1", "Initial", "Quick idea for Danny Lee", "", "Outreach", "A"],
        ["2026-12-17", "arman@rizqcreation.us", "Danny Lee", "c1", "", "Reply – interested", "Re: Quick idea for Danny Lee", "", "Outreach", ""],
        ["2026-12-17", "pias@rizqcreation.us", "Jane Doe", "b1", "1", "Initial", "Creator partners for REDTIGER", "", "Outreach", "B"],
    ]
    return {
        "at": "2026-12-19T14:00:00-05:00",
        "via": "snapshot",
        "sheets": {
            "creators": {
                "tabs": {
                    "creators": {"title": "Creators", "rows": creators_rows},
                    "log": {"title": "Outreach Log", "rows": log_rows},
                    "settings": {"title": "Settings", "rows": [
                        ["Daily cap per inbox", "35"],
                        ["Max touches per creator", "4"],
                        ["INBOXES", ""],
                        ["arman@rizqcreation.us", "35", "Primary"],
                        ["pias@rizqcreation.us", "35", "Secondary"],
                    ]},
                }
            },
            "brands": {
                "tabs": {
                    "brands": {"title": "Brands", "rows": brands_rows},
                    "contacts": {"title": "Contacts", "rows": contacts_rows},
                    "brands_from_creators": {"title": "Brands from Creators", "rows": bfc_rows},
                    "log": {"title": "Outreach Log", "rows": [log_rows[0]]},
                }
            },
        },
    }


def test_expanded_catalogs_pricing_and_cross_linking():
    cfg = config.load()
    p = sheets.build_payload(_sample_cache(), cfg, tz=TZ)
    assert len(p["creators_catalog"]) == 1
    assert len(p["brands_catalog"]) == 2

    c = p["creators_catalog"][0]
    assert c["name"] == "Danny Lee"
    assert c["vertical"] == "Automotive & Mechanics"
    assert c["channel_url"] == "https://www.youtube.com/@realdannylee"
    assert c["subscribers_num"] == 28900
    assert c["engagement_pct"] == 4.26
    assert c["pricing"]["estimated"] is True
    assert c["pricing"]["creator_price_est"] == "$480–$950"
    assert c["pricing"]["brand_quote_est"] == "$950–$1,420"

    # Cross-linked brands should include REDTIGER and Olsa Tools, and ignore test@example.com
    linked_names = [b["name"] for b in c["linked_brands"]]
    assert "REDTIGER" in linked_names
    assert "Olsa Tools" in linked_names
    assert not any("gmail" in n.lower() for n in linked_names)
    assert all(b["brand_id"] is not None for b in c["linked_brands"] if b["name"] in ("REDTIGER", "Olsa Tools"))

    redtiger = next(b for b in p["brands_catalog"] if b["name"] == "REDTIGER")
    olsa = next(b for b in p["brands_catalog"] if b["name"] == "Olsa Tools")
    assert redtiger["spending_signal"] == "Strong"
    assert redtiger["rep_readiness"] == "Verified P1"
    assert redtiger["outreach_status"] is None  # #REF! cleaned to None
    assert len(redtiger["reps"]) == 1 and redtiger["reps"][0]["email"] == "jane@redtigercam.com"
    assert any(cr["name"] == "Danny Lee" and cr["creator_id"] == c["id"] for cr in redtiger["linked_creators"])
    assert olsa["spending_signal"] is None  # Never fabricated when not in BFC
    assert olsa["rep_readiness"] == "Verified P2/P3"


def test_calendar_and_outreach_lab_extensions():
    cfg = config.load()
    p = sheets.build_payload(_sample_cache(), cfg, tz=TZ)
    r = report.compute({}, [], p, cfg, now=NOW)

    # Outreach Lab extensions
    lp = r["log_performance"]
    assert lp["overall"]["sends"] == 2
    assert lp["overall"]["replies"] == 1
    assert lp["overall"]["positive"] == 1
    assert len(lp["by_subject"]) == 2
    assert lp["by_subject"][0]["subject"] in ("Quick idea for Danny Lee", "Creator partners for REDTIGER")
    split = {x["inbox"]: x for x in lp["inbox_split"]}
    assert split["arman@rizqcreation.us"]["sends"] == 1
    assert split["arman@rizqcreation.us"]["share_pct"] == 50.0
    assert split["pias@rizqcreation.us"]["sends"] == 1
    assert len(lp["followup_trends"]) == 1
    assert lp["followup_trends"][0]["label"] == "Touch 1"
    assert all(x["too_early"] is True for x in lp["by_cta"])

    # Weekly calendar
    wc = r["weekly_calendar"]
    assert len(wc["days"]) == 14
    assert wc["totals"]["emailed_this_week"] == 2
    assert wc["totals"]["due_today"] == 1
    assert wc["totals"]["overdue"] == 1
    assert r["overview_rings"]["verified_brands"] == 2
    assert r["overview_rings"]["strong_signal_brands"] == 1


SAMPLE_RSS = """<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns:yt="http://www.youtube.com/xml/schemas/2015"
      xmlns:media="http://search.yahoo.com/mrss/"
      xmlns="http://www.w3.org/2005/Atom">
  <title>Danny Lee</title>
  <entry>
    <yt:videoId>vid1</yt:videoId>
    <title>Installing 4K Dash Cam</title>
    <link rel="alternate" href="https://www.youtube.com/watch?v=vid1"/>
    <published>2026-12-15T15:00:00+00:00</published>
    <media:group>
      <media:description>Sponsored by REDTIGER! Use code DANNY10 at https://redtigercam.com/danny and follow on https://instagram.com/danny</media:description>
      <media:community><media:statistics views="60000"/></media:community>
    </media:group>
  </entry>
  <entry>
    <yt:videoId>vid2</yt:videoId>
    <title>Garage Tool Tour</title>
    <link rel="alternate" href="https://www.youtube.com/watch?v=vid2"/>
    <published>2026-12-08T15:00:00+00:00</published>
    <media:group>
      <media:description>Tools from https://olsatools.com/shop</media:description>
      <media:community><media:statistics views="40000"/></media:community>
    </media:group>
  </entry>
  <entry>
    <yt:videoId>vid3</yt:videoId>
    <title>Winter Brake Job</title>
    <link rel="alternate" href="https://www.youtube.com/watch?v=vid3"/>
    <published>2026-12-01T15:00:00+00:00</published>
    <media:group>
      <media:description>No sponsors today</media:description>
      <media:community><media:statistics views="35000"/></media:community>
    </media:group>
  </entry>
  <entry>
    <yt:videoId>vid4</yt:videoId>
    <title>Shop Heater Install</title>
    <link rel="alternate" href="https://www.youtube.com/watch?v=vid4"/>
    <published>2026-11-24T15:00:00+00:00</published>
    <media:group>
      <media:description>Thanks to our partner https://vevor.com</media:description>
      <media:community><media:statistics views="25000"/></media:community>
    </media:group>
  </entry>
</feed>
"""


def test_youtube_rss_parse_and_track_toggle(tmp_path):
    store = tmp_path / "tracked-creators.json"
    e = youtube_rss.toggle_track("creator:2", tracked=True, channel_id="UCtest123", name="Danny Lee", path=store)
    assert e["tracked"] is True

    ref = youtube_rss.refresh_creator("creator:2", path=store, fetcher=lambda cid: SAMPLE_RSS)
    assert ref["error"] is None
    snap = ref["snapshot"]
    assert snap["video_count"] == 4
    assert snap["avg_recent_views"] == 40000
    assert snap["upload_pace_days"] == 7.0
    assert snap["views_trend_pct"] == 66.7  # newer avg 50k vs older avg 30k
    assert "redtigercam.com" in snap["sponsor_domains"]
    assert "instagram.com" not in snap["sponsor_domains"]
    assert len(snap["videos"][0]["sponsor_mentions"]) == 1

    # Weekly stale check skips just-refreshed creator
    res_skip = youtube_rss.refresh_all_tracked(stale_only=True, stale_days=7, path=store, fetcher=lambda cid: SAMPLE_RSS)
    assert res_skip["skipped"] == ["creator:2"]
    assert res_skip["refreshed"] == []

    # Toggle OFF
    e2 = youtube_rss.toggle_track("creator:2", tracked=False, path=store)
    assert e2["tracked"] is False


def test_local_creator_quotes_and_rss_likes(tmp_path):
    from app.adapters import quotes, youtube_rss

    qfile = tmp_path / "creator-quotes.json"
    entry = quotes.upsert_quote(
        creator_id="creator:1",
        actual_creator_quote=1200,
        brand_quote=1800,
        final_locked_quote=1700,
        locked=True,
        notes="60s mid-roll + pinned link",
        path=qfile,
    )
    assert entry["actual_creator_quote"] == 1200.0
    assert entry["brand_quote"] == 1800.0
    assert entry["final_locked_quote"] == 1700.0
    assert entry["locked"] is True
    assert entry["margin_dollars"] == 500.0
    assert entry["margin_pct"] == 29.4
    loaded = quotes.load_quotes(path=qfile)
    assert loaded["quotes"]["creator:1"]["final_locked_quote"] == 1700.0

    xml = """<?xml version="1.0" encoding="UTF-8"?>
    <feed xmlns:yt="http://www.youtube.com/xml/schemas/2015"
          xmlns:media="http://search.yahoo.com/mrss/"
          xmlns="http://www.w3.org/2005/Atom">
      <title>Test Trade Channel</title>
      <entry>
        <yt:videoId>vid1</yt:videoId>
        <title>Big Engine Build</title>
        <link rel="alternate" href="https://www.youtube.com/watch?v=vid1"/>
        <published>2026-12-18T12:00:00+00:00</published>
        <media:group>
          <media:description>Sponsored by https://olsatools.com</media:description>
          <media:community>
            <media:starRating count="2450" average="4.9"/>
            <media:statistics views="82000"/>
          </media:community>
        </media:group>
      </entry>
      <entry>
        <yt:videoId>vid2</yt:videoId>
        <title>Shop Tour</title>
        <link rel="alternate" href="https://www.youtube.com/watch?v=vid2"/>
        <published>2026-12-10T12:00:00+00:00</published>
        <media:group>
          <media:description>Quick tour</media:description>
          <media:community>
            <media:starRating count="980" average="4.8"/>
            <media:statistics views="34000"/>
          </media:community>
        </media:group>
      </entry>
    </feed>"""
    parsed = youtube_rss.parse_rss_xml(xml)
    assert parsed["best_recent_video"]["views"] == 82000
    assert parsed["best_recent_video"]["likes"] == 2450
    assert parsed["view_series"][-1]["likes"] == 2450
