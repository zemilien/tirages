"""Classement des numéros Loto / EuroMillions / EuroDreams depuis les règles de tirage actuelles (données FDJ)."""
import csv, html, io, sys, threading, time, zipfile
from datetime import date, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit
from urllib.request import Request, urlopen

DATA = Path(__file__).resolve().parent / "data"
BASE = "https://www.sto.api.fdj.fr/anonymous/service-draw-info/v3/documentations/1a2b3c4d-9876-4562-b3fc-2c963f66"
PORT = 8765
GAMES = {
    "loto": {"titre": "Loto", "url": BASE + "afp6", "jours": (0, 2, 5),
             "debut": date(2008, 10, 6), "anciennes": ["afm6", "afn6", "afo6"],
             "groupes": [("Numéros", [f"boule_{i}" for i in range(1, 6)], 49),
                         ("Numéro chance", ["numero_chance"], 10)]},
    "euro": {"titre": "EuroMillions", "url": BASE + "afe6", "jours": (1, 4),
             "debut": date(2016, 9, 27), "anciennes": ["afc6", "afd6"],
             "groupes": [("Numéros", [f"boule_{i}" for i in range(1, 6)], 50),
                         ("Étoiles", ["etoile_1", "etoile_2"], 12)]},
    "dreams": {"titre": "EuroDreams", "url": BASE + "afa5", "jours": (0, 3),
               "debut": date(2023, 11, 6), "anciennes": [],
               "groupes": [("Numéros", [f"boule_{i}" for i in range(1, 7)], 40),
                           ("Numéro Dream", ["numero_dream"], 5)]},
}
THEMES = {  # couleurs évoquant chaque jeu, sans logo
    "loto": ("#0089c4", "#eef8fd", "#e1232c", "#fff"),
    "euro": ("#0b1f6b", "#eef0f9", "#f5c400", "#0b1f6b"),
    "dreams": ("#8b25a8", "#f8eefb", "#e83e8c", "#fff"),
}
lock = threading.Lock()
tentatives, erreurs = {}, {}


def lire(source):
    with zipfile.ZipFile(source) as z:
        texte = z.read(z.namelist()[0]).decode("latin-1")
    tirages = []
    for ligne in csv.DictReader(io.StringIO(texte), delimiter=";"):
        ligne["date"] = datetime.strptime(ligne["date_de_tirage"], "%d/%m/%Y").date()
        tirages.append(ligne)
    return sorted(tirages, key=lambda t: t["date"])


def attendu(jeu):
    """Date du dernier tirage qui devrait être publié (après 22 h, heure du poste)."""
    d = (datetime.now() - timedelta(hours=22)).date()
    while d.weekday() not in GAMES[jeu]["jours"]:
        d -= timedelta(days=1)
    return d


def telecharger(url, fichier):
    with urlopen(Request(url, headers={"User-Agent": "tirages-local"}), timeout=30) as r:
        contenu = r.read()
    lire(io.BytesIO(contenu))[-1]  # archive valide et non vide avant remplacement
    DATA.mkdir(exist_ok=True)
    tmp = fichier.with_suffix(".tmp")
    tmp.write_bytes(contenu)
    tmp.replace(fichier)


def anciennes(jeu):
    """Archives closes : téléchargées une seule fois."""
    fichiers = []
    for code in GAMES[jeu]["anciennes"]:
        fichier = DATA / f"{jeu}-{code}.zip"
        if not fichier.exists():
            telecharger(BASE + code, fichier)
        fichiers.append(fichier)
    return fichiers


def actualiser(jeu, forcer=False):
    fichier = DATA / f"{jeu}.zip"
    with lock:
        complet = fichier.exists() and all((DATA / f"{jeu}-{c}.zip").exists() for c in GAMES[jeu]["anciennes"])
        if not forcer:
            if complet and lire(fichier)[-1]["date"] >= attendu(jeu):
                return
            if time.time() - tentatives.get(jeu, 0) < 900:  # au plus un essai par quart d'heure
                return
        tentatives[jeu] = time.time()
        try:
            anciennes(jeu)
            telecharger(GAMES[jeu]["url"], fichier)
            erreurs.pop(jeu, None)
        except Exception as e:  # on garde les anciens fichiers
            erreurs[jeu] = str(e)


