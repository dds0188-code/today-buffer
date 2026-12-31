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

def ocr_image(data, language="kor+eng", psm=6):
    try:
        p = subprocess.run(["tesseract","stdin","stdout","-l",language,"--psm",str(psm)],
            input=data, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=25,
            env={**os.environ,"OMP_THREAD_LIMIT":"1"})
        return p.stdout.decode("utf-8","replace")
    except Exception:
        return ""


# Corrections are restricted to recurring OCR confusions confirmed against public
# menu originals. Never invent a dish or use yesterday's list as a dictionary.
def correct_menu_ocr(text):
    replacements = {
        "애물 완자전":"해물 완자전", "며묵볶음":"어묵볶음",
        "스파게ㅁ|":"스파게티", "해울링":"해물링",
        "야새":"야채", "생야재":"생야채",
        "메주리알":"메추리알", "며묵국":"어묵국", "머묵국":"어묵국",
        "대지통목살":"돼지통목살", "적상주쌈":"적상추쌈",
        "청양고주":"청양고추", "양념위지":"양념깻잎지",
        "양념펫잎지":"양념깻잎지", "양념잎지":"양념깻잎지",
        "깜두기":"깍두기", "각두기":"깍두기",
        "숙주나물무칭":"숙주나물무침", "탄산음로":"탄산음료",
    }
    for a,b in replacements.items():
        text = text.replace(a,b)
    text=re.sub(r"파재\s*간장불고기","파채 간장불고기",text)
    text=re.sub(r"(?:쏜득|쓴득|쏟득|존득|폰득)(?=\s*감자조림)","쫀득",text)
    return text

def clean_ocr_row(text):
    text=correct_menu_ocr(text)
    # Remove decorative marks only at the row edges, preserving meaningful &,
    # /, digits and parentheses inside menu names.
    text=re.sub(r"^[^가-힣A-Za-z0-9(]+|[^가-힣A-Za-z0-9)]+$","",text)
    text=re.sub(r"[ \t]+"," ",text).strip()
    return text

def menu_rank(menu):
    rows=menu.splitlines()
    if not rows:
        return (-1,-1,-1)
    noise=sum(len(re.findall(r"[^가-힣A-Za-z0-9\s&/()\-+.,]",x)) for x in rows)
    recognizable=sum(bool(DISH.search(x.replace(" ",""))) for x in rows)
    return (recognizable, min(len(rows),16), -noise)

def mom_line_ocr(raw):
    """On illustrated cards, isolate the center text rows before recognition.
    A color mask also captures red/orange/green letters missed by grayscale.
    Reject implausible layouts; caller retains full-card OCR as a fallback.
    """
    from io import BytesIO
    from PIL import Image, ImageOps, ImageChops
    with Image.open(BytesIO(raw)) as src:
        if src.width*src.height>20000000:
            return ""
        im=src.convert("RGB")
        if im.width<340 or im.height<450 or im.height/im.width<1.1:
            return ""
        if im.width>1100:
            im=im.resize((1100,round(im.height*1100/im.width)),Image.Resampling.LANCZOS)
        w,h=im.size
        gray=im.convert("L")
        r,g,b=im.split()
        high=ImageChops.lighter(ImageChops.lighter(r,g),b)
        low=ImageChops.darker(ImageChops.darker(r,g),b)
        sat=ImageChops.subtract(high,low).point(lambda v:255 if v>95 else 0)
        dark=gray.point(lambda v:255 if v<120 else 0)
        colored=ImageChops.multiply(ImageChops.multiply(sat,low.point(lambda v:255 if v<85 else 0)),gray.point(lambda v:255 if v<195 else 0))
        ink=ImageChops.lighter(dark,colored)
        density=ink.crop((int(w*.19),0,int(w*.81),h)).resize((1,h),Image.Resampling.BOX)
        bands=[]
        for y,d in enumerate(density.getdata()):
            if not (.215*h<y<.90*h and d>15):continue
            if bands and y-bands[-1][1]<max(5,round(h*.0067)):
                bands[-1][1]=y
            else:bands.append([y,y])
        pad=max(4,round(h*.004))
        bands=[(max(0,a-pad),min(h,b+pad+1)) for a,b in bands if b-a>h*.015]
        if not 6<=len(bands)<=15:
            return ""
        rows=[]
        for top,bottom in bands:
            box=(int(w*.125),top,int(w*.89),bottom)
            variants=[]
            for pic in (gray.crop(box),ImageOps.invert(ink.crop(box))):
                pic=ImageOps.expand(pic.resize((pic.width*2,pic.height*2),Image.Resampling.LANCZOS),border=24,fill=255)
                buf=BytesIO();pic.save(buf,format="PNG")
                text=clean_ocr_row(ocr_image(buf.getvalue(),"kor",7))
                if 2<=len(text)<=42 and len(re.findall("[가-힣]",text))>=2:
                    variants.append(text)
            if not variants:
                continue
            # Prefer a recognizable dish, fewer decorative OCR artifacts, and
            # the more concise version when two passes disagree at the edges.
            def score(v):
                normalized=v.replace(" ","")
                known=sum(term in normalized for term in ("쫀득감자조림","해물링","메추리알","깍두기","깻잎지","청양고추","야채"))
                return (bool(DISH.search(normalized)),known,
                        -len(re.findall(r"[^가-힣A-Za-z0-9\s&/()\-+.,]",v)),
                        -len(v.replace(" ","")))
            rows.append(max(variants,key=score))
        menu=dishes("\n".join(rows))
        if len(menu.splitlines())>=6 and sum(bool(DISH.search(x.replace(" ",""))) for x in menu.splitlines())>=len(menu.splitlines())*.75:
            return menu
        return ""

