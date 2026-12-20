"""Single window for backup, unlock, Fastboot, GSI installation and Android setup."""
import importlib.util
import json,queue,subprocess,sys,threading,tkinter as tk
from uuid import uuid4
from pathlib import Path
from tkinter import ttk,filedialog,messagebox
from advanced_i18n import Language
from setup_gui import SetupWindow
BASE=Path(__file__).resolve().parent
SETUP_STEPS=('Python','Python 패키지','Platform-Tools')
SETUP_STATUS=BASE/'logs/setup-status.json'
class Workbench:
 def __init__(self,root):
  self.root=root;self.busy=False;self.messages=queue.Queue();self.buttons=[]
  self.language=Language(root,lambda:self.busy or self.android.active)
  language=self.language
  tabs=ttk.Notebook(root);tabs.pack(fill='both',expand=True)
  panel=ttk.Frame(tabs,padding=16);android=ttk.Frame(tabs)
  tabs.add(panel);tabs.add(android)
  self.setup_panel=ttk.Frame(tabs,padding=16)
  tabs.add(self.setup_panel)
  language.bind(lambda:tabs.tab(self.setup_panel,text=language.text('설치')))
  language.bind(lambda:tabs.tab(panel,text=language.text('백업 · 언락 · OS')))
  language.bind(lambda:tabs.tab(android,text=language.text('연결 · 앱 설치')))
  self.tabs=tabs
  self.check_panel=ttk.Frame(tabs,padding=12);tabs.add(self.check_panel)
  language.bind(lambda:tabs.tab(self.check_panel,text=language.text('준비 상태')))
  self.check_tree=ttk.Treeview(self.check_panel,columns=('state','detail'),show='tree headings')
  for column,label in (('#0','항목'),('state','상태'),('detail','필요한 조치')):
   language.bind(lambda c=column,l=label:self.check_tree.heading(c,text=language.text(l)))
  self.check_tree.column('#0',width=205);self.check_tree.column('state',width=70);self.check_tree.column('detail',width=560)
  self.check_tree.pack(fill='both',expand=True)
  self.checks=[]
  self.check_detail=tk.StringVar()
  language.bind(self.translate_checks)
  ttk.Label(self.check_panel,textvariable=self.check_detail,wraplength=850).pack(fill='x',pady=8)
  self.check_tree.bind('<<TreeviewSelect>>',lambda event:self.update_check_detail())
  language.widget(ttk.Label(self.check_panel,wraplength=850),'검사 결과는 로그 폴더의 preflight-latest.json에 저장됩니다. 실패한 항목을 수정한 뒤 다시 검사하세요.').pack(anchor='w',pady=8)
  self.android=SetupWindow(root,android,language);root.geometry('920x740')
  language.bind(lambda:root.title(language.text('네이버 커넥트 도구')))
  panel.columnconfigure(1,weight=1);panel.rowconfigure(11,weight=1)
  self.vars={}
  for row,(key,label) in enumerate([('backup','백업 폴더'),('serial','기기 시리얼'),('image','Android GSI 이미지'),('vbmeta','순정 vbmeta_a')]):
   v=self.vars[key]=tk.StringVar();language.widget(ttk.Label(panel),label).grid(row=row,column=0,sticky='w',pady=5)
   ttk.Entry(panel,textvariable=v).grid(row=row,column=1,sticky='ew')
   if key!='serial':language.widget(ttk.Button(panel,command=lambda k=key:self.choose(k)),'선택').grid(row=row,column=2,padx=6)
  self.custom_image=tk.BooleanVar(value=False)
  language.widget(ttk.Checkbutton(panel,variable=self.custom_image),'다른 GSI').grid(row=2,column=3,padx=5)
  download=language.widget(ttk.Button(panel,command=self.prepare_lineage),'LineageOS 다운로드')
  download.grid(row=2,column=4,padx=(4,0))
  self.buttons.append(download)
  self.install_os=tk.BooleanVar(value=False)
  language.widget(ttk.Checkbutton(panel,variable=self.install_os),'언락 후 OS 설치 포함 — 사용자 데이터 삭제').grid(row=4,column=0,columnspan=2,sticky='w',pady=8)
  b=language.widget(ttk.Button(panel,command=lambda:self.check('all')),'설정 검사');b.grid(row=4,column=2);self.buttons.append(b)
  for row,label,action in [(5,'백업부터 순서대로 실행','all'),(6,'기존 백업 검증','verify'),(7,'기존 백업으로 언락부터 진행','unlock'),(8,'Fastboot 진입','fastboot'),(9,'현재 Fastboot에서 OS 설치','os')]:
   b=language.widget(ttk.Button(panel,command=lambda a=action:self.start(a)),label);b.grid(row=row,column=0,columnspan=5,sticky='ew',pady=3);self.buttons.append(b)
  self.status=tk.StringVar()
  ttk.Label(self.check_panel,textvariable=self.status,wraplength=840).pack(fill='x')
  self.status_message=('대기 중',{})
  language.bind(self.translate_status)
  ttk.Label(panel,textvariable=self.status,wraplength=840).grid(row=10,column=0,columnspan=5,sticky='w',pady=8)
  self.output=tk.Text(panel,height=15,state='disabled',wrap='word');self.output.grid(row=11,column=0,columnspan=5,sticky='nsew')
  language.widget(ttk.Label(panel,wraplength=840),'MT6768/6769 커넥트 전용. 통합 백업·언락·OS 경로는 모의 검증 단계이며 실제 복원은 미검증.').grid(row=12,column=0,columnspan=5,sticky='w',pady=6)
  self.build_setup_panel()
  root.protocol('WM_DELETE_WINDOW',self.close);root.after(100,self.drain)
  # External APKs and their manifest must be selected explicitly.
 def build_setup_panel(self):
  panel=self.setup_panel
  self.setup_tree=ttk.Treeview(panel,columns=('state',),show='tree headings',height=4)
  self.setup_tree.column('#0',width=530)
  self.setup_tree.column('state',width=200)
  self.setup_tree.pack(fill='x')
  self.setup_state={'status':'waiting','stage':'','detail':''}
  for name in (*SETUP_STEPS,'WinUSB 드라이버'):
   self.setup_tree.insert('','end',iid=name)
  self.setup_detail=tk.StringVar()
  ttk.Label(panel,textvariable=self.setup_detail,wraplength=800).pack(fill='x',pady=(14,8))
  self.setup_progress=ttk.Progressbar(panel,mode='indeterminate')
  self.setup_progress.pack(fill='x',pady=(0,12))
  button=self.language.widget(ttk.Button(panel,command=self.prepare_host_tools),'한 번에 준비')
  button.pack(anchor='e')
  self.buttons.append(button)
  saved=self.read_setup_status()
  if saved.get('status')=='ready' and saved.get('stage')=='완료' and all(
    importlib.util.find_spec(name) for name in ('usb','libusb_package','py7zr')):
   self.setup_state=saved
  else:
   self.tabs.select(panel)
  self.language.bind(self.translate_setup)

 def read_setup_status(self):
  try:
   saved=json.loads(SETUP_STATUS.read_text(encoding='utf-8'))
   return saved if isinstance(saved,dict) else {}
  except (OSError,ValueError):
   return {}

 def translate_setup(self):
  t=self.language.text
  self.setup_tree.heading('#0',text=t('도구'))
  self.setup_tree.heading('state',text=t('상태'))
  stage=self.setup_state['stage']
  status=self.setup_state['status']
  for index,name in enumerate(SETUP_STEPS):
   state='대기'
   if status=='ready':
    state='준비됨'
   elif stage in SETUP_STEPS:
    active=SETUP_STEPS.index(stage)
    if index<active:state='준비됨'
    elif index==active:state='실패' if status=='failed' else '준비 중'
   self.setup_tree.item(name,text=t(name),values=(t(state),))
  self.setup_tree.item('WinUSB 드라이버',text=t('WinUSB 드라이버'),values=(t('기기 작업 시 확인'),))
  self.setup_detail.set(t(self.setup_state['detail'] or '한 번에 준비를 누르면 필요한 도구를 확인하고 설치합니다.'))

 def prepare_host_tools(self):
  if self.busy or self.android.active:return
  self.busy=True
  self.language.sync()
  for button in self.buttons+self.android.buttons:button.state(['disabled'])
  self.setup_state={'status':'running','stage':'Python','detail':'필수 도구를 확인하는 중입니다.'}
  self.translate_setup()
  self.setup_progress.start(12)
  def worker():
   previous=self.read_setup_status()
   command=['powershell.exe','-NoProfile','-NonInteractive','-ExecutionPolicy','Bypass',
            '-File',str(BASE/'scripts/bootstrap.ps1')]
   log=SETUP_STATUS.parent/('tools-'+uuid4().hex+'.log')
   try:
    log.parent.mkdir(exist_ok=True)
    with log.open('xb') as output:
     with subprocess.Popen(command,stdout=output,stderr=subprocess.STDOUT,cwd=BASE,
                           creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0)) as process:
      while True:
       try:
        process.wait(timeout=.25)
       except subprocess.TimeoutExpired:
        latest=self.read_setup_status()
        if latest and latest!=previous:
         self.messages.put(('setup_status',latest))
         previous=latest
        continue
       break
      final=self.read_setup_status()
      if process.returncode==0 and final.get('status')=='ready' and final.get('stage')=='완료':
       self.messages.put(('setup_status',final))
      elif final.get('status')=='failed':
       self.messages.put(('setup_status',final))
      else:
       raise RuntimeError(self.language.text('설치 로그를 확인하세요. {path}',path=log))
   except (OSError,RuntimeError) as exc:
    self.messages.put(('setup_status',{'status':'failed','stage':'Python','detail':str(exc)}))
   finally:
    self.messages.put(('setup_complete',))
  threading.Thread(target=worker,daemon=True).start()

 def prepare_lineage(self):
  if self.busy or self.android.active:return
  self.busy=True
  self.language.sync()
  for button in self.buttons+self.android.buttons:button.state(['disabled'])
  self.set_status('LineageOS 다운로드')
  def worker():
   try:
    from image_download import prepare_image
    if importlib.util.find_spec('py7zr') is None:
     command=['powershell.exe','-NoProfile','-NonInteractive','-ExecutionPolicy','Bypass',
              '-File',str(BASE/'scripts/bootstrap.ps1')]
     with subprocess.Popen(command,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,
                           encoding='utf-8-sig',errors='replace',cwd=BASE,
                           creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0)) as process:
      for line in process.stdout:self.messages.put(line.rstrip())
      if process.wait():raise RuntimeError('압축 해제 도구 설치에 실패했습니다.')
     importlib.invalidate_caches()
    path=prepare_image(self.messages.put)
    self.messages.put(('lineage_image',str(path)))
   except Exception as error:
    self.messages.put(('message','실패 ({detail})',{'detail':str(error)}))
   finally:
    self.messages.put(None)
  threading.Thread(target=worker,daemon=True).start()

 def set_status(self,source,**values):
  self.status_message=(source,values)
  self.translate_status()
 def translate_status(self):
  source,values=self.status_message
  if source=='[{state}] {label} — {detail}':
   values=dict(state=self.language.text(values['state']),label=self.language.text(values['label']),
               detail=self.language.check_detail(values['detail']))
  message=self.language.text(source,**values)
  self.status.set(message if values else message[-220:])
 def update_check_detail(self):
  selection=self.check_tree.selection()
  if selection:self.check_detail.set(self.check_tree.item(selection[0],'values')[1])
  else:self.check_detail.set(self.language.text('항목을 선택하면 필요한 조치가 표시됩니다.'))
 def translate_checks(self):
  for item,c in zip(self.check_tree.get_children(),self.checks):
   self.check_tree.item(item,text=self.language.text(c['label']),values=(
    self.language.text('정상' if c['ok'] else '필요'),self.language.check_detail(c['detail'])))
  self.update_check_detail()
 def choose(self,key):
  value=filedialog.askdirectory(parent=self.root,title=self.language.text('백업 폴더'),mustexist=False) if key=='backup' else filedialog.askopenfilename(parent=self.root,title=self.language.text('파일 선택'),filetypes=[('Android image','*.img')] if key=='image' else [('All files','*')])
  if value:self.vars[key].set(value)
 def close(self):
  if self.busy or self.android.active:messagebox.showwarning(self.language.text('작업 진행 중'),self.language.text('현재 작업이 끝난 뒤 창을 닫아주세요.'),parent=self.root);return
  self.root.destroy()
 def show_checks(self,checks):
  self.messages.put(('checks',[c.as_dict() for c in checks]))
  for c in checks:self.messages.put(('check_message',c.as_dict()))
  logs=BASE/'logs';logs.mkdir(exist_ok=True)
  (logs/'preflight-latest.json').write_text(json.dumps([c.as_dict() for c in checks],ensure_ascii=False,indent=2),encoding='utf-8')
 def check(self,action):
  if self.busy or self.android.active:return
  data={k:v.get().strip() for k,v in self.vars.items()};install=self.install_os.get()
  data['custom_image']=self.custom_image.get()
  self.busy=True
  self.language.sync()
  self.set_status('작업 진행 중')
  for b in self.buttons+self.android.buttons:b.state(['disabled'])
  def worker():
   try:
    from preflight import inspect
    checks=inspect(data,action,install)
    self.show_checks(checks)
    if any(not c.ok and c.blocking for c in checks):
     result='검사 완료. 준비 상태에서 필요한 항목을 확인하세요.'
    else:
     result='설정 검사 통과. ‘백업부터 순서대로 실행’을 누른 뒤 연결 안내를 기다리세요.'
    self.messages.put(('message',result,{}))
   except Exception as exc:self.messages.put(('message','검사 실패: {detail}',{'detail':str(exc)}))
   finally:self.messages.put(None)
  threading.Thread(target=worker,daemon=True).start()
 def start(self,action):
  if self.busy or self.android.active:return
  data={k:v.get().strip() for k,v in self.vars.items()};install=self.install_os.get()
  data['custom_image']=self.custom_image.get()
  if action!='fastboot' and not data['backup']:self.check(action);return
  if action in ('all','unlock','fastboot','os') and not data['serial']:self.check(action);return
  if (action=='os' or install) and not all(data[k] for k in ('image','vbmeta')):self.check(action);return
  if action=='all' and Path(data['backup']).exists():messagebox.showerror(self.language.text('백업 폴더'),self.language.text('덮어쓰지 않도록 새 폴더를 지정하세요.'),parent=self.root);return
  if action in ('all','unlock','os'):
   msg=self.language.text('본인 소유의 네이버 커넥트 한 대만 연결했는지 확인하세요. 백업 검증 실패 시 쓰기는 중지됩니다.')
   if action=='os' or install:msg+='\n'+self.language.text('OS 설치는 사용자 데이터를 삭제합니다. 선택한 백업이 이 기기의 순정 백업이어야 합니다.')
   if (action=='os' or install) and data['custom_image']:
    msg+='\n'+self.language.text('ARM64 A/B용 Android EXT4 GSI인지 확인하세요. 이 이미지의 부팅과 하드웨어 호환성은 아직 확인되지 않았습니다.')
   if not messagebox.askokcancel(self.language.text('작업 확인'),msg,parent=self.root):return
  self.busy=True
  self.language.sync()
  self.set_status('작업 진행 중')
  for b in self.buttons+self.android.buttons:b.state(['disabled'])
  def worker():
   try:
    from preflight import inspect,prepare_usb
    checks=inspect(data,action,install);self.show_checks(checks)
    if prepare_usb(checks,data['serial'],self.messages.put):
     checks=inspect(data,action,install);self.show_checks(checks)
    if any(not c.ok and c.blocking for c in checks):raise RuntimeError('준비 상태 탭의 필요한 항목을 해결한 뒤 다시 실행하세요. 기기 작업은 시작하지 않았습니다.')
    jobs=[]
    if action=='verify':jobs.append(('connect.py',['verify',data['backup']]))
    if action=='all':jobs.append(('mtk_backup.py',['--run','--backup-dir',data['backup']]))
    if action in ('all','unlock'):jobs.append(('mtk_unlock.py',['--execute','--wait-for-cycle','--backup-dir',data['backup']]))
    if action in ('all','unlock','fastboot'):jobs.append(('connect.py',['enter-fastboot','--serial',data['serial'],'--timeout','43200']))
    if action=='os' or (install and action in ('all','unlock')):
     arguments=['--serial',data['serial'],'--backup-dir',data['backup'],'--image',data['image'],'--vbmeta',data['vbmeta'],'--erase-userdata']
     if data['custom_image']:arguments.append('--custom-image')
     jobs.append(('os_install.py',arguments))
    logs=BASE/'logs';logs.mkdir(exist_ok=True)
    import datetime
    with (logs/(datetime.datetime.now().strftime('%Y%m%d-%H%M%S')+'-workflow.log')).open('x',encoding='utf-8') as log:
     completed=[]
     for filename,args in jobs:
      checkpoint={'stage':filename,'status':'running','completed':completed}
      (logs/'workflow-state.json').write_text(json.dumps(checkpoint,indent=2),encoding='utf-8')
      self.messages.put(('message','실행: {filename}',{'filename':filename}))
      process=subprocess.Popen([sys.executable,'-X','utf8','-u',str(BASE/filename),*args],stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,encoding='utf-8',errors='replace',cwd=BASE,creationflags=subprocess.CREATE_NO_WINDOW if sys.platform=='win32' else 0)
      for line in process.stdout:
       log.write(line);log.flush();self.messages.put(line.rstrip())
      code=process.wait()
      if code!=0:
       checkpoint.update(status='failed',exit_code=code)
       (logs/'workflow-state.json').write_text(json.dumps(checkpoint,indent=2),encoding='utf-8')
       self.messages.put(('message','{filename} 실패. 후속 단계는 실행하지 않았습니다. 로그와 현재 기기 상태를 확인하세요. 부분 백업을 삭제하거나 무조건 다시 쓰지 마세요.',{'filename':filename}))
       return
      completed.append(filename)
      checkpoint.update(status='completed',completed=completed)
      (logs/'workflow-state.json').write_text(json.dumps(checkpoint,indent=2),encoding='utf-8')
    self.messages.put('요청한 단계 완료. OS를 설치했다면 초기 설정 완료 후 연결 · 앱 설치 탭을 사용하세요.')
   except Exception as exc:self.messages.put(str(exc))
   finally:self.messages.put(None)
  threading.Thread(target=worker,daemon=True).start()
 def drain(self):
  while not self.messages.empty():
   line=self.messages.get()
   if isinstance(line,tuple) and line[0]=='lineage_image':
    self.vars['image'].set(line[1])
    self.custom_image.set(False)
    self.set_status('LineageOS 준비됨')
    continue
   if isinstance(line,tuple) and line[0]=='setup_status':
    self.setup_state=line[1]
    self.translate_setup()
    continue
   if line==('setup_complete',):
    self.setup_progress.stop()
    line=None
   if isinstance(line,tuple) and line[0]=='checks':
    self.check_tree.delete(*self.check_tree.get_children())
    self.checks=line[1]
    for c in self.checks:self.check_tree.insert('', 'end')
    self.translate_checks()
    if any(not c['ok'] and c['blocking'] for c in line[1]):self.tabs.select(self.check_panel)
    elif self.tabs.select()==str(self.check_panel):self.tabs.select(0)
    continue
   if line is None:
    self.busy=False
    self.language.sync()
    for b in self.buttons+self.android.buttons:b.state(['!disabled'])
    continue
   if isinstance(line,tuple) and line[0]=='message':
    _,source,values=line
    self.set_status(source,**values)
    line=self.language.text(source,**values)
   elif isinstance(line,tuple) and line[0]=='check_message':
    c=line[1]
    state='정상' if c['ok'] else '필요' if c['blocking'] else '안내'
    self.set_status('[{state}] {label} — {detail}',state=state,label=c['label'],detail=c['detail'])
    line=f"[{self.language.text(state)}] {self.language.text(c['label'])} — {self.language.check_detail(c['detail'])}"
   elif line=='waiting':
    self.set_status('연결 도구 대기 중. USB를 먼저 연결하고 전원을 켜세요.')
   elif line=='waiting-for-power-cycle' or 'Preloader 연결 대기' in line or 'Waiting for PreLoader' in line or 'Handshake failed, retrying' in line:
    self.set_status('연결 도구 대기 중. USB와 전원을 분리한 뒤 USB → 전원 순서로 연결하세요.')
   elif self.status_message[0].startswith('연결 도구 대기 중') and (
     not line.strip('. ') or line.endswith('Hint:') or line.startswith(('Power off the phone','For brom mode,','For preloader mode,','If it is already connected and on,'))):
    continue
   else:
    self.set_status(line)
    line=self.language.text(line)
   self.output.configure(state='normal');self.output.insert('end',line+'\n');self.output.see('end');self.output.configure(state='disabled')
  self.root.after(100,self.drain)
if __name__=='__main__':
 root=tk.Tk();Workbench(root);root.mainloop()
