# 產品需求文件（PRD）｜Karpathy OSINT Feed

> **專案名稱**：`karpathy-osint-feed`  
> **目前階段**：Phase 1 — MVP（自動化抓取 ＋ 靜態情資看板）  
> **線上看板**：https://lushinshang.github.io/karpathy-osint-feed/  
> **系統流程圖**：[twitter_pipeline_architecture.html](./twitter_pipeline_architecture.html)

---

## 1. 產品背景與痛點

Andrej Karpathy 在 X（原 Twitter）上經常發布高密度的 AI 技術實驗與觀點，但直接追蹤與整理存在三個實際摩擦：

1. **X 平台封鎖傳統爬蟲**：直接以 `curl` 抓取只會拿到要求執行 JavaScript 的空殼 HTML，Syndication API 也常回傳 `Rate limit exceeded`，而官方 API 讀取時間軸的最低付費門檻為每月 $100 美金。
2. **雜訊過多、不易檢索**：時間軸混雜大量簡短回覆（Replies），滑過去就難以回頭搜尋特定關鍵字（例如 `Claude Code`、`Opus`、`Eureka`）。
3. **維運負擔**：不希望為了追單一帳號而自己架設主機、維護瀏覽器登入 Cookie 或承擔帳號被鎖風險。

因此，本專案先收斂出一個**零主機維護成本、資料可落地備份、可跨裝置瀏覽**的靜態情資看板，先把「穩定取得並呈現乾淨資料」這件事做對。

---

## 2. 產品目標與 MVP 邊界

### 本階段要做什麼（In Scope）
- **自動化定時抓取**：每日透過 GitHub Actions 自動呼叫 Apify 抓取 `@karpathy` 最新推文。
- **降噪與本地備份**：過濾掉純回覆（`isReply: true`），將乾淨的結構化情資存為 `karpathy_intelligence.json` 並納入 Git 版控。
- **靜態情資看板**：提供深色主題網頁（`index.html`），支援關鍵字即時過濾、互動數據顯示與原文跳轉，託管於 GitHub Pages。

### 本階段暫不實作（Out of Scope / Phase 2）
- LLM 自動翻譯與每週精華總結（待 Phase 1 資料流穩定後再串接）。
- Discord / Telegram Webhook 主動推播。

```mermaid
flowchart TD
    A[Phase 1: MVP 上線中] -->|穩定累積 JSON 情資| B[Phase 2: AI 萃取層]
    B --> C[LLM 週報總結 Markdown]
    B --> D[Discord / Telegram 推播]
```

---

## 3. 目標使用者與使用情境

- **目標使用者**：AI 開發者、技術學習者、需要快速回顧 Karpathy 近期技術動向的個人知識庫使用者。
- **使用情境**：
  - 通勤時用手機開啟 GitHub Pages，快速掃讀近期重點推文。
  - 在搜尋框輸入關鍵字（如 `Claude`、`agent`、`YouTube`），瞬間篩選出相關貼文並點擊「查看原文」跳轉。

---

## 4. 功能需求（Functional Requirements）

| 編號 | 功能項目 | 需求說明 | 驗收標準 |
| --- | --- | --- | --- |
| **FR-1** | 雲端定時抓取 | 透過 GitHub Actions 排程（每日 08:00 UTC / 台灣時間 16:00）與手動觸發按鈕執行爬蟲。 | Workflow 成功執行並更新 `karpathy_intelligence.json`。 |
| **FR-2** | 資料清洗降噪 | 排除純回覆網友的短句（`isReply == true`），僅保留原創貼文、引用與轉推，並提取核心欄位。 | JSON 僅含 `id`、`created_at`、`text`、`url`、`retweet_count`、`like_count`。 |
| **FR-3** | 靜態情資看板 | 前端透過 `fetch()` 讀取 JSON 渲染推文卡片，顯示作者、時間、內文、轉推/愛心數與原文連結。 | 線上網址回傳 `HTTP 200`，狀態標籤顯示綠燈「上線中 (即時資料)」。 |
| **FR-4** | 即時關鍵字搜尋 | 使用者在頂部搜尋框輸入文字時，前端即時過濾卡片列表（不區分大小寫）。 | 輸入關鍵字後畫面立即重繪對應結果。 |

---

## 5. 非功能性需求（Non-Functional Requirements）

- **安全性（Secrets 管理）**：嚴禁將 `APIFY_TOKEN` 明文寫入程式碼或提交至 Git 歷史紀錄；一律透過環境變數與 GitHub Repository Secrets 注入。
- **零伺服器維運**：全數依賴 GitHub Actions（運算）＋ GitHub Repo（儲存）＋ GitHub Pages（託管）。
- **成本控管**：Apify `apidojo/tweet-scraper` 計費為 `$0.40 / 1,000 則`，單次抓取上限設為 `20` 則（約 `$0.008 / 次`），完全落於 Free Tier 每月 `$5.00` 免費額度內。
- **相容性與快取處理**：`fetch` 請求需附加時間戳參數（`?t=`）避免瀏覽器讀到舊快取；需透過 HTTP 協定存取以避免 `file://` CORS 限制。