def classement(tirages, colonnes, maximum):
    """[(numéro, sorties, dernière sortie)] du moins sorti au plus sorti."""
    stats = {n: [0, None] for n in range(1, maximum + 1)}
    for t in tirages:
        for c in colonnes:
            s = stats[int(t[c])]
            s[0] += 1
            s[1] = t["date"]
    return sorted(((n, *s) for n, s in stats.items()), key=lambda x: (x[1], x[2] or date.min, x[0]))


def combine(rangs):
    """[(score, rang, numéro, dernière sortie, rang d'ancienneté)], meilleur en premier.
    score = rang de rareté + rang d'ancienneté (1 = sorti il y a le plus longtemps)."""
    dates = sorted(x[2] or date.min for x in rangs)
    res = []
    for rang, (n, _, vu) in enumerate(rangs, 1):
        anciennete = dates.index(vu or date.min) + 1  # même date = même rang
        res.append((rang + anciennete, rang, n, vu, anciennete))
    return sorted(res)


def donnees(jeu):
    """Tous les tirages joués avec les règles actuelles, du plus ancien au plus récent."""
    fichiers = [DATA / f"{jeu}-{c}.zip" for c in GAMES[jeu]["anciennes"]] + [DATA / f"{jeu}.zip"]
    tirages = [t for f in fichiers for t in lire(f) if t["date"] >= GAMES[jeu]["debut"]]
    return sorted(tirages, key=lambda t: t["date"])


def boules(nom, numeros, classe):
    return f"<span class=nom>{nom}</span>" + "".join(f"<span class='boule {classe}'>{n}</span>" for n in numeros)


