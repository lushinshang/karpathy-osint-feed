# AI Leaders OSINT Feed（`karpathy-osint-feed`）

> 一個**零伺服器維運**的四層 AI 情資聚合看板：每日兩次自動整合 **Hugging Face Daily Papers**、**GitHub Trending**、**5 個技術部落格 RSS**、**9 位 X 領袖**與 **Reddit AI 社群**，透過滾動日額度閘門嚴控 Apify 免費額度，並於 GitHub Pages 提供多來源篩選與免 AI 中英雙語對照。

- **線上情資看板**：https://lushinshang.github.io/karpathy-osint-feed/
- **互動式系統流程圖（動態 SVG）**：https://lushinshang.github.io/karpathy-osint-feed/twitter_pipeline_architecture.html
- **產品需求文件（動態 SVG HTML）**：https://lushinshang.github.io/karpathy-osint-feed/PRD.html
- **系統設計文件（動態 SVG HTML）**：https://lushinshang.github.io/karpathy-osint-feed/SDD.html
- **GitHub 儲存庫首頁**：https://github.com/lushinshang/karpathy-osint-feed

---

## 系統運作流程

```mermaid
flowchart TD
    A[GitHub Actions<br>台灣 08:00 &amp; 20:00 ＋ concurrency] --> F[免費來源：fetch_free_sources.py<br>HF Papers / GitHub Trending / 5 RSS]
    A --> G{滾動預算閘門<br>已用 &lt; 已過天數 × $0.16 ?}
    G -->|逐帳號放行| X[fetch_tweets.py<br>主 feedminer / 備 apidojo, 9位領袖]
    G -->|每日1次放行| R[fetch_reddit.py<br>apify/reddit-scraper 熱門各5篇]
    F --> S[feed_store.py<br>原子寫檔 ＋ ID 去重 ＋ 譯文合併]
    X --> S
    R --> S
    S --> D[(feed.json ＋ status.json)]
    D --> UI[GitHub Pages<br>index.html 安全 DOM 雙語看板]
```

---

## 專案檔案清單

| 檔案 / 目錄 | 用途 |
| --- | --- |
| [index.html](./index.html) | 靜態情資看板（安全 DOM 渲染、五大來源分類、`原文 / 繁中 / 並列` 切換、台灣時間顯示） |
| [sources.json](./sources.json) | 來源總表與開關（控制免費來源、X 與 Reddit 是否啟用） |
| [targets.json](./targets.json) | X 追蹤名單（目前含 `@karpathy`、`@AndrewYNg`、`@rasbt` 等 9 位領袖，可隨時增減） |
| [feed_store.py](./feed_store.py) | 共用資料層：原子寫檔（`os.replace`）、分欄位合併 `status.json`、ID 去重與套用人工譯文 |
| [fetch_free_sources.py](./fetch_free_sources.py) | 零額度來源：HF Daily Papers API、GitHub Trending（Python/Rust/TS）、5 個已實測 RSS |
| [fetch_tweets.py](./fetch_tweets.py) | 主 `feedminer` / 備 `apidojo` 自動備援抓取 9 位 X 領袖（每人 `maxItems: 20`、`-filter:replies`、逐帳號預算閘門） |
| [fetch_reddit.py](./fetch_reddit.py) | 使用 `apify/reddit-scraper`（`scrapeMode: posts`）每日一次抓取 `LocalLLaMA` / `MachineLearning` |
| [translations/zh-TW.json](./translations/zh-TW.json) | 免 AI 人工繁中標題與摘要對照檔（依項目 `id` 對應） |
| [feed.json](./feed.json) | 統一 Schema v1.0 多來源情資庫 |
| [status.json](./status.json) | 各來源執行狀態、本次花費、本月已用／剩餘 USD 額度與上限警告 |
| [.github/workflows/update_feed.yml](./.github/workflows/update_feed.yml) | 一日兩次排程（`0 0,12 * * *` UTC）＋ `concurrency` 防重疊 |
| [twitter_pipeline_architecture.html](./twitter_pipeline_architecture.html) | 互動式動態 SVG 系統架構與流程導覽頁 |
| [PRD.html](./PRD.html) / [SDD.html](./SDD.html) | 互動式動態 SVG 產品需求與系統設計文件 |

---

## 踩坑與工程驗證歷程（Lessons Learned）

