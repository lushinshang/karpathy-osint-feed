import os
import json
import hashlib
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime

FEED_FILE = "feed.json"
LEGACY_TWEETS_FILE = "karpathy_intelligence.json"


def utc_now_iso():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_to_utc_iso(date_str):
    if not date_str:
        return None
    try:
        dt = parsedate_to_datetime(date_str)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    except Exception:
        try:
            dt = datetime.fromisoformat(str(date_str).replace("Z", "+00:00"))
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        except Exception:
            return None


def text_sha256(text):
    return "sha256:" + hashlib.sha256((text or "").encode("utf-8")).hexdigest()[:16]


def normalize_tweet_to_feed_item(tweet, now_iso=None):
    now_iso = now_iso or utc_now_iso()
    tid = str(tweet.get("id", "")).strip()
    handle = tweet.get("handle") or "karpathy"
    author = tweet.get("author") or handle
    raw_text = tweet.get("text") or ""
    first_line = raw_text.strip().splitlines()[0] if raw_text.strip() else ""
    short_title = (first_line[:90] + "...") if len(first_line) > 90 else first_line
    published_iso = parse_to_utc_iso(tweet.get("created_at"))

    return {
        "id": f"x:{tid}",
        "source_id": "x-leaders",
        "source_type": "post",
        "source_name": f"X (@{handle})",
        "canonical_url": tweet.get("url") or f"https://x.com/{handle}/status/{tid}",
        "title": {
            "original": short_title or f"@{handle} post",
            "original_lang": "en",
            "zh_tw": None,
        },
        "summary": {
            "original": raw_text,
            "original_lang": "en",
            "zh_tw": None,
        },
        "translation": {
            "method": None,
            "updated_at": None,
            "source_hash": text_sha256(raw_text),
        },
        "authors": [author],
        "avatar": tweet.get("avatar") or f"https://unavatar.io/x/{handle}",
        "published_at": published_iso,
        "first_seen_at": now_iso,
        "last_seen_at": now_iso,
        "tags": ["x", handle],
        "metrics": {
            "retweet_count": int(tweet.get("retweet_count") or 0),
            "like_count": int(tweet.get("like_count") or 0),
        },
        "source_metadata": {
            "tweet_id": tid,
            "handle": handle,
            "raw_created_at": tweet.get("created_at"),
        },
    }


def load_feed(path=FEED_FILE):
    if not os.path.exists(path):
        return {"schema_version": "1.0", "generated_at": utc_now_iso(), "items": []}
    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)
    if isinstance(data, list):
        return {"schema_version": "1.0", "generated_at": utc_now_iso(), "items": data}
    data.setdefault("schema_version", "1.0")
    data.setdefault("items", [])
    return data


def merge_feed_items(existing_items, new_items):
    by_id = {}
    for item in existing_items:
        iid = item.get("id")
        if iid:
            by_id[iid] = item

    for item in new_items:
        iid = item.get("id")
        if not iid:
            continue
        if iid in by_id:
            old = by_id[iid]
            # Preserve first_seen_at and any existing manual zh_tw translations if source unchanged
            item["first_seen_at"] = old.get("first_seen_at") or item.get("first_seen_at")
            old_hash = (old.get("translation") or {}).get("source_hash")
            new_hash = (item.get("translation") or {}).get("source_hash")
            if old_hash and old_hash == new_hash:
                if (old.get("title") or {}).get("zh_tw"):
                    item["title"]["zh_tw"] = old["title"]["zh_tw"]
                if (old.get("summary") or {}).get("zh_tw"):
                    item["summary"]["zh_tw"] = old["summary"]["zh_tw"]
                if (old.get("translation") or {}).get("method"):
                    item["translation"] = old["translation"]
        by_id[iid] = item

    def sort_key(it):
        return it.get("published_at") or it.get("first_seen_at") or ""

    return sorted(by_id.values(), key=sort_key, reverse=True)


def save_feed(items, path=FEED_FILE):
    payload = {
        "schema_version": "1.0",
        "generated_at": utc_now_iso(),
        "items": items,
    }
    with open(path, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)
    return payload


def migrate_legacy_tweets_to_feed():
    if not os.path.exists(LEGACY_TWEETS_FILE):
        return 0
    with open(LEGACY_TWEETS_FILE, "r", encoding="utf-8") as f:
        legacy_tweets = json.load(f)
    now_iso = utc_now_iso()
    feed = load_feed()
    converted = [normalize_tweet_to_feed_item(t, now_iso=now_iso) for t in legacy_tweets if t.get("id")]
    merged = merge_feed_items(feed.get("items", []), converted)
    save_feed(merged)
    return len(merged)


if __name__ == "__main__":
    total = migrate_legacy_tweets_to_feed()
    print(f"✅ 已將現有推文無損轉換並寫入 {FEED_FILE}，共 {total} 筆。")
