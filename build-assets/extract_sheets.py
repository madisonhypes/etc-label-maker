#!/usr/bin/env python
"""Rebuild the app's four coupon / sign sheets from the Photoshop files, once.

    python build-assets/extract_sheets.py "C:\\Users\\...\\Photoshop\\Price-and-discount-labels"

Reads   coupon-Mix-Match2for.psd  coupon-SALE-reg-price.psd  30_off.psd  signs2for-3UP-and-price.psd
Writes  build-assets/sheets/sheets.json     where every piece of text sits, per coupon
        build-assets/sheets/img_*.png       each coupon's outline on its own (so one can be left
                                            off the page), plus words kept as Photoshop drew them
        build-assets/sheets/font_*.woff2    the fonts that may be bundled, cut down to what is used
build.py bakes all of it into app.html. Only re-run if a PSD changes.
Needs: psd-tools, fonttools, brotli, pillow.
"""
import hashlib, json, pathlib, sys
from psd_tools import PSDImage
from PIL import Image, ImageFilter
from fontTools.ttLib import TTFont
from fontTools.pens.boundsPen import BoundsPen

HERE = pathlib.Path(__file__).parent
OUT = HERE / 'sheets'
WINFONTS = pathlib.Path(r'C:\Windows\Fonts')
r2 = lambda v: round(float(v), 2)
IMG = {}                                    # name -> PIL image (written at the end)

# ------------------------------------------------------------------ helpers
def flat_L(im):
    im = im.convert('RGBA'); bg = Image.new('RGB', im.size, (255, 255, 255)); bg.paste(im, mask=im.split()[3]); return bg.convert('L')

