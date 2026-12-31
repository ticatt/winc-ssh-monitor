"""Read-only, one-shot Linux probe. Sent to python3 on stdin by Winc."""
import csv
import json
import math
import os
import pwd
import re
import shlex
import subprocess
import sys
import time

FULL = False
FOCUS = None
USERS = {}


def read(path):
    with open(path, "r", errors="replace") as f:
        return f.read()


def number(s):
    try:
        x = float(s.strip())
        return x if math.isfinite(x) and x >= 0 else None
    except (ValueError, TypeError):
        return None


def cpu():
    fields = read("/proc/stat").splitlines()[0].split()[1:9]
    ticks = list(map(int, fields))
    return [sum(ticks), ticks[3] + (ticks[4] if len(ticks) > 4 else 0)]


def ram():
    d = {}
    for line in read("/proc/meminfo").splitlines():
        k, _, v = line.partition(":")
        if v.strip():
            d[k] = int(v.split()[0])
    total = d["MemTotal"]
    avail = d.get("MemAvailable", d["MemFree"] + d.get("Buffers", 0) + d.get("Cached", 0))
    return [total*1024, min(total, avail)*1024]


def mounts():
    # mountinfo already describes the remote process's mount namespace.
    # The root filesystem may itself be an overlay in a container.
    try:
        rows = read("/proc/self/mountinfo").splitlines()
    except OSError:
        return [("/", "/")]
    virtual = {"proc","sysfs","devtmpfs","devpts","tmpfs","ramfs","cgroup","cgroup2",
               "nsfs","autofs","overlay","squashfs","debugfs","tracefs","securityfs",
               "configfs","fusectl","fuse.portal","mqueue","hugetlbfs","rpc_pipefs",
               "binfmt_misc","bpf","pstore","efivarfs","fuse.lxcfs"}
    found = {"/": ("/", True)}
    for row in rows:
        left,_,right = row.partition(" - ")
        fields, fs = left.split(), right.split()
        if len(fields)<6 or not fs:
            continue
        path = re.sub(r"\\(040|011|012|134)",lambda m:chr(int(m[1],8)),fields[4])
        if path != "/" and (not path.startswith("/") or fs[0] in virtual):
            continue
        found[path] = (fields[2],fields[3]=="/")
    # Prefer / and original mounts to bind aliases of the same device.
    return [(found[p][0],p) for p in sorted(found,key=lambda p:(p!="/",not found[p][1],len(p),p))]


def volumes():
    out,seen = [],set()
    for device,mount in mounts():
        try:
            if device in seen or (mount!="/" and not os.path.isdir(mount)):
                continue
            v = os.statvfs(mount)
            if not v.f_blocks or not v.f_frsize:
                continue
            seen.add(device)
            out.append([mount, v.f_blocks*v.f_frsize, (v.f_blocks-v.f_bfree)*v.f_frsize,
                        v.f_bavail*v.f_frsize])
        except OSError:
            pass
    return sorted(out,key=lambda row: row[0])


def traffic():
    rx = tx = 0
    for line in read("/proc/net/dev").splitlines()[2:]:
        iface, _, counters = line.partition(":")
        vals = counters.split()
        if iface.strip() != "lo" and len(vals) >= 9:
            rx += int(vals[0])
            tx += int(vals[8])
    return [rx, tx]


def disk_io():
    # Physical devices only, excluding partitions and device-mapper aliases.
    rd = wr = 0
    for dev in os.listdir("/sys/block"):
        if not os.path.exists("/sys/block/" + dev + "/device"):
            continue
        try:
            v = read("/sys/block/" + dev + "/stat").split()
            rd += int(v[2])
            wr += int(v[6])
        except (OSError, ValueError, IndexError):
            pass
    return [rd*512, wr*512]


def proc(pid):
    try:
        root = "/proc/" + str(pid)
        raw = read(root + "/stat")
        f = raw[raw.rfind(")")+1:].split()
        name = raw[raw.find("(")+1:raw.rfind(")")]
        uid = os.stat(root).st_uid
        if uid not in USERS:
            try:
                USERS[uid] = pwd.getpwuid(uid).pw_name[:32]
            except (KeyError, OSError):
                USERS[uid] = str(uid)
        # ticks, start time (PID reuse guard), resident bytes
        return [name, USERS[uid], int(f[11])+int(f[12]), int(f[19]),
                max(0, int(f[21]))*os.sysconf("SC_PAGE_SIZE")]
    except (OSError, ValueError, IndexError):
        return None


