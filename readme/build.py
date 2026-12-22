#!/usr/bin/env python3
"""README の画像（assets/ の生成分）と、README.md の目印の間を、公開データから作り直す。

使い方：python3 readme/build.py [--data FILE]
  --data FILE  GitHub から取る代わりに FILE（github.json）を使う（手元での見た目の確認用）
Actions では GITHUB_TOKEN を API に付ける。言語の割合は GraphQL なのでトークンが要る。
手元で個人のトークンを使わないこと（非公開のリポジトリが数に混ざる）。

Python の標準ライブラリだけで動く。字は readme/glyphs.json の輪郭（Geist・Geist Mono、OFL）を埋め込むので、
見る人の環境にフォントがなくても同じに見える。画像はすべて確かめてから書き換える。途中で止まれば何も変えない。
"""
import argparse, base64, datetime, html, json, os, re, subprocess, sys, unicodedata
import xml.etree.ElementTree as ET

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HERE = os.path.join(ROOT, 'readme')
ASSETS = os.path.join(ROOT, 'assets')
CONTENT = json.load(open(os.path.join(HERE, 'content.json'), encoding='utf-8'))
GLYPHS = json.load(open(os.path.join(HERE, 'glyphs.json'), encoding='utf-8'))
USER, OWNERS = CONTENT['user'], CONTENT['owners']
PAL = dict(CONTENT['palette'])
MAX_BYTES = 80_000
MAX_WORK_BYTES = 200_000  # 作品のタイルは画像を埋め込むので別枠
W = 840  # SVG の幅。スマホ（約 340px）では 0.4 倍になるので、字は 26 以上にする
GH = None

# 地と字は alabaster（#e8ebe4）の緑みのある灰を軸に、差し色はテーマカラー
THEMES = {
    'dark': dict(paper='#0e100f', card='#171a18', muted='#222623', fg=PAL['alabaster'], label='#c8ccc4', subtle='#91958d',
                 line='#232724', strong='#2f3430', accent=PAL['telemagenta'], logo='#ffffff',
                 tones=[PAL['telemagenta'], PAL['light-coral'], PAL['dark-turquoise'], PAL['green-sheen'], PAL['alabaster']]),
    'light': dict(paper=PAL['alabaster'], card='#dfe3da', muted='#d3d8cf', fg='#181a17', label='#454943', subtle='#5f635c',
                  line='#d2d6cd', strong='#bcc1b8', accent=PAL['telemagenta'], logo='#181a17',
                  tones=[PAL['telemagenta'], PAL['light-coral'], '#1fb3b6', PAL['green-sheen'], '#8d9189']),
}
GROW = ('@keyframes gy{from{transform:scaleY(0)}}@keyframes gx{from{transform:scaleX(0)}}@keyframes fi{from{opacity:0}}'
        '.gy{transform-box:fill-box;transform-origin:50% 100%;animation:gy .5s cubic-bezier(.2,0,0,1) both}'
        '.gx{transform-box:fill-box;transform-origin:0 50%;animation:gx .45s cubic-bezier(.2,0,0,1) both}'
        '.fi{animation:fi .6s ease-out both}')


class Stop(Exception):
    """作り直しを止める（何も書き換えない）"""


# ---- 取得 ----
def get(url, body=None):
    """curl で読む。トークンは引数に出さず、標準入力の設定で渡す"""
    cmd = ['curl', '-sSfL', '-m', '30', '--retry', '3', '--retry-delay', '5', '--retry-all-errors', '-K', '-']
    conf = ''
    if url.startswith('https://api.github.com/'):
        conf += 'header = "Accept: application/vnd.github+json"\n'
        if os.environ.get('GITHUB_TOKEN'):
            conf += f'header = "Authorization: Bearer {os.environ["GITHUB_TOKEN"]}"\n'
    if body is not None:
        cmd += ['-H', 'Content-Type: application/json', '--data-binary', json.dumps(body)]
    r = subprocess.run(cmd + [url], input=conf, capture_output=True, text=True)
    if r.returncode:
        raise Stop(f'取得できませんでした: {url}（{r.stderr.strip()}）')
    return r.stdout