def ink_png(im):
    """Line art as black-with-transparency in four levels: tiny, and it lays over anything."""
    im = im.convert('RGBA'); a = im.split()[3]; dark = im.convert('L').point(lambda v: 255 - v)
    cover = Image.composite(dark, Image.new('L', im.size, 0), a)          # how much ink, 0..255
    idx = cover.point(lambda v: (v * 3 + 127) // 255)
    out = Image.new('P', im.size); out.putdata(list(idx.getdata())); out.putpalette([0] * 12)
    out.info['transparency'] = bytes([0, 85, 170, 255]); return out

def white_png(im):
    """A white cover-up patch (Photoshop 'White BG' layers that hide ticket lines behind text)."""
    a = im.convert('RGBA').split()[3]; idx = a.point(lambda v: (v * 3 + 127) // 255)
    out = Image.new('P', im.size); out.putdata(list(idx.getdata())); out.putpalette([255] * 12)
    out.info['transparency'] = bytes([0, 85, 170, 255]); return out

def solid_black(im):
    """A layer whose colour comes from a black Color Overlay effect: its shape is all that matters."""
    a = im.convert('RGBA').split()[3]; out = Image.new('RGBA', im.size, (0, 0, 0, 255)); out.putalpha(a); return out

def add_img(name, im, mode='ink'):
    IMG[name] = (ink_png(im) if mode == 'ink' else white_png(im) if mode == 'white' else ink_png(solid_black(im)) if mode == 'alpha' else im); return name

def stretched(tf, run, k=1.0):
    """The layer's matrix with the character panel's horizontal / vertical scale folded in."""
    return [r2(tf[0] * k * run['hs']), r2(tf[1] * k * run['hs']), r2(tf[2] * k * run['vs']), r2(tf[3] * k * run['vs']), r2(tf[4] * k), r2(tf[5] * k)]

def dedupe(prefix, im, mode='ink'):
    key = prefix + hashlib.md5(im.convert('RGBA').tobytes()).hexdigest()[:6]
    if key not in IMG: add_img(key, im, mode)
    return key

class Shown:
    """Which text layers really appear. Flags alone are not enough - a mask on a group can
    hide a layer whose own eye is on - so each layer's ink is looked for in Photoshop's own
    saved picture of the page."""
    def __init__(self, psd):
        self.psd = psd; self.ref = flat_L(psd.composite()); self.W, self.H = psd.width, psd.height
    def flags(self, l):
        p = l
        while p is not None and getattr(p, 'kind', '') != 'psdimage':
            if not p.visible: return False
            p = p.parent
        return True
    def ok(self, l):
        if not self.flags(l): return False
        x0, y0, x1, y1 = l.bbox
        if x1 <= x0 or y1 <= y0: return False
        im = l.topil()
        if im is None: return False
        a = im.convert('RGBA').split()[3].point(lambda v: 255 if v > 128 else 0)
        box = (max(0, x0), max(0, y0), min(self.W, x1), min(self.H, y1))
        a = a.crop((box[0] - x0, box[1] - y0, box[2] - x0, box[3] - y0))
        dark = self.ref.crop(box).point(lambda v: 255 if v < 128 else 0)
        n = sum(a.histogram()[128:])
        if not n: return False
        hit = sum(Image.composite(dark, Image.new('L', a.size, 0), a).histogram()[128:])
        return hit / n > 0.55
    def loose_pixels(self):
        """Showing pixel layers that are not ticket outlines or the page background: white
        cover-up patches, and the odd text layer that was flattened to pixels."""
        out = []
        for l in self.psd.descendants():
            if l.kind != 'pixel' or not self.flags(l): continue
            par = l.parent
            if par is not None and par.kind == 'group' and (par.name.startswith('Column') or par.name.endswith('ALT')): continue
            if l.bbox[2] - l.bbox[0] >= self.W * 0.9 or l.bbox[2] <= l.bbox[0]: continue
            out.append(l)
        return out
    def types(self):
        out = []
        for l in self.psd.descendants():
            if l.kind != 'type' or not str(l.text).strip() or not self.ok(l): continue
            ed = l.engine_dict; fs = l.resource_dict['FontSet']; runs = []
            for n, rd in zip(ed['StyleRun']['RunLengthArray'], ed['StyleRun']['RunArray']):
                ss = rd['StyleSheet']['StyleSheetData']
                runs.append(dict(n=int(n), font=str(fs[ss.get('Font', 0)]['Name']).strip("'"), size=float(ss.get('FontSize', 0)),
                                 tracking=float(ss.get('Tracking', 0) or 0) / 1000.0, leading=float(ss.get('Leading', 0) or 0),
                                 caps=int(ss.get('FontCaps', 0) or 0), hs=float(ss.get('HorizontalScale', 1) or 1), vs=float(ss.get('VerticalScale', 1) or 1),
                                 rise=float(ss.get('BaselineShift', 0) or 0)))
            out.append(dict(layer=l, text=str(l.text), runs=runs, font=runs[0]['font'], tf=[float(x) for x in l.transform], bbox=list(l.bbox)))
        return out

def centre(b): return ((b[0] + b[2]) / 2.0, (b[1] + b[3]) / 2.0)
def inside(pt, b, pad=0): return b[0] - pad <= pt[0] <= b[2] + pad and b[1] - pad <= pt[1] <= b[3] + pad

# ------------------------------------------------------------------ the 16 tickets (shared artwork)
def tickets(psd):
    """Each ticket outline as its own picture, keyed 'col-row' the way the PSD names them."""
    out = {}
    for col in psd:
        if not (col.is_group() and col.name.startswith('Column')): continue
        for l in col:
            name = None
            if l.kind == 'pixel' and len(l.name) == 3 and l.name[1] == '-': name, parts = l.name, [l]
            elif l.is_group() and len(l.name) >= 3 and l.name[1] == '-': name, parts = l.name[:3], [p for p in l if p.kind == 'pixel']
            if not name: continue
            x0 = max(0, min(p.bbox[0] for p in parts)); y0 = max(0, min(p.bbox[1] for p in parts))
            x1 = min(psd.width, max(p.bbox[2] for p in parts)); y1 = min(psd.height, max(p.bbox[3] for p in parts))
            canvas = Image.new('RGBA', (x1 - x0, y1 - y0), (0, 0, 0, 0))
            for p in parts:                                 # psd-tools lists a group bottom layer first
                canvas.alpha_composite(p.topil().convert('RGBA').crop((max(0, x0 - p.bbox[0]), max(0, y0 - p.bbox[1]), x1 - p.bbox[0], y1 - p.bbox[1])),
                                       (max(0, p.bbox[0] - x0), max(0, p.bbox[1] - y0)))
            out[name] = dict(box=[x0, y0, x1, y1], img=add_img('t' + name.replace('-', ''), canvas))
    assert len(out) == 16, sorted(out)
    return out

def ticket_of(T, bbox, k=1):
    c = centre([v * k for v in bbox])
    hits = [n for n, t in T.items() if inside(c, t['box'], 12)]
    assert len(hits) == 1, ('text at %s is on %s tickets' % (bbox, hits))
    return hits[0]

def price_style(types, k=1.0):
    """The sheet's price look, read off a price that uses all of it: a smaller currency sign
    pulled in tight, digits full size, the leading 1 tucked toward the next digit."""
    for t in types:
        r = t['runs']
        if t['text'].startswith('$') and len(r) == 3 and r[0]['n'] == 1 and r[1]['n'] == 1:
            s = t['tf'][0] * k
            return dict(size=r2(r[2]['size'] * s), sym=dict(size=r2(r[0]['size'] * s), tracking=r[0]['tracking']), tuck=r[1]['tracking'], ref=t['text'])
    return None

def stub_slot(t, k=1.0, lines=None):
    r = t['runs']; trs = []
    for run in r: trs += [run['tracking']] * run['n']
    trs = trs[:len(t['text'])]
    tr = trs[0] if len(set(trs)) == 1 else trs
    n = t['text'].count('\r') + 1
    fam = 'SheetStub' if t['font'].startswith('Bahnschrift') else 'SheetAbril' if t['font'].startswith('Abril') else 'SheetPrice'
    assert len(set((x['hs'], x['vs']) for x in r)) == 1, 'a stub mixes character scales'
    return dict(t='T', k='stub', f=fam, m=stretched(t['tf'], r[0], k), size=r2(r[0]['size']), tr=tr, nx=0.5,
                caps=1 if fam == 'SheetPrice' else 0,      # Algerian has capitals only
               
                lines=n, lead=r2(r[0]['leading']), ref=t['text'].replace('\r', ' '))

def ticket_sheet(key, label, psd_path, T, build, k=1.0):
    psd = PSDImage.open(psd_path); sh = Shown(psd); types = sh.types()
    per = {}
    for t in types: per.setdefault(ticket_of(T, t['bbox'], k), []).append(t)
    patches, flat = {}, {}
    for l in sh.loose_pixels():
        name = ticket_of(T, l.bbox, k); im = l.topil()
        if im.convert('L').getextrema()[1] > 128:           # a white patch: part of that coupon's artwork
            patches.setdefault(name, []).append([dedupe('w', im, 'white'), l.bbox[0], l.bbox[1], l.bbox[2] - l.bbox[0], l.bbox[3] - l.bbox[1]])
        else: flat.setdefault(name, []).append(l)          # black: text someone flattened
    items = []
    for col in '1234':
        for row in '1234':
            name = col + '-' + row
            if name not in per: continue
            d, slots = build(per[name], k, flat.get(name, []), types)
            b = T[name]['box']
            items.append(dict(id=name, art=[[T[name]['img'], b[0], b[1], b[2] - b[0], b[3] - b[1]]] + patches.get(name, []), d=d, s=slots))
    print('%-6s %2d coupons from %s' % (key, len(items), pathlib.Path(psd_path).name))
    return dict(key=key, label=label, unit='coupon', paper=[14, 8.5], w=int(psd.width * k), h=int(psd.height * k), items=items), types

# ------------------------------------------------------------------ ink arithmetic (signs)
class Face:
    def __init__(self, path):
        self.f = TTFont(str(path)); self.gs = self.f.getGlyphSet(); self.cm = self.f.getBestCmap(); self.upm = float(self.f['head'].unitsPerEm)
    def glyph(self, ch):
        name = self.cm.get(ord(ch), '.notdef'); g = self.gs[name]; bp = BoundsPen(self.gs); g.draw(bp)
        b = bp.bounds
        return g.width / self.upm, (None if b is None else [v / self.upm for v in b])

def ink_anchor(chars, bbox):
    """chars: [(ch, Face, size_px, tracking_em)] for one centred line. Returns the x a centred
    SVG line must be anchored at, and its baseline y, for its ink to land on bbox."""
    vis = [c for c in chars if c[0].strip()]
    a0, b0 = vis[0][1].glyph(vis[0][0]); a1, b1 = vis[-1][1].glyph(vis[-1][0])
    lsb = b0[0] * vis[0][2]; rsb = (a1 - b1[2]) * vis[-1][2]; trail = vis[-1][3] * vis[-1][2]
    level = [c for c in vis if len(c) < 5 or c[4]]          # only characters sitting on the baseline, in a face we have
    ymin = min(c[1].glyph(c[0])[1][1] * c[2] for c in level)
    cx = (bbox[0] + bbox[2]) / 2.0
    return cx - (lsb - rsb - trail) / 2.0, bbox[3] + ymin

# ------------------------------------------------------------------ the sheets
def main(folder):
    folder = pathlib.Path(folder); OUT.mkdir(exist_ok=True)
    mixp = PSDImage.open(folder / 'coupon-Mix-Match2for.psd')
    T = tickets(mixp)
    sheets = []

    # ---- Mix & Match ----
    def build_mix(ts, k, flat, every):
        stub = [t for t in ts if t['font'].startswith('Bahnschrift')][0]
        fr = [t for t in ts if t['font'].startswith('Angelina')][0]
        price = [t for t in ts if t['font'] == 'Algerian' and t['text'].startswith('$')][0]
        qty = [t for t in ts if t['font'] == 'Algerian' and not t['text'].startswith('$')][0]
        fb = fr['bbox']; fim = dedupe('for', fr['layer'].topil())
        return (dict(stub=stub['text'].replace('\r', ' '), qty=qty['text'], price=price['text']),
                [stub_slot(stub),
                 dict(t='Q', k='qty', x=r2(qty['tf'][4]), y=r2(qty['tf'][5]), size=r2(qty['runs'][0]['size'] * qty['tf'][0]), ref=qty['text'],
                      img=fim, box=[fb[0], fb[1], fb[2] - fb[0], fb[3] - fb[1]]),
                 dict(t='P', k='price', x=r2(price['tf'][4]), y=r2(price['tf'][5]))])
    s, types = ticket_sheet('mix', 'Coupons — Mix & Match (legal, 16)', folder / 'coupon-Mix-Match2for.psd', T, build_mix)
    s['price'] = price_style(types)
    s['cols'] = [dict(k='stub', label='Stub text', all='Every stub…', cls='wide'), dict(k='qty', label='Quantity', all='All', cls='num'),
                 dict(k='price', label='Price', all='Every price', cls='price')]
    sheets.append(s); mix_price = s['price']

    # ---- SALE, with a "reg: $" line to write the old price on ----
    def build_sale(ts, k, flat, every):
        is_stub = lambda t: t['font'] == 'Algerian' and 'ale' in t['text'].lower()
        stub = [t for t in ts if is_stub(t)]
        if stub: stub = stub[0]
        else:
            # this coupon's stub was flattened to pixels; it is the same stub as the others, so
            # borrow a live one and put it where the flattened one sits
            model = [t for t in every if is_stub(t)][0]; fl = flat[0]
            assert (fl.bbox[2] - fl.bbox[0], fl.bbox[3] - fl.bbox[1]) == (model['bbox'][2] - model['bbox'][0], model['bbox'][3] - model['bbox'][1])
            tf = list(model['tf']); tf[4] += fl.bbox[0] - model['bbox'][0]; tf[5] += fl.bbox[1] - model['bbox'][1]
            stub = dict(model, tf=tf, bbox=list(fl.bbox))
        reg = [t for t in ts if t['text'].lower().startswith('reg')][0]
        price = [t for t in ts if t['font'] == 'Algerian' and t['text'].startswith('$') and not is_stub(t)][0]
        rb = reg['bbox']; rim = dedupe('reg', reg['layer'].topil())
        return (dict(stub=stub['text'], price=price['text']),
                [stub_slot(stub), dict(t='I', img=rim, box=[rb[0], rb[1], rb[2] - rb[0], rb[3] - rb[1]]),
                 dict(t='P', k='price', x=r2(price['tf'][4]), y=r2(price['tf'][5]))])
    s, types = ticket_sheet('sale', 'Coupons — SALE price (legal, 12)', folder / 'coupon-SALE-reg-price.psd', T, build_sale)
    s['price'] = price_style(types) or mix_price
    s['cols'] = [dict(k='stub', label='Stub text', all='Every stub…', cls='wide'), dict(k='price', label='Sale price', all='Every price', cls='price')]
    sheets.append(s)

    # ---- % off (the PSD is 100 dpi; the text is placed on the sharp 300-dpi tickets) ----
    def build_off(ts, k, flat, every):
        stub = [t for t in ts if abs(t['tf'][0]) < 0.01]
        body = [t for t in ts if abs(t['tf'][0]) > 0.01][0]
        d, slots = {}, []
        if stub:
            d['stub'] = stub[0]['text']; slots.append(stub_slot(stub[0], k))
        r = body['runs']; m = stretched(body['tf'], r[0], k)
        assert len(set((x['hs'], x['vs']) for x in r)) == 1, 'the % off text mixes character scales'
        if '\r' in body['text']:
            big, small = body['text'].split('\r')[:2]
            d['big'] = big; d['small'] = small
            slots.append(dict(t='T2', k1='big', k2='small', f='SheetAbril', m=m, s1=r2(r[0]['size']), s2=r2(r[1]['size']), lead=r2(r[1]['leading'] / r[0]['vs']), ref1=big, ref2=small))
        else:                                   # the one coupon set on a single line: "30% off"
            big, small = body['text'].split(' ', 1)
            d['big'] = big; d['small'] = small
            slots.append(dict(t='J', k1='big', k2='small', f='SheetAbril', m=m, s1=r2(r[0]['size']), s2=r2(r[1]['size']), n1=r[0]['n'], ref=body['text']))
        return d, slots
    s, types = ticket_sheet('off', 'Coupons — % off (legal, 16)', folder / '30_off.psd', T, build_off, k=3.0)
    s['cols'] = [dict(k='stub', label='Stub text', all='Every stub…', cls='wide'), dict(k='big', label='Big line', all='All', cls='price'),
                 dict(k='small', label='Small line', all='All', cls='price')]
    sheets.append(s)

    # ---- price signs (letter, upright): 3 across, 5 down ----
    sp = PSDImage.open(folder / 'signs2for-3UP-and-price.psd'); sh = Shown(sp); types = sh.types()
    osw = Face(HERE / 'oswald500.woff2')
    frames = []
    for l in sp.descendants():
        if l.kind == 'pixel' and l.name.startswith('Outline') and sh.flags(l): frames.append(l)
    assert len(frames) == 15, len(frames)
    scrolls = [l for l in sp.descendants() if l.kind == 'pixel' and l.name.lower() == 'scroll' and sh.ok(l)]
    xs = sorted(set(round(centre(f.bbox)[0] / 100) for f in frames)); ys = sorted(set(round(centre(f.bbox)[1] / 100) for f in frames))
    assert len(xs) == 3 and len(ys) == 5, (xs, ys)
    signs = []
    for f in frames:
        c = centre(f.bbox); b = list(f.bbox)
        g = dict(col=xs.index(round(c[0] / 100)) + 1, row=ys.index(round(c[1] / 100)) + 1, box=b, frame=dedupe('frame', f.topil(), 'alpha'))
        mine = [t for t in types if inside(centre(t['bbox']), b)]
        g['foot'] = [t for t in mine if t['text'].strip().lower() == 'includes tax'][0]
        hd = [t for t in mine if t['font'].startswith('DK')]; g['head'] = hd[0] if hd else None
        g['main'] = [t for t in mine if t is not g['foot'] and t is not g['head']][0]
        sc = [l for l in scrolls if inside(centre(l.bbox), b)]; g['scroll'] = sc[0] if sc else None
        signs.append(g)
    signs.sort(key=lambda g: (g['col'], g['row']))

    def main_chars(t):
        sc = t['tf'][0]; out = []; i = 0
        for run in t['runs']:
            for ch in t['text'][i:i + run['n']]: out.append((ch, osw, run['size'] * sc, run['tracking'], run['rise'] == 0 and run['font'].startswith('Oswald')))
            i += run['n']
        return [c for c in out if c[0] not in '\r\n']
    A, B = [], []                       # A: a price alone.  B: header + ornament + a smaller "2 for $30" line
    for g in signs:
        fx = (g['box'][0] + g['box'][2]) / 2.0; fy = g['box'][1]
        t = g['foot']; sc = t['tf'][0]; ch = [(c, osw, t['runs'][0]['size'] * sc, t['runs'][0]['tracking']) for c in t['text'].upper()]
        x, y = ink_anchor(ch, t['bbox']); g['footpos'] = dict(x=x, y=y, size=t['runs'][0]['size'] * sc, tr=t['runs'][0]['tracking'])
        ch = main_chars(g['main']); x, y = ink_anchor(ch, g['main']['bbox'])
        g['mainpos'] = dict(x=x, y=y, size=max(c[2] for c in ch))
        g['mode'] = 'B' if g['head'] else 'A'
        (B if g['head'] else A).append((g['mainpos']['x'] - fx, g['mainpos']['y'] - fy, g['mainpos']['size'], g))
    avg = lambda L, i: sum(v[i] for v in L) / len(L)
    tmpl = dict(A=(avg(A, 0), avg(A, 1), avg(A, 2)), B=(avg(B, 0), avg(B, 1), avg(B, 2)))
    hb = [g for g in signs if g['head']]
    him = []
    for g in hb:                                           # the header word, with its white halo baked in
        im = g['head']['layer'].topil().convert('RGBA'); pad = 6
        big = Image.new('RGBA', (im.width + 2 * pad, im.height + 2 * pad), (0, 0, 0, 0)); big.alpha_composite(im, (pad, pad))
        halo = big.split()[3].filter(ImageFilter.MaxFilter(2 * 5 + 1))
        out = Image.new('RGBA', big.size, (255, 255, 255, 0)); out.putalpha(halo)
        ink = Image.new('RGBA', big.size, (0, 0, 0, 255)); ink.putalpha(big.split()[3]); out.alpha_composite(ink)
        him.append((dedupe('head', out, mode='rgba'), g['head']['bbox'][0] - pad - (g['box'][0] + g['box'][2]) / 2.0, g['head']['bbox'][1] - pad - g['box'][1], out.size))
    hname, hdx, hdy, hsize = him[0][0], sum(h[1] for h in him) / len(him), sum(h[2] for h in him) / len(him), him[0][3]
    sname = dedupe('scroll', hb[0]['scroll'].topil(), 'alpha'); ssz = hb[0]['scroll'].size
    sdx = sum(g['scroll'].bbox[0] - (g['box'][0] + g['box'][2]) / 2.0 for g in hb if g['scroll']) / len([g for g in hb if g['scroll']])
    sdy = sum(g['scroll'].bbox[1] - g['box'][1] for g in hb if g['scroll']) / len([g for g in hb if g['scroll']])
    run = hb[0]['main']['runs']; base = run[0]['size']
    items = []
    for g in signs:
        b = g['box']; fx = (b[0] + b[2]) / 2.0; fy = b[1]; pos = {}
        for mode in 'AB':
            if g['mode'] == mode: pos[mode] = dict(x=r2(g['mainpos']['x']), y=r2(g['mainpos']['y']), size=r2(g['mainpos']['size']))
            else: pos[mode] = dict(x=r2(fx + tmpl[mode][0]), y=r2(fy + tmpl[mode][1]), size=r2(tmpl[mode][2]))
        # the PSD's top-left sign has its price sitting ~25 px right of centre; the owner wants it centred
        if (g['col'], g['row']) == (1, 1) and g['mode'] == 'A': pos['A']['x'] = r2(fx)
        hx = g['head']['bbox'][0] - 6 if g['head'] else fx + hdx; hy = g['head']['bbox'][1] - 6 if g['head'] else fy + hdy
        sx = g['scroll'].bbox[0] if g['scroll'] else fx + sdx; sy = g['scroll'].bbox[1] if g['scroll'] else fy + sdy
        fp = g['footpos']
        items.append(dict(id='%d-%d' % (g['col'], g['row']), art=[[g['frame'], b[0], b[1], b[2] - b[0], b[3] - b[1]]],
            d=dict(head='mm' if g['head'] else '', main=g['main']['text'].strip(), foot=g['foot']['text'].strip()),
            s=[dict(t='I', img=sname, box=[r2(sx), r2(sy), ssz[0], ssz[1]], **{'if': 'head'}),
               dict(t='T', k='foot', f='LabelFont', m=[1, 0, 0, 1, r2(fp['x']), r2(fp['y'])], size=r2(fp['size']), tr=fp['tr'], nx=0, lines=1, lead=0, caps=1, halo=5, room=250),
               dict(t='M', k='main', A=pos['A'], B=pos['B']),
               dict(t='I', img=hname, box=[r2(hx), r2(hy), hsize[0], hsize[1]], **{'if': 'head'})]))
    print('%-6s %2d signs   from %s  (%d set as a price, %d as mix & match)' % ('signs', len(items), 'signs2for-3UP-and-price.psd', len(A), len(B)))
    sheets.append(dict(key='signs', label='Signs — price / mix & match (letter, 15)', unit='sign', paper=[8.5, 11], w=sp.width, h=sp.height, items=items,
        main=dict(tr=run[0]['tracking'], forScale=r2(run[1]['size'] / base), symScale=r2(run[3]['size'] / base), gapScale=r2(run[2]['size'] / base), forVs=run[1]['vs'], forRise=round(run[1]['rise'] / base, 4), symRise=round(run[3]['rise'] / base, 4), halo=5, room=292),
        cols=[dict(k='head', label='Header', cls='pick', options=[['', 'none'], ['mm', 'MIX & MATCH']]), dict(k='main', label='Main line', all='Every sign…', cls='wide'),
              dict(k='foot', label='Small print', all='All', cls='wide')]))

    # ---- write everything ----
    for old in OUT.glob('img_*.png'): old.unlink()
    for name, im in IMG.items():
        if im.mode == 'P': im.save(OUT / ('img_%s.png' % name), optimize=True, bits=2, transparency=im.info['transparency'])
        else: im.save(OUT / ('img_%s.png' % name), optimize=True)
    (OUT / 'sheets.json').write_text(json.dumps(sheets, separators=(',', ':'), ensure_ascii=False), encoding='utf-8')

    from fontTools.subset import Subsetter, Options
    from fontTools.varLib.instancer import instantiateVariableFont
    keep = ''.join(chr(c) for c in range(0x20, 0x7F)) + '¢£€½¼¾×–—’‘“”•'
    def trim(font, out):
        o = Options(); o.layout_features = ['kern', 'liga']; o.name_IDs = [1, 2]; o.notdef_outline = True; o.flavor = 'woff2'
        s = Subsetter(o); s.populate(text=keep); s.subset(font); font.flavor = 'woff2'; font.save(str(out))
    trim(TTFont(str(WINFONTS / 'ALGER.TTF')), OUT / 'font_algerian.woff2')
    trim(instantiateVariableFont(TTFont(str(WINFONTS / 'bahnschrift.ttf')), {'wght': 600, 'wdth': 75}), OUT / 'font_bahn.woff2')
    total = 0
    for p in sorted(OUT.iterdir()): total += p.stat().st_size
    print('wrote %d files, %d KB, to %s' % (len(list(OUT.iterdir())), total // 1024, OUT))

if __name__ == '__main__':
    main(sys.argv[1])