def bab_card_ocr(raw):
    """Read the yellow header and dark lunch menu panel separately."""
    from io import BytesIO
    from PIL import Image, ImageOps
    with Image.open(BytesIO(raw)) as source:
        if source.width*source.height > 20000000:
            return ""
        im=source.convert("RGB")
        w,h=im.size
        if w<300 or h<400:
            return ""
        r,g,b=im.getpixel((int(w*.05),int(h*.10)))
        if not (r>180 and g>140 and b<100):
            return ""
        # Both margins must be dark. This avoids reading food photographs.
        dark=[]
        for y in range(int(h*.25),int(h*.98)):
            if all(max(im.getpixel((int(w*x),y)))<100 for x in (.04,.96)):
                dark.append(y)
        if not dark or dark[-1]-dark[0]<h*.35:
            return ""
        top,bottom=dark[0],dark[-1]+1
        start=top+int(h*.025)
        panel=im.crop((int(w*.12),start,int(w*.88),bottom)).convert("L")
        panel=ImageOps.invert(panel).point(lambda v: 0 if v<145 else 255)
        panel=ImageOps.expand(panel,border=24,fill=255)
        # Inverted white-on-black type is more reliable for the OCR model.
        variants=[]
        for scale in (1,2):
            pic=panel.resize((panel.width*scale,panel.height*scale))
            buf=BytesIO();pic.save(buf,format="PNG")
            variants.append(ocr_image(buf.getvalue(),"kor",6))
        choices=[]
        for text in variants:
            rows=[re.sub(r"\s+","",clean_ocr_row(x)) for x in text.splitlines()]
            rows=[x for x in rows if 2<=len(x)<=24 and re.fullmatch(r"[가-힣0-9&/()]+",x)]
            if 6<=len(rows)<=14 and sum(bool(DISH.search(x)) for x in rows)>=5:
                choices.append("\n".join(rows))
        return max(choices,key=menu_rank,default="")

