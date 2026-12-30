# -*- coding: utf-8 -*-
"""핫정보 체크 카드뉴스 v2 (1080x1350): 크림 배경, 큰 제목, 일러스트, 체크 카드."""
from __future__ import annotations
from pathlib import Path
from PIL import Image, ImageDraw, ImageOps, ImageFilter
from .shorts_v2 import F, tw, wrap, fit_font

W, H = 1080, 1350
CREAM = (251, 247, 238); NAVY = (14, 30, 90); BLUE = (20, 100, 190); SKY = (222, 237, 252)
GRAYB = (82, 96, 128); WHITE = (255, 255, 255); LINE = (225, 219, 205); YELL = (255, 243, 200)
BRAND = '핫정보 체크'


def _bar_header(d, idx, total, label):
    d.rounded_rectangle((60, 28, 1020, 36), radius=4, fill=BLUE)
    d.text((62, 62), BRAND, font=F(40), fill=NAVY)
    x = 62 + tw(d, BRAND, F(40)) + 22
    d.line((x, 66, x, 106), fill=NAVY, width=3)
    d.text((x + 22, 66), label, font=F(38), fill=BLUE)
    t = '%d / %d' % (idx, total)
    d.text((1020 - tw(d, t, F(40)), 62), t, font=F(40), fill=BLUE)


def _illustration(im, path, top, bottom=H, fade=0.28):
    """일러스트를 top~bottom 영역에 꽉 채우고 위쪽을 배경색으로 부드럽게 녹입니다."""
    if not path or not Path(path).exists():
        return False
    h = bottom - top
    ill = Image.open(path).convert('RGB')
    ill = ImageOps.fit(ill, (W, h), method=Image.LANCZOS, centering=(0.5, 0.35))
    mask = Image.new('L', (W, h), 255)
    fh = max(1, int(h * fade))
    g = Image.linear_gradient('L').resize((W, fh))
    mask.paste(g, (0, 0))
    im.paste(ill, (0, top), mask)
    return True


