"""Build the news digest: fetch free RSS/Atom feeds, rank, render one HTML page.

Standard library only. Usage:

    python news/build_digest.py                 # fetch feeds, write news/site/
    python news/build_digest.py --out DIR       # write somewhere else
    python news/build_digest.py --fixtures DIR  # read <topic>__<n>.xml files offline (tests)
"""

from __future__ import annotations

import argparse
import concurrent.futures as cf
import email.utils
import html
import json
import re
import sys
import tomllib
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
UA = "Mozilla/5.0 (compatible; DailyDigest/1.0; personal RSS reader)"
NOW = datetime.now(timezone.utc)

STOP = set(
    """a an the and or but of to in on at for from by with as is are was were be been
    has have had it its this that these those after before over under into about
    than then up down out off new says say said will would could can may might not
    no yes how why what who when where which amid more most just first last us u.s
    vs his her their they he she we you i our your live latest news update watch""".split()
)


# --------------------------------------------------------------------- fetching

def fetch(url: str, timeout: int = 20) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "*/*"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1].lower() if isinstance(tag, str) else ""


def child(el, *names):
    for c in el:
        if local(c.tag) in names:
            return c
    return None


def text_of(el) -> str:
    if el is None:
        return ""
    return "".join(el.itertext()).strip()


TAG_RE = re.compile(r"<[^>]+>")
WS_RE = re.compile(r"\s+")
IMG_RE = re.compile(r"""<img[^>]+src=["']([^"']+)["']""", re.I)


def clean_html(s: str, limit: int = 420) -> str:
    s = re.sub(r"(?is)<(script|style|figure|figcaption).*?</\1>", " ", s or "")
    s = html.unescape(TAG_RE.sub(" ", s))
    s = WS_RE.sub(" ", s).strip()
    # Feeds often append boilerplate like "Continue reading..." or "The post X appeared first on Y."
    s = re.sub(r"\s*(Continue reading\.*|Read more\.*|The post .* appeared first on .*)$", "", s, flags=re.I)
    if len(s) > limit:
        s = s[:limit].rsplit(" ", 1)[0].rstrip(",;:") + "…"
    return s


def parse_date(s: str) -> datetime | None:
    s = (s or "").strip()
    if not s:
        return None
    try:
        d = email.utils.parsedate_to_datetime(s)
    except (TypeError, ValueError):
        try:
            d = datetime.fromisoformat(s.replace("Z", "+00:00"))
        except ValueError:
            return None
    if d.tzinfo is None:
        d = d.replace(tzinfo=timezone.utc)
    return d.astimezone(timezone.utc)


def find_image(item) -> str:
    best, best_w = "", -1
    for el in item.iter():
        name = local(el.tag)
        url = el.get("url") or el.get("href") or ""
        if name in ("content", "thumbnail") and url:
            medium = (el.get("medium") or el.get("type") or "image").lower()
            if "image" in medium or name == "thumbnail" or url.lower().split("?")[0].endswith((".jpg", ".jpeg", ".png", ".webp")):
                w = int(el.get("width") or 0)
                if w > best_w:
                    best, best_w = url, w
        elif name == "enclosure" and url and (el.get("type") or "").startswith("image"):
            if best_w < 0:
                best, best_w = url, 0
        elif name == "link" and el.get("rel") == "enclosure" and (el.get("type") or "").startswith("image"):
            if best_w < 0:
                best, best_w = url, 0
    if not best:
        for el in item:
            if local(el.tag) in ("encoded", "description", "content", "summary"):
                m = IMG_RE.search(el.text or "")
                if m:
                    best = html.unescape(m.group(1))
                    break
    return best if best.startswith("http") else ""


def parse_feed(data: bytes, source: str) -> list[dict]:
    root = ET.fromstring(data)
    items = [el for el in root.iter() if local(el.tag) in ("item", "entry")]
    out = []
    for it in items:
        title = clean_html(text_of(child(it, "title")), 300)
        title = re.sub(r"^(\W*\s*)?(watch live|live updates?|live|watch)\s*[:|–-]\s*", "", title, flags=re.I)
        link = ""
        for c in it:
            if local(c.tag) == "link":
                href = c.get("href")
                if href and c.get("rel", "alternate") == "alternate":
                    link = href
                    break
                if not href and (c.text or "").strip():
                    link = c.text.strip()
                    break
        if not link:
            guid = child(it, "guid", "id")
            if guid is not None and (guid.text or "").startswith("http"):
                link = guid.text.strip()
        if not title or not link:
            continue
        summary = ""
        for el in (child(it, "description", "summary"), child(it, "encoded", "content")):
            if el is not None:
                summary = clean_html(text_of(el) if len(el) else (el.text or ""))
                if summary:  # some feeds put only an image in the description
                    break
        date = None
        for name in ("pubdate", "published", "updated", "date", "issued"):
            date = parse_date(text_of(child(it, name)))
            if date:
                break
        out.append({
            "title": title,
            "link": link,
            "summary": summary,
            "date": date,
            "image": find_image(it),
            "source": source,
        })
    return out


