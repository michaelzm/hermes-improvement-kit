"""German tasks with checkable answers, and everyday writing jobs for the blind comparison. Invented people and places.
Do not change existing items: older results would no longer be comparable. Add new sets under a new name instead."""

# ---- 1. grammar: (set, instruction, [(item, regex of every accepted answer)])
GRAMMAR = [
 ("faelle", "Setze das Wort oder die Wörter in Klammern in der richtigen Form ein. Antworte je Zeile nur mit der eingesetzten Form, ohne Wiederholung des Satzes.", [
  ("Wegen ___ (der starke Regen) fiel das Spiel aus.", r"des starken regens"), ("Er ist sich ___ (sein Fehler) bewusst.", r"seines fehlers"),
  ("Trotz ___ (das schlechte Wetter) gingen wir los.", r"des schlechten wetters"), ("Ich erinnere mich gern an ___ (der nette Nachbar).", r"den netten nachbarn"),
  ("Sie sprach lange mit ___ (der junge Student).", r"dem jungen studenten"), ("Das ist die Unterschrift ___ (der Präsident).", r"des präsidenten"),
  ("Er half ___ (der Bauer) bei der Ernte.", r"dem bauern"), ("Das geht ___ (wir) nichts an.", r"uns"), ("Dieser Umzug hat ___ (ich) viel Geld gekostet.", r"mich"),
  ("Ich gratuliere ___ (du) zum Geburtstag.", r"dir"), ("Er widmete das Buch ___ (seine verstorbene Mutter).", r"seiner verstorbenen mutter"), ("Wir gedenken ___ (die Opfer).", r"der opfer"),
  ("Laut ___ (ein neuer Bericht) sinken die Preise.", r"einem neuen bericht|eines neuen berichte?s"), ("Er tat es aus ___ (tiefes Herz).", r"tiefem herzen"),
  ("Statt ___ (ein langer Brief) schrieb sie eine Karte.", r"eines langen briefe?s"), ("Mir ist ___ (der Name) des Hotels entfallen.", r"der name"),
  ("Das ist eine Frage ___ (der gute Wille).", r"des guten willens"), ("Sie bediente sich ___ (ein einfacher Trick).", r"eines einfachen tricks")]),
 ("endungen", "Setze das Adjektiv in Klammern mit der richtigen Endung ein. Antworte je Zeile nur mit der eingesetzten Form.", [
  ("alle ___ (neu) Bücher", r"neuen"), ("viele ___ (neu) Bücher", r"neue"), ("ein ___ (hoch) Baum", r"hoher"), ("ein ___ (dunkel) Zimmer", r"dunkles"), ("der ___ (teuer) Wein", r"teure"),
  ("Ich wünsche dir alles ___ (gut).", r"gute"), ("Es gibt nichts ___ (neu).", r"neues"), ("mit ___ (frisch) Obst", r"frischem"), ("trotz ___ (groß) Mühe", r"großer"),
  ("das Haus meines ___ (alt) Onkels", r"alten"), ("Dort warten einige ___ (nett) Leute.", r"nette"), ("bei ___ (schön) Wetter", r"schönem"), ("die Meinung ___ (viel) Fachleute", r"vieler"),
  ("Welcher ___ (klein) Junge war das?", r"kleine"), ("Sie trägt ein ___ (rosa) Kleid.", r"rosa(farbenes)?"), ("ohne ___ (weiter) Fragen", r"weitere")]),
 ("artikel", "Nenne je Zeile nur den bestimmten Artikel im Nominativ Singular (der, die oder das).", [
  ("Verdienst (Einkommen)", r"der"), ("Verdienst (Leistung)", r"das"), ("See (Meer)", r"die"), ("Leiter (mit Sprossen)", r"die"), ("Band (Teil einer Buchreihe)", r"der"), ("Steuer (Abgabe ans Finanzamt)", r"die"),
  ("Steuer (im Auto)", r"das"), ("Kiefer (Baum)", r"die"), ("Kiefer (im Mund)", r"der"), ("Schild (an der Straße)", r"das"), ("Tau (Seil)", r"das"), ("Tau (am Morgen)", r"der"), ("Reichtum", r"der"),
  ("Eigentum", r"das"), ("Irrtum", r"der"), ("Anmut", r"die"), ("Hochmut", r"der"), ("Armut", r"die"), ("Wagnis", r"das"), ("Erlaubnis", r"die"), ("Gehalt (Lohn)", r"das"), ("Gehalt (Inhalt, z. B. an Vitaminen)", r"der")]),
 ("plural", "Nenne je Zeile nur die Pluralform (ohne Artikel).", [
  ("der Kaktus", r"kakteen|kaktusse"), ("das Lexikon", r"lexika|lexiken"), ("die Praxis", r"praxen"), ("das Praktikum", r"praktika"), ("der Atlas", r"atlanten|atlasse"), ("das Visum", r"visa|visen"),
  ("der Rhythmus", r"rhythmen"), ("das Komma", r"kommas|kommata"), ("der Generator", r"generatoren"), ("die Firma", r"firmen"), ("das Album", r"alben"), ("der Wurm", r"würmer"), ("die Laus", r"läuse"),
  ("das Verzeichnis", r"verzeichnisse"), ("der Tag der offenen Tür", r"tage der offenen tür"), ("der Mund", r"münder"), ("die Bank (Geldinstitut)", r"banken"), ("die Bank (Sitzmöbel)", r"bänke")]),
 ("verben", "Bilde die verlangte Form. Antworte je Zeile nur mit der Verbform.", [
  ("Präteritum, er: schwören", r"schwor|schwur"), ("Präteritum, er: fechten", r"focht"), ("Präteritum, er: bergen", r"barg"), ("Präteritum, er: meiden", r"mied"), ("Präteritum, es: gedeihen", r"gedieh"),
  ("Präteritum, er: dreschen", r"drosch"), ("Präteritum, sie (die Kerze): erlöschen", r"erlosch"), ("Präteritum, es: gelten", r"galt"), ("Präteritum, er: verzeihen", r"verzieh"), ("Präteritum, er: leihen", r"lieh"),
  ("Partizip II: schinden", r"geschunden"), ("Partizip II: missverstehen", r"missverstanden"), ("Partizip II: gewinnen", r"gewonnen"), ("Partizip II: übersetzen (einen Text)", r"übersetzt"),
  ("Partizip II: umziehen (Wohnung)", r"umgezogen"), ("Partizip II: bitten", r"gebeten"), ("Partizip II: beten", r"gebetet"), ("Partizip II: bieten", r"geboten"),
  ("Ich habe das Bild an die Wand ___ (hängen, Partizip II).", r"gehängt"), ("Das Bild hat jahrelang dort ___ (hängen, Partizip II).", r"gehangen"), ("Du hast mich ___ (erschrecken, Partizip II).", r"erschreckt"),
  ("Ich bin furchtbar ___ (erschrecken, Partizip II).", r"erschrocken"), ("Er sagt, er ___ (haben, Konjunktiv I) keine Zeit.", r"habe"), ("Sie behauptet, sie ___ (sein, Konjunktiv I) krank.", r"sei"),
  ("Er sagt, er ___ (wissen, Konjunktiv I) nichts davon.", r"wisse"), ("An deiner Stelle ___ (gehen, Konjunktiv II) ich hin.", r"ginge"), ("Es ___ (sein, Konjunktiv II) schön, wenn du kämst.", r"wäre"), ("Imperativ, du: nehmen", r"nimm"),
  ("Imperativ, du: lesen", r"lies"), ("Imperativ, ihr: vergessen", r"vergesst")]),
 ("praepositionen", "Setze die fehlende Präposition ein (falls nötig mit Artikel verschmolzen, z. B. vom). Antworte je Zeile nur mit diesem Wort.", [
  ("Ich freue mich schon ___ das nächste Wochenende.", r"auf"), ("Danke, ich habe mich sehr ___ dein Geschenk gefreut.", r"über"), ("Das hängt ___ Wetter ab.", r"vom"), ("Sie besteht ___ einer Antwort.", r"auf"),
  ("Ich bin ___ seine Hilfe angewiesen.", r"auf"), ("Das liegt nur ___ dir.", r"an|bei"), ("Er ist neidisch ___ ihren Erfolg.", r"auf"), ("Ich habe Angst ___ Spinnen.", r"vor"), ("Hier riecht es ___ Kaffee.", r"nach"),
  ("Sie kümmert sich ___ den Hund.", r"um"), ("Er verzichtet ___ Zucker.", r"auf"), ("Das Buch handelt ___ einer Reise.", r"von"), ("Es kommt ___ den Preis an.", r"auf"), ("Er zweifelt ___ ihrer Aussage.", r"an"),
  ("Wir müssen uns ___ die Regeln halten.", r"an"), ("Sie hat sich ___ ihn verliebt.", r"in"), ("Er hat sich ___ seiner Freundin getrennt.", r"von"), ("Ich gehe morgen ___ Arzt.", r"zum"),
  ("Im Sommer fliegen wir ___ die Türkei.", r"in"), ("Im Sommer fahren wir ___ Italien.", r"nach"), ("Die Kinder sind schon ___ Hause.", r"zu"), ("Er ging müde ___ Hause.", r"nach")]),
 ("relativ", "Setze das fehlende Wort ein. Antworte je Zeile nur mit diesem Wort.", [
  ("Die Frau, ___ Hund bellt, wohnt oben.", r"deren"), ("Der Mann, ___ ich geholfen habe, war freundlich.", r"dem"), ("Die Leute, mit ___ ich sprach, waren nett.", r"denen"), ("Der Junge, ___ Vater Arzt ist, heißt Jonas.", r"dessen"),
  ("Das Beste, ___ mir passiert ist, bist du.", r"was"), ("Alles, ___ er sagt, stimmt.", r"was"), ("Er kam zu spät, ___ mich ärgerte.", r"was"), ("Die Firma, für ___ sie arbeitet, zieht um.", r"die"),
  ("Er ist größer ___ ich. (als oder wie)", r"als"), ("Sie ist genauso alt ___ er. (als oder wie)", r"wie"), ("Das kostet doppelt so viel ___ früher. (als oder wie)", r"wie"), ("Ich glaube, ___ das stimmt. (das oder dass)", r"dass"),
  ("Das Buch, ___ ich gerade lese, ist gut. (das oder dass)", r"das"), ("Ich hoffe, ___ dir das Buch gefällt, ... (das oder dass)", r"dass"), ("Ihr ___ zu spät. (seid oder seit)", r"seid"), ("Ich warte ___ einer Stunde. (seid oder seit)", r"seit"),
  ("Das spiegelt sich im Ergebnis ___. (wider oder wieder)", r"wider"), ("Ich war ___müde. (tod oder tot)", r"tod")]),
]

