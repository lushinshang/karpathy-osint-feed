import os
import json
import hashlib
import tempfile
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime

FEED_FILE = "feed.json"
LEGACY_TWEETS_FILE = "karpathy_intelligence.json"
STATUS_FILE = "status.json"
TRANSLATIONS_FILE = os.path.join("translations", "zh-TW.json")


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


def apply_translations(items, trans_path=TRANSLATIONS_FILE):
    if not os.path.exists(trans_path):
        return items
    try:
        with open(trans_path, "r", encoding="utf-8") as f:
            trans_map = json.load(f)
    except Exception:
        return items

    for item in items:
        iid = item.get("id")
        if not iid or iid not in trans_map:
            continue
        t = trans_map[iid]
        if t.get("title_zh_tw"):
            item.setdefault("title", {})["zh_tw"] = t["title_zh_tw"]
        if t.get("summary_zh_tw"):
            item.setdefault("summary", {})["zh_tw"] = t["summary_zh_tw"]
        item["translation"] = {
            "method": "manual",
            "updated_at": item.get("translation", {}).get("updated_at") or utc_now_iso(),
            "source_hash": item.get("translation", {}).get("source_hash"),
            "needs_review": bool(
                t.get("source_hash")
                and item.get("translation", {}).get("source_hash")
                and t.get("source_hash") != item.get("translation", {}).get("source_hash")
            ),
        }
    return items


def atomic_write_json(path, data):
    abs_path = os.path.abspath(path)
    parent = os.path.dirname(abs_path) or "."
    os.makedirs(parent, exist_ok=True)
    fd, tmp_path = tempfile.mkstemp(prefix=".tmp_", suffix=".json", dir=parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp_path, abs_path)
    except Exception:
        if os.path.exists(tmp_path):
            os.unlink(tmp_path)
        raise


def load_status(path=STATUS_FILE):
    if not os.path.exists(path):
        return {"schema_version": "1.0", "sources": {}, "warnings": []}
    try:
        with open(path, "r", encoding="utf-8") as f:
            st = json.load(f)
        if not isinstance(st, dict):
            return {"schema_version": "1.0", "sources": {}, "warnings": []}
        st.setdefault("schema_version", "1.0")
        st.setdefault("sources", {})
        return st
    except Exception:
        return {"schema_version": "1.0", "sources": {}, "warnings": []}


def update_status(
    source_updates=None,
    extra_fields=None,
    add_run_cost=0.0,
    reset_run_cost=False,
    path=STATUS_FILE,
):
    st = load_status(path)
    if reset_run_cost:
        st["this_run_usd"] = 0.0
    if add_run_cost:
        st["this_run_usd"] = round(float(st.get("this_run_usd") or 0.0) + float(add_run_cost), 4)

    if source_updates:
        sources = st.setdefault("sources", {})
        for sid, patch in source_updates.items():
            prev = sources.get(sid) or {}
            merged = dict(prev)
            merged.update(patch)
            if "last_success_at" not in patch and "last_success_at" in prev:
                merged["last_success_at"] = prev["last_success_at"]
            sources[sid] = merged

    if extra_fields:
        for k, v in extra_fields.items():
            if v is None and k in ("last_success_at", "balance") and st.get(k) is not None:
                continue
            st[k] = v

    atomic_write_json(path, st)
    return st


def save_feed(items, path=FEED_FILE):
    items = apply_translations(items)
    payload = {
        "schema_version": "1.0",
        "generated_at": utc_now_iso(),
        "items": items,
    }
    atomic_write_json(path, payload)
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
