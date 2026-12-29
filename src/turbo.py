from pathlib import Path
import os,sys,time,select,subprocess,signal,fcntl
from evdev import UInput,InputDevice,list_devices,ecodes as e
root=Path(__file__).resolve().parent
lock=open(root/'active.lock','a')
try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
except BlockingIOError:sys.exit()
def active():
 try:
  r=subprocess.run(['xprop','-root','GAMESCOPE_FOCUSED_APP'],env={**os.environ,'DISPLAY':':0'},capture_output=True,timeout=1)
  return r.stdout.strip().endswith(b'= 436670')
 except subprocess.TimeoutExpired:return False
def stop(*_):raise SystemExit
signal.signal(signal.SIGTERM,stop)
def game():
 for f in Path('/proc').glob('[0-9]*/comm'):
  try:
   if f.read_bytes().lower().startswith(b'ed6_win3'):return f
  except OSError:pass
def watch(out):
 hud=None
 devs={}
 held=set()
 engaged=pressed=shown=rt=False
 deadline=time.monotonic()+90
 running=None
 def update(value):
  nonlocal shown,hud
  if hud and hud.poll() is not None:hud=None;shown=False
  if value==shown:return
  if value and not hud:
   hud=subprocess.Popen([sys.executable,'-B',str(root/'badge.py')],stdin=subprocess.PIPE)
  try:
   hud.stdin.write(b'1\n' if value else b'0\n');hud.stdin.flush()
   shown=value
   if not value:
    hud.stdin.close()
    hud=None
  except BrokenPipeError:shown=False
  (root/'state').write_text('on' if shown else 'off')
 try:
  (root/'state').write_text('off')
  while True:
   if not running:
    running=game()
    if not running:
     if time.monotonic()>deadline:return
     time.sleep(.5);continue
   if not running.exists():return
   if len(devs)<2:
    for path in list_devices():
     try:d=InputDevice(path)
     except OSError:continue
     if d.name in ('InputPlumber Keyboard','Microsoft X-Box 360 pad 0') and d.name not in devs:
      devs[d.name]=d
      if 'pad' in d.name:rt=d.absinfo(e.ABS_RZ).value>=128
     else:d.close()
   previous=engaged
   for d in select.select(list(devs.values()),[],[],.35)[0]:
    try:
     for ev in d.read():
      if 'pad' in d.name:
       if ev.type==e.EV_ABS and ev.code==e.ABS_RZ:
        now=ev.value>=128
        if now!=rt:rt=now and active()
      elif ev.type==e.EV_KEY and ev.code in (e.KEY_H,e.KEY_A,e.KEY_G) and ev.value!=2:
       if ev.value:held.add(ev.code)
       else:held.discard(ev.code)
       both=e.KEY_H in held or {e.KEY_A,e.KEY_G}<=held
       if both and not pressed and active():engaged=not engaged
       pressed=both
    except OSError:
     held.clear();devs.pop(d.name);d.close();engaged=pressed=rt=False
   if (engaged or rt) and time.monotonic()>=check[0]:
    check[0]=time.monotonic()+.3
    if not active():engaged=rt=False
   if previous!=engaged:
    out.write(e.EV_KEY,e.KEY_T,int(engaged));out.syn()
   update(engaged or rt)
 finally:
  out.write(e.EV_KEY,e.KEY_T,0);out.syn()
  if hud:hud.stdin.close()
  for d in devs.values():d.close()
  (root/'state').write_text('off')
check=[0]
with UInput({e.EV_KEY:[e.KEY_T,e.KEY_SPACE,e.KEY_ENTER,*range(e.KEY_Q,e.KEY_P+1),*range(e.KEY_A,e.KEY_L+1)]},name='Sky3 Turbo') as out:
    watch(out)
