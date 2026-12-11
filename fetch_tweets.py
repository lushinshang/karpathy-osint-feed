import os
import json
import time
import requests
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
import feed_store

APIFY_TOKEN = os.environ.get("APIFY_TOKEN")
if not APIFY_TOKEN:
    raise ValueError("環境變數 APIFY_TOKEN 尚未設定")

TARGETS_FILE = "targets.json"
OUTPUT_FILE = "karpathy_intelligence.json"
STATUS_FILE = "status.json"
FREE_TIER_CAP = 10
DAILY_BUDGET_USD = 0.16
MAX_POLL_SECONDS = 180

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


def fetch_apify_balance():
    url = f"https://api.apify.com/v2/users/me/limits?token={APIFY_TOKEN}"
    try:
        res = requests.get(url, timeout=30)
        if res.status_code != 200:
            print(f"⚠️ 無法取得 Apify 額度: HTTP {res.status_code}")
            return None
        data = res.json().get("data", {})
        limits = data.get("limits", {})
        current = data.get("current", {})
        cycle = data.get("monthlyUsageCycle", {})

        if "maxMonthlyUsageUsd" not in limits or "monthlyUsageUsd" not in current:
            print("⚠️ Apify 回應缺少額度欄位")
            return None

        limit_usd = float(limits["maxMonthlyUsageUsd"])
        used_usd = float(current["monthlyUsageUsd"])
        remaining_usd = max(0.0, limit_usd - used_usd)
        cycle_start = cycle.get("startAt") or ""
        cycle_end = (cycle.get("endAt") or "")[:10]
        return {
            "monthly_limit_usd": round(limit_usd, 4),
            "monthly_used_usd": round(used_usd, 4),
            "monthly_remaining_usd": round(remaining_usd, 4),
            "cycle_start": cycle_start[:10],
            "cycle_end": cycle_end,
        }
    except Exception as e:
        print(f"⚠️ 查詢 Apify 額度發生例外: {e}")
        return None


def evaluate_rollover_budget(balance):
    if not balance:
        return {
            "allowed": False,
            "elapsed_days": None,
            "allowed_cumulative_usd": None,
            "reason": "無法取得 Apify 餘額資訊，依安全原則跳過本次抓取",
        }

    try:
        start_dt = datetime.strptime(balance["cycle_start"], "%Y-%m-%d").replace(tzinfo=timezone.utc)
        now_dt = datetime.now(timezone.utc)
        elapsed_days = max(1, min(30, (now_dt.date() - start_dt.date()).days + 1))
    except Exception:
        elapsed_days = 1

    allowed_cumulative = round(elapsed_days * DAILY_BUDGET_USD, 4)
    used_usd = balance["monthly_used_usd"]

    if used_usd >= allowed_cumulative:
        return {
            "allowed": False,
            "elapsed_days": elapsed_days,
            "allowed_cumulative_usd": allowed_cumulative,
            "reason": f"本月已用 ${used_usd:.4f} 已達第 {elapsed_days} 天累積上限 ${allowed_cumulative:.4f}，安全跳過",
        }

    return {
        "allowed": True,
        "elapsed_days": elapsed_days,
        "allowed_cumulative_usd": allowed_cumulative,
        "reason": f"第 {elapsed_days} 天累積上限 ${allowed_cumulative:.4f}，已用 ${used_usd:.4f}，放行",
    }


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

    try:
        response = requests.post(run_url, json=payload, timeout=30)
        if response.status_code != 201:
            print(f"❌ @{handle} 啟動失敗 (HTTP {response.status_code}): {response.text[:200]}")
            return [], 0.0, "start_failed"
        run_data = response.json()["data"]
    except Exception as e:
        print(f"❌ @{handle} 啟動例外: {e}")
        return [], 0.0, "start_error"

    run_id = run_data["id"]
    dataset_id = run_data["defaultDatasetId"]
    print(f"✅ @{handle} 爬蟲任務已啟動 (Run ID: {run_id})")

    status_url = f"https://api.apify.com/v2/actor-runs/{run_id}?token={APIFY_TOKEN}"
    run_cost_usd = 0.0
    deadline = time.monotonic() + MAX_POLL_SECONDS

    while True:
        if time.monotonic() > deadline:
            print(f"⏱️ @{handle} 輪詢超過 {MAX_POLL_SECONDS} 秒逾時")
            return [], run_cost_usd, "timeout"
        try:
            r = requests.get(status_url, timeout=30)
            r.raise_for_status()
            status_res = r.json()["data"]
            status = status_res["status"]
            run_cost_usd = float(status_res.get("usageTotalUsd") or 0.0)
        except Exception as e:
            print(f"⚠️ @{handle} 查詢狀態失敗: {e}")
            time.sleep(5)
            continue

        print(f"⏳ @{handle} 執行狀態: {status}...")
        if status == "SUCCEEDED":
            break
        elif status in ["FAILED", "ABORTED", "TIMED-OUT"]:
            print(f"❌ @{handle} 爬蟲執行失敗 ({status})，已計費 ${run_cost_usd:.4f}")
            return [], run_cost_usd, status.lower()
        time.sleep(5)

    try:
        dataset_url = f"https://api.apify.com/v2/datasets/{dataset_id}/items?token={APIFY_TOKEN}"
        ds_res = requests.get(dataset_url, timeout=30)
        ds_res.raise_for_status()
        tweets = ds_res.json()
        print(f"📥 @{handle} 下載 {len(tweets)} 筆原始推文（本次花費 ${run_cost_usd:.4f}）")
        return tweets, run_cost_usd, "succeeded"
    except Exception as e:
        print(f"❌ @{handle} 下載 Dataset 失敗: {e}")
        return [], run_cost_usd, "dataset_error"