def fallback_ocr(raw, owner=None):
    from io import BytesIO
    from PIL import Image
    panel=""
    if owner=="bab_pro_":
        try:
            result=bab_card_ocr(raw)
            if result:
                print("[BabPro] menu panel rows",len(result.splitlines()))
                panel=result
        except Exception as exc:
            print("[BabPro] panel",type(exc).__name__)
    variants=[]
    segmented=""
    if owner=="mom":
        try: segmented=mom_line_ocr(raw)
        except Exception as exc: print("[Kakao] line OCR",type(exc).__name__)
    try:
        with Image.open(BytesIO(raw)) as src:
            if src.width*src.height > 20000000:
                return ""
            gray=src.convert("L")
            gray.thumbnail((1600,2200))
            buf=BytesIO()
            gray.point(lambda v: 255 if v>110 else 0).save(buf,format="PNG")
            variants.append(ocr_image(buf.getvalue(),"kor"))
    except Exception:
        pass
    variants.extend([ocr_image(raw,"kor"),ocr_image(raw)])
    menus=[x for x in (segmented,panel) if x]
    for text in variants:
        text="\n".join(clean_ocr_row(row) for row in text.splitlines())
        menu=dishes(text)
        if menu and not re.search("[ㄱ-ㅎㅏ-ㅣ|]",menu):
            menus.append(menu)
    return max(menus,key=menu_rank,default="")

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

DAY = re.compile(rf"(?<!\d)0?{TODAY.month}\s*월\s*0?{TODAY.day}\s*일")
DISH = re.compile("김치|무침|볶음|구이|샐러드|찌개|조림|튀김|국수|국$|탕$|밥|백미|흑미|찜|커틀렛|까스|가스$|스테이크|불고기|제육|떡볶이|잡채|나물|두부|샌드위치|짜장|면$|쌈|전$|카레|음료|탕수육|치킨|갈비|오뎅|만두|돈육|깍두기|재래김|해물링|깻잎지|드레싱|쌈장|깻잎|단무지")

def dishes(text):
    if any((int(m),int(d)) != (TODAY.month,TODAY.day)
           for m,d in re.findall(r"(\d{1,2})\s*월\s*(\d{1,2})\s*일",text)):
        return ""
    rows=[]
    for line in re.split(r"[\n,·•]+",clean_text(text)):
        line=line.strip("- *▶✅🥗🍱0123456789.) ")
        if len(line)>24 or re.search(r"월\s*\d+일|준비했|감사|주세요|원$|문의|메뉴|좋아요|팔로|댓글|로그인|인스타|#|https|[<>]|입니다|요일|영업|채널",line):
            continue
        if 2 <= len(line) <= 42 and len(re.findall("[가-힣]",line))>=2 and line not in rows:
            rows.append(line)
    hits=[i for i,x in enumerate(rows) if DISH.search(x.replace(" ",""))]
    if len(hits)<3:
        return ""
    return "\n".join(rows)


def norm(x):
    return re.sub(r"\s+","",x).lower()

def wrong_date(text):
    return any((int(m),int(d)) != (TODAY.month,TODAY.day)
               for m,d in re.findall(r"(\d{1,2})\s*월\s*(\d{1,2})\s*일",text))

def caption_menu(caption):
    menu=dishes(caption)
    rows=menu.splitlines()
    if 9<=len(rows)<=15 and menu_rank(menu)[0]>=5 and all(
            re.fullmatch(r"[가-힣A-Za-z0-9&/().+~ -]{2,24}",x) for x in rows):
        return menu
    return ""

def extract(lines,owner):
    text="\n".join(x for x,_,_,_ in lines)
    if wrong_date(text):
        return None
    rows=[]
    for line,score,agree,y in lines:
        if owner=="mom" and y>.935: continue
        if re.search(r"월\s*\d+일|요일|메뉴|뷔페|부엌|밥프로|새해|받으세요|영업|문의|감사|[₩#]|원$|https",line):
            continue
        clean=re.sub(r"^[^가-힣0-9(]+|[^가-힣A-Za-z0-9)]+$","",line).strip()
        if owner=="bab_pro_":clean=clean.replace(" ","")
        if not 2<=len(clean)<=26 or len(re.findall("[가-힣]",clean))<2:continue
        if not any(norm(x)==norm(clean) for x,_ in rows):
            rows.append((clean,score>=.955 and (agree or score>=.965) and not re.search("[ㄱ-ㅎㅏ-ㅣ|]",clean)))
    if owner=="mom":
        start=next((i for i,(x,_) in enumerate(rows) if "백미" in x),0)
        rows=rows[start:]
    if not 4<=len(rows)<=16:return None
    if sum(bool(DISH.search(norm(x))) for x,_ in rows)<2:return None
    return rows,bool(DAY.search(text)) or owner=="mom"

