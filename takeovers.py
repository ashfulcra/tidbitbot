"""Full-display attention cards and a timeline that pauses the request scroll."""
import math
from PIL import Image, ImageDraw
from effects import scene_index


def severity(state):
    if state.get('mode')=='urgent':return 'urgent'
    return 'warning' if state.get('alert_severity')=='warning' else 'normal'


def schedule(state,reading_duration):
    if state.get('mode') not in ('attention','urgent'):return []
    level=state.get('reminder_level',0)
    level=max(0,min(2,level)) if type(level) is int else 0
    kind=severity(state)
    if kind=='urgent':intro,repeat,gap=3.6,2.6,8
    elif kind=='warning':intro,repeat,gap=3.2,2.2,12
    else:intro,repeat,gap=2.8,1.8,(12 if level==2 else 18 if level==1 else 24)
    events=[(0,intro,0)]
    inserted=intro
    for at in range(gap,math.ceil(reading_duration-3),gap):
        start=at+inserted
        events.append((start,start+repeat,at))
        inserted+=repeat
    return events


def total_seconds(state,reading_duration):
    return reading_duration+sum(end-start for start,end,_ in schedule(state,reading_duration))


def timeline(state,seconds,reading_duration):
    total=total_seconds(state,reading_duration)
    t=max(0,seconds)%total
    inserted=0
    for index,(start,end,at) in enumerate(schedule(state,reading_duration)):
        if start<=t<end:
            return {'kind':'takeover','phase':t-start,'index':index,'reading_time':at}
        if t>=end:inserted+=end-start
    return {'kind':'reading','reading_time':max(0,t-inserted)}


def big_word(image,value,y,color,font,width=60,height=14,x=None):
    natural=max(1,sum(len(font.get(c,font[' '])[0])+1 for c in value)-1)
    mask=Image.new('L',(natural,7));d=ImageDraw.Draw(mask);left=0
    for c in value:
        glyph=font.get(c,font[' '])
        for yy,row in enumerate(glyph):
            for xx,bit in enumerate(row):
                if bit=='1':d.point((left+xx,yy),fill=255)
        left+=len(glyph[0])+1
    w=min(width,natural*2)
    mask=mask.resize((w,height),Image.Resampling.NEAREST)
    image.paste(color,((64-w)//2 if x is None else x,y),mask)


def draw_takeover(image,state,event,font,base,accent,caption,white):
    phase=event['phase'];kind=severity(state)
    level=state.get('reminder_level',0)
    level=max(0,min(2,level)) if type(level) is int else 0
    seed=scene_index(state,0)+event['index']+level+int(phase/1.4)
    if kind=='urgent':primary=(255,36,66);flash_period=.5
    elif kind=='warning':primary=(255,196,0);flash_period=.6
    else:primary=(base,accent,caption,(190,255,38))[seed%4];flash_period=.7
    inverse=int(phase/flash_period)%2==1
    background=(0,0,0) if inverse else primary
    ink=primary if inverse else (0,0,0)
    image.paste(background,(0,0,64,32));d=ImageDraw.Draw(image)
    # Two neon rails anchor custom palettes even as full-screen fills change.
    d.rectangle((0,0,63,31),outline=base)
    d.rectangle((1,1,62,30),outline=accent)
    words=('ACT','NOW') if kind=='urgent' else ('CHECK','THIS') if kind=='warning' else ('NEED','YOU')
    layout=seed%4
    if layout==0:
        big_word(image,words[0],2,ink,font,height=13)
        big_word(image,words[1],17,ink,font,height=13)
    elif layout==1:
        count=max(0,int(state.get('count',0)))
        digits=str(count) if count<=99 else '99+'
        big_word(image,digits,3,ink,font,width=31,height=26,x=3)
        d.line((35,3,35,28),fill=ink)
        right=('ACT','NOW') if kind=='urgent' else ('CHECK','ASK') if kind=='warning' else ('NEED','YOU')
        big_word(image,right[0],5,ink,font,width=25,height=8,x=37)
        big_word(image,right[1],18,ink,font,width=25,height=8,x=37)
    elif layout==2:
        d.rectangle((5,4,10,20),fill=ink);d.rectangle((5,24,10,28),fill=ink)
        big_word(image,words[0] if kind!='normal' else 'YOUR',2,ink,font,width=46,height=13,x=16)
        big_word(image,words[1] if kind!='normal' else 'TURN',17,ink,font,width=46,height=13,x=16)
    else:
        # Moving edge chevrons plus oversized typography replace the robot.
        drift=int(phase*8)%8
        for y in range(-8,40,8):
            d.line((2,y+drift,6,y+4+drift),fill=ink,width=2)
            d.line((61,y+drift,57,y+4+drift),fill=ink,width=2)
        big_word(image,words[0] if kind!='normal' else 'LOOK',2,ink,font,width=48,height=13)
        big_word(image,words[1] if kind!='normal' else 'HERE',17,ink,font,width=48,height=13)
    return image
