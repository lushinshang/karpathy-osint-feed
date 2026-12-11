# 系統設計文件（SDD）｜Karpathy OSINT Feed

> **對應版本**：MVP v1.0  
> **GitHub Repo**：`lushinshang/karpathy-osint-feed`  
> **線上看板**：https://lushinshang.github.io/karpathy-osint-feed/

---

## 1. 系統架構總覽

本系統採用 **Serverless 靜態情資管線**設計，將「資料抓取」與「前端展示」透過 GitHub Repository 解耦：

```mermaid
flowchart TD
    S[GitHub Actions<br>每日 08:00 UTC 排程 / 手動觸發] -->|讀取 Secret: APIFY_TOKEN| P[fetch_tweets.py<br>Python 抓取與清洗腳本]
    P -->|POST啟動 + 輪詢狀態| A[Apify Cloud<br>apidojo/tweet-scraper]
    A -->|回傳 Dataset JSON| P
    P -->|過濾 isReply 並寫入| J[(karpathy_intelligence.json)]
    S -->|git commit & push| R[GitHub Repo main 分支]
    R -->|GitHub Pages 部署| W[index.html 前端看板]
    U[使用者瀏覽器] -->|HTTPS 載入頁面| W
    W -->|fetch JSON + ?t=防快取| J
```

---

## 2. 技術選型與權衡（Trade-offs）

| 評估項目 | 採用方案 | 捨棄方案 | 技術決策理由 |
| --- | --- | --- | --- |
| **資料來源** | Apify (`apidojo/tweet-scraper`) | `curl` / 本地 Playwright / RSSHub / 官方 API | X 強制 JS 渲染且封鎖未登入瀏覽；自架 Playwright 無法跑在 GitHub Actions 且有帳號封鎖風險；官方 Basic API 需 `$100/月`。Apify 免費額度 `$5/月` 可穩定回傳乾淨 JSON。 |
| **排程與運算** | GitHub Actions (`ubuntu-latest`) | 自租 VPS + Cron | 免伺服器維運，且可直接把結果 commit 回同一個 Repo。 |
| **資料儲存** | Git 版控 JSON (`karpathy_intelligence.json`) | SQLite / PostgreSQL | 資料量小（每次約 20 筆、幾 KB），靜態 JSON 可直接被 GitHub Pages 提供且自帶完整歷史版本紀錄。 |
| **前端呈現** | 原生 HTML/JS + Tailwind CSS CDN | React / Next.js 打包 | 零建置（Zero-build）架構，修改 `index.html` 推上 GitHub 即可生效，維護難度最低。 |

---

## 3. 檔案結構與模組職責

| 檔案路徑 | 角色 | 職責說明 |
| --- | --- | --- |
| `.github/workflows/update_feed.yml` | 自動化排程器 | 定義 Cron（`0 8 * * *`）、安裝 `requests`、注入 `APIFY_TOKEN` 執行爬蟲，並在 JSON 有變更時自動 commit & push。 |
| `fetch_tweets.py` | 資料擷取與清洗器 | 呼叫 Apify API 啟動爬蟲、每 5 秒輪詢執行狀態、下載 Dataset 並過濾資料後寫入 JSON。 |
| `karpathy_intelligence.json` | 情資資料倉儲 | 儲存清洗後的推文陣列，作為前端唯一資料來源（Single Source of Truth）。 |
| `index.html` | 靜態情資看板 | 透過 `fetch()` 讀取 JSON，提供即時關鍵字過濾、狀態燈號顯示與原文外連。 |
| `twitter_pipeline_architecture.html` | 互動式架構圖 | 以動態 SVG 與互動步驟面板呈現系統資料流與各節點職責。 |

---

## 4. 資料模型（Data Schema）

`karpathy_intelligence.json` 為一個 JSON Array，每筆物件結構如下：

```json
{
  "id": "2125779541952246039",
  "created_at": "Thu Nov 26 02:31:52 +0000 2026",
  "text": "I asked Claude to populate a Civilization-style game map...",
  "url": "https://x.com/karpathy/status/2125779541952246039",
  "retweet_count": 2539,
  "like_count": 29926
}
```

### 清洗規則
- **過濾條件**：`if tweet.get('isReply', False): continue`，剔除與網友互動的零碎回覆，保留原創長文、Quote 與重要轉推。
- **查詢參數**：`searchTerms: ["from:karpathy"]`、`maxItems: 20`、`sort: "Latest"`、`tweetLanguage: "en"`。

---

## 5. 關鍵流程設計

### 5.1 `fetch_tweets.py` 輪詢狀態機
1. 從環境變數讀取 `APIFY_TOKEN`；若未設定則直接拋出 `ValueError` 中斷執行。
2. `POST` 至 `https://api.apify.com/v2/acts/apidojo~tweet-scraper/runs`，取得 `run_id` 與 `defaultDatasetId`。
3. 進入輪詢迴圈（每 5 秒一次 `GET /v2/actor-runs/{run_id}`）：
   - `SUCCEEDED`：跳出迴圈並下載 Dataset。
   - `FAILED` / `ABORTED` / `TIMED-OUT`：印出錯誤並結束腳本，避免無限等待。

### 5.2 GitHub Actions 自動提交邏輯
在 `.github/workflows/update_feed.yml` 中設定 `permissions: contents: write`，並使用以下指令避免空提交錯誤：
```bash
git diff --quiet && git diff --staged --quiet || (git commit -m "chore: auto-update OSINT data" && git push)
```

### 5.3 前端渲染與防呆機制（`index.html`）
- **防快取**：`fetch('karpathy_intelligence.json?t=' + Date.now())` 確保每次重整都能拿到最新 JSON。
- **CORS 提示**：若使用者誤以 `file://` 協定開啟，前端會在 `catch` 區塊將狀態燈號轉為紅色並明確提示改用 HTTP 伺服器或線上網址開啟。
- **語法驗證**：確保 `<script>` 區塊可通過 `node --check` 靜態語法檢查。

---

## 6. 資安規範與已排除的坑

1. **GitHub Push Protection**：開發初期曾因明文寫入 Token 遭 GitHub `GH013` 規則擋下。現行設計已改寫 Git 歷史移除明文，並將憑證移入 `gh secret set APIFY_TOKEN`。
2. **本地開發環境隔離**：macOS 新版 Python 啟用 PEP 668（`externally-managed-environment`），本地測試需透過 `.venv` 虛擬環境執行，且不可將 `.venv` 納入 Git 版控（已由 `.gitignore` 排除）。
3. **Token 效期管理**：目前使用的 Personal API Token 預設效期為 90 天（至 `2027-03-12`），屆期前需至 Apify Console 重新核發並更新 GitHub Secret。