from functools import lru_cache
@lru_cache(maxsize=16)
def menu_ocr(raw,owner=None):
    import hashlib
    from pathlib import Path
    if os.getenv("RUNNER_TEMP"):
        dst=Path(os.environ["RUNNER_TEMP"])/"menu-review"
        dst.mkdir(exist_ok=True)
        # Public image bytes only, no signed URLs, cookies or captions.
        if len(list(dst.glob("*.img")))<12:
            (dst/(TODAY_ISO+"-"+owner+"-"+hashlib.sha256(raw).hexdigest()[:16]+".img")).write_bytes(raw)
    try:
        from card_reader import read
        lines=read(raw,owner)
        if wrong_date("\n".join(x[0] for x in lines)):return None
        candidate=extract(lines,owner)
        if candidate:return candidate
        if len(lines)<3:return None
    except Exception as exc:
        print("[mobile OCR unavailable]",type(exc).__name__)
    menu=fallback_ocr(raw,owner)
    if menu:return [(x,False) for x in menu.splitlines()],False

def choose(link,owner,caption,choices):
    if wrong_date(caption):return None
    full=caption_menu(caption)
    if full:
        return dict(status="confirmed",reading="caption",collected=True,menu=full,
                    post_date=TODAY_ISO,source_url=link,reason="당일 게시글 메뉴")
    candidates=[c for c in choices if c]
    if not candidates:return None
    def rank(c):
        rows,dated=c
        hits=sum(norm(x) in norm(caption) for x,_ in rows)
        return (len(rows)>=8,dated,hits,sum(ok for _,ok in rows),len(rows))
    rows,dated=max(candidates,key=rank)
    trusted=[x for x,ok in rows if ok or norm(x) in norm(caption)]
    ready=len(trusted)==len(rows) and len(rows)>=(10 if owner=="mom" else 9)
    return dict(status="confirmed" if ready else "review",collected=True,
                reading="ocr" if ready else "partial",menu="\n".join(trusted) or None,
                post_date=TODAY_ISO,source_url=link,
                reason="당일 사진 자동 판독" if ready else "글자 확인 중 · 원본 게시물에서 확인하세요")

def collected(row):
    return row.get("post_date")==TODAY_ISO and bool(
        (row.get("status")=="confirmed" and row.get("menu")) or
        (row.get("collected") and row.get("status")=="review" and row.get("source_url")))

def read_card(image, owner=None):
    try:
        image.scroll_into_view_if_needed(timeout=3000)
        data=image.evaluate("""async img=>{
            await img.decode();
            if(img.naturalWidth<250 || img.naturalHeight<240) return null;
            const c=document.createElement('canvas');
            const scale=Math.min(1800/img.naturalWidth, 2400/img.naturalHeight,2);
            c.width=img.naturalWidth*scale;
            c.height=img.naturalHeight*scale;
            c.getContext('2d').drawImage(img,0,0,c.width,c.height);
            try {return c.toDataURL()} catch {return null}
        }""")
        import base64
        raw=base64.b64decode(data.split(",")[1]) if data else image.screenshot(timeout=4000,scale="device")
        return menu_ocr(raw,owner)
    except Exception as exc:
        print("[card]",type(exc).__name__)
        return ""