def api(path):
    return json.loads(get('https://api.github.com/' + path))


def pages(path):
    """一覧を最後のページまで読む（path は per_page=100 を含む）"""
    out, n = [], 1
    while True:
        got = api(f'{path}&page={n}'); out += got
        if len(got) < 100: return out
        n += 1


def graphql(query, **variables):
    if not os.environ.get('GITHUB_TOKEN'):
        raise Stop('言語の割合には GITHUB_TOKEN が要ります（手元では --data を使う）')
    res = json.loads(get('https://api.github.com/graphql', dict(query=query, variables=variables)))
    if res.get('errors'):
        raise Stop(f'GraphQL の失敗: {res["errors"]}')
    return res['data']


def contributions():
    """プロフィールの貢献カレンダー（日ごとの数）"""
    page = get(f'https://github.com/users/{USER}/contributions')
    dates = {v: k for k, v in re.findall(r'data-date="(\d{4}-\d{2}-\d{2})" id="(contribution-day-component-\d+-\d+)"', page)}
    days = {}
    for target, text in re.findall(r'<tool-tip[^>]*for="(contribution-day-component-\d+-\d+)"[^>]*>([^<]*)</tool-tip>', page):
        m = re.match(r'([\d,]+) contributions?', text)
        if target in dates: days[dates[target]] = int(m[1].replace(',', '')) if m else 0
    if not days:
        raise Stop('貢献のカレンダーを読めませんでした（ページの作りが変わった可能性）')
    return dict(sorted(days.items()))


def languages():
    """コミットの多い言語の上位 5（年ごとに 100 リポジトリまで、全期間を足す）"""
    years = graphql('query($login:String!){user(login:$login){contributionsCollection{contributionYears}}}', login=USER)
    q = ('query($login:String!,$from:DateTime,$to:DateTime){user(login:$login){contributionsCollection(from:$from,to:$to){'
         'commitContributionsByRepository(maxRepositories:100){repository{primaryLanguage{name}}contributions{totalCount}}}}}')
    count = {}
    for y in years['user']['contributionsCollection']['contributionYears']:
        data = graphql(q, login=USER, **{'from': f'{y}-01-01T00:00:00Z', 'to': f'{y}-12-31T23:59:59Z'})
        for n in data['user']['contributionsCollection']['commitContributionsByRepository']:
            lang = n['repository']['primaryLanguage']
            if lang: count[lang['name']] = count.get(lang['name'], 0) + n['contributions']['totalCount']
    top = sorted(count.items(), key=lambda kv: (-kv[1], kv[0]))[:5]
    if not top:
        raise Stop('言語の割合を出せませんでした')
    total = sum(v for _, v in top)
    return [dict(name=k, share=round(v / total, 4)) for k, v in top]


def search_count(q):
    return api('search/issues?per_page=1&q=' + q.replace(' ', '+'))['total_count']


