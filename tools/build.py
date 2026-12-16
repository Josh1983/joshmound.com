#!/usr/bin/env python3
"""Turn the design-canvas prototype (NextPrototype.dc.html) into a standalone static site.

The prototype's template markup (sc-if / sc-for / {{path}} bindings) is compiled into a Preact
render function; its script (constants + class Component extends DCLogic) is kept as is, with
DCLogic supplied as a thin Preact component. Uploaded files (/_blob/...) become local files.
"""
import hashlib, html, json, os, re, shutil, sys

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
SRC = sys.argv[1] if len(sys.argv) > 1 else os.path.join(REPO, 'src', 'NextPrototype.dc.html')
OUT = sys.argv[2] if len(sys.argv) > 2 else os.path.join(REPO, 'docs')
SITE_URL = 'https://joshmound.com/'

# files uploaded to the design canvas (/_blob/...) -> their copies in docs/ (relative paths, so the
# site also works from username.github.io/repo/). The files themselves live in docs/ and are kept between builds.
ASSETS = {
    '/_blob/795b3ddb6f102d016b08f2c325af9e8f': 'files/Mound_Stirrings_of_Revolt_JPH_2020.pdf',
    '/_blob/f37b168e17690c5d7d39f28fae18a932': 'images/cd-review-coach-1990.jpg',
    '/_blob/e9ccb1a69db95ac77c4156a502d4f978': 'images/previews-gray.png',
    '/_blob/c1c4daeb6123a414bd19c93a9b012f9b': 'images/previews-color.jpg',
}
KEEP = ['audio/Mound_Kahrl_Nightfly_WTJU_2026-06-16.m4a'] + list(ASSETS.values())

src = open(SRC, encoding='utf-8').read()

def between(s, a, b, start=0):
    i = s.index(a, start) + len(a)
    j = s.index(b, i)
    return s[i:j], j

helmet, hend = between(src, '<helmet>', '</helmet>')
template, _ = between(src, '</helmet>', '</x-dc>', hend)
m = re.search(r'<script type="text/x-dc"[^>]*data-props=\'([^\']*)\'[^>]*>', src)
props_spec = json.loads(m.group(1))
script = src[m.end():src.rindex('</script>')]
default_props = {k: v['default'] for k, v in props_spec.items() if not k.startswith('$')}

links = re.findall(r'<link [^>]*>', helmet)
style = between(helmet, '<style>', '</style>')[0]

# ---------- source fixes for the live site
for blob, path in ASSETS.items():
    template = template.replace(blob, path)
    script = script.replace(blob, path)
assert '/_blob/' not in template + script, 'an uploaded file is not mapped'
assert script.count('"/audio/') == 1
script = script.replace('"/audio/', '"audio/')

# the canvas board was 900px tall; a real page fills the window
assert template.count('min-height: 900px') == 1
template = template.replace('min-height: 900px', 'min-height: 100vh')

# email: assembled at runtime rather than written into the page
MAIL = '<a href="mailto:joshmound@gmail.com">joshmound@gmail.com</a>'
assert template.count(MAIL) == 1
template = template.replace(MAIL, '<a href="{{mailHref}}">{{mailText}}</a>')
assert 'joshmound@gmail.com' not in template + script

# ---------- template -> Preact
TAG = re.compile(r'<!--.*?-->|<(/?)([A-Za-z][\w:.-]*)((?:\s+[^\s=/>]+(?:\s*=\s*(?:"[^"]*"|\'[^\']*\'|[^\s>"\']+))?)*)\s*(/?)>', re.S)
ATTR = re.compile(r'([^\s=/>]+)(?:\s*=\s*(?:"([^"]*)"|\'([^\']*)\'|([^\s>"\']+)))?')
VOID = {'area', 'base', 'br', 'col', 'embed', 'hr', 'img', 'input', 'link', 'meta', 'source', 'track', 'wbr'}

class Node:
    def __init__(self, tag, attrs):
        self.tag, self.attrs, self.children = tag, attrs, []

def parse(t):
    root = Node('#root', [])
    stack = [root]
    pos = 0
    for mm in TAG.finditer(t):
        if mm.start() > pos:
            stack[-1].children.append(t[pos:mm.start()])
        pos = mm.end()
        if mm.group(0).startswith('<!--'):
            continue
        closing, tag, attrs, selfclose = mm.group(1), mm.group(2), mm.group(3), mm.group(4)
        if closing:
            if stack[-1].tag != tag:
                raise SystemExit(f'mismatched </{tag}>, open <{stack[-1].tag}> near: {t[max(0, mm.start()-120):mm.start()]!r}')
            stack.pop()
            continue
        al = []
        for a in ATTR.finditer(attrs):
            val = next((g for g in a.groups()[1:] if g is not None), None)
            al.append((a.group(1), val))
        n = Node(tag, al)
        stack[-1].children.append(n)
        if not selfclose and tag.lower() not in VOID:
            stack.append(n)
    if pos < len(t):
        stack[-1].children.append(t[pos:])
    assert len(stack) == 1, 'unclosed <' + stack[-1].tag + '>'
    return root