def kakao_today():
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        browser=p.chromium.launch()
        page=browser.new_page(locale="ko-KR",timezone_id="Asia/Seoul",device_scale_factor=3)
        page.set_default_timeout(12000)
        page.goto("https://pf.kakao.com/_jceEn/posts",wait_until="domcontentloaded")
        links=page.locator('a[href*="/contents/posts/"]').filter(has_text=DAY).filter(has_text=re.compile(r"오늘의\s*메뉴"))
        links.first.wait_for(state="visible")
        url=links.first.evaluate("a=>a.href")
        if not re.fullmatch(r"https://pf\.kakao\.com/_jceEn/contents/posts/\d+/?",url):
            return unknown("카카오 게시물 주소 미확인")
        links.first.click()
        page.wait_for_url(url+"*")
        card=page.locator(".cont_short").filter(has=page.locator(".tit_card").filter(has_text=DAY)).first
        card.wait_for(state="visible")
        stamp=re.search(r"(?m)^(방금 전|(\d+)\s*(초|분|시간)\s*전)\s*$",card.inner_text())
        if not stamp:
            return unknown("카카오 게시 시각 미확인")
        now=datetime.now(TZ)
        age=(int(stamp[2])+1)*{"초":1,"분":60,"시간":3600}[stamp[3]] if stamp[2] else 60
        if age>now.hour*3600+now.minute*60+now.second:
            return unknown("카카오 당일 게시 여부 미확인")
        photo=card.locator(".area_card img").first
        photo.wait_for(state="visible")
        # Prefer full-resolution bytes over the browser's CSS thumbnail.
        candidate=None
        src=photo.evaluate("e=>e.currentSrc || e.src")
        if re.fullmatch(r"https://k\.kakaocdn\.net/dn/[a-zA-Z0-9_./-]+",src):
            try:
                with urllib.request.build_opener(NoRedirect()).open(src,timeout=10) as resp:
                    raw=resp.read(8000001)
                    if len(raw)<=8000000 and resp.headers.get_content_type().startswith("image/"):
                        candidate=menu_ocr(raw,"mom")
            except Exception as exc:
                print("[Kakao] original",type(exc).__name__)
        if not candidate:candidate=read_card(photo,"mom")
        return choose(url,"mom","",[candidate]) or unknown("카카오 오늘 메뉴 사진 확인 대기")

def dismiss_prompt(page):
    close=page.locator('[role="dialog"]').filter(has_text=re.compile("로그인|앱에서|log in|open in app",re.I)).locator(
        '[aria-label="닫기"]:visible,[aria-label="Close"]:visible,button:text-is("×"):visible,button:text-is("나중에"):visible')
    if close.count():
        close.first.click(timeout=2000)

def instagram_today(url):
    from playwright.sync_api import sync_playwright
    username=url.rstrip("/").split("/")[-1]
    with sync_playwright() as p:
        page=p.chromium.launch().new_page(locale="ko-KR",timezone_id="Asia/Seoul",device_scale_factor=2)
        page.set_default_timeout(12000)
        response=page.goto(url,wait_until="domcontentloaded")
        if response and response.status>=400:
            print("[Instagram] profile HTTP",response.status)
            return unknown("오늘 게시물이 아직 확인되지 않았습니다.")
        for _ in range(12):
            page.wait_for_timeout(650)
            if "/accounts/login" in page.url:
                return unknown("Instagram 로그인 페이지로 이동됨")
            dismiss_prompt(page)
            links=page.locator('main a[href*="/p/"],main a[href*="/reel/"]').evaluate_all("els=>[...new Set(els.map(a=>a.href.split('?')[0]))]")
            if links:
                break
        print("[profile]",username,len(links))
        for link in links[:5]:
            if not re.fullmatch(rf"https://www\.instagram\.com/(?:{username}/)?(?:p|reel)/[\w-]+/?",link):
                continue
            response=page.goto(link,wait_until="domcontentloaded")
            if response and response.status>=400:
                return unknown(f"Instagram 게시물 HTTP {response.status}")
            page.wait_for_timeout(1800)
            dismiss_prompt(page)
            article=page.locator("article").first
            if not article.count() or not article.locator(f'a[href="/{username}/"]').count():
                continue
            times=article.locator('a[href*="/'+link.rstrip('/').split('/')[-1]+'/"]:not([href*="/c/"]) time[datetime]')
            if not times.count() or kst_date_from_iso(times.first.get_attribute("datetime"))!=TODAY:
                continue
            caption="\n".join(article.locator("h1").all_inner_texts())
            if wrong_date(caption):continue
            if caption_menu(caption):return choose(link,username,caption,[])
            choices=[]
            seen=set()
            for _ in range(20):
                dismiss_prompt(page)
                for photo in article.locator("img").all():
                    src=photo.evaluate("""e=>{const r=e.getBoundingClientRect();
                        return r.width>240 && r.height>220 && e.checkVisibility() &&
                        document.elementFromPoint(r.x+r.width/2,r.y+r.height/2) && r.x>=0 &&
                        r.right<=innerWidth ? e.currentSrc : null}""")
                    if src and src not in seen:
                        seen.add(src)
                        choices.append(read_card(photo,username))
                nxt=article.get_by_role("button",name=re.compile("^(Next|다음)$",re.I))
                if not nxt.count() or not nxt.first.is_visible():
                    break
                nxt.first.click()
                page.wait_for_timeout(700)
            result=choose(link,username,caption,choices)
            if result:return result
        return unknown("Instagram 공개 게시물에서 당일 메뉴 미확인")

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

