import requests
from bs4 import BeautifulSoup
import re
import time
import os
import asyncio
try:
    import aiohttp
except Exception:
    aiohttp = None
amazon_domain = "amazon.com"

# Headers to mimic a real browser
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


def get_soup_with_retry(asin: str, attempts: int = 3, delay: float = 1.0):
    url = f"https://www.{amazon_domain}/dp/{asin}"
    last_exc = None
    for i in range(attempts):
        try:
            resp = requests.get(url, headers=headers, timeout=30)
            if resp.status_code == 200 and resp.text:
                return BeautifulSoup(resp.content, "html.parser")
        except Exception as e:
            last_exc = e
        time.sleep(delay)
    if last_exc:
        return None
    return None

def parse_product_page(soup: BeautifulSoup, asin: str):
    title_tag = soup.find("span", id="productTitle")
    title = title_tag.get_text(strip=True) if title_tag else None

    thumbnail_tag = soup.find("img", id="landingImage")
    thumbnail_url = thumbnail_tag.get("src") if thumbnail_tag else None

    desc_tag = soup.find("div", id="productDescription")
    product_description = desc_tag.get_text(strip=True) if desc_tag else None

    price = None
    price_tag = soup.find("span", class_="a-price")
    if price_tag:
        offscreen = price_tag.find("span", class_="a-offscreen")
        if offscreen:
            price = offscreen.get_text(strip=True)
    if not price:
        offscreen_tag = soup.find("span", class_="aok-offscreen")
        if offscreen_tag:
            price = offscreen_tag.get_text(strip=True)
    if not price:
        tr_price = soup.find("td", class_="a-span12")
        if tr_price:
            span_price = tr_price.find("span", class_="a-offscreen")
            if span_price:
                price = span_price.get_text(strip=True)
    if price:
        price = price.replace("\n", "").strip()

    brand = None
    brand_row = soup.find("tr", class_="po-brand")
    if brand_row:
        brand_cell = brand_row.find("span", class_="a-size-base po-break-word")
        if brand_cell:
            brand = brand_cell.get_text(strip=True)
    if not brand:
        for row in soup.find_all("tr"):
            header = row.find("td", class_="a-span3")
            if header and "Brand" in header.get_text(strip=True):
                value = row.find("td", class_="a-span9")
                if value:
                    brand = value.get_text(strip=True)
                    break

    rating_tag = soup.find("span", class_="a-icon-alt")
    rating_text = rating_tag.get_text(strip=True) if rating_tag else ""
    rating_match = re.search(r"([\d.]+)", rating_text)
    rating = rating_match.group(1) if rating_match else None

    review_tag = soup.find("span", id="acrCustomerReviewText")
    review_text = review_tag.get_text(strip=True) if review_tag else ""
    review_match = re.search(r"([\d,]+)", review_text)
    review_count = review_match.group(1).replace(",", "") if review_match else None

    breadcrumb_ul = soup.find("ul", class_="a-unordered-list a-horizontal a-size-small")
    if breadcrumb_ul:
        crumbs = [li.get_text(strip=True) for li in breadcrumb_ul.find_all("a", class_="a-link-normal")]
        breadcrumb_text = " > ".join(crumbs)
    else:
        breadcrumb_text = None

    # Normalize numeric fields
    def to_float(val):
        try:
            return float(val) if val is not None else None
        except Exception:
            m = re.search(r"([0-9]+(?:\.[0-9]+)?)", str(val))
            return float(m.group(1)) if m else None

    def to_int(val):
        try:
            return int(val) if val is not None else None
        except Exception:
            m = re.search(r"([0-9]+)", str(val).replace(",", ""))
            return int(m.group(1)) if m else None

    stars = to_float(rating)
    reviews_count = to_int(review_count)
    price_value = None
    if price:
        mprice = re.search(r"([0-9]+(?:\.[0-9]+)?)", price)
        price_value = float(mprice.group(1)) if mprice else None

    result = {
        "thumbnailImage": thumbnail_url,
        "asin": asin,
        "title": title,
        "description": product_description,
        "brand": brand,
        "stars": stars,
        "reviewsCount": reviews_count,
        "price.value": price_value,
        "breadCrumbs": breadcrumb_text,
        "url": f"https://www.amazon.com/gp/product/{asin}?smid=",
    }

    return result

def scrape_asin(asin: str):
    soup = get_soup_with_retry(asin, attempts=3, delay=1.0)
    if not soup:
        return None
    return parse_product_page(soup, asin)

def read_asins(file_path: str):
    if not os.path.exists(file_path):
        return []
    asins = []
    with open(file_path, "r", encoding="utf-8") as f:
        for line in f:
            token = line.strip()
            if not token:
                continue
            asins.append(token)
    return asins

def main():
    asin_list = read_asins("asins.txt")
    if not asin_list:
        asin_list = ["B00GU4F4OM"]
    results = []
    for a in asin_list:
        data = scrape_asin(a)
        if data:
            results.append(data)
    import json
    print(json.dumps(results, ensure_ascii=False, indent=2))

async def async_fetch_asin(session: "aiohttp.ClientSession", asin: str, attempts: int = 3, delay: float = 0.5):
    url = f"https://www.{amazon_domain}/gp/product/{asin}?smid="
    last_exc = None
    for i in range(attempts):
        try:
            async with session.get(f"https://www.{amazon_domain}/dp/{asin}", timeout=30) as resp:
                if resp.status == 200:
                    text = await resp.text()
                    if text:
                        return BeautifulSoup(text, "html.parser")
        except Exception as e:
            last_exc = e
        await asyncio.sleep(delay)
    return None

async def async_main():
    asin_list = read_asins("asins.txt")
    if not asin_list:
        asin_list = ["B00GU4F4OM"]
    results = []
    headers_local = headers.copy()
    cookie_from_env = os.environ.get("AMAZON_COOKIE", "").strip()
    if cookie_from_env:
        headers_local["Cookie"] = cookie_from_env
    connector = aiohttp.TCPConnector(limit=10) if aiohttp else None
    async with aiohttp.ClientSession(headers=headers_local, connector=connector) as session:
        sem = asyncio.Semaphore(10)

        async def fetch_and_parse(a):
            async with sem:
                soup = await async_fetch_asin(session, a)
                if soup:
                    data = parse_product_page(soup, a)
                    if data:
                        results.append(data)

        tasks = [fetch_and_parse(a) for a in asin_list]
        await asyncio.gather(*tasks)

    import json
    print(json.dumps(results, ensure_ascii=False, indent=2))

if __name__ == "__main__":
    use_async = os.environ.get("USE_ASYNC", "0") == "1"
    if use_async and aiohttp is not None:
        asyncio.run(async_main())
    else:
        main()
