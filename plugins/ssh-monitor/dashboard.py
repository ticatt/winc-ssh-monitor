"""Compact Winc monitor views. Only uses the local Python standard library."""
from html import escape
from math import ceil
import re
import shlex
from unicodedata import east_asian_width

MIB = 1024 ** 2
# Winc passes the active palette's text color into each SVG. Keep neutral
# surfaces translucent so the sidebar background comes from the host too, and
# lift muted dark-theme text while leaving dark light-theme text unchanged.
TEXT = "currentColor"
BASE = (TEXT, .025)
LINE = (TEXT, .16)
RULE = (TEXT, .11)
TRACK = (TEXT, .17)
LABEL = (TEXT, .93)
FAINT = (TEXT, .87)
SECONDARY = (TEXT, .84)
TEXT_LUT = (
    "0 0.05 0.1 0.15 0.2 0.25 0.3 0.35 0.4 0.45 0.5 "
    "0.86 0.88 0.9 0.92 0.935 0.95 0.965 0.98 0.99 1"
)
BLUE = "#5998d8"
GREEN = "#36a27f"
GOLD = "#cf972e"
ORANGE = "#df7f42"
BUSY_FILL = ("#5299e8", .135)
BUSY_EDGE = ("#548fcb", .40)
HELD_FILL = ("#629fdf", .064)
SELECTED = ("#4d96e4", .19)
GPU_INK = "#629fe2"
VRAM_INK = "#42ac9f"
DISK_WARN = "#c58517"
DISK_HIGH = "#df5847"
PAGE = 16


def paint(kind, color):
    if isinstance(color, tuple):
        value, alpha = color
        return f'{kind}="{value}" {kind}-opacity="{alpha:g}"'
    return f'{kind}="{color}"'


def fmt(n, places=1):
    return "—" if n is None else ("%.*f" % (places, n))


def pct(n):
    return "—" if n is None else "%.0f%%" % n


def ratio(used, total):
    return used * 100 / total if used is not None and total else None


def gib(mib):
    return "—" if mib is None else "%.1f" % (mib / 1024)


def capacity(n, long=False):
    if n is None:
        return "—"
    for unit in ("B", "KiB", "MiB", "GiB", "TiB", "PiB"):
        if n < 1024:
            break
        n /= 1024
    return fmt(n, 0 if unit == "B" else 1) + (" " + unit if long else unit[0])


def rate(n):
    return "—" if n is None else capacity(n) + "/s"


def ink(v):
    if v is None:
        return TRACK
    return ORANGE if v >= 90 else GOLD if v >= 70 else BLUE


def disk_ink(v):
    """Use the same rounded percentage users see in the disk table."""
    if v is None:
        return None
    return DISK_HIGH if round(v)>=90 else DISK_WARN if round(v)>=80 else None


def safe(s):
    return "".join(c if c.isprintable() else " " for c in str(s))


def advance(ch):
    if ch in " ilI.,:;'|!":
        return .285
    if ch.isdigit():
        return .56
    if ch in "rtfj()[]-/":
        return .37
    if ch in "W@":
        return 1.04
    if ch in "mwM%&…":
        return .92
    if ch.isascii():
        return .69 if ch.isupper() else .56
    return 1.02 if east_asian_width(ch) in ("F", "W", "A") else .79


def fit(s, limit, size):
    if limit is None or sum(advance(c) for c in s) * size <= limit:
        return s
    if limit < size:
        return ""
    w = size
    for i, c in enumerate(s):
        w += advance(c) * size
        if w > limit:
            return s[:i].rstrip() + "…"
    return s


