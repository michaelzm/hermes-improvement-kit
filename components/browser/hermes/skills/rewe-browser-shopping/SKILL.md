---
name: rewe-browser-shopping
description: Use when shopping or editing a REWE online cart via browser.
---
<!-- Template from hermes-improvement-kit: replace <OWNER_NAME>, <POSTCODE>, <PICKUP_MARKET>, <GROCERY_BUDGET>
     and rewrite the preferences section. Selectors were valid in Dec 2026; the agent adds new findings itself. -->

# REWE Browser-Shopping (rewe.de)

## Markt wählen (falls nicht gesetzt)
Header 'Ändern' → PLZ eingeben (z. B. <POSTCODE>) + Enter → 'Abholservice' → Shadow-DOM-Button in `rdc-button[data-testid="gbmc-market-picker"]` ('Abholmarkt wählen') klicken → Markt-Kachel. Der sichtbare Klick auf die Kachel allein funktioniert NICHT (Svelte oft nicht hydratisiert, 0 Event-Listener).

## Warenkorb-Aktionen (Produktseite)
- Hinzufügen: `[data-testid="rs-qa-add-to-basket-button"]` (einfacher `.click()`)
- Menge entfernen: `[data-testid="rs-qa-add-to-basket-decrease-button"]` (1 Klick = 1 Einheit; bei 0 verschwindet der Button)
- Mengen-Input: `[data-testid="rs-qa-add-to-basket-input"]`

## PITFALL: Mengen-Setter verdoppelt
Wer den Input-Wert per nativem Setter + input/change-Events setzt und DANN den Add-Button klickt, bekommt qty+1 Einheiten (qty=1 → +2, qty=2 → +3). Zuverlässig: für qty 1 einfach nur `.click()` (ohne Setter); für qty>1 den Add-Button qty× klicken und nach jedem Schritt verifizieren.

## State prüfen (Warenkorb-Overlay oft blockiert)
Die Warenkorb-Seite https://www.rewe.de/shop/checkout/basket ist immer erlaubt (lesen, Mengen ändern, leeren). Nur die Bestellschritte danach brauchen die Freigabe. State stattdessen per aria-label lesen: Button mit /Warenkorb/ in aria-label → 'Warenkorb mit N Produkten und X,XX €'. Nach JEDER Änderung prüfen, Summe gegen Erwartung rechnen.

## Suche
Header `input[placeholder="Suche"]` → Text → Enter (CDP rawKeyDown+keyUp) → Ergebnis-Kacheln `a-pt__product-tile__container` (Name/Preis in innerText, Link `a[id$="-link"]`). URL bleibt auf /shop/.

## User-Präferenzen (<OWNER_NAME>)
- Budget ~<GROCERY_BUDGET>. Abholung <PICKUP_MARKET> (Name, Adresse, Marktnummer).
- <Vorlieben/Abneigungen, z. B. "kein Mineralwasser", "keine Fertiggerichte">
- Bestellen NUR mit Freigabe (siehe 'Bestellen'); ohne Freigabe sind die Bestellschritte im Browser gesperrt.

## Bestellen (nur mit Freigabe)
1. Nur wenn <OWNER_NAME> bestellen will. Warenkorb auf https://www.rewe.de/shop/checkout/basket lesen (Artikel, Preise, Summe).
2. `permission_request` mit capability `rewe_bestellen`, reason (z. B. "Du hast gesagt: bestell für 18–19 Uhr"),
   details: "<PICKUP_MARKET>, Abholung <Slot>, <N> Artikel, <Summe>" + eine Zeile pro Artikel mit Preis. Wartet bis ~4 Min auf das 👍.
   - pending: <OWNER_NAME> sagen, dass die 🔐-Karte auf ein 👍 wartet; nach Rückmeldung: `permission_status`.
   - denied/expired: nicht bestellen.
3. approved → Bestellschritte 20 Min offen: vom Warenkorb "Zur Kasse", Abholung im Markt <PICKUP_MARKET>, **genau den freigegebenen Slot**.
   Zahlung: nur bereits hinterlegte Zahlungsart oder Zahlung bei Abholung - NIE Zahlungsdaten eingeben/ändern, keine Adressen ändern.
   Login-/Bot-Check nötig → `permission_cancel` (Grund) und <OWNER_NAME> bitten, sich per SSH-Tunnel im Browser anzumelden
   (`ssh -L 3001:localhost:3001 <HOST>`, dann https://localhost:3001), danach neu anfragen.
4. Vor dem letzten Klick ("Bestellen"/"Zahlungspflichtig bestellen"): Slot, Artikelanzahl und Summe mit der Freigabe vergleichen.
   Abweichung (Slot anders, Artikel fehlen, Summe > 5 % höher) → `permission_cancel` mit Grund, <OWNER_NAME> fragen, ggf. neu anfragen.
5. Nach der Bestätigungsseite: `permission_done` (result: Bestellnr., Endsumme, Slot) und <OWNER_NAME> kurz melden.
6. Neue Erkenntnisse zur Kasse (Selektoren, Schritte) hier im Skill ergänzen.