EXPR = re.compile(r'\{\{\s*([^}]*?)\s*\}\}')
IDENT = re.compile(r'[A-Za-z_$][\w$]*')

def acc(path, scope):
    if path in ('true', 'false', 'null') or re.fullmatch(r'-?\d+(\.\d+)?', path):
        return path
    parts = path.split('.')
    if not all(IDENT.fullmatch(p) for p in parts):
        raise SystemExit('unsupported expression {{' + path + '}}')
    base = parts[0] if parts[0] in scope else 'v.' + parts[0]
    return base + ''.join('?.' + p for p in parts[1:])

def js(s):
    return json.dumps(s, ensure_ascii=False)

def interp(s, scope, raw_single):
    ms = list(EXPR.finditer(s))
    if not ms:
        return js(s)
    if raw_single and len(ms) == 1 and ms[0].span() == (0, len(s)):
        return acc(ms[0].group(1), scope)
    pieces, pos = [], 0
    for mm in ms:
        if mm.start() > pos:
            pieces.append(js(s[pos:mm.start()]))
        pieces.append('S(' + acc(mm.group(1), scope) + ')')
        pos = mm.end()
    if pos < len(s):
        pieces.append(js(s[pos:]))
    return '(' + ' + '.join(pieces) + ')'

def attr(n, name):
    for k, v in n.attrs:
        if k == name:
            return v
    raise SystemExit(f'<{n.tag}> has no {name}')

def gen_children(children, scope):
    out = []
    for c in children:
        if isinstance(c, str):
            if c:
                out.append(interp(html.unescape(c), scope, False))
        elif c.tag == 'sc-if':
            cond = acc(EXPR.fullmatch(attr(c, 'value')).group(1), scope)
            out.append('(' + cond + ' ? [' + ', '.join(gen_children(c.children, scope)) + '] : null)')
        elif c.tag == 'sc-for':
            lst = acc(EXPR.fullmatch(attr(c, 'list')).group(1), scope)
            var = attr(c, 'as')
            assert IDENT.fullmatch(var)
            out.append('(' + lst + ' || []).map((' + var + ') => [' + ', '.join(gen_children(c.children, scope | {var})) + '])')
        elif c.tag.startswith('sc-'):
            raise SystemExit('unknown template tag <' + c.tag + '>')
        else:
            out.append(gen_el(c, scope))
    return out

BOOL_STRINGS = {'spellcheck', 'draggable'}

def gen_el(n, scope):
    props = []
    for name, val in n.attrs:
        if name.startswith('hint-'):
            continue
        if name == 'onChange' and n.tag in ('input', 'textarea'):
            name = 'onInput'          # the prototype's onChange fires on every keystroke
        if val is None:
            v = 'true'
        elif name in BOOL_STRINGS and val in ('true', 'false'):
            v = val
        else:
            v = interp(html.unescape(val), scope, True)
        props.append(js(name) + ': ' + v)
    kids = gen_children(n.children, scope)
    return '_h(' + js(n.tag) + ', ' + ('{' + ', '.join(props) + '}' if props else 'null') + (', ' + ', '.join(kids) if kids else '') + ')'

tree = parse(template)
tpl_js = 'function tpl(v) {\n  return [' + ', '.join(gen_children(tree.children, set())) + '];\n}\n'

# ---------- app.js
SITE_JS = r'''
const EMAIL = ['joshmound', 'gmail.com'].join('@');
const ROUTES = { politics: 1, music: 1, appearances: 1, iem: 1, contact: 1, find: 1 };
class Site extends Component {
  render() {
    const v = this.renderVals();
    v.mailText = EMAIL; v.mailHref = 'mailto:' + EMAIL;
    try { document.documentElement.style.background = v.desktop; } catch (e) {}
    return tpl(v);
  }
  openRoute(w) { if (w === 'find') this.openFind(); else if (w === 'info') this.go('info'); else this.go(w); }
  componentDidMount() {
    super.componentDidMount();
    const w = decodeURIComponent(location.hash.slice(1));
    if (ROUTES[w]) this.openRoute(w);
    this._hc = () => {
      const x = decodeURIComponent(location.hash.slice(1));
      const cur = (this.state || {}).win || 'info';
      if (ROUTES[x] && x !== cur) this.openRoute(x);
      else if (!x && cur !== 'info' && cur !== 'none') this.openRoute('info');
    };
    window.addEventListener('hashchange', this._hc);
  }
  componentWillUnmount() { super.componentWillUnmount(); window.removeEventListener('hashchange', this._hc); }
  componentDidUpdate(pp, ps) {
    super.componentDidUpdate(pp, ps);
    const w = (this.state || {}).win || 'info';
    const want = ROUTES[w] ? '#' + w : '';
    if ((location.hash || '') !== want) { try { history.replaceState(null, '', want || (location.pathname + location.search)); } catch (e) {} }
    const t = w === 'info' || w === 'none' ? 'Josh Mound' : 'Josh Mound · ' + this.winTitle(w);
    if (document.title !== t) document.title = t;
  }
}
'''
app = ('// JoshMoundWeb. Built from the NextPrototype design canvas by build.py.\n'
       "import { h as _h, render, Component as PreactComponent } from './vendor/preact.module.js';\n"
       "const S = (x) => (x == null || x === false ? '' : String(x));\n"
       'class DCLogic extends PreactComponent { render() { return tpl(this.renderVals()); } }\n'
       + script.strip('\n') + '\n\n' + tpl_js + SITE_JS
       + 'render(_h(Site, ' + json.dumps(default_props) + "), document.getElementById('app'));\n")

