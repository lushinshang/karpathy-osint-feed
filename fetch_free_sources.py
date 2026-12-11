import os
import re
import json
import hashlib
import requests
import feedparser
from bs4 import BeautifulSoup
import feed_store

SOURCES_FILE = "sources.json"
STATUS_FILE = "status.json"
USER_AGENT = "ai-osint-feed/2.0 (+https://github.com/lushinshang/karpathy-osint-feed)"
MAX_EXCERPT = 360


def clean_text(raw_html_or_text, max_len=MAX_EXCERPT):
    if not raw_html_or_text:
        return ""
    soup = BeautifulSoup(str(raw_html_or_text), "html.parser")
    text = re.sub(r"\s+", " ", soup.get_text(" ", strip=True)).strip()
    if len(text) > max_len:
        return text[:max_len].rstrip() + "..."
    return text


def fetch_hf_daily_papers(source_cfg, now_iso):
    endpoint = source_cfg.get("endpoint") or "https://huggingface.co/api/daily_papers?limit=15"
    res = requests.get(endpoint, headers={"User-Agent": USER_AGENT}, timeout=20)
    res.raise_for_status()
    rows = res.json()

    items = []
    for row in rows:
        paper = row.get("paper") or {}
        pid = str(paper.get("id") or "").strip()
        if not pid:
            continue
        title = clean_text(paper.get("title") or row.get("title") or pid, max_len=200)
        summary = clean_text(paper.get("summary") or row.get("summary") or "")
        authors = [a.get("name") for a in (paper.get("authors") or []) if a.get("name")][:5]
        published_iso = feed_store.parse_to_utc_iso(paper.get("publishedAt") or row.get("publishedAt"))
        upvotes = int(paper.get("upvotes") or row.get("upvotes") or 0)

        items.append({
            "id": f"hf-paper:{pid}",
            "source_id": "huggingface-daily-papers",
            "source_type": "paper",
            "source_name": "Hugging Face Daily Papers",
            "canonical_url": f"https://huggingface.co/papers/{pid}",
            "title": {"original": title, "original_lang": "en", "zh_tw": None},
            "summary": {"original": summary, "original_lang": "en", "zh_tw": None},
            "translation": {
                "method": None,
                "updated_at": None,
                "source_hash": feed_store.text_sha256(title + "\n" + summary),
            },
            "authors": authors or ["Hugging Face"],
            "avatar": "https://huggingface.co/front/assets/huggingface_logo-noborder.svg",
            "published_at": published_iso,
            "first_seen_at": now_iso,
            "last_seen_at": now_iso,
            "tags": ["paper", "huggingface"],
            "metrics": {"upvotes": upvotes},
            "source_metadata": {"paper_id": pid},
        })
    return items


def parse_int_safe(text):
    digits = re.sub(r"[^\d]", "", text or "")
    return int(digits) if digits else 0


def fetch_github_trending(source_cfg, now_iso):
    languages = source_cfg.get("languages") or ["python", "rust", "typescript"]
    by_repo = {}

    for lang in languages:
        url = f"https://github.com/trending/{lang}?since=daily"
        res = requests.get(url, headers={"User-Agent": USER_AGENT}, timeout=20)
        res.raise_for_status()
        soup = BeautifulSoup(res.text, "html.parser")

        for idx, row in enumerate(soup.select("article.Box-row")[:8], start=1):
            a_tag = row.select_one("h2 a")
            if not a_tag or not a_tag.get("href"):
                continue
            repo_path = a_tag["href"].strip("/")
            if "/" not in repo_path:
                continue

            desc_tag = row.select_one("p")
            desc = clean_text(desc_tag.get_text(" ", strip=True) if desc_tag else "")

            stars_today_tag = row.select_one("span.d-inline-block.float-sm-right")
            stars_today = parse_int_safe(stars_today_tag.get_text() if stars_today_tag else "")

            total_stars_tag = row.select_one(f"a[href='/{repo_path}/stargazers']")
            total_stars = parse_int_safe(total_stars_tag.get_text() if total_stars_tag else "")

            iid = f"github:{repo_path}"
            if iid in by_repo:
                if lang not in by_repo[iid]["tags"]:
                    by_repo[iid]["tags"].append(lang)
                by_repo[iid]["source_metadata"]["trending_languages"].append(lang)
                continue

            by_repo[iid] = {
                "id": iid,
                "source_id": "github-trending",
                "source_type": "repository",
                "source_name": "GitHub Trending",
                "canonical_url": f"https://github.com/{repo_path}",
                "title": {"original": repo_path, "original_lang": "en", "zh_tw": None},
                "summary": {"original": desc or "Trending GitHub repository", "original_lang": "en", "zh_tw": None},
                "translation": {
                    "method": None,
                    "updated_at": None,
                    "source_hash": feed_store.text_sha256(repo_path + "\n" + desc),
                },
                "authors": [repo_path.split("/")[0]],
                "avatar": "https://github.githubassets.com/favicons/favicon-dark.svg",
                "published_at": None,
                "first_seen_at": now_iso,
                "last_seen_at": now_iso,
                "tags": ["github", "trending", lang],
                "metrics": {"stars_today": stars_today, "total_stars": total_stars},
                "source_metadata": {
                    "repo": repo_path,
                    "trending_languages": [lang],
                    "snapshot_date": now_iso[:10],
                    "rank": idx,
                },
            }
    return list(by_repo.values())


