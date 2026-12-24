"""Vérifie que les archives FDJ sont téléchargeables depuis la machine courante."""
import io
from urllib.request import Request, urlopen

from app import GAMES, lire

for g in GAMES.values():
    with urlopen(Request(g["url"], headers={"User-Agent": "tirages-local"}), timeout=30) as r:
        contenu = r.read()
    tirages = lire(io.BytesIO(contenu))
    print(f"{g['titre']} : OK, {len(contenu)} octets, dernier tirage {tirages[-1]['date']:%d/%m/%Y}")
