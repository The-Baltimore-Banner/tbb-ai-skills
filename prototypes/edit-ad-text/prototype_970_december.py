"""BBA1-5054 prototype: the December text edit on the 970x250 Santa's Streetcar ad.

Throwaway evidence code, not part of the skill or its packages. BBA1-5055 builds
the real script (skills/ad-builder/scripts/edit_ad_text.py) from what this proved.

    python prototypes/edit-ad-text/prototype_970_december.py OUT_DIR FONT_FOR_5

FONT_FOR_5 is Copse-Regular.ttf (SIL OFL, Google Fonts). The ad has no "5".
The line boxes, background, and text color were measured by hand for this ad.
"""
import os
import sys
import numpy as np
from PIL import Image, ImageDraw, ImageFont
OUT, FONT5 = sys.argv[1], sys.argv[2]
HERE = os.path.dirname(os.path.abspath(__file__))
src = os.path.join(HERE, '..', '..', 'tests', 'fixtures', 'ad-edits', 'santas-streetcar-2025', 'santas-streetcar-2025-970x250.png')
im=Image.open(src).convert('RGBA'); A=np.asarray(im).copy()
a=A[...,:3].astype(float)
bg=np.array([9,61,63.]); tc=np.array([255,255,255.])
cov=np.clip(((a-bg)@(tc-bg))/((tc-bg)@(tc-bg)),0,1)
lines={'NOON-7 PM':(205,113,327,126),'SAT. DEC':(214,137,318,150),'6, 13, 20.':(233,162,299,175),'SUN. DEC':(212,186,320,199),'7, 14, 21.':(234,211,297,224)}
PAD=2
def segment(text,box):
    x0,y0,x1,y1=box
    c=cov[y0-PAD:y1+PAD+1,x0-1:x1+2]; colsum=c.sum(0); on=c.max(0)>0.06
    runs=[];i=0
    while i<len(on):
        if on[i]:
            j=i
            while j<len(on) and on[j]: j+=1
            runs.append([i,j-1]); i=j
        else: i+=1
    chars=[ch for ch in text if ch!=' ']
    while len(runs)<len(chars):
        # split the widest run at its weakest interior column
        k=max(range(len(runs)),key=lambda r: runs[r][1]-runs[r][0])
        s,e=runs[k]; inner=range(s+3,e-2)
        m=min(inner,key=lambda x: colsum[x])
        runs[k:k+1]=[[s,m],[m+1,e]] if colsum[m]>0 else [[s,m-1],[m+1,e]]
    assert len(runs)==len(chars),(text,len(runs),len(chars))
    out=[]
    for ch,(s,e) in zip(chars,runs):
        out.append((ch, x0-1+s, x0-1+e))
    return out
inv={}
for t,b in lines.items():
    for ch,s,e in segment(t,b):
        y0,y1=b[1]-PAD,b[3]+PAD
        inv.setdefault(ch,[]).append(dict(rgb=A[y0:y1+1,s:e+1].copy(), cov=cov[y0:y1+1,s:e+1].copy(), w=e-s+1, src=(t,s)))
