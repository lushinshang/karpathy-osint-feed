import os
import re
import json
import time
import requests
from datetime import datetime, timezone
import feed_store
import fetch_tweets

APIFY_TOKEN = os.environ.get("APIFY_TOKEN")
SOURCES_FILE = "sources.json"
STATUS_FILE = "status.json"
MAX_POLL_SECONDS = 180
MAX_EXCERPT = 360


def clean_excerpt(text, max_len=MAX_EXCERPT):
    cleaned = re.sub(r"\s+", " ", str(text or "")).strip()
    if len(cleaned) > max_len:
        return cleaned[:max_len].rstrip() + "..."
    return cleaned


def load_reddit_config():
    if not os.path.exists(SOURCES_FILE):
        return None
    with open(SOURCES_FILE, "r", encoding="utf-8") as f:
        cfg = json.load(f)
    for src in cfg.get("sources", []):
        if src.get("source_id") == "reddit-ai":
            return src
    return None


def already_ran_today():
    if not os.path.exists(STATUS_FILE):
        return False
    try:
        st = json.load(open(STATUS_FILE, "r", encoding="utf-8"))
        last_ok = (st.get("sources") or {}).get("reddit-ai", {}).get("last_success_at")
        if not last_ok:
            return False
        today_utc = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        return str(last_ok).startswith(today_utc)
    except Exception:
        return False


def fetch_reddit_posts(subreddits, max_posts=5):
    print(f"🚀 準備抓取 Reddit {subreddits}（每版熱門前 {max_posts} 篇，不抓留言）...")
    run_url = f"https://api.apify.com/v2/acts/apify~reddit-scraper/runs?token={APIFY_TOKEN}"

    payload = {
        "scrapeMode": "posts",
        "communityNames": subreddits,
        "communitySort": "hot",
        "maxPostsPerCommunity": max_posts,
        "includeCommunityRules": False,
        "includeNsfw": False,
    }

    try:
        res = requests.post(run_url, json=payload, timeout=30)
        if res.status_code != 201:
            print(f"❌ Reddit 啟動失敗 (HTTP {res.status_code}): {res.text[:200]}")
            return [], 0.0, "start_failed"
        run_data = res.json()["data"]
    except Exception as e:
        print(f"❌ Reddit 啟動例外: {e}")
        return [], 0.0, "start_error"

    run_id = run_data["id"]
    dataset_id = run_data["defaultDatasetId"]
    print(f"✅ Reddit 爬蟲任務已啟動 (Run ID: {run_id})")

    status_url = f"https://api.apify.com/v2/actor-runs/{run_id}?token={APIFY_TOKEN}"
    run_cost = 0.0
    deadline = time.monotonic() + MAX_POLL_SECONDS

    while True:
        if time.monotonic() > deadline:
            print(f"⏱️ Reddit 輪詢超過 {MAX_POLL_SECONDS} 秒逾時")
            return [], run_cost, "timeout"
        try:
            r = requests.get(status_url, timeout=30)
            r.raise_for_status()
            sdata = r.json()["data"]
            status = sdata["status"]
            run_cost = float(sdata.get("usageTotalUsd") or 0.0)
        except Exception as e:
            print(f"⚠️ Reddit 查詢狀態失敗: {e}")
            time.sleep(5)
            continue

        print(f"⏳ Reddit 執行狀態: {status}...")
        if status == "SUCCEEDED":
            break
        elif status in ["FAILED", "ABORTED", "TIMED-OUT"]:
            print(f"❌ Reddit 執行失敗 ({status})，已計費 ${run_cost:.4f}")
            return [], run_cost, status.lower()
        time.sleep(5)

    try:
        ds_url = f"https://api.apify.com/v2/datasets/{dataset_id}/items?token={APIFY_TOKEN}"
        ds_res = requests.get(ds_url, timeout=30)
        ds_res.raise_for_status()
        items = ds_res.json()
        print(f"📥 Reddit 下載 {len(items)} 筆資料（花費 ${run_cost:.4f}）")
        return items, run_cost, "succeeded"
    except Exception as e:
        print(f"❌ Reddit 下載 Dataset 失敗: {e}")
        return [], run_cost, "dataset_error"