import urllib.request

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None

def apify_api(path, payload=None):
    req = urllib.request.Request("https://api.apify.com/v2/" + path,
        data=json.dumps(payload).encode() if payload is not None else None,
        headers={"Authorization":"Bearer " + os.environ["APIFY_TOKEN"],
                 "Content-Type":"application/json"})
    try:
        with urllib.request.build_opener(NoRedirect).open(req, timeout=90) as response:
            return json.loads(response.read(8000000))
    except urllib.error.HTTPError as exc:
        try:
            info=json.loads(exc.read(3000)).get("error",{})
            message=str(info.get("message","")).replace(os.environ["APIFY_TOKEN"],"[redacted]")
            message=re.sub(r"https?://\S+","[url]",message)
            print("[Apify] API error",exc.code,str(info.get("type",""))[:80],message[:220])
        except Exception:
            pass
        raise

def apify_posts(names, provider="official"):
    cap = 0.01
    limits = apify_api("users/me/limits")["data"]
    used = float(limits["current"]["monthlyUsageUsd"])
    ceiling = min(4.0, float(limits["limits"]["maxMonthlyUsageUsd"]))
    if not 0 <= used <= ceiling - cap:
        print("[Apify] monthly budget guard")
        return []
    from datetime import timezone
    midnight = datetime.combine(TODAY, datetime.min.time(), tzinfo=TZ).astimezone(timezone.utc)
    if provider == "official":
        actor = "apify~instagram-post-scraper"
        payload = {"username": names, "resultsLimit": 3, "skipPinnedPosts": True,
                   "onlyPostsNewerThan": midnight.strftime("%Y-%m-%dT%H:%M:%SZ"), "dataDetailLevel":"detailedData",
                   "includeMusicData":False}
    else:
        actor = "themineworks~instagram-post-scraper"
        payload = {"usernames":names, "skipPinned":True, "newerThan":str(midnight.date()),
                   "maxPostsPerProfile":10}
    print("[Apify]", provider, "requested", names, "cutoff", midnight.isoformat())
    run = apify_api("actors/"+actor+"/runs?maxTotalChargeUsd="+str(cap)+"&timeout=120&waitForFinish=60", payload)["data"]
    for _ in range(3):
        if run["status"] not in ("READY","RUNNING"):
            break
        run = apify_api("actor-runs/"+run["id"]+"?waitForFinish=30")["data"]
    if run["status"] != "SUCCEEDED":
        print("[Apify]", provider, run["status"])
        return []
    posts = apify_api("datasets/"+run["defaultDatasetId"]+"/items?clean=true&limit=20")
    print("[Apify]", provider, "rows", len(posts))
    return posts

def instagram_card(url, owner):
    from urllib.parse import urlsplit
    import urllib.request
    if not isinstance(url,str) or not re.match(r"^https://[a-zA-Z0-9.-]+/",url):
        return ""
    parsed=urlsplit(url)
    if parsed.scheme!="https" or not (parsed.hostname or "").endswith((".cdninstagram.com",".fbcdn.net")):
        return ""
    opener=urllib.request.build_opener(NoRedirect())
    with opener.open(url,timeout=8) as resp:
        raw=resp.read(8000001)
        if len(raw)>8000000 or not resp.headers.get_content_type().startswith("image/"):
            return ""
    return menu_ocr(raw,owner)