def page(actif, statique=False):
    corps = []
    liens = {"loto": "./", "euro": "euro.html", "dreams": "dreams.html"} if statique else {j: f"/?jeu={j}" for j in GAMES}
    maj = (f"Mis à jour le {datetime.now():%d/%m/%Y à %H:%M}." if statique
           else f"<a href='/actualiser?jeu={actif}'>Actualiser</a>")
    onglets = "".join(f"<a href='{liens[j]}' style='--t:{THEMES[j][0]}'{' class=actif aria-current=page' if j == actif else ''}>{g['titre']}</a>"
                      for j, g in GAMES.items())
    for jeu, g in [(actif, GAMES[actif])]:
        if not statique:
            actualiser(jeu)
        corps.append("<section>")
        if jeu in erreurs:
            corps.append(f"<p class=alerte>Téléchargement impossible : {html.escape(erreurs[jeu])}</p>")
        if not all(f.exists() for f in [DATA / f"{jeu}.zip"] + [DATA / f"{jeu}-{c}.zip" for c in g["anciennes"]]):
            corps.append("</section>")
            continue
        tirages = donnees(jeu)
        dernier = tirages[-1]["date"]
        corps.append(f"<p>{len(tirages)} tirages depuis le {tirages[0]['date']:%d/%m/%Y}. Dernier pris en compte : <b>{dernier:%d/%m/%Y}</b></p>")
        if dernier < attendu(jeu):
            corps.append(f"<p class=alerte>Tirage du {attendu(jeu):%d/%m/%Y} pas encore disponible.</p>")
        rares, mixtes, details = [], [], []
        for (nom, colonnes, maximum), classe in zip(g["groupes"], ("", "comp")):
            rangs = classement(tirages, colonnes, maximum)
            retenus = sorted(combine(rangs)[:len(colonnes)], key=lambda x: x[2])
            rares.append(boules(nom, sorted(x[0] for x in rangs[:len(colonnes)]), classe))
            mixtes.append(boules(nom, [x[2] for x in retenus], classe))
            for score, rang, n, vu, anciennete in retenus:
                depuis = f"{vu:%d/%m/%Y}<td>{(date.today() - vu).days}" if vu else "jamais<td>-"
                details.append(f"<tr><td>{nom}<td><b>{n}</b><td>{rang}<td>{depuis}<td>{anciennete}<td>{score}")
        corps.append(f"<div class=grille><h2>Grille 1 : les moins sortis</h2><p>{''.join(rares)}</p></div>")
        corps.append(f"<div class=grille><h2>Grille 2 : rang et date de sortie</h2><p>{''.join(mixtes)}</p>"
                     "<div class=defile><table><tr><th>Type<th>N°<th>Rang<th>Dernière sortie<th>Jours<th>Rang d'ancienneté<th>Score</tr>"
                     f"{''.join(details)}</table></div>"
                     "<p><small>Score = rang + rang d'ancienneté : plus il est bas, plus le numéro est rare et absent depuis longtemps.</small></p></div>")
        resultat = "".join(boules(nom, sorted(int(tirages[-1][c]) for c in colonnes), classe)
                           for (nom, colonnes, _), classe in zip(g["groupes"], ("", "comp")))
        corps.append(f"<div class=grille><h2>Dernier tirage : {dernier:%d/%m/%Y}</h2><p>{resultat}</p></div>")
        corps.append("<div class=groupes>")
        for nom, colonnes, maximum in g["groupes"]:
            corps.append(f"<table><caption>{nom}</caption><tr><th>Rang<th>N°<th>Sorties<th>Dernière</tr>")
            for rang, (n, total, vu) in enumerate(classement(tirages, colonnes, maximum), 1):
                corps.append(f"<tr><td>{rang}<td><b>{n}</b><td>{total}<td>{f'{vu:%d/%m/%Y}' if vu else 'jamais'}")
            corps.append("</table>")
        corps.append("</div></section>")
    c, fond, a, af = THEMES[actif]
    return f"""<!DOCTYPE html><html lang=fr><meta charset=utf-8>
<meta name=viewport content="width=device-width,initial-scale=1"><meta http-equiv=refresh content=3600>
<title>Numéros les moins sortis</title><style>
:root{{--c:{c};--fond:{fond};--a:{a};--af:{af}}}
body{{font-family:system-ui,sans-serif;margin:1.5rem;background:var(--fond);color:#222}}
header{{background:var(--c);color:#fff;border-radius:12px;padding:1rem 1.2rem;margin-bottom:1rem}}
header h1{{margin:0}} header p{{margin:.3rem 0 0;font-size:.95rem}} h2{{color:var(--c)}}
.grille{{background:#fff;border:1px solid #ddd;border-radius:8px;padding:0 1rem 1rem;margin-bottom:1rem}}
.grille p{{display:flex;flex-wrap:wrap;gap:.5rem;align-items:center}} .nom{{margin:0 .3rem 0 .8rem}} .nom:first-child{{margin-left:0}}
.boule{{display:inline-grid;place-items:center;width:2.5rem;height:2.5rem;border-radius:50%;background:var(--c);color:#fff;font-weight:700}}
.comp{{background:var(--a);color:var(--af)}}
.jeu-euro .boule.comp{{border-radius:0;clip-path:polygon(50% 0,63% 33%,100% 36%,72% 60%,82% 98%,50% 77%,18% 98%,28% 60%,0 36%,37% 33%);width:3rem;height:3rem}}
.jeu-loto .boule:not(.comp){{box-shadow:inset 0 0 0 3px #ffffff55}}
nav{{display:flex;gap:.3rem;border-bottom:3px solid var(--c);margin-bottom:1rem}}
nav a{{padding:.5rem 1.2rem;background:#fff;color:var(--t);font-weight:600;text-decoration:none;border-radius:6px 6px 0 0}}
nav a.actif{{background:var(--t);color:#fff}}
.groupes{{display:flex;flex-wrap:wrap;gap:1.5rem;align-items:flex-start}}
table{{border-collapse:collapse;background:#fff}} caption{{font-weight:600;padding:.3rem;color:var(--c)}} th{{background:var(--c);color:#fff}}
td,th{{border:1px solid #ddd;padding:.2rem .6rem;text-align:right}} .alerte{{color:#b00}}
.defile{{overflow-x:auto}}
@media (max-width:600px){{
body{{margin:.6rem;font-size:.9rem}} h1{{font-size:1.4rem}}
.groupes{{gap:.6rem}} td,th{{padding:.2rem .3rem}} .grille{{padding:0 .6rem .6rem}}
.boule{{width:2.3rem;height:2.3rem}} .grille .nom{{flex-basis:100%;margin:0}}
nav a{{flex:1;text-align:center;padding:.8rem}}
}}
</style><body class=jeu-{actif}><header><h1>{GAMES[actif]['titre']}</h1><p>Numéros les moins sortis</p></header>
<p>Tous les tirages joués avec les règles actuelles. {maj}</p>
<p>Les tirages sont indépendants : un numéro peu sorti n'a pas plus de chances de sortir.</p>
<nav>{onglets}</nav>
<main>{''.join(corps)}</main>
<footer><small>Site personnel et non officiel, sans lien avec la FDJ (La Française des Jeux), qui ne l'édite ni ne l'approuve. Loto, EuroMillions et EuroDreams sont des marques de leurs titulaires respectifs. Seuls les résultats publiés par la FDJ sur son site font foi.</small></footer>"""