def fetch_rss_blogs(source_cfg, now_iso):
    feeds = source_cfg.get("feeds") or []
    items = []
    errors = []

    for fcfg in feeds:
        fid = fcfg.get("id") or "rss"
        fname = fcfg.get("name") or fid
        furl = fcfg.get("url")
        if not furl:
            continue
        try:
            res = requests.get(furl, headers={"User-Agent": USER_AGENT}, timeout=20)
            res.raise_for_status()
            parsed = feedparser.parse(res.content[:2_000_000])

            for entry in (parsed.entries or [])[:6]:
                link = (entry.get("link") or "").strip()
                guid = str(entry.get("id") or link or entry.get("title") or "").strip()
                if not guid:
                    continue
                short_hash = hashlib.sha256(guid.encode("utf-8")).hexdigest()[:12]
                title = clean_text(entry.get("title") or "Untitled", max_len=200)
                raw_summary = entry.get("summary") or entry.get("description") or ""
                summary = clean_text(raw_summary)
                pub_iso = feed_store.parse_to_utc_iso(entry.get("published") or entry.get("updated"))
                author = clean_text(entry.get("author") or fname, max_len=80)

                items.append({
                    "id": f"rss:{fid}:{short_hash}",
                    "source_id": f"rss-{fid}",
                    "source_type": "article",
                    "source_name": fname,
                    "canonical_url": link or furl,
                    "title": {"original": title, "original_lang": "en", "zh_tw": None},
                    "summary": {"original": summary, "original_lang": "en", "zh_tw": None},
                    "translation": {
                        "method": None,
                        "updated_at": None,
                        "source_hash": feed_store.text_sha256(title + "\n" + summary),
                    },
                    "authors": [author],
                    "avatar": None,
                    "published_at": pub_iso,
                    "first_seen_at": now_iso,
                    "last_seen_at": now_iso,
                    "tags": ["article", fid],
                    "metrics": {},
                    "source_metadata": {"feed_id": fid, "feed_url": furl},
                })
        except Exception as e:
            errors.append(f"{fname}: {e}")
            print(f"⚠️ RSS [{fname}] 抓取失敗: {e}")

    return items, errors


def update_status_sources(source_statuses, total_items, extra_warnings):
    status_data = {}
    if os.path.exists(STATUS_FILE):
        try:
            with open(STATUS_FILE, "r", encoding="utf-8") as f:
                status_data = json.load(f)
        except Exception:
            status_data = {}

    existing_sources = status_data.get("sources") or {}
    existing_sources.update(source_statuses)
    status_data["sources"] = existing_sources
    status_data["total_feed_items"] = total_items
    status_data["free_sources_updated_at"] = feed_store.utc_now_iso()
    if extra_warnings:
        status_data["free_sources_warnings"] = extra_warnings
    else:
        status_data.pop("free_sources_warnings", None)

    with open(STATUS_FILE, "w", encoding="utf-8") as f:
        json.dump(status_data, f, ensure_ascii=False, indent=2)


def main():
    if not os.path.exists(SOURCES_FILE):
        print("⚠️ 找不到 sources.json")
        return

    with open(SOURCES_FILE, "r", encoding="utf-8") as f:
        cfg = json.load(f)

    now_iso = feed_store.utc_now_iso()
    feed_data = feed_store.load_feed()
    all_new_items = []
    source_statuses = {}
    warnings = []

    for src in cfg.get("sources", []):
        if src.get("uses_apify_budget") or not src.get("enabled"):
            continue

        sid = src["source_id"]
        adapter = src.get("adapter")
        try:
            if adapter == "hf_papers":
                items = fetch_hf_daily_papers(src, now_iso)
            elif adapter == "github_trending":
                items = fetch_github_trending(src, now_iso)
            elif adapter == "rss":
                items, rss_errs = fetch_rss_blogs(src, now_iso)
                if rss_errs:
                    warnings.extend(rss_errs)
            else:
                continue

            all_new_items.extend(items)
            source_statuses[sid] = {
                "state": "succeeded",
                "fetched": len(items),
                "last_success_at": now_iso,
            }
            print(f"✅ [{sid}] 取得 {len(items)} 筆")
        except Exception as e:
            print(f"❌ [{sid}] 失敗: {e}")
            warnings.append(f"{sid}: {e}")
            source_statuses[sid] = {
                "state": "failed",
                "fetched": 0,
                "error": str(e),
                "last_attempt_at": now_iso,
            }

    merged = feed_store.merge_feed_items(feed_data.get("items", []), all_new_items)
    feed_store.save_feed(merged)
    update_status_sources(source_statuses, len(merged), warnings)
    print(f"🎉 免費來源更新完成！feed.json 目前共 {len(merged)} 筆。")


if __name__ == "__main__":
    main()
