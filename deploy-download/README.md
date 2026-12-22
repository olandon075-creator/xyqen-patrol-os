# XYQEN Go download host

Pages project `xyqen-go` -> https://go.xyqen.com (fallback https://xyqen-go.pages.dev).
Run `python3 deploy.py` after rebuilding the APK: it prepares dist from
~/workspace/your_files/xyqen-go.apk, uploads, deploys, attaches domain.
_headers sets application/vnd.android.package-archive + attachment disposition
so tapping the link launches the Android installer. DNS: CNAME go -> xyqen-go.pages.dev (proxied).