def write_step_summary(status_payload):
    summary_path = os.environ.get("GITHUB_STEP_SUMMARY")
    if not summary_path:
        return

    gate = status_payload.get("budget_gate", {})
    lines = [
        "## 📊 OSINT Feed 更新報告",
        "",
        f"- **更新時間 (UTC)**：`{status_payload['updated_at']}`",
        f"- **滾動預算閘門**：`{'✅ 放行' if gate.get('allowed') else '🛑 跳過'}`（{gate.get('reason', '-')}）",
        f"- **本次執行花費**：`${status_payload['this_run_usd']:.4f} USD`",
    ]
    bal = status_payload.get("balance")
    if bal:
        lines.append(
            f"- **本月已用 / 剩餘額度**：`${bal['monthly_used_usd']:.4f}` / **`${bal['monthly_remaining_usd']:.4f}`**（上限 `${bal['monthly_limit_usd']:.2f}`，週期至 `{bal['cycle_end']}`）"
        )

    if status_payload["runs"]:
        lines.extend(["", "| 追蹤帳號 | 本次抓回 | 新增入庫 | 狀態 |", "| --- | --- | --- | --- |"])
        for r in status_payload["runs"]:
            if r["state"] != "succeeded":
                flag = f"❌ 失敗 ({r['state']})"
            elif r["hit_cap"]:
                flag = "⚠️ 抓滿 10 則，可能截斷"
            else:
                flag = "✅ 正常"
            lines.append(f"| @{r['handle']} | {r['fetched']} 則 | {r['added']} 則 | {flag} |")

    if status_payload["warnings"]:
        lines.extend(["", "> ⚠️ **注意事項**："])
        for w in status_payload["warnings"]:
            lines.append(f"> - {w}")

    with open(summary_path, "a", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")


def main():
    pre_balance = fetch_apify_balance()
    gate = evaluate_rollover_budget(pre_balance)
    print(f"🛡️ 滾動預算閘門：{gate['reason']}")

    existing_by_id = load_existing_tweets()
    before_count = len(existing_by_id)

    total_run_cost = 0.0
    runs_report = []
    warnings = []

    if not gate["allowed"]:
        warnings.append(gate["reason"])
        status_payload = {
            "updated_at": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC"),
            "last_success_at": None,
            "total_tweets": before_count,
            "this_run_usd": 0.0,
            "balance": pre_balance,
            "budget_gate": gate,
            "runs": [],
            "warnings": warnings,
        }
        if os.path.exists(STATUS_FILE):
            try:
                old_status = json.load(open(STATUS_FILE, "r", encoding="utf-8"))
                status_payload["last_success_at"] = old_status.get("last_success_at") or old_status.get("updated_at")
            except Exception:
                pass
        with open(STATUS_FILE, "w", encoding="utf-8") as f:
            json.dump(status_payload, f, ensure_ascii=False, indent=2)
        write_step_summary(status_payload)
        return

    targets = load_targets()
    any_succeeded = False

    for handle in targets:
        start_date = get_latest_date_for_handle(existing_by_id, handle)
        raw_tweets, run_cost, run_state = fetch_for_handle(handle, start_date=start_date)
        total_run_cost += run_cost

        if run_state != "succeeded":
            warnings.append(f"@{handle} 抓取異常 ({run_state})")
            runs_report.append({
                "handle": handle,
                "start_date": start_date,
                "fetched": 0,
                "added": 0,
                "cost_usd": round(run_cost, 4),
                "hit_cap": False,
                "state": run_state,
            })
            continue

        any_succeeded = True
        hit_cap = len(raw_tweets) >= FREE_TIER_CAP
        if hit_cap and start_date:
            msg = f"@{handle} 本次抓滿 {len(raw_tweets)} 則上限（start={start_date}），可能截斷"
            print(f"⚠️ 警告：{msg}")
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
            "state": run_state,
        })

    merged = sorted(
        existing_by_id.values(),
        key=lambda t: parse_created_at(t.get("created_at")),
        reverse=True,
    )

    with open(OUTPUT_FILE, "w", encoding="utf-8") as f:
        json.dump(merged, f, ensure_ascii=False, indent=2)

    feed_data = feed_store.load_feed()
    converted = [feed_store.normalize_tweet_to_feed_item(t) for t in merged]
    merged_feed = feed_store.merge_feed_items(feed_data.get("items", []), converted)
    feed_store.save_feed(merged_feed)

    post_balance = fetch_apify_balance() or pre_balance
    now_utc = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")

    last_success_at = now_utc if any_succeeded else None
    if not last_success_at and os.path.exists(STATUS_FILE):
        try:
            old_status = json.load(open(STATUS_FILE, "r", encoding="utf-8"))
            last_success_at = old_status.get("last_success_at") or old_status.get("updated_at")
        except Exception:
            pass

    status_payload = {
        "updated_at": now_utc,
        "last_success_at": last_success_at,
        "total_tweets": len(merged),
        "this_run_usd": round(total_run_cost, 4),
        "balance": post_balance,
        "budget_gate": gate,
        "runs": runs_report,
        "warnings": warnings,
    }
    with open(STATUS_FILE, "w", encoding="utf-8") as f:
        json.dump(status_payload, f, ensure_ascii=False, indent=2)

    write_step_summary(status_payload)

    print(f"🎉 完成！原有 {before_count} 筆，合併後共 {len(merged)} 筆。")
    if post_balance:
        print(
            f"💰 本次花費 ${total_run_cost:.4f}｜本月已用 ${post_balance['monthly_used_usd']:.4f} / 剩餘 ${post_balance['monthly_remaining_usd']:.4f}"
        )


if __name__ == "__main__":
    main()
