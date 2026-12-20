# Renders a synthetic German invoice (no real data) to PNG with PyMuPDF; the ground truth goes to rechnung.txt.
import fitz, sys
out = sys.argv[1]
lines = [
    "Stadtwerke Beispielstadt GmbH", "Musterweg 12, 80331 München", "",
    "Rechnung Nr. 2026-118734", "Kundennummer: 4471-0093", "Rechnungsdatum: 14.11.2026", "",
    "Leistungszeitraum 01.10.2026 bis 31.10.2026", "",
    "Position                     Menge     Einzelpreis    Betrag",
    "Arbeitspreis Strom           412 kWh   0,3127 €       128,83 €",
    "Grundpreis                   1 Monat   14,90 €        14,90 €",
    "Zählermiete                  1 Monat   2,15 €         2,15 €",
    "Zwischensumme netto                                   145,88 €",
    "Umsatzsteuer 19 %                                     27,72 €",
    "Gesamtbetrag                                          173,60 €", "",
    "Der Betrag wird am 28.11.2026 von Ihrem Konto abgebucht.",
    "Bei Fragen erreichen Sie uns unter 089 1234567.",
]
doc = fitz.open(); page = doc.new_page(width=595, height=842)
y = 70
for l in lines:
    page.insert_text((60, y), l, fontsize=11, fontname="cour"); y += 20
page.get_pixmap(dpi=150).save(out)
open(out.rsplit("/", 1)[0] + "/rechnung.txt", "w").write("\n".join(lines) + "\n")
print("ok", out)
