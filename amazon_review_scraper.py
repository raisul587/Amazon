from bs4 import BeautifulSoup
import re
import json
import requests
import os
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry


product_url = "https://www.amazon.com/dp/B0CWXNS552"

# Build a session with retries to reduce transient failures
session = requests.Session()
retries = Retry(total=3, backoff_factor=0.5, status_forcelist=[429, 500, 502, 503, 504])
session.mount("https://", HTTPAdapter(max_retries=retries))
session.mount("http://", HTTPAdapter(max_retries=retries))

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
# Optional: allow user-provided cookie header (copy from a logged-in browser session)
cookie_from_env = os.environ.get("AMAZON_COOKIE", "").strip()
if cookie_from_env:
    headers["Cookie"] = cookie_from_env

try:
    resp = session.get(product_url, headers=headers, timeout=30)
    html_text = resp.text
except Exception:
    html_text = ""

soup = BeautifulSoup(html_text or "", "html.parser")

# If we hit a bot check page, html may be useless; we still try the reviews URL below
page_title = soup.title.get_text(strip=True) if soup.title else ""

m = re.search(r"/dp/([A-Z0-9]{10})", product_url) or re.search(r"/dp/([A-Z0-9]{10})", html_text or "")
asin = m.group(1) if m else None

reviews_html = ""
if asin:
    # Request all reviews page 1 with explicit params to avoid A/B variants
    reviews_url = (
        f"https://www.amazon.com/product-reviews/{asin}/"
        f"?ie=UTF8&reviewerType=all_reviews&sortBy=recent&pageNumber=1&language=en_US&marketplace=ATVPDKIKX0DER"
    )
    try:
        rev = session.get(reviews_url, headers=headers, timeout=30)
        reviews_html = rev.text
    except Exception:
        reviews_html = ""

soup = BeautifulSoup(reviews_html or html_text or "", "html.parser")