def stats():
    """Stats の内訳。どれも公開のリポジトリだけ"""
    pr, merged, pr_open = (search_count(f'author:{USER} type:pr'), search_count(f'author:{USER} type:pr is:merged'),
                           search_count(f'author:{USER} type:pr is:open'))
    iss, iss_open = search_count(f'author:{USER} type:issue'), search_count(f'author:{USER} type:issue is:open')
    commits = api(f'search/commits?per_page=1&q=author:{USER}')['total_count']
    commits_own = api(f'search/commits?per_page=1&q=author:{USER}+' + '+'.join(f'user:{o}' for o in OWNERS))['total_count']
    repos = []
    for o in OWNERS:
        kind = 'users' if o == USER else 'orgs'
        repos += [dict(owner=o, name=r['name'], stars=r['stargazers_count'], fork=r['fork'], lang=r['language'])
                  for r in pages(f'{kind}/{o}/repos?per_page=100&type=owner') if not r['private']]
    src = [r for r in repos if not r['fork']]
    stars = sorted([r for r in src if r['stars']], key=lambda r: (-r['stars'], r['name']))
    by_owner = [[o, sum(1 for r in src if r['owner'] == o)] for o in OWNERS]
    return dict(
        list=[r for r in repos if r['owner'] == USER],  # Projects のスター数と言語に使う
        commits=dict(total=commits, parts=[['Own repos', commits_own], ['Other repos', commits - commits_own]]),
        prs=dict(total=pr, parts=[['Merged', merged], ['Open', pr_open], ['Closed', pr - merged - pr_open]]),
        issues=dict(total=iss, parts=[['Closed', iss - iss_open], ['Open', iss_open]]),
        stars=dict(total=sum(r['stars'] for r in stars), parts=[[r['name'], r['stars']] for r in stars]),
        # 持ち主が 1 つなら、自分で作ったものとフォークに分ける
        repos=dict(total=len(src) if len(OWNERS) > 1 else len(repos),
                   parts=by_owner if len(OWNERS) > 1 else [['Sources', len(src)], ['Forks', len(repos) - len(src)]]),
    )


def load(data_file):
    global GH
    if data_file:
        GH = json.load(open(data_file, encoding='utf-8'))
    else:
        days = contributions()
        GH = dict(days=days, languages=languages(), stats=stats())
    GH['total'] = sum(GH['days'].values())


# ---- SVG ----
def mix(a, b, t):
    a, b = [int(a[i:i + 2], 16) for i in (1, 3, 5)], [int(b[i:i + 2], 16) for i in (1, 3, 5)]
    return '#' + ''.join(f'{round(x + (y - x) * t):02x}' for x, y in zip(a, b))


def safe(text):
    """字形のない字を近い字に置き換えるか落とす（外から来る名前のため）"""
    out = []
    for ch in unicodedata.normalize('NFKC', text):
        if ch in GLYPHS['sans/400']: out.append(ch)
        elif ch in '‘’': out.append("'")
        elif unicodedata.category(ch)[0] in 'LN': out.append('?')
    return ''.join(out)


class Svg:
    def __init__(s, h, theme, label, w=W, bg=True):
        s.bg = bg  # False なら地を敷かない（タイル用）
        s.h, s.w, s.c, s.label = h, w, THEMES[theme], label
        s.defs, s.body, s.motion = {}, [], False

    def _g(s, ch, fam, wt):
        k = (ch, fam, wt)
        if k not in s.defs:
            g = GLYPHS[f'{fam}/{wt}'].get(ch)
            if g is None: raise Stop(f'字形のない字: {ch!r}（{fam} {wt}）')
            s.defs[k] = (f'g{len(s.defs)}', g[0], g[1])
        return s.defs[k]

    def width(s, text, size, fam='sans', wt=400, ls=0):
        return sum(s._g(ch, fam, wt)[2] + ls * 1000 for ch in text) * size / 1000

    def text(s, text, x, y, size, fill, fam='sans', wt=400, ls=0, anchor='start', cls=None):
        if anchor == 'end': x -= s.width(text, size, fam, wt, ls)
        uses, cx = [], 0.0
        for ch in text:
            gid, d, adv = s._g(ch, fam, wt)
            if d: uses.append(f'<use href="#{gid}" x="{cx:.0f}"/>')
            cx += adv + ls * 1000
        c = f' class="{cls}"' if cls else ''
        s.body.append(f'<g{c} fill="{fill}" transform="translate({x:.1f} {y:.1f}) scale({size / 1000:g})">{"".join(uses)}</g>')
        return x + cx * size / 1000

    def add(s, *parts): s.body.extend(parts)

    def rule(s, y, strong=False, x=32, w=None):
        s.add(f'<rect x="{x}" y="{y}" width="{w or s.w - 64}" height="1" fill="{s.c["strong" if strong else "line"]}"/>')

    def svg(s):
        defs = ''.join(f'<path id="{gid}" d="{d}"/>' for gid, d, _ in s.defs.values() if d)
        css = f'<style>@media (prefers-reduced-motion:no-preference){{{GROW}}}</style>' if s.motion else ''
        return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{s.w}" height="{s.h}" viewBox="0 0 {s.w} {s.h}" role="img" '
                f'aria-label="{html.escape(s.label)}">{css}<defs>{defs}</defs>'
                + (f'<rect width="{s.w}" height="{s.h}" rx="2" fill="{s.c["paper"]}"/>' if s.bg else '') + ''.join(s.body) + '</svg>\n')