print({k:len(v) for k,v in inv.items()})
# 9 = 6 turned 180 degrees
g6=inv['6'][0]; inv['9']=[dict(rgb=g6['rgb'][::-1,::-1].copy(), cov=g6['cov'][::-1,::-1].copy(), w=g6['w'], src=('rot6',0))]
# 5 from a font, fitted to the digit height and stroke of the inventory
def font_glyph(ch, fontpath, ref):
    h_ref=(ref['cov']>0.3).any(1).sum()
    best=None
    for px in range(10,30):
        sc=4; f=ImageFont.truetype(fontpath,px*sc)
        m=Image.new('L',(px*sc*2,px*sc*2),0); ImageDraw.Draw(m).text((px*sc//2,px*sc//4),ch,font=f,fill=255)
        m=m.resize((px*2,px*2),Image.BOX); c=np.asarray(m)/255.
        ys,xs=np.where(c>0.3); h=ys.max()-ys.min()+1
        if h==h_ref: best=(px,c,ys,xs); break
    px,c,ys,xs=best
    # align: bottom of ink to the reference bottom row
    ref_rows=np.where((ref['cov']>0.3).any(1))[0]
    top=ys.min()-ref_rows[0]
    H=ref['cov'].shape[0]
    xs_all=np.where(c.max(0)>0.06)[0]
    cc=np.zeros((H,xs_all[-1]-xs_all[0]+1))
    sub=c[top:top+H, xs_all[0]:xs_all[-1]+1]; cc[:sub.shape[0]]=sub
    rgb=np.zeros(cc.shape+(4,),np.uint8); rgb[...,:3]=np.round(bg+cc[...,None]*(tc-bg)); rgb[...,3]=255
    return dict(rgb=rgb,cov=cc,w=cc.shape[1],src=('font',px))
inv['5']=[font_glyph('5', FONT5, inv['2'][0])]
def to_cov(block):
    return np.clip(((block[...,:3].astype(float)-bg)@(tc-bg))/((tc-bg)@(tc-bg)),0,1)
def stamp(out,gl,x,ytop):
    h,w=gl['cov'].shape
    region=out[ytop:ytop+h, x:x+w]
    take=gl['cov']>to_cov(region)
    region[take]=gl['rgb'][take]
PUNCT='.,'
def line_gaps(seg):
    g=[s2-e1-1 for (c1,s1,e1),(c2,s2,e2) in zip(seg,seg[1:])]
    inner=[x for x,(c1,_,_),(c2,_,_) in zip(g,seg,seg[1:]) if c1 not in PUNCT and c2 not in PUNCT and x<4]
    return g, int(np.median(inner)) if inner else 1
def layout(word, letter_gap, punct_gap):
    seq=[];gaps=[];pending=None
    for ch in word:
        if ch==' ': pending='space'; continue
        if seq: gaps.append(pending if pending is not None else (punct_gap if ch in PUNCT else letter_gap))
        pending=None; seq.append(inv[ch][0])
    return seq,gaps
def draw_word(out, seq, gaps, cx, ytop, ybot, erase):
    width=sum(g['w'] for g in seq)+sum(gaps)
    start=int(round(cx-(width-1)/2))
    ex0=min(erase[0],start)-1; ex1=max(erase[1],start+width-1)+1
    out[ytop:ybot+1, ex0:ex1+1, :3]=bg.astype(np.uint8)
    x=start
    for g,gp in zip(seq,gaps+[0]):
        stamp(out,g,x,ytop); x+=g['w']+gp
    return (ex0,ytop,ex1,ybot)
def edit_line(old_text, box, new_text, out, space=None):
    seg=segment(old_text,box); gaps,letter_gap=line_gaps(seg)
    ytop,ybot=box[1]-PAD,box[3]+PAD
    olds=old_text.split(' '); news=new_text.split(' ')
    if len(olds)==len(news):
        # word by word; keep words that do not change
        changed=[];i=0
        for ow,nw in zip(olds,news):
            n=len(ow); ws=seg[i:i+n]; i+=n
            if ow==nw: continue
            pg=[gaps[seg.index(a)] for a,b in zip(ws,ws[1:]) if b[0] in PUNCT]
            seq,gp=layout(nw, letter_gap, pg[0] if pg else 0)
            changed.append(draw_word(out,seq,gp,(ws[0][1]+ws[-1][2])/2,ytop,ybot,(ws[0][1],ws[-1][2])))
        return changed
    # different word count: rebuild the whole line, centered
    seq,gp=[],[]
    sp=space if space is not None else 6
    words=new_text.split(' ')
    for k,w in enumerate(words):
        s2,g2=layout(w,letter_gap,0)
        if seq: gp.append(sp)
        seq+=s2; gp+=g2
    return [draw_word(out,seq,gp,(seg[0][1]+seg[-1][2])/2,ytop,ybot,(seg[0][1],seg[-1][2]))]
out=A.copy()
boxes=[]
boxes+=edit_line('6, 13, 20.',lines['6, 13, 20.'],'5, 12, 19.',out)
boxes+=edit_line('7, 14, 21.',lines['7, 14, 21.'],'6, 13, 20.',out)
seg=segment('NOON-7 PM',lines['NOON-7 PM']); space=[s2-e1-1 for (c1,s1,e1),(c2,s2,e2) in zip(seg,seg[1:]) if c1=='7'][0]
boxes+=edit_line('NOON-7 PM',lines['NOON-7 PM'],'10 AM-7 PM',out,space)
res=Image.fromarray(out,'RGBA'); res.save(os.path.join(OUT,'970x250-december.png'))
# proof: no pixel outside boxes changed
mask=np.zeros(A.shape[:2],bool)
for x0,y0,x1,y1 in boxes: mask[y0:y1+1,x0:x1+1]=True
diff=(out!=A).any(2)
print('changed outside boxes:', int((diff&~mask).sum()), 'changed inside:', int((diff&mask).sum()), 'boxes', boxes)
# before/after zoom
crop=(195,105,340,230)
b=im.crop(crop).resize((145*5,125*5),Image.NEAREST); c=res.crop(crop).resize((145*5,125*5),Image.NEAREST)
sheet=Image.new('RGBA',(145*10+20,125*5),(255,255,255,255)); sheet.paste(b,(0,0)); sheet.paste(c,(145*5+20,0)); sheet.save(os.path.join(OUT,'970x250-december-before-after-5x.png'))
