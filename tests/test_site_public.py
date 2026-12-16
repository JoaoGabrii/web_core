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
assert 'Soluções digitais para <em>seu negócio crescer.</em>' in home
assert home.count("<h1") == 1, "Expected exactly one main heading"
assert 'WebCore | Sites e sistemas para negócios reais' in home
assert 'Nomad’s Barbell Club' in home and 'Luar Circus' in home, 'Portfolio projects missing'
assert len(re.findall('data-plan-card="', home)) == 5, "Expected five services"
assert len(re.findall('class="choose-plan"', home)) == 5, "Five service buttons needed"
assert all(('id="' + x + '"') in home for x in ("cart-count","marketing-add","growth-combo","orcamento-form","quote-preview","whatsapp-first")), "Missing quote JS controls"
assert home.count('<h1') == 1
# Approved faceted W identity and browser icon.
assert home.count("brand-faceted") == 2
brand_sources = re.findall(r'<img src="(/static/webcore-w\.svg\?v=[^"]+)"', home)
assert len(brand_sources) >= 2, "Header and footer brand must be present"
favicon = re.search(r'<link rel="icon"[^>]*href="([^"]+)"', home)
assert favicon and all(src == favicon.group(1) for src in brand_sources), "Brand and favicon must share the same asset URL"
assert (public / "static" / "webcore-w.svg").read_text().startswith("<svg")
assert (public / "static" / "favicon.svg").read_text().startswith("<svg")
assert "webcore-brand-2026.css" in home
brand_css = (public / "static" / "webcore-brand-2026.css").read_text(encoding="utf-8")
assert all(x in brand_css for x in ("Archivo", "#243238", "#168C84", "#43C6B5", "#B8C2C5", "#FFFFFF", "prefers-reduced-motion"))
assert all(f'id="{x}"' in home for x in ("sobre", "faq"))


# Keep the editorial narrative and the original selection flow.
sections = ('id="servicos"', 'id="planos"', 'id="portfolio"', 'id="sobre"', 'id="marketing"', 'id="faq"', 'id="orcamento"')
positions = [home.index(section) for section in sections]
assert positions == sorted(positions), "Homepage sections are not in the expected order"
assert 'id="processo"' not in home
assert 'class="neo-card-top"' not in home, 'Redundant plan labels reintroduced'
assert home.count('class="neo-card-icon"') == 5, 'Five plan icons required'
assert 'class="neo-kicker"' not in home
assert home.count('<ul class="feature-list">') == 5
assert 'No decorative step numbers' in (public / 'static' / 'webcore-v5.css').read_text(encoding='utf-8')
# Ignore embedded demonstration images and scripts when checking visible labels.
readable_html = re.sub(r'data:image/[^"\\s]+', '[embedded-image]', home)
readable_html = re.sub(r'<script\\b[^>]*>[\\s\\S]*?</script>', '', readable_html)
assert not re.search(r'(?:0[1-5]\\s*/\\s*|class="neo-index"|<span>0[1-4]</span>)', readable_html), 'Decorative numbering reintroduced'
assert 'neo-hero' in home and 'neo-services' in home and 'neo-marketing' in home
assert home.count('class="wc-service"') == 4, 'Four illustrated service categories required'
assert home.count('class="wc-benefit"') == 3
assert 'href="#servicos"' in home and 'data-wc-motion' in brand_css and 'threshold:0.15' in home
assert re.search(r'webcore-brand-2026\.css\?v=[^"\s]+', home), 'Versioned brand styles missing'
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

for target in ("planos", "marketing", "portfolio", "orcamento"):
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

assert 'CRIAÇÃO DE SITES E SISTEMAS' not in home
assert 'wc-hero-v3' in home and 'wc-art-title' in home
assert 'id="apresentacao"' not in home and 'id="diferenciais"' not in home
assert '.pf-card,.wc-values-grid' not in home

assert 'Sites e páginas de vendas' in home and 'landing page' in home
assert 'Criamos soluções digitais para <em>fazer seu negócio crescer.</em>' in home
assert 'Atraia <em>mais clientes.</em>' in home
assert 'href="#processo"' not in home