# ---------------------------------------------------------------------- ranking

def norm_link(u: str) -> str:
    p = urlsplit(u)
    return urlunsplit((p.scheme, p.netloc.lower().removeprefix("www."), p.path.rstrip("/"), "", ""))


def tokens(title: str) -> set[str]:
    words = re.findall(r"[a-z0-9][a-z0-9'’-]+", title.lower())
    return {w.strip("'’-").removesuffix("'s").removesuffix("’s") for w in words if w not in STOP and len(w) > 2}


def cluster(items: list[dict]) -> list[list[dict]]:
    """Group stories about the same event: headlines sharing enough distinctive words.

    Words found in many headlines (e.g. a president's name) are ignored, and each story is
    compared with a cluster's first headline only, so clusters can't snowball.
    """
    df: dict[str, int] = {}
    for it in items:
        for w in it["_tk"]:
            df[w] = df.get(w, 0) + 1
    common = max(5, int(len(items) * 0.03))
    clusters: list[dict] = []
    for it in items:
        tk = {w for w in it["_tk"] if df[w] <= common}
        best, best_score = None, 0.0
        if len(tk) >= 2:
            for c in clusters:
                shared = len(tk & c["tk"])
                if shared < 2:
                    continue
                score = shared / min(len(tk), len(c["tk"]))
                if (shared >= 3 and score >= 0.3) or score >= 0.5:
                    if score > best_score:
                        best, best_score = c, score
        if best is not None:
            best["items"].append(it)
        else:
            clusters.append({"items": [it], "tk": tk})
    return [c["items"] for c in clusters]


def recency_weight(d: datetime | None) -> float:
    if d is None:
        return 0.3
    hours = max(0.0, (NOW - d).total_seconds() / 3600)
    return 1.0 / (1.0 + hours / 8)


def matches(it: dict, words: list[str]) -> bool:
    hay = f"{it['title']} {it['summary']}".lower()
    return any(re.search(rf"\b{re.escape(w.lower())}", hay) for w in words)


# ------------------------------------------------------------- Kagi News briefing

KAGI = "https://kite.kagi.com/"


def kagi_briefing(cfg: dict, paywalled: list[str]) -> tuple[list[dict], list[dict]]:
    """Top multi-source stories from Kagi News (CC BY-NC 4.0, personal use with credit)."""
    from catalog import is_paywalled
    k = cfg.get("settings", {}).get("kagi", {})
    if not k.get("enabled"):
        return [], []
    health, stories = [], []
    try:
        index = json.loads(fetch(KAGI + "kite.json"))
    except Exception as e:
        return [{"topic": "briefing", "source": "Kagi News", "url": KAGI, "ok": False, "error": f"{type(e).__name__}: {e}"[:200]}], []
    cats = {c.get("name", "").lower(): c for c in index.get("categories", [])}
    print("Kagi News categories:", ", ".join(c.get("name", "") for c in index.get("categories", [])))
    for want in k.get("categories", []):
        c = cats.get(want.lower())
        if not c:
            health.append({"topic": "briefing", "source": f"Kagi: {want}", "url": KAGI, "ok": False, "error": "no such Kagi category"})
            continue
        url = KAGI + c["file"].lstrip("/")
        try:
            data = json.loads(fetch(url))
            clusters = data.get("clusters") or data.get("stories") or []
            n = 0
            for st in clusters:
                if n >= k.get("per_category", 4) or not st.get("title"):
                    continue
                pay = {d.get("name", "") for d in st.get("domains") or [] if d.get("isPaywalled")}
                arts, seen = [], set()
                for a in st.get("articles") or []:
                    link, dom = a.get("link", ""), a.get("domain", "")
                    if not link or dom in seen:
                        continue
                    seen.add(dom)
                    arts.append({"title": a.get("title", ""), "link": link, "source": dom,
                                 "paywalled": dom in pay or is_paywalled(link, paywalled)})
                arts.sort(key=lambda a: a["paywalled"])
                # Citation tags in Kagi's text look like [example.com#2]: the 2nd article from that site.
                cites: dict[str, str] = {}
                per_dom: dict[str, int] = {}
                for a in st.get("articles") or []:
                    dom = a.get("domain", "")
                    per_dom[dom] = per_dom.get(dom, 0) + 1
                    if a.get("link"):
                        cites[f"{dom}#{per_dom[dom]}"] = a["link"]
                img = (st.get("primary_image") or {}).get("url") or next((a.get("image") for a in st.get("articles") or [] if a.get("image")), "")
                stories.append({
                    "category": c.get("name", want), "title": st["title"], "emoji": st.get("emoji") or "",
                    "summary": st.get("short_summary") or "", "location": st.get("location") or "",
                    "points": [p for p in (st.get("talking_points") or [])][:6],
                    "perspectives": [{"text": p.get("text", ""), "sources": [s_.get("name", "") for s_ in p.get("sources") or []]}
                                     for p in (st.get("perspectives") or [])][:4],
                    "quote": st.get("quote") or "", "quote_author": st.get("quote_author") or "",
                    "image": img if str(img).startswith("http") else "",
                    "cites": cites, "sources": arts[:12], "source_count": st.get("unique_domains") or len(arts),
                })
                n += 1
            health.append({"topic": "briefing", "source": f"Kagi: {c.get('name', want)}", "url": url, "ok": True, "count": len(clusters)})
        except Exception as e:
            health.append({"topic": "briefing", "source": f"Kagi: {want}", "url": url, "ok": False, "error": f"{type(e).__name__}: {e}"[:200]})
    return health, stories