def normalize_reddit_item(raw, now_iso):
    data_type = (raw.get("dataType") or "").lower()
    if data_type and data_type != "post":
        return None

    pid = str(raw.get("id") or "").strip()
    title = clean_excerpt(raw.get("title") or "", max_len=200)
    if not pid or not title:
        return None

    sub = str(raw.get("communityName") or raw.get("parsedCommunityName") or "LocalLLaMA").lstrip("r/")
    body = clean_excerpt(raw.get("body") or raw.get("selftext") or raw.get("url") or "")
    author = str(raw.get("username") or raw.get("author") or "redditor")
    url = raw.get("url") or f"https://www.reddit.com/r/{sub}/comments/{pid.replace('t3_', '')}/"
    pub_iso = feed_store.parse_to_utc_iso(raw.get("createdAt") or raw.get("created"))
    upvotes = int(raw.get("upVotes") or raw.get("score") or 0)
    comments = int(raw.get("numberOfComments") or raw.get("numComments") or 0)

    return {
        "id": f"reddit:{pid}",
        "source_id": "reddit-ai",
        "source_type": "community",
        "source_name": f"Reddit r/{sub}",
        "canonical_url": url,
        "title": {"original": title, "original_lang": "en", "zh_tw": None},
        "summary": {"original": body, "original_lang": "en", "zh_tw": None},
        "translation": {
            "method": None,
            "updated_at": None,
            "source_hash": feed_store.text_sha256(title + "\n" + body),
        },
        "authors": [author],
        "avatar": "https://www.redditstatic.com/desktop2x/img/favicon/apple-icon-120x120.png",
        "published_at": pub_iso,
        "first_seen_at": now_iso,
        "last_seen_at": now_iso,
        "tags": ["reddit", sub],
        "metrics": {"upvotes": upvotes, "comments": comments},
        "source_metadata": {"subreddit": sub, "post_id": pid},
    }


def update_status_reddit(reddit_status, run_cost, post_balance, total_items):
    st = {}
    if os.path.exists(STATUS_FILE):
        try:
            st = json.load(open(STATUS_FILE, "r", encoding="utf-8"))
        except Exception:
            st = {}

    sources = st.get("sources") or {}
    sources["reddit-ai"] = reddit_status
    st["sources"] = sources
    st["total_feed_items"] = total_items
    st["updated_at"] = feed_store.utc_now_iso()
    st["this_run_usd"] = round(float(st.get("this_run_usd") or 0.0) + run_cost, 4)
    if post_balance:
        st["balance"] = post_balance

    with open(STATUS_FILE, "w", encoding="utf-8") as f:
        json.dump(st, f, ensure_ascii=False, indent=2)


def main():
    if not APIFY_TOKEN:
        print("⚠️ 未設定 APIFY_TOKEN，跳過 Reddit")
        return

    cfg = load_reddit_config()
    if not cfg or not cfg.get("enabled"):
        print("ℹ️ reddit-ai 未啟用，跳過")
        return

    if already_ran_today():
        print("ℹ️ Reddit 今日已成功抓取過（每日一次策略），本次跳過")
        return

    pre_balance = fetch_tweets.fetch_apify_balance()
    gate = fetch_tweets.evaluate_rollover_budget(pre_balance)
    print(f"🛡️ Reddit 共用滾動預算閘門：{gate['reason']}")
    if not gate["allowed"]:
        update_status_reddit(
            {"state": "skipped_budget", "reason": gate["reason"], "last_attempt_at": feed_store.utc_now_iso()},
            0.0,
            pre_balance,
            len(feed_store.load_feed().get("items", [])),
        )
        return

    subreddits = cfg.get("subreddits") or ["LocalLLaMA", "MachineLearning"]
    max_posts = int(cfg.get("max_posts_per_sub") or 5)
    raw_items, run_cost, state = fetch_reddit_posts(subreddits, max_posts=max_posts)
    now_iso = feed_store.utc_now_iso()

    if state != "succeeded":
        post_bal = fetch_tweets.fetch_apify_balance() or pre_balance
        update_status_reddit(
            {"state": state, "fetched": 0, "cost_usd": round(run_cost, 4), "last_attempt_at": now_iso},
            run_cost,
            post_bal,
            len(feed_store.load_feed().get("items", [])),
        )
        return

    normalized = []
    for raw in raw_items:
        item = normalize_reddit_item(raw, now_iso)
        if item:
            normalized.append(item)

    feed_data = feed_store.load_feed()
    merged = feed_store.merge_feed_items(feed_data.get("items", []), normalized)
    feed_store.save_feed(merged)

    post_bal = fetch_tweets.fetch_apify_balance() or pre_balance
    update_status_reddit(
        {"state": "succeeded", "fetched": len(normalized), "cost_usd": round(run_cost, 4), "last_success_at": now_iso},
        run_cost,
        post_bal,
        len(merged),
    )
    print(f"🎉 Reddit 更新完成！收錄 {len(normalized)} 篇，feed.json 目前共 {len(merged)} 筆。")


if __name__ == "__main__":
    main()