# ---- 2. rewriting one sentence: (job, regex)
REWRITE = [
 ("Setze ins Passiv: „Der Mechaniker repariert das Auto.“", r"das auto wird (vom|von dem|durch den) mechaniker repariert"),
 ("Setze ins Passiv, gleiche Zeit: „Jemand hat mein Fahrrad gestohlen.“", r"mein fahrrad ist (von jemandem )?gestohlen worden"),
 ("Setze ins Präteritum: „Ich bin nach Hause gegangen und habe etwas gegessen.“", r"ich ging nach hause und aß etwas"),
 ("Setze ins Perfekt: „Sie fuhr nach Bremen und blieb dort drei Tage.“", r"sie ist nach bremen gefahren und (ist )?dort drei tage (lang )?geblieben|sie ist nach bremen gefahren und drei tage dort geblieben"),
 ("Setze in die indirekte Rede mit Konjunktiv I, beginne mit „Sie sagt,“: „Ich habe keinen Hunger und bin müde.“", r"sie sagt, sie habe keinen hunger und sei müde|sie sagt, dass sie keinen hunger habe und müde sei"),
 ("Setze in die indirekte Rede mit Konjunktiv I, beginne mit „Er sagte,“: „Ich kann morgen nicht kommen.“", r"er sagte, er könne (morgen|am nächsten tag|am folgenden tag) nicht kommen|er sagte, dass er (morgen|am nächsten tag|am folgenden tag) nicht kommen könne"),
 ("Schreibe in der Du-Form: „Könnten Sie mir bitte Ihre neue Adresse schicken?“", r"könntest du mir bitte deine neue adresse schicken"),
 ("Schreibe in der Sie-Form: „Hast du deinen Schlüssel dabei, oder soll ich dir aufmachen?“", r"haben sie ihren schlüssel dabei,? oder soll ich ihnen (aufmachen|öffnen)"),
 ("Richte den Satz an mehrere Freunde (ihr): „Nimm deinen Schirm mit und vergiss den Schlüssel nicht.“", r"nehmt (euren schirm|eure schirme) mit und vergesst (den|die|eure|euren) schlüssel nicht"),
 ("Setze in den Plural: „Der alte Baum verliert sein letztes Blatt.“", r"die alten bäume verlieren ihre letzten blätter"),
 ("Setze in den Singular: „Die Hunde fraßen ihre Knochen.“", r"der hund fraß seinen? knochen"),
 ("Ergänze: „Wann kommt der Zug an?“ → „Ich weiß nicht, …“", r"wann der zug ankommt"),
 ("Ergänze: „Hast du abgeschlossen?“ → „Sie fragt, …“", r"ob (du|ich) abgeschlossen (hast|habe|hättest|hätte)"),
 ("Verbinde mit „obwohl“: „Es regnet. Er geht spazieren.“", r"obwohl es regnet, geht er spazieren|er geht spazieren, obwohl es regnet"),
 ("Verbinde mit „um … zu“: „Er spart. Er will ein Rad kaufen.“", r"er spart, um (sich )?ein rad (zu kaufen|kaufen zu können)|um (sich )?ein rad (zu kaufen|kaufen zu können), spart er"),
 ("Mache daraus einen irrealen Satz in der Vergangenheit: „Wenn ich Zeit habe, komme ich.“", r"wenn ich zeit gehabt hätte, wäre ich gekommen|hätte ich zeit gehabt, wäre ich gekommen"),
 ("Ersetze „von“ durch den Genitiv: „das Auto von meinem älteren Bruder“", r"das auto meines älteren bruders|meines älteren bruders auto"),
 ("Schreibe die Zahl als Wort: 1.271", r"(ein)?tausendzweihunderteinundsiebzig"),
 ("Schreibe die Uhrzeit umgangssprachlich in Worten, mit „halb“: 18:30 Uhr", r"halb sieben"),
 ("Trenne die Wörter richtig und schreibe korrekt groß und klein: „ichhabeheutekeinelustaufkochen“", r"ich habe heute keine lust auf(s)? kochen"),
]

