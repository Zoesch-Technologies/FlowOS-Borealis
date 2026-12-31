#!/usr/bin/env bash
# Local preview verification: no external traffic, no test bridge in release-gate variant.
set -euo pipefail
cd "$(dirname "$0")/.."
export FLOW_DIR="${FLOW_DIR:-/workspace/astral-review/flow-90cf4f2}"
python3 -u - <<'PY'
import os,re,subprocess,selectors,time
from pathlib import Path
orig=Path('tests/verify_browser_engine.sh').read_text()
# Reuse the exact upstream HTML fixture and module list, without live site probes.
py=orig.split("python3 -u - <<'PY'\n",1)[1].split('\nPY\n',1)[0]
emit=py[:py.index('    # 2. Live HTTPS')]
exec(emit+'\n    Run uart putln with "BROWSER_LOCAL_DONE"\n    While 1 is 1\n        Run cpu pause\n    End while\nEnd definition\n"""')
cat_code=py[py.index('cat_files = ['):py.index('Path("build/pi4/browser-engine-all.flow")')]
cat_code=cat_code.replace('    "build/pi4/browser-engine-vectors.flow",','')
cat_code=cat_code[:cat_code.index('old = ')]
exec(cat_code)
gate='Define btls test bridge allowed returning whole number\n    Return 0\nEnd definition'
assert combined.count(gate)==1
# Exact release gate first; intentionally try both a protected GET and POST.
prod=flow_test.replace('    Run uart putln with "BROWSER_LOCAL_DONE"', '''    Set rgate to result of btls test bridge allowed
    Run uart puts with "PREVIEW_GATE="
    Run teng put dec with rgate
    Run uart putc with 10
    Set secure to result of bnet get url with (ubuf,19)
    Run uart puts with "PREVIEW_HTTPS="
    Run teng put dec with secure
    Run uart putc with 10
    Set post to result of bnet fetch ex with (ubuf,19,1,ubuf,0,0,0)
    Run uart puts with "PREVIEW_POST="
    Run teng put dec with post
    Run uart putc with 10
    Run uart putln with "BROWSER_LOCAL_DONE"''')
for name,source in [('release-gate',combined+prod),('test-only-js',combined.replace(gate,gate.replace('Return 0','Return 1'))+flow_test)]:
    work=Path('build/pi4')/('browser-local-'+name);work.mkdir(exist_ok=True,parents=True)
    flow=work/'test.flow';flow.write_text(source)
    inp=work/'test.in';inp.write_text(f'arm64-pi4\n1\n{source.count(chr(10))}\n'+source)
    with inp.open('rb') as f,(work/'test.hex').open('wb') as o:subprocess.run(['build/bin/flowc_pi4'],stdin=f,stdout=o,env={'PATH':''},check=True)
    h=(work/'test.hex').read_text()
    assert 'FLOW_ARM64_HEX_BEGIN' in h, '\n'.join(x for x in h.splitlines() if 'FLOW_ERR' in x)[:8000]
    with (work/'test.hex').open('rb') as f,(work/'test.img').open('wb') as o:subprocess.run([os.environ['FLOW_DIR']+'/build/hex2bin','FLOW_ARM64_HEX_BEGIN','FLOW_ARM64_HEX_END'],stdin=f,stdout=o,check=True)
    p=subprocess.Popen([os.environ.get('QEMU_PI4','qemu-system-aarch64'),'-M','raspi4b','-kernel',str(work/'test.img'),'-display','none','-serial','stdio','-monitor','none'],stdout=subprocess.PIPE,stderr=subprocess.STDOUT)
    log=b''
    try:
        with selectors.DefaultSelector() as sel:
            sel.register(p.stdout,selectors.EVENT_READ)
            deadline=time.monotonic()+60
            while time.monotonic()<deadline:
                for k,_ in sel.select(.2):
                    d=os.read(k.fileobj.fileno(),4096)
                    if not d:break
                    log+=d
                if b'BROWSER_LOCAL_DONE' in log or p.poll() is not None:break
    finally:
        p.terminate()
        try:p.wait(timeout=5)
        except subprocess.TimeoutExpired:p.kill();p.wait()
    t=log.decode(errors='replace');print(name,t,flush=True)
    assert 'BROWSER_LOCAL_DONE' in t
    assert 'LOCAL_TITLE=Borealis & JS' in t and 'MEDIA=1' in t and 'FORMS=2' in t
    if name=='release-gate':
        assert 'PREVIEW_GATE=0' in t and 'PREVIEW_HTTPS=-15' in t and 'PREVIEW_POST=-15' in t
        assert 'BJS=42' not in t
        print('PASS production bridge disabled, script and credential POST refused; secure GET fails closed')
    else:
        assert 'JS_ERR=0' in t and 'JS_CON=BJS=42' in t
        print('PASS local DOM HTML/CSS/media/form parsing and embedded JS in test-only configuration')
print('BROWSER_LOCAL_PREVIEW_DONE')
PY