def anim(cls, delay):
    return f' class="{cls}" style="animation-delay:{delay:.3f}s"'


def sec_head(s, y, title, meta=None):
    """節の見出し：大きい題・右に補い・下に罫線。罫線の位置を返す"""
    c = s.c
    s.add(f'<rect x="32" y="{y + 8}" width="8" height="40" fill="{c["accent"]}"/>')
    s.text(title, 56, y + 44, 44, c['fg'], wt=500, ls=-.03)
    if meta: s.text(meta, s.w - 32, y + 44, 26, c['subtle'], anchor='end')
    s.rule(y + 72, strong=True)
    return y + 72


def sub_head(s, y, title, value=None, rule=True):
    c = s.c
    if rule: s.rule(y - 44)
    s.text(title, 32, y, 28, c['label'])
    if value: s.text(value, W - 32, y, 28, c['fg'], wt=500, anchor='end')


def arrow_link(s, text, y, color):
    """右端の行き先と、外へ出る矢印"""
    ax, ay = W - 32 - 12, y - 15
    s.add(f'<path d="M{ax} {ay + 12}L{ax + 12} {ay}M{ax + 3} {ay}H{ax + 12}V{ay + 9}" fill="none" stroke="{color}" stroke-width="2.2"/>')
    s.text(text, ax - 10, y, 26, color, anchor='end')


def wrap(s, text, size, maxw, sep=', '):
    lines, cur = [], ''
    for part in text.split(sep):
        nxt = cur + sep + part if cur else part
        if cur and s.width(nxt, size) > maxw: lines.append(cur + sep.rstrip()); cur = part
        else: cur = nxt
    return lines + [cur]


def host(url): return re.sub(r'^https?://', '', url).rstrip('/')


# ---- Hero・Footer ----
def wordmark(s, x, y_top, width, fill, cls=None):
    """名前を width いっぱいに置く。下端（ベースライン）を返す"""
    name, ls = CONTENT['name'], -.045
    size = width / (s.width(name, 1000, wt=600, ls=ls) / 1000)
    base = y_top + size * .76  # 小文字の l・h の上端を y_top に合わせる
    s.text(name, x, base, size, fill, wt=600, ls=ls, cls=cls)
    return base


LOGO = open(os.path.join(HERE, 'logo.svg'), encoding='utf-8').read()


def logo(s, x, y, width, fill, cls=None):
    """unlimi.sh のロゴ（readme/logo.svg、単色）を width の幅で置く。下端を返す"""
    vb = [float(v) for v in re.search(r'viewBox="([^"]+)"', LOGO)[1].split()]
    h = width * vb[3] / vb[2]
    inner = re.sub(r'<!--.*?-->', '', LOGO.split('>', 1)[1].rsplit('</svg>', 1)[0], flags=re.S)
    c = f' class="{cls}"' if cls else ''
    s.add(f'<svg{c} x="{x}" y="{y}" width="{width}" height="{h:.1f}" viewBox="{" ".join(f"{v:g}" for v in vb)}">'
          f'<g fill="{fill}">{inner.strip()}</g></svg>')
    return y + h


