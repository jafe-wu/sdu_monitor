"""页面抓取 + 详情获取"""
import requests
from bs4 import BeautifulSoup
import re
from datetime import datetime
from urllib.parse import urljoin

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "zh-CN,zh;q=0.9",
}


def fetch_html(url):
    try:
        r = requests.get(url, headers=HEADERS, timeout=15)
        r.encoding = "utf-8"
        return r.text
    except Exception as e:
        print(f"  [ERROR] {url}: {e}")
        return None


def parse_youth(html, base_url):
    soup = BeautifulSoup(html, "html.parser")
    items = []
    for li in soup.select("div.text-list ul li"):
        a = li.find("a")
        if not a or not a.get("href"):
            continue
        title = a.get_text(strip=True)
        link = urljoin(base_url, a["href"])
        date_div = li.find("div", class_="date")
        if not date_div:
            continue
        day = date_div.find("p")
        span = date_div.find("span")
        if day and span:
            date_str = f"{span.get_text(strip=True)}-{day.get_text(strip=True).zfill(2)}"
        else:
            continue
        items.append({"title": title, "link": link, "date": date_str})
    return items


def parse_view_xsyg(html, base_url):
    soup = BeautifulSoup(html, "html.parser")
    items = []
    for li in soup.select("li[id^='line_u']"):
        a = li.find("a")
        if not a or not a.get("href"):
            continue
        h3 = a.find("h3")
        if not h3:
            continue
        title = h3.get_text(strip=True)
        link = urljoin(base_url, a["href"])
        h4 = a.find("h4", class_="time")
        time_str = h4.get_text(strip=True) if h4 else ""
        date_match = re.match(r"(\d+)月(\d+)日", time_str)
        if date_match:
            now = datetime.now()
            date_str = f"{now.year}-{date_match.group(1).zfill(2)}-{date_match.group(2).zfill(2)}"
        else:
            date_str = datetime.now().strftime("%Y-%m-%d")
        items.append({"title": title, "link": link, "date": date_str, "time": time_str})
    return items


def parse_view_xydt(html, base_url):
    soup = BeautifulSoup(html, "html.parser")
    items = []
    for li in soup.select("li[id^='line_u']"):
        a = li.find("a")
        if not a or not a.get("href"):
            continue
        h3 = a.find("h3")
        if not h3:
            continue
        title = h3.get_text(strip=True)
        link = urljoin(base_url, a["href"])
        em = a.find("em")
        date_str = em.get_text(strip=True) if em else "unknown"
        items.append({"title": title, "link": link, "date": date_str})
    return items


def parse_online(html, base_url):
    soup = BeautifulSoup(html, "html.parser")
    items = []
    for a in soup.select("a.item"):
        title_div = a.find("div", class_="title")
        date_div = a.find("div", class_="date")
        if not title_div or not a.get("href"):
            continue
        title = title_div.get_text(strip=True)
        link = urljoin(base_url, a["href"])
        date_str = date_div.get_text(strip=True) if date_div else "unknown"
        items.append({"title": title, "link": link, "date": date_str})
    return items


def parse_control(html, base_url):
    soup = BeautifulSoup(html, "html.parser")
    items = []
    for li in soup.select("div.listbox ul.list li"):
        a = li.find("a")
        if not a or not a.get("href"):
            continue
        title = a.get_text(strip=True)
        link = urljoin(base_url, a["href"])
        span = li.find("span")
        date_str = span.get_text(strip=True) if span else "unknown"
        items.append({"title": title, "link": link, "date": date_str})
    return items


PARSERS = {
    "youth": parse_youth,
    "view_xsyg": parse_view_xsyg,
    "view_xydt": parse_view_xydt,
    "online": parse_online,
    "control": parse_control,
}


def scrape_all(sources):
    """抓取所有源"""
    import hashlib
    all_items = []
    for src in sources:
        name = src["name"]
        url = src["url"]
        src_type = src["type"]
        print(f"  抓取: {name} ({url})")
        html = fetch_html(url)
        if not html:
            print(f"    [FAIL]")
            continue
        parser = PARSERS.get(src_type)
        if not parser:
            print(f"    [SKIP] unknown type: {src_type}")
            continue
        try:
            items = parser(html, url)
            for item in items:
                item["source"] = name
                item["id"] = hashlib.md5(item["link"].encode()).hexdigest()
                all_items.append(item)
            print(f"    {len(items)} 条")
        except Exception as e:
            print(f"    [ERROR] {e}")
    print(f"  总计: {len(all_items)} 条")
    return all_items



def fetch_detail(url, src_type):
    """获取详情页内容"""
    import re
    html = fetch_html(url)
    if not html:
        return ""
    soup = BeautifulSoup(html, "html.parser")
    # 移除 script/style
    for tag in soup(["script", "style", "nav", "footer"]):
        tag.decompose()
    text = soup.get_text()
    text = re.sub(r'\n\s*\n', '\n', text)
    return text[:3000]