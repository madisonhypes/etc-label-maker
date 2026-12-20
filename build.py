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
            # Spacing: one gap G everywhere - between columns, between rows, and above/below the
            # block - with the coupons scaled evenly to make that fit the page height. A letter
            # page is wider than three such coupons need, so the left/right margins come out
            # larger than G (making those equal too would mean stretching the coupons sideways).
            a = src["art"][0]; W, H, G = 3300, 2550, 90          # 90 px = 0.3 in at 300 dpi
            k = (H - 5 * G) / (4.0 * a[4]); w = a[3] * k; h = a[4] * k
            mx = (W - 3 * w - 2 * G) / 2.0
            assert mx >= G, "coupons too wide for letter at this gap"
            lt["items"] = [dict(copy.deepcopy(src), id="%d-%d" % (c, r), sc=round(k, 5),
                                dx=round(mx + (c - 1) * (w + G) - k * a[1], 2), dy=round(G + (r - 1) * (h + G) - k * a[2], 2))
                           for c in (1, 2, 3) for r in (1, 2, 3, 4)]
            lt.update(key="mixl", label="Coupons \u2014 2 For $ (letter, %d)" % len(lt["items"]), paper=[11, 8.5], w=W, vx=0)
            # where to trim the left and right edges: HALF a gap out from the coupons, because a
            # cut down the middle of a gap leaves each coupon half a gap of border on that side
            # a tick at the top edge, the bottom edge, and in each gap between rows
            ys = [(12, G - 14), (H - G + 14, H - 12)] + [(r * (h + G) + 22, r * (h + G) + G - 22) for r in (1, 2, 3)]
            lt["marks"] = [[round(cx, 1), round(y0, 1), round(cx, 1), round(y1, 1)] for cx in (mx - G / 2.0, W - mx + G / 2.0) for (y0, y1) in ys]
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
            # Spacing rule the owner set: every gap between signs is the same (G), and the outer
            # margin is half of it, so a cut down the middle of each gap leaves every sign the same
            # border. The width decides the size; the leftover height is split top and bottom, with
            # tick marks half a gap above the first row and below the last showing where to trim.
            def grid(src_items, ncols, nrows, G, key, label):
                W, H, FW, FH = sh["w"], sh["h"], 389.0, 268.0      # page and one sign's frame, PSD px (150 dpi)
                w = W / float(ncols) - G; k = w / FW; h = FH * k
                top = (H - nrows * h - (nrows - 1) * G) / 2.0
                assert G / 2.0 >= 22 and top >= G / 2.0, "signs would run into the printer margin"   # 22 px = 0.15 in
                items = []
                for c in range(ncols):
                    for r in range(nrows):
                        src = copy.deepcopy(src_items[(c * nrows + r) % len(src_items)]); a = src["art"][0]
                        cx = G / 2.0 + c * (w + G) + w / 2.0; cy = top + r * (h + G) + h / 2.0
                        src.update(id="%d-%d" % (c + 1, r + 1), sc=round(k, 5),
                                   dx=round(cx - k * (a[1] + a[3] / 2.0), 2), dy=round(cy - k * (a[2] + a[4] / 2.0), 2))
                        items.append(src)
                xs = [(6, G / 2.0 - 8), (W - G / 2.0 + 8, W - 6)] + [((c + 1) * (w + G) - 14, (c + 1) * (w + G) + 14) for c in range(ncols - 1)]
                marks = [[round(x0, 1), round(y, 1), round(x1, 1), round(y, 1)] for y in (top - G / 2.0, H - top + G / 2.0) for (x0, x1) in xs] if top - G / 2.0 >= 20 else []
                return dict(copy.deepcopy(sh), key=key, label=label % len(items), items=items, marks=marks)
            base = sh["items"]
            sh = grid(base, 3, 5, 75, "signs", "Signs \u2014 price (letter, %d)")
            out.append(sh)
            # the small page: the gap shrinks in step with the signs, so it is the big page in miniature
            # (gap : sign width stays 75 : 350). Five across then gives 210 px signs and a 45 px gap.
            sh = grid(base, 5, 8, (sh["w"] / 5.0) * 75.0 / (350.0 + 75.0), "signss", "Signs \\u2014 price, small (letter, %d)")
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
