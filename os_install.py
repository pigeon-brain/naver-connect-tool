"""Verified Connect GSI installation; explicit userdata-erasure consent required."""
import argparse,hashlib,json,re,struct,subprocess,time
from pathlib import Path
from connect import fastboot_path,load_stock_records,verify_entries,getvar,list_fastboot
IMAGE_HASH='ad4d00d5b865c35964033c7ac8aaf e74c67a1921b7fcd3f9491df643ac17fd8f'.replace(' ','')
IMAGE_SIZE=2623557632

def sha(path):
 h=hashlib.sha256()
 with path.open('rb') as f:
  for b in iter(lambda:f.read(8*1024*1024),b''):h.update(b)
 return h.hexdigest()

def read_custom_image_size(path):
 """Return the byte size fastboot allocates for a raw or Android-sparse ext4 image."""
 with path.open('rb') as image:
  size=image.seek(0,2)
  image.seek(0)
  prefix=image.read(4096)
  if prefix[:4] == b'\x3a\xff\x26\xed':
   if len(prefix)<28:
    raise ValueError('Android sparse 이미지 헤더가 잘렸습니다.')
   _,major,_,file_header,chunk_header,block_size,total_blocks,count,_=struct.unpack_from('<I4H4I',prefix)
   if major!=1 or file_header<28 or chunk_header<12 or not 512<=block_size<=65536 or block_size&(block_size-1) or not total_blocks or count>(size-file_header)//chunk_header:
    raise ValueError('Android sparse 이미지 헤더가 올바르지 않습니다.')
   offset, blocks, header=file_header,0,bytearray()
   for _ in range(count):
    image.seek(offset)
    chunk=image.read(chunk_header)
    if len(chunk)!=chunk_header:
     raise ValueError('Android sparse 청크 헤더가 잘렸습니다.')
    kind,_,length,stored=struct.unpack_from('<HHII',chunk)
    expanded=length*block_size
    if kind not in (0xCAC1,0xCAC2,0xCAC3,0xCAC4):
     raise ValueError('지원하지 않는 Android sparse 청크입니다.')
    payload={0xCAC1:expanded,0xCAC2:4,0xCAC3:0,0xCAC4:4}[kind]
    if stored!=chunk_header+payload or offset+stored>size or blocks+length>total_blocks or (kind==0xCAC4 and length):
     raise ValueError('Android sparse 청크 크기가 올바르지 않습니다.')
    needed=min(expanded,max(0,2048-len(header)))
    if needed:
     if kind==0xCAC1:
      header.extend(image.read(needed))
     elif kind==0xCAC2:
      header.extend((image.read(4)*((needed+3)//4))[:needed])
     else:
      header.extend(bytes(needed))
    offset+=stored
    blocks+=length
   if offset!=size or blocks!=total_blocks:
    raise ValueError('Android sparse 이미지의 전체 크기가 맞지 않습니다.')
   size=total_blocks*block_size
   prefix=header
 if len(prefix)<2048 or prefix[1080:1082]!=b'\x53\xef' or size%4096:
  raise ValueError('4KiB 정렬된 Android ext4 시스템 이미지(.img)를 선택하세요.')
 log_block_size=struct.unpack_from('<I',prefix,1048)[0]
 blocks=struct.unpack_from('<I',prefix,1028)[0]
 features=struct.unpack_from('<I',prefix,1120)[0]
 if features&0x80:
  blocks+=struct.unpack_from('<I',prefix,1360)[0]<<32
 if log_block_size>6 or not blocks or blocks*(1024<<log_block_size)>size:
  raise ValueError('ext4 파일시스템 크기가 이미지 범위를 벗어납니다.')
 return size


def run_install(args):
 backup=args.backup_dir.resolve();image=args.image.resolve();vbmeta=args.vbmeta.resolve()
 if not args.erase_userdata:raise ValueError('Userdata erasure authorization required')
 if not re.fullmatch(r'[A-Za-z0-9_.:-]{1,128}',args.serial):raise ValueError('Invalid serial')
 custom=getattr(args,'custom_image',False)
 if custom:
  image_size=read_custom_image_size(image)
  image_hash=sha(image)
 else:
  if image.stat().st_size!=IMAGE_SIZE or sha(image)!=IMAGE_HASH:raise ValueError('Unverified LineageOS image')
  image_size,image_hash=IMAGE_SIZE,IMAGE_HASH
 print(f'GSI: {image.name} / 설치 크기 {image_size:,}바이트 / SHA-256 {image_hash}',flush=True)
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
 state={'serial':args.serial,'stage':'preflight','android_boot_confirmed':False,
        'image_name':image.name,'image_sha256':image_hash,'image_install_bytes':image_size,'custom_image':custom}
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
               system_a_growth_bytes=max(0,image_size-current_size))
  if super_size!=backed_up_super_size:
   raise ValueError(f'super 크기가 순정 백업과 다릅니다. 백업 {backed_up_super_size:,}바이트, 기기 {super_size:,}바이트.')
  if current_size>=super_size or image_size>=super_size:
   raise ValueError('super 크기로 system_a 또는 설치 이미지를 수용할 수 없습니다.')
  if current_size<image_size:
   print(f'system_a {current_size:,}바이트 → {image_size:,}바이트. Fastbootd에 {image_size-current_size:,}바이트 추가 할당을 요청합니다.',flush=True)
   save('resizing-system')
   # Fastbootd checks the current group quota and free extents before writing its metadata.
   run('resize-logical-partition','system_a',str(image_size))
   readback=partition_size('system_a')
   if readback!=image_size:
    raise RuntimeError(f'system_a 리사이즈 검증 실패. 요청 {image_size:,}바이트, 실제 {readback:,}바이트.')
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
 p.add_argument('--custom-image',action='store_true',help='Allow the explicitly selected ARM64 A/B EXT4 Android GSI')
 p.add_argument('--fastboot',type=Path);p.add_argument('--erase-userdata',action='store_true',required=True)
 run_install(p.parse_args())
if __name__=='__main__':main()
