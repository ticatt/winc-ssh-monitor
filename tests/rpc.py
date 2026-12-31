import json,sys,zipfile,subprocess,time,os,types,queue,threading,tempfile,xml.etree.ElementTree as ET
from unittest.mock import patch
from pathlib import Path
import contextlib,io
from types import SimpleNamespace
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
from build import portable
src=Path(sys.argv[1]).resolve()
with zipfile.ZipFile(src) as z:
    assert z.testzip() is None
    tmp=tempfile.TemporaryDirectory()
    root=Path(tmp.name)/'插件 sample'
    z.extractall(root)
    for f in ('main.py','probe.py','dashboard.py','README.md','README.zh-CN.md','LICENSE','pulse.svg'):
        assert z.read(f)==(Path(__file__).resolve().parents[1]/'plugins/ssh-monitor'/f).read_bytes()
ET.fromstring((root/'pulse.svg').read_text('utf8'))
manifest=json.loads((root/'plugin.json').read_text('utf8'))
assert manifest==portable()
assert manifest['contributes']['pages'][0]['where']=='sidebar'
assert {'kind':'process','command':'python3','args':['-I','-B','-S','-']} in manifest['permissions']
print('ZIP / source / sidebar / icon OK')
def probe(source,step=0,scenario='normal'):
    mockpwd=SimpleNamespace(getpwuid=lambda uid:SimpleNamespace(pw_name="test_"+str(uid)))
    ns={'__name__':'test'}
    with patch.dict(sys.modules,{'pwd':mockpwd}):
        exec(compile(source,'probe.py','exec'),ns)
    def read(p):
        if p=='/proc/stat':return 'cpu  %d 0 100 %d 0 0 0 0 100 0\n'%(10+step*60,100+step*140)
        if p=='/proc/meminfo':return 'MemTotal: 8388608 kB\nMemFree: 200 kB\nMemAvailable: 2097152 kB\n'
        if p=='/proc/net/dev':return 'hdr\nhdr\n lo: 500 0 0 0 0 0 0 0 5300\n eth0: %d 0 0 0 0 0 0 0 3500\n'%(1000+step*300)
        if p.startswith('/sys/'):return '50 0 2100 0 0 0 3500 0'
        if p.endswith('/stat'):
            pid=int(p.split('/')[2])
            return '%s (py (gpu)) R '%pid+' '.join(map(str,[0]*10+[pid+step*50,5,0,0,0,0,0,0,1700,0,2048,0]))
        raise OSError('unavailable')
    ns['read']=read
    def command_stream(p,mode):
        assert ns['FULL'] and p.endswith('/cmdline')
        pid = int(p.split('/')[2])
        return io.BytesIO(b'python\0-u\0train_'+str(pid).encode()+b'.py\0--batch\0' + str(pid).encode()+b'\0--password\0demo_value\0--api-key=demo_value\0')
    ns["open"]=command_stream
    ns['sys']=SimpleNamespace(platform='linux')
    ns['time']=SimpleNamespace(monotonic=lambda:100+2*step)
    ns['os']=SimpleNamespace(cpu_count=lambda:48,getloadavg=lambda:(1,2,3),getpid=lambda:1,sysconf=lambda k:100 if k=='SC_CLK_TCK' else 4096,stat=lambda p:SimpleNamespace(st_uid=int(p.split('/')[2])),path=SimpleNamespace(ismount=lambda p:True,exists=lambda p:True),listdir=lambda p: ['sda'] if p=='/sys/block' else ['net']+[str(i) for i in range(101,120)],statvfs=lambda p:SimpleNamespace(f_frsize=4096,f_blocks=100000,f_bfree=45000,f_bavail=41000),access=lambda *a:scenario!='none',X_OK=1,environ={})
    def fake_run(argv,**opts):
        assert opts['timeout']==3 and not opts.get('shell')
        if scenario=='timeout':raise subprocess.TimeoutExpired(argv,3)
        if 'query-gpu=' in argv[1]:
            lines=['%d, UUID-%d, NVIDIA A100-SXM4-80GB, %s, %s, 81920, 66, 100, 400'%(i,i,['90','15','0','80','33','[N/A]'][i], '0' if i==2 else '4096') for i in range(6)]
            lines[3]=lines[3].replace("A100-SXM4-80GB","H100 80GB HBM3")
        else:
            if scenario=='limited':raise subprocess.CalledProcessError(1,argv)
            lines=['UUID-0, 101, 3000','UUID-0, 103, 1024','UUID-4, 101, 2064','UUID-1, 102, [N/A]']
        return SimpleNamespace(stdout='\n'.join(lines).encode())
    ns['subprocess']=SimpleNamespace(DEVNULL=-3,PIPE=-1,run=fake_run,SubprocessError=subprocess.SubprocessError)
    return json.loads(json.dumps(ns['sample']()))
