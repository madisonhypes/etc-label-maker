#!/usr/bin/env python
"""Assemble the single-file app.html from the template + assets in build-assets/.
Re-run this whenever the template, fonts, or frame images change:
    python build.py
Then bump version.txt and upload app.html + version.txt to GitHub.
"""
import base64, pathlib, sys

ROOT = pathlib.Path(__file__).parent
A = ROOT / "build-assets"

def b64(path, mime):
    data = (A / path).read_bytes()
    return f"data:{mime};base64," + base64.b64encode(data).decode("ascii")

def main():
    version = (ROOT / "version.txt").read_text(encoding="utf-8").strip() or "0.0.0"
    html = (ROOT / "app.template.html").read_text(encoding="utf-8")

    oswald    = b64("oswald500.woff2",    "font/woff2")
    frameL    = b64("frame_large.png",    "image/png")
    frameS    = b64("frame_small.png",    "image/png")
    mascot    = b64("mascot.png",         "image/png")

    # the tag icon, baked in as the page icon so the app window - and any taskbar pin
    # made from it - shows the tag instead of a plain Chrome icon
    icon = "data:image/x-icon;base64," + base64.b64encode((ROOT / "icon.ico").read_bytes()).decode("ascii")

    html = html.replace("__ICON__", icon)
    # the coupon / sign sheets, produced from the PSDs by build-assets/extract_sheets.py:
    # every coupon's outline as its own picture, the layout numbers, and the fonts
    S = A / "sheets"
    html = html.replace("__FONT_SHEET_PRICE__", b64("sheets/font_algerian.woff2", "font/woff2"))
    html = html.replace("__FONT_SHEET_STUB__",  b64("sheets/font_bahn.woff2",     "font/woff2"))
    # these two are only bundled if a copy that may be redistributed has been put in sheets/;
    # otherwise the page borrows the PC's installed copy by name
    def face(fname, *local):
        if (S / fname).exists(): return "url('%s') format('woff2')" % b64("sheets/" + fname, "font/woff2")
        return ",".join("local('%s')" % n for n in local)
    html = html.replace("__FONT_SHEET_ABRIL_SRC__", face("font_abril.woff2", "Abril Fatface", "AbrilFatface-Regular"))
    html = html.replace("__FONT_SHEET_FOR_SRC__",   face("font_sardonyx.woff2", "Sardonyx"))
    imgs = ",".join('"%s":"%s"' % (p.stem[4:], b64("sheets/" + p.name, "image/png")) for p in sorted(S.glob("img_*.png")))
    html = html.replace("__SHEET_IMG__", "{" + imgs + "}")
    html = html.replace("__SHEETS__", (S / "sheets.json").read_text(encoding="utf-8"))
    html = html.replace("__FONT_OSWALD__", oswald)
    html = html.replace("__MASCOT__", mascot)
    html = html.replace("__VERSION__", version)
    # inject frame data URIs as JS globals
    inject = ('"use strict";\n'
              f'const FRAME_LARGE="{frameL}";\n'
              f'const FRAME_SMALL="{frameS}";')
    html = html.replace('"use strict";', inject, 1)

    left = sorted(set(__import__("re").findall(r"__[A-Z][A-Z_]+__", html)))
    if left: sys.exit("build stopped - placeholders never filled in: " + ", ".join(left))
    out = ROOT / "app.html"
    out.write_text(html, encoding="utf-8")
    size = out.stat().st_size
    print(f"Built app.html  v{version}  {size:,} bytes")
    if size < 40_000:
        print("WARNING: app.html is under 40 KB; the launcher's validity check "
              "(MIN_SIZE) requires >=40 KB. Add more embedded assets.", file=sys.stderr)

if __name__ == "__main__":
    main()
