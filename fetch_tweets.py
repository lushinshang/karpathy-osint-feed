import os
import json
import time
import requests
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime

APIFY_TOKEN = os.environ.get("APIFY_TOKEN")
if not APIFY_TOKEN:
    raise ValueError("環境變數 APIFY_TOKEN 尚未設定")

TARGETS_FILE = "targets.json"
OUTPUT_FILE = "karpathy_intelligence.json"

DEFAULT_META = {
    "karpathy": {
        "author": "Andrej Karpathy",
        "avatar": "https://pbs.twimg.com/profile_images/1296667294148382721/9Pr6XrPB_normal.jpg",
    },
    "andrewyng": {
        "author": "Andrew Ng",
        "avatar": "https://unavatar.io/x/AndrewYNg",
    },
}


def parse_created_at(date_str):
    if not date_str:
        return datetime.min.replace(tzinfo=timezone.utc)
    try:
        return parsedate_to_datetime(date_str)
    except Exception:
        try:
            return datetime.fromisoformat(date_str.replace("Z", "+00:00"))
        except Exception:
            return datetime.min.replace(tzinfo=timezone.utc)


def load_targets():
    if not os.path.exists(TARGETS_FILE):
        return ["karpathy", "AndrewYNg"]
    with open(TARGETS_FILE, "r", encoding="utf-8") as f:
        raw = json.load(f)
    handles = []
    for item in raw:
        h = str(item).strip().lstrip("@")
        if h.startswith("http"):
            h = h.rstrip("/").split("/")[-1].split("?")[0]
        if h:
            handles.append(h)
    return handles


def load_existing_tweets():
    if not os.path.exists(OUTPUT_FILE):
        return {}
    with open(OUTPUT_FILE, "r", encoding="utf-8") as f:
        items = json.load(f)

    by_id = {}
    for item in items:
        tid = str(item.get("id", ""))
        if not tid:
            continue
        handle = item.get("handle") or "karpathy"
        meta = DEFAULT_META.get(handle.lower(), {})
        item.setdefault("handle", handle)
        item.setdefault("author", meta.get("author", handle))
        item.setdefault("avatar", meta.get("avatar", f"https://unavatar.io/x/{handle}"))
        by_id[tid] = item
    return by_id


def get_latest_date_for_handle(existing_by_id, handle):
    dates = [
        parse_created_at(t.get("created_at"))
        for t in existing_by_id.values()
        if t.get("handle", "").lower() == handle.lower()
    ]
    valid = [d for d in dates if d > datetime(2000, 1, 1, tzinfo=timezone.utc)]
    if not valid:
        return None
    return max(valid).strftime("%Y-%m-%d")


def fetch_for_handle(handle, start_date=None):
    print(f"🚀 準備抓取 @{handle}（start={start_date or '不限'}）...")
    run_url = f"https://api.apify.com/v2/acts/apidojo~tweet-scraper/runs?token={APIFY_TOKEN}"

    payload = {
        "searchTerms": [f"from:{handle} -filter:replies"],
        "maxItems": 50,
        "sort": "Latest",
        "tweetLanguage": "en",
    }
    if start_date:
        payload["start"] = start_date

    response = requests.post(run_url, json=payload, timeout=30)
    if response.status_code != 201:
        print(f"❌ @{handle} 啟動失敗: {response.text}")
        return []

    run_data = response.json()["data"]
    run_id = run_data["id"]
    dataset_id = run_data["defaultDatasetId"]
    print(f"✅ @{handle} 爬蟲任務已啟動 (Run ID: {run_id})")

    status_url = f"https://api.apify.com/v2/actor-runs/{run_id}?token={APIFY_TOKEN}"
    while True:
        status_res = requests.get(status_url, timeout=30).json()["data"]
        status = status_res["status"]
        print(f"⏳ @{handle} 執行狀態: {status}...")
        if status == "SUCCEEDED":
            break
        elif status in ["FAILED", "ABORTED", "TIMED-OUT"]:
            print(f"❌ @{handle} 爬蟲執行失敗 ({status})！")
            return []
        time.sleep(5)

    dataset_url = f"https://api.apify.com/v2/datasets/{dataset_id}/items?token={APIFY_TOKEN}"
    tweets = requests.get(dataset_url, timeout=30).json()
    print(f"📥 @{handle} 下載 {len(tweets)} 筆原始推文")
    return tweets


def main():
    targets = load_targets()
    existing_by_id = load_existing_tweets()
    before_count = len(existing_by_id)

    for handle in targets:
        start_date = get_latest_date_for_handle(existing_by_id, handle)
        raw_tweets = fetch_for_handle(handle, start_date=start_date)

        meta = DEFAULT_META.get(handle.lower(), {})
        for tweet in raw_tweets:
            if tweet.get("isReply", False):
                continue
            tid = str(tweet.get("id", ""))
            if not tid:
                continue

            author_obj = tweet.get("author") or {}
            author_name = author_obj.get("name") or meta.get("author", handle)
            author_handle = author_obj.get("userName") or handle
            avatar_url = (
                author_obj.get("profilePicture")
                or meta.get("avatar")
                or f"https://unavatar.io/x/{author_handle}"
            )

            existing_by_id[tid] = {
                "id": tid,
                "handle": author_handle,
                "author": author_name,
                "avatar": avatar_url,
                "created_at": tweet.get("createdAt"),
                "text": tweet.get("text", ""),
                "url": tweet.get("url") or f"https://x.com/{author_handle}/status/{tid}",
                "retweet_count": tweet.get("retweetCount", 0),
                "like_count": tweet.get("likeCount", 0),
            }

    merged = sorted(
        existing_by_id.values(),
        key=lambda t: parse_created_at(t.get("created_at")),
        reverse=True,
    )

    with open(OUTPUT_FILE, "w", encoding="utf-8") as f:
        json.dump(merged, f, ensure_ascii=False, indent=2)

    print(f"🎉 完成！原有 {before_count} 筆，合併去重後共 {len(merged)} 筆，已存至 {OUTPUT_FILE}")


if __name__ == "__main__":
    main()
