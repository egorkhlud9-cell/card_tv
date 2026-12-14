#!/usr/bin/python3
# ZERO Music managed CYW43439 coexistence dispatcher
"""Apply upstream-reported CM0 radio workaround only on associated onboard WLAN."""
import os
from pathlib import Path
import struct
import subprocess
import sys

IFACE="wlan0"

def compatible():
    try:
        model=Path("/proc/device-tree/model").read_bytes().lower()
        comp=Path("/proc/device-tree/compatible").read_bytes().lower()
        driver=Path("/sys/class/net/"+IFACE+"/device/driver").resolve(strict=True).name
        return driver=="brcmfmac" and (b"compute module 0" in model or b"raspberrypi,0-compute-module" in comp)
    except OSError:
        return False

def packet(name,value,index=None):
    data=name.encode("ascii")+b"\0"
    if index is not None: data+=struct.pack("<I",index)
    data+=struct.pack("<I",value)
    return struct.pack("<IiIII",263,len(data),20,1,0)+data

def main(args):
    manual=args==["--apply"]
    if not manual and (len(args)!=2 or args[0]!=IFACE or args[1]!="up"): return 0
    if os.getuid()!=0: raise RuntimeError("Root required")
    if not compatible():
        if manual: raise RuntimeError("Not a detected CM0/brcmfmac device; no radio changes made")
        return 0
    link=subprocess.run(["/usr/sbin/iw","dev",IFACE,"link"],check=True,capture_output=True,text=True,timeout=5)
    if not link.stdout.startswith("Connected to"):
        if manual: raise RuntimeError("Connect wlan0 to Wi-Fi first")
        return 0
    for name,value,index in (("btc_params",30000,1),("btc_params",20000,8),("btc_mode",1,None)):
        subprocess.run(["/usr/sbin/iw","dev",IFACE,"vendor","recvbin","0x001018","0x1","-"],
                       input=packet(name,value,index),check=True,timeout=5)
    print("ZERO Music: CYW43439 Wi-Fi/Bluetooth coexistence enabled",flush=True)
    return 0

if __name__=="__main__":
    try: sys.exit(main(sys.argv[1:]))
    except (OSError,RuntimeError,subprocess.SubprocessError) as exc:
        sys.exit("ZERO Music coexistence: "+str(exc))