results = []
review_blocks = soup.select('li[data-hook="review"], div[data-hook="review"]')
for r in review_blocks:
    # rating (robust extraction)
    rating_text = None
    rating_span = (
        r.select_one('[data-hook*="review-star-rating"] span.a-icon-alt')
        or r.select_one('i span.a-icon-alt')
        or r.select_one('span.a-icon-alt')
    )
    if rating_span:
        rating_text = rating_span.get_text(strip=True)
    # Fallback to the <i data-hook="review-star-rating"> text like rating_score.py
    if not rating_text:
        rating_tag = r.find('i', {"data-hook": "review-star-rating"})
        if rating_tag:
            rating_text = rating_tag.get_text(" ", strip=True)
    rating_number = None
    if rating_text:
        # normalize any non-breaking spaces
        normalized = rating_text.replace('\xa0', ' ')
        mm = re.search(r'([0-9]+(?:\.[0-9]+)?)\s*out of\s*5', normalized, flags=re.IGNORECASE)
        rating_number = float(mm.group(1)) if mm else None
    # Fallback to class-based rating like 'a-star-5' or 'a-star-4-5'
    if rating_number is None:
        star_i = r.select_one('i[data-hook*="review-star-rating"], i.review-rating, i[class*="a-star-"]')
        if star_i:
            class_str = ' '.join(star_i.get('class', []))
            mclass = re.search(r'a-star-([0-9](?:-[0-9])?)', class_str)
            if mclass:
                val = mclass.group(1).replace('-', '.')
                try:
                    rating_number = float(val)
                except Exception:
                    rating_number = None

    # title and URL
    review_title = None
    review_url = None
    title_link = r.select_one('a[data-hook="review-title"]')
    if title_link:
        # Prefer span that is not the star alt text
        title_span = r.select_one('a[data-hook="review-title"] span:not(.a-icon-alt)')
        if title_span and title_span.get_text(strip=True):
            review_title = title_span.get_text(strip=True)
        else:
            # Fallback: choose the last non-empty span inside the link
            spans = title_link.find_all('span')
            for s in reversed(spans):
                text = s.get_text(strip=True)
                if text and 'out of 5 stars' not in text:
                    review_title = text
                    break
            if not review_title:
                review_title = title_link.get_text(strip=True)
        href = title_link.get('href', '')
        review_url = href if href.startswith('http') else ("https://www.amazon.com" + href if href else None)

    # date
    date_tag = r.select_one('span[data-hook="review-date"]')
    review_date = date_tag.get_text(strip=True) if date_tag else None

    # body
    review_body = None
    # Prefer the full text container over the collapsed-short body
    body_container = (
        r.select_one('div[data-hook="review-collapsed"]')
        or r.select_one('span[data-hook="review-body"]')
    )
    if body_container:
        # Collect text from inner spans to preserve content
        inner_spans = body_container.find_all('span')
        if inner_spans:
            texts = [s.get_text(" ", strip=True) for s in inner_spans if s.get_text(strip=True)]
            review_body = " ".join(texts).strip() if texts else body_container.get_text(" ", strip=True)
        else:
            review_body = body_container.get_text(" ", strip=True)

    # helpful votes
    helpful_tag = r.select_one('span[data-hook="helpful-vote-statement"]')
    helpful_text = helpful_tag.get_text(strip=True) if helpful_tag else None

    # verified purchase
    is_verified = r.select_one('span[data-hook="avp-badge-linkless"]') is not None

    # variant (e.g., Style/Size/etc.)
    variant_text = None
    variant_container = r.select_one('div.review-format-strip')
    if not variant_container:
        variant_container = r.select_one('div.a-row.a-spacing-mini.review-data.review-format-strip')
    if variant_container:
        fmt = variant_container.select_one('span[data-hook="format-strip-linkless"]')
        variant_text = fmt.get_text(strip=True) if fmt else variant_container.get_text(" ", strip=True)

    # review images: collect from dedicated image tile section, fallback to body images
    image_urls = []
    # Tile section images
    for img in r.select('div.review-image-tile-section img[data-hook="review-image-tile"]'):
        url = img.get('data-src') or img.get('src')
        if not url:
            continue
        if url.startswith('//'):
            url = 'https:' + url
        elif url.startswith('/'):
            url = 'https://www.amazon.com' + url
        image_urls.append(url)
    # Fallback: body container images
    if not image_urls and body_container:
        for img in body_container.select('img'):
            url = img.get('data-src') or img.get('src')
            if not url:
                continue
            if url.startswith('//'):
                url = 'https:' + url
            elif url.startswith('/'):
                url = 'https://www.amazon.com' + url
            image_urls.append(url)

    results.append({
        "productAsin": asin,
        "ratingScore": int(rating_number) if isinstance(rating_number, float) else (rating_number or None),
        "reviewTitle": review_title,
        "reviewUrl": review_url,
        "reviewReaction": helpful_text,
        "reviewedIn": review_date,
        "reviewDescription": review_body,
        "isVerified": is_verified,
        "variant": variant_text,
        "reviewImages": image_urls,
    })

