#!/usr/bin/env python3
"""Deploy XYQEN Go APK download host: Pages project xyqen-go -> go.xyqen.com.
Adapted from xyqen-website/deploy-pages.py (proven direct-upload flow).
APK served with application/vnd.android.package-archive + attachment
disposition via _headers so tapping the link launches the installer."""
import base64, hashlib, json, mimetypes, os, shutil, subprocess, sys
ACCOUNT_ID="REDACTED"; PROJECT="xyqen-go"
HERE=os.path.dirname(os.path.abspath(__file__)); DIST=os.path.join(HERE,"dist")
JWT_FILE="/tmp/xyqen-go-pages-jwt"; API="https://api.cloudflare.com/client/v4"
APK=os.path.expanduser("~/workspace/your_files/xyqen-go.apk")

def prepare():
    data=open(APK,"rb").read(); sha=hashlib.sha256(data).hexdigest()
    shutil.rmtree(DIST,ignore_errors=True); os.makedirs(DIST)
    shutil.copy(APK,os.path.join(DIST,"xyqen-go.apk"))
    shutil.copy(APK,os.path.join(DIST,"xyqen-go-v44.apk"))
    web_src=os.path.join(os.path.dirname(HERE),"web")
    web_dst=os.path.join(DIST,"web"); os.makedirs(web_dst)
    for f in ("index.html","crypto.js","unitree.js","governor.js","relay.js","perception.js","twin.js","autonomy.js","manifest.webmanifest","xyqen-go-web.html"):
        shutil.copy(os.path.join(web_src,f),os.path.join(web_dst,f))
    page=f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>XYQEN Go v4.4 - Android download</title>
