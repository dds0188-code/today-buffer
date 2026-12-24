#!/usr/bin/env python3
"""Collect only publicly visible lunch posts whose publication date is verified as today (KST). Kakao menu cards use public og:image OCR."""
import json, os, re, subprocess
from datetime import datetime
from zoneinfo import ZoneInfo

TZ = ZoneInfo("Asia/Seoul")
TODAY = datetime.now(TZ).date()
TODAY_ISO = TODAY.isoformat()
CHANNELS = [
    {"id":"ace","name":"에이스한식뷔페","url":"https://www.instagram.com/acekoreanbuffet/","platform":"instagram"},
    {"id":"bab","name":"밥프로","url":"https://www.instagram.com/bab_pro_/","platform":"instagram"},
    {"id":"mom","name":"엄마의부엌","url":"https://pf.kakao.com/_jceEn","platform":"kakao"},
]

def unknown(reason):
    return {"status":"unknown","menu":None,"post_date":None,"reason":reason}

def ocr_image(data):
    try:
        p = subprocess.run(["tesseract","stdin","stdout","-l","kor+eng","--psm","6"],
            input=data, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=25)
        return p.stdout.decode("utf-8","replace")
    except Exception:
        return ""

def kst_date_from_iso(value):
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(value.replace("Z","+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=TZ)
        return dt.astimezone(TZ).date()
    except Exception:
        return None

def clean_text(value):
    value = re.sub(r"\u200b|\ufeff", "", value or "")
    value = re.sub(r"[ \t]+", " ", value)
    value = re.sub(r"\n[ \t]*\n+", "\n", value)
    return value.strip()

def openrss_instagram_today(username):
    """Try independent public RSS mirrors; require today's KST date and readable menu text."""
    import urllib.request, urllib.error, xml.etree.ElementTree as ET
    from email.utils import parsedate_to_datetime
    from html.parser import HTMLParser

    class TextExtractor(HTMLParser):
        def __init__(self):
            super().__init__(); self.parts=[]
        def handle_data(self, data):
            if data and data.strip(): self.parts.append(data.strip())

    feed_urls = [
        ("OpenRSS", "https://openrss.org/feed/www.instagram.com/" + username),
        ("OpenRSS-direct", "https://openrss.org/www.instagram.com/" + username),
        ("RSSHub-Picuki", "https://rsshub.app/picuki/profile/" + username + "/0"),
    ]

    def local(tag):
        return tag.rsplit("}",1)[-1].lower()

    for source_name, feed_url in feed_urls:
        request = urllib.request.Request(feed_url, headers={
            "User-Agent":"Mozilla/5.0 (compatible; TodayBuffer/1.0)",
            "Accept":"application/rss+xml, application/atom+xml, application/xml, text/xml"
        })
        try:
            with urllib.request.urlopen(request, timeout=18) as response:
                raw=response.read(2500000)
            root=ET.fromstring(raw)
        except urllib.error.HTTPError as exc:
            print(f"[{source_name}] {username}: HTTP {exc.code}")
            continue
        except Exception as exc:
            print(f"[{source_name}] {username}: {type(exc).__name__}")
            continue

        entries=[e for e in root.iter() if local(e.tag) in ("item","entry")][:20]
        print(f"[{source_name}] {username}: {len(entries)} feed entries")
        for item in entries:
            fields={}; image_urls=[]
            for node in item.iter():
                name=local(node.tag); value=(node.text or "").strip()
                if value and name not in fields: fields[name]=value
                if name in ("enclosure","content","thumbnail") and node.attrib.get("url"):
                    image_urls.append(node.attrib["url"])
                if name=="link" and node.attrib.get("href") and node.attrib.get("type","").startswith("image/"):
                    image_urls.append(node.attrib["href"])

            raw_date=fields.get("pubdate") or fields.get("published") or fields.get("updated") or fields.get("date")
            post_date=None
            if raw_date:
                try:
                    dt=parsedate_to_datetime(raw_date)
                    if dt.tzinfo is None: dt=dt.replace(tzinfo=TZ)
                    post_date=dt.astimezone(TZ).date()
                except Exception:
                    post_date=kst_date_from_iso(raw_date)
            if post_date != TODAY:
                continue

            text_fields=[fields.get(k,"") for k in ("title","description","encoded","summary","content")]
            extractor=TextExtractor()
            try:
                extractor.feed("\n".join(text_fields))
                menu=clean_text("\n".join(extractor.parts))
            except Exception:
                menu=clean_text(" ".join(text_fields))

            if len(menu)<18:
                for image_url in image_urls[:4]:
                    try:
                        req=urllib.request.Request(image_url,headers={"User-Agent":"Mozilla/5.0"})
                        with urllib.request.urlopen(req,timeout=12) as img:
                            image_data=img.read(8000000)
                        menu=clean_text(menu+"\n"+ocr_image(image_data))
                        if len(menu)>=18: break
                    except Exception:
                        continue

            if len(menu)>=18:
                return {"status":"confirmed","menu":menu[:1600],"post_date":TODAY_ISO,
                        "reason":f"{source_name} 공개 피드의 게시 날짜와 캡션/이미지 문구 확인"}
    return None

def public_viewer_instagram_today(username):
    """Try independent public-profile viewers without credentials; verify each post date."""
    try:
        from playwright.sync_api import sync_playwright
    except Exception:
        return None
    viewers = [
        ("PicMany", f"https://picmany.com/{username}"),
        ("Imginn", f"https://imginn.com/{username}"),
        ("Pixnoy", f"https://www.pixnoy.com/profile/{username}/"),
    ]
    with sync_playwright() as p:
        browser = None
        try:
            browser = p.chromium.launch(headless=True, args=["--no-sandbox"])
            context = browser.new_context(viewport={"width":1280,"height":1000},
                user_agent="Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/131.0.0.0 Safari/537.36")
            for label, profile_url in viewers:
                page = context.new_page()
                try:
                    response = page.goto(profile_url, wait_until="domcontentloaded", timeout=25000)
                    page.wait_for_timeout(1800)
                    status = getattr(response, "status", None)
                    if status and status >= 400:
                        print(f"[{label}] {username}: HTTP {status}")
                        page.close()
                        continue
                    links = page.locator("a[href]").evaluate_all(
                        """els => [...new Set(els.map(a => a.href).filter(h =>
                          /\\/(p|reel|tv|post|posts)\\//i.test(h)))].slice(0,25)""")
                    print(f"[{label}] {username}: {len(links)} post candidates")
                    for post_url in links:
                        try:
                            post = context.new_page()
                            detail = post.goto(post_url, wait_until="domcontentloaded", timeout=20000)
                            post.wait_for_timeout(900)
                            if getattr(detail, "status", 200) >= 400:
                                post.close(); continue
                            date_values = post.locator(
                                "time[datetime], meta[property='article:published_time'], meta[property='og:published_time']"
                            ).evaluate_all("""els => els.map(e => e.getAttribute('datetime') ||
                              e.getAttribute('content')).filter(Boolean)""")
                            verified_date = None
                            for value in date_values:
                                verified_date = kst_date_from_iso(value)
                                if verified_date:
                                    break
                            if verified_date != TODAY:
                                post.close(); continue
                            parts = []
                            for selector in ["article", "main", "meta[property='og:description']",
                                             "meta[name='description']"]:
                                try:
                                    node = post.locator(selector).first
                                    if selector.startswith("meta"):
                                        value = node.get_attribute("content", timeout=700)
                                    else:
                                        value = node.inner_text(timeout=1800)
                                    if value: parts.append(value)
                                except Exception:
                                    pass
                            try:
                                parts.extend(post.locator("img[alt]").evaluate_all(
                                    "els => els.map(e => e.alt).filter(Boolean)"))
                            except Exception:
                                pass
                            menu = clean_text("\\n".join(parts))
                            if len(menu) < 25:
                                try:
                                    img = post.locator("main img, article img").last
                                    if img.is_visible(timeout=800):
                                        menu = clean_text(menu + "\\n" + ocr_image(img.screenshot(timeout=4000)))
                                except Exception:
                                    pass
                            post.close()
                            if len(menu) >= 12:
                                print(f"[{label}] {username}: today's post verified")
                                return {"status":"confirmed","menu":menu[:1600],
                                    "post_date":TODAY_ISO,
                                    "reason":f"{label} 공개 게시물의 게시 시각과 캡션/이미지 문구 확인"}
                        except Exception as exc:
                            try: post.close()
                            except Exception: pass
                            print(f"[{label}] {username} post: {type(exc).__name__}")
                except Exception as exc:
                    print(f"[{label}] {username}: {type(exc).__name__}")
                finally:
                    try: page.close()
                    except Exception: pass
            return None
        finally:
            if browser:
                try: browser.close()
                except Exception: pass

def search_index_instagram_today(username):
    """Discover public post permalinks through Bing RSS, then verify the original post's timestamp via its public embed."""
    import urllib.request, urllib.parse, xml.etree.ElementTree as ET
    from email.utils import parsedate_to_datetime
    from html import unescape
    query = f'site:instagram.com/{username}/ (오늘의 메뉴 OR 점심 OR 한식뷔페 OR 메뉴) after:{TODAY_ISO} before:{(TODAY.fromordinal(TODAY.toordinal()+1)).isoformat()}'
    feed_url = "https://www.bing.com/search?format=rss&q=" + urllib.parse.quote(query)
    req = urllib.request.Request(feed_url, headers={"User-Agent":"Mozilla/5.0 (compatible; TodayBuffer/1.0)", "Accept":"application/rss+xml, application/xml"})
    try:
        with urllib.request.urlopen(req, timeout=15) as response:
            root = ET.fromstring(response.read(1500000))
    except Exception as exc:
        print(f"[Bing-RSS] {username}: {type(exc).__name__}")
        return None
    candidates = []
    for item in root.findall(".//item")[:12]:
        link = (item.findtext("link") or "").strip()
        title = unescape(item.findtext("title") or "")
        desc = unescape(item.findtext("description") or "")
        if re.search(r"instagram\.com/(p|reel|tv)/", link):
            candidates.append((link, title, desc))
    print(f"[Bing-RSS] {username}: {len(candidates)} post candidates")
    for post_url, title, desc in candidates:
        try:
            # The public embed is a separate rendering endpoint; do not rely on profile access.
            embed_url = post_url.rstrip("/") + "/embed/captioned/"
            request = urllib.request.Request(embed_url, headers={"User-Agent":"Mozilla/5.0", "Referer":"https://www.instagram.com/"})
            with urllib.request.urlopen(request, timeout=15) as response:
                page = response.read(2500000).decode("utf-8","replace")
            dates = re.findall(r'<time[^>]+datetime=["\']([^"\']+)["\']', page, re.I)
            dates += re.findall(r'<meta[^>]+(?:property|name)=["\'](?:article:published_time|og:published_time)["\'][^>]+content=["\']([^"\']+)["\']', page, re.I)
            published = next((kst_date_from_iso(x) for x in dates if kst_date_from_iso(x)), None)
            if published != TODAY:
                continue
            meta = re.findall(r'<meta[^>]+(?:property|name)=["\'](?:og:description|description)["\'][^>]+content=["\']([^"\']*)["\']', page, re.I)
            menu = clean_text(unescape(" ".join([title, desc] + meta)))
            image_urls = re.findall(r'<meta[^>]+property=["\']og:image["\'][^>]+content=["\']([^"\']+)["\']', page, re.I)
            if len(menu) < 18:
                for image_url in image_urls[:3]:
                    try:
                        img_req = urllib.request.Request(unescape(image_url), headers={"User-Agent":"Mozilla/5.0"})
                        with urllib.request.urlopen(img_req, timeout=12) as img:
                            menu = clean_text(menu + "\n" + ocr_image(img.read(8000000)))
                        if len(menu) >= 18: break
                    except Exception:
                        continue
            if len(menu) >= 8:
                print(f"[Bing-RSS/embed] {username}: today's original post timestamp verified")
                return {"status":"confirmed","menu":menu[:1600],"post_date":TODAY_ISO,
                        "reason":"검색 색인에서 찾은 공개 게시물의 원본 embed 게시 시각과 캡션/이미지 확인"}
        except Exception as exc:
            print(f"[Bing-RSS/embed] {username}: {type(exc).__name__}")
            continue
    return None

def instagram_today(url):
    username = url.rstrip("/").split("/")[-1]
    rss_result = openrss_instagram_today(username)
    if rss_result:
        print("[OpenRSS] " + username + ": today's post and menu text verified")
        return rss_result
    indexed_result = search_index_instagram_today(username)
    if indexed_result:
        return indexed_result
    viewer_result = public_viewer_instagram_today(username)
    if viewer_result:
        return viewer_result
    try:
        from playwright.sync_api import sync_playwright
    except Exception as e:
        return unknown("Playwright 사용 불가: "+type(e).__name__)
    browser = None
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True, args=["--no-sandbox"])
            page = browser.new_page(viewport={"width":412,"height":915}, device_scale_factor=1)
            response = page.goto(url, wait_until="domcontentloaded", timeout=45000)
            page.wait_for_timeout(1800)
            # Close Instagram's public-view login/app prompt when a visible X/close control exists.
            try:
                page.evaluate("""() => {
                  const visible = e => !!(e && (e.offsetWidth || e.offsetHeight || e.getClientRects().length));
                  const dialogs = [...document.querySelectorAll('[role="dialog"]')].filter(visible);
                  const candidates = [...document.querySelectorAll('button,[role="button"],svg[aria-label]')].filter(visible);
                  const close = candidates.find(e => /close|닫기|취소|not now|나중에/i.test(
                    [e.getAttribute('aria-label'), e.getAttribute('title'), e.innerText].filter(Boolean).join(' ')
                  )) || dialogs.flatMap(d => [...d.querySelectorAll('button,[role="button"],svg[aria-label]')]).find(visible);
                  if (close) close.click();
                }""")
                page.wait_for_timeout(800)
            except Exception:
                pass
            # Prefer Instagram's public profile JSON when available; it exposes exact
            # publication timestamps and captions more reliably than visible grid tiles.
            username = url.rstrip("/").split("/")[-1]
            try:
                api_url = f"https://www.instagram.com/api/v1/users/web_profile_info/?username={username}"
                api_response = page.request.get(api_url, headers={
                    "x-ig-app-id":"936619743392459",
                    "User-Agent":"Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131.0.0.0 Safari/537.36",
                    "Referer":url
                }, timeout=12000)
                if api_response.ok:
                    payload = api_response.json()
                    user = (payload.get("data") or {}).get("user") or {}
                    edges = ((user.get("edge_owner_to_timeline_media") or {}).get("edges") or [])
                    for edge in edges[:18]:
                        node = edge.get("node") or {}
                        published = datetime.fromtimestamp(int(node.get("taken_at_timestamp",0)), TZ).date() if node.get("taken_at_timestamp") else None
                        if published != TODAY:
                            continue
                        caption_edges = ((node.get("edge_media_to_caption") or {}).get("edges") or [])
                        caption = caption_edges[0].get("node",{}).get("text","") if caption_edges else ""
                        alt = node.get("accessibility_caption","")
                        menu = clean_text(caption+"\n"+alt)
                        # Carousel posts often put the menu card on the final slide.
                        # Inspect every public image in upload order, not just display_url.
                        image_urls = []
                        if node.get("display_url"):
                            image_urls.append(node["display_url"])
                        sidecar = node.get("edge_sidecar_to_children") or {}
                        for child_edge in (sidecar.get("edges") or []):
                            child = child_edge.get("node") or {}
                            image_url = child.get("display_url") or child.get("thumbnail_src")
                            if image_url and image_url not in image_urls:
                                image_urls.append(image_url)
                        ocr_parts = []
                        for image_url in image_urls[:20]:
                            try:
                                image_response = page.request.get(image_url, timeout=12000)
                                if image_response.ok:
                                    text_on_image = clean_text(ocr_image(image_response.body()))
                                    if text_on_image:
                                        ocr_parts.append(text_on_image)
                            except Exception:
                                continue
                        if ocr_parts:
                            menu = clean_text(menu+"\\n"+"\\n".join(ocr_parts))
                        if len(menu) >= 8:
                            return {"status":"confirmed","menu":menu[:1600],"post_date":TODAY_ISO,
                                    "reason":"Instagram 공개 프로필 데이터의 게시 타임스탬프와 캡션/이미지 확인"}
            except Exception:
                pass
            # Dismiss Instagram's app-install prompt where possible.
            for selector in ['[role="dialog"] button[aria-label="Close"]',
                             'button[aria-label="Close"]',
                             'div[role="dialog"] svg[aria-label="Close"]']:
                try:
                    button = page.locator(selector).first
                    if button.is_visible(timeout=500):
                        button.click(timeout=1000)
                        page.wait_for_timeout(700)
                        break
                except Exception:
                    pass
            try:
                body = page.locator("body").inner_text(timeout=2500)
                if any(x in body for x in ("앱에서","Instagram 열기","Open in app")):
                    page.mouse.click(390, 85)
                    page.wait_for_timeout(1000)
            except Exception:
                pass
            # Scroll once or twice so more public post links are present in the DOM.
            for _ in range(2):
                page.mouse.wheel(0, 700)
                page.wait_for_timeout(700)
            hrefs = page.locator('a[href*="/p/"], a[href*="/reel/"], a[href*="/tv/"]').evaluate_all(
                "(els) => [...new Set(els.map(a => a.href).filter(Boolean))]")
            hrefs = hrefs[:15]
            if not hrefs:
                status = getattr(response, "status", None)
                if status and status >= 400:
                    return unknown(f"Instagram 공개 프로필 HTTP {status}; 게시물 링크를 가져오지 못함")
                return unknown("Instagram 공개 프로필에서 게시물 링크를 가져오지 못함(로그인/앱 안내 또는 접근 제한 가능)")

            for post_url in hrefs:
                try:
                    page.goto(post_url, wait_until="domcontentloaded", timeout=30000)
                    page.wait_for_timeout(1800)
                    dates = page.locator("time[datetime]").evaluate_all(
                        "(els) => els.map(e => e.getAttribute('datetime')).filter(Boolean)")
                    post_date = next((kst_date_from_iso(v) for v in dates if kst_date_from_iso(v)), None)
                    # Do not infer a publication date from the profile order or image contents.
                    if post_date != TODAY:
                        continue
                    parts = []
                    try:
                        parts.append(page.locator("article").first.inner_text(timeout=2500))
                    except Exception:
                        pass
                    for selector in ['meta[property="og:description"]','meta[name="description"]']:
                        try:
                            value = page.locator(selector).first.get_attribute("content", timeout=700)
                            if value: parts.append(value)
                        except Exception:
                            pass
                    try:
                        alts = page.locator("article img[alt]").evaluate_all(
                            "(els) => els.map(e => e.alt).filter(Boolean)")
                        parts.extend(alts)
                    except Exception:
                        pass
                    menu_text = clean_text("\n".join(parts))
                    # If caption/alt text is sparse, OCR the actual post image, not the tiny profile tile.
                    if len(menu_text) < 25:
                        try:
                            image = page.locator("article img").last
                            if image.is_visible(timeout=1000):
                                menu_text = clean_text(menu_text+"\n"+ocr_image(image.screenshot(timeout=5000)))
                        except Exception:
                            pass
                    menu_text = re.sub(r"^.*?\b(?:\d+\s*(?:likes|comments))\b", "", menu_text, flags=re.I|re.S).strip()
                    if len(menu_text) >= 8:
                        return {"status":"confirmed","menu":menu_text[:1600],"post_date":TODAY_ISO,
                                "reason":"개별 공개 게시물의 게시 시각(time)과 캡션/이미지 문구 확인"}
                except Exception:
                    continue
            return unknown("공개 게시물은 열렸지만 개별 게시물의 게시일이 오늘(KST)이고 메뉴 문구도 확인되는 게시물을 찾지 못함")
    except Exception as e:
        return unknown("Instagram 공개 게시물 열람 실패: "+type(e).__name__)
    finally:
        if browser:
            try: browser.close()
            except Exception: pass

def kakao_today():
    url = "https://pf.kakao.com/_jceEn"
    browser = None
    try:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True, args=["--no-sandbox"])
            page = browser.new_page(viewport={"width":1280,"height":1000})
            response = page.goto(url, wait_until="domcontentloaded", timeout=40000)
            page.wait_for_timeout(3500)
            # Open the channel's public posts list from its landing page.
            try:
                posts_link = page.locator('a[href*="/posts"]').first
                if posts_link.is_visible(timeout=1200):
                    posts_href = posts_link.get_attribute("href")
                    if posts_href:
                        page.goto(posts_href if posts_href.startswith("http") else "https://pf.kakao.com" + posts_href,
                                   wait_until="domcontentloaded", timeout=20000)
                        page.wait_for_timeout(1800)
            except Exception:
                pass
            anchors = page.locator("a").evaluate_all(
                "(els) => els.map(a => ({href:a.href, text:(a.innerText || a.getAttribute('aria-label') || '').trim()})).filter(x => x.href && x.text)")
            target_links = []
            for item in anchors:
                t = item["text"]
                compact = t.replace(" ", "")
                if "오늘의메뉴" in compact and re.search(rf"0?{TODAY.month}월\s*0?{TODAY.day}일", t):
                    if item["href"] not in target_links:
                        target_links.append(item["href"])
            if not target_links:
                # Some Kakao feed cards are clickable containers, not anchors.
                try:
                    title = page.get_by_text(re.compile(
                        rf"0?{TODAY.month}월\\s*0?{TODAY.day}일.*오늘의\\s*메뉴"), exact=False).first
                    if title.is_visible(timeout=1000):
                        title.click(timeout=2500)
                        page.wait_for_timeout(1800)
                        if page.url != url:
                            target_links = [page.url]
                except Exception:
                    pass
            if not target_links:
                target_links = [url]
            for post_url in target_links[:3]:
                try:
                    if post_url != page.url:
                        page.goto(post_url, wait_until="domcontentloaded", timeout=30000)
                        page.wait_for_timeout(1800)
                    body = clean_text(page.locator("body").inner_text(timeout=4000))
                    meta_title = ""
                    try:
                        meta_title = page.locator("meta[property='og:title']").get_attribute("content") or ""
                    except Exception:
                        pass
                    evidence = body + "\\n" + meta_title
                    title_re = rf"0?{TODAY.month}월\\s*0?{TODAY.day}일[^\\n]{{0,35}}오늘의\\s*메뉴"
                    title_match = re.search(title_re, evidence)
                    if not title_match:
                        title_re = rf"{TODAY.year}[.년/-]\\s*0?{TODAY.month}[.월/-]\\s*0?{TODAY.day}(?:일)?"
                        title_match = re.search(title_re, evidence)
                    if not title_match:
                        continue
                    # Detail body can be blocked while OG metadata still proves
                    # the post title/date and exposes its public menu image.
                    content = body[title_match.end():] if title_match.group(0) in body else ""
                    content = re.split(r"(?:0?\d{1,2}월\s*0?\d{1,2}일[^\n]*오늘의\s*메뉴|20\d{2}[.년/-]\s*\d{1,2}[.월/-]\s*\d{1,2})", content)[0]
                    content = re.sub(r"(좋아요|댓글|채널추가|채널 추가|친구\s*\d+|채팅방|본문 바로가기|메뉴 바로가기)", " ", content)
                    content = clean_text(content)
                    lines = [x.strip(" ·•-") for x in content.splitlines() if len(x.strip(" ·•-")) >= 2]
                    menu = "\n".join(lines).strip()
                    # Kakao public posts frequently store the menu as an attached image.
                    # When the post body is empty, OCR the exact post's og:image.
                    if len(menu) < 18:
                        try:
                            image_url = page.locator("meta[property='og:image']").get_attribute("content")
                            if image_url:
                                image_response = page.request.get(image_url, timeout=15000)
                                if image_response.ok:
                                    menu = clean_text(ocr_image(image_response.body()))
                        except Exception:
                            pass
                    if len(menu) >= 18 and len(re.findall(r"[^\s,·•/]+", menu)) >= 3:
                        return {"status":"confirmed","menu":menu[:1600],"post_date":TODAY_ISO,
                                "reason":"카카오 오늘 게시물 상세 화면에서 메뉴 본문까지 확인"}
                except Exception:
                    continue
            status = getattr(response, "status", None)
            if status and status >= 400:
                return unknown(f"카카오 공개 게시물 HTTP {status}; 오늘 메뉴 확인 불가")
            return unknown("카카오 피드에서 오늘 게시물 제목은 보였지만 상세 메뉴 본문은 확인되지 않음")
    except Exception as e:
        return unknown("카카오 공개 게시물 열람 실패: "+type(e).__name__)
    finally:
        if browser:
            try: browser.close()
            except Exception: pass