# Only the process page reads argv. Keep all argument values. Quoting shows
# which spaces are inside a single argument, without invoking any shell.
def command_text(raw):
    parts = raw.split(b"\0")
    if parts and not parts[-1]:
        parts.pop()
    return " ".join(shlex.quote(arg.decode("utf8","replace")) for arg in parts)


def command(pid):
    try:
        with open("/proc/%d/cmdline" % pid,"rb") as f:
            # Keep ordinary polls small. A selected row gets a larger budget.
            limit = 131072 if pid == FOCUS else 8192
            raw = f.read(limit+1)
        text = command_text(raw[:limit])
        # Keep interface labels out of argv, including on language changes.
        return text, ("cut" if pid == FOCUS else "more") if len(raw)>limit else ""
    except (OSError, ValueError):
        return "", ""


def query(exe, kind, fields):
    out = subprocess.run([exe, "--query-" + kind + "=" + fields, "--format=csv,noheader,nounits"],
                         stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                         stderr=subprocess.DEVNULL, timeout=3, check=True,
                         env=dict(os.environ, LC_ALL="C"))
    return list(csv.reader(out.stdout.decode("utf8", "replace").splitlines(), skipinitialspace=True))


def gpu():
    # Do not resolve binaries from the project directory.
    exe = next((p for p in ("/usr/bin/nvidia-smi", "/usr/local/bin/nvidia-smi",
                            "/usr/local/nvidia/bin/nvidia-smi", "/usr/lib/wsl/lib/nvidia-smi",
                            "/opt/nvidia/bin/nvidia-smi") if os.access(p, os.X_OK)), None)
    if not exe:
        return [], "missing"
    cards = {}
    try:
        rows = query(exe, "gpu", "index,uuid,name,utilization.gpu,memory.used,memory.total,temperature.gpu,power.draw,power.limit")
        for row in rows:
            if len(row) != 9 or not row[0].isdigit():
                continue
            idx, uuid, name = row[:3]
            util, used, total, temp, watts, cap = map(number, row[3:])
            cards[uuid] = dict(id=int(idx), name=name[:64], util=util, used=used, total=total,
                               temp=temp, watts=watts, cap=cap, jobs=[])
    except (OSError, subprocess.SubprocessError, csv.Error):
        return [], "unavailable"
    if not cards:
        return [], "empty"
    state = "ok"
    try:
        jobs = query(exe, "compute-apps", "gpu_uuid,pid,used_gpu_memory")
        for row in jobs:
            if len(row) == 3 and row[1].isdigit() and row[0] in cards:
                cards[row[0]]["jobs"].append([int(row[1]), number(row[2])])
    except (OSError, subprocess.SubprocessError, csv.Error):
        state = "limited"
    return sorted(cards.values(), key=lambda x:x["id"]), state


def sample():
    if not sys.platform.startswith("linux"):
        return {"problem":"linux"}
    cards, state = gpu()
    out = dict(cards=cards, gpu=state, cpu=cpu(), ram=ram(), cores=os.cpu_count() or 1,
               load=list(os.getloadavg()), hz=os.sysconf("SC_CLK_TCK"), t=time.monotonic(),
               full=FULL, processes={}, truncated=False)
    for key, reader in (("volumes",volumes), ("net",traffic), ("io",disk_io)):
        try:
            out[key] = reader()
        except (ValueError, OSError, IndexError):
            out[key] = None
    ids = {job[0] for card in cards for job in card["jobs"]}
    if FULL:
        all_ids = [int(x) for x in os.listdir("/proc") if x.isdigit() and int(x)!=os.getpid()]
        out["truncated"] = len(all_ids)>8192
        ids.update(all_ids[:8192])
    commands = {}
    budget = 1350000
    for pid in sorted(ids, key=lambda n: (n != FOCUS,n)):
        info = proc(pid)
        if info:
            out["processes"][pid] = info
            if FULL:
                if budget < 64:
                    out["commandsLimited"] = True
                    continue
                line, cut = command(pid)
                cost = len(json.dumps(line, ensure_ascii=True))+18
                if line and cost <= budget:
                    commands[pid] = line
                    if cut:
                        out.setdefault("commandCuts", {})[pid] = cut
                    budget -= cost
                elif line:
                    out["commandsLimited"] = True
    if FULL:
        out["commands"] = commands
    return out


if __name__ == "__main__":
    try:
        print(json.dumps(sample(), ensure_ascii=True, separators=(",",":")))
    except (OSError, ValueError, IndexError, KeyError):
        print('{"problem":"proc"}')