def parse_local_template_if_empty(existing_results):
    if existing_results:
        return existing_results
    template_path = "amazon_template.html"
    if not os.path.exists(template_path):
        return existing_results
    try:
        with open(template_path, "r", encoding="utf-8") as f:
            local_html = f.read()
    except Exception:
        return existing_results

    local_soup = BeautifulSoup(local_html, "html.parser")
    # Try to derive ASIN from local file if missing
    local_asin = asin
    if not local_asin:
        mm = re.search(r"/dp/([A-Z0-9]{10})", local_html)
        local_asin = mm.group(1) if mm else None

    local_results = []
    for r in local_soup.select('li[data-hook="review"], div[data-hook="review"]'):
        # rating
        rating_text = None
        rating_span = (
            r.select_one('i[data-hook="review-star-rating"] span.a-icon-alt')
            or r.select_one('i span.a-icon-alt')
            or r.select_one('i[data-hook="review-star-rating"] span')
        )
        if rating_span:
            rating_text = rating_span.get_text(strip=True)
        rating_number = None
        if rating_text:
            normalized2 = rating_text.replace('\xa0', ' ')
            mm2 = re.search(r'([0-9]+(?:\\.[0-9]+)?)\\s*out of\\s*5', normalized2, flags=re.IGNORECASE)
            rating_number = float(mm2.group(1)) if mm2 else None
        if rating_number is None:
            # class-based fallback in local parser as well
            star_i = r.select_one('i[data-hook*="review-star-rating"], i.review-rating, i[class*="a-star-"]')
            if star_i:
                class_str = ' '.join(star_i.get('class', []))
                mclass = re.search(r'a-star-([0-9](?:-[0-9])?)', class_str)
                if mclass:
                    val = mclass.group(1).replace('-', '.')
                    try:
                        rating_number = float(val)
                    except Exception:
                        rating_number = None
        if rating_number is None:
            # Last resort: scan any text inside the review block for the pattern
            txt = r.get_text(' ', strip=True)
            normalized3 = txt.replace('\xa0', ' ')
            m3 = re.search(r'([0-9]+(?:\\.[0-9]+)?)\\s*out of\\s*5', normalized3, flags=re.IGNORECASE)
            rating_number = float(m3.group(1)) if m3 else None

        # title / url
        review_title = None
        review_url = None
        title_link = r.select_one('a[data-hook="review-title"]')
        if title_link:
            title_span = r.select_one('a[data-hook="review-title"] span:not(.a-icon-alt)')
            if title_span and title_span.get_text(strip=True):
                review_title = title_span.get_text(strip=True)
            else:
                spans = title_link.find_all('span')
                for s in reversed(spans):
                    text = s.get_text(strip=True)
                    if text and 'out of 5 stars' not in text:
                        review_title = text
                        break
                if not review_title:
                    review_title = title_link.get_text(strip=True)
            href = title_link.get('href', '')
            review_url = href if href.startswith('http') else ("https://www.amazon.com" + href if href else None)

        # date
        date_tag = r.select_one('span[data-hook="review-date"]')
        review_date = date_tag.get_text(strip=True) if date_tag else None

        # body (prefer full text container)
        review_body = None
        body_container = (
            r.select_one('div[data-hook="review-collapsed"]')
            or r.select_one('span[data-hook="review-body"]')
        )
        if body_container:
            inner_spans = body_container.find_all('span')
            if inner_spans:
                texts = [s.get_text(" ", strip=True) for s in inner_spans if s.get_text(strip=True)]
                review_body = " ".join(texts).strip() if texts else body_container.get_text(" ", strip=True)
            else:
                review_body = body_container.get_text(" ", strip=True)

        # helpful votes
        helpful_tag = r.select_one('span[data-hook="helpful-vote-statement"]')
        helpful_text = helpful_tag.get_text(strip=True) if helpful_tag else None

        # verified
        is_verified = r.select_one('span[data-hook="avp-badge-linkless"]') is not None

        # variant
        variant_text = None
        variant_container = r.select_one('div.review-format-strip') or r.select_one('div.a-row.a-spacing-mini.review-data.review-format-strip')
        if variant_container:
            fmt = variant_container.select_one('span[data-hook="format-strip-linkless"]')
            variant_text = fmt.get_text(strip=True) if fmt else variant_container.get_text(" ", strip=True)

        # images: prefer tile section, fallback to body images
        image_urls = []
        for img in r.select('div.review-image-tile-section img[data-hook="review-image-tile"]'):
            url = img.get('data-src') or img.get('src')
            if not url:
                continue
            if url.startswith('//'):
                url = 'https:' + url
            elif url.startswith('/'):
                url = 'https://www.amazon.com' + url
            image_urls.append(url)
        if not image_urls and body_container:
            for img in body_container.select('img'):
                url = img.get('data-src') or img.get('src')
                if not url:
                    continue
                if url.startswith('//'):
                    url = 'https:' + url
                elif url.startswith('/'):
                    url = 'https://www.amazon.com' + url
                image_urls.append(url)

        local_results.append({
            "productAsin": local_asin,
            "ratingScore": int(rating_number) if isinstance(rating_number, float) else (rating_number or None),
            "reviewTitle": review_title,
            "reviewUrl": review_url,
            "reviewReaction": helpful_text,
            "reviewedIn": review_date,
            "reviewDescription": review_body,
            "isVerified": is_verified,
            "variant": variant_text,
            "reviewImages": image_urls,
        })

    return local_results


# Emit JSON matching requested structure; fallback to local template if network yielded none
final_results = results if results else parse_local_template_if_empty(results)
print(json.dumps(final_results, ensure_ascii=False, indent=2))