def is_korean_public_holiday():
    """Check Korea's public-holiday calendar, including substitute/specially designated holidays."""
    import urllib.request
    # Prefer the live public-holiday dataset so newly designated temporary holidays
    # can be picked up without waiting for a local package release.
    try:
        req = urllib.request.Request(
            f"https://date.nager.at/api/v3/PublicHolidays/{TODAY.year}/KR",
            headers={"User-Agent": "TodayBuffer/1.0"})
        with urllib.request.urlopen(req, timeout=8) as response:
            holidays = json.loads(response.read().decode("utf-8"))
        if any(item.get("date") == TODAY_ISO for item in holidays):
            print(f"[HOLIDAY] {TODAY_ISO}: Korea public holiday; collection skipped")
            return True
        return False
    except Exception as exc:
        print(f"[HOLIDAY] live calendar unavailable: {type(exc).__name__}; using holidays package")
    try:
        import holidays as holiday_lib
        calendar = holiday_lib.country_holidays("KR", years=[TODAY.year], observed=True)
        if TODAY in calendar:
            print(f"[HOLIDAY] {TODAY_ISO}: {calendar.get(TODAY)}; collection skipped")
            return True
        return False
    except Exception as exc:
        # Fail closed rather than accidentally collecting on a holiday when
        # the holiday calendar cannot be checked.
        raise RuntimeError("한국 공휴일 달력을 확인할 수 없어 오늘 수집을 안전하게 건너뜁니다") from exc