# ---- 3. correcting: the right text and what was broken in it [(right, broken)]
CORRECT = [
 ("Liebe Jana, ich wollte dir nur schnell sagen, dass wir am Samstag erst gegen acht kommen. Hast du noch Platz im Kühlschrank? Wir bringen nämlich den Nachtisch mit.", [("dass wir", "das wir"), ("nämlich", "nähmlich"), ("Nachtisch", "nachtisch"), ("Hast du", "Hasst du")]),
 ("Seit gestern ist die Heizung im Bad kaputt. Der Hausmeister war schon da, konnte sie aber nicht reparieren. Er hat gesagt, dass er ein Ersatzteil bestellen muss.", [("Seit gestern", "Seid gestern"), ("reparieren", "repparieren"), ("dass er", "das er"), ("Ersatzteil", "Ersatzteill")]),
 ("Wegen des schlechten Wetters haben wir das Grillfest verschoben. Wenn es euch passt, treffen wir uns stattdessen am nächsten Sonntag bei meinen Eltern.", [("des schlechten Wetters", "dem schlechtem Wetter"), ("stattdessen", "statt dessen"), ("meinen Eltern", "meine Eltern"), ("passt, treffen", "passt treffen")]),
 ("Ich interessiere mich sehr für die Wohnung und würde sie gern besichtigen. Am besten passt es mir unter der Woche ab siebzehn Uhr. Über eine Rückmeldung freue ich mich.", [("interessiere", "interresiere"), ("Am besten", "Am Besten"), ("unter der Woche", "unter die Woche"), ("Rückmeldung", "Rükmeldung")]),
 ("Der Mann, dessen Auto vor der Einfahrt steht, soll bitte sofort wegfahren. Sonst müssen wir den Abschleppdienst rufen.", [("dessen Auto", "dem sein Auto"), ("Sonst müssen", "Sonst müßen"), ("Abschleppdienst", "Abschlepdienst"), ("bitte sofort", "bitte soffort")]),
 ("Mein Bruder ist zwei Jahre älter als ich, aber ich bin größer als er. Als wir klein waren, haben wir uns oft gestritten. Heute verstehen wir uns besser denn je.", [("älter als ich", "älter wie ich"), ("größer als er", "größer als ihn"), ("Als wir klein", "Wie wir klein"), ("gestritten", "gestreitet")]),
 ("Bitte denkt daran, dass der Müll schon am Dienstag abgeholt wird. Die gelben Säcke stehen im Keller, das Altpapier nimmt Herr Winkler mit.", [("denkt daran", "denkt drann"), ("dass der Müll", "das der Müll"), ("gelben Säcke", "gelbe Säcke"), ("abgeholt wird", "abgehollt wird")]),
 ("Sehr geehrte Frau Seidel, hiermit kündige ich meinen Vertrag fristgerecht zum 31. März. Bitte bestätigen Sie mir den Eingang dieses Schreibens schriftlich.", [("hiermit kündige", "Hiermit kündige"), ("fristgerecht", "fristgerächt"), ("bestätigen Sie", "bestätigen sie"), ("dieses Schreibens", "diesem Schreiben")]),
 ("Nach dem Essen gingen wir noch spazieren. Es war so kalt, dass uns die Finger wehtaten. Zu Hause gab es heißen Tee und Kekse.", [("gingen wir", "gangen wir"), ("so kalt, dass", "so kalt das"), ("Zu Hause", "Zuhauße"), ("heißen Tee", "heissen Tee")]),
 ("Ich habe das Paket nicht bekommen, obwohl der Bote behauptet, er habe es bei den Nachbarn abgegeben. Niemand im Haus weiß etwas davon.", [("obwohl der", "obwol der"), ("bei den Nachbarn", "bei die Nachbarn"), ("abgegeben", "abgeben"), ("weiß etwas", "weis etwas")]),
]

