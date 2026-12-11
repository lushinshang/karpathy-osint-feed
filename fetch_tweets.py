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
STATUS_FILE = "status.json"
FREE_TIER_CAP = 10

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
        return [], 0.0

    run_data = response.json()["data"]
    run_id = run_data["id"]
    dataset_id = run_data["defaultDatasetId"]
    print(f"✅ @{handle} 爬蟲任務已啟動 (Run ID: {run_id})")

    status_url = f"https://api.apify.com/v2/actor-runs/{run_id}?token={APIFY_TOKEN}"
    run_cost_usd = 0.0
    while True:
        status_res = requests.get(status_url, timeout=30).json()["data"]
        status = status_res["status"]
        print(f"⏳ @{handle} 執行狀態: {status}...")
        if status == "SUCCEEDED":
            run_cost_usd = float(status_res.get("usageTotalUsd") or 0.0)
            break
        elif status in ["FAILED", "ABORTED", "TIMED-OUT"]:
            print(f"❌ @{handle} 爬蟲執行失敗 ({status})！")
            return [], 0.0
        time.sleep(5)

    dataset_url = f"https://api.apify.com/v2/datasets/{dataset_id}/items?token={APIFY_TOKEN}"
    tweets = requests.get(dataset_url, timeout=30).json()
    print(f"📥 @{handle} 下載 {len(tweets)} 筆原始推文（本次花費 ${run_cost_usd:.4f}）")
    return tweets, run_cost_usd


def fetch_apify_balance():
    url = f"https://api.apify.com/v2/users/me/limits?token={APIFY_TOKEN}"
    res = requests.get(url, timeout=30)
    if res.status_code != 200:
        return None
    data = res.json().get("data", {})
    limit_usd = float(data.get("limits", {}).get("maxMonthlyUsageUsd", 5.0))
    used_usd = float(data.get("current", {}).get("monthlyUsageUsd", 0.0))
    remaining_usd = max(0.0, limit_usd - used_usd)
    cycle_end = (data.get("monthlyUsageCycle", {}).get("endAt") or "")[:10]
    return {
        "monthly_limit_usd": round(limit_usd, 4),
        "monthly_used_usd": round(used_usd, 4),
        "monthly_remaining_usd": round(remaining_usd, 4),
        "cycle_end": cycle_end,
    }


def write_step_summary(status_payload):
    summary_path = os.environ.get("GITHUB_STEP_SUMMARY")
    if not summary_path:
        return

    lines = [
        "## 📊 OSINT Feed 更新報告",
        "",
        f"- **更新時間 (UTC)**：`{status_payload['updated_at']}`",
        f"- **本次執行花費**：`${status_payload['this_run_usd']:.4f} USD`",
    ]
    bal = status_payload.get("balance")
    if bal:
        lines.append(
            f"- **本月已用 / 剩餘額度**：`${bal['monthly_used_usd']:.4f}` / **`${bal['monthly_remaining_usd']:.4f}`**（上限 `${bal['monthly_limit_usd']:.2f}`，週期至 `{bal['cycle_end']}`）"
        )

    lines.extend(["", "| 追蹤帳號 | 本次抓回 | 新增入庫 | 狀態 |", "| --- | --- | --- | --- |"])
    for r in status_payload["runs"]:
        flag = "⚠️ 撞滿 10 則上限，可能有漏抓" if r["hit_cap"] else "✅ 正常"
        lines.append(f"| @{r['handle']} | {r['fetched']} 則 | {r['added']} 則 | {flag} |")

    if status_payload["warnings"]:
        lines.extend(["", "> ⚠️ **上限提醒**：以下帳號本次抓滿 10 則免費方案單次上限，可能有遺漏貼文："])
        for w in status_payload["warnings"]:
            lines.append(f"> - {w}")

    with open(summary_path, "a", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")


def main():
    targets = load_targets()
    existing_by_id = load_existing_tweets()
    before_count = len(existing_by_id)

    total_run_cost = 0.0
    runs_report = []
    warnings = []

    for handle in targets:
        start_date = get_latest_date_for_handle(existing_by_id, handle)
        raw_tweets, run_cost = fetch_for_handle(handle, start_date=start_date)
        total_run_cost += run_cost

        hit_cap = len(raw_tweets) >= FREE_TIER_CAP
        if hit_cap:
            msg = f"@{handle} 本次抓滿 {len(raw_tweets)} 則上限（start={start_date or '首次'}），可能有漏抓"
            print(f"⚠️ 警告：{msg}")
            if start_date:
                warnings.append(msg)

        meta = DEFAULT_META.get(handle.lower(), {})
        added_count = 0
        for tweet in raw_tweets:
            if tweet.get("isReply", False):
                continue
            tid = str(tweet.get("id", ""))
            if not tid:
                continue

            if tid not in existing_by_id:
                added_count += 1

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

        runs_report.append({
            "handle": handle,
            "start_date": start_date,
            "fetched": len(raw_tweets),
            "added": added_count,
            "cost_usd": round(run_cost, 4),
            "hit_cap": hit_cap,
        })

    merged = sorted(
        existing_by_id.values(),
        key=lambda t: parse_created_at(t.get("created_at")),
        reverse=True,
    )

    with open(OUTPUT_FILE, "w", encoding="utf-8") as f:
        json.dump(merged, f, ensure_ascii=False, indent=2)

    balance = fetch_apify_balance()
    status_payload = {
        "updated_at": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC"),
        "total_tweets": len(merged),
        "this_run_usd": round(total_run_cost, 4),
        "balance": balance,
        "runs": runs_report,
        "warnings": warnings,
    }
    with open(STATUS_FILE, "w", encoding="utf-8") as f:
        json.dump(status_payload, f, ensure_ascii=False, indent=2)

    write_step_summary(status_payload)

    print(f"🎉 完成！原有 {before_count} 筆，合併後共 {len(merged)} 筆。")
    if balance:
        print(
            f"💰 本次花費 ${total_run_cost:.4f}｜本月已用 ${balance['monthly_used_usd']:.4f} / 剩餘 ${balance['monthly_remaining_usd']:.4f}"
        )


if __name__ == "__main__":
    main()