def apify_menus(names, provider):
    found={}
    older=set()
    recent=set()
    for post in apify_posts(names,provider):
        owner=str(post.get("ownerUsername","")).lower()
        published=kst_date_from_iso(post.get("timestamp"))
        if owner in names and published and published<TODAY:
            older.add(owner)
        if published==TODAY:
            recent.add(owner)
        link=post.get("url") or ""
        if owner in names:
            print("[post]",provider,owner,published,link.split("?")[0],len(post.get("images") or []))
        if owner not in names or found.get(owner,{}).get("status")=="confirmed" or kst_date_from_iso(post.get("timestamp"))!=TODAY:
            continue
        if not re.fullmatch(rf"https://(?:www\.)?instagram\.com/(?:{owner}/)?(?:p|reel)/[\w-]+/?",link):
            continue
        caption=clean_text(post.get("caption") or "")
        if any((int(m),int(d))!=(TODAY.month,TODAY.day)
               for m,d in re.findall(r"(\d{1,2})\s*월\s*(\d{1,2})\s*일",caption)):
            continue
        images=[post.get("displayUrl"),*(post.get("images") or [])]
        images.extend(x.get("displayUrl") for x in post.get("childPosts") or [] if isinstance(x,dict))
        choices=[]
        if not caption_menu(caption):
            for image in list(dict.fromkeys(x for x in images if isinstance(x,str)))[:20][::-1]:
                try:
                    choices.append(instagram_card(image,owner))
                except Exception as exc:
                    print("[Apify] image",type(exc).__name__)
        item=choose(link,owner,caption,choices)
        if item and (owner not in found or item["status"]=="confirmed" or
                     len((item["menu"] or "").splitlines())>len((found[owner]["menu"] or "").splitlines())):
            found[owner]=item
    for owner in older-recent:
        print("[Apify]",owner,"only older posts returned")
    return found

def main():
    now=datetime.now(TZ)
    if not 520<=now.hour*60+now.minute<=660:return
    if TODAY.weekday()>=5 or is_korean_public_holiday():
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

    if all(collected(previous.get(ch["id"],{})) for ch in CHANNELS):return
    missing=[]
    for ch in CHANNELS:
        row=previous.get(ch["id"],{})
        if ch["platform"]=="instagram" and not collected(row):
            missing.append(ch["url"].strip("/").split("/")[-1])
    fetched={}
    now=datetime.now(TZ)
    if missing and os.getenv("APIFY_TOKEN") and 520<=now.hour*60+now.minute<=660:
        try:
            fetched=apify_menus(missing,"official")
        except Exception as exc:
            print("::warning::Apify official",type(exc).__name__,getattr(exc,"code",""))
        pending=[name for name in missing if name not in fetched]
        try:
            if pending:
                fetched.update(apify_menus(pending,"fallback"))
        except Exception as exc:
            print("::warning::Apify",type(exc).__name__,getattr(exc,"code",""))
    elif missing:
        print("[Apify] no token or outside collection window")
    items=[]
    for channel in CHANNELS:
        cached = previous.get(channel["id"], {})
        if collected(cached):
            result = cached
            print(f"[SKIP] {channel['name']}: today's post collected")
        else:
            print(f"[CHECK] {channel['name']}: checking individual public posts")
            try:
                result = kakao_today() if channel["id"] == "mom" else (fetched.get(channel["url"].strip("/").split("/")[-1]) or instagram_today(channel["url"]))
            except Exception as exc:
                print(channel["id"],type(exc).__name__,str(exc)[:180])
                result = unknown("공식 게시물 확인 지연 · "+type(exc).__name__)
        items.append({"id":channel["id"],"source_url":channel["url"],**result})
    count=sum(x["status"]=="confirmed" for x in items)
    print(f"::notice::오늘 메뉴 확인 {count}/3" if count==3 else f"::warning::오늘 메뉴 확인 {count}/3")

    print("Collected posts",sum(collected(x) for x in items),"/3")
    now = datetime.now(TZ)
    payload={"date":TODAY_ISO,"updated_at":now.isoformat(),"items":items,
             "note":"Only a post with a verified KST publication date of today is shown. Missing posts are retried by the scheduled workflow; older menus are never reused."}
    os.makedirs("data",exist_ok=True)
    with open(data_path,"w",encoding="utf-8") as f:
        json.dump(payload,f,ensure_ascii=False,indent=2); f.write("\n")
    print(json.dumps(payload,ensure_ascii=False,indent=2))

if __name__ == "__main__":
    main()