def resolve_topics(cfg: dict) -> None:
    """Expand `catalog = "Name"` topics and drop paywalled feeds."""
    from catalog import feeds_for, is_paywalled
    paywalled = cfg.get("settings", {}).get("paywalled_domains", [])
    for t in cfg["topic"]:
        feeds = list(t.get("feeds", []))
        if t.get("catalog"):
            feeds += feeds_for(t["catalog"], paywalled, t.get("catalog_max", 8))
        t["feeds"] = [f for f in feeds if not is_paywalled(f["url"], paywalled)]


# ------------------------------------------------------------------------ build

def collect(cfg: dict, fixtures: Path | None) -> tuple[list[dict], list[dict]]:
    jobs = []
    for t in cfg["topic"]:
        for i, f in enumerate(t["feeds"]):
            jobs.append((t, i, f))

    def run(job):
        t, i, f = job
        try:
            if fixtures:
                data = (fixtures / f"{t['id']}__{i}.xml").read_bytes()
            else:
                data = fetch(f["url"])
            items = parse_feed(data, f["name"])
            for it in items:
                it["topic"] = t["id"]
            return {"topic": t["id"], "source": f["name"], "url": f["url"], "ok": True, "count": len(items)}, items
        except Exception as e:  # one broken feed must never break the digest
            return {"topic": t["id"], "source": f["name"], "url": f["url"], "ok": False, "error": f"{type(e).__name__}: {e}"[:200]}, []

    health, all_items = [], []
    with cf.ThreadPoolExecutor(max_workers=12) as ex:
        for h, items in ex.map(run, jobs):
            health.append(h)
            all_items.extend(items)
    return health, all_items


