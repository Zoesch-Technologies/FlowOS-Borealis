#!/usr/bin/env bash
# Offline configuration generator and native kernel validation using public fixtures.
# QEMU injects a blob as firmware would; no real Wi-Fi or physical USB is tested.
set -euo pipefail
cd "$(dirname "$0")/.."
node - <<'NODE'
const fs=require("fs"), vm=require("vm"), crypto=require("crypto");
const html=fs.readFileSync("tools/FlowOS-Pi-WiFi-Setup.html","utf8");
const js=html.match(/<script>([\s\S]*?)<\/script>/)[1];
const sandbox={TextEncoder,Uint8Array,DataView,crypto:crypto.webcrypto,document:{getElementById(){return {addEventListener(){}}}}};
vm.createContext(sandbox);vm.runInContext(js,sandbox);
(async()=>{
 const buf=Buffer.from(await sandbox.makeFlowWifi("IEEE","password",crypto.webcrypto));
 if(buf.length!==112||buf.readUInt32LE(12)!==4||buf.subarray(48,80).toString("hex")!==crypto.pbkdf2Sync("password","IEEE",4096,32,"sha1").toString("hex"))throw Error("key");
 if(!buf.subarray(80).equals(crypto.createHash("sha256").update(buf.subarray(0,80)).digest()))throw Error("digest");
 fs.writeFileSync("build/boot-wifi-config-fixture.bin",buf);
 buf[80]^=1;fs.writeFileSync("build/invalid-wifi-config-fixture.bin",buf);
 console.log("PASS offline Wi-Fi helper matches independent PBKDF2 and SHA256");
 let rejected=false;try{await sandbox.makeFlowWifi("IEEE","short",crypto.webcrypto)}catch(e){rejected=true}
 if(!rejected)throw Error("accepted short passphrase");
 console.log("PASS short passphrase rejected");
})().catch(e=>{console.error(e);process.exit(1)});
NODE
python3 - <<'PYEOF'
import os, selectors, subprocess, time
from pathlib import Path
qemu = os.environ.get("QEMU_PI4", "qemu-system-aarch64")
for name, path, marker in (
    ("valid","build/boot-wifi-config-fixture.bin", b"WIFI_BOOT_CONFIG_RADIO_NOT_READY"),
    ("corrupt","build/invalid-wifi-config-fixture.bin", b"WIFI_BOOT_CONFIG_INVALID"),
):
    p=subprocess.Popen([qemu,"-M","raspi4b","-kernel","build/kernel8.img","-device",
        f"loader,file={path},addr=0x01000000,force-raw=on","-display","none",
        "-serial","stdio","-monitor","none"],stdout=subprocess.PIPE,stderr=subprocess.STDOUT)
    log=b""
    try:
        with selectors.DefaultSelector() as sel:
            sel.register(p.stdout,selectors.EVENT_READ); deadline=time.monotonic()+45
            while time.monotonic()<deadline:
                if p.poll() is not None:
                    log+=p.stdout.read();break
                for key,_ in sel.select(.5):
                    log+=os.read(key.fileobj.fileno(),4096)
                if marker in log and b"WIFI_BOOT_CONFIG_STATUS_READY" in log and b"INPUT_LOOP_READY" in log: break
    finally:
        p.terminate()
        try:p.wait(timeout=5)
        except subprocess.TimeoutExpired:p.kill();p.wait()
        Path(f"build/qemu-wifi-config-{name}.log").write_bytes(log)
    assert marker in log and b"WIFI_BOOT_CONFIG_STATUS_READY" in log and b"INPUT_LOOP_READY" in log,log.decode(errors="replace")
    assert b"password" not in log and b"WPA2_AUTH_CONFIRMED" not in log
    if name=="valid":
        assert b"WIFI_BOOT_CONFIG_OK" in log
    else:
        assert b"WIFI_BOOT_CONFIG_OK" not in log
    print("PASS",name,"config, no fabricated radio success")
print("PASS fixture validation and secret-free output; physical firmware loading is not tested")
PYEOF
