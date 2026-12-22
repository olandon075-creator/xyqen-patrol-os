#!/usr/bin/env python3
"""Deploy XYQEN Go APK download host: Pages project xyqen-go -> go.xyqen.com.
Adapted from xyqen-website/deploy-pages.py (proven direct-upload flow).
APK served with application/vnd.android.package-archive + attachment
disposition via _headers so tapping the link launches the installer."""
import base64, hashlib, json, mimetypes, os, shutil, subprocess, sys
ACCOUNT_ID="REDACTED_ACCOUNT_ID"; PROJECT="xyqen-go"
HERE=os.path.dirname(os.path.abspath(__file__)); DIST=os.path.join(HERE,"dist")
JWT_FILE="/tmp/xyqen-go-pages-jwt"; API="https://api.cloudflare.com/client/v4"
APK=os.path.expanduser("~/workspace/your_files/xyqen-go.apk")

def prepare():
    data=open(APK,"rb").read(); sha=hashlib.sha256(data).hexdigest()
    shutil.rmtree(DIST,ignore_errors=True); os.makedirs(DIST)
    shutil.copy(APK,os.path.join(DIST,"xyqen-go.apk"))
    web_src=os.path.join(os.path.dirname(HERE),"web")
    web_dst=os.path.join(DIST,"web"); os.makedirs(web_dst)
    for f in ("index.html","crypto.js","governor.js","twin.js","autonomy.js","manifest.webmanifest","xyqen-go-web.html"):
        shutil.copy(os.path.join(web_src,f),os.path.join(web_dst,f))
    page=f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>XYQEN Go v2.0 final - Android download</title>
<style>body{{background:#000;color:#f5f5f5;font-family:system-ui,sans-serif;margin:0;padding:32px 20px}}
main{{max-width:520px;margin:auto}}h1{{font-size:32px;margin:0 0 8px}}p{{color:#b5b5b5;line-height:1.5}}
a.btn{{display:block;text-align:center;background:#ffb300;color:#000;font-weight:700;font-size:18px;
padding:18px;border-radius:14px;text-decoration:none;margin:24px 0}}
code{{word-break:break-all;color:#7dd3fc;font-size:12px}}.warn{{color:#ffb300}}</style></head>
<body><main><h1>XYQEN Go</h1><p>Patrol OS companion for Go2 Air - v2.0 final (code 19) Autonomous Twin + articulated 3D Go2, supervised, hard nonviolence - uninstall old XYQEN Go first (signing key changed) - {len(data)} bytes</p>
<a class="btn" href="/xyqen-go.apk">Download APK</a>\n<a class="btn" href="/web/" style="background:#1c1c1c;color:#ffb300;border:1px solid #ffb300">Open Web App (Twin + browser control)</a>
<p>Tap download, then open the file. Allow "install unknown apps" for your browser
if asked. Play Protect: More details -&gt; Install anyway. If it says conflict,
uninstall the old XYQEN Go first.</p>
<p class="warn">Pairing/drive/LiDAR unproven until T0-T5 on the real Air, owner present.
Real WebRTC gated motion. LAN only, same Wi-Fi as dog, close official app., no cloud/OTA.</p>
<p>SHA-256<br><code>{sha}</code></p></main></body></html>"""
    open(os.path.join(DIST,"index.html"),"w").write(page)
    open(os.path.join(DIST,"_headers"),"w").write(
        "/xyqen-go.apk\n"
        "  Content-Type: application/vnd.android.package-archive\n"
        "  Content-Disposition: attachment; filename=\"xyqen-go.apk\"\n"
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