# a new address whenever app.js changes, so a cached old script is never paired with a new page
APP_VERSION = hashlib.sha256(app.encode('utf-8')).hexdigest()[:10]

# ---------- crawlable copy for search engines and readers without JavaScript
data_line = next(l for l in script.split('\n') if l.startswith('const DATA = '))
DATA = json.loads(data_line[len('const DATA = '):].rstrip().rstrip(';'))
bio_div = re.search(r'aria-label="Biography"[^>]*>\s*<div[^>]*>(.*?)</div>', template, re.S).group(1)
bio = re.sub(r'<button[^>]*>(.*?)</button>', r'\1', bio_div, flags=re.S)
bio = re.sub(r'\s(style|id|class|aria-[\w-]+|title)="[^"]*"', '', bio)
assert '{{' not in bio
def item_li(d):
    date, title, outlet = d[0], d[1], d[2]
    url = d[5]
    return f'<li><a href="{html.escape(url)}">{html.escape(title)}</a>, <i>{html.escape(outlet)}</i>, {html.escape(date)}</li>'
groups = [('Policy &amp; Politics', [d for d in DATA if d[6] != 'a' and d[4] == 'Policy & Politics']),
          ('Music &amp; Audio', [d for d in DATA if d[6] != 'a' and d[4] == 'Music & Audio']),
          ('Appearances', [d for d in DATA if d[6] == 'a'])]
assert sum(len(g[1]) for g in groups) == len(DATA), 'some pieces fall outside the three lists'
noscript = ('<noscript><div class="nojs"><h1>Josh Mound</h1><p>Writer · Historian · Teacher</p>' + bio
            + ''.join(f'<h2>{t}</h2><ul>' + ''.join(item_li(d) for d in g) + '</ul>' for t, g in groups)
            + '<h2>Contact</h2><p>joshmound at gmail dot com</p></div></noscript>')

DESC = ('Josh Mound, writer, historian and teacher: writing on taxes, inequality and the history of American social policy, '
        'plus audio gear reviews, IEM rankings and the stories behind classic albums.')
index = f'''<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Josh Mound</title>
<meta name="description" content="{html.escape(DESC)}">
<link rel="canonical" href="{SITE_URL}">
<meta property="og:type" content="website">
<meta property="og:url" content="{SITE_URL}">
<meta property="og:title" content="Josh Mound">
<meta property="og:description" content="{html.escape(DESC)}">
<meta property="og:image" content="{SITE_URL}images/share.png">
<meta property="og:image:width" content="1200">
<meta property="og:image:height" content="630">
<meta name="twitter:card" content="summary_large_image">
<meta name="theme-color" content="#545454">
<link rel="icon" href="favicon.svg" type="image/svg+xml">
<link rel="icon" href="favicon-32.png" sizes="32x32" type="image/png">
<link rel="apple-touch-icon" href="apple-touch-icon.png">
{chr(10).join(links)}
<style>
html,body{{margin:0;background:#545454}}
.nojs{{max-width:720px;margin:0 auto;padding:24px;background:#fff;font:15px/1.5 Helvetica,Arimo,Arial,sans-serif}}
{style.strip()}
</style>
</head>
<body>
<div id="app"></div>
{noscript}
<script type="module" src="app.js?v={APP_VERSION}"></script>
</body>
</html>
'''

# ---------- write
for path in KEEP:
    if not os.path.isfile(os.path.join(OUT, path)):
        raise SystemExit('missing ' + path + ' in ' + OUT + ' (add the file there once; builds keep it)')
os.makedirs(os.path.join(OUT, 'vendor'), exist_ok=True)
open(os.path.join(OUT, 'index.html'), 'w', encoding='utf-8').write(index)
open(os.path.join(OUT, 'app.js'), 'w', encoding='utf-8').write(app)
shutil.copy(os.path.join(HERE, 'preact/preact.module.js'), os.path.join(OUT, 'vendor/preact.module.js'))
shutil.copy(os.path.join(HERE, 'preact/LICENSE'), os.path.join(OUT, 'vendor/PREACT-LICENSE.txt'))
static = os.path.join(HERE, 'static')
if os.path.isdir(static):
    for root, _, files in os.walk(static):
        for f in files:
            rel = os.path.relpath(os.path.join(root, f), static)
            os.makedirs(os.path.join(OUT, os.path.dirname(rel)), exist_ok=True)
            shutil.copy(os.path.join(root, f), os.path.join(OUT, rel))
open(os.path.join(OUT, 'CNAME'), 'w').write('joshmound.com\n')
open(os.path.join(OUT, '.nojekyll'), 'w').write('')
print('built', OUT, 'app.js', len(app), 'bytes;', len(DATA), 'pieces')
