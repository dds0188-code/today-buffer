#!/usr/bin/env python3
"""Collect only date-verified menus from the configured public channels."""
import json, os, re, subprocess
from datetime import datetime, date
from zoneinfo import ZoneInfo
from urllib.request import Request, urlopen
from html.parser import HTMLParser

TZ = ZoneInfo("Asia/Seoul")
TODAY = datetime.now(TZ).date()
TODAY_ISO = TODAY.isoformat()

CHANNELS = [
    {"id":"ace","name":"에이스한식뷔페","url":"https://www.instagram.com/acekoreanbuffet/","platform":"instagram"},
    {"id":"bab","name":"밥프로","url":"https://www.instagram.com/bab_pro_/","platform":"instagram"},
    {"id":"mom","name":"엄마의부엌","url":"https://pf.kakao.com/_jceEn/posts","platform":"kakao"},
]

class TextExtractor(HTMLParser):
    def __init__(self):
        super().__init__(); self.parts=[]; self.skip=0
    def handle_starttag(self, tag, attrs):
        if tag in ("script","style","noscript"): self.skip += 1
    def handle_endtag(self, tag):
        if tag in ("script","style","noscript") and self.skip: self.skip -= 1
        if tag in ("p","div","article","li","br"): self.parts.append("\n")
    def handle_data(self, data):
        if not self.skip: self.parts.append(data)

def fetch_text(url):
    req=Request(url, headers={"User-Agent":"Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/131.0.0.0 Safari/537.36"})
    with urlopen(req, timeout=25) as res: raw=res.read(4_000_000)
    parser=TextExtractor(); parser.feed(raw.decode("utf-8","replace"))
    return re.sub(r"[ \t]+"," ","".join(parser.parts))

def date_matches(text):
    patterns=[(r"(?<!\d)(20\d{2})[.年/-]\s*(\d{1,2})[.월/-]\s*(\d{1,2})日?\.?","ymd"),
              (r"(?<![\d./-])(\d{1,2})[.월/]\s*(\d{1,2})(?:일)?","md")]
    found=[]
    for pat,kind in patterns:
        for m in re.finditer(pat,text):
            try:
                y,mo,day=(map(int,m.groups()) if kind=="ymd" else (TODAY.year,*map(int,m.groups())))
                found.append((m.start(),m.end(),date(y,mo,day).isoformat()))
            except ValueError: pass
    return sorted(set(found))

def ocr_image(image_bytes):
    p=subprocess.run(["tesseract","stdin","stdout","-l","kor+eng","--psm","6"],
                     input=image_bytes,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,timeout=20)
    return p.stdout.decode("utf-8","replace")

def instagram_today(profile_url):
    try:
        from playwright.sync_api import sync_playwright
    except Exception:
        return {"status":"unknown","menu":None,"post_date":None,"reason":"브라우저 수집 모듈을 사용할 수 없음"}
    try:
        with sync_playwright() as p:
            browser=p.chromium.launch(headless=True,args=["--no-sandbox"])
            page=browser.new_page(viewport={"width":412,"height":915},device_scale_factor=1)
            page.goto(profile_url,wait_until="domcontentloaded",timeout=45000)
            page.wait_for_timeout(5000)
            # Dismiss only the public-site app prompt; never log in or bypass authentication.
            for selector in ['button[aria-label="Close"]','div[role="dialog"] button[aria-label="Close"]']:
                try:
                    loc=page.locator(selector).first
                    if loc.is_visible(timeout=1200): loc.click(timeout=1500); page.wait_for_timeout(800)
                except Exception: pass
            # The mobile-web app prompt sometimes has an unlabeled X in the top-right corner.
            try:
                body_text=page.locator("body").inner_text(timeout=3000)
                if "앱에서" in body_text or "Instagram 열기" in body_text:
                    page.mouse.click(386, 92)
                    page.wait_for_timeout(900)
            except Exception: pass
            try:
                dlg=page.locator('[role="dialog"]')
                if dlg.count():
                    close=dlg.locator('button').first
                    if close.is_visible(timeout=800): close.click(timeout=1200); page.wait_for_timeout(700)
            except Exception: pass
            page.wait_for_timeout(2500)
            anchors=page.locator('a[href*="/p/"], a[href*="/reel/"]')
            count=min(anchors.count(),18)
            for i in range(count):
                try:
                    tile=anchors.nth(i)
                    if not tile.is_visible(): continue
                    shot=tile.screenshot(timeout=5000)
                    text=ocr_image(shot)
                    # Date is printed inside the menu artwork; accept only today's exact month/day.
                    date_pattern=rf"(?<!\d){TODAY.month}\s*월\s*{TODAY.day}\s*일"
                    if not re.search(date_pattern,text): continue
                    cleaned=[re.sub(r"\s+"," ",x).strip() for x in text.splitlines()]
                    cleaned=[x for x in cleaned if x and not re.search(date_pattern,x)]
                    menu="\n".join(cleaned).strip()
                    if len(menu)<8: continue
                    browser.close()
                    return {"status":"confirmed","menu":menu[:1200],"post_date":TODAY_ISO,
                            "reason":"공개 Instagram 프로필의 게시물 이미지에서 오늘 날짜와 메뉴 문구 OCR 확인"}
            browser.close()
            return {"status":"unknown","menu":None,"post_date":None,
                    "reason":"공개 프로필은 열렸지만 오늘 날짜가 적힌 메뉴 이미지 타일을 확인하지 못함"}
    except Exception as e:
        return {"status":"unknown","menu":None,"post_date":None,
                "reason":"Instagram 공개 페이지 자동 열람 실패: "+type(e).__name__}

def kakao_today():
    try: text=fetch_text("https://pf.kakao.com/_jceEn/posts")
    except Exception as e:
        return {"status":"unknown","menu":None,"post_date":None,"reason":"카카오 공개 게시물 페이지 접근 실패: "+type(e).__name__}
    matches=[m for m in date_matches(text) if m[2]==TODAY_ISO]
    if len(matches)!=1:
        return {"status":"unknown","menu":None,"post_date":None,"reason":"오늘 날짜가 붙은 카카오 게시물을 하나로 특정하지 못함"}
    start,_,_=matches[0]
    later=[m[0] for m in date_matches(text) if m[0]>start]
    segment=text[start:min(later) if later else min(len(text),start+1800)].strip()
    if len(segment)<25 or not re.search(r"(메뉴|식단|점심|오늘의|뷔페|반찬|국|찌개)",segment):
        return {"status":"unknown","menu":None,"post_date":None,"reason":"오늘 게시물 날짜는 찾았지만 메뉴 본문 확인 불가"}
    return {"status":"confirmed","menu":re.sub(r"\n{3,}","\n\n",segment)[:1400],
            "post_date":TODAY_ISO,"reason":"카카오 공개 게시물에서 오늘 날짜와 메뉴 문구 확인"}

def main():
    results=[]
    for c in CHANNELS:
        if c["id"]=="mom": result=kakao_today()
        else: result=instagram_today(c["url"])
        results.append({"id":c["id"],**result,"source_url":c["url"]})
    payload={"date":TODAY_ISO,"updated_at":datetime.now(TZ).isoformat(),"items":results,
             "note":"Only today's date-verified posts are shown. Unknown means no safe date verification."}
    os.makedirs("data",exist_ok=True)
    with open("data/today.json","w",encoding="utf-8") as f:
        json.dump(payload,f,ensure_ascii=False,indent=2); f.write("\n")
    print(json.dumps(payload,ensure_ascii=False,indent=2))

if __name__=="__main__": main()