def band_hero(theme):
    c = THEMES[theme]; tag = CONTENT['tagline']; pal = CONTENT['palette']
    s = Svg(3000, theme, CONTENT['name'] + (' — ' + ' / '.join(tag) if tag else '')); s.motion = True
    y = logo(s, 32, 56, W - 64, c['logo'], cls='fi')
    y += 48; s.rule(y, strong=True)
    # テーマカラーの帯：左から順に伸びる。名前と色の値を下に
    gap, n = 8, len(pal); bw = (W - 64 - gap * (n - 1)) / n
    for i, (name, hexv) in enumerate(pal):
        x = 32 + i * (bw + gap)
        s.add(f'<rect{anim("gx", .35 + i * .07)} x="{x:.1f}" y="{y + 32}" width="{bw:.1f}" height="72" rx="2" fill="{hexv}"'
              + (f' stroke="{c["strong"]}"' if hexv.lower() == c['paper'].lower() else '') + '/>')
        label = name if s.width(name, 22) <= bw else name.split('-')[-1]
        s.text(label, x, y + 140, 22, c['label'])
        s.text(hexv, x, y + 172, 22, c['subtle'], fam='mono')
    y += 210; s.rule(y)
    for i, t in enumerate(tag): s.text(t, 32, y + 56 + i * 44, 30, c['fg'])
    ly = y + 56 + max(len(tag) - 1, 0) * 44
    arrow_link(s, host(CONTENT['site']), ly, c['subtle'])
    s.h = ly + 52
    return s


def band_footer(theme):
    c = THEMES[theme]; s = Svg(232, theme, f"{CONTENT['name']} — {host(CONTENT['site'])}")
    end = wordmark(s, 26, 44, 280, c['fg'])
    s.add(f'<rect x="{26 + 280 + 8}" y="{end - 14}" width="14" height="14" fill="{c["accent"]}"/>')  # 名前の後ろの点
    s.rule(152, strong=True)
    s.text(f"© {datetime.date.today().year} {CONTENT['name']}", 32, 196, 26, c['subtle'])
    s.text(host(CONTENT['site']), W - 32, 196, 26, c['subtle'], anchor='end')
    return s


# ---- GitHub ----
def draw_contrib(s, top, hmax=120):
    """週ごとの貢献数の棒（左から順に下から伸びる）。多い週ほど差し色に近い。月の数字の下端を返す"""
    c = s.c; days = list(GH['days'].items())
    weeks = [days[i:i + 7] for i in range(0, len(days), 7)]
    sums = [sum(n for _, n in w) for w in weeks]; peak = max(sums) or 1
    pitch, bw, base = (W - 64) / len(weeks), 9, top + hmax
    s.rule(base)
    for i, n in enumerate(sums):
        if n:
            h = max(2, hmax * n / peak)
            tone = mix(mix(c['muted'], c['accent'], .45), c['accent'], n / peak)
            s.add(f'<rect{anim("gy", i * .012)} x="{32 + i * pitch + (pitch - bw) / 2:.1f}" y="{base - h:.1f}" width="{bw}" height="{h:.1f}" rx="1" fill="{tone}"/>')
    prev = None
    for i, w in enumerate(weeks):
        m = int(w[0][0][5:7])
        if prev is not None and m != prev:
            s.text(str(m), 32 + i * pitch + (pitch - s.width(str(m), 26, 'mono')) / 2, base + 40, 26, c['subtle'], fam='mono')
        prev = m
    return base + 40


def stack_bar(s, y, shares, tones, t0):
    x = 32.0
    for i, (v, t) in enumerate(zip(shares, tones)):
        w = (W - 64) * v
        if w <= 0: continue
        s.add(f'<rect{anim("gx", t0 + i * .08)} x="{x:.1f}" y="{y}" width="{max(w - 3, 2):.1f}" height="12" rx="1" fill="{t}"/>'); x += w


def draw_langs(s, y, t0):
    c = s.c; langs, tones = GH['languages'], c['tones']
    stack_bar(s, y, [l['share'] for l in langs], tones, t0)
    for i, (l, t) in enumerate(zip(langs, tones)):
        col, row = i // 3, i % 3
        x0, x1, ry = 32 + col * 408, 32 + col * 408 + 368, y + 40 + row * 48
        if row: s.rule(ry, x=x0, w=368)
        s.add(f'<rect x="{x0}" y="{ry + 16}" width="16" height="16" rx="1" fill="{t}"/>')
        s.text(safe(l['name']), x0 + 30, ry + 34, 28, c['fg'])
        s.text(f"{l['share'] * 100:.1f}%", x1, ry + 34, 28, c['label'], fam='mono', anchor='end')
    return y + 40 + 3 * 48


