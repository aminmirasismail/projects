# References

Open-source projects this digest learned from or uses, with what was taken from each.
Snapshots live in `reference/` so the digest never depends on another repo being online.

| Project | License | Used for | Snapshot |
|---|---|---|---|
| [kagisearch/kite-public](https://github.com/kagisearch/kite-public) (Kagi News) | MIT (code, feed list) | `kite_feeds.json`: ~225 community-curated topic feed lists, used by `catalog.py` and `catalog = "…"` topics. Its data model (stories as clusters of many outlets, paywalled-domain flags) shaped the Top stories and 🔒 marks. | `reference/kagi-kite/` at commit `f48c6cb` (2026-12-07) |
| Kagi News daily data, [kite.kagi.com/kite.json](https://kite.kagi.com/kite.json) | CC BY-NC 4.0 | The **Briefing** section: Kagi's daily multi-source summaries, key points, perspectives and source links. Fetched live at build time; credited on the page. Personal, non-commercial use only. | not stored (fetched daily) |
| [plenaryapp/awesome-rss-feeds](https://github.com/plenaryapp/awesome-rss-feeds) | CC0 1.0 | ~40 topic OPML lists and per-country news OPML lists, used by `catalog.py`. | `reference/awesome-rss-feeds/` at commit `9ab2482` (2026-10-05) |

## Updating the snapshots

```
git clone --depth 1 https://github.com/kagisearch/kite-public /tmp/kite
git clone --depth 1 https://github.com/plenaryapp/awesome-rss-feeds /tmp/arf
cp /tmp/kite/kite_feeds.json /tmp/kite/LICENSE news/reference/kagi-kite/
cp -r /tmp/arf/recommended /tmp/arf/countries /tmp/arf/LICENSE news/reference/awesome-rss-feeds/
```

Then update the commit ids in the table above.