這套系統從最初只想抓單一 X 帳號，一路經過實測與程式碼審查才收斂成現在的架構，以下記錄幾個真實踩過並驗證解決的坑：

1. **X 與 Gemini Share 都是 SPA，`curl` 只會拿到空殼 HTML**：
   - 直接打 `x.com/karpathy` 或 Gemini 分享連結只會拿回前端殼，X 的 Syndication API 也回傳 `Rate limit exceeded`；最後採 X 走 Apify 代抓、其餘優先打官方免費 JSON API 與標準 RSS（實際逐一探測出 Anthropic `/rss.xml` 為 `404`，避免盲寫無效爬蟲）。
2. **本地 `file://` CORS 阻擋與巢狀反斜線 `SyntaxError`**：
   - 雙擊開啟本地 `index.html` 會因 `file://` 安全性無法 `fetch()` 同目錄 JSON；另曾因樣板字串多出跳脫反斜線導致整段 `<script>` 語法錯誤卡死「載入中」。後續建立 `node --check` 靜態語法檢查與 `python3 -m http.server` 本地驗證習慣。
3. **GitHub Push Protection (`GH013`) 阻擋明文 Token**：
   - 初版曾將 `APIFY_TOKEN` 寫在腳本內遭 GitHub 擋推；改寫 Git 歷史移除明文並統一改由 `gh secret set APIFY_TOKEN` 注入。
4. **Apify X Scraper 多次停用與免費方案踩雷（實測收斂）**：
   - `apidojo/tweet-scraper`：免費方案僅限每月 5 次 × 10 筆（Demo Mode），第 6 次起全回 `{"noResults": true}` 並照常扣費；目前退居極端狀況**備援**。
   - `kaitoeasyapi/twitter-x-data-tweet-scraper-pay-per-result-cheapest`：曾作為主力，但於 `2026-12-19` 永久停用（`HTTP 410 Gone`，`isDeprecated: true`），導致連日 `FAILED` / `TIMED-OUT`（且因未 `exit 1`，Actions 仍顯示綠燈）。
   - `xquik/x-tweet-scraper`：實測雖回 `SUCCEEDED` 卻 9 帳號全數 `0` 筆；查 README 確認需要付費方案（Free Plan 僅回公告與 0 筆），隨即移除。
   - 最終定案為 **`feedminer/x-tweet-scraper`（主）→ `apidojo/tweet-scraper`（備）**：`feedminer` 明確支援 Apify 免費方案（`$0.12 / 千則`、無啟動費），並保留 `noResults` 過濾與 `provider` 欄位紀錄。
5. **合併查詢的高產帳號排擠效應 ＋ 5 則截斷實證**：
   - 9 人共用一個 `maxItems: 45` 查詢時，`@rasbt` 一人吃掉 45 格導致後 5 位全掛蛋；改回每人獨立抓取後，設 `5` 則又實測抓到 `@hwchase17` 當日共 `6` 則被截斷 1 則，最終定案每人 **`PER_HANDLE_MAX_ITEMS = 20`**。
6. **`apify/reddit-scraper` 參數與欄位實測差異**：
   - 傳 `maxCommentsPerPost: 0` 會被拒絕（`HTTP 400: must be >= 1`），改用 `"scrapeMode": "posts"` 才達成不抓留言；實際回傳的作者欄位名稱為 `authorName`（非 `username`），且 `lstrip("r/")` 改為精確去前綴，並將 Reddit 獨立為 `community` 分頁。
7. **`status.json` 互相覆蓋導致「每日一次」失效（由 Codex 靜態審查抓出）**：
   - `fetch_tweets.py` 原本整份重寫 `status.json`，會把前面存的 `sources["reddit-ai"].last_success_at` 洗掉，導致同天第二次排程又重跑 Reddit。現已抽出 `feed_store.py` 實作**暫存檔 ＋ `os.replace()` 原子寫檔**與**分欄位合併狀態**，並加上逐帳號 `已過天數 × $0.16` 滾動預算閘門與安全 DOM 渲染。

---

## 本地測試方式

```bash
# 1. 預覽前端看板（避免 file:// CORS 限制）
python3 -m http.server 8000
# 開啟 http://localhost:8000/index.html

# 2. 本地測試免費來源抓取
.venv/bin/python fetch_free_sources.py

# 3. 本地測試 X / Reddit 抓取（需設定 APIFY_TOKEN）
APIFY_TOKEN="你的_TOKEN" .venv/bin/python fetch_tweets.py
```
