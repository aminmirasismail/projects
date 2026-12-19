"""Feed catalog: ready-made topic feed lists from two open-source projects stored in reference/.

- reference/kagi-kite/kite_feeds.json       Kagi News community feeds (MIT), ~225 categories
- reference/awesome-rss-feeds/**/*.opml     plenaryapp/awesome-rss-feeds (CC0), ~40 topics + countries

Usage:
    python news/catalog.py                 # list every category
    python news/catalog.py nba             # show matching categories with feeds, ready to paste

In config.toml, a topic can also pull feeds straight from here:  catalog = "NBA"
Known paywalled outlets (settings.paywalled_domains) are always left out.
"""

from __future__ import annotations

import json
import sys
import xml.etree.ElementTree as ET
from pathlib import Path
from urllib.parse import urlsplit

REF = Path(__file__).resolve().parent / "reference"


def domain(url: str) -> str:
    host = urlsplit(url).netloc.lower()
    for p in ("www.", "feeds.", "rss.", "feed."):
        host = host.removeprefix(p)
    return host


def is_paywalled(url: str, paywalled: list[str]) -> bool:
    host = urlsplit(url).netloc.lower()
    return any(host == d or host.endswith("." + d) for d in paywalled)


def load() -> dict[str, list[dict]]:
    """Category name -> [{name, url, ref}] from both reference projects."""
    cats: dict[str, list[dict]] = {}
    kite = REF / "kagi-kite" / "kite_feeds.json"
    if kite.exists():
        for name, v in json.loads(kite.read_text(encoding="utf-8")).items():
            feeds = [f if isinstance(f, str) else f.get("url", "") for f in v.get("feeds", [])]
            cats.setdefault(name, []).extend(
                {"name": domain(u), "url": u, "ref": "kite"} for u in feeds
                if u.startswith("http") and "reddit.com" not in u and "news.google.com" not in u
            )
    for opml in sorted((REF / "awesome-rss-feeds").rglob("*.opml")):
        if "without_category" in opml.parts:
            continue
        try:
            root = ET.parse(opml).getroot()
        except ET.ParseError:
            continue
        name = opml.stem
        for o in root.iter("outline"):
            u = o.get("xmlUrl")
            if u:
                cats.setdefault(name, []).append(
                    {"name": (o.get("title") or o.get("text") or "").strip() or domain(u), "url": u, "ref": "awesome"})
    # Drop duplicate URLs within a category.
    for name, feeds in cats.items():
        seen, out = set(), []
        for f in feeds:
            if f["url"] not in seen:
                seen.add(f["url"])
                out.append(f)
        cats[name] = out
    return cats


def find(cats: dict[str, list[dict]], query: str) -> list[str]:
    q = query.lower().strip()
    exact = [c for c in cats if c.lower() == q]
    return exact or [c for c in cats if q in c.lower()]


def feeds_for(name: str, paywalled: list[str], limit: int = 8) -> list[dict]:
    cats = load()
    hits = find(cats, name)
    if not hits:
        raise KeyError(f"no catalog category matches {name!r}; run: python news/catalog.py {name}")
    free = [f for f in cats[hits[0]] if not is_paywalled(f["url"], paywalled)]
    # One feed per outlet first, so a topic isn't eight feeds from the same site.
    first, rest, seen = [], [], set()
    for f in free:
        (rest if domain(f["url"]) in seen else first).append(f)
        seen.add(domain(f["url"]))
    return (first + rest)[:limit]


def main() -> None:
    import tomllib
    cfg = tomllib.loads((Path(__file__).parent / "config.toml").read_text(encoding="utf-8"))
    paywalled = cfg.get("settings", {}).get("paywalled_domains", [])
    cats = load()
    if len(sys.argv) < 2:
        for c in sorted(cats, key=str.lower):
            print(f"{len(cats[c]):4d}  {c}")
        print(f"\n{len(cats)} categories. Search one: python news/catalog.py <name>")
        return
    for c in find(cats, " ".join(sys.argv[1:])):
        free = [f for f in cats[c] if not is_paywalled(f["url"], paywalled)]
        print(f'\n# {c}  ({len(free)} free feeds; {len(cats[c]) - len(free)} paywalled left out)')
        print(f'catalog = "{c}"     # or pick feeds:')
        for f in free:
            print(f'  {{ name = {json.dumps(f["name"][:40])}, url = {json.dumps(f["url"])} }},')


if __name__ == "__main__":
    try:
        main()
    except BrokenPipeError:
        pass
