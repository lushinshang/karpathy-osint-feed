# AI Leaders OSINT Feed（`karpathy-osint-feed`）

> 一個**零伺服器維運**的自動化情資看板：每日兩次定時擷取 `targets.json` 名單中 AI 領袖（目前追蹤 `@karpathy`、`@AndrewYNg`）在 X 上的最新貼文，以 `-filter:replies` 源頭降噪、增量合併去重後存為靜態 JSON，並透過 GitHub Pages 即時呈現與追蹤 Apify 額度。

- **線上情資看板**：https://lushinshang.github.io/karpathy-osint-feed/
- **互動式系統流程圖（動態 SVG）**：https://lushinshang.github.io/karpathy-osint-feed/twitter_pipeline_architecture.html
- **產品需求文件（動態 SVG HTML）**：https://lushinshang.github.io/karpathy-osint-feed/PRD.html
- **系統設計文件（動態 SVG HTML）**：https://lushinshang.github.io/karpathy-osint-feed/SDD.html
- **GitHub 儲存庫首頁**：https://github.com/lushinshang/karpathy-osint-feed

---

## 系統運作流程

```mermaid
flowchart TD
    A[GitHub Actions<br>每日台灣 08:00 &amp; 20:00 排程] -->|讀取 Secret: APIFY_TOKEN| B[fetch_tweets.py<br>讀 targets.json ＋ 增量抓取]
    B -->|from:handle -filter:replies| C[Apify Cloud<br>單次免費上限 10 則]
    C -->|ID 去重合併 ＋ 查帳號餘額| D[(karpathy_intelligence.json<br>＋ status.json)]
    D -->|自動 Commit &amp; Push| E[GitHub Pages<br>index.html 多作者看板]
```

---

## 專案檔案清單

| 檔案 / 目錄 | 用途 |
| --- | --- |
| [index.html](./index.html) | 靜態情資看板前端（動態作者篩選標籤、關鍵字即時過濾、額度與上限警告列） |
| [targets.json](./targets.json) | 追蹤帳號名單（可隨時增減 X 帳號，支援直接貼 `@handle` 或完整網址） |
| [fetch_tweets.py](./fetch_tweets.py) | 讀取 `targets.json`，以 `-filter:replies` ＋ `start` 日期增量抓取、ID 去重、10 則上限偵測與餘額查詢 |
| [karpathy_intelligence.json](./karpathy_intelligence.json) | 合併去重後的歷史與最新推文 JSON 資料集 |
| [status.json](./status.json) | 每次執行的花費、本月已用／剩餘 USD 額度與上限警告狀態 |
| [.github/workflows/update_feed.yml](./.github/workflows/update_feed.yml) | 一日兩次排程（`0 0,12 * * *` UTC）與手動觸發自動化 Workflow |
| [twitter_pipeline_architecture.html](./twitter_pipeline_architecture.html) | 互動式動態 SVG 系統架構與流程導覽頁 |
| [PRD.html](./PRD.html) | 互動式動態 SVG 產品需求文件 |
| [SDD.html](./SDD.html) | 互動式動態 SVG 系統設計文件 |

---

## 自動化排程、上限提醒與額度追蹤

- **自動排程**：每天 UTC `00:00` 與 `12:00`（台灣時間 `08:00` 與 `20:00`）自動執行，確保在 Apify 免費方案「單次上限 10 則」下，單人單日仍可穩定收錄 20 則貼文。
- **上限提醒**：若某次增量抓取剛好抓滿 10 則，系統會自動於 GitHub Actions Summary 與看板額度列顯示警告。
- **額度查詢**：每次執行結束會自動查詢 Apify `/v2/users/me/limits`，將本次花費與本月剩餘額度寫入 `status.json` 並直接顯示於看板上方。
- **手動觸發**：可至 GitHub Repo 的 **Actions → 🔄 Update OSINT Feed → Run workflow** 立即手動抓取。
- **金鑰位置**：`APIFY_TOKEN` 存放於 GitHub Repository Secrets（效期至 `2027-03-12`）。

---

## 本地測試方式

由於瀏覽器安全機制禁止 `file://` 直接透過 `fetch()` 讀取同目錄 JSON，本地預覽請啟動 HTTP 伺服器：

```bash
python3 -m http.server 8000
# 接著開啟 http://localhost:8000/index.html
```
