import os
import json
import time
import requests
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
import feed_store

APIFY_TOKEN = os.environ.get("APIFY_TOKEN")
SOURCES_FILE = "sources.json"
TARGETS_FILE = "targets.json"
OUTPUT_FILE = "karpathy_intelligence.json"
X_ACTORS = [
    {
        "name": "xquik",
        "id": "xquik~x-tweet-scraper",
        "role": "primary",
    },
    {
        "name": "apidojo",
        "id": "apidojo~tweet-scraper",
        "role": "backup",
    },
]
PER_HANDLE_MAX_ITEMS = 20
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


def is_x_source_enabled():
    if not os.path.exists(SOURCES_FILE):
        return True
    try:
        with open(SOURCES_FILE, "r", encoding="utf-8") as f:
            cfg = json.load(f)
        for src in cfg.get("sources", []):
            if src.get("source_id") == "x-leaders":
                return bool(src.get("enabled", True))
    except Exception:
        return True
    return True


def parse_created_at(date_str):
    if not date_str:
        return datetime.min.replace(tzinfo=timezone.utc)
    try:
        dt = parsedate_to_datetime(date_str)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except Exception:
        try:
            dt = datetime.fromisoformat(str(date_str).replace("Z", "+00:00"))
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return dt.astimezone(timezone.utc)
        except Exception:
            return datetime.min.replace(tzinfo=timezone.utc)


def load_targets():
    if not os.path.exists(TARGETS_FILE):
        return ["karpathy", "AndrewYNg"]
    with open(TARGETS_FILE, "r", encoding="utf-8") as f:
        raw = json.load(f)
    handles = []
    seen = set()
    for item in raw:
        h = str(item).strip().lstrip("@")
        if h.startswith("http"):
            h = h.rstrip("/").split("/")[-1].split("?")[0]
        if h and h.lower() not in seen:
            seen.add(h.lower())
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
    if not APIFY_TOKEN:
        return None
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


def build_actor_payload(actor_name, term):
    if actor_name == "apidojo":
        return {
            "searchTerms": [term],
            "maxItems": PER_HANDLE_MAX_ITEMS,
            "sort": "Latest",
            "tweetLanguage": "en",
        }
    return {
        "searchTerms": [term],
        "maxItems": PER_HANDLE_MAX_ITEMS,
        "queryType": "Latest",
        "lang": "en",
    }


def fetch_with_actor(actor, handle, term):
    actor_name = actor["name"]
    actor_id = actor["id"]
    role = actor["role"]
    print(f"🚀 [{role}:{actor_name}] 準備抓取 @{handle}（query={term}）...")
    run_url = f"https://api.apify.com/v2/acts/{actor_id}/runs?token={APIFY_TOKEN}"
    payload = build_actor_payload(actor_name, term)

    try:
        response = requests.post(run_url, json=payload, timeout=30)
        if response.status_code != 201:
            print(f"❌ [{role}:{actor_name}] @{handle} 啟動失敗 (HTTP {response.status_code}): {response.text[:200]}")
            return [], 0.0, "start_failed"
        run_data = response.json()["data"]
    except Exception as e:
        print(f"❌ [{role}:{actor_name}] @{handle} 啟動例外: {e}")
        return [], 0.0, "start_error"

    run_id = run_data["id"]
    dataset_id = run_data["defaultDatasetId"]
    print(f"✅ [{role}:{actor_name}] @{handle} 任務已啟動 (Run ID: {run_id})")

    status_url = f"https://api.apify.com/v2/actor-runs/{run_id}?token={APIFY_TOKEN}"
    run_cost_usd = 0.0
    deadline = time.monotonic() + MAX_POLL_SECONDS

    while True:
        if time.monotonic() > deadline:
            print(f"⏱️ [{role}:{actor_name}] @{handle} 輪詢超過 {MAX_POLL_SECONDS} 秒逾時")
            return [], run_cost_usd, "timeout"
        try:
            r = requests.get(status_url, timeout=30)
            r.raise_for_status()
            status_res = r.json()["data"]
            status = status_res["status"]
            run_cost_usd = float(status_res.get("usageTotalUsd") or 0.0)
        except Exception as e:
            print(f"⚠️ [{role}:{actor_name}] @{handle} 查詢狀態失敗: {e}")
            time.sleep(3)
            continue

        print(f"⏳ [{role}:{actor_name}] @{handle} 執行狀態: {status}...")
        if status == "SUCCEEDED":
            break
        elif status in ["FAILED", "ABORTED", "TIMED-OUT"]:
            print(f"❌ [{role}:{actor_name}] @{handle} 執行失敗 ({status})，已計費 ${run_cost_usd:.4f}")
            return [], run_cost_usd, status.lower()
        time.sleep(3)

    try:
        dataset_url = f"https://api.apify.com/v2/datasets/{dataset_id}/items?token={APIFY_TOKEN}"
        ds_res = requests.get(dataset_url, timeout=30)
        ds_res.raise_for_status()
        raw_items = ds_res.json()
        real_tweets = [t for t in raw_items if not t.get("noResults") and t.get("id")]
        print(f"📥 [{role}:{actor_name}] @{handle} 有效推文 {len(real_tweets)} 筆（花費 ${run_cost_usd:.4f}）")
        return real_tweets, run_cost_usd, "succeeded"
    except Exception as e:
        print(f"❌ [{role}:{actor_name}] @{handle} 下載 Dataset 失敗: {e}")
        return [], run_cost_usd, "dataset_error"


