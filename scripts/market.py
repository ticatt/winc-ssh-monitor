"""Assemble reviewed assets, or create a registration from an already published commit."""
import hashlib
import json
import re
import struct
import subprocess
import sys
import zipfile
from pathlib import Path
from build import FILES, OUT, PLUGIN, REMOTE, TARGETS, encode, manifest, program

PATH = "plugins/ssh-monitor"


def binary_type(b):
    if b[:2]==b"MZ":
        off = int.from_bytes(b[60:64],"little")
        if b[off:off+4]==b"PE\0\0":
            return "windows-"+{0x8664:"x64",0xaa64:"arm64"}[struct.unpack_from("<H",b,off+4)[0]]
    if b[:6]==b"\x7fELF\x02\x01":
        return "linux-"+{62:"x64",183:"arm64"}[struct.unpack_from("<H",b,18)[0]]
    if b[:4]==b"\xcf\xfa\xed\xfe":
        return "macos-"+{0x1000007:"x64",0x100000c:"arm64"}[struct.unpack_from("<I",b,4)[0]]
    raise ValueError("Expected a native 64-bit program")


def inspect_zip(path,target):
    exe = program(target)
    with zipfile.ZipFile(path) as z:
        if sorted(z.namelist())!=sorted([exe,"licenses/CPython.txt","licenses/PyInstaller.txt"]):
            raise ValueError(f"Unexpected archive contents: {path}")
        if z.testzip() or not (z.getinfo(exe).external_attr>>16)&0o111:
            raise ValueError(f"Damaged or non-executable archive: {path}")
        if binary_type(z.read(exe))!=target:
            raise ValueError(f"Wrong architecture: {path}")
    return hashlib.sha256(path.read_bytes()).hexdigest()


def market(repo,folder):
    if not re.fullmatch(r"[A-Za-z0-9-]+/[\w.-]+",repo,re.ASCII):
        raise ValueError("Expected OWNER/REPOSITORY")
    doc = manifest()
    doc["categories"] = ["tools"]
    exe = "${plugin:dir}/.winc-bin/ssh-monitor"
    bins = {}
    for target in TARGETS:
        path = folder/f"ssh-monitor-{target}.zip"
        url = f"https://github.com/{repo}/releases/download/v{doc['version']}/{path.name}"
        bins[target] = dict(url=url,sha256=inspect_zip(path,target),size=path.stat().st_size)
    doc["main"] = {"command":{"windows":exe+".exe","default":exe},"binaries":bins}
    doc["permissions"] = [dict(kind="process",command=exe+".exe",args=[]),REMOTE,
                          dict(kind="process",command=exe,args=[])]
    return doc


def registration(repo,owner_id,repo_id,sha,version):
    if not re.fullmatch("[0-9a-f]{40}",sha) or min(owner_id,repo_id)<1:
        raise ValueError("Invalid repository identity or commit")
    return (f'repository = "{repo}"\nowner_id = {owner_id}\nrepository_id = {repo_id}\n'
            f'path = "{PATH}"\nversion = "{version}"\ncommit = "{sha}"\n')


def validate(registry,doc,toml,date):
    sys.path.insert(0,str(registry.resolve()))
    from registry.catalog import describe
    files = {f:(PLUGIN/f).read_bytes() for f in FILES}
    files["plugin.json"] = encode(doc)
    describe(toml,files,date)


def gh(*args):
    return json.loads(subprocess.check_output(["gh","api",*args]))


def register(repo,registry,run_id):
    info = gh(f"repos/{repo}")
    if info["private"] or info["full_name"]!=repo:
        raise ValueError("Use the exact public repository name")
    commit = gh(f"repos/{repo}/commits/{info['default_branch']}")
    sha = commit["sha"]
    doc = manifest()
    run = gh(f"repos/{repo}/actions/runs/{int(run_id)}")
    if run["conclusion"]!="success" or run["path"]!=".github/workflows/build.yml":
        raise ValueError("Expected a successful build workflow")
    for f in FILES:
        raw = subprocess.check_output(["gh","api",f"repos/{repo}/contents/{PATH}/{f}?ref={sha}",
                                       "-H","Accept: application/vnd.github.raw+json"])
        if raw!=(PLUGIN/f).read_bytes():
            raise ValueError(f"Local copy differs from default branch: {f}")
        if f!="plugin.json":
            source = subprocess.check_output(["gh","api",f"repos/{repo}/contents/{PATH}/{f}?ref="+run["head_sha"],
                                              "-H","Accept: application/vnd.github.raw+json"])
            if source!=raw:
                raise ValueError(f"Rebuild changed source: {f}")
    release = gh(f"repos/{repo}/releases/tags/v{doc['version']}")
    assets = {a["browser_download_url"]:a for a in release["assets"]}
    if release["draft"] or release["prerelease"] or market(repo,OUT)!=doc:
        raise ValueError("Check the public release and generated manifest")
    for desc in doc["main"]["binaries"].values():
        asset = assets[desc["url"]]
        if asset["size"]!=desc["size"] or asset.get("digest")!="sha256:"+desc["sha256"]:
            raise ValueError("Remote asset verification failed")
    toml = registration(repo,info["owner"]["id"],info["id"],sha,doc["version"])
    validate(registry,doc,toml,commit["commit"]["committer"]["date"].replace("Z","+00:00"))
    out = OUT/"registration/plugins"
    out.mkdir(exist_ok=True,parents=True)
    (out/(doc["id"]+".toml")).write_bytes(toml.encode())
    (out.parent/"PR.md").write_bytes((
        f"Register {doc['id']} {doc['version']}\n\n"
        f"[Source](https://github.com/{repo}/commit/{sha}) · [Build]({run['html_url']})\n\n"
        "Read-only Linux SSH monitoring sidebar. Winc runs a bundled local program "
        "and sends a Python probe via stdin to python3 -I -B -S - on the current SSH host. "
        "NVIDIA metrics use nvidia-smi when available. Process view reads unmasked command lines. "
        "No monitoring logs or external telemetry. See the plugin README for details.\n"
    ).encode())
    print("Prepared registration and PR body in",out.parent)


if __name__=="__main__":
    if len(sys.argv)==4 and sys.argv[1]=="stage":
        doc = market(sys.argv[2],OUT)
        # Dry-run identifiers for offline validation only. Never write these to a registration.
        preview = registration(sys.argv[2],1,2,"1"*40,doc["version"])
        validate(Path(sys.argv[3]),doc,preview,"2026-01-01T00:00:00+00:00")
        (OUT/"plugin.json").write_bytes(encode(doc))
        print("Validated the six archives and the registry manifest.")
    elif len(sys.argv)==5 and sys.argv[1]=="register":
        register(sys.argv[2],Path(sys.argv[3]),sys.argv[4])
    else:
        sys.exit("market.py stage OWNER/REPO REGISTRY_DIR | register OWNER/REPO REGISTRY_DIR RUN_ID")
