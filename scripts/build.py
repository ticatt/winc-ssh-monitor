"""Create the portable Python ZIP or a native payload. Never publish."""
import hashlib
import json
import os
from pathlib import Path
import platform
import subprocess
import sys
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parents[1]
PLUGIN = ROOT / "plugins/ssh-monitor"
OUT = ROOT / "dist"
FILES = ("plugin.json", "README.md", "README.zh-CN.md", "LICENSE",
         "pulse.svg", "main.py", "probe.py", "dashboard.py")
TARGETS = tuple(f"{system}-{arch}" for system in ("linux","windows","macos")
                for arch in ("arm64","x64"))
REMOTE = dict(kind="process", command="python3", args=["-I","-B","-S","-"])


def manifest():
    return json.loads((PLUGIN / "plugin.json").read_bytes())


def portable():
    """Derive the script-only manifest even after a marketplace release."""
    doc = manifest()
    local = ["-I","-B","-S","-u","${plugin:dir}/main.py"]
    doc["main"] = {"command": {"windows": "python " + " ".join(local),
                               "default": "python3 " + " ".join(local)},
                   "files": ["probe.py","dashboard.py"]}
    doc["permissions"] = [dict(kind="process",command="python",args=local), REMOTE,
                          dict(kind="process",command="python3",args=local)]
    doc.pop("categories", None)
    return doc


def encode(doc):
    return (json.dumps(doc, ensure_ascii=False, indent=2)+"\n").encode()


def plugin_zip():
    OUT.mkdir(exist_ok=True)
    doc = portable()
    dst = OUT / ("Winc-SSH-Monitor-" + doc["version"] + ".zip")
    with zipfile.ZipFile(dst,"w",zipfile.ZIP_DEFLATED) as z:
        for f in FILES:
            data = encode(doc) if f=="plugin.json" else (PLUGIN/f).read_bytes()
            z.writestr(f,data)
    return dst


def host():
    system = {"darwin":"macos","linux":"linux","win32":"windows"}[sys.platform]
    arch = {"aarch64":"arm64","arm64":"arm64","amd64":"x64",
            "x86_64":"x64"}[platform.machine().lower()]
    return f"{system}-{arch}"


def program(target):
    return "ssh-monitor.exe" if target.startswith("windows-") else "ssh-monitor"


def test(script,*args):
    subprocess.run([sys.executable,"-B","-X","utf8",ROOT/"tests"/script,*args],
                   check=True,cwd=ROOT,timeout=120)


def native(target, package):
    if host()!=target or target not in TARGETS:
        raise ValueError(f"Expected {target}, running on {host()}")
    with tempfile.TemporaryDirectory() as scratch:
        base = Path(scratch)
        subprocess.run([sys.executable,"-m","PyInstaller","--clean","--noconfirm",
            "--log-level","WARN","--onefile","--console","--noupx",
            "--name","ssh-monitor","--specpath",base,"--distpath",base/"out",
            "--workpath",base/"build","--paths",PLUGIN,
            "--add-data",str(PLUGIN/"probe.py")+os.pathsep+".",PLUGIN/"main.py"],
            check=True,cwd=ROOT)
        exe = base/"out"/program(target)
        test("rpc.py", package, exe)
        payload = OUT/f"ssh-monitor-{target}.zip"
        with zipfile.ZipFile(payload,"w",zipfile.ZIP_DEFLATED) as z:
            info = zipfile.ZipInfo(exe.name)
            info.create_system = 3
            info.external_attr = 0o100755 << 16
            z.writestr(info,exe.read_bytes(),compress_type=zipfile.ZIP_DEFLATED)
            for name,path in notices().items():
                z.write(path,"licenses/"+name)
        print(payload, hashlib.sha256(payload.read_bytes()).hexdigest())


def notices():
    from importlib.metadata import distribution
    import sysconfig
    prefix = Path(sys.base_prefix)
    candidates = [prefix/"LICENSE.txt", prefix/"LICENSE",
                  Path(sysconfig.get_path("stdlib"))/"LICENSE.txt", ROOT/"build/CPython.txt"]
    python = next((p for p in candidates if p.is_file()),None)
    if not python:
        raise FileNotFoundError("Provide the matching CPython LICENSE as build/CPython.txt")
    dist = distribution("pyinstaller")
    license_file = next(p for p in dist.files if p.name=="COPYING.txt" or
                        (".dist-info" in str(p) and p.name.startswith("LICENSE")))
    return {"CPython.txt":python, "PyInstaller.txt":dist.locate_file(license_file)}


if __name__=="__main__":
    pkg = plugin_zip()
    print("Portable ZIP:",pkg,flush=True)
    test("regression.py",pkg)
    test("rpc.py",pkg)
    if len(sys.argv)>1:
        native(sys.argv[1],pkg)