def stats_rows():
    S = GH['stats']
    return [('Commits', S['commits']), ('Pull requests', S['prs']), ('Issues', S['issues']),
            ('Stars', S['stars']), ('Repositories', S['repos'])]


def fold(parts, n=3):
    return parts if len(parts) <= n + 1 else parts[:n] + [[f'{len(parts) - n} others', sum(v for _, v in parts[n:])]]


def draw_stats(s, y, t0):
    c = s.c; tones = c['tones']
    for i, (label, d) in enumerate(stats_rows()):
        parts = [[safe(k), v] for k, v in fold(d['parts'])]
        if i: s.rule(y)
        s.text(label, 32, y + 52, 28, c['label'])
        s.text(f"{d['total']:,}", W - 32, y + 56, 40, c['fg'], fam='mono', anchor='end')
        if d['total']: stack_bar(s, y + 80, [v / d['total'] for _, v in parts], tones, t0 + i * .15)
        x, ly = 32.0, y + 132
        for (name, v), t in zip(parts, tones):
            num = f'{v:,}'
            w = 24 + s.width(name, 26) + 10 + s.width(num, 26, 'mono')
            if x > 32 and x + w > W - 32: x, ly = 32.0, ly + 40
            s.add(f'<rect x="{x:.0f}" y="{ly - 18}" width="14" height="14" rx="1" fill="{t}"/>')
            s.text(name, x + 24, ly, 26, c['label'])
            s.text(num, x + 24 + s.width(name, 26) + 10, ly, 26, c['fg'], fam='mono')
            x += w + 32
        y = ly + 34
    return y


def alt_github():
    contrib = f"Contributions in the last year: {GH['total']:,}"
    langs = 'Top languages by commit: ' + ', '.join(f"{l['name']} {l['share'] * 100:.1f}%" for l in GH['languages'])
    st = 'Stats: ' + '; '.join(f"{label} {d['total']:,} (" + ', '.join(f'{n} {v:,}' for n, v in fold(d['parts'])) + ')'
                               for label, d in stats_rows())
    return contrib, langs, st


def band_github(theme):
    s = Svg(3000, theme, ' / '.join(alt_github())); s.motion = True
    sec_head(s, 40, 'GitHub', '@' + USER)
    sub_head(s, 176, 'Contributions in the last year', f"{GH['total']:,}", rule=False)
    y = draw_contrib(s, 204)
    sub_head(s, y + 76, 'Top languages by commit')
    y = draw_langs(s, y + 104, t0=.75)
    sub_head(s, y + 76, 'Stats')
    y = draw_stats(s, y + 92, t0=1.2)
    s.h = y + 24
    return s


# ---- Projects・Works ----
TW = W // 2  # タイルは 2 枚ずつ隙間なく並べ、溝は画像の中に取る


def band_head(theme, title, meta):
    s = Svg(136, theme, title); sec_head(s, 40, title, meta)
    return s


def tile_base(theme, h, side, label):
    """タイルの地。(Svg, カードの左端, 右端) を返す"""
    s = Svg(h, theme, label, w=TW, bg=False)
    x0, x1 = (0, TW - 4) if side == 'left' else (4, TW)
    s.add(f'<clipPath id="card"><rect x="{x0}" width="{x1 - x0}" height="{h}" rx="2"/></clipPath>'
          f'<rect x="{x0}" width="{x1 - x0}" height="{h}" rx="2" fill="{s.c["card"]}"/>')
    return s, x0, x1


def fit_text(s, text, x, y, size, maxw, fill):
    """枠に収まらない名前は縮める"""
    k = maxw / s.width(text, size, wt=500, ls=-.02)
    s.text(text, x, y, size * min(1, k), fill, wt=500, ls=-.02)