script=(root/'probe.py').read_text('utf8')
assert 'commands' not in probe(script)
fd=probe(script.replace('FULL = False','FULL = True'))
assert 'demo_value' in str(fd) and 'python -u train_101.py' in fd["commands"]["101"] and '已隐藏' not in str(fd)
print('Process-view only + exact argv values, OK')
d=probe(script)
assert len(d['cards'])==6 and len(d['processes'])==3 and d['cards'][5]['util'] is None
assert d['processes']['101'][0]=='py (gpu)' and d['cpu']==[210,100] and d['io']==[1075200,1792000]
assert probe(script,0,'timeout')['gpu']=='unavailable'
assert probe(script,0,'limited')['gpu']=='limited'
assert probe(script,0,'none')['cards']==[]
print('Simulated procfs, sysfs, NVIDIA CSV / per-PID / N/A / timeout / no GPU OK')
exe=[str(Path(sys.argv[2]).resolve())] if len(sys.argv)>2 else [sys.executable,'-I','-B','-S','-u',str(root/'main.py')]
p=subprocess.Popen(exe,stdin=subprocess.PIPE,stdout=subprocess.PIPE,cwd=root)
q=queue.Queue()
def pump():
    while True:
        h=p.stdout.readline()
        if not h:return
        n=int(h.split(b':')[1]);assert p.stdout.readline()==b'\r\n'
        q.put(json.loads(p.stdout.read(n)))
threading.Thread(target=pump,daemon=True).start()
def write(m):
    b=json.dumps(dict(jsonrpc='2.0',**m)).encode()
    p.stdin.write(b'Content-Length: %d\r\n\r\n'%len(b)+b);p.stdin.flush()
def note(k,**kw):write(dict(method='winc/'+k,params=kw))
def click(id):note('click',id=id,page='monitor',tab=1)
def walk(nodes,depth=0):
    assert depth<=8
    for n in nodes:
        assert n['type'] in ['box','button','text','progress','input','svg','select','code']
        if n['type']=='select':
            assert n['kind']=='dropdown' and n['id']=='interval' and n['options']==['1 s','2 s','5 s','10 s','30 s']
        if n['type']=='svg':
            assert all('tooltip' not in sp for sp in n["hotspots"])
            root=ET.fromstring(n['source'])
            assert int(root.attrib['width']) == n['width'] and int(root.attrib['height']) == n['height']
            for sp in n['hotspots']:
                assert 0<=sp['x']<sp['x']+sp['w']<=n['width'] and 0<=sp['y']<sp['y']+sp['h']<=n['height'],sp
        if n.get('backdrop'):ET.fromstring(n['backdrop']['source'])
        if n['type']=='progress' and 'value' in n:assert 0<=n['value']<=1
        if n.get('children'):walk(n['children'],depth+1)
def flatten(nodes):
    for n in nodes:
        yield n
        yield from flatten(n.get("children",[]))
