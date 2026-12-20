"""Generate + upload the heating automations (run: python3 heating_automations.py; reads HA_SETUP_TOKEN from secrets.env).
Rooms (example setup, adapt entity ids below): living room follows presence/night (+ Aufschlag, for a thermostat that reads too warm);
office only on "office days" while the office
plug is on; bathroom only 06:00 full -> 07:30 off when at home.
All times/days/temperatures are HA helpers (input_datetime.heizung_*, input_text.heizung_buero_tage, input_number.heizung_*) so Hermes can change them."""
import json, pathlib, urllib.request
T = [l.split("=", 1)[1].strip() for l in (pathlib.Path(__file__).parent / "secrets.env").read_text().splitlines() if l.startswith("HA_SETUP_TOKEN=")][0]
H = {"Authorization": f"Bearer {T}", "Content-Type": "application/json"}
URL = "http://localhost:8123/api/config/automation/config/"
K = "states('input_number.heizung_komfort')|float(21)"
A = "states('input_number.heizung_absenkung')|float(17)"
AUF = "states('input_number.heizung_wohnzimmer_aufschlag')|float(0)"
LR, OF, BA = "climate.heizung_wohnzimmer", "climate.heizung_buro", "climate.heizung_bad"
PLUG = "light.office_steckdose_buro"
def heat(e, expr): return {"action": "climate.set_temperature", "target": {"entity_id": e}, "data": {"hvac_mode": "heat", "temperature": "{{ " + expr + " }}"}}
def off(*e): return {"action": "climate.set_hvac_mode", "target": {"entity_id": list(e)}, "data": {"hvac_mode": "off"}}
def lr(expr): return heat(LR, f"[ ({expr}) + {AUF}, 30 ] | min")
OFFICE_DAY = {"condition": "template", "value_template": "{{ ['mon','tue','wed','thu','fri','sat','sun'][now().weekday()] in states('input_text.heizung_buero_tage') | lower }}"}
PLUG_ON = {"condition": "state", "entity_id": PLUG, "state": "on"}
NOT_NIGHT = {"condition": "not", "conditions": [{"condition": "time", "after": "input_datetime.heizung_nacht", "before": "input_datetime.heizung_morgen"}]}
HOME = {"condition": "state", "entity_id": "input_boolean.zuhause", "state": "on"}
office_if_working = {"if": [PLUG_ON, OFFICE_DAY, NOT_NIGHT], "then": [heat(OF, K)]}
def auto(alias, triggers, actions, conditions=(), mode="single", description=""):
    return {"alias": alias, "description": description, "mode": mode, "triggers": triggers, "conditions": list(conditions), "actions": actions}
AUTOS = {
  "heizung_buro_arbeiten": auto("Heizung: Steckdose Büro an -> zuhause; Büro heizen (nur an Büro-Tagen)",
      [{"trigger": "state", "entity_id": PLUG, "to": "on"}],
      [{"action": "input_boolean.turn_on", "target": {"entity_id": "input_boolean.zuhause"}}, office_if_working],
      description="Büro wird nur an den Büro-Tagen (input_text.heizung_buero_tage) geheizt, solange die Steckdose Büro an ist."),
  "heizung_buro_feierabend": auto("Heizung: Büro aus, 20 min nach Ausschalten der Steckdose Büro",
      [{"trigger": "state", "entity_id": PLUG, "to": "off", "for": {"minutes": 20}}], [off(OF)]),
  "heizung_zuhause": auto("Heizung: Zuhause -> Wohnzimmer auf Komfort (Büro, wenn Büro-Tag und Steckdose an)",
      [{"trigger": "state", "entity_id": "input_boolean.zuhause", "to": "on"}], [lr(K), office_if_working], [NOT_NIGHT]),
  "heizung_weg": auto("Heizung: Weg -> Wohnzimmer absenken, Büro und Bad aus",
      [{"trigger": "state", "entity_id": "input_boolean.zuhause", "to": "off"}], [lr(A), off(OF, BA)]),
  "heizung_nacht": auto("Heizung: Nacht -> Wohnzimmer absenken, Büro und Bad aus",
      [{"trigger": "time", "at": "input_datetime.heizung_nacht"}], [lr(A), off(OF, BA)]),
  "heizung_morgen": auto("Heizung: Morgen -> Wohnzimmer auf Komfort, wenn zuhause",
      [{"trigger": "time", "at": "input_datetime.heizung_morgen"}], [lr(K), office_if_working], [HOME]),
  "heizung_bad_morgens": auto(  # times/temperature: input_datetime.heizung_bad_an/_aus, input_number.heizung_bad_morgens
     "Heizung: Bad morgens (Bad an -> voll aufheizen, Bad aus -> aus)",
      [{"trigger": "time", "at": "input_datetime.heizung_bad_an", "id": "an"}, {"trigger": "time", "at": "input_datetime.heizung_bad_aus", "id": "aus"}],
      [{"choose": [{"conditions": [{"condition": "trigger", "id": "an"}, HOME], "sequence": [heat(BA, "states('input_number.heizung_bad_morgens')|float(30)")]},
                   {"conditions": [{"condition": "trigger", "id": "aus"}], "sequence": [off(BA)]}]}],
      description="Bad ist nur morgens warm: zur Zeit Bad an volle Leistung (30 °C), zur Zeit Bad aus wieder aus."),
  "heizung_temperatur_geaendert": auto("Heizung: geänderte Komfort/Absenk-Temperatur oder Aufschlag sofort übernehmen",
      [{"trigger": "state", "entity_id": ["input_number.heizung_komfort", "input_number.heizung_absenkung",
                                           "input_number.heizung_wohnzimmer_aufschlag", "input_text.heizung_buero_tage"], "not_from": ["unavailable", "unknown"]}],
      [{"if": [HOME, NOT_NIGHT], "then": [lr(K)], "else": [lr(A)]}, office_if_working], mode="restart"),
  "heizung_nach_ausfall": auto("Heizung: nach Ausfall/Neustart Sollzustand wiederherstellen",
      [{"trigger": "state", "entity_id": [LR, OF, BA], "from": "unavailable", "for": {"minutes": 1}},
       {"trigger": "homeassistant", "event": "start"}],
      [{"delay": {"seconds": 30}},
       {"if": [HOME, NOT_NIGHT], "then": [lr(K)], "else": [lr(A)]},
       {"if": [HOME, {"condition": "time", "after": "input_datetime.heizung_bad_an", "before": "input_datetime.heizung_bad_aus"}],
        "then": [heat(BA, "states('input_number.heizung_bad_morgens')|float(30)")], "else": [off(BA)]},
       {"if": [PLUG_ON, OFFICE_DAY, NOT_NIGHT], "then": [heat(OF, K)], "else": [off(OF)]}],
      mode="restart",
      description="Wenn ein Thermostat nach einer Störung wieder erreichbar ist (oder HA neu startet), bekommen alle drei "
                  "sofort den Zustand, den der Zeitplan jetzt vorsieht - sonst wäre z. B. ein verpasstes 'Bad an' für den Tag verloren."),
}
OLD = ["heizung_wohnzimmer_aufschlag"]  # merged into heizung_temperatur_geaendert
for aid, cfg in AUTOS.items():
    r = urllib.request.urlopen(urllib.request.Request(URL + aid, json.dumps(cfg).encode(), H, method="POST")).read().decode()
    print(aid, r)
for aid in OLD:
    try: print("removed", aid, urllib.request.urlopen(urllib.request.Request(URL + aid, headers=H, method="DELETE")).read().decode())
    except Exception as e: print("remove", aid, e)
