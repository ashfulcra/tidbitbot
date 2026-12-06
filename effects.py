"""Six small robot performances, clipped to the band between the text rows."""
import hashlib
import math
from PIL import Image, ImageDraw

SCENES = ('RADAR','ARCADE','BEACON','GLITCH','COMET','WAVE')
CALLOUTS = ('NEED YOU','YOUR TURN','PING!','HEY HUMAN','CHECK IN','OVER HERE')


def scene_index(state,seconds):
    explicit=state.get('visual_variant')
    if type(explicit) is int:
        start=explicit
    else:
        name=str(state.get('agent_label') or state.get('project') or 'AGENT')
        start=hashlib.blake2s(name.encode(),digest_size=1).digest()[0]
    turn=state.get('visual_round',0)
    if type(turn) is not int:turn=0
    return (start+turn+int(max(0,seconds)//8))%len(SCENES)


def dim(color,amount):
    return tuple(round(c*amount) for c in color)


def draw_alert(image,state,seconds,base,accent,caption,white):
    # Clipping the entire performance keeps scanlines, particles and movement
    # out of both the count and the continuous request marquee.
    band=Image.new('RGB',(64,16),'black');d=ImageDraw.Draw(band)
    scene=scene_index(state,seconds);p=seconds%8
    level=state.get('reminder_level',0)
    level=max(0,min(2,level)) if type(level) is int else 0
    blink=abs(p-5.8)<.12
    look=round(2*math.sin(p*1.3))
    burst=p<.8 or (level>=1 and 3.2<p<4) or (level>=2 and 6.3<p<7.1)
    strength=(math.sin(p*math.pi/.8)**2 if p<.8 else .7) if burst else 0
    bright=tuple(round(a+(b-a)*strength*.6) for a,b in zip(base,white))

    def eye(left,top=4,width=12,height=8):
        if blink:top=7;height=2
        d.rounded_rectangle((left,top,left+width-1,top+height-1),radius=min(2,height//2),fill=dim(base,.18),outline=base)
        if height>3:d.rectangle((left+4+look,top+2,left+6+look,top+height-3),fill=bright)

    if scene==0:  # radar sweep, curious tracking pupils
        sweep=int(p*9)%60+2
        d.line((sweep,1,sweep,14),fill=dim(base,.23))
        eye(13,3,14,10);eye(38,3,14,10)
        d.arc((24,1,40,15),205,335,fill=accent)
        d.line((7,14,57,14),fill=dim(base,.35));d.point((sweep,14),fill=white)
    elif scene==1:  # arcade visor with stacked neon rails
        d.line((8,1,25,1,29,4),fill=accent);d.line((35,4,39,1,56,1),fill=accent)
        for left in (12,38):
            d.polygon([(left,4),(left+13,4),(left+10,12),(left+2,12)],fill=dim(base,.24),outline=base)
            y=8 if blink else 6
            d.line((left+3,y,left+9,y),fill=bright,width=1 if blink else 3)
        d.line((28,13,35,13),fill=caption)
        for x in range(6,61,7):d.point((x,15),fill=accent if (x+int(p*6))%3 else base)
    elif scene==2:  # beacon, larger eyes and expanding signal brackets
        bounce=round(math.sin(p*2)*1)
        eye(13,4+bounce,13,8);eye(39,4-bounce,13,8)
        radius=1+int(p*2)%4
        d.arc((3-radius,3,9+radius,13),100,260,fill=accent)
        d.arc((54-radius,3,60+radius,13),-80,80,fill=accent)
        d.line((29,2,32,0,35,2),fill=white if burst else caption)
    elif scene==3:  # localized signal glitch; no whole-screen flashes
        jolt=1 if p%3<.2 else 0
        eye(13+jolt);eye(39-jolt)
        stripe=3+int(p*5)%10
        d.line((9,stripe,27,stripe),fill=accent)
        d.line((37,15-stripe,56,15-stripe),fill=caption)
        d.line((4,1,11,1),fill=accent);d.line((53,14,60,14),fill=base)
        d.point((31,6+int(p)%4),fill=white)
    elif scene==4:  # comet trails around bright diamond robot eyes
        for center in (19,45):
            if blink:d.line((center-5,8,center+5,8),fill=base,width=2)
            else:
                d.polygon([(center,2),(center+7,8),(center,14),(center-7,8)],fill=dim(base,.18),outline=base)
                d.line((center-3,8,center+3,8),fill=bright)
                d.line((center,5,center,11),fill=bright)
        for n in range(4):
            x=int(p*14+n*17)%64;y=(n*5+2)%16
            d.line((x-3,y,x,y),fill=caption);d.point((x,y),fill=accent)
    else:  # a little robot waving from alternating sides
        lean=round(math.sin(p*1.5))
        eye(14+lean);eye(38+lean)
        left=int(p//2)%2==0
        x=4 if left else 59;wave=round(2*math.sin(p*6))
        d.line((x,13,x,5+wave),fill=accent,width=2)
        d.line((x-2,5+wave,x+2,5+wave),fill=white)
        d.point((x-2,3+wave),fill=accent);d.point((x+2,3+wave),fill=accent)
        d.line((29,12,31,14,34,12),fill=caption)

    if burst:
        reach=2+round(strength*3)
        for x,direction in ((1,1),(62,-1)):
            d.line((x,reach,x,1,x+direction*reach,1),fill=accent)
            d.line((x,15-reach,x,14,x+direction*reach,14),fill=bright)
    if level:
        y=int(p*(2+level))%14+1
        d.line((0,max(0,y-2),0,y),fill=accent)
        d.line((63,15-y,63,min(15,17-y)),fill=accent)
        if level==2:
            d.line((28,1,31,3,34,1),fill=white)
            d.line((28,15,31,13,34,15),fill=accent)
    if state.get('mode')=='urgent':
        d.line((12,1,26,3),fill=white);d.line((38,3,52,1),fill=white)
        d.line((31,5,31,8),fill=accent);d.point((31,10),fill=accent)
    image.paste(band,(0,8))
