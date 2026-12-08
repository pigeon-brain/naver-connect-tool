"""Read Windows driver-store and binding state without changing devices."""
import json
import os
import re
import subprocess
from pathlib import Path

MODES={'0E8D:2000':'Preloader','0E8D:0003':'BROM','0E8D:201C':'Fastboot','18D1:4EE0':'Fastbootd'}
ANDROID_GUID='{F72FE0D4-CBCB-407D-8814-9ED673D0DD6B}'

def staged_modes(directory):
    staged=set()
    for path in Path(directory).glob('oem*.inf'):
        raw=path.read_bytes()
        text=raw.decode('utf-16' if raw.startswith((b'\xff\xfe',b'\xfe\xff')) else 'utf-8',errors='replace').upper()
        strings=dict(re.findall(r'^\s*(\w+)\s*=\s*"([^"\r\n]*)"',text,re.M))
        text=re.sub(r'%([A-Z_][A-Z0-9_]*)%',lambda match:strings.get(match[1],match[0]),text)
        if not re.search(r'^\s*ADDSERVICE\s*=\s*WINUSB\s*,',text,re.M):continue
        for key,name in MODES.items():
            vid,pid=key.split(':')
            if not re.search(r'USB\\VID_'+vid+r'&PID_'+pid+r'(?![A-Z0-9_&])',text):continue
            if name.startswith('Fastboot') and ANDROID_GUID not in text:continue
            staged.add(key)
    return staged

def inspect_drivers():
    staged=staged_modes(Path(os.environ['WINDIR'])/'INF')
    script=r'''[Console]::OutputEncoding=[Text.Encoding]::UTF8;
Get-PnpDevice -PresentOnly -ErrorAction Stop | Where-Object InstanceId -Match '^USB\\VID_(0E8D&PID_(2000|0003|201C)|18D1&PID_4EE0)\\' | ForEach-Object {
 $s=Get-PnpDeviceProperty -InstanceId $_.InstanceId -KeyName DEVPKEY_Device_Service -ErrorAction SilentlyContinue;
 $g=(Get-ItemProperty -LiteralPath ('HKLM:\SYSTEM\CurrentControlSet\Enum\'+$_.InstanceId+'\Device Parameters') -ErrorAction SilentlyContinue).DeviceInterfaceGUIDs;
 [pscustomobject]@{id=$_.InstanceId;service=$s.Data;status=$_.Status;guids=@($g)}
} | ConvertTo-Json -Compress'''
    result=subprocess.run(['powershell.exe','-NoProfile','-NonInteractive','-Command',script],capture_output=True,text=True,encoding='utf-8-sig',errors='replace',timeout=30,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    if result.returncode:raise RuntimeError('Windows USB driver query failed')
    rows=json.loads(result.stdout) if result.stdout.strip() else []
    if isinstance(rows,dict):rows=[rows]
    states={}
    for key,name in MODES.items():
        vid,pid=key.split(':');token=f'VID_{vid}&PID_{pid}'
        present=[r for r in rows if token in r['id'].upper()]
        bound=bool(present) and all((r.get('service') or '').lower()=='winusb' and r.get('status')=='OK'
            and (not name.startswith('Fastboot') or ANDROID_GUID in [str(g).upper() for g in r.get('guids',[])]) for r in present)
        states[key]={'name':name,'staged':key in staged,'present':bool(present),'count':len(present),'bound':bound,'ok':(bound if present else key in staged)}
    return states

if __name__=='__main__':print(json.dumps(inspect_drivers()))
