"""Compose actual local thumbnails; reuse existing disk/memory cache per image."""
import io
from PIL import Image,ImageDraw

def compose(root,entry,cache,detail=False,current=lambda:True):
    w,h=(260,216) if detail else (156,114)
    out=Image.new('RGBA',(w,h),'#171b22');draw=ImageDraw.Draw(out)
    mini=30 if not detail else 54
    def tile(e,x,y,tw,th):
        if not current():raise ValueError('stale')
        try:
            if not e:raise ValueError('no icon')
            with Image.open(io.BytesIO(cache.get(root,e))) as src:
                im=src.convert('RGBA');im.thumbnail((tw-2,th-2),Image.Resampling.LANCZOS)
            out.alpha_composite(im,(x+(tw-im.width)//2,y+(th-im.height)//2))
        except Exception:
            draw.rectangle((x,y,x+tw-1,y+th-1),outline='#485160');draw.line((x+4,y+4,x+tw-5,y+th-5),fill='#87919e');draw.line((x+tw-5,y+4,x+4,y+th-5),fill='#87919e')
    parts=entry['parts'];count=len(parts);cols=2 if count>3 else 1
    main_w=w-cols*mini-4;tile(entry['main'],0,0,main_w,h)
    rows=(count+cols-1)//cols;top=max(0,(h-rows*mini)//2)
    for i,e in enumerate(parts):tile(e,main_w+4+(i%cols)*mini,top+(i//cols)*mini,mini,mini)
    if entry['extra']:
        draw.rectangle((w-29,0,w-1,13),fill='#315d91');draw.text((w-27,1),f"+{entry['extra']}",fill='white')
    return out
