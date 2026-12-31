"""Read-only replay. Expected menus are read from git only after prediction."""
import json, resource, subprocess, time, re, os
from datetime import date
from pathlib import Path
from urllib.request import urlopen
import collect as c

def test():
    c.TODAY=date(2026,2,4)
    c.TODAY_ISO=c.TODAY.isoformat()
    c.DAY=re.compile("2월 4일")
    sample="두부구이\n무나물\n제육볶음\n곰탕\n채소무침\n카레\n돈가스\n생선전\n바나나"
    def choices(n):
        return [(x,True) for x in sample.splitlines()[:n]],True
    assert c.choose("test","test","",[choices(6),choices(9)])["menu"]==sample
    assert c.choose("test","test",sample,[choices(6)])["reading"]=="caption"
    assert c.choose("test","test","1월 4일",[choices(9)]) is None
    assert c.extract([("3월 4일",1,True,.1)],"mom") is None
    item=c.choose("test","test","",[choices(6)])
    assert c.collected(item) and item["status"]=="review"
    assert not c.collected(dict(item,post_date="2026-02-03"))
    assert not c.collected({"menu":"일부","post_date":c.TODAY_ISO})
    def posts(*_):
        return [dict(ownerUsername="bab_pro_",timestamp="2026-02-04T01:00:00Z",
                     url="https://www.instagram.com/p/sample/",images=["full","other"])]
    c.apify_posts=posts
    c.instagram_card=lambda url,owner: choices(6 if url=="other" else 9)
    assert c.apify_menus(["bab_pro_"],"test")["bab_pro_"]["menu"]==sample

def menu(ref,key):
    data=json.loads(subprocess.check_output(["git","show",ref+":data/today.json"]))
    return [c.norm(s) for s in (next(x["menu"] for x in data["items"] if x["id"]==key) or "").splitlines()]

def replay():
    cases=[
        (29,"6c8a7a5","cc2b51a","8uflr/dJMcagnTmov/45WwZUMEpUqNhK5sKlY9mK"),
        (30,"b39dc1e","ebcf91d","MSqQf/dJMcaiss8V9/DdQ6rlOSowkRXaxsLk6l6k"),
        (31,"0b2df6e","9ab0c72","b0Jvi0/dJMcafQiI71/4Kq1t5pk30Pxg8obHFqk20")]
    for day,base,ref,key in cases:
        c.TODAY=date(2026,12,day)
        c.TODAY_ISO=c.TODAY.isoformat()
        c.DAY=re.compile(f"12월 *{day}일")
        folder=os.getenv("MENU_FIXTURES")
        if folder: raw=(Path(folder)/f"mom{day}.jpg").read_bytes()
        else:
            with urlopen(f"https://k.kakaocdn.net/dn/{key}/img_xl.jpg",timeout=30) as r:
                raw=r.read(8000000)
        start=time.monotonic()
        card=c.menu_ocr(raw,"mom")
        prediction=c.choose("test","mom","",[card])
        assert prediction
        expected=menu(ref,"mom")
        current=[c.norm(x) for x in (prediction["menu"] or "").splitlines()]
        old=menu(base,"mom")
        exact=len(set(expected)&set(current))
        print("MOBILE",day,"old",len(set(expected)&set(old)),"new",exact,"of",len(expected),
              "nonmatches",len(current)-exact,"countDelta",len(current)-len(expected),
              "seconds",round(time.monotonic()-start,2),"peakKiB",resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,flush=True)
        assert exact>=6 and len(current)<=len(expected)
if __name__=="__main__":
    test()
    replay()
