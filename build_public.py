"""Copy map-prototype/site to _site for publishing, without the synthetic sample ships."""
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SRC, OUT = ROOT / "map-prototype" / "site", ROOT / "_site"
shutil.rmtree(OUT, ignore_errors=True)
shutil.copytree(SRC, OUT, ignore=shutil.ignore_patterns("ships.json"))
page = OUT / "index.html"
html = page.read_text()
html = html.replace("get('data/ships.json').catch(() => null)", "Promise.resolve(null)")  # no sample ships in public
page.write_text(html)
(OUT / ".nojekyll").write_text("")
print("built", OUT)
