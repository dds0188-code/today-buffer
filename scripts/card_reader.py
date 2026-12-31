"""CPU-only OCR. A single decode supplies text detection, line crops and contrast retries."""
from functools import lru_cache
from pathlib import Path
import re, os, hashlib, urllib.request

@lru_cache(maxsize=1)
def models():
    root=Path(os.environ.get("MENU_MODELS",Path.home()/".cache/lunch-ocr"))
    for line in Path(__file__).with_name("models.sha256").read_text().splitlines():
        digest,name=line.split()
        path=root/name
        if path.is_file() and hashlib.sha256(path.read_bytes()).hexdigest()==digest:
            continue
        repo,file=name.split("/")
        with urllib.request.urlopen(f"https://huggingface.co/PaddlePaddle/{repo}/resolve/main/{file}",timeout=25) as resp:
            data=resp.read(16000000)
        if hashlib.sha256(data).hexdigest()!=digest:
            raise ValueError("model checksum")
        path.parent.mkdir(parents=True,exist_ok=True)
        path.write_bytes(data)
    os.environ["PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK"]="True"
    from paddleocr import TextDetection, TextRecognition
    def model(cls,name):
        return cls(model_name=name,model_dir=str(root/name),device="cpu",cpu_threads=2,enable_mkldnn=False)
    return model(TextDetection,"PP-OCRv5_mobile_det"),model(TextRecognition,"korean_PP-OCRv5_mobile_rec")

def read(raw,owner):
    from io import BytesIO
    from PIL import Image, ImageOps
    import numpy as np
    import cv2
    cv2.setNumThreads(1)
    with Image.open(BytesIO(raw)) as src:
        if src.width*src.height>20000000 or min(src.size)<235:
            return []
        im=ImageOps.exif_transpose(src).convert("RGB")
        im.thumbnail((1600,2000))
        pic=np.ascontiguousarray(np.asarray(im)[:,:,::-1])
    det,rec=models()
    height,width=pic.shape[:2]
    out=next(iter(det.predict(pic,limit_side_len=960,limit_type="max")))
    groups=[]
    for poly in sorted(out["dt_polys"],key=lambda p:p[:,1].mean()):
        x,y,w,h=cv2.boundingRect(poly.astype(np.int32))
        if h<height*.012 or w<width*.035: continue
        if owner=="mom" and (h>height*.12 or not .15*width<x+w/2<.85*width):continue
        mid=y+h/2
        if groups and abs(mid-groups[-1][0])<h*.45:
            groups[-1][1].append((x,y,x+w,y+h))
        else:
            groups.append((mid,[(x,y,x+w,y+h)]))
    if len(groups)<3 or len(groups)>36:return []
    crops=[]
    for mid,boxes in groups:
        a=min(b[0] for b in boxes); b=min(b[1] for b in boxes)
        c=max(b[2] for b in boxes); d=max(b[3] for b in boxes)
        pad=max(2,int((d-b)*.05))
        crop=pic[max(0,b-pad):d+pad,max(0,a-pad):c+pad]
        gray=crop.min(axis=2) if owner=="mom" else cv2.cvtColor(crop,cv2.COLOR_BGR2GRAY)
        if np.median(gray)<100: gray=255-gray
        contrast=cv2.threshold(gray,0,255,cv2.THRESH_BINARY+cv2.THRESH_OTSU)[1]
        # Remove tiny decorative marks disconnected from the main run of text.
        count,_,stats,_=cv2.connectedComponentsWithStats(255-contrast)
        h,w=gray.shape
        parts=sorted((x,x+dx) for x,y,dx,dy,area in stats[1:] if dy>.22*h and area>.012*h*h)
        spans=[]
        for x,right in parts:
            if not spans or x-spans[-1][1]>.75*h: spans.append([x,right])
            else: spans[-1][1]=max(spans[-1][1],right)
        l,r=max(spans,key=lambda t:t[1]-t[0],default=(0,w))
        tight=crop[:,max(0,l-pad):r+pad] if r-l>.55*w else crop
        trim=int(h*.10)
        for sample in [crop,cv2.cvtColor(contrast,cv2.COLOR_GRAY2BGR),tight[trim:h-trim]]:
            crops.append(np.ascontiguousarray(sample))
    values=list(rec.predict(crops,batch_size=8))
    rows=[]
    for i,(mid,boxes) in enumerate(groups):
        opts=values[3*i:3*i+3]
        def votes(v):
            return sum(u["rec_text"].replace(" ","")==v["rec_text"].replace(" ","") for u in opts)
        best=max(opts,key=lambda v:v["rec_score"]+.005*(votes(v)-1))
        text=best["rec_text"].strip()
        score=float(best["rec_score"])
        agree=votes(best)>=2
        rows.append((text,round(score,4),agree,round(mid/height,3)))
    return rows