class Canvas:
    """One vector drawing with Winc hit areas in the same logical pixels."""
    def __init__(self, panel):
        self.p = panel
        self.t = panel.t
        self.w = max(226, min(4096, int(panel.width)))
        self.delta = panel.font_delta + 0.5
        self.parts = []
        self.texts = []
        self.spots = []

    def label(self, x, y, s, color=TEXT, size=11, strong=False, align="start", limit=None):
        size += self.delta
        s = fit(safe(s), limit, size)
        weight = ' font-weight="700"' if strong==700 else ' font-weight="600"' if strong else ""
        elem = (f'<text x="{x:g}" y="{y:g}" font-size="{size:g}" {paint("fill",color)}'
                f' text-anchor="{align}"{weight}>{escape(s, quote=False)}</text>')
        if color == TEXT or (isinstance(color, tuple) and color[0] == TEXT):
            self.texts.append(elem)
        else:
            self.parts.append(elem)

    def right(self, x, y, s, *args, **kwargs):
        self.label(x, y, s, *args, align="end", **kwargs)

    def mid(self, x, y, s, *args, **kwargs):
        self.label(x, y, s, *args, align="middle", **kwargs)

    def rect(self, x, y, w, h, color, r=0, border=None):
        if w <= 0 or h <= 0:
            return
        stroke = " "+paint("stroke",border) if border else ""
        self.parts.append(f'<rect x="{x:g}" y="{y:g}" width="{w:g}" height="{h:g}"'
                          f' {paint("fill",color)} rx="{r:g}"{stroke}/>')

    def path(self, points, color, width=1.2, fill="none"):
        self.parts.append(f'<path d="{points}" {paint("fill",fill)} {paint("stroke",color)}'
                          f' stroke-width="{width}" stroke-linejoin="round" stroke-linecap="round"/>')

    def card(self, x, y, w, h, fill=BASE):
        self.rect(x+.5, y+.5, w-1, h-1, fill, 4, BUSY_EDGE if fill==BUSY_FILL else LINE)

    def bar(self, x, y, w, value, h=3, color=None):
        self.rect(x, y, w, h, TRACK, .8)
        if value is not None and value > 0:
            self.rect(x, y, max(1, w*min(value,100)/100), h, color or ink(value), .8)

    def trend(self, key, x, baseline, w):
        """Anchor a faint full-width history to its utilization track."""
        series = list(self.p.history.get(key, ()))
        if len(series)<2 or w<30:
            return
        pts = [(x+w*(1-(len(series)-i-1)/40), baseline-7.5*min(100,max(0,v))/100)
               for i,v in enumerate(series)]
        line = "M"+" L".join("%.1f %.1f" % xy for xy in pts)
        self.path(line+f" V{baseline:g} H{pts[0][0]:.1f} Z","none",0,("#629fdf",.13))
        self.path(line,("#659ad0",.70),.85)

    def hit(self, x, y, w, h, key):
        # No ephemeral, constantly changing text over the live readings.
        if key:
            self.spots.append(dict(x=x,y=y,w=w,h=h,id=key))

    def node(self, h, alt, name):
        h = ceil(h)
        body = "".join(self.parts)
        if self.texts:
            filt = (f'<defs><filter id="t" x="0" y="0" width="{self.w}" height="{h}"'
                    ' filterUnits="userSpaceOnUse" color-interpolation-filters="sRGB">'
                    '<feComponentTransfer color-interpolation-filters="sRGB">'
                    f'<feFuncR type="table" tableValues="{TEXT_LUT}"/>'
                    f'<feFuncG type="table" tableValues="{TEXT_LUT}"/>'
                    f'<feFuncB type="table" tableValues="{TEXT_LUT}"/>'
                    '</feComponentTransfer></filter></defs>')
            body = filt + body + '<g filter="url(#t)">' + "".join(self.texts) + '</g>'
        svg = (f'<svg xmlns="http://www.w3.org/2000/svg" width="{self.w}" height="{h}"'
               f' viewBox="0 0 {self.w} {h}" font-family="Segoe UI, Microsoft YaHei UI, '
               'Microsoft YaHei, PingFang SC, Helvetica Neue, sans-serif">' + body + '</svg>')
        return dict(type="svg", id=name, width=self.w, height=h, source=svg,
                    alt=alt, hotspots=self.spots)


def language_button(c, right):
    c.rect(right-30,7,1,14,LINE)
    c.mid(right-14,18,c.t("EN","中"),LABEL,10.5,True)
    c.hit(right-29,0,29,28,key="language")


def toolbar(p):
    c = Canvas(p)
    w = c.w = max(98,min(c.w,int(p.width))-92)
    if w>=126:
        language_button(c,w)
    right = w-39
    full = p.language=="English" and right>=200
    stride = 72 if full else 46 if p.language=="English" else 43
    for x,key,name in [(0,"overview",p.t("性能","Overview" if full else "Stats")),
                       (stride,"process",p.t("进程","Processes" if full else "Tasks"))]:
        active = p.mode==key
        c.mid(x+stride/2,18,name,TEXT if active else LABEL,11.5,active)
        if active:
            c.rect(x+4,26,stride-8,2,BLUE)
        c.hit(x,0,stride,28,key=key)
    left = 2*stride+10
    # Reserve a full clock even when the status changes. Keep the row count
    # independent of sample state to avoid shifting the rest of the panel.
    compact = right-left<118
    line = Canvas(p) if compact else c
    if compact:
        line.w=min(line.w,int(p.width))
        left,right=7,line.w-7
        if w<126:
            language_button(line,line.w)
            right-=34
    status = p.t("已暂停","Paused") if p.paused else p.t("异常","Error") if p.error else ""
    line.rect(left,11,6,6,GOLD if status else GREEN,3)
    line.label(left+12,18,status or p.host(),LABEL,10.5,limit=right-left-73)
    line.right(right,18,p.stamp or ("—" if status else p.t("连接中","Waiting…")),LABEL,10.5)
    choice = dict(type="select",id="interval",kind="dropdown",compact=True,opens="down",
                  options=[f"{i} s" for i in p.intervals],value=p.intervals.index(p.interval))
    pause = Canvas(p)
    pause.w=23
    if p.paused:
        pause.path("M7 8 l9 6 -9 6 Z","none",0,TEXT)
    else:
        pause.rect(7,9,2,10,LABEL,.4)
        pause.rect(13,9,2,10,LABEL,.4)
    pause.hit(0,0,23,28,key="pause")
    row=dict(type="box",direction="row",gap=2,children=[
        c.node(28,p.t("系统监控","System monitor"),"nav"),choice,
        pause.node(28,p.t("继续","Resume") if p.paused else p.t("暂停","Pause"),"runIcon")])
    if compact:
        return dict(type="box",gap=0,children=[row,line.node(28,status or p.host(),"sampleStatus")])
    return row