def build(cfg: dict, health: list[dict], all_items: list[dict]) -> dict:
    s = cfg.get("settings", {})
    max_age = timedelta(hours=s.get("max_age_hours", 48))
    topics_cfg = {t["id"]: t for t in cfg["topic"]}

    # Filter, dedupe (same link or same headline across topics/feeds).
    seen_links, seen_titles, items = set(), set(), []
    for it in sorted(all_items, key=lambda x: x["date"] or datetime.min.replace(tzinfo=timezone.utc), reverse=True):
        if it["date"] and NOW - it["date"] > max_age:
            continue
        t = topics_cfg[it["topic"]]
        if t.get("include") and not matches(it, t["include"]):
            continue
        if t.get("exclude") and matches(it, t["exclude"]):
            continue
        nl, nt = norm_link(it["link"]), it["title"].lower().strip()
        if nl in seen_links or nt in seen_titles:
            continue
        seen_links.add(nl)
        seen_titles.add(nt)
        it["_tk"] = tokens(it["title"])
        items.append(it)

    # Clusters across everything: a story many outlets cover is a top story.
    clusters = cluster(items)
    for c in clusters:
        srcs = {i["source"] for i in c}
        lead = max(c, key=lambda i: (bool(i["image"]), len(i["summary"]), recency_weight(i["date"])))
        newest = max((i["date"] for i in c if i["date"]), default=None)
        score = len(srcs) * 2 + len(c) * 0.5 + 3 * recency_weight(newest)
        for i in c:
            i["_cluster"] = id(c)
            i["_score"] = score + recency_weight(i["date"]) * 2
            i["_lead"] = lead
            also = {}
            for o in sorted(c, key=lambda o: -recency_weight(o["date"])):
                if o["source"] != i["source"]:
                    also.setdefault(o["source"], o["link"])
            i["_also"] = sorted(also.items())

    def pack(it: dict) -> dict:
        return {
            "title": it["title"], "link": it["link"], "summary": it["summary"],
            "image": it["image"] or it["_lead"]["image"], "source": it["source"],
            "date": it["date"].isoformat() if it["date"] else None, "topic": it["topic"],
            "also": [{"source": s_, "link": l_} for s_, l_ in it["_also"][:6]],
        }

    top = []
    multi = sorted((c for c in clusters if len({i["source"] for i in c}) >= 2), key=lambda c: -c[0]["_score"])
    used = set()
    for c in multi[: s.get("top_stories", 8)]:
        lead = c[0]["_lead"]
        top.append(pack(lead))
        used.add(id(c))

    topics = []
    for t in cfg["topic"]:
        pool = [i for i in items if i["topic"] == t["id"] and i["_cluster"] not in used]
        # One story per cluster within a topic; prefer the lead version.
        best_per = {}
        for i in sorted(pool, key=lambda i: -i["_score"]):
            best_per.setdefault(i["_cluster"], i)
        chosen = sorted(best_per.values(), key=lambda i: -i["_score"])
        # Keep the mix varied: at most 4 stories from one outlet per topic.
        per_src, picked = {}, []
        for i in chosen:
            if per_src.get(i["source"], 0) >= 4:
                continue
            per_src[i["source"]] = per_src.get(i["source"], 0) + 1
            picked.append(pack(i))
            if len(picked) >= t.get("max", s.get("max_per_topic", 14)):
                break
        topics.append({"id": t["id"], "name": t["name"], "items": picked})

    return {
        "title": s.get("title", "The Daily Digest"),
        "generated": NOW.isoformat(),
        "refresh_url": s.get("refresh_url", ""),
        "top": top,
        "briefing": [],
        "topics": topics,
        "health": health,
        "count": len(items),
        "sources": sorted({h["source"] for h in health if h["ok"]}),
    }


def render(digest: dict, template: Path) -> str:
    data = json.dumps(digest, ensure_ascii=False).replace("</", "<\\/")
    page = template.read_text(encoding="utf-8")
    return page.replace("__TITLE__", html.escape(digest["title"])).replace("__DIGEST_JSON__", data)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--config", type=Path, default=HERE / "config.toml")
    ap.add_argument("--out", type=Path, default=HERE / "site")
    ap.add_argument("--fixtures", type=Path, help="read feeds from <topic>__<n>.xml files instead of the web")
    a = ap.parse_args()

    cfg = tomllib.loads(a.config.read_text(encoding="utf-8"))
    resolve_topics(cfg)
    health, raw = collect(cfg, a.fixtures)
    digest = build(cfg, health, raw)
    if not a.fixtures:
        k_health, digest["briefing"] = kagi_briefing(cfg, cfg.get("settings", {}).get("paywalled_domains", []))
        digest["health"] += k_health

    a.out.mkdir(parents=True, exist_ok=True)
    (a.out / "index.html").write_text(render(digest, HERE / "template.html"), encoding="utf-8")
    (a.out / "digest.json").write_text(json.dumps(digest, ensure_ascii=False, indent=1), encoding="utf-8")

    health = digest["health"]
    ok = sum(h["ok"] for h in health)
    print(f"feeds ok: {ok}/{len(health)}   stories: {digest['count']}   top stories: {len(digest['top'])}   briefing: {len(digest['briefing'])}")
    for h in health:
        flag = f"{h['count']:3d} items" if h["ok"] else f"FAILED  {h['error']}"
        print(f"  [{h['topic']:<8}] {h['source']:<18} {flag}")
    # Fail the build only if almost everything is down (then keep yesterday's page).
    return 0 if ok >= max(1, len(health) // 3) else 1


if __name__ == "__main__":
    sys.exit(main())