current={}
updates=[]
def expect(s,has='',timeout=18):
    global current
    end=time.time()+timeout
    while time.time()<end:
        m=q.get(timeout=max(.1,end-time.time()))
        if m['method']=='winc/render':
            current={n.get("id"):n for n in flatten(m["params"]["nodes"]) if "id" in n}
            updates.append("reload")
            walk(m['params']['nodes'])
            assert m['params']['tab']==1
        if m['method']=='winc/update':
            node=m["params"]["node"]
            ident=m['params']['id']
            assert ident in current and node.get("id")==ident
            walk([node])
            current[ident]=node
            updates.append(ident)
            if s=='render' and has in json.dumps(node,ensure_ascii=False):return m
        if m['method']=='winc/run' and s!='run':raise AssertionError(('unexpected run',s,has))
        if m['method']=='winc/'+s and has in json.dumps(m,ensure_ascii=False):return m
    raise AssertionError((s,has))
def reply(m,i,scenario='normal'):
    script=m['params']['stdin']
    assert m['params']['argv']==['python3','-I','-B','-S','-']
    write(dict(id=m['id'],result=dict(code=0,stdout=json.dumps(probe(script,i,scenario)),stderr='',timedOut=False)))
def quiet():
    time.sleep(.55)
    while not q.empty():assert q.get()['method']!='winc/run'
