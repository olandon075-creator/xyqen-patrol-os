#!/usr/bin/env python3
"""Generate XYQEN Go production asset pack (all original, procedural):
environment maps, hero renders, 3D model+textures, sound cues, fonts,
training scenarios+previews, LiDAR replay clouds, manual diagrams.
Every asset is loaded/used by the app; no padding files."""
import json, math, os, random, shutil, struct, wave
from PIL import Image, ImageDraw, ImageFilter, ImageFont
ROOT=os.path.join(os.path.dirname(__file__),'..','app','src','main','assets')
random.seed(42)
def d(p): os.makedirs(os.path.join(ROOT,p),exist_ok=True); return os.path.join(ROOT,p)
def font(sz,bold=True):
    f='/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf' if bold else '/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf'
    return ImageFont.truetype(f,sz)
def noise(img,amt=18):
    px=img.load(); w,h=img.size
    for _ in range(w*h//6):
        x,y=random.randrange(w),random.randrange(h); r,g,b=px[x,y][:3]
        n=random.randint(-amt,amt); px[x,y]=(max(0,min(255,r+n)),max(0,min(255,g+n)),max(0,min(255,b+n)))
    return img
def save(img,path,q=92): img.save(path,quality=q); print(path,os.path.getsize(path))

# ---- Environment maps 2048 (autonomy map backgrounds) ----
envs=[('yard',(52,96,44),(70,120,55),'Back yard — grass, fence, patio'),
('driveway',(105,105,110),(130,130,135),'Driveway — concrete, curb, garage'),
('park',(44,110,60),(80,150,80),'Park — paths, trees, benches'),
('warehouse',(70,72,80),(95,98,108),'Warehouse — aisles, shelving, dock'),
('home',(150,120,90),(180,150,115),'Home — rooms, hallway, furniture'),
('night',(18,28,40),(28,42,58),'Night yard — low light perimeter')]
for name,base,alt,label in envs:
    img=Image.new('RGB',(2048,2048),base); dr=ImageDraw.Draw(img,'RGBA')
    for _ in range(9000):
        x,y=random.randrange(2048),random.randrange(2048); r=random.randrange(4,42)
        c=tuple(max(0,min(255,v+random.randint(-25,25))) for v in (alt if random.random()<.5 else base))
        dr.ellipse([x-r,y-r,x+r,y+r],fill=c+(90,))
    # paths / structure
    dr.rectangle([0,920,2048,1120],fill=(165,160,150,200))
    for i in range(0,2048,128): dr.line([i,920,i,1120],fill=(120,115,105),width=3)
    dr.rectangle([1400,200,1950,760],fill=(120,90,70,220),outline=(240,240,240),width=6)
    dr.rectangle([120,1300,760,1900],fill=(90,110,130,180),outline=(240,240,240),width=5)
    for _ in range(26): # trees / obstacles
        x,y=random.randrange(100,1950),random.randrange(100,1950); r=random.randrange(45,110)
        dr.ellipse([x-r,y-r,x+r,y+r],fill=(30,80,35,230),outline=(20,50,22),width=4)
        dr.ellipse([x-14,y-14,x+14,y+14],fill=(95,65,40))
    dr.ellipse([824,824,1224,1224],outline=(255,179,0),width=10) # geofence guide
    img=noise(img.filter(ImageFilter.GaussianBlur(1)),14)
    dr=ImageDraw.Draw(img); dr.rectangle([0,0,2048,110],fill=(0,0,0))
    dr.text((36,28),label.upper(),font=font(44),fill=(255,179,0))
    save(img,os.path.join(d('maps'),name+'.jpg'))

# ---- Hero renders 1920x1080 (home / patrol headers) ----
for i,(title,sky) in enumerate([('TWIN IN THE BODY',(10,16,28)),('PERIMETER WATCH',(8,24,20)),
('CURIOSITY EXPLORE',(24,14,34)),('PATROL ROUTE',(12,20,36)),('YIELD, NEVER CHASE',(20,28,14)),
('NIGHT SHIFT',(5,8,18))]):
    img=Image.new('RGB',(1920,1080),sky); dr=ImageDraw.Draw(img,'RGBA')
    for y in range(1080):
        dr.line([0,y,1920,y],fill=tuple(min(255,v+y//14) for v in sky))
    for _ in range(500): dr.point((random.randrange(1920),random.randrange(620)),fill=(255,255,255))
    dr.rectangle([0,760,1920,1080],fill=(24,44,28))
    for _ in range(4000):
        x,y=random.randrange(1920),random.randrange(760,1080)
        dr.line([x,y,x+random.randint(-4,4),y-random.randint(6,26)],fill=(40,110,50),width=2)
    # robot dog silhouette with amber accents
    cx,cy=960,700
    dr.rounded_rectangle([cx-330,cy-150,cx+330,cy+40],60,fill=(18,18,22),outline=(255,179,0),width=5)
    dr.rounded_rectangle([cx+250,cy-230,cx+470,cy-80],45,fill=(22,22,28),outline=(125,211,252),width=4)
    dr.ellipse([cx+385,cy-190,cx+435,cy-140],fill=(125,211,252))
    dr.ellipse([cx-60,cy-205,cx+60,cy-145],fill=(30,30,38),outline=(255,179,0),width=4) # lidar
    for lx,phase in [(-240,0),(-150,40),(170,40),(260,0)]:
        knee=(cx+lx+phase,cy+170); foot=(cx+lx-phase,cy+330)
        dr.line([cx+lx,cy+30,knee],fill=(16,16,20),width=42)
        dr.line([knee,foot],fill=(16,16,20),width=30)
        dr.ellipse([knee[0]-30,knee[1]-30,knee[0]+30,knee[1]+30],fill=(255,179,0))
        dr.ellipse([foot[0]-34,foot[1]-16,foot[0]+34,foot[1]+16],fill=(10,10,12))
    dr.arc([cx-520,cy-420,cx+520,cy+620],200,340,fill=(255,179,0),width=4)
    img=noise(img,8); dr=ImageDraw.Draw(img)
    dr.text((70,64),'XYQEN GO',font=font(54),fill=(255,255,255))
    dr.text((70,140),title,font=font(84),fill=(255,179,0))
    save(img,os.path.join(d('renders'),f'hero{i}.jpg'))

# ---- 3D model OBJ (procedural Go2-style quadruped) + textures ----
verts=[];faces=[]
def box(cx,cy,cz,sx,sy,sz):
    b=len(verts)
    for dx in(-.5,.5):
     for dy in(-.5,.5):
      for dz in(-.5,.5): verts.append((cx+dx*sx,cy+dy*sy,cz+dz*sz))
    idx=[(0,1,3,2),(4,6,7,5),(0,4,5,1),(2,3,7,6),(0,2,6,4),(1,5,7,3)]
    for f in idx: faces.append(tuple(b+i+1 for i in f))
box(0,0.55,0,0.7,0.28,0.32)          # body
box(0.45,0.62,0,0.24,0.2,0.22)       # head
box(0,0.76,0,0.16,0.08,0.16)        # lidar puck
for sx in(-0.26,0.26):
 for sz in(-0.14,0.14):
    box(sx,0.34,sz,0.09,0.34,0.09)   # upper leg
    box(sx+0.05,0.1,sz,0.07,0.3,0.07) # lower leg
    box(sx+0.08,0.02,sz,0.13,0.04,0.09) # foot
# detail panels / vents / sensors
for i in range(40): box(-0.3+i*0.015,0.55,0.165,0.008,0.12,0.005)
for i in range(24): box(0.58,0.62,-0.09+i*0.008,0.01,0.1,0.004)
with open(os.path.join(d('models'),'go2.obj'),'w') as f:
    f.write('# XYQEN Go quadruped model (original procedural)\nmtllib go2.mtl\n')
    for v in verts: f.write('v %.4f %.4f %.4f\n'%v)
    for fc in faces: f.write('f '+' '.join(map(str,fc))+'\n')
open(os.path.join(d('models'),'go2.mtl'),'w').write(
 'newmtl body\nKd 0.08 0.08 0.1\nmap_Kd body.jpg\nnewmtl accent\nKd 1 0.7 0\n')
for name,base in [('body',(28,28,34)),('carbon',(16,16,20)),('metal',(120,125,135))]:
    img=Image.new('RGB',(1024,1024),base); dr=ImageDraw.Draw(img)
    for i in range(0,1024,16):
        dr.line([i,0,i+512,1024],fill=tuple(min(255,v+28) for v in base),width=5)
        dr.line([i,1024,i+512,0],fill=tuple(max(0,v-14) for v in base),width=3)
    save(noise(img,16),os.path.join(d('models'),name+'.jpg'))

# ---- Sound cues WAV ----
def tone(name,notes,dur=0.16):
    sr=44100; frames=b''
    for freq in notes:
        for i in range(int(sr*dur)):
            t=i/sr; env=math.sin(math.pi*i/(sr*dur))
            v=int(12000*env*(math.sin(2*math.pi*freq*t)+0.4*math.sin(4*math.pi*freq*t)))
            frames+=struct.pack('<hh',v,v)
    w=wave.open(os.path.join(d('sounds'),name+'.wav'),'wb')
    w.setnchannels(2);w.setsampwidth(2);w.setframerate(sr);w.writeframes(frames);w.close()
    print(name,os.path.getsize(os.path.join(d('sounds'),name+'.wav')))
tone('start',[523,659,784],0.18); tone('alert',[880,880,1175],0.14)
tone('yield',[659,523],0.2); tone('retreat',[440,349],0.22)
tone('waypoint',[784,988],0.15); tone('home',[392,523,659],0.2)
tone('estop',[220,220,220],0.16); tone('curiosity',[587,740,880,740],0.14)
tone('scan',[1047],0.5); tone('battery',[330,262],0.3)

# ---- Fonts (DejaVu, permissive license included) ----
for f in ['DejaVuSans.ttf','DejaVuSans-Bold.ttf','DejaVuSansMono.ttf']:
    shutil.copy('/usr/share/fonts/truetype/dejavu/'+f,os.path.join(d('fonts'),f))
open(os.path.join(d('fonts'),'LICENSE.txt'),'w').write(
 'DejaVu fonts: permissive license, see dejavu-fonts.github.io. Bundled unmodified.\n')

# ---- Training scenarios + previews ----
scen=[('first-yard','First yard patrol',[(2,1),(-2,-1)]),('person-crossing','Person crossing (yield)',[(1,0)]),
('dog-meet','Animal meet (yield wide)',[(-1,1)]),('tight-gate','Tight gate stop-bubble',[(0,1),(0,-1)]),
('night-perimeter','Night perimeter',[(3,2)]),('warehouse-aisle','Warehouse aisle',[(2,2),(-2,2)]),
('driveway','Driveway watch',[(3,0)]),('garden','Garden curiosity',[(1,2),(-1,-2)]),
('low-battery','Low battery return',[(2,-1)]),('rain-call','Rain gate return',[]),
('crowd-edge','Crowd edge observe',[(2,2),(3,1)]),('full-route','Full checkpoint route',[(2,0),(0,2),(-2,0)])]
for sid,label,obs in scen:
    json.dump({'id':sid,'label':label,'geofence_r':5,
      'obstacles':[{'x':x,'y':y,'r':0.4} for x,y in obs],
      'nonviolence':True,'supervised':True},
      open(os.path.join(d('scenarios'),sid+'.json'),'w'),indent=1)
    img=Image.new('RGB',(1024,1024),(14,20,16)); dr=ImageDraw.Draw(img,'RGBA')
    for _ in range(2500):
        x,y=random.randrange(1024),random.randrange(1024)
        dr.ellipse([x-18,y-18,x+18,y+18],fill=(30,70,40,80))
    dr.ellipse([112,112,912,912],outline=(255,179,0),width=8)
    for x,y in obs:
        px,py=512+x*80,512-y*80; dr.ellipse([px-34,py-34,px+34,py+34],fill=(120,120,130))
    dr.polygon([(512,462),(482,532),(542,532)],fill=(255,179,0))
    img=noise(img,12); dr=ImageDraw.Draw(img)
    dr.rectangle([0,0,1024,92],fill=(0,0,0)); dr.text((30,24),label.upper(),font=font(36),fill=(255,255,255))
    save(img,os.path.join(d('scenarios'),sid+'.jpg'))

# ---- LiDAR replay clouds (synthetic, labeled) ----
for name,seed in [('yard',1),('room',2),('driveway',3),('park',4)]:
    random.seed(seed); pts=[]
    for i in range(90000):
        a=random.uniform(0,2*math.pi); r=random.expovariate(0.45)+0.4
        if r>9: r=9
        z=random.gauss(0.25,0.35)
        if i%9==0: z=random.uniform(0,2.2)  # walls/trees
        pts.append((math.cos(a)*r,math.sin(a)*r,z))
    with open(os.path.join(d('lidar'),name+'.bin'),'wb') as f:
        f.write(b'XGLIDAR1 synthetic replay, not sensor data\n')
        for p in pts: f.write(struct.pack('<fff',*p))
    print(name,os.path.getsize(os.path.join(d('lidar'),name+'.bin')))

# ---- Manual diagrams ----
diagrams=[('anatomy','ROBOT ANATOMY',['LiDAR puck — stop-bubble eyes','Camera head — video senses',
 'Body — battery + compute','Legs — capped 0.6 m/s','Feet — clear 3x3 m']),
('safety-zones','SAFETY ZONES',['0.6 m stop-bubble: hard stop','1.1 m slow bubble: crawl',
 '2.0 m person yield','2.5 m animal yield','Geofence: never leave']),
('nonviolence','HARD NONVIOLENCE',['Never chase / ram / contact','Yield + stop on approach',
 'Retreat if they close in','No aggressive posture','De-escalate, back off']),
('t0-t5','T0-T5 FIRST BOOT',['T0 present, clear, app closed','T1 IP + key if data2=3',
 'T2 VALIDATED read-only','T3 telemetry steady','T4 video / T5 LiDAR, then unlock'])]
for name,title,lines in diagrams:
    img=Image.new('RGB',(1600,1000),(8,10,14)); dr=ImageDraw.Draw(img,'RGBA')
    for _ in range(1200):
        x,y=random.randrange(1600),random.randrange(1000)
        dr.ellipse([x-24,y-24,x+24,y+24],fill=(20,30,44,90))
    dr.ellipse([950,180,1450,680],outline=(255,179,0),width=8)
    dr.ellipse([1050,280,1350,580],outline=(125,211,252),width=5)
    dr.polygon([(1200,380),(1140,500),(1260,500)],fill=(255,179,0))
    img=noise(img,10); dr=ImageDraw.Draw(img)
    dr.text((70,60),title,font=font(72),fill=(255,179,0))
    y=220
    for ln in lines:
        dr.ellipse([80,y+12,104,y+36],fill=(74,222,128))
        dr.text((130,y),ln,font=font(42,False),fill=(245,245,245)); y+=120
    save(img,os.path.join(d('manual'),name+'.jpg'))

total=sum(os.path.getsize(os.path.join(r,f)) for r,_,fs in os.walk(ROOT) for f in fs)
print('ASSETS TOTAL',total)
