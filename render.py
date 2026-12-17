"""Render the approved robot expressions as hardware-sized animated WebP."""
import io
import json
import math
from pathlib import Path
from PIL import Image, ImageDraw
from display_text import display_text
from effects import draw_alert, scene_index, CALLOUTS
from takeovers import timeline,total_seconds,draw_takeover

FONT = json.loads(Path(__file__).with_name('font.json').read_text())
FONT['/'] = ['00001','00001','00010','00100','01000','10000','10000']
FONT['+'] = ['00000','00100','00100','11111','00100','00100','00000']
FONT['-'] = ['00000','00000','00000','11111','00000','00000','00000']
FONT['?'] = ['01110','10001','00001','00010','00100','00000','00100']
FONT['.'] = ['0','0','0','0','0','0','1']
FONT["'"] = ['1','1','0','0','0','0','0']
COLORS = {'idle': '#00f0ff', 'attention': '#00f0ff', 'urgent': '#ff2bd6', 'snoozed': '#7d8cff', 'unknown': '#697e95'}
COLOR_KEYS = set(COLORS) | {'accent','text','label'}


def text_width(value):
    return max(0,sum(len(FONT.get(c,FONT[' '])[0])+1 for c in value)-1)


def footer_text(state):
    name=display_text(state.get('agent_label') or state.get('project') or 'AGENT',72)
    source=display_text(state.get('source_label',''),10)
    if source:name=source+' '+name
    detail=display_text(state.get('request_text',''),120)
    return str(state.get('agent_index',1))+'/'+str(state.get('agent_count',1))+' '+name+(': '+detail if detail else '')


def reading_seconds(state):
    if state.get('mode')=='idle':return 15
    if state.get('mode') not in ('attention','urgent'):return .1
    footer=footer_text(state)
    if state.get('request_text') or text_width(footer)>64:
        return max(7.5,1.6+(text_width(footer)+16)/24)
    return 7.5


def animation_seconds(state):
    return total_seconds(state,reading_seconds(state))


def has_checked_native_source(state):
    coverage=state.get('coverage')
    return bool(state.get('partial') and isinstance(coverage,dict) and any(
        isinstance(coverage.get(p),dict) and coverage[p].get('checked') is True for p in ('codex','claude')))


def unknown_status(state):
    if state.get('mode')!='unknown':return ''
    if has_checked_native_source(state):return 'partial'
    coverage=state.get('coverage',{})
    if isinstance(coverage,dict) and any(isinstance(coverage.get(p),dict) and
        'checking' in coverage[p].get('issues',[]) for p in ('codex','claude')):return 'checking'
    return 'offline'


