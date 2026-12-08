"""Verified Connect GSI installation; explicit userdata-erasure consent required."""
import argparse,hashlib,json,re,subprocess,time
from pathlib import Path
from connect import fastboot_path,load_stock_records,verify_entries,getvar,list_fastboot
IMAGE_HASH='ad4d00d5b865c35964033c7ac8aaf e74c67a1921b7fcd3f9491df643ac17fd8f'.replace(' ','')
IMAGE_SIZE=2623557632

def sha(path):
 h=hashlib.sha256()
 with path.open('rb') as f:
  for b in iter(lambda:f.read(8*1024*1024),b''):h.update(b)
 return h.hexdigest()

def run_install(args):
 backup=args.backup_dir.resolve();image=args.image.resolve();vbmeta=args.vbmeta.resolve()
 if not args.erase_userdata:raise ValueError('Userdata erasure authorization required')
 if not re.fullmatch(r'[A-Za-z0-9_.:-]{1,128}',args.serial):raise ValueError('Invalid serial')
 if image.stat().st_size!=IMAGE_SIZE or sha(image)!=IMAGE_HASH:raise ValueError('Unverified GSI image')
 records=load_stock_records(backup);verify_entries(backup,records)
 status=json.loads((backup/'session-status.json').read_text(encoding='utf-8-sig'))
 super_entries=[p for p in status['partitions'] if p['name']=='super']
 if len(super_entries)!=1 or type(super_entries[0].get('sectors')) is not int or super_entries[0]['sectors']<=0:
  raise ValueError('순정 백업에서 super 크기를 확인할 수 없습니다.')
 backed_up_super_size=super_entries[0]['sectors']*512
 part=next(p for p in status['partitions'] if p['name']=='vbmeta_a')
 with (backup/'user.bin').open('rb') as f:
  f.seek(part['sector']*512);original=f.read(part['sectors']*512)
 if not original or vbmeta.read_bytes()!=original:raise ValueError('vbmeta does not match selected stock backup')
 fb=fastboot_path(args.fastboot)
 out=Path(__file__).resolve().parent/'logs'/time.strftime('%Y%m%d-%H%M%S-install');out.mkdir(parents=True,exist_ok=False)
 state={'serial':args.serial,'stage':'preflight','android_boot_confirmed':False}
 def save(stage):
  state['stage']=stage;(out/'status.json').write_text(json.dumps(state,indent=2),encoding='utf-8');print(stage,flush=True)
 def run(*cmd,timeout=30):
  proc=subprocess.run([str(fb),'-s',args.serial,*cmd],capture_output=True,text=True,encoding='utf-8',errors='replace',timeout=timeout)
  with (out/'commands.log').open('a',encoding='utf-8') as f:f.write(json.dumps(list(cmd))+'\n'+proc.stdout+proc.stderr+'\n')
  print(proc.stdout+proc.stderr,flush=True)
  if proc.returncode:
   if cmd[0]=='resize-logical-partition' and 'not enough space' in (proc.stdout+proc.stderr).casefold():
    raise RuntimeError('Fastbootd가 system_a 확장에 필요한 공간을 할당하지 못했습니다. 이미지 쓰기와 사용자 데이터 포맷을 중단했습니다.')
   raise RuntimeError('Fastboot command failed; subsequent writes stopped')
 def require(name,value):
  actual=getvar(fb,args.serial,name)
  if actual!=value:raise ValueError(f'{name}: expected {value}, got {actual}')
 def partition_size(name):
  value=getvar(fb,args.serial,'partition-size:'+name)
  if not isinstance(value,str) or re.fullmatch(r'0x[0-9a-f]+',value,re.IGNORECASE) is None:
   raise ValueError(f'{name}: Fastboot에서 크기를 읽지 못해 중단했습니다.')
  size=int(value,16)
  if size<=0 or size%512:
   raise ValueError(f'{name}: Fastboot가 유효하지 않은 크기를 반환했습니다.')
  return size
 def connected():
  if list_fastboot(fb)!=[args.serial]:raise ValueError('Expected exactly the selected device')
 def wait_mode(userspace):
  deadline=time.monotonic()+120
  while time.monotonic()<deadline:
   if list_fastboot(fb)==[args.serial] and getvar(fb,args.serial,'is-userspace')==userspace:return
   time.sleep(1)
  raise TimeoutError('USB transition timeout; check mode-specific driver')
 try:
  connected();require('unlocked','yes');require('current-slot','a')
  mode=getvar(fb,args.serial,'is-userspace')
  if mode=='no':
   save('entering-fastbootd');run('reboot','fastboot',timeout=120);wait_mode('yes')
  elif mode!='yes':raise ValueError('Unknown boot mode')
  connected();require('unlocked','yes');require('current-slot','a');require('is-userspace','yes');require('snapshot-update-status','none');require('is-logical:system_a','yes')
  super_size=partition_size('super')
  current_size=partition_size('system_a')
  state.update(partition_size_super=super_size,partition_size_system_a=current_size,
               system_a_growth_bytes=max(0,IMAGE_SIZE-current_size))
  if super_size!=backed_up_super_size:
   raise ValueError(f'super 크기가 순정 백업과 다릅니다. 백업 {backed_up_super_size:,}바이트, 기기 {super_size:,}바이트.')
  if current_size>=super_size or IMAGE_SIZE>=super_size:
   raise ValueError('super 크기로 system_a 또는 설치 이미지를 수용할 수 없습니다.')
  if current_size<IMAGE_SIZE:
   print(f'system_a {current_size:,}바이트 → {IMAGE_SIZE:,}바이트. Fastbootd에 {IMAGE_SIZE-current_size:,}바이트 추가 할당을 요청합니다.',flush=True)
   save('resizing-system')
   # Fastbootd checks the current group quota and free extents before writing its metadata.
   run('resize-logical-partition','system_a',str(IMAGE_SIZE))
   readback=partition_size('system_a')
   if readback!=IMAGE_SIZE:
    raise RuntimeError(f'system_a 리사이즈 검증 실패. 요청 {IMAGE_SIZE:,}바이트, 실제 {readback:,}바이트.')
   state['partition_size_system_a_after_resize']=readback
  save('flashing-system');run('-S','128M','flash','system_a',str(image),timeout=1800)
  save('formatting-userdata');run('format:f2fs','userdata',timeout=180)
  save('entering-bootloader');run('reboot','bootloader',timeout=120);wait_mode('no')
  connected();require('unlocked','yes');require('current-slot','a');require('is-userspace','no')
  save('flashing-vbmeta');run('--disable-verity','--disable-verification','flash','vbmeta_a',str(vbmeta),timeout=120)
  save('rebooting');run('reboot');save('first-boot-awaiting-user-confirmation')
 except BaseException as exc:
  state['error']=str(exc);save('stopped');raise

def main():
 p=argparse.ArgumentParser(description=__doc__)
 p.add_argument('--serial',required=True);p.add_argument('--backup-dir',type=Path,required=True)
 p.add_argument('--image',type=Path,required=True);p.add_argument('--vbmeta',type=Path,required=True)
 p.add_argument('--fastboot',type=Path);p.add_argument('--erase-userdata',action='store_true',required=True)
 run_install(p.parse_args())
if __name__=='__main__':main()
