# Karpathy OSINT Feed

> 一個**零伺服器維運**的自動化情資看板：每日定時擷取 Andrej Karpathy（`@karpathy`）在 X 上的最新長文與技術動態，清洗降噪後儲存為靜態 JSON，並透過 GitHub Pages 即時呈現。

- **線上情資看板**：https://lushinshang.github.io/karpathy-osint-feed/
- **互動式系統流程圖**：https://lushinshang.github.io/karpathy-osint-feed/twitter_pipeline_architecture.html
- **產品需求文件（PRD）**：https://github.com/lushinshang/karpathy-osint-feed/blob/main/PRD.md
- **系統設計文件（SDD）**：https://github.com/lushinshang/karpathy-osint-feed/blob/main/SDD.md
- **GitHub 儲存庫首頁**：https://github.com/lushinshang/karpathy-osint-feed

---

## 系統運作流程

```mermaid
flowchart TD
    A[GitHub Actions<br>每日 16:00 台灣時間排程] -->|注入 APIFY_TOKEN| B[fetch_tweets.py<br>呼叫 Apify 並過濾純回覆]
    B -->|寫入精簡欄位| C[(karpathy_intelligence.json)]
    C -->|自動 Commit & Push| D[GitHub Pages<br>index.html 即時搜尋看板]
```

---

## 專案檔案清單

| 檔案 / 目錄 | 用途 |
| --- | --- |
| [index.html](./index.html) | 靜態情資看板前端（支援多作者切換與關鍵字即時過濾） |
| [targets.json](./targets.json) | 追蹤帳號清單（可隨時增減 X 帳號，支援直接貼 `@handle` 或網址） |
| [fetch_tweets.py](./fetch_tweets.py) | 讀取 `targets.json`，以 `-filter:replies` ＋ 起始日期增量抓取並合併去重 |
| [karpathy_intelligence.json](./karpathy_intelligence.json) | 清洗後的最新推文 JSON 資料集 |
| [.github/workflows/update_feed.yml](./.github/workflows/update_feed.yml) | 每日排程（`0 8 * * *` UTC）與手動觸發自動化 Workflow |
| [twitter_pipeline_architecture.html](./twitter_pipeline_architecture.html) | 可點擊節點與自動導覽的互動式系統架構圖 |
| [PRD.md](./PRD.md) | 產品需求文件（背景痛點、MVP 邊界、功能與非功能需求） |
| [SDD.md](./SDD.md) | 系統設計文件（技術選型權衡、Schema、資安與維運細節） |

---

## 自動化排程與更新方式

- **自動排程**：每天 UTC `08:00`（台灣時間 `16:00`）自動執行，若抓到新推文會自動 commit 回 `main` 分支，GitHub Pages 隨即同步更新。
- **手動觸發**：可至 GitHub Repo 的 **Actions → 🔄 Update OSINT Feed → Run workflow** 立即手動抓取。
- **金鑰位置**：`APIFY_TOKEN` 存放於 GitHub Repository Secrets（不寫入程式碼）。目前 Token 效期至 `2027-03-12`，屆期前更新 Secret 即可。

---

## 本地測試方式

由於瀏覽器安全機制禁止 `file://` 直接透過 `fetch()` 讀取同目錄 JSON，本地預覽請啟動 HTTP 伺服器：

```bash
python3 -m http.server 8000
# 接著開啟 http://localhost:8000/index.html
```

若要在本地單獨測試爬蟲腳本（macOS 建議使用虛擬環境）：

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install requests
export APIFY_TOKEN="你的_APIFY_TOKEN"
python fetch_tweets.py
```