def label(image, value, y, color, offset_x=None):
    rows = [FONT.get(c, FONT[' ']) for c in value]
    width = sum(len(r[0])+1 for r in rows)-1
    x = max(0, (64-width)//2) if offset_x is None else offset_x
    for glyph in rows:
        if x>63:break
        if x+len(glyph[0])<0:
            x+=len(glyph[0])+1
            continue
        for dy, row in enumerate(glyph):
            for dx, bit in enumerate(row):
                if bit == '1' and 0 <= x+dx < 64 and 0 <= y+dy < 32:
                    image.putpixel((x+dx, y+dy), color)
        x += len(glyph[0])+1


def idle_pose(seconds):
    t = seconds % 15
    stops = [(0,0,0),(2,0,0),(2.35,-4,0),(4.4,-4,0),(4.75,0,0),(6.2,0,0),(6.55,4,-2),(8.4,4,-2),(8.75,4,1),(10.6,4,1),(10.95,0,0),(15,0,0)]
    for a,b in zip(stops, stops[1:]):
        if t <= b[0]:
            u=(t-a[0])/(b[0]-a[0]);u=u*u*(3-2*u)
            x=round(a[1]+(b[1]-a[1])*u);y=round(a[2]+(b[2]-a[2])*u)
            break
    blink=max([0]+[max(0,1-abs(t-at)/.15) for at in [1.2,5.3,9.4,9.8,13.4]])
    return x,y,max(2,round(14*(1-blink)))


def frame(state, seconds, colors=None):
    mode=state.get('mode','unknown')
    if mode not in COLORS: mode='unknown'
    image=Image.new('RGB',(64,32),'black');draw=ImageDraw.Draw(image)
    from PIL import ImageColor
    palette=colors or {}
    color=ImageColor.getrgb(palette.get(mode,COLORS[mode]))
    accent=ImageColor.getrgb(palette.get('accent','#00f0ff' if mode=='urgent' else '#ff2bd6'))
    text=ImageColor.getrgb(palette.get('text','#ddfbff'))
    caption=ImageColor.getrgb(palette.get('label','#aa7cff'))
    if mode=='idle':
        dx,dy,height=idle_pose(seconds)
        for index,center in enumerate([19,45]):
            h=2 if index==1 and 11.5<seconds%15<11.8 else height
            top=16-math.ceil(h/2)+dy
            draw.rounded_rectangle((center-7+dx,top,center+6+dx,top+h-1),radius=min(2,h//2),fill=color)
        if height>4 and 6.2<seconds%15<8.5:
            draw.line((10+dx,5+dy,22+dx,3+dy),fill=accent)
        if height>4 and 12<seconds%15<13:
            draw.point((31,6),fill=accent);draw.point((32,5),fill=caption)
        return image
    if mode=='unknown':
        status=unknown_status(state)
        label(image,{'partial':'PARTIAL','checking':'CHECKING'}.get(status,'INBOX'),1,color)
        for left in [14,39]:draw.rounded_rectangle((left,13,left+10,16),radius=1,fill=color)
        label(image,{'partial':'NO ALERT','checking':'INBOX'}.get(status,'OFFLINE'),25,color)
        return image
    sleeping=mode=='snoozed'
    if not sleeping:
        event=timeline(state,seconds,reading_seconds(state))
        if event['kind']=='takeover':
            return draw_takeover(image,state,event,FONT,color,accent,caption,text)
        seconds=event['reading_time']
    count=max(0,int(state.get('count',0)))
    total_label=str(count)+' WAITING' if count<=99 else '99+ WAIT'
    if not sleeping and 1.2<seconds%8<2.7:
        total_label=CALLOUTS[scene_index(state,seconds)]
    if state.get('partial') and seconds%7.5>=3.5:total_label='PARTIAL'
    source=display_text(state.get('source_label',''),10)
    if source and not sleeping:
        phase=int(seconds//3)%3
        if phase==0:total_label=source
        elif phase==1:total_label=str(count)+' WAITING' if count<=99 else '99+ WAIT'
        else:total_label='PARTIAL' if state.get('partial') else CALLOUTS[scene_index(state,seconds)]
    label(image,'PAUSED' if sleeping else total_label,1,color if sleeping else text)
    if sleeping:
        for left in [14,39]:draw.rounded_rectangle((left,13,left+10,16),radius=1,fill=color)
    else:
        draw_alert(image,state,seconds,color,accent,caption,text)
    footer='PAUSED'
    if not sleeping:
        footer=footer_text(state)
    scrolling=not sleeping and (state.get('request_text') or text_width(footer)>64)
    offset=-max(0,math.floor(((seconds%reading_seconds(state))-.8)*24)) if scrolling else None
    label(image,footer,25,color if sleeping else caption,offset_x=offset)
    return image


def render_animation(state, colors=None):
    mode=state.get('mode')
    count=math.ceil(animation_seconds(state)*10)
    frames=[frame(state,i/10,colors=colors) for i in range(count)]
    if state.get('preview'):
        for image in frames:
            ImageDraw.Draw(image).rectangle((0,0,63,7),fill='black')
            label(image,'TEST',0,(160,180,190))
    out=io.BytesIO()
    frames[0].save(out,format='WEBP',save_all=True,append_images=frames[1:],duration=100,loop=0,lossless=True,method=4)
    return out.getvalue()
