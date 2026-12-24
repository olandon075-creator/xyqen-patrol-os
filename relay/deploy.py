#!/usr/bin/env python3
"""Deploy the XYQEN Go relay Worker (xyqen-go-relay) + route go.xyqen.com/relay/*.

Uses the Cloudflare connector's execute tool; account id is read from
../deploy-download/deploy.py (not duplicated here, never printed).
The Pages project keeps serving go.xyqen.com itself; the Worker route only
takes /relay/*.
"""
import json
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
WORKER_NAME = "xyqen-go-relay"
ROUTE_PATTERN = "go.xyqen.com/relay/*"
ZONE_NAME = "xyqen.com"


def account_id():
    src = open(os.path.join(HERE, "..", "deploy-download", "deploy.py")).read()
    m = re.search(r'ACCOUNT_ID\s*=\s*"([0-9a-f]+)"', src)
    if not m:
        sys.exit("account id not found in deploy-download/deploy.py")
    return m.group(1)


def execute(code):
    args = {"account_id": account_id(), "code": code}
    r = subprocess.run(
        ["/opt/hatch/bin/cloudflare", "execute", "--arguments-json", json.dumps(args)],
        capture_output=True, text=True, timeout=300,
    )
    if r.returncode != 0:
        print(r.stdout[:3000])
        print(r.stderr[:1000], file=sys.stderr)
        sys.exit(1)
    data = json.loads(r.stdout)
    res = data.get("result") or data
    if not isinstance(res, dict) or "ok" not in res:
        content = data.get("content")
        if isinstance(content, list) and content and isinstance(content[0], dict):
            try:
                res = json.loads(content[0]["text"])
            except Exception:
                pass
    return res


def upload(with_migration):
    code_src = open(os.path.join(HERE, "worker.js")).read()
    metadata = {
        "main_module": "worker.js",
        "compatibility_date": "2025-04-01",
        "bindings": [{
            "type": "durable_object_namespace",
            "name": "RELAY_ROOM",
            "class_name": "RelayRoom",
        }],
    }
    if with_migration:
        metadata["migrations"] = {"tag": "v1", "new_sqlite_classes": ["RelayRoom"]}
    js = f"""
async () => {{
  const form = new FormData();
  form.append("metadata", new Blob([{json.dumps(json.dumps(metadata))}], {{type: "application/json"}}));
  form.append("worker.js", new Blob([{json.dumps(code_src)}], {{type: "application/javascript+module"}}), "worker.js");
  try {{
    const r = await cloudflare.request({{method: "PUT",
      path: "/accounts/" + accountId + "/workers/scripts/{WORKER_NAME}", body: form}});
    return {{ok: true, id: r.result && r.result.id, modified: r.result && r.result.modified_on}};
  }} catch (e) {{
    return {{ok: false, error: String(e && e.message || e).slice(0, 600)}};
  }}
}}"""
    return execute(js)


def route():
    js = f"""
async () => {{
  const zones = await cloudflare.request({{method: "GET", path: "/zones",
    query: {{name: "{ZONE_NAME}"}}}});
  const zone = (zones.result || [])[0];
  if (!zone) return {{ok: false, error: "zone not found"}};
  const list = await cloudflare.request({{method: "GET",
    path: "/zones/" + zone.id + "/workers/routes"}});
  const existing = (list.result || []).find(r => r.pattern === "{ROUTE_PATTERN}");
  if (existing && existing.script === "{WORKER_NAME}") {{
    return {{ok: true, route: "already-set", pattern: existing.pattern}};
  }}
  if (existing) {{
    await cloudflare.request({{method: "PUT",
      path: "/zones/" + zone.id + "/workers/routes/" + existing.id,
      body: {{pattern: "{ROUTE_PATTERN}", script: "{WORKER_NAME}"}}}});
    return {{ok: true, route: "updated", pattern: "{ROUTE_PATTERN}"}};
  }}
  await cloudflare.request({{method: "POST",
    path: "/zones/" + zone.id + "/workers/routes",
    body: {{pattern: "{ROUTE_PATTERN}", script: "{WORKER_NAME}"}}}});
  return {{ok: true, route: "created", pattern: "{ROUTE_PATTERN}"}};
}}"""
    return execute(js)


if __name__ == "__main__":
    res = upload(with_migration=True)
    if not res.get("ok"):
        # Redeploy after the DO migration already applied: retry without it.
        print("upload with migration failed:", res.get("error"))
        res = upload(with_migration=False)
    print("worker:", json.dumps(res))
    if not res.get("ok"):
        sys.exit(1)
    res = route()
    print("route:", json.dumps(res))
    if not res.get("ok"):
        sys.exit(1)
    print("DEPLOYED", WORKER_NAME, ROUTE_PATTERN)
