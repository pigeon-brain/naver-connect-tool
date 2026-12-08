import ast,contextlib,io,json,tempfile,unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
import connect
import os_install
import preflight
class GuardTests(unittest.TestCase):
 def test_sector_guard(self):
  source=Path(__file__).with_name('mtk_unlock.py').read_text(encoding='utf-8-sig')
  node=next(n for n in ast.walk(ast.parse(source)) if isinstance(n,ast.FunctionDef) and n.name=='guarded_write')
  code=ast.get_source_segment(source,node)
  wrapper='def factory():\n    write_count=0\n'+''.join('    '+line+'\n' for line in code.splitlines())+'    return guarded_write\n'
  scope={'part':{'offset':4096},'candidate':bytes(512),'state':{},'save':lambda _:None,'write_original':lambda **kw:True}
  exec(wrapper,scope)
  valid=dict(addr=4096,length=512,filename='',parttype='user',wdata=bytes(512))
  guard=scope['factory']();self.assertTrue(guard(**valid))
  with self.assertRaises(RuntimeError):guard(**valid)
  for k,v in [('addr',0),('length',8388608),('parttype','rpmb'),('filename','bad.bin'),('wdata',b'bad')]:
   with self.subTest(k=k),self.assertRaises(RuntimeError):scope['factory']()(**dict(valid,**{k:v}))
 def install_case(self,fail=False,wrong_hash=False,system_size=1679482880):
  with tempfile.TemporaryDirectory() as directory:
   root=Path(directory);(root/'user.bin').write_bytes(b'V'*512);(root/'vbmeta.bin').write_bytes(b'V'*512);(root/'system.img').write_bytes(b'S'*512)
   (root/'session-status.json').write_text(json.dumps({'partitions':[{'name':'vbmeta_a','sector':0,'sectors':1}]}))
   args=SimpleNamespace(backup_dir=root,image=root/'system.img',vbmeta=root/'vbmeta.bin',erase_userdata=True,serial='TEST',fastboot=None)
   calls=[];mode=['yes'];size=[hex(system_size)]
   def variable(fb,serial,name):return {'unlocked':'yes','current-slot':'a','is-userspace':mode[0],'snapshot-update-status':'none','is-logical:system_a':'yes','partition-size:system_a':size[0],'partition-size:super':'0x240000000'}[name]
   def execute(cmd,**kwargs):
    action=cmd[3:];calls.append(action)
    if action[0]=='resize-logical-partition':size[0]=hex(512)
    if action==['reboot','bootloader']:mode[0]='no'
    failed=fail and 'system_a' in action and 'flash' in action
    return SimpleNamespace(returncode=1 if failed else 0,stdout='',stderr='FAIL' if failed else 'OKAY')
   with patch.object(os_install,'__file__',str(root/'os_install.py')),patch.object(os_install,'IMAGE_SIZE',512),patch.object(os_install,'sha',return_value='bad' if wrong_hash else os_install.IMAGE_HASH),patch.object(os_install,'load_stock_records',return_value={}),patch.object(os_install,'verify_entries'),patch.object(os_install,'fastboot_path',return_value='fastboot'),patch.object(os_install,'list_fastboot',return_value=['TEST']),patch.object(os_install,'getvar',side_effect=variable),patch.object(os_install.subprocess,'run',side_effect=execute),contextlib.redirect_stdout(io.StringIO()):
    if system_size!=os_install.STOCK_SYSTEM_A_SIZE:
     with self.assertRaisesRegex(ValueError, r'system_a.*1,479,482,880.*-200,000,000'):os_install.run_install(args)
    elif fail or wrong_hash:
     with self.assertRaises((RuntimeError,ValueError)):os_install.run_install(args)
    else:os_install.run_install(args)
   return calls
 def test_install_order(self):
  calls=self.install_case();self.assertEqual([c[0] for c in calls],['resize-logical-partition','-S','format:f2fs','reboot','--disable-verity','reboot'])
 def test_flash_failure_stops_format(self):self.assertFalse(any(c[0]=='format:f2fs' for c in self.install_case(fail=True)))
 def test_bad_hash_no_device_calls(self):self.assertEqual(self.install_case(wrong_hash=True),[])
 def test_nonstandard_system_size_does_not_write(self):
  self.assertEqual(self.install_case(system_size=1479482880),[])
 def test_backup_preflight_handles_missing_driver_service(self):
  rows=[{'id':r'USB\VID_0E8D&PID_2000\TEST','service':None},
        {'id':r'USB\VID_0E8D&PID_0003\TEST','service':'WinUSB','status':'OK'}]
  with patch.object(preflight.sys,'platform','win32'),patch.object(preflight.subprocess,'CREATE_NO_WINDOW',0,create=True),patch('connect.fastboot_path',return_value='fastboot'),patch.object(preflight.subprocess,'run',return_value=SimpleNamespace(stdout=json.dumps(rows),returncode=0)):
   checks={check.label:check for check in preflight.inspect({'serial':'TEST'},'all')}
  self.assertFalse(checks['USB 0E8D:2000'].ok)
  self.assertTrue(checks['USB 0E8D:2000'].blocking)
  self.assertTrue(checks['USB 0E8D:0003'].ok)
 def test_201c_preflight_uses_staged_driver_until_device_is_present(self):
  row={'id':r'USB\VID_0E8D&PID_201C\TEST','service':None,'present':False}
  with tempfile.TemporaryDirectory() as directory:
   inf=Path(directory)/'INF'
   inf.mkdir()
   package=inf/'oem1.inf'
   driver='AddService=WinUSB,0x00000002,Install\nDeviceID="VID_0E8D&PID_201C"\nD=Install,USB\\%DeviceID%\n'
   (inf/'oem2.inf').write_text(driver.replace('PID_201C','PID_2000'),encoding='utf-8')
   for guid,present,expected in [
       ('',False,False),
       ('{F72FE0D4-CBCB-407D-8814-9ED673D0DD6B}',False,True),
       ('{F72FE0D4-CBCB-407D-8814-9ED673D0DD6B}',True,False)]:
    with self.subTest(guid=guid,present=present):
     package.write_text(driver+guid,encoding='utf-16')
     row['present']=present
     with patch.dict('os.environ',{'WINDIR':directory}),patch.object(preflight.sys,'platform','win32'),patch.object(preflight.subprocess,'CREATE_NO_WINDOW',0,create=True),patch('connect.fastboot_path',return_value='fastboot'),patch.object(preflight.subprocess,'run',return_value=SimpleNamespace(stdout=json.dumps([row] if present else []),returncode=0)):
      checks={check.label:check for check in preflight.inspect({'serial':'TEST'},'all')}
     self.assertEqual(checks['USB 0E8D:201C'].ok,expected)
     self.assertTrue(checks['USB 0E8D:2000'].ok)
     self.assertIn('대기 중',checks['USB 0E8D:2000'].detail)
 def test_existing_fastboot_does_not_send_a_transition(self):
  with patch.object(connect,'list_fastboot',return_value=['TEST']),patch.object(connect,'report_fastboot') as verify,patch.object(connect,'request_fastboot') as transition:
   connect.enter_fastboot('fastboot','TEST',None,1)
   verify.assert_called_once_with('fastboot','TEST',mode_only=True)
   with self.assertRaises(RuntimeError):
    connect.enter_fastboot('fastboot','OTHER',None,1)
   transition.assert_not_called()
 def test_fastboot_timeout_distinguishes_windows_and_driver_states(self):
  device_id=r'USB\VID_0E8D&PID_201C\TEST'
  cases=[
      ([], '보이지 않습니다'),
      ([{'Id':device_id,'Driver':None,'Status':'Error'}], '정상 연결되지 않았습니다'),
      ([{'Id':device_id,'Driver':'WinUSB','Status':'OK'}], '목록은 비어 있습니다')]
  for rows,expected in cases:
   with self.subTest(expected=expected),patch.object(connect.sys,'platform','win32'),patch.object(connect,'usb_driver_rows',return_value=rows):
    self.assertIn(expected,connect.fastboot_timeout_detail())
if __name__=='__main__':unittest.main()