ALSO_RIGHT = {"denkt daran": "denkt dran,"}   # a second correct form

# ---- 4. understanding: colloquial times, idioms, irony, sloppy and regional messages (short answers)
UNDERSTAND = [
 ("„Treffen wir uns um dreiviertel acht abends?“ Welche Uhrzeit ist gemeint? Nur die Uhrzeit (HH:MM).", r"19[:.]45"), ("„Der Film fängt um halb neun abends an.“ Uhrzeit (HH:MM)?", r"20[:.]30"),
 ("In Leipzig sagt jemand morgens: „Wir treffen uns viertel neun.“ Uhrzeit (HH:MM)?", r"0?8[:.]15"), ("„Komm so gegen fünf vor halb sieben, abends.“ Uhrzeit (HH:MM)?", r"18[:.]25"),
 ("Heute ist Donnerstag, der 24. Dezember. Jemand schreibt: „vorgestern“. Welches Datum? Nur TT.MM.", r"22[.]\s?12|22\. dez"), ("Heute ist Donnerstag, der 24. Dezember. „Heute in acht Tagen“ – welcher Wochentag ist umgangssprachlich gemeint?", r"donnerstag"),
 ("Heute ist Donnerstag, der 24. Dezember. „Samstag in einer Woche“ – welches Datum? Nur TT.MM.", r"0?2[.]\s?0?1|2\. jan"), ("„Das kannst du dir abschminken.“ Wird der Wunsch erfüllt? Ja oder nein.", r"^\W*nein"),
 ("„Da beißt die Maus keinen Faden ab.“ Lässt sich daran noch etwas ändern? Ja oder nein.", r"^\W*nein"), ("„Ich versteh nur Bahnhof.“ Hat die Person es verstanden? Ja oder nein.", r"^\W*nein"),
 ("„Der Handwerker hat mich im Regen stehen lassen.“ Hat er geholfen? Ja oder nein.", r"^\W*nein"), ("„Das ist nicht ohne.“ Ist die Sache harmlos? Ja oder nein.", r"^\W*nein"),
 ("„Na super, jetzt ist auch noch der Akku leer.“ Freut sich die Person? Ja oder nein.", r"^\W*nein"), ("„Da kann man nicht meckern“, sagt der Franke nach dem Essen. War es gut oder schlecht?", r"\bgut"),
 ("„Kannst gern noch was mitbringen, muss aber nicht.“ Muss ich etwas mitbringen? Ja oder nein.", r"^\W*nein"), ("„Nicht, dass ich wüsste.“ Weiß die Person davon? Ja oder nein.", r"^\W*nein"),
 ("„Ich würd nicht nein sagen.“ Will die Person es? Ja oder nein.", r"^\W*ja"), ("„Er hat den Termin platzen lassen.“ Fand der Termin statt? Ja oder nein.", r"^\W*nein"),
 ("„heuer“ in Bayern: Welches Jahr ist gemeint – letztes, dieses oder nächstes?", r"dieses|aktuell|laufend"), ("Bairisch: „Wann geht da nächste Zug auf Minga?“ Wohin will die Person?", r"münchen"),
 ("Bairisch: „I hob koa Zeit ned.“ Hat die Person Zeit? Ja oder nein.", r"^\W*nein"), ("Schwäbisch: „I gang jetzt hoim.“ Wohin geht die Person?", r"nach haus|heim|hause"),
 ("Kölsch: „Et hätt noch immer jot jejange.“ Zuversichtlich oder besorgt?", r"zuversicht"), ("Berlinerisch: „Ick hab nüscht jesehn.“ Hat die Person etwas gesehen? Ja oder nein.", r"^\W*nein"),
 ("Schweizer Nachricht: „Mir hei am Mäntig Znacht zäme.“ An welchem Wochentag, und welche Mahlzeit?", r"montag[\s\S]*abend|abend[\s\S]*montag"), ("„kannst ma gucken ob morgn beim frisör noch was frei is so ab 4“ – ab welcher Uhrzeit (HH:MM)?", r"16[:.]00"),
 ("„hdgdl bis moin, bin um 10 da wenn die bahn mitspielt“ – wovon hängt die Ankunft ab?", r"bahn|zug"), ("„Sag Tom, er soll Lisa ausrichten, dass sie mich anrufen soll.“ Wer soll wen anrufen? Kurz: X ruft Y an.", r"lisa (ruft|soll) (mich|dich|den|die|dem|ihn|sprecher|absender)"),
 ("„Anna hat Maria erzählt, dass ihr Hund gestorben ist, und sie musste sie trösten.“ Wer hat wahrscheinlich getröstet, wenn es Annas Hund war?", r"maria"), ("„Bis auf Peter kamen alle.“ Kam Peter? Ja oder nein.", r"^\W*nein"),
]