def notice(p):
    c=Canvas(p)
    if p.error:
        msg = p.t("采集失败 · ","Error · ")+p.t(*p.error)
        c.label(5,16,msg,TEXT,10.5,limit=c.w-62)
        c.right(c.w-6,16,p.t("重试","Retry"),TEXT,11,True)
        c.hit(0,0,c.w,23,key="retry")
    else:
        msg = p.t("监控已暂停","Monitoring paused") if p.paused else p.t("正在采集主机指标…","Reading host metrics…")
        c.label(5,16,msg,LABEL,11)
    return c.node(24,msg,"notice")


GAP = 7
HOST_H = 104


def grid_cell(w,cols,index):
    """Use the full content width without rounding gaps between columns."""
    pitch = w+GAP
    left = (index*pitch)//cols
    return left, ((index+1)*pitch)//cols-left-GAP


def grid_capacity(c):
    # Reserve room for model, readouts and padding, even at the larger font.
    minimum = 182 + round(14*c.p.font_delta)
    return max(1,(c.w+GAP)//(minimum+GAP))


def host_metrics(c, y):
    d, w = c.p.data, c.w
    cols = 4 if grid_capacity(c)>=4 else 2
    half = grid_cell(w,cols,0)[1]
    total, free = d["ram"]
    short = half < 151
    pad = 10 if short else 13
    for j, (title,key,v) in enumerate([("CPU","cpu",d["busy"]), (c.t("内存","RAM"),"ram",d["mem"])]):
        x,col = grid_cell(w,cols,j)
        left, right = x+pad, x+col-pad
        c.card(x, y, col, HOST_H)
        c.label(left, y+21, title, TEXT, 11.5, True)
        c.trend(key,left,y+33,right-left)
        c.right(right, y+21, pct(v), TEXT, 11.5, True)
        c.bar(left, y+33, right-left, v)
        if j:
            rows = list(zip(c.t(["已用","可用","总计"],["Used","Free","Total"]),map(capacity,[total-free,free,total])))
        else:
            rows = [(str(t) + (c.t(" 分","m") if short else c.t(" 分钟"," min")),
                     fmt(n) if short else f'{fmt(n)} / {d["cores"]}'+c.t(" 核"," cores" if col>=175 else "c"))
                    for t,n in zip((1,5,15), d["load"])]
        for k,(label,val) in enumerate(rows):
            pos = y+53+k*19
            c.label(left, pos, label, LABEL, 10.5)
            c.right(right, pos, val, TEXT, 11, limit=right-left-(34 if short else 47))
    if cols==4:
        rate_cards(c,y,cols)
    return y+HOST_H+GAP


def storage(c, y):
    d, w = c.p.data, c.w
    vols = d.get("volumes") or []
    if len(vols)>1 and grid_capacity(c)>=3:
        cols=min(len(vols),grid_capacity(c))
        stride = 64+GAP
        for i,(name,total,used,free) in enumerate(vols):
            x,col=grid_cell(w,cols,i%cols)
            top=y+(i//cols)*stride
            l,r=x+13,x+col-13
            c.card(x,top,col,64)
            v=ratio(used,total)
            tone=disk_ink(v)
            title=c.t("磁盘  ","Disk  ")+name
            room=r-l-88
            if fit(title,room,11+c.delta)!=title:
                title=tail_label(name,room,11+c.delta)
            c.label(l,top+21,title,TEXT,11,True)
            c.right(r,top+21,c.t("可用  ","Free  ")+capacity(free),LABEL,10.5)
            c.label(l,top+41,capacity(used)+" / "+capacity(total),TEXT,10.5)
            c.right(r,top+41,pct(v),tone or TEXT,12,700)
            c.bar(l,top+49,r-l,v,color=tone or BLUE)
        y+=stride*ceil(len(vols)/cols)
    elif vols:
        # Each mount stays on one line, with consistent column positions.
        pad = 10 if w<260 else 13
        stride = 30
        h = 33 + stride*len(vols)
        c.card(0,y,w,h)
        c.label(pad,y+21,c.t("磁盘","Disk"),TEXT,11.5,True)
        used_x = w-pad-44
        free_x = max(88,used_x*0.47)
        c.right(free_x,y+21,c.t("可用","Free"),LABEL,10.5)
        c.right(used_x,y+21,c.t("已用 / 总量","Used / Total"),LABEL,10.5)
        c.right(w-pad,y+21,c.t("占用","Used"),LABEL,10.5)
        for i,(name,total,used,free) in enumerate(vols):
            t=y+42+i*stride
            v=ratio(used,total)
            tone=disk_ink(v)
            room=max(29,free_x-pad-50)
            c.label(pad,t,tail_label(name,room,11+c.delta),TEXT,11,True)
            c.right(free_x,t,capacity(free),TEXT,10.5)
            sep = "/" if w<250 else " / "
            c.right(used_x,t,capacity(used)+sep+capacity(total),TEXT,10.5)
            c.right(w-pad,t,pct(v),tone or TEXT,12,700)
            c.bar(pad,t+6,w-2*pad,v,color=tone or BLUE)
        y+=h+GAP
    return y if grid_capacity(c)>=4 else rate_cards(c,y,2)


def rate_cards(c,y,cols):
    d,w = c.p.data,c.w
    rx,tx = d.get("netrate") or [None,None]
    r,s = d.get("iorate") or [None,None]
    wide = cols == 4
    width = grid_cell(w,cols,0)[1]
    pad = 13 if width >= 160 else 10
    height = HOST_H if wide else 72
    # SVG text uses baselines. Center all three lines as one group.
    mid = y + height//2 + 4
    step = 35 if wide else 19
    for j,(name,values) in enumerate([(c.t("服务器网络","Network"), [(c.t("↑ 上传","↑ Upload"),tx),(c.t("↓ 下载","↓ Download"),rx)]),
                                      (c.t("磁盘 I/O","Disk I/O"), [(c.t("读取","Read"),r),(c.t("写入","Write"),s)])]):
        x,col=grid_cell(w,cols,cols-2+j)
        left,right = x+pad,x+col-pad
        c.card(x,y,col,height)
        c.label(left,mid-step,name,TEXT,11.5 if wide else 11,True)
        if wide:
            c.rect(left,y+33,right-left,1,LINE)
        elif width >= 160:
            c.rect(x+col//2,mid-11,1,33,LINE)
        for k,(label,value) in enumerate(values):
            if wide:
                pos = mid+k*step
                c.label(left,pos,label,LABEL,10.5)
                c.right(right,pos,rate(value),TEXT,11,True)
            elif width >= 160:
                a = left+k*(col//2+1)
                c.label(a,mid,label,LABEL,10)
                c.label(a,mid+step,rate(value),TEXT,11,True)
            else:
                brief=(("↑","↓"),("R","W"))[j][k] if width<120 else (("Up","Down"),("Read","Write"))[j][k]
                pos = mid+k*step
                c.label(left,pos,c.t(label[-2:],brief),LABEL,10)
                c.right(right,pos,rate(value),TEXT,10.5,limit=right-left-(27 if width<120 else 34))
    return y+height+GAP


def model(g):
    return safe(g["name"]).replace("NVIDIA ", "", 1)


def owner(d, g, t):
    """Aggregate by user, so two jobs of the same owner are one entry."""
    owners = {}
    for pid, used in g["jobs"]:
        name = d["processes"].get(str(pid), ["", f"PID {pid}"])[1]
        owners.setdefault(name, []).append(used)
    parts = []
    for name, jobs in owners.items():
        n = sum(jobs) if None not in jobs else None
        parts.append((-(n or 0), name, "" if n is None else gib(n)+"G"))
    if parts:
        parts.sort()
        _,name,mem = parts[0]
        if len(parts)>1:
            mem += f"  +{len(parts)-1}"
        return name, mem.strip()
    if g["id"] in d["idle"]:
        return t("空闲","Idle"), ""
    msg = t("未见计算进程","No compute jobs") if d["gpu"]=="ok" else t("进程信息不可用","Jobs unavailable")
    return msg, ""


def thermal(g, show_limit=False):
    temp = "—" if g["temp"] is None else fmt(g["temp"],0)+"°C"
    power = fmt(g["watts"],0)
    if g["watts"] is not None:
        if show_limit and g["cap"] is not None:
            power += " / "+fmt(g["cap"],0)
        power += " W"
    return temp,power


GPU_H = 124
GPU_PAD = 14


def gpu_fill(g):
    # Some workloads hold VRAM between kernels. A missing reading alone is
    # never treated as evidence that a card is occupied or idle.
    if (g["util"] or 0)>0:
        return BUSY_FILL
    if g["jobs"] or (g["used"] or 0)>=512:
        return HELD_FILL
    return BASE


def vram_text(g, room, size):
    if g["used"] is None and not g["total"]:
        return ""
    used,total = gib(g["used"]),gib(g["total"])
    short = total[:-2] if total.endswith(".0") else total
    candidates = [f"{used} / {total}G", f"{used}/{total}G", f"{used}/{short}G"]
    for text in candidates:
        if sum(advance(ch) for ch in text)*size*1.04 <= room:
            return text
    return f"{used}/{fmt(g['total']/1024,0)}G" if g["total"] else used+"G"


def gpu_card(c,g,x,y,w):
    d,i = c.p.data,g["id"]
    who,mem = owner(d,g,c.t)
    idle = i in d["idle"]
    l,r=x+GPU_PAD,x+w-GPU_PAD
    c.card(x,y,w,GPU_H,fill=gpu_fill(g))
    c.label(l,y+22,f"GPU {i}",TEXT,11.5,True)
    c.right(r,y+22,model(g),LABEL,10.5,limit=r-l-(49 if i>=10 else 42))
    c.label(l,y+46,c.t("利用率","Utilization"),LABEL,10.5)
    c.right(r,y+46,pct(g["util"]),TEXT,15,700)
    c.trend("gpu"+str(i),l,y+59,r-l)
    c.bar(l,y+59,r-l,g["util"],color=GPU_INK)
    c.label(l,y+82,c.t("显存","VRAM"),LABEL,10.5)
    v = ratio(g["used"],g["total"])
    offset = (46 if v is not None and round(v)>=100 else 39)+3*c.delta
    room = r-l-offset-c.t(30,39)-3*c.delta
    size = 12.5 if room>=78 else 12
    memory = vram_text(g,room,size+c.delta)
    if room<74:
        # Tight columns: keep both values and the percentage readable.
        offset -= 4
        room += 4
        memory = memory.replace(".0/", "/").replace(".0G", "G")
        width = sum(advance(ch) for ch in memory)*1.04
        if width:
            size = min(size, max(10.5, room/width-c.delta))
    c.right(r-offset,y+82,memory,TEXT,size,700)
    c.right(r,y+82,pct(v),TEXT,14,700)
    c.bar(l,y+89,r-l,v,color=VRAM_INK)
    # Place live readings in the footer, opposite the main user.
    temp,power=thermal(g)
    right = (temp+" · "+power.replace(" W","W")) if w<190 else temp+"  ·  "+power
    readout = sum(advance(ch) for ch in right)*(10+c.delta)
    c.right(r,y+110,right,SECONDARY,10)
    if idle:
        c.rect(l,y+104,5,5,GREEN,2.5)
    span = r-l-readout-(6 if w<190 else 12)-(10 if idle else 0)
    suffix = (" +"+mem.split("+")[-1]) if "+" in mem else ""
    full = who+("  "+mem if mem else "")
    if sum(advance(ch) for ch in full)*(10.5+c.delta) > span:
        full = who+suffix
    c.label(l+(10 if idle else 0),y+110,full,LABEL,10.5,limit=span)
    c.hit(x,y,w,GPU_H,key="cardgpu"+str(i))


def gpu_rows(c,y,cards):
    d,w=c.p.data,c.w
    wide = w>=(440 if c.p.font_delta<=0 else 478)
    if wide:
        c.rect(0,y,w,23,BASE,2)
        c.label(7,y+16,c.t("编号","ID"),LABEL,10.5)
        c.label(42,y+16,c.t("型号","Model"),LABEL,10.5)
        for x,label in [(w-253,c.t("利用率","Util.")),(w-164,c.t("显存","VRAM")),(w-119,c.t("温度","Temp")),(w-69,c.t("功耗","Power")),(w-6,c.t("用户","User"))]:
            c.right(x,y+16,label,LABEL,10.5)
        y+=23
    for g in cards:
        who,_=owner(d,g,c.t)
        idle = g["id"] in d["idle"]
        temp,power=thermal(g)
        mem = vram_text(g,82 if wide else 92,11.5+c.delta) or "—"
        r=w-6
        h=30 if wide else 47
        c.rect(0,y,w,h-1,gpu_fill(g),2)
        c.label(7,y+17,"#"+str(g["id"]),GREEN if idle else TEXT,11,True)
        if wide:
            c.label(42,y+17,model(g),TEXT,10.5,limit=w-344)
            c.right(w-253,y+17,pct(g["util"]),TEXT,12.5,700)
            c.bar(w-290,y+22,37,g["util"],2,GPU_INK)
            c.right(w-164,y+17,mem,TEXT,11.5,700)
            c.bar(w-242,y+22,78,ratio(g["used"],g["total"]),2,VRAM_INK)
            c.right(w-119,y+17,temp,SECONDARY,10)
            c.right(w-69,y+17,power,SECONDARY,10)
            c.right(r,y+17,who,GREEN if idle else LABEL,10.5,limit=58)
        else:
            c.label(37,y+17,model(g),TEXT,10.5,limit=w-134)
            c.right(r,y+17,temp+" · "+power,SECONDARY,10)
            c.label(7,y+36,pct(g["util"]),TEXT,12.5,700)
            c.bar(7,y+41,36,g["util"],2,GPU_INK)
            c.label(53,y+36,c.t("显存 ","VRAM ")+mem,TEXT,11.5,700,limit=126)
            c.right(r,y+36,who,GREEN if idle else LABEL,10.5,limit=w-192)
        c.rect(0,y+h-1,w,1,RULE)
        c.hit(0,y,w,h,key="cardgpu"+str(g["id"]))
        y+=h
    return y


def graphics(c, y):
    p,w = c.p,c.w
    d = p.data
    cards = sorted(d["cards"], key=lambda g:g["id"])
    if not cards:
        msg = {"missing":p.t("未找到 nvidia-smi","nvidia-smi not found"),
               "empty":p.t("未发现可见的 NVIDIA 显卡","No visible NVIDIA GPUs")}.get(
            d["gpu"],p.t("GPU 查询失败，请检查驱动和设备权限","Check GPU driver and permissions"))
        c.label(8,y+16,"GPU",TEXT,11.5,True)
        c.label(48,y+16,msg,FAINT,10.5,limit=w-54)
        return y+25
    head = p.t("查看进程","Processes") if d["gpu"]=="ok" else p.t("进程信息不可用","Jobs unavailable")
    count = len(cards)
    summary = p.t(f'{len(d["idle"])} 空闲 / {count} 张',f'{len(d["idle"])} idle / {count}') if d["gpu"]=="ok" else p.t(f"共 {count} 张",f"{count} GPUs")
    c.label(7, y+17, "GPU", TEXT, 11.5, True)
    if w<260 and d["gpu"]=="ok":
        head=p.t("进程","Jobs")
    c.label(41, y+17, head+"  ›", LABEL, 10.5, limit=w-186)
    # For a narrow panel the list is the default, but the grid button still
    # allows the user to choose a single detailed column.
    capacity = grid_capacity(c)
    # Only bring the third GPU column forward. Keep all other breakpoints.
    three_min = 168 + round(12*p.font_delta)
    if count>=3 and capacity==2 and w>=3*three_min+2*GAP:
        capacity=3
    wide = capacity>1
    grid = (wide or count==1) if p.layout=="auto" else p.layout=="grid"
    c.right(w-55, y+17, summary, LABEL, 10.5, True)
    c.hit(0,y,w-49,26,key="allgpu")
    for j,key in enumerate(("grid","list")):
        x = w-46+23*j
        col = TEXT if grid==(not j) else FAINT
        if grid==(not j):
            c.rect(x, y+2, 21, 20, LINE, 3)
        if j:
            for k in [8,12,16]:
                c.rect(x+5,y+k,12,1.2,col)
        else:
            for k in (5,12):
                for v in (7,13):
                    c.rect(x+k,y+v,5,4,col,.5)
        c.hit(x,y,22,25,key=key)
    y+=28
    if not grid:
        return gpu_rows(c,y,cards)
    cols = min(count,capacity)
    for k,g in enumerate(cards):
        x,cell=grid_cell(w,cols,k%cols)
        gpu_card(c,g,x,y+(k//cols)*(GPU_H+GAP),cell)
    return y+ceil(count/cols)*(GPU_H+GAP)-GAP


def search_parts(text):
    query = text.strip().casefold()
    device = re.match(r"^(?:gpu\s*|#)([0-9]+)(?:\s+|$)", query)
    if device:
        return int(device[1]), query[device.end():].strip()
    return None,query


def processes(p):
    rows = []
    device,query = search_parts(p.filter)
    if device is None:
        device = p.target
    for proc in p.data["apps"]:
        jobs = proc["gpus"]
        if device is not None:
            jobs = [j for j in jobs if j[0]==device]
        if (p.sort=="gpu" or device is not None) and not jobs:
            continue
        if query and query not in ("%d %s %s %s" % (proc["pid"],proc["user"],proc["name"],proc.get("command",""))).casefold():
            continue
        if p.sort=="gpu":
            key = sum(n or 0 for _,n in jobs)
        else:
            key = proc[p.sort]
        rows.append((-(key if key is not None else -1), proc["pid"], proc, jobs))
    rows.sort(key=lambda r:r[:2])
    return rows


def sort_buttons(p, w):
    c = Canvas(p)
    c.w = w
    for j,(key,title) in enumerate([("cpu","CPU"),("ram","RAM"),("gpu","GPU")]):
        active = key==p.sort
        x = j*41
        if active:
            c.rect(x,4,38,20,LINE,3)
        c.mid(x+19,18,title,TEXT if active else LABEL,10.5,active)
        c.hit(x,0,40,28,key="sort"+key)
    if p.target is not None:
        c.right(w-3,18,f"GPU {p.target}  ×",TEXT,10.5,True)
        c.hit(124,0,w-124,28,key="clear")
    elif w>=184 and p.data["full"]:
        c.right(w-3,18,str(len(p.data["apps"]))+p.t(" 进程"," tasks"),FAINT,10.5,limit=w-129)
    return c.node(28,p.t("进程排序","Process sort"),"sorting")


def search_row(p,w):
    field=dict(type="input",id="query",value=p.filter,placeholder=p.t("进程、命令、用户、PID 或 GPU0","Name, cmd, user, PID or GPU0"))
    if w>=398:
        return dict(type="box",direction="row",gap=6,
                    children=[sort_buttons(p,w-208), field])
    return dict(type="box",gap=2,children=[sort_buttons(p,w),field])


def program(proc):
    """Name a launched script/module in the table. Keep argv and comm intact."""
    fallback = proc["name"]
    line = proc.get("command","")
    if not line:
        return fallback
    parser = shlex.shlex(line[:8192],posix=True)
    parser.whitespace_split=True
    parser.commenters=""
    try:
        exe=next(parser).rsplit("/",1)[-1]
        if not exe or " " in exe or exe.startswith("-"):
            return fallback
        python = bool(re.fullmatch(r"(?:pythonw?|pypy)(?:\d+(?:\.\d+)*)?",exe))
        launcher = exe in ("torchrun","accelerate","deepspeed","mpirun")
        if not (python or launcher or exe in ("node","bash","sh","zsh","ruby","Rscript","perl")):
            return exe
        for arg in parser:
            if python and arg=="-m":
                module=next(parser,"")
                if module in ("torch.distributed.launch","torch.distributed.run","accelerate.commands.launch"):
                    launcher=True
                    continue
                return module or exe
            if arg in ("-c","-lc","-e","--eval"):
                return exe+" "+arg
            if arg in ("-W","-X","--require","-r","--import"):
                next(parser,None)
                continue
            if arg.startswith("-") or not arg:
                continue
            if launcher and not arg.endswith((".py",".pyw",".sh")):
                continue
            return arg.rsplit("/",1)[-1] or exe
        return exe
    except (ValueError,StopIteration):
        return fallback


def wrap_label(name, room, size):
    """Break at the edge of the column without discarding a filename suffix."""
    lines=[]
    line=""
    width=0
    for ch in safe(name):
        n=advance(ch)*size
        if line and width+n>room:
            lines.append(line)
            line=""
            width=0
        line+=ch
        width+=n
    lines.append(line)
    if len(lines)<=3:
        return lines
    return lines[:2]+[tail_label(name,room,size)]


def tail_label(name,room,size):
    """Fit the end of a path or filename, reserving space for the ellipsis."""
    if fit(name,room,size)==name:
        return name
    tail = ""
    width = size
    for ch in reversed(safe(name)):
        width += advance(ch)*size
        if width>room:
            break
        tail = ch+tail
    return "…"+tail


def proc_columns(p,w):
    # Prefer a single scan line. At narrow widths the sort key stays visible.
    if w < 345:
        used = ["pid","name","user",p.sort]
        if w >= 292:
            used.insert(3,"cpu" if p.sort!="cpu" else "ram")
    else:
        used = ["pid","name","user","cpu","ram","gpu"]
    widths = dict(pid=53, cpu=51, ram=47, gpu=72)
    if w >= 394:
        widths.update(pid=58,cpu=54,ram=52,gpu=81)
    if w >= 485:
        widths.update(pid=66,cpu=60,ram=60,gpu=95)
    margin = 8 if w>=394 else 4
    rest = w-2*margin-sum(widths.get(k,0) for k in used)
    widths["name"] = max(rest//2, min(rest-68, round(rest*0.58)))
    widths["user"] = rest-widths["name"]
    start = margin
    for key in used:
        yield key, start, widths[key]
        start += widths[key]


def proc_table(p):
    c = Canvas(p)
    w = c.w
    if not p.data["full"] and p.target is None and p.sort!="gpu":
        msg = p.t("已暂停，请继续采集以加载进程","Resume to load processes") if p.paused else p.t("正在读取可见进程…","Loading processes…")
        c.label(5,22,msg,LABEL,10.5)
        return c.node(32,msg,"procs")
    rows = processes(p)
    count = len(rows)
    pages = max(1, ceil(count/PAGE))
    p.index = max(0,min(p.index,pages-1))
    columns = list(proc_columns(p,w))
    headings = dict(pid="PID",name=p.t("程序","Name"),user=p.t("用户","User"),cpu="CPU",ram="RAM",gpu="GPU")
    metrics = ("cpu","ram","gpu")
    c.rect(0,3,w,25,BASE,2)
    for key,x,span in columns:
        numeric = key in metrics
        active = key==p.sort
        label = headings[key]
        if active:
            label += " ↓"
        put = c.right if numeric else c.label
        put(x+span-4 if numeric else x+3,20,label,BLUE if active else LABEL,10.5,True)
        if numeric:
            c.hit(x,3,span,25,key="sort"+key)
    y = 28
    for _,pid,proc,jobs in rows[p.index*PAGE:(p.index+1)*PAGE]:
        span_name = next(width for key,_,width in columns if key=="name")
        label = program(proc) or p.t("不可见","N/A")
        program_lines = wrap_label(label,span_name-9,11+c.delta)
        height=25+15*(len(program_lines)-1)
        if p.focus == (pid,proc.get("birth")):
            c.rect(0,y,w,height-1,SELECTED,2)
            c.rect(0,y,2,height-1,BLUE)
        jobs = sorted(jobs,key=lambda a:-(a[1] or 0))
        gpu = "—"
        if len(jobs)==1:
            gpu = "#%d %s" % (jobs[0][0], gib(jobs[0][1])+"G" if jobs[0][1] is not None else "—")
        elif jobs:
            mem = gib(sum(v for _,v in jobs))+"G" if all(v is not None for _,v in jobs) else "—"
            gpu = p.t(f"{len(jobs)} 卡 {mem}",f"{len(jobs)}× {mem}")
        cpu = proc["cpu"]
        values = dict(pid=str(pid),name=proc["name"],user=proc["user"],
                      cpu=fmt(cpu,0 if cpu is not None and cpu>=1000 else 1)+"%" if cpu is not None else "—",
                      ram=capacity(proc["ram"]),gpu=gpu)
        for key,x,span in columns:
            numeric = key in metrics
            put = c.right if numeric else c.label
            color = FAINT if key=="pid" or values[key]=="—" else LABEL if key=="user" else TEXT
            if key=="name":
                for line_no,line in enumerate(program_lines):
                    c.label(x+3,y+16+15*line_no,line,TEXT,11)
            else:
                put(x+span-4 if numeric else x+3,y+16,values[key],color,10.5,limit=span-5)
        c.rect(0,y+height-1,w,1,RULE)
        c.hit(0,y,w,height,key=row_key(proc))
        y += height
    if not count:
        msg = (p.t("驱动未返回进程信息","GPU process list unavailable") if p.sort=="gpu" and p.data["gpu"]=="limited"
               else p.t("未找到匹配的可见进程","No matching processes"))
        c.mid(w/2,y+26,msg,LABEL,11)
        y += 41
    more = p.t(" · 采样不完整"," · Partial") if p.data.get("truncated") or p.data.get("commandsLimited") else ""
    summary = str(count)+p.t(" 个结果"," result" if count==1 else " results")+more
    c.label(6,y+19,summary,FAINT,10.5,limit=w-107 if pages>1 else w-12)
    if pages>1:
        c.mid(w-50,y+19,f"{p.index+1} / {pages}",LABEL,10.5)
        for k,enable,delta in [("prev",p.index>0,-1),("next",p.index<pages-1,1)]:
            x = w-50+delta*37
            c.path(f"M{x-delta*2} {y+11} l{delta*4} 4 {-delta*4} 4", TEXT if enable else TRACK)
            if enable:
                c.hit(x-12,y+1,24,27,key=k)
    if w>=333 and not more:
        c.label(95,y+19,p.t("CPU 按单核计","CPU per core"),FAINT,10.5)
    return c.node(y+29,summary,"procs")


def row_key(proc):
    return "pid-%d-%s" % (proc["pid"],proc.get("birth"))


def command_nodes(p):
    """Pin a process by PID and start time, independently of its ranking."""
    c=Canvas(p)
    pid,_=p.focus
    r=p.selected
    tag=f"PID {pid}"
    c.rect(0,2,c.w,28,SELECTED,3)
    c.label(10,20,tag,TEXT,11,True)
    if r:
        prog=program(r) or p.t("不可见","N/A")
        names=[prog]+([r["name"]] if r["name"] and prog!=r["name"] else [])
        subtitle = "  ·  ".join(names+[r["user"]])
        if not fit(subtitle,c.w-126,10.5+c.delta).startswith(prog):
            subtitle = tail_label(prog,c.w-126,10.5+c.delta)
    else:
        subtitle = p.t("已退出或不可见 · 上次采样","Exited or unavailable · Last sample")
    c.label(94,20,subtitle,LABEL,10.5,limit=c.w-126)
    c.path(f"M{c.w-17} 13 l7 7 M{c.w-17} 20 l7 -7",TEXT)
    c.hit(0,2,c.w,28,key="dismiss")
    y=34
    if r:
        stats = "CPU  "+pct(r["cpu"])+"     RAM  "+capacity(r["ram"])
        c.label(10,y+13,stats,LABEL,10.5,limit=c.w-20)
        y+=20
        devices={g["id"]:g for g in p.data["cards"]}
        for i,mem in r["gpus"]:
            c.label(10,y+13,f"GPU {i}",LABEL,10.5)
            g=devices.get(i,{})
            if g and c.w>=326:
                temp,power=thermal(g,True)
                c.label(67,y+13,temp+"  ·  "+power,SECONDARY,10,limit=c.w-193)
            c.right(c.w-10,y+13,gib(mem)+" / "+gib(g.get("total"))+" GiB",TEXT,11.5,700)
            y+=20
    c.label(10,y+14,p.t("启动命令","Command"),TEXT,10.5,True)
    if p.saved_cmd:
        hint={"cut":p.t("命令过长，已截断","Truncated at 128 KiB"),
              "more":p.t("仅显示前 8 KiB","First 8 KiB only")}.get(p.saved_cut,p.t("选中文字可复制","Select text to copy"))
        c.right(c.w-10,y+14,hint,LABEL,10)
    cmd=p.saved_cmd or (p.t("正在读取…","Loading…") if not p.data["full"] and not p.paused else p.t("未获取到命令或无读取权限","Command unavailable or access denied"))
    # Read-only Winc code nodes allow 2,000 characters each.
    nodes=[c.node(y+23,tag,"processDetail")]
    for offset in range(0,len(cmd),1900):
        ident="commandText" + (str(offset) if offset else "")
        nodes.append(dict(type="code",id=ident,text=cmd[offset:offset+1900],
                          language="text",editable=False))
    return nodes


def render(p):
    c = Canvas(p)
    if not p.remote or not p.connected:
        title = p.t("等待 SSH 工作区","Waiting for SSH") if not p.remote else p.t("SSH 连接中断","SSH disconnected")
        body = p.t("请通过 Winc 打开远程 Linux 目录","Open a Linux folder via SSH in Winc") if not p.remote else p.t("重新连接后会自动恢复采集","Monitoring resumes on reconnect")
        language_button(c,c.w)
        c.label(7,20,title,TEXT,11.5,True)
        c.label(7,42,body,LABEL,10.5)
        return [c.node(52,title,"waiting")]
    children = [toolbar(p)]
    if p.error or not p.data:
        children.append(notice(p))
    if p.data and p.mode=="process":
        children.append(search_row(p,c.w))
        if p.focus:
            children.extend(command_nodes(p))
        children.append(proc_table(p))
    elif p.data:
        c.rect(0,0,c.w,1,LINE)
        y = host_metrics(c,7)
        y = storage(c,y)
        d = p.data
        alt = "CPU "+pct(d["busy"])+p.t("  内存 ","  RAM ")+pct(d["mem"])
        children.append(c.node(y-6,alt,"hostMetrics"))
        g = Canvas(p)
        bottom = graphics(g,2)
        children.append(g.node(bottom+3,p.t(f'显卡 {len(d["cards"])} 张',f'GPUs: {len(d["cards"])}'),"graphics"))
    return [dict(type="box",gap=1,children=children)]