A={'host':'lab-alpha','path':'/home/demo'}
B={'host':'lab-beta','path':'/opt/demo'}
try:
    note('initialize',workspace=None,settings={'interval':'2'})
    note('pageOpened',tab=1,page='monitor',width=280)
    expect('render','等待 SSH');quiet()
    click("language")
    expect("render","Waiting for SSH")
    click("language")
    expect("render","等待 SSH")
    note('workspaceChanged',remote=A,path=None)
    m=expect('run')
    assert m['params']['cwd']['remote']==A
    reply(m,0)
    summary=expect('setStatus','75%')
    m=expect('render','cardgpu5')
    assert '1 空闲' in str(m)
    note('pageResized',tab=1,page='monitor',width=495)
    m=expect('render','GPU 5')
    spots = {sp.get('id'):sp for n in flatten(m['params']['nodes']) for sp in n.get('hotspots',[])}
    assert 'H100 80GB HBM3' in str(m) and 'A100-SXM4-80GB' in str(m)
    assert '66°C' in str(m) and '100 W' in str(m) and '读写 ' not in str(m)
    assert current['interval']['value']==1
    assert spots['cardgpu0']['y']==spots['cardgpu1']['y'] and spots['cardgpu0']['x']!=spots['cardgpu1']['x']
    assert all(k in spots for k in ('list','grid','allgpu','overview','process','pause'))
    assert 'language' in spots
    click('language')
    expect('render','Utilization')
    assert 'VRAM' in current['graphics']['source'] and 'Used / Total' in current['hostMetrics']['source']
    assert 'font-weight="700"' in current['graphics']['source'] and '#df5847' not in current['graphics']['source']
    click('language')
    expect('render','利用率')
    click('list')
    m=expect('render','编号')
    assert 'H100 80GB HBM3' in str(m)
    click('grid')
    m=expect('render','利用率')
    note('settingsChanged',settings={'interval':'2','fontSize':'更小'})
    m=expect('render','GPU 5')
    assert 'font-size="10.25"' in str(m)
    note('settingsChanged',settings={'interval':'2','fontSize':'紧凑'})
    m=expect('render','GPU 5')
    assert 'font-size="11"' in str(m)
    assert 'disk' not in spots
    assert '详情' not in str(current['hostMetrics']) and '收起' not in str(current['hostMetrics'])
    updates.clear()
    reply(expect('run'),1)
    expect('setStatus','CPU 30%')
    expect('render','150B/s')
    assert '已用 / 总量' in current["hostMetrics"]['source'] and 'reload' not in updates and 'interval' not in updates
    click('cardgpu0')
    m=expect('run')
    assert 'FULL = True' in m['params']['stdin']
    reply(m,2)
    assert '25.0%' in current["procs"]["source"]
    expect("render","train_101.py")
    assert current["procs"]["hotspots"][-1]["id"].startswith("pid-")
    key=next(h["id"] for h in current["procs"]["hotspots"] if h["id"].startswith("pid-101-"))
    click(key)
    expect("render","train_101.py")
    assert 'demo_value' in current["commandText"]["text"] and "已隐藏" not in str(current)
    assert 'python -u train_101.py' in current['commandText']['text']
    updates.clear()
    m=expect('run')
    assert 'FOCUS = 101' in m["params"]["stdin"]
    reply(m,3)
    time.sleep(.25)
    while not q.empty():
        message=q.get()
        assert message['method'] not in ('winc/render','winc/run')
        if message['method']=='winc/update':
            assert message['params']['id'] not in ("commandText","interval","query")
    prior=current["commandText"]["text"]
    click("language")
    expect("render","Select text to copy")
    assert current["commandText"]["text"]==prior and "PID" in current["query"]["placeholder"]
    click("language")
    expect("render","启动命令")
    click("dismiss")
    expect("render","2 个结果")
    note('input',id='query',value='train_103.py')
    expect('render','1 个结果')
    assert 'test_103' in str(current["procs"])
    click('language')
    expect('render','1 result')
    assert current['query']['value']=='train_103.py'
    click('language')
    expect('render','1 个结果')
    note('input',id='query',value='test_101')
    m=expect('render','1 个结果')
    assert 'test_103' not in str(m)
    note('input',id='query',value='')
    click('sortram')
    expect('render','19 个结果')
    note('input',id='query',value='GPU0 test_101')
    m=expect('render','1 个结果')
    assert 'test_103' not in str(m) and 'test_101' in str(m)
    note('input',id='query',value='#0')
    expect('render','2 个结果')
    note('input',id='query',value='')
    expect('render','19 个结果')
    click('next')
    expect('render','2 / 2')
    click('overview')
    stale=expect('run')
    note('workspaceChanged',remote=B,path=None)
    reply(stale,3)
    m=expect('run')
    assert m['params']['cwd']['remote']==B
    reply(m,4,'none')
    v=expect('render','未找到 nvidia-smi')
    assert 'GPU 0' not in str(v) and 'lab-alpha' not in str(v)
    note('connectionChanged',host=B['host'],state='lost')
    expect('render','SSH 连接中断');quiet()
    note('connectionChanged',host=B['host'],state='connected')
    m=expect('run')
    write(dict(id=m['id'],error={'code':-1,'message':'权限不足'}))
    expect('render','权限不足')
    click('retry')
    reply(expect('run'),6,'limited')
    expect('render','进程信息不可用')
    click('pause')
    expect('render','已暂停');quiet()
    note("change",id="interval",value=4)
    expect("render","30 s")
    assert current["interval"]["value"]==4
    note("change",id="interval",value=0)
    expect("render","1 s")
    assert current["interval"]["value"]==0
    note('statusClicked',id='stats')
    m=expect('run')
    note('workspaceChanged',path='C:/local',remote=None)
    reply(m,7)
    expect('render','等待 SSH');quiet()
    note("settingsChanged",settings={"language":"English","interval":"2"})
    expect('render','Waiting for SSH')
    note('pageClosed',tab=1,page='monitor')
    note('pageOpened',tab=1,page='monitor',width=280)
    expect('render','Waiting for SSH')
    note('pageClosed',tab=1,page='monitor')
    note('exit')
    p.wait(timeout=10)
    assert p.returncode==0
    print('Live plugin subprocess RPC OK: panel, layouts, 6 GPUs, memory & CPU deltas, rate, sorting, search, paging, switching, cancellation, disconnect, failure, retry, pause, shutdown')
finally:
    if p.poll() is None:p.kill();p.wait()
    tmp.cleanup()