def project_info(p):
    """(言語, スター数)。公開リポジトリの一覧にないもの（改名など）は止める"""
    for r in GH['stats']['list']:
        if r['name'] == p['repo']: return r['lang'] or '', r['stars']
    raise Stop(f"projects のリポジトリが公開の一覧にありません: {p['repo']}")


def star(x, y, size, fill):
    pts = [(12, 2), (15.1, 8.6), (22, 9.5), (16.9, 14.4), (18.2, 21.5), (12, 18), (5.8, 21.5), (7.1, 14.4), (2, 9.5), (8.9, 8.6)]
    return f'<path transform="translate({x:.1f} {y:.1f}) scale({size / 24:g})" fill="{fill}" d="M{"L".join(f"{a} {b}" for a, b in pts)}Z"/>'


def tile_project(theme, i, p):
    lang, stars = project_info(p); c = THEMES[theme]
    s, x0, x1 = tile_base(theme, 264, 'right' if i % 2 else 'left', alt_project(p))
    s.add(f'<rect x="{x0}" width="{x1 - x0}" height="6" fill="{c["tones"][i % 4]}" clip-path="url(#card)"/>')
    fit_text(s, p['repo'], x0 + 28, 66, 40, x1 - x0 - 56, c['fg'])
    lines = wrap(s, p['desc'], 26, x1 - x0 - 56, ' ')
    if len(lines) > 3: raise Stop(f"projects の desc が長すぎます（3 行まで）: {p['repo']}")
    for j, t in enumerate(lines): s.text(t, x0 + 28, 112 + j * 36, 26, c['label'])
    s.text(safe(lang), x0 + 28, 236, 26, c['subtle'], fam='mono')
    if stars:
        num = f'{stars:,}'; w = s.width(num, 26, 'mono')
        s.text(num, x1 - 28, 236, 26, c['fg'], fam='mono', anchor='end')
        s.add(star(x1 - 28 - w - 32, 215, 24, c['accent']))
    return s


def tile_work(theme, i, k):
    c = THEMES[theme]; s, x0, x1 = tile_base(theme, 352, 'right' if i % 2 else 'left', alt_work(k))
    data = base64.b64encode(open(os.path.join(HERE, 'works', k['slug'] + '.jpg'), 'rb').read()).decode()
    s.add(f'<image x="{x0}" width="{x1 - x0}" height="234" preserveAspectRatio="xMidYMid slice" clip-path="url(#card)" href="data:image/jpeg;base64,{data}"/>')
    s.text(k['category'], x0 + 28, 280, 26, c['subtle'])
    fit_text(s, k['name'], x0 + 28, 324, 36, x1 - x0 - 56, c['fg'])
    return s


def alt_project(p):
    lang, stars = project_info(p)
    return f"{p['repo']} — {p['desc']}" + (f' ({lang})' if lang else '') + (f', {stars:,} star' + ('s' if stars != 1 else '') if stars else '')


def alt_work(k): return f"{k['name']} — {k['category']}"


# ---- Toolbox ----
def band_toolbox(theme):
    c = THEMES[theme]; rows = CONTENT['toolbox']; probe = Svg(1, theme, '')
    lines = [(k, wrap(probe, v, 28, W - 32 - 260)) for k, v in rows]
    h = 112 + sum(len(v) * 42 + 30 for _, v in lines) + 32
    s = Svg(h, theme, 'Toolbox: ' + ' / '.join(f'{k}: {v}' for k, v in rows))
    y = sec_head(s, 40, 'Toolbox')
    for i, (k, vs) in enumerate(lines):
        if i: s.rule(y)
        s.text(k, 32, y + 46, 26, c['label'])
        for j, t in enumerate(vs): s.text(t, 260, y + 46 + j * 42, 28, c['fg'])
        y += len(vs) * 42 + 30
    return s


