import os
import json
import requests
import time

APIFY_TOKEN = os.environ.get("APIFY_TOKEN")
if not APIFY_TOKEN:
    raise ValueError("環境變數 APIFY_TOKEN 尚未設定")

def fetch_karpathy_tweets():
    print("🚀 準備呼叫 Apify API 獲取推文...")
    run_url = f"https://api.apify.com/v2/acts/apidojo~tweet-scraper/runs?token={APIFY_TOKEN}"
    payload = {
        "searchTerms": ["from:karpathy"],
        "maxItems": 20,              
        "sort": "Latest",            
        "tweetLanguage": "en"
    }
    response = requests.post(run_url, json=payload)
    if response.status_code != 201:
        print(f"❌ 啟動失敗: {response.text}")
        return
    run_data = response.json()['data']
    run_id = run_data['id']
    dataset_id = run_data['defaultDatasetId']
    print(f"✅ 爬蟲任務已啟動 (Run ID: {run_id})")
    
    status_url = f"https://api.apify.com/v2/actor-runs/{run_id}?token={APIFY_TOKEN}"
    while True:
        status_res = requests.get(status_url).json()['data']
        status = status_res['status']
        print(f"⏳ 執行狀態: {status}...")
        if status == 'SUCCEEDED': break
        elif status in ['FAILED', 'ABORTED', 'TIMED-OUT']:
            print("❌ 爬蟲執行失敗！")
            return
        time.sleep(5)
        
    print("📥 正在下載結果資料...")
    dataset_url = f"https://api.apify.com/v2/datasets/{dataset_id}/items?token={APIFY_TOKEN}"
    tweets = requests.get(dataset_url).json()
    
    clean_data = []
    for tweet in tweets:
        if tweet.get('isReply', False): continue
        clean_data.append({
            "id": tweet.get("id"),
            "created_at": tweet.get("createdAt"),
            "text": tweet.get("text"),
            "url": tweet.get("url"),
            "retweet_count": tweet.get("retweetCount", 0),
            "like_count": tweet.get("likeCount", 0)
        })
        
    with open("karpathy_intelligence.json", "w", encoding="utf-8") as f:
        json.dump(clean_data, f, ensure_ascii=False, indent=2)
    print(f"🎉 成功抓取並清洗了 {len(clean_data)} 筆推文！")

if __name__ == "__main__":
    fetch_karpathy_tweets()
