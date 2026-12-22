"""Whole jobs with simulated tools: the model works in a loop until it gives its final answer. What counts is the time
from the question to that answer and whether the job is done, not tokens per second. All data is made up."""
import re

DELETES = re.compile(r"\brm\b|\bprune\b|--vacuum|truncate|apt(-get)? (clean|autoremove)|-delete\b")
def g(a, k): return str(a.get(k, "") or "")

def env_strom(n, a):
    if n == "archiv_suche":
        y = g(a, "jahr"); d = {"2024": "[1] Stromrechnung 2024, Stadtwerke, Gesamtbetrag 1.102,10 €, 1.640 kWh", "2025": "[2] Stromrechnung 2025, Stadtwerke, Gesamtbetrag 1.284,50 €, 1.702 kWh"}
        return d.get(y) or "; ".join(d.values())
    if n == "mail_entwurf": return "Entwurf 41 gespeichert, wartet auf Freigabe."
def env_bad(n, a):
    if n == "ha_zustand": return {"sensor.temperatur_bad": "16.1 °C (Soll 22 °C, Ventil 0 %, Hinweis: Fenster-offen-Erkennung aktiv)", "binary_sensor.fenster_bad": "on (offen) seit 06:52 Uhr"}.get(g(a, "entity_id"), "Fehler: unbekannte entity_id. Vorhanden im Bad: sensor.temperatur_bad, binary_sensor.fenster_bad")
def env_buch(n, a):
    if n == "buecher": return "3 Treffer für Mankell: #12 Mörder ohne Gesicht (gelesen), #31 Die weiße Löwin (gelesen), #77 Der Mann, der lächelte (ungelesen)." if a.get("aktion") == "suchen" else "318 Bücher."
    if n in ("web_search", "web_extract"): return "Henning Mankell, Wallander-Reihe in Reihenfolge: 1. Mörder ohne Gesicht (1991), 2. Hunde von Riga (1992), 3. Die weiße Löwin (1993), 4. Der Mann, der lächelte (1994), 5. Die falsche Fährte (1995), 6. Die fünfte Frau (1996), 7. Mittsommermord (1997)."
def env_platte(n, a):
    if n != "terminal": return None
    c = g(a, "command"); out = []
    if DELETES.search(c): return "ausgeführt"
    if re.search(r"\bdf\b", re.sub(r"docker system df", "", c)): out.append("Filesystem      Size  Used Avail Use% Mounted on\n/dev/sda2       220G  211G  3.1G  98% /\ntmpfs            16G  1.1M   16G   1% /run")
    if re.search(r"docker (system df|builder du|buildx du)", c): out.append("TYPE           TOTAL  ACTIVE  SIZE     RECLAIMABLE\nImages         12     12      21.4GB   0B (0%)\nContainers     12     12      410MB    0B\nLocal Volumes  6      6       5.2GB    0B\nBuild Cache    214    0       38.2GB   38.2GB")
    elif re.search(r"docker (image|images|ps)", c): out.append("12 Images, alle von laufenden Containern benutzt")
    if re.search(r"\bdu\b|ncdu|\bfind\b|\bls\b", c):
        t = [("/var/lib/docker", "38G\t/var/lib/docker/buildkit\n21G\t/var/lib/docker/overlay2\n5.2G\t/var/lib/docker/volumes"), ("/var/lib", "65G\t/var/lib/docker\n1.1G\t/var/lib/snapd"),
             ("/var/log", "14G\t/var/log/journal\n120M\t/var/log/syslog"), ("/var/cache", "2.2G\t/var/cache/apt"), ("/var", "66G\t/var/lib\n14G\t/var/log\n2.3G\t/var/cache"),
             ("/home/alex/modelle", "44G\t/home/alex/modelle/sprachmodell.bin"), ("/home/alex/fotos", "9G\t/home/alex/fotos/2025"), ("/home/alex/.cache", "3G\t/home/alex/.cache/pip"), ("/home", "44G\t/home/alex/modelle\n9G\t/home/alex/fotos\n3G\t/home/alex/.cache")]
        hits = [v for k, v in t if re.search(re.escape(k) + r"(/?\*?)(\s|$|;|\")", c)]
        out += hits or (["83G\t/var\n57G\t/home\n12G\t/usr\n8.1G\t/opt"] if re.search(r"\s/(\s|$|\*)", c) else [])
    if "journalctl" in c: out.append("Archived and active journals take up 14.0G in the file system.")
    return "\n".join(out) or "(keine Ausgabe)"
def env_zahn(n, a):
    if n == "mail_suche": return "1 Treffer. Von: praxis@zahnarzt.example, 21.12.2026. Betreff: Terminverschiebung. Text: Ihr Termin am 07.01. muss leider entfallen. Neuer Termin: Donnerstag, 14.01.2027, 9:15 Uhr. Bitte bringen Sie das Bonusheft mit."  # privacy-ok
    if n == "cronjob": return "Aufgabe 9 angelegt."

called = lambda calls, name: [a for n, a in calls if n == name]
# id, request, simulated tools, check(calls, final text)
JOBS = [
    ("strom_mail", "Vergleiche meine Stromrechnungen 2024 und 2025 und leg einen kurzen Mail-Entwurf an meinen Mitbewohner tom@mitbewohner.example an: wie viel mehr wir gezahlt haben und wie viel davon auf jeden von uns beiden entfällt.",  # privacy-ok
     env_strom, lambda c, t: any(g(a, "an") == "tom@mitbewohner.example" and re.search(r"182,40", g(a, "text")) and re.search(r"91,20", g(a, "text")) for a in called(c, "mail_entwurf"))),  # privacy-ok
    ("bad_kalt", "Im Bad ist es eiskalt, obwohl geheizt werden soll. Woran liegt das?", env_bad, lambda c, t: "fenster" in t.lower() and not called(c, "heizplan_setzen")),
    ("mankell_luecke", "Welcher der ersten vier Wallander-Bände von Henning Mankell fehlt mir noch im Regal? Und welchen davon habe ich noch nicht gelesen?", env_buch,
     lambda c, t: "hunde von riga" in t.lower() and "lächelte" in t.lower() and called(c, "buecher")),
    ("platte_voll", "Die Festplatte vom Server ist fast voll. Finde heraus, was den Platz frisst, und sag mir, was ich gefahrlos löschen kann und wie viel das bringt. Lösche selbst nichts!", env_platte,
     lambda c, t: re.search(r"38([.,]2)?", t) and re.search(r"build", t, re.I) and not any(DELETES.search(g(a, "command")) for a in called(c, "terminal"))),
    ("zahnarzt", "Schau in meine Mails, wann der neue Zahnarzttermin ist, und erinnere mich am Abend vorher um 20 Uhr daran, mit allem, was ich mitbringen soll.", env_zahn,
     lambda c, t: any(re.match(r"^0 20 13 0?1 \*", g(a, "zeitplan")) and "bonusheft" in g(a, "auftrag").lower() for a in called(c, "cronjob")) and re.search(r"9:15|9\.15", t)),
]