# ---- まとめ ----
def images():
    out = {}
    for t in THEMES:
        out[f'hero-{t}.svg'] = band_hero(t)
        out[f'projects-{t}.svg'] = band_head(t, 'Projects', f'@{USER}')
        for i, p in enumerate(CONTENT['projects']): out[f'project-{i + 1}-{t}.svg'] = tile_project(t, i, p)
        out[f'works-{t}.svg'] = band_head(t, 'Works', host(CONTENT['site']))
        for i, k in enumerate(CONTENT['works']): out[f'work-{i + 1}-{t}.svg'] = tile_work(t, i, k)
        out[f'github-{t}.svg'] = band_github(t)
        if CONTENT['toolbox']: out[f'toolbox-{t}.svg'] = band_toolbox(t)
        out[f'footer-{t}.svg'] = band_footer(t)
    return {k: v.svg() for k, v in out.items()}


def pic(base, alt, href=None, width='100%'):
    p = (f'<picture><source media="(prefers-color-scheme: dark)" srcset="assets/{base}-dark.svg">'
         f'<img src="assets/{base}-light.svg" width="{width}" alt="{html.escape(alt)}"></picture>')
    return f'<a href="{href}">{p}</a>' if href else p


def blocks():
    tb = CONTENT['toolbox']
    # 2 枚ずつ並べるので、タイルの間に空白や改行を入れない（50% + 50% を超えて折り返す）
    projects = ''.join(pic(f'project-{i + 1}', alt_project(p), f"https://github.com/{USER}/{p['repo']}", '50%') for i, p in enumerate(CONTENT['projects']))
    works = ''.join(pic(f'work-{i + 1}', alt_work(k), f"{CONTENT['site']}/{k['slug']}/", '50%') for i, k in enumerate(CONTENT['works']))
    return dict(
        projects=pic('projects', 'Projects', f'https://github.com/{USER}?tab=repositories') + '\n' + projects,
        works=pic('works', 'Works', CONTENT['site']) + '\n' + works,
        hero=pic('hero', CONTENT['name'] + ' — ' + ', '.join(f'{n} {h}' for n, h in CONTENT['palette']), CONTENT['site']),
        github=pic('github', 'GitHub — ' + ' / '.join(alt_github()), f'https://github.com/{USER}'),
        toolbox=pic('toolbox', 'Toolbox — ' + ' / '.join(f'{k}: {v}' for k, v in tb)) if tb else '',
        footer=pic('footer', f"{CONTENT['name']} — {host(CONTENT['site'])}", CONTENT['site']),
    )


def fill(readme, parts):
    for name, body in parts.items():
        pat = re.compile(f'(<!-- {name}:start -->).*?(<!-- {name}:end -->)', re.S)
        if len(pat.findall(readme)) != 1:
            raise Stop(f'README.md に目印 <!-- {name}:start --> / <!-- {name}:end --> が 1 組ありません')
        readme = pat.sub(lambda m: m[1] + ('\n' + body + '\n' if body else '\n') + m[2], readme)
    return readme


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--data', help='GitHub から取る代わりに使う github.json')
    ap.add_argument('--out', default=ASSETS, help='画像を書くフォルダー（既定は assets/）')
    ap.add_argument('--no-readme', action='store_true', help='README.md を書き換えない')
    args = ap.parse_args()
    try:
        load(args.data)
        svgs = images()
        readme_path = os.path.join(ROOT, 'README.md')
        readme = fill(open(readme_path, encoding='utf-8').read(), blocks())
        for name, text in svgs.items():
            limit = MAX_WORK_BYTES if name.startswith('work-') else MAX_BYTES
            if len(text.encode()) > limit: raise Stop(f'{name} が {limit:,} バイトを超えました')
            ET.fromstring(text)
    except Stop as e:
        sys.exit(f'止めました（何も変えていません）: {e}')
    os.makedirs(args.out, exist_ok=True)
    for name, text in svgs.items():
        open(os.path.join(args.out, name), 'w', encoding='utf-8').write(text)
    if not args.no_readme: open(readme_path, 'w', encoding='utf-8').write(readme)
    print(f"画像 {len(svgs)} 枚（最大 {max(len(t.encode()) for t in svgs.values()):,} バイト）を作りました")


if __name__ == '__main__':
    main()
