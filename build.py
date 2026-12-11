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

def sheet_tweaks(raw):
    """Changes the owner asked for on top of what the PSDs hold (sheets.json stays a straight
    copy of the PSDs, so re-running extract_sheets.py never undoes these)."""
    import json, copy, re
    sheets = json.loads(raw)
    out = []
    for sh in sheets:
        if sh["key"] == "mix":
            for it in sh["items"]: it["d"]["qty"] = "2"      # every coupon starts as "2 for" (letter and legal)
            # a LETTER version: the same coupons at the same size, first three columns only
            # (the fourth does not fit on 11 in). Nothing is moved - the page is a 3300 px wide
            # window onto the legal sheet, slid so the three columns sit centred.
            lt = copy.deepcopy(sh)
            # ...and every one of them in ONE design: the legal sheet's bottom-left coupon (1-4),
            # repeated on an even grid. Each copy is that coupon's art and text slots, slid over.
            src = next(it for it in lt["items"] if it["id"] == "1-4")
            PX, PY = 1010, 610                       # column / row spacing of the PSD's own grid
            lt["items"] = [dict(copy.deepcopy(src), id="%d-%d" % (c, r), dx=(c - 1) * PX, dy=(r - 4) * PY)
                           for c in (1, 2, 3) for r in (1, 2, 3, 4)]
            a = src["art"][0]; x0 = a[1]; x1 = a[1] + 2 * PX + a[3]
            assert a[3] < PX and a[4] < PY and a[2] - 3 * PY >= 60 and a[2] + a[4] <= 2550 - 60
            lt.update(key="mixl", label="Coupons \u2014 Mix & Match (letter, %d)" % len(lt["items"]),
                      paper=[11, 8.5], w=3300, vx=round(x0 - (3300 - (x1 - x0)) / 2.0, 1))
            assert x1 - x0 <= 3300 - 150, "letter coupons would run into the printer margin"
            out.append(lt)
            sh["hidden"] = True     # legal Mix & Match: not offered for now (owner may want it back)
        if sh["key"] == "sale": sh["hidden"] = True   # SALE price coupons: same - hidden, not removed
        if sh["key"] == "signs":
            # price signs only: no MIX & MATCH header choice, every sign starts as a plain price
            sh["label"] = "Signs \u2014 price (letter, %d)" % len(sh["items"])
            sh["cols"] = [c for c in sh["cols"] if c["k"] != "head"]
            for it in sh["items"]:
                it["d"].pop("head", None)
                m = re.search(r"\$\s*[\d.,]+", it["d"]["main"])
                if " " in it["d"]["main"].strip() and m: it["d"]["main"] = m.group(0).replace(" ", "")
                it["s"] = [x for x in it["s"] if x.get("if") != "head"]
        out.append(sh)
    return json.dumps(out, separators=(",", ":"), ensure_ascii=False)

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
    tweaked = sheet_tweaks((S / "sheets.json").read_text(encoding="utf-8"))
    imgs = ",".join('"%s":"%s"' % (p.stem[4:], b64("sheets/" + p.name, "image/png")) for p in sorted(S.glob("img_*.png")) if '"%s"' % p.stem[4:] in tweaked)
    html = html.replace("__SHEET_IMG__", "{" + imgs + "}")
    html = html.replace("__SHEETS__", sheet_tweaks((S / "sheets.json").read_text(encoding="utf-8")))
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