class Page(BaseHTTPRequestHandler):
    def do_GET(self):
        url = urlsplit(self.path)
        actif = parse_qs(url.query).get("jeu", ["loto"])[0]
        if actif not in GAMES:
            actif = "loto"
        if url.path == "/actualiser":
            for jeu in GAMES:
                actualiser(jeu, forcer=True)
            self.send_response(303)
            self.send_header("Location", f"/?jeu={actif}")
            self.end_headers()
        elif url.path == "/":
            contenu = page(actif).encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(contenu)))
            self.end_headers()
            self.wfile.write(contenu)
        else:
            self.send_error(404)


def surveiller():
    while True:
        for jeu in GAMES:
            try:
                actualiser(jeu)
            except Exception as e:
                erreurs[jeu] = str(e)
        time.sleep(3600)


def generer(dossier):
    """Écrit le site statique ; échoue sans rien écrire si un téléchargement rate."""
    for jeu in GAMES:
        actualiser(jeu, forcer=True)
    if erreurs:
        sys.exit(f"Téléchargement impossible : {erreurs}")
    sortie = Path(dossier)
    sortie.mkdir(exist_ok=True)
    for jeu, nom in (("loto", "index.html"), ("euro", "euro.html"), ("dreams", "dreams.html")):
        (sortie / nom).write_text(page(jeu, statique=True), encoding="utf-8")
        print("écrit", sortie / nom)


def controler():
    for jeu, g in GAMES.items():
        tirages = donnees(jeu)
        assert len({t['date'] for t in tirages}) == len(tirages), 'dates en double'
        print(f"{g['titre']} : du {tirages[0]['date']:%d/%m/%Y} au {tirages[-1]['date']:%d/%m/%Y}")
        for nom, colonnes, maximum in g["groupes"]:
            c = classement(tirages, colonnes, maximum)
            total = sum(x[1] for x in c)
            assert total == len(tirages) * len(colonnes)
            print("  grille 2 :", sorted(x[2] for x in combine(c)[:len(colonnes)]))
            print(f"{g['titre']} / {nom} : {len(tirages)} tirages, total {total} OK, moins sortis",
                  [(n, k) for n, k, _ in c[:5]])


if __name__ == "__main__":
    if "--check" in sys.argv:
        controler()
    elif "--build" in sys.argv:
        generer(Path(__file__).resolve().parent / "site")
    else:
        threading.Thread(target=surveiller, daemon=True).start()
        print(f"http://127.0.0.1:{PORT}")
        ThreadingHTTPServer(("127.0.0.1", PORT), Page).serve_forever()