def _brand_panel(im, d, top, bottom):
    """일러스트가 없을 때 쓰는 기본 그림. 폴더에 brand.png 가 있으면 그것을 쓰고, 없으면 로고를 직접 그립니다."""
    h = bottom - top
    if h < 200: return
    d.rounded_rectangle((60, top, 1020, bottom), radius=48, fill=SKY)
    for base in (Path(__file__).resolve().parents[2], Path(__file__).resolve().parents[1]):
        f = base / 'brand.png'
        if f.is_file():
            try:
                logo = Image.open(f).convert('RGBA')
                scale = min((900) / logo.width, (h - 60) / logo.height)
                logo = logo.resize((int(logo.width * scale), int(logo.height * scale)), Image.LANCZOS)
                im.paste(logo, (540 - logo.width // 2, top + (h - logo.height) // 2), logo)
                return
            except Exception:
                break
    r = min(170, (h - 330) // 2)
    f = fit_font(d, BRAND, 760, 92, 60); sf = F(42, False)
    block = 2 * r + 48 + 40 + int(f.size * 1.2) + 20 + 50
    t0 = top + (h - block) // 2
    cx, cy = 540, t0 + r + 24
    d.ellipse((cx - r - 24, cy - r - 24, cx + r + 24, cy + r + 24), fill=(205, 226, 250))
    d.ellipse((cx - r, cy - r, cx + r, cy + r), fill=NAVY)
    # 돋보기 + 체크
    lr = int(r * 0.52); lx, ly = cx - int(r * 0.08), cy - int(r * 0.1)
    d.ellipse((lx - lr, ly - lr, lx + lr, ly + lr), outline=WHITE, width=max(14, r // 9))
    d.line((lx + int(lr * 0.72), ly + int(lr * 0.72), lx + int(lr * 1.35), ly + int(lr * 1.35)), fill=WHITE, width=max(18, r // 7))
    d.line((lx - int(lr * 0.42), ly + int(lr * 0.02), lx - int(lr * 0.1), ly + int(lr * 0.36), lx + int(lr * 0.46), ly - int(lr * 0.3)),
           fill=(255, 205, 40), width=max(14, r // 9), joint='curve')
    ty = cy + r + 24 + 40
    d.text((540 - tw(d, BRAND, f) / 2, ty), BRAND, font=f, fill=NAVY)
    sub = '확인하고 챙기는 생활 정보'
    d.text((540 - tw(d, sub, sf) / 2, ty + int(f.size * 1.2) + 20), sub, font=sf, fill=BLUE)


def _source(im, d, brief, on_image=False):
    src = brief['sources'][0]['name'] if brief.get('sources') else ''
    t = '출처: ' + src
    f = F(28, False)
    if on_image:
        ov = Image.new('RGBA', (W, 64), CREAM + (215,))
        im.paste(ov, (0, H - 64), ov)
    d2 = ImageDraw.Draw(im)
    d2.text((60, H - 48), t[:48], font=f, fill=GRAYB)


def _button(d, text):
    f = F(36)
    w = tw(d, text, f) + 76
    d.rounded_rectangle((1020 - w, H - 150, 1020, H - 82), radius=34, fill=BLUE)
    d.text((1020 - w + 38, H - 138), text, font=f, fill=WHITE)


def cover(brief, idx, total, ill):
    im = Image.new('RGB', (W, H), CREAM); d = ImageDraw.Draw(im)
    c = brief['cover']
    _bar_header(d, idx, total, c.get('eyebrow') or '생활정보')
    title = c['title'].replace('\n', ' ')
    size = 150
    while True:
        f = F(size)
        lines = wrap(d, title, f, 960)
        if len(lines) <= 3 and size <= 150 and all(tw(d, l, f) <= 960 for l in lines):
            if len(lines) <= 2 or size <= 100: break
        size -= 6
        if size < 84: lines = wrap(d, title, F(84), 960)[:3]; f = F(84); break
    y = 150
    for i, l in enumerate(lines):
        d.text((60, y), l, font=f, fill=NAVY if i == 0 else BLUE)
        y += int(f.size * 1.14)
    y += 14
    sub = c.get('subtitle', '')
    if sub:
        sf = F(54)
        for l in wrap(d, sub, sf, 940)[:3]:
            d.text((62, y), l, font=sf, fill=NAVY); y += 76
    has = _illustration(im, ill.get('cover'), max(y + 10, 640))
    if not has:   # 일러스트가 없으면 '핫정보 체크' 로고 판으로 마무리
        _brand_panel(im, d, max(y + 40, 540), H - 190)
        d = ImageDraw.Draw(im)
    _source(im, d, brief, on_image=has)
    d = ImageDraw.Draw(im)
    _button(d, '옆으로 넘겨 확인하세요 →')
    return im


def _wrap_limit(d, text, f, maxw, maxlines):
    ls = wrap(d, text, f, maxw)
    if len(ls) > maxlines:
        ls = ls[:maxlines]
        while ls[-1] and tw(d, ls[-1] + '…', f) > maxw: ls[-1] = ls[-1][:-1]
        ls[-1] += '…'
    return ls


def content(brief, sec, idx, total, ill, last):
    im = Image.new('RGB', (W, H), CREAM); d = ImageDraw.Draw(im)
    _bar_header(d, idx, total, '생활정보')
    y = 150
    eb = sec.get('eyebrow', '')
    if eb:
        ef = F(34); w = tw(d, eb, ef) + 52
        d.rounded_rectangle((60, y, 60 + w, y + 58), radius=29, fill=SKY)
        d.text((86, y + 8), eb, font=ef, fill=BLUE); y += 82
    tf = fit_font(d, sec['title'], 960, 96, 64)
    for l in wrap(d, sec['title'], tf, 960)[:2]:
        d.text((60, y), l, font=tf, fill=NAVY); y += int(tf.size * 1.18)
    if sec.get('subtitle'):
        y += 4
        for l in _wrap_limit(d, sec['subtitle'], F(42, False), 960, 2):
            d.text((62, y), l, font=F(42, False), fill=GRAYB); y += 58
    y += 26
    has_ill = last and ill.get('closing') and Path(ill['closing']).exists()
    floor = 1160
    items = sec['items'][:3]
    # 항목 높이가 남은 공간에 맞도록 글자 크기를 줄입니다.
    for hs, ds, dl in ((50, 36, 3), (46, 33, 3), (42, 31, 2), (38, 28, 2)):
        hf, df = F(hs), F(ds, False)
        blocks = []
        for it in items:
            hl = _wrap_limit(d, it['heading'], hf, 800, 2)
            dls = _wrap_limit(d, it['detail'], df, 800, dl)
            h = 36 + len(hl) * int(hs * 1.2) + 10 + len(dls) * int(ds * 1.4) + 30
            blocks.append((hl, dls, h))
        if y + sum(b[2] for b in blocks) + 22 * (len(blocks) - 1) <= floor: break
    for hl, dls, h in blocks:
        d.rounded_rectangle((60, y, 1020, y + h), radius=36, fill=WHITE, outline=LINE, width=3)
        cx, cy = 126, y + 36 + int(hs * 0.6)
        d.ellipse((cx - 32, cy - 32, cx + 32, cy + 32), fill=BLUE)
        d.line((cx - 15, cy + 1, cx - 4, cy + 13, cx + 17, cy - 12), fill=WHITE, width=8, joint='curve')
        ty = y + 32
        for l in hl:
            d.text((184, ty), l, font=hf, fill=NAVY); ty += int(hs * 1.2)
        ty += 10
        for l in dls:
            d.text((184, ty), l, font=df, fill=GRAYB); ty += int(ds * 1.4)
        y += h + 22
    foot = sec.get('footer')
    if foot and y + 120 <= floor + 40:
        fl = _wrap_limit(d, foot, F(36), 860, 2)
        bh = 40 + len(fl) * 50
        d.rounded_rectangle((60, y + 6, 1020, y + 6 + bh), radius=30, fill=YELL)
        d.ellipse((90, y + 6 + bh // 2 - 24, 138, y + 6 + bh // 2 + 24), fill=(235, 170, 20))
        d.text((107, y + 6 + bh // 2 - 22), '!', font=F(40), fill=WHITE)
        ty = y + 6 + 20
        for l in fl:
            d.text((160, ty), l, font=F(36), fill=NAVY); ty += 50
        y += bh + 10
    drew = False
    if has_ill and H - 70 - (y + 20) >= 240:      # 글이 끝난 뒤 남는 자리가 충분할 때만 일러스트를 넣습니다
        drew = _illustration(im, ill['closing'], y + 20, H - 70, fade=0.22)
    _source(im, d, brief, on_image=drew)
    return im


def render(brief, out_dir, ill=None):
    ill = ill or {}
    out_dir = Path(out_dir); out_dir.mkdir(parents=True, exist_ok=True)
    secs = brief['sections']; total = 1 + len(secs)
    pages = [cover(brief, 1, total, ill)]
    for i, s in enumerate(secs):
        pages.append(content(brief, s, i + 2, total, ill, i == len(secs) - 1))
    for i, p in enumerate(pages, 1):
        p.save(out_dir / ('카드%02d.png' % i), optimize=True)
    return total
