#!/usr/bin/env python3
"""Build xyqen-go-web.html single-file: index.html with
crypto/unitree/governor/relay/perception/twin/autonomy inlined, so it can be opened
from Files (file://) and still reach the robot."""
import os
HERE = os.path.dirname(os.path.abspath(__file__))
html = open(os.path.join(HERE, "index.html")).read()
for name in ("crypto.js", "unitree.js", "governor.js", "relay.js", "perception.js", "twin.js", "autonomy.js"):
    js = open(os.path.join(HERE, name)).read()
    tag = f'<script src="{name}"></script>'
    assert tag in html, tag
    html = html.replace(tag, "<script>\n" + js + "\n</script>")
# Single-file has no sibling manifest/APK page.
html = html.replace('<link rel="manifest" href="manifest.webmanifest">\n', "")
out = os.path.join(HERE, "xyqen-go-web.html")
open(out, "w").write(html)
print("single-file", len(html), "bytes ->", out)
