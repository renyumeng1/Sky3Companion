"""Sky 3rd PC, conservative reserve catch-up. Never rewrite a player's slot."""
from pathlib import Path
from struct import unpack_from as read,pack_into as put
import os,time,sys
root=Path(__file__).resolve().parent
table=(root/'status.bin').read_bytes()
def base(i,lv):
 vals=read('<11H',table,read('<H',table,2*i)[0]+22*(lv-3))
 if vals[0]!=lv:raise ValueError('growth table')
 return vals
def row(i):return 0x1f48c+i*60
def party(b):
 if len(b)!=184176:raise ValueError('size')
 team=read('<16I',b,0x1f42c)
 ids=[i for i in team if i!=255]
 if not ids or len(ids)!=len(set(ids)) or max(ids)>15:raise ValueError('party')
 for i in range(16):
  if read('<H',b,row(i)+56)[0]!=i:raise ValueError('id')
 return set(ids)
def level(b,i):
 lv=read('<H',b,row(i))[0]
 xp=read('<I',b,row(i)+20)[0]
 if not 90<=lv<=149 or not 10*lv**2<=xp<10*(lv+1)**2:raise ValueError('level')
 return lv
def sync(src,known):
 active=party(src)
 goal=max(level(src,i) for i in active)
 out=bytearray(src)
 changed=[]
 for i in sorted((known-active)&set(range(16))):
  o=row(i)
  gear=read('<5H',src,0x1fc0c+10*i)
  if gear[0] in (0,1000,65535) or not any(gear[1:3]):continue
  lv=level(src,i)
  if goal<=lv:continue
  old,new=base(i,lv),base(i,goal)
  hp=read('<II',src,o+4)
  if max(hp)<old[1]//2:continue
  put('<H',out,o,goal)
  put('<I',out,o+20,10*goal**2)
  for j,h in enumerate(hp):
   if h:put('<I',out,o+4+j*4,h+new[1]-old[1])
  for j,v in enumerate(read('<8H',src,o+24)):
   n=v+new[3+j]-old[3+j]
   if not 0<=n<=65535:raise ValueError('stat')
   put('<H',out,o+24+2*j,n)
  changed.append(i)
 return bytes(out),changed
def process(folder,history):
 files=sorted(folder.glob('SVDAT[0-9][0-9][0-9].SAV'),key=lambda f:f.stat().st_mtime_ns)
 files=[f for f in files if f.name!='SVDAT099.SAV']
 if not files:return
 known=set(map(int,history.read_text().split())) if history.exists() else set()
 for f in files:
  raw=f.read_bytes()
  known.update(party(raw))
 history.write_text(' '.join(map(str,sorted(known))))
 out,changed=sync(raw,known)
 if not changed:return
 dest=folder/'SVDAT099.SAV'
 if dest.exists() or files[-1].read_bytes()!=raw:return
 with dest.open('xb') as stream:stream.write(out)
 return changed
if __name__=='__main__':
 folder=Path.home()/'.local/share/Steam/userdata/USER_ID/251150/remote/TC'
 history=root/'seen-USER_ID'
 started=time.time_ns()
 prev=None
 def current():
  return sorted((f.stat().st_mtime_ns,f.name) for f in folder.glob('SVDAT[0-9][0-9][0-9].SAV') if f.name!='SVDAT099.SAV')
 def running():
  for f in Path('/proc').glob('[0-9]*/comm'):
   try:
    if f.read_bytes().lower().startswith(b'ed6_win3'):return f
   except OSError:pass
 for _ in range(90):
  game=running()
  if game:break
  time.sleep(1)
 while game and game.exists():
  try:
   slots=current()
   if slots and slots!=prev:
    time.sleep(1)
    if slots!=current():continue
    prev=slots
    if slots[-1][0]<started:
     if not history.exists():history.write_text(' '.join(map(str,party((folder/slots[-1][1]).read_bytes()))))
     result='waiting for new save'
    else:result=process(folder,history)
    (root/'reserve.log').write_text(str(result or 'no new copy'))
  except (OSError,ValueError) as exc:(root/'reserve.log').write_text(str(exc))
  time.sleep(4)
