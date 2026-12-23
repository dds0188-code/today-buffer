#!/usr/bin/env python3
"""Collect only publicly visible, date-verified lunch posts."""
import json, os, re, subprocess
from datetime import datetime, date
from zoneinfo import ZoneInfo
from urllib.request import Request, urlopen
from html.parser import HTMLParser

TZ = ZoneInfo("Asia/Seoul")
NOW = datetime.now(TZ)
TODAY = NOW.date()
TODAY_ISO = TODAY.isoformat()
CHANNELS = [
    {"id":"ace","name":"에이스한식뷔페","url":"https://www.instagram.com/acekoreanbuffet/","platform":"instagram"},
    {"id":"bab","name":"밥프로","url":"https://www.instagram.com/bab_pro_/","platform":"instagram"},
    {"id":"mom","name":"엄마의부엌","url":"https://pf.kakao.com/_jceEn/posts","platform":"kakao"},
]

def ocr_image(data):
    p = subprocess.run(["tesseract","stdin","stdout","-l","kor+eng","--psm","6"],
        input=data, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=25)
    return p.stdout.decode("utf-8","replace")

def instagram_today(url):
    try:
        from playwright.sync_api import sync_playwright
    except Exception as e:
        return {"status":"unknown","menu":None,"post_date":None,"reason":"Playwright 사용 불가: "+type(e).__name__}
    browser = None
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True, args=["--no-sandbox"])
            page = browser.new_page(viewport={"width":412,"height":915}, device_scale_factor=1)
            response = page.goto(url, wait_until="domcontentloaded", timeout=45000)
            page.wait_for_timeout(4500)
            # Close the public Instagram app-install prompt when it is present.
            for selector in ['[role="dialog"] button[aria-label="Close"]',
                             'button[aria-label="Close"]',
                             '[role="dialog"] svg[aria-label="Close"]']:
                try:
                    button = page.locator(selector).first
                    if button.is_visible(timeout=700):
                        button.click(timeout=1200)
                        page.wait_for_timeout(700)
                        break
                except Exception:
                    pass
            # On the mobile web prompt, the X is in the upper-right corner.
            try:
                text = page.locator("body").inner_text(timeout=2500)
                if "앱에서" in text or "Instagram 열기" in text or "Open in app" in text:
                    page.mouse.click(389, 88)
                    page.wait_for_timeout(1000)
            except Exception:
                pass
            page.wait_for_timeout(1500)
            tiles = page.locator('a[href*="/p/"], a[href*="/reel/"]')
            n = min(tiles.count(), 18)
            for i in range(n):
                try:
                    tile = tiles.nth(i)
                    if not tile.is_visible():
                        continue
                    shot = tile.screenshot(timeout=5000)
                    text = ocr_image(shot)
                    date_re = rf"(?<!\d){TODAY.month}\s*월\s*{TODAY.day}\s*일"
                    if not re.search(date_re, text):
                        continue
                    lines = [re.sub(r"\s+", " ", x).strip() for x in text.splitlines()]
                    lines = [x for x in lines if x and not re.search(date_re, x)]
                    menu = "\n".join(lines).strip()
                    if len(menu) >= 8:
                        return {"status":"confirmed","menu":menu[:1200],"post_date":TODAY_ISO,
                                "reason":"공개 프로필 게시물 타일 OCR에서 오늘 날짜와 메뉴 문구 확인"}
                except Exception:
                    continue
            status = getattr(response, "status", None)
            reason = "공개 프로필에서 오늘 날짜가 확인된 메뉴 타일을 찾지 못함"
            if status and status >= 400:
                reason = f"Instagram 공개 페이지 HTTP {status}; 오늘 메뉴 확인 불가"
            return {"status":"unknown","menu":None,"post_date":None,"reason":reason}
    except Exception as e:
        return {"status":"unknown","menu":None,"post_date":None,"reason":"Instagram 공개 페이지 열람 실패: "+type(e).__name__}
    finally:
        if browser:
            try: browser.close()
            except Exception: pass

class VisibleText(HTMLParser):
    def __init__(self):
        super().__init__(); self.parts=[]; self.hidden=0
    def handle_starttag(self, tag, attrs):
        if tag in ("script","style","noscript"): self.hidden += 1
    def handle_endtag(self, tag):
        if tag in ("script","style","noscript") and self.hidden: self.hidden -= 1
        if tag in ("p","div","article","li","br"): self.parts.append("\n")
    def handle_data(self, data):
        if not self.hidden: self.parts.append(data)

def kakao_today():
    url = "https://pf.kakao.com/_jceEn/posts"
    try:
        req = Request(url, headers={"User-Agent":"Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/131.0.0.0 Safari/537.36"})
        with urlopen(req, timeout=25) as res: raw = res.read(4_000_000)
        parser = VisibleText(); parser.feed(raw.decode("utf-8","replace"))
        body = re.sub(r"[ \t]+"," ","".join(parser.parts))
    except Exception as e:
        return {"status":"unknown","menu":None,"post_date":None,"reason":"카카오 공개 게시물 접근 실패: "+type(e).__name__}
    pats = [rf"{TODAY.year}[.년/-]\s*{TODAY.month}[.월/-]\s*{TODAY.day}(?:일)?",
            rf"(?<!\d){TODAY.month}[.월/]\s*{TODAY.day}(?:일)?"]
    hits = [m for pat in pats for m in re.finditer(pat, body)]
    if not hits:
        return {"status":"unknown","menu":None,"post_date":None,"reason":"카카오 공개 페이지에서 오늘 날짜 게시물을 찾지 못함"}
    hit = min(hits, key=lambda m:m.start())
    next_hit = re.search(r"(?:20\d{2}[.년/-]\s*\d{1,2}[.월/-]\s*\d{1,2}|\d{1,2}[.월/]\s*\d{1,2})(?:일)?", body[hit.end():])
    end = hit.end()+next_hit.start() if next_hit else min(len(body),hit.end()+1800)
    segment = body[hit.end():end].strip()
    if len(segment) < 20 or not re.search(r"(메뉴|식단|점심|오늘의|뷔페|반찬|국|찌개)", segment):
        return {"status":"unknown","menu":None,"post_date":None,"reason":"오늘 게시물 날짜는 보였지만 메뉴 본문은 확인하지 못함"}
    return {"status":"confirmed","menu":segment[:1400],"post_date":TODAY_ISO,"reason":"카카오 공개 게시물에서 오늘 날짜와 메뉴 문구 확인"}

def main():
    # Keep today's verified results; retry only channels that are still unknown.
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
        if cached.get("status") == "confirmed" and cached.get("post_date") == TODAY_ISO and cached.get("menu"):
            result = {k: cached.get(k) for k in ("status", "menu", "post_date", "reason")}
            print(f"[SKIP] {channel['name']}: today's menu already verified")
        else:
            print(f"[CHECK] {channel['name']}: retrying today's public posts")
            result = kakao_today() if channel["id"] == "mom" else instagram_today(channel["url"])
        items.append({"id":channel["id"],**result,"source_url":channel["url"]})

    now = datetime.now(TZ)
    payload={"date":TODAY_ISO,"updated_at":now.isoformat(),"items":items,
             "note":"Only posts whose date is verified as today are shown. Unknown channels are retried by the scheduled workflow; older menus are never reused."}
    os.makedirs("data",exist_ok=True)
    with open(data_path,"w",encoding="utf-8") as f:
        json.dump(payload,f,ensure_ascii=False,indent=2); f.write("\n")
    print(json.dumps(payload,ensure_ascii=False,indent=2))

if __name__ == "__main__":
    main()
