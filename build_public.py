"""Copy map-prototype/site to _site for publishing.

Ships: only a live AIS snapshot (sample: false) is published. The synthetic sample ships never are.
ships.json is not kept in the repository (see .gitignore), so no history of positions builds up.
"""
import json
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SRC, OUT = ROOT / "map-prototype" / "site", ROOT / "_site"
shutil.rmtree(OUT, ignore_errors=True)
shutil.copytree(SRC, OUT, ignore=shutil.ignore_patterns("ships.json"))
ships = SRC / "data" / "ships.json"
live = ships.exists() and json.loads(ships.read_text()).get("sample") is False
if live:
    shutil.copy(ships, OUT / "data" / "ships.json")
else:
    page = OUT / "index.html"
    page.write_text(page.read_text().replace("get('data/ships.json').catch(() => null)", "Promise.resolve(null)"))
(OUT / ".nojekyll").write_text("")
print("built", OUT, "with live ships" if live else "without ships")
