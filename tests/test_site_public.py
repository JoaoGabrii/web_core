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
assert 'Sites profissionais e ' in home and 'sistemas sob medida.' in home
assert home.count('<h1>') == 1, "More than one main h1 heading"
assert 'WebCore | Criação de sites, sistemas e marketing digital' in home
assert 'DEMONSTRAÇÃO DE SISTEMA' in home, "Unlabeled illustrative performance numbers"
assert len(re.findall('data-plan-card="', home)) == 5, "Expected five services"

# Keep the compact narrative in its intended order, without breaking the selection flow.
sections = ('id="planos"', 'id="marketing"', 'id="processo"', 'id="portfolio"', 'id="orcamento"')
positions = [home.index(section) for section in sections]
assert positions == sorted(positions), "Homepage sections are not in the expected order"
assert "01 / SERVIÇOS" in home and "02 / COMO FUNCIONA" in home
assert "03 / PROJETOS" in home and "04 / ORÇAMENTO" in home
assert home.count('<ul class="feature-list">') == 5
assert '<div class="v2-about section">' not in home, "Redundant about section returned"
assert 'WEBCORE LANDING V4' in css, "Compact section styling not generated"
assert 'Dados de exemplo, não representam resultados reais' in home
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
