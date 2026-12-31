"""Winc 0.4.x — SSH Metrics. Local UI and Winc JSON-RPC transport only."""
import json
import math
from pathlib import Path
import sys
import time
import threading
from collections import deque

PROBE = Path(__file__).with_name("probe.py").read_text(encoding="utf-8-sig")
INTERVALS = (1, 2, 5, 10, 30)
# Winc starts the local UI with -I -S. Only import from this plugin directory.
sys.path.insert(0, str(Path(__file__).resolve().parent))
import dashboard


def read_message():
    n = None
    while True:
        line = sys.stdin.buffer.readline(8192)
        if not line:
            return None
        if not line.strip():
            break
        key, _, value = line.partition(b":")
        if key.lower() == b"content-length":
            n = int(value)
    if n is None or not 0 < n <= 32 * 1024 * 1024:
        return None
    body = sys.stdin.buffer.read(n)
    return json.loads(body) if len(body) == n else None


def send(method, params, req=None):
    msg = dict(jsonrpc="2.0", method="winc/" + method, params=params)
    if req is not None:
        msg["id"] = req
    data = json.dumps(msg, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode("utf8")
    sys.stdout.buffer.write(b"Content-Length: %d\r\n\r\n" % len(data) + data)
    sys.stdout.buffer.flush()


def clean(s, n=40):
    s = "".join(ch if ch.isprintable() else " " for ch in str(s)).strip()
    return s if len(s) <= n else s[:n-1] + "…"


def pct(v):
    return "—" if v is None else "%.0f%%" % v


def ratio(v, total):
    return v * 100 / total if total and v is not None else None


def delta_rate(a, b, dt):
    if not a or not b or dt <= 0:
        return None
    if any(x < y for x,y in zip(a,b)):
        return None
    return [(x-y)/dt for x,y in zip(a,b)]


def enrich(d, old):
    dt = d["t"] - old["t"] if old else 0
    prev = old if dt > 0 else {}
    cpu = delta_rate(d["cpu"],prev.get("cpu"),dt)
    d["busy"] = max(0,min(100,100*(1-cpu[1]/cpu[0]))) if cpu and cpu[0] else None
    total, free = d["ram"]
    d["mem"] = ratio(total-free,total)
    for k in ("net","io"):
        d[k+"rate"] = delta_rate(d.get(k),prev.get(k),dt)
    d["idle"] = []
    d["apps"] = []
    jobs = {}
    for g in d["cards"]:
        if d["gpu"]=="ok" and g["util"]==0 and g["used"] is not None and g["used"]<512 and not g["jobs"]:
            d["idle"].append(g["id"])
        for pid,used in g["jobs"]:
            jobs.setdefault(str(pid),[]).append([g["id"],used])
    processes = d["processes"]
    for pid in set(jobs).union(processes):
        name,user,ticks,birth,rss = processes.get(pid,["","—",0,None,None])
        before = prev.get("processes",{}).get(pid)
        busy = None
        if before and birth is not None and before[3]==birth and ticks>=before[2]:
            busy = (ticks-before[2])*100 / (d["hz"]*dt)
        d["apps"].append(dict(pid=int(pid),name=dashboard.safe(name),user=clean(user,28),cpu=busy,
                              ram=rss,gpus=jobs.get(pid,[]),birth=birth,
                              cut=d.get("commandCuts",{}).get(pid,""),
                              command=d.get("commands",{}).get(pid,"")))
    values=[g["util"] for g in d["cards"] if g["util"] is not None]
    d["mean"]=sum(values)/len(values) if values else None
    return d


class Panel:
    intervals = INTERVALS

    def __init__(self):
        self.page = None
        self.width = 300
        self.font_delta = 0
        self.language = "中文"
        self.default_language = None
        self.layout = 'auto'
        self.remote = None
        self.connected = False
        self.interval = 2
        self.summary = True
        self.seq = 0
        self.pending = None
        self.paused = False
        self.status = None
        self.reset()

    def reset(self):
        self.last_view = None
        self.focus = None
        self.saved_cmd = ""
        self.saved_cut = ""
        self.selected = None
        self.pending = None
        self.data = None
        self.history = {}
        self.error = ""
        self.stamp = ""
        self.next_at = 0
        self.mode = "overview"
        self.filter = ""
        self.target = None
        self.sort = "cpu"
        self.index = 0
        self.failures = 0

    def t(self, zh, en):
        return en if self.language == "English" else zh

    def set_language(self, lang):
        # The search input is intentionally stable on samples. Language is
        # an explicit UI action and needs a fresh localized placeholder.
        self.language = lang
        self.last_view = None

    def configure(self, params):
        cfg = params.get("settings") or {}
        lang = "English" if cfg.get("language") == "English" else "中文"
        if lang != self.default_language:
            self.default_language = lang
            self.set_language(lang)
        self.font_delta = {"更小": -0.75, "标准": 1}.get(cfg.get("fontSize"), 0)
        self.summary = cfg.get("summary",True) is not False
        self.interval = next((i for i in INTERVALS if str(i)==str(cfg.get("interval"))),2)
        self.next_at = 0

    def host(self):
        return clean(self.remote["host"],64) if self.remote else ""

    def active(self):
        return self.page and self.connected and self.remote and not self.paused

    def cancel(self):
        if self.pending:
            send_cancel(self.pending[0])
        self.pending = None

    def switch(self, workspace):
        remote = (workspace or {}).get("remote")
        if not isinstance(remote,dict) or not remote.get("host") or not remote.get("path","").startswith("/"):
            remote = None
        self.cancel()
        self.reset()
        self.remote = remote
        self.connected = bool(remote)
        self.render()

    def request(self, now):
        self.seq += 1
        script = PROBE.replace("FULL = False","FULL = True",1) if self.mode=="process" else PROBE
        if self.mode=="process" and self.focus:
            script = script.replace("FOCUS = None","FOCUS = %d" % self.focus[0],1)
        self.pending = (self.seq,now,self.mode)
        self.next_at = now + self.interval
        send("run",dict(argv=["python3","-I","-B","-S","-"], stdin=script,
                        cwd={"remote":self.remote},timeout=12),self.seq)

    def fail(self, message, english=None):
        self.error = (clean(message,155),clean(english or message,155))
        self.failures += 1
        self.next_at = time.monotonic()+max(self.interval,min(30,2**min(5,self.failures)))
        self.render()

    def receive(self, msg):
        if not self.pending or msg["id"]!=self.pending[0]:
            return
        _, start, view = self.pending
        self.pending = None
        if not self.active():
            return
        if msg.get("error"):
            reason = msg["error"].get("message")
            if reason:
                return self.fail(reason)
            return self.fail("远程命令失败","Remote command failed")
        r = msg.get("result") or {}
        if r.get("timedOut"):
            return self.fail("采集超时，请检查 SSH 连接和 NVIDIA 驱动。","Timed out. Check SSH and the NVIDIA driver.")
        if r.get("code")!=0 or r.get("stdoutTruncated"):
            if r.get("stderr"):
                return self.fail(r["stderr"])
            return self.fail("请检查远程 python3 和插件进程权限。","Check remote python3 and plugin permissions.")
        try:
            d = json.loads(r.get("stdout",""))
            if d.get("problem"):
                return self.fail("仅支持 Linux 主机，请确认账号可以读取 /proc。","Linux with a readable /proc is required.")
            enrich(d,self.data)
            for key,v in [("cpu",d["busy"]),("ram",d["mem"])]+[("gpu"+str(g["id"]),g["util"]) for g in d["cards"]]:
                if v is not None and math.isfinite(v):
                    self.history.setdefault(key,deque(maxlen=41)).append(v)
        except (ValueError,KeyError,IndexError,TypeError,ArithmeticError,AttributeError):
            return self.fail("采集结果格式异常，请确认远端 Python 环境。","Invalid response. Check remote Python.")
        if self.mode!="process":
            d.pop("commands",None)
            for row in d["apps"]:
                row["command"]=""
        self.data = d
        self.pin()
        self.error = ""
        self.failures = 0
        self.stamp = time.strftime("%H:%M:%S")
        now=time.monotonic()
        if self.mode!=view:
            self.next_at = now
        else:
            self.next_at=max(now+0.25,start+(1 if d["busy"] is None else self.interval))
        self.render()

    def tick(self):
        now = time.monotonic()
        if self.pending and now-self.pending[1]>16:
            self.cancel()
            self.fail("主机未响应，稍后自动重试。","Host not responding. Retrying soon.")
        if self.active() and not self.pending and now>=self.next_at:
            self.request(now)

    def banner(self):
        d=self.data
        title=None
        tip=""
        if self.summary and self.page and self.remote:
            tip=self.host()
            if not self.connected:
                title=self.t("SSH 断开","SSH offline")
            elif self.paused:
                title=self.t("监控已暂停","Monitor paused")
            elif self.error:
                title=self.t("采集异常","Sampling failed")
                tip+=self.t("  请在监控页查看错误","  See the monitor for details")
            elif d:
                title="CPU "+pct(d["busy"])+"  RAM "+pct(d["mem"])
                if d["cards"]:
                    title+="  GPU "+pct(d["mean"])
                    tip+=self.t("  ·  GPU 平均利用率，%d 张卡","  ·  Mean GPU utilization (%d devices)")%len(d["cards"])
            else:
                title=self.t("正在采样…","Sampling…")
            tip+=self.t("\n点击暂停或继续","\nClick to pause or resume")
        if title is None:
            tip=""
        if (title,tip)!=self.status:
            send("setStatus",dict(id="stats",text=title,tooltip=tip,align="left"))
            self.status=(title,tip)


    def pin(self):
        """Keep the command selectable while metrics and process order change."""
        self.selected = None
        if self.focus and self.data:
            self.selected = next((r for r in self.data["apps"]
                                  if (r["pid"],r["birth"])==self.focus),None)
            if self.selected and self.selected["command"]:
                self.saved_cmd = self.selected["command"]
                self.saved_cut = self.selected.get("cut","")

    def clear_focus(self):
        self.focus = self.selected = None
        self.saved_cmd = ""
        self.saved_cut = ""

    def render(self):
        self.banner()
        if not self.page:
            return
        nodes = dashboard.render(self)
        # Stable controls and the selectable command survive individual samples.
        # Replace the page only for structural changes, e.g. switching tabs.
        patches = []
        def diff(prev, new):
            if prev == new:
                return True
            if len(prev)!=len(new):
                return False
            for old, node in zip(prev,new):
                if old==node:
                    continue
                if old.get("id")!=node.get("id") or old["type"]!=node["type"]:
                    return False
                if node["type"]=="box":
                    if any(old.get(k)!=node.get(k) for k in ("direction","gap","style")):
                        return False
                    if not diff(old["children"],node["children"]):
                        return False
                elif not node.get("id"):
                    return False
                elif node["type"]!="input" or node["id"]!="query":
                    patches.append(node)
            return True
        if self.last_view is not None and diff(self.last_view,nodes):
            for node in patches:
                send("update",dict(self.page,id=node["id"],node=node,width="wide"))
        else:
            send("render",dict(self.page,nodes=nodes,width="wide"))
        self.last_view = nodes

    def click(self,key):
        if key=="language":
            self.set_language(self.t("English","中文"))
            self.render()
            return
        if key in ("overview","process","allgpu"):
            self.last_view=None
        if key=="overview" and self.data:
            self.data.pop("commands",None)
            for row in self.data.get("apps",[]):
                row["command"]=""
        if key in ("overview","process","allgpu","sortgpu","sortcpu","sortram","clear","prev","next") or key.startswith(("cardgpu","gpu")):
            self.clear_focus()
        if key in ("pause","retry"):
            self.paused=not self.paused if key=="pause" else False
            self.cancel()
            # A pause or failed request is not a workspace change. Keep the
            # last successful snapshot and its counter baseline until replaced.
            self.next_at=0
        elif key=="dismiss":
            self.clear_focus()
        elif key.startswith("pid-") and self.data:
            candidate = next((r for r in self.data["apps"] if dashboard.row_key(r)==key),None)
            if not candidate:
                return
            ident = (candidate["pid"],candidate["birth"])
            was = self.focus
            self.clear_focus()
            if ident!=was:
                self.focus = ident
                self.pin()
                if not self.saved_cmd or self.saved_cut=="more":
                    self.next_at = 0
        elif key in ("grid","list"):
            self.layout = key
        elif key=="allgpu":
            self.mode="process"
            self.sort="gpu"
            self.target=None
            self.index=0
            self.filter=""
            self.next_at=0
        elif key in ("overview","process") or (key.startswith(("gpu","cardgpu")) and key.split("gpu")[-1].isdigit()):
            self.index=0
            self.filter=""
            self.target=None
            self.mode=key
            if "gpu" in key:
                self.mode="process"
                self.sort="gpu"
                self.target=int(key.split("gpu")[-1])
            if self.mode=="overview":
                self.sort="cpu"
            self.next_at=0
        elif key in ("sortgpu","sortcpu","sortram","clear"):
            self.sort=key[4:] if key!="clear" else "gpu"
            self.target=None
            self.index=0
        elif key in ("next","prev"):
            self.index+=1 if key=="next" else -1
        self.render()

    def handle(self,msg):
        method=msg.get("method")
        p=msg.get("params") or {}
        if not method and "id" in msg:
            self.receive(msg)
        elif method=="winc/initialize":
            self.configure(p)
            self.switch(p.get("workspace"))
        elif method=="winc/settingsChanged":
            self.configure(p)
            self.render()
        elif method=="winc/workspaceChanged":
            self.switch(p)
        elif method=="winc/connectionChanged" and self.remote and p.get("host")==self.remote["host"]:
            self.cancel()
            self.reset()
            self.connected=p.get("state")=="connected"
            self.render()
        elif method in ("winc/pageOpened","winc/pageResized","winc/pageMoved"):
            self.last_view=None
            if method=="winc/pageOpened":
                self.page={"page":p["page"]}
                if p.get("tab") is not None:
                    self.page["tab"]=p["tab"]
            self.width=p.get("width") or self.width
            self.render()
        elif method=="winc/pageClosed":
            self.cancel()
            self.reset()
            self.page=None
            self.render()
        elif method=="winc/change" and p.get("id")=="interval":
            pick = p.get("value")
            if type(pick) is int and 0<=pick<len(INTERVALS):
                self.interval=INTERVALS[pick]
                self.next_at=time.monotonic()+self.interval
                self.render()
        elif method=="winc/click":
            self.click(p.get("id",""))
        elif method=="winc/statusClicked":
            self.click("pause")
        elif method in ("winc/input","winc/submit") and p.get("id")=="query":
            self.clear_focus()
            self.filter=p.get("value","")[:80]
            if dashboard.search_parts(self.filter)[0] is not None:
                self.target=None
            self.index=0
            self.render()


def send_cancel(request):
    body=json.dumps({"jsonrpc":"2.0","method":"$/cancelRequest","params":{"id":request}}).encode()
    sys.stdout.buffer.write(b"Content-Length: %d\r\n\r\n"%len(body)+body)
    sys.stdout.buffer.flush()


def run():
    panel=Panel()
    # The input thread owns host events. Synchronize writes and discard late RPCs.
    lock=threading.Lock()
    stopping=threading.Event()

    def timer():
        while not stopping.wait(.2):
            with lock:
                panel.tick()

    worker=threading.Thread(target=timer,daemon=True)
    worker.start()
    try:
        while True:
            msg=read_message()
            if not msg or msg.get("method")=="winc/exit":
                break
            with lock:
                panel.handle(msg)
    finally:
        stopping.set()
        worker.join(timeout=1)


if __name__=="__main__":
    run()