def fetch_for_handle(handle, start_date=None):
    term = f"from:{handle} -filter:replies"
    if start_date:
        term += f" since:{start_date}"

    total_cost = 0.0
    last_state = "failed"
    last_provider = None

    for idx, actor in enumerate(X_ACTORS):
        tweets, cost, state = fetch_with_actor(actor, handle, term)
        total_cost += cost
        last_state = state
        last_provider = actor["name"]
        if state == "succeeded":
            return tweets, total_cost, state, actor["name"]
        if idx < len(X_ACTORS) - 1:
            next_actor = X_ACTORS[idx + 1]
            print(f"🔁 @{handle} 主備切換：{actor['name']} ({state}) → 改用 {next_actor['name']}")

    return [], total_cost, last_state, last_provider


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

    if status_payload.get("runs"):
        lines.extend(["", "| 追蹤帳號 | 來源 | 本次抓回 | 新增入庫 | 狀態 |", "| --- | --- | --- | --- | --- |"])
        for r in status_payload["runs"]:
            if r["state"] == "skipped_budget":
                flag = "🛑 預算達限跳過"
            elif r["state"] != "succeeded":
                flag = f"❌ 失敗 ({r['state']})"
            elif r["hit_cap"]:
                flag = f"⚠️ 抓滿 {PER_HANDLE_MAX_ITEMS} 則，可能截斷"
            else:
                flag = "✅ 正常"
            provider = r.get("provider") or "-"
            lines.append(f"| @{r['handle']} | {provider} | {r['fetched']} 則 | {r['added']} 則 | {flag} |")

    if status_payload.get("warnings"):
        lines.extend(["", "> ⚠️ **注意事項**："])
        for w in status_payload["warnings"]:
            lines.append(f"> - {w}")

    with open(summary_path, "a", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")


def main():
    now_iso = feed_store.utc_now_iso()
    if not is_x_source_enabled():
        print("ℹ️ sources.json 中 x-leaders 已停用，跳過 X 抓取")
        feed_store.update_status(
            source_updates={"x-leaders": {"state": "disabled", "last_attempt_at": now_iso}},
            extra_fields={"updated_at": now_iso},
        )
        return

    if not APIFY_TOKEN:
        raise ValueError("環境變數 APIFY_TOKEN 尚未設定")

    existing_by_id = load_existing_tweets()
    before_count = len(existing_by_id)
    targets = load_targets()

    total_run_cost = 0.0
    runs_report = []
    warnings = []
    touched_tids = set()
    any_succeeded = False
    last_gate = {"allowed": True, "reason": "尚未執行"}
    last_balance = None

    for idx, handle in enumerate(targets):
        pre_balance = fetch_apify_balance()
        last_balance = pre_balance or last_balance
        gate = evaluate_rollover_budget(pre_balance)
        last_gate = gate
        print(f"🛡️ [@{handle}] 滾動預算閘門：{gate['reason']}")

        if not gate["allowed"]:
            warnings.append(gate["reason"])
            for rem_handle in targets[idx:]:
                runs_report.append({
                    "handle": rem_handle,
                    "start_date": get_latest_date_for_handle(existing_by_id, rem_handle),
                    "provider": None,
                    "fetched": 0,
                    "added": 0,
                    "cost_usd": 0.0,
                    "hit_cap": False,
                    "state": "skipped_budget",
                })
            break

        start_date = get_latest_date_for_handle(existing_by_id, handle)
        raw_tweets, run_cost, run_state, provider = fetch_for_handle(handle, start_date=start_date)
        total_run_cost += run_cost

        if run_state != "succeeded":
            warnings.append(f"@{handle} 抓取異常 ({run_state})")
            runs_report.append({
                "handle": handle,
                "start_date": start_date,
                "provider": provider,
                "fetched": 0,
                "added": 0,
                "cost_usd": round(run_cost, 4),
                "hit_cap": False,
                "state": run_state,
            })
            continue

        any_succeeded = True
        hit_cap = len(raw_tweets) >= PER_HANDLE_MAX_ITEMS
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
            author_handle = (
                author_obj.get("userName")
                or author_obj.get("username")
                or author_obj.get("screen_name")
                or handle
            )
            author_name = author_obj.get("name") or meta.get("author", author_handle)
            avatar_url = (
                author_obj.get("profilePicture")
                or author_obj.get("avatar")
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
            touched_tids.add(tid)

        runs_report.append({
            "handle": handle,
            "start_date": start_date,
            "provider": provider,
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

    feed_store.atomic_write_json(OUTPUT_FILE, merged)

    feed_data = feed_store.load_feed()
    touched_items = [
        feed_store.normalize_tweet_to_feed_item(existing_by_id[tid], now_iso=now_iso)
        for tid in touched_tids
        if tid in existing_by_id
    ]
    merged_feed = feed_store.merge_feed_items(feed_data.get("items", []), touched_items)
    feed_store.save_feed(merged_feed)

    post_balance = fetch_apify_balance() or last_balance
    end_iso = feed_store.utc_now_iso()
    x_source_patch = {
        "state": "succeeded" if any_succeeded else ("skipped_budget" if not last_gate["allowed"] else "failed"),
        "fetched": sum(r["fetched"] for r in runs_report),
        "added": sum(r["added"] for r in runs_report),
        "cost_usd": round(total_run_cost, 4),
        "last_attempt_at": end_iso,
    }
    if any_succeeded:
        x_source_patch["last_success_at"] = end_iso

    extra_fields = {
        "updated_at": end_iso,
        "total_tweets": len(merged),
        "total_feed_items": len(merged_feed),
        "balance": post_balance,
        "budget_gate": last_gate,
        "runs": runs_report,
        "warnings": warnings,
    }
    if any_succeeded:
        extra_fields["last_success_at"] = end_iso

    st = feed_store.update_status(
        source_updates={"x-leaders": x_source_patch},
        extra_fields=extra_fields,
        add_run_cost=total_run_cost,
    )
    write_step_summary(st)

    print(f"🎉 完成！原有 {before_count} 筆，合併後共 {len(merged)} 筆。")
    if post_balance:
        print(
            f"💰 本次 X 花費 ${total_run_cost:.4f}｜本月已用 ${post_balance['monthly_used_usd']:.4f} / 剩餘 ${post_balance['monthly_remaining_usd']:.4f}"
        )


if __name__ == "__main__":
    main()