<style>body{{background:#000;color:#f5f5f5;font-family:system-ui,sans-serif;margin:0;padding:32px 20px}}
main{{max-width:520px;margin:auto}}h1{{font-size:32px;margin:0 0 8px}}p{{color:#b5b5b5;line-height:1.5}}
a.btn{{display:block;text-align:center;background:#ffb300;color:#000;font-weight:700;font-size:18px;
padding:18px;border-radius:14px;text-decoration:none;margin:24px 0}}
code{{word-break:break-all;color:#7dd3fc;font-size:12px}}.warn{{color:#ffb300}}</style></head>
<body><main><h1>XYQEN Go</h1><p>Patrol OS companion for Go2 Air - v4.4 (code 44) fw V1.1.15/data2=3 ready, dog IP 192.168.12.56 preset, Guided setup Fetch key from Unitree (type your Unitree login in the app, no laptop; password never stored/logged, key Keystore-saved masked only).</p>
<p><b>ARM/DISARM:</b> one big toggle replaces the dead-man. ARM needs a validated robot link; DISARM (or E-STOP, or link loss) stops everything instantly. Drive tab: dual joysticks, speed presets, posture buttons, STOP on every screen, capped 0.6 m/s / 0.8 rad/s.</p>
<p><b>Twin Relay:</b> start the relay in the app or web app, then <b>Tell Twin this code</b> - Twin sees live telemetry (armed, LiDAR nearest/sectors/fps, autonomy state) and can send arm/disarm/explore/stop/move (motion needs ARMED; arm starts autonomous explore). Relay alone never moves the dog.</p>
<p><b>Twin Relay (v4.4):</b> big Twin Relay card right on Home and Autopilot - tap Start Twin Relay, send Twin the 6-digit code, Twin joins and explores when ARMED.</p>
<p><b>Headlight + LED colors:</b> View tab Headlight card - Off/Low/Med/High/Max + brightness slider, face LED white/red/yellow/green/cyan/blue/purple + flash, saved and re-applied on connect, no ARM needed. Web app has the same controls.</p>
<p><b>LiDAR camera + night vision:</b> live binary voxel frames decoded into a depth-colored camera angle (chase / dog POV / orbit / top-down, near hot far cool; fps/points/nearest; SIM labeled when no live frames), night-vision video filter (auto/on + gain, green IR-style - camera filter only, no IR light). v4.4 adds photo capture, point-cloud (.ply) export, autopilot map with tap-to-add route, simulator with people/animals, saved preferences. Web app (not redesigned in v4.0) keeps owner-only face match + object recognition from a loaded model.</p>
<p><b>Autonomous explore:</b> ARMED + Twin relay connected (or local Explore) explores a controlled area with live LiDAR collision avoidance (stop bubble, turn to open sector, occupancy learning), hard nonviolence (yield/retreat, never chase or contact), geofence + 10-min limit, battery/link-loss stop. Untested on the real dog - supervise the first run, clear area. - {len(data)} bytes</p>
<a class="btn" href="/xyqen-go-v44.apk">Download APK v4.4</a>\n<a class="btn" href="/web/" style="background:#1c1c1c;color:#ffb300;border:1px solid #ffb300">Open Web App (Twin Relay + perception + browser control)</a>
<p>Tap download, then open the file. Allow "install unknown apps" for your browser
if asked. Play Protect: More details -&gt; Install anyway. v4.4 installs
side-by-side with old versions - no uninstall needed. Delete old XYQEN Go
icons after, keep the one that says v4.4.</p>
<p class="warn">Live LiDAR decode, drive and autonomous explore unproven on the real Air until a supervised test, owner present.
Real WebRTC gated motion. Same Wi-Fi as dog, close official app. Cloud calls only when you start Twin Relay, tap the Unitree key fetch, or tap Recognize objects in the web app (model download). No OTA.</p>
<p>SHA-256<br><code>{sha}</code></p></main></body></html>"""
    open(os.path.join(DIST,"index.html"),"w").write(page)
    open(os.path.join(DIST,"_headers"),"w").write(
        "/xyqen-go.apk\n"
        "  Content-Type: application/vnd.android.package-archive\n"
        "  Content-Disposition: attachment; filename=\"xyqen-go.apk\"\n"
        "  Cache-Control: no-store\n"
        "  X-Content-Type-Options: nosniff\n"
        "/xyqen-go-v44.apk\n"
        "  Content-Type: application/vnd.android.package-archive\n"
        "  Content-Disposition: attachment; filename=\"xyqen-go-v44.apk\"\n"
        "  Cache-Control: no-store\n"
        "  X-Content-Type-Options: nosniff\n"
        "/\n  Cache-Control: no-store\n"
        "/web/*\n  Cache-Control: no-store\n")
    open(os.path.join(DIST,"_redirects"),"w").write("/download /xyqen-go.apk 302\n")
    print("prepared",len(data),"bytes sha256",sha)
    return sha

def manifest():
    out={}
    for root,_,files in os.walk(DIST):
        for f in files:
            if f in ("_headers","_redirects"): continue
            p=os.path.join(root,f)
            rel="/"+os.path.relpath(p,DIST).replace(os.sep,"/")
            out[rel]=hashlib.md5(open(p,"rb").read()).hexdigest()
    return out

def execute(code,quiet=False):
    args={"account_id":ACCOUNT_ID,"code":code}
    r=subprocess.run(["/opt/hatch/bin/cloudflare","execute","--arguments-json",json.dumps(args)],
                     capture_output=True,text=True,timeout=600)
    if not quiet: print(r.stdout[:3000])
    if r.stderr.strip(): print(r.stderr[:1000],file=sys.stderr)
    return r

def unwrap(r):
    data=json.loads(r.stdout); res=data.get("result") or data
    if not isinstance(res,dict) or "upload_token" not in res:
        c=data.get("content")
        if isinstance(c,list) and c and isinstance(c[0],dict):
            try: res=json.loads(c[0]["text"])
            except Exception: pass
    return res

def create_and_token():
    js=f'''
async () => {{
  let created = false;
  try {{
    await cloudflare.request({{method:"GET", path:"/accounts/"+accountId+"/pages/projects/{PROJECT}"}});
  }} catch(e) {{
    await cloudflare.request({{method:"POST", path:"/accounts/"+accountId+"/pages/projects",
      body:{{name:"{PROJECT}", production_branch:"main"}}}});
    created = true;
  }}
  const token = await cloudflare.request({{method:"GET",
    path:"/accounts/"+accountId+"/pages/projects/{PROJECT}/upload-token"}});
  return {{created, upload_token: token.result}};
}}'''
    r=execute(js,quiet=True)
    if r.returncode!=0: print(r.stdout[:2000]); return 1
    res=unwrap(r); tok=res.get("upload_token") or {}; jwt=tok.get("jwt","")
    print("project created:",res.get("created"))
    if not jwt: print("no jwt",json.dumps(res)[:500]); return 1
    open(JWT_FILE,"w").write(jwt); os.chmod(JWT_FILE,0o600)
    print("jwt saved (not printed)"); return 0

def curl(args,data=None):
    r=subprocess.run(["curl","-s","-S"]+args,input=data,capture_output=True,text=True,timeout=600)
    if r.returncode!=0: print("curl fail",r.stderr[:500]); sys.exit(1)
    return r.stdout

def upload():
    jwt=open(JWT_FILE).read().strip(); man=manifest(); hashes=sorted(set(man.values()))
    missing=json.loads(curl(["-X","POST",f"{API}/pages/assets/check-missing",
        "-H",f"Authorization: Bearer {jwt}","-H","Content-Type: application/json",
        "--data",json.dumps({"hashes":hashes})])).get("result") or []
    print("files",len(man),"missing",len(missing))
    h2p={}
    for path,h in man.items(): h2p.setdefault(h,path)
    for h in missing:
        rel=h2p[h]; data=open(os.path.join(DIST,rel.lstrip("/")),"rb").read()
        ctype="application/vnd.android.package-archive" if rel.endswith(".apk") else (mimetypes.guess_type(rel)[0] or "application/octet-stream")
        payload=[{"key":h,"value":base64.b64encode(data).decode(),
                  "metadata":{"contentType":ctype},"base64":True}]
        tmp="/tmp/xyqen-go-payload.json"; open(tmp,"w").write(json.dumps(payload))
        out=curl(["-X","POST",f"{API}/pages/assets/upload","-H",f"Authorization: Bearer {jwt}",
                  "-H","Content-Type: application/json","--data",f"@{tmp}"])
        if not json.loads(out).get("success",True): print("upload fail",out[:500]); return 1
        print("uploaded",rel,ctype)
    up=curl(["-X","POST",f"{API}/pages/assets/upsert-hashes","-H",f"Authorization: Bearer {jwt}",
             "-H","Content-Type: application/json","--data",json.dumps({"hashes":hashes})])
    print("upsert",up[:200]); os.remove(JWT_FILE); return 0

def deploy():
    man=manifest()
    headers=open(os.path.join(DIST,"_headers")).read()
    redirects=open(os.path.join(DIST,"_redirects")).read()
    js=f'''
async () => {{
  const form = new FormData();
  form.append("manifest", JSON.stringify({json.dumps(man)}));
  form.append("_headers", new Blob([{json.dumps(headers)}], {{"type":"text/plain"}}), "_headers");
  form.append("_redirects", new Blob([{json.dumps(redirects)}], {{"type":"text/plain"}}), "_redirects");
  form.append("branch", "main");
  const dep = await cloudflare.request({{method:"POST",
    path:"/accounts/"+accountId+"/pages/projects/{PROJECT}/deployments", body:form}});
  let domain = "exists-or-added";
  try {{
    const d = await cloudflare.request({{method:"POST",
      path:"/accounts/"+accountId+"/pages/projects/{PROJECT}/domains",
      body:{{name:"go.xyqen.com"}}}});
    domain = d.result && d.result.status;
  }} catch(e) {{ domain = "domain-add: " + e.message; }}
  return {{deployment: dep.result && dep.result.url, stage: dep.result && dep.result.latest_stage, domain}};
}}'''
    r=execute(js); return r.returncode

if __name__=="__main__":
    prepare()
    for step in (create_and_token,upload,deploy):
        rc=step()
        if rc: sys.exit(rc)
    print("DONE")