def main():
    if is_korean_public_holiday():
        return
    data_path = "data/today.json"
    previous = {}
    try:
        with open(data_path, encoding="utf-8") as f:
            old = json.load(f)
        if old.get("date") == TODAY_ISO:
            previous = {item.get("id"): item for item in old.get("items", [])}
    except (OSError, ValueError, TypeError):
        previous = {}

    items=[]
    for channel in CHANNELS:
        cached = previous.get(channel["id"], {})
        cached_reason = str(cached.get("reason", ""))
        trusted_reasons = (("개별 공개 게시물의 게시 시각(time)",
                            "Instagram 공개 프로필 데이터의 게시 타임스탬프",
                            "OpenRSS 공개 피드의 게시 날짜",
                            "PicMany 공개 게시물의 게시 시각",
                            "Imginn 공개 게시물의 게시 시각",
                            "Pixnoy 공개 게시물의 게시 시각")
                           if channel["platform"] == "instagram"
                           else ("카카오 오늘 게시물 상세 화면",))
        if (cached.get("status") == "confirmed" and cached.get("post_date") == TODAY_ISO
                and cached.get("menu") and cached_reason.startswith(trusted_reasons)):
            result = {k: cached.get(k) for k in ("status", "menu", "post_date", "reason")}
            print(f"[SKIP] {channel['name']}: today's menu already verified")
        else:
            print(f"[CHECK] {channel['name']}: checking individual public posts")
            result = kakao_today() if channel["id"] == "mom" else instagram_today(channel["url"])
        items.append({"id":channel["id"],**result,"source_url":channel["url"]})

    now = datetime.now(TZ)
    payload={"date":TODAY_ISO,"updated_at":now.isoformat(),"items":items,
             "note":"Only a post with a verified KST publication date of today is shown. Unconfirmed channels are retried by the scheduled workflow; older menus are never reused."}
    os.makedirs("data",exist_ok=True)
    with open(data_path,"w",encoding="utf-8") as f:
        json.dump(payload,f,ensure_ascii=False,indent=2); f.write("\n")
    print(json.dumps(payload,ensure_ascii=False,indent=2))

if __name__ == "__main__":
    main()
