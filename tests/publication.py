"""Exercise release validation without accessing GitHub or publishing anything."""
from pathlib import Path
import sys
import tempfile
from unittest.mock import patch
import json
import zipfile
import struct
import shutil

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
import market as m
from build import FILES, TARGETS, PLUGIN, program, encode, portable


def fixture(path, target):
    # Header-only inputs test the architecture detector, not the runtime.
    arm = target.endswith("arm64")
    if target.startswith("linux"):
        data = b"\x7fELF\x02\x01"+bytes(12)+struct.pack("<H",183 if arm else 62)
    elif target.startswith("macos"):
        data = b"\xcf\xfa\xed\xfe"+struct.pack("<I",0x100000c if arm else 0x1000007)
    else:
        data = b"MZ"+bytes(58)+struct.pack("<I",64)+b"PE\0\0"+struct.pack("<H",0xaa64 if arm else 0x8664)
    with zipfile.ZipFile(path,"w") as z:
        item = zipfile.ZipInfo(program(target))
        item.external_attr = 0o100755<<16
        z.writestr(item,data)
        for key in ("CPython","PyInstaller"):
            z.writestr("licenses/"+key+".txt",b"fixture")


def rejects(fn,*args):
    try:
        fn(*args)
    except (ValueError,FileNotFoundError):
        return
    raise AssertionError("Unexpected validation success")


def run(registry, folder):
    repo = "example/winc-ssh-monitor"
    paths = {t:folder/f"ssh-monitor-{t}.zip" for t in TARGETS}
    for t,file in paths.items():
        fixture(file,t)
    document = m.market(repo,folder)
    assert document['winc'] == portable()['winc'] == m.manifest()['winc']
    assets = [{"browser_download_url":entry["url"],"digest":"sha256:"+entry["sha256"],
               "size":entry["size"]} for entry in document["main"]["binaries"].values()]
    source = folder/"source"
    source.mkdir()
    for f in FILES:
        shutil.copyfile(PLUGIN/f,source/f)
    (source/"plugin.json").write_bytes(encode(document))
    api = {
        "": dict(private=False,full_name=repo,owner={"id":1},id=2,default_branch="main"),
        "/commits/main": dict(sha="a"*40,commit={"committer":{"date":"2026-01-01T00:00:00Z"}}),
        "/actions/runs/7": dict(conclusion="success",path=".github/workflows/build.yml",
                                head_sha="b"*40,html_url="https://example.org/run"),
        "/releases/tags/v"+document["version"]:dict(draft=False,prerelease=False,assets=assets),
    }
    def read(command):
        assert command[:2]==["gh","api"]
        return (source/command[2].split("?")[0].split("/")[-1]).read_bytes()
    with patch.object(m,"OUT",folder), patch.object(m,"PLUGIN",source), \
         patch.object(m,"manifest",lambda:document), \
         patch.object(m,"gh",lambda p:api[p.removeprefix("repos/"+repo)]), \
         patch.object(m.subprocess,"check_output",read):
        m.register(repo,registry,7)
        assert (folder/"registration/plugins/lab.ssh-metrics.toml").is_file()
        assets[0]["size"]+=1
        rejects(m.register,repo,registry,7)
        assets[0]["size"]-=1
        api[""]["private"]=True
        rejects(m.register,repo,registry,7)
        shutil.copyfile(paths["linux-x64"],paths["linux-arm64"])
        rejects(m.market,repo,folder)
        paths["linux-arm64"].unlink()
        rejects(m.market,repo,folder)
    print("OK simulated release, registration, altered size, private repo, wrong architecture and missing payload")


if __name__=="__main__":
    with tempfile.TemporaryDirectory() as tmp:
        run(Path(sys.argv[1]),Path(tmp))
