"""Run against the shipped archive, never against the installed app."""
import sys, io, json, zipfile, tempfile, os, ast, time
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import patch
from xml.etree import ElementTree as ET
from collections import deque
tmp=tempfile.TemporaryDirectory()
with zipfile.ZipFile(sys.argv[1]) as z:
    assert z.testzip() is None
    for part in ('probe.py','main.py','dashboard.py'):
        assert z.read(part)==(Path(__file__).resolve().parents[1]/'plugins/ssh-monitor'/part).read_bytes()
        ast.parse(z.read(part).decode(),feature_version=(3,8))
    z.extractall(tmp.name)
sys.path.insert(0,tmp.name)
import main, dashboard as d
assert Path(main.__file__).parent==Path(tmp.name)
main.send=main.send_cancel=lambda *a,**kw:None
ns={'__name__':'test'}
with patch.dict(sys.modules,{'pwd':NS()}):exec(main.PROBE,ns)
rows=r"""10 1 0:1 / / rw - overlay overlay rw
11 1 8:1 / /data rw - ext4 /dev/sda1 rw
12 1 8:1 /home /x rw - ext4 /dev/sda1 rw
13 1 8:2 / /mnt/project\040one rw shared:22 - xfs /dev/sda2 rw
14 1 0:2 / /proc ro - proc proc rw
15 1 0:3 / /tmp rw - tmpfs tmpfs rw
16 1 8:4 / /protected rw - ext4 /dev/sdb1 rw
17 1 8:5 / /etc/hosts rw - ext4 /dev/sdb2 rw
18 1 0:5 / /mnt/nas rw - nfs4 host:/nas rw
19 1 0:7 / /snap/example ro - squashfs /dev/loop0 ro
20 1 8:6 / /no-blocks ro - ext4 /dev/example ro
21 1 0:1 /folder /copy rw - overlay overlay rw
22 1 8:4 /shared /valid rw - ext4 /dev/sdb1 rw
23 1 8:7 / /mnt/a\134b rw - ext4 /dev/sdc1 rw
bad row"""
ns['read']=lambda path: rows
called=[]
def disk(path):
    called.append(path)
    if path=='/protected':raise PermissionError()
    return NS(f_frsize=4096,f_blocks=0 if path=='/no-blocks' else 1000,f_bfree=400,f_bavail=380)
ns['os']=NS(path=NS(isdir=lambda p:p!='/etc/hosts'),statvfs=disk)
vols=ns['volumes']()
assert [v[0] for v in vols]==['/','/data',r'/mnt/a\b','/mnt/nas','/mnt/project one','/valid'],vols
assert all(v[1:]==[4096000,2457600,1556480] for v in vols)
assert set(called)=={v[0] for v in vols}|{'/protected','/no-blocks'},called
ns['read']=lambda p:(_ for _ in ()).throw(OSError())
assert ns['volumes']()==vols[:1]
print('OK archive, permissions, mountinfo decoding, pseudo-fs, bind, read failure, zero size, NFS, root fallback')
p=main.Panel()
p.remote={'host':'long-name-'+'W'*80,'path':'/home/lab'}
p.page={'page':'monitor'};p.connected=True
def sample(step):
    return dict(t=step*2,cpu=[200*step,140*step],ram=[1000,200],hz=100,cores=32,load=[1,2,3],
      net=[100*step,200*step],io=[50*step,65*step],volumes=vols,full=True,gpu='ok',
      cards=[dict(id=i,name='GPU',jobs=[[i+10,600]],util=90,used=680,total=1000,temp=75,watts=200,cap=300) for i in (0,1)],
      processes={str(i+10):['python','test',100*step,300,9000] for i in (0,1)},
      commands={'10':'python '+('a'*43)+'.py','11':'python train1.py'})
def receive(step):
    p.pending=(step,time.monotonic(),'overview')
    p.receive({'id':step,'result':{'code':0,'stdout':json.dumps(sample(step))}})
def flatten(nodes):
    for n in nodes:
        yield n
        yield from flatten(n.get('children',[]))
def text(nodes):
    return [a for n in flatten(nodes) if n['type']=='svg' for a in ET.fromstring(n['source']).itertext()]
receive(1);receive(2)
p.stamp='09:08:07'
base=p.data;before={k:list(v) for k,v in p.history.items()}
def check_state():
    assert p.data is base and before=={k:list(v) for k,v in p.history.items()} and p.stamp=='09:08:07'
    assert p.stamp in text(d.render(p))
p.click('pause');check_state()
p.click('pause');check_state()
p.pending=(30,time.monotonic(),'overview')
p.receive({'id':30,'error':{'message':'simulated error'}})
check_state();assert p.error
p.click('retry');check_state()
p.receive({'id':30,'result':{'code':0,'stdout':'{}'}});check_state()
receive(3)
assert not p.error and [*p.history['cpu']][:-1]==before['cpu'] and len(p.history['gpu0'])==3 and p.data['netrate']==[50,100]
print('OK pause, resume, last-success on failure, retry, stale RPC, recovered rates & history')
p.stamp='23:55:59'
checks=0
for p.language in ('中文','English'):
 for p.font_delta in (-.75,0,1):
  for p.width in (210,215,217,218,226,250,275,280,300,320,330,331,340,341,345,361,379,388,398,399,400,410,444,550,660):
   for p.paused,p.error,expect in [(False,'',''),(True,'',p.t('已暂停','Paused')),(False,('错','broken'),p.t('异常','Error'))]:
    header=[d.toolbar(p)]
    labels=text(header)
    assert labels.count(p.stamp)==1 and (not expect or expect in labels), (p.width,labels)
    assert sum(h['id']=='language' for n in flatten(header) for h in n.get('hotspots',[]))==1
    checks+=1
print('OK',checks,'header states')
p.error='';p.paused=False;p.width=330;p.font_delta=0
p.click('cardgpu0');receive(4)
def search(q):
    p.handle({'method':'winc/input','params':{'id':'query','value':q}})
    return [r[1] for r in d.processes(p)]
assert search('test')==[10] and p.target==0
assert search('GPU1 train1')==[11] and p.target is None
assert search('#0 test')==[10]
assert search('')==[10,11]
assert search('gpu 1')==[11]
p.click('sortram')
assert search('#0')==[10]
assert search('GPU99')==[]
assert search('train1')==[11]
search('')
p.click('sortgpu')
assert not any(t=='…' for t in text([d.proc_table(p)]))
p.click('pid-10-300')
assert any(t.endswith('.py') for t in text(d.command_nodes(p)))
for lang in ['a','W','训练','i']:
 for size in [10.25,11,12]:
  for w in (38,44,65,100):
   for length in (2,10,43,74,124,210):
    name=lang*length+'.py'
    lines=d.wrap_label(name,w,size)
    assert len(lines)<=3 and ''.join(lines).endswith('.py') and lines[-1]!='…',(name,lines,w,size)
    assert all(sum(d.advance(c)*size for c in l)<=w+.01 for l in lines)
p.switch(None)
assert not p.history and not p.stamp and not p.data
print('OK explicit GPU overrides, text scope, GPU zero, clearing, 288 filename cases, workspace reset')

