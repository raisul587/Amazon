import requests
from bs4 import BeautifulSoup
import time
import random

def collect_asins(keywords, max_asins=50):
    all_asins = set()
    headers = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
    "Accept-Encoding": "gzip, deflate, br",
    "Connection": "keep-alive",
    "Cache-Control": "no-cache",
    "Pragma": "no-cache",
    "Referer": "https://www.amazon.com/",
}

    for keyword in keywords:
        print(f"[+] Collecting for keyword: '{keyword}'")
        for page in range(1, 10):  # up to 10 pages per keyword
            url = f"https://www.amazon.com/s?k={keyword.replace(' ', '+')}&page={page}"
            response = requests.get(url, headers=headers)
            
            if response.status_code != 200:
                print(f"   ⚠️ Request failed (status={response.status_code})")
                break

            soup = BeautifulSoup(response.text, "html.parser")
            asin_tags = soup.find_all("div", {"data-asin": True})
            found = 0

            for tag in asin_tags:
                asin = tag.get("data-asin", "").strip()
                if asin and len(asin) == 10 and asin.isalnum():
                    all_asins.add(asin)
                    found += 1
                    if len(all_asins) >= max_asins:
                        break

            print(f"   Page {page}: Found {found} ASINs (Total: {len(all_asins)})")

            if len(all_asins) >= max_asins:
                break

            time.sleep(random.uniform(2, 5))  # small delay to avoid blocking

        if len(all_asins) >= max_asins:
            break

    print(f"\n✅ Total ASINs collected: {len(all_asins)}")
    return list(all_asins)

# Example usage
keywords = ["gaming mouse", "laptop stand", "headphones"]
asin_list = collect_asins(keywords, max_asins=50)

# Save to file
with open("asins.txt", "w") as f:
    for asin in asin_list:
        f.write(asin + "\n")

print("\nSaved to asins.txt")