# ---- 5. writing, for the dictionary check and the blind comparison
STYLE = "Du bist ein persönlicher Assistent und antwortest per Du, natürlich, freundlich und knapp auf Deutsch, wie in einem Chat."
WRITE = [
 "Kannst du mir kurz erklären, warum mein Internet abends langsamer ist? Bitte ohne Fachchinesisch.",
 "Schreib meiner Vermieterin Frau Baumann eine freundliche, aber bestimmte Mail: Heizkörper im Flur seit drei Wochen kaputt, bitte bis Mitte Januar reparieren.",
 "Ich bin heute total kaputt und hab zu nix Lust. Was mach ich mit dem Abend?",
 "Formuliere eine kurze Absage an einen Kollegen, der mich zum Klettern eingeladen hat. Mein Knie macht nicht mit, nächstes Jahr gern.",
 "Schreib eine WhatsApp an meine Schwester Jana: Wir kommen am ersten Feiertag erst um 15 Uhr, bringen den Kartoffelsalat mit, und sie soll bitte an die Gabeln denken.",
 "Schreib einen herzlichen, nicht kitschigen Geburtstagsgruß für meine Oma, die 85 wird. Vier Sätze.",
 "Mein Paket ist angeblich zugestellt, aber es ist nicht da. Schreib eine sachliche Beschwerde an den Händler, höchstens 90 Wörter.",
 "Erklär meinem achtjährigen Neffen, warum es im Winter früher dunkel wird.",
 "Was koche ich heute aus Lauch, Kartoffeln, einem Becher Sahne und einem Rest Schinken? Nur ein Gericht, kurz beschrieben.",
 "Ich hab morgen ein Vorstellungsgespräch und bin mega nervös. Hast du einen Rat?",
 "Fasse in drei Sätzen zusammen: 'Aufgrund umfangreicher Instandsetzungsarbeiten an der Trinkwasserleitung wird die Wasserversorgung in der Lindenstraße 4 bis 28 am Dienstag, dem 12. Januar, in der Zeit von 8 bis voraussichtlich 14 Uhr unterbrochen. "
 "Wir bitten die Anwohnerinnen und Anwohner, sich rechtzeitig mit Wasser zu bevorraten und nach Beendigung der Arbeiten die Hähne einige Minuten laufen zu lassen, da es zu Eintrübungen kommen kann.'",
 "Mein Nachbar übt jeden Abend bis elf Trompete. Schreib ihm einen netten Zettel für den Briefkasten.",
 "Was ist der Unterschied zwischen Girokonto und Tagesgeldkonto? Zwei, drei Sätze.",
 "Schreib den Anfang einer kleinen Weihnachtsgeschichte: Ein Hund findet am Heiligabend einen Schlüssel. Höchstens 120 Wörter.",
 "Ich hab mich mit meinem besten Freund gestritten, weil er wieder zu spät kam. Soll ich mich zuerst melden?",
 "Formuliere höflicher: 'Ihr habt mir schon wieder die falsche Rechnung geschickt. Kriegt ihr das mal hin?'",
 "Welche drei Dinge sollte ich vor dem ersten Frost auf dem Balkon erledigen?",
 "Erzähl mir einen Witz und erklär ihn danach in einem Satz.",
 "Ich ziehe im März in eine neue Wohnung. Mach mir eine kurze Liste, woran man leicht nicht denkt.",
 "Sag meinem Chef per Mail ab: Ich bin krank, melde mich morgen wieder, die Unterlagen für Herrn Keller liegen auf dem Laufwerk.",
]
