# News digest

A free, personal news digest, a bit like Apple News, built only from sources that are free to read.

- **Read it:** https://aminmirasismail.github.io/projects/ (works on phone; add it to your home screen).
- **Updates:** automatically four times a day (05:17, 11:17, 17:17, 23:17 UTC).
- **Update now:** tap "Refresh now ↻" on the page (or Actions → *News digest* → **Run workflow** on GitHub).
  The new page is live about a minute later.

## What it does

`build_digest.py` fetches the RSS/Atom feeds listed in `config.toml`, drops anything older than
48 hours, removes duplicates, and groups headlines that several outlets are covering into
**Top stories**. Each topic then gets a varied list (at most 4 stories per outlet). The page is
one self-contained file (`template.html` + the day's data): topic tabs, search, ☆ save for
later, and read stories dim. Saved and read marks stay on your device.

At the top, the **Briefing** carries Kagi News's daily multi-source stories: a summary, key
points and perspectives you read right in the page, plus links to the original reporting
(🔒 marks paywalled outlets; free ones are listed first).

Every story opens on the publisher's own site. All sources are free to read, so nothing is
paywalled. For outlets that *are* paywalled, the page footer lists the legal free routes
(library card, gift links, free newsletters).

## Change topics or sources

Edit `config.toml`. Each `[[topic]]` has a name and a list of feeds; `include` / `exclude`
keyword lists narrow a topic, e.g.

```toml
[[topic]]
id = "local"
name = "Chicago"
feeds = [ { name = "Block Club Chicago", url = "https://blockclubchicago.org/feed/" } ]
```

Or pull a ready-made topic from the feed catalog (261 categories from two open-source feed
lists, see `REFERENCES.md`). Paywalled outlets (`settings.paywalled_domains`) are left out:

```
python news/catalog.py              # list all categories
python news/catalog.py nba          # show one, with feeds ready to paste
```

```toml
[[topic]]
id = "nba"
name = "NBA"
catalog = "NBA"      # up to 8 feeds, one per outlet first (catalog_max to change)
```

Push the change; the workflow rebuilds the page. The footer's "Feed status" shows any feed
that failed.

## Files

| File | What it is |
|---|---|
| `config.toml` | topics, feeds, paywall blocklist, briefing settings |
| `build_digest.py` | fetches, ranks and renders the digest |
| `template.html` | the page design |
| `catalog.py` | searches the reference feed lists |
| `reference/` | snapshots of the open-source feed lists (see `REFERENCES.md`) |
| `../.github/workflows/news-digest.yml` | scheduled build + GitHub Pages deploy |

## Run locally

```
python news/build_digest.py          # writes news/site/index.html (Python 3.11+, no packages)
```
