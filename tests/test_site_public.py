"""Build-time checks for the public WebCore website."""
from pathlib import Path
from html.parser import HTMLParser
import re
import subprocess
import tempfile

root = Path(__file__).resolve().parent.parent
public = root / "dist"
home = (public / "index.html").read_text(encoding="utf-8")
css = (public / "static" / "style.css").read_text(encoding="utf-8")
privacy = (public / "privacidade.html").read_text(encoding="utf-8")

assert '{% block' not in home, "Unrendered Jinja remains"
assert '<html lang="pt-BR">' in home, "Wrong page language"
assert 'Tecnologia para' in home and 'Do seu jeito.' in home
assert home.count("<h1") == 1, "Expected exactly one main heading"
assert 'WebCore | Sites e sistemas para negócios reais' in home
assert 'Nomad’s Barbell Club' in home and 'Luar Circus' in home, 'Portfolio projects missing'
assert len(re.findall('data-plan-card="', home)) == 5, "Expected five services"
assert len(re.findall('class="choose-plan"', home)) == 5, "Five service buttons needed"
assert all(('id="' + x + '"') in home for x in ("cart-count","marketing-add","growth-combo","orcamento-form","quote-preview","whatsapp-first")), "Missing quote JS controls"
assert home.count('<h1') == 1
# Reversible WebCore semicolon brand experiment, header/footer and favicon.
assert 'webcore-semicolon.svg' in home
assert home.count('brand-semicolon') == 2
assert 'wc-monogram' not in home
assert 'href="/static/webcore-semicolon.svg?v=brand-1"' in home
assert (public / "static" / "webcore-semicolon.svg").stat().st_size > 300
assert (public / "static" / "webcore-brand-experiment.css").stat().st_size > 1000
assert 'webcore-brand-experiment.css?v=1' in home


# Keep the compact narrative in its intended order, without breaking the selection flow.
sections = ('id="planos"', 'id="marketing"', 'id="processo"', 'id="portfolio"', 'id="orcamento"')
positions = [home.index(section) for section in sections]
assert positions == sorted(positions), "Homepage sections are not in the expected order"
assert 'PRESENÇA DIGITAL' in home and 'COMO TRABALHAMOS' in home
assert 'PROJETOS' in home and 'VAMOS CONVERSAR' in home
assert home.count('<ul class="feature-list">') == 5
assert 'No decorative step numbers' in (public / 'static' / 'webcore-v5.css').read_text(encoding='utf-8')
# Ignore embedded demonstration images and scripts when checking visible labels.
readable_html = re.sub(r'data:image/[^"\\s]+', '[embedded-image]', home)
readable_html = re.sub(r'<script\\b[^>]*>[\\s\\S]*?</script>', '', readable_html)
assert not re.search(r'(?:0[1-5]\\s*/\\s*|class="neo-index"|<span>0[1-4]</span>)', readable_html), 'Decorative numbering reintroduced'
assert 'neo-hero' in home and 'neo-services' in home and 'neo-marketing' in home
assert 'WEBCORE LANDING V4' in css, "Base styles unavailable"
new_css = (public / 'static' / 'webcore-v5.css').read_text(encoding='utf-8')
assert 'Premium editorial design' in new_css and '@media(max-width:720px)' in new_css and '@media(max-width:900px)' in new_css
assert 'WEBCORE V5.1' in new_css and 'max-height:790px' in new_css, 'Notebook fit styles missing'
assert 'WEBCORE SERVICES V6' in new_css, 'Responsive services layout missing'
assert '@media(min-width:1000px) and (max-height:800px)' in new_css, 'Notebook viewport breakpoint missing'
assert '@media(min-width:721px) and (max-width:999px)' in new_css, 'Tablet layout breakpoint missing'
assert 'min-height:0;padding-block:40px 49px' in new_css, 'Zoom/mobile natural scroll behavior missing'
assert 'Ajuste pontual aprovado: separação do símbolo +' in new_css, 'Bullet alignment correction missing'
assert 'WEBCORE HEADER ALIGNMENT PATCH' not in new_css, 'Unapproved header changes reintroduced'
assert 'webcore-v5.css?v=services-fit-2' in home, 'New layout CSS is not loaded'
assert 'Alunas fictícias' in home, 'Portfolio demo must identify sample data'
assert '<h1>Política de Privacidade</h1>' in privacy
assert 'webcoredigital@outlook.com' in privacy

for target in ("planos", "marketing", "portfolio", "processo", "orcamento"):
    assert f'id="{target}"' in home, f"Missing anchor {target}"
    assert f'href="#{target}"' in home, f"Missing link {target}"

for filename in ("projeto-nomads.html", "projeto-luar.html", "privacidade.html"):
    assert (public / filename).exists(), f"Missing published page: {filename}"

# Any replaced copy inside the inline quote script must remain valid JavaScript.
scripts = re.findall(r'<script(?:\s[^>]*)?>(.*?)</script\s*>', home, re.DOTALL | re.I)
assert scripts, "Site inline JavaScript is missing"
with tempfile.TemporaryDirectory() as directory:
    for index, code in enumerate(scripts):
        script = Path(directory) / f"inline-{index}.js"
        script.write_text(code, encoding="utf-8")
        subprocess.run(["node", "--check", str(script)], check=True)

print(f"Website checked: {len(home):,} HTML chars, {len(css):,} CSS chars, {len(scripts)} inline scripts.")
