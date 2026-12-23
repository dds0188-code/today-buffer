#!/usr/bin/env python3
"""Conservative daily menu collector. Never reuses old posts or guesses dates."""
import json, os, re, sys
from datetime import datetime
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
        super().__init__(); self.parts=[]
        self.skip=0
    def handle_starttag(self, tag, attrs):
        if tag in ("script","style","noscript"): self.skip += 1
    def handle_endtag(self, tag):
        if tag in ("script","style","noscript") and self.skip: self.skip -= 1
        if tag in ("p","div","article","li","br"): self.parts.append("\n")
    def handle_data(self, data):
        if not self.skip: self.parts.append(data)

def fetch_text(url):
    req=Request(url, headers={"User-Agent":"Mozilla/5.0 (compatible; TodayBuffer/1.0; +https://github.com/dds0188-code/today-buffer)"})
    with urlopen(req, timeout=20) as res:
        raw=res.read(3_000_000)
    parser=TextExtractor(); parser.feed(raw.decode("utf-8","replace"))
    return re.sub(r"[ \t]+"," ","".join(parser.parts))

def date_matches(text):
    patterns = [
        (r"(?<!\d)(20\d{2})[.年/-]\s*(\d{1,2})[.월/-]\s*(\d{1,2})日?\.?","ymd"),
        (r"(?<![\d./-])(\d{1,2})[.월/]\s*(\d{1,2})(?:일)?(?:\s*\([^)]*\))?","md"),
    ]
    found=[]
    for pat,kind in patterns:
        for m in re.finditer(pat,text):
            try:
                if kind=="ymd":
                    y,mo,day=map(int,m.groups())
                else:
                    mo,day=map(int,m.groups()); y=TODAY.year
                from datetime import date
                d=date(y,mo,day)
                found.append((m.start(),m.end(),d.isoformat()))
            except ValueError: pass
    return sorted(set(found))

def kakao_today():
    try:
        text=fetch_text("https://pf.kakao.com/_jceEn/posts")
    except Exception as e:
        return {"status":"unknown","menu":None,"post_date":None,"reason":"카카오 공개 게시물 페이지를 가져오지 못함: "+type(e).__name__}
    matches=date_matches(text)
    today_matches=[m for m in matches if m[2]==TODAY_ISO]
    if len(today_matches)!=1:
        return {"status":"unknown","menu":None,"post_date":None,"reason":"오늘 날짜가 붙은 게시물을 하나로 특정하지 못함"}
    start,end,_=today_matches[0]
    next_dates=[m[0] for m in matches if m[0]>start]
    stop=min(next_dates) if next_dates else min(len(text),start+1800)
    segment=text[start:stop].strip()
    if len(segment)<25 or not re.search(r"(메뉴|식단|점심|오늘의|뷔페|반찬|국|찌개)",segment):
        return {"status":"unknown","menu":None,"post_date":None,"reason":"오늘 게시물은 찾았지만 메뉴 내용 확인 불가"}
    # Keep a bounded excerpt; the dashboard can display it as the source's menu note.
    excerpt=re.sub(r"\n{3,}","\n\n",segment)[:1400].strip()
    return {"status":"confirmed","menu":excerpt,"post_date":TODAY_ISO,"reason":"카카오 공개 게시물에서 오늘 날짜와 메뉴 문구 확인"}

def main():
    results=[]
    for c in CHANNELS:
        if c["id"]=="mom":
            result=kakao_today()
        else:
            # Meta's official API does not provide general read access to arbitrary third-party
            # Instagram posts. Do not scrape or bypass login/rate limits; keep it explicitly unknown.
            result={"status":"unknown","menu":None,"post_date":None,"reason":"계정 소유자 승인 없이 공식 API로 타 계정 게시물을 읽을 수 없어 자동 확인 불가"}
        results.append({"id":c["id"],**result,"source_url":c["url"]})
    payload={"date":TODAY_ISO,"updated_at":datetime.now(TZ).isoformat(),"items":results,
             "note":"Only today's date-verified posts are shown. Unknown means no safe date verification."}
    os.makedirs("data",exist_ok=True)
    with open("data/today.json","w",encoding="utf-8") as f:
        json.dump(payload,f,ensure_ascii=False,indent=2); f.write("\n")
    print(json.dumps(payload,ensure_ascii=False,indent=2))

if __name__=="__main__": main()
