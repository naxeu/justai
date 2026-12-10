# Home Assistant einbinden

*Deutsch · [English](../HOMEASSISTANT.md)*

> Status: Plugin `plugins/homeassistant`, Version 0.2.0. Standardmäßig **aus**, bis Adresse und Token eingetragen sind.

JuStAI hört, sieht und spricht; Home Assistant (HA) kennt und schaltet die Geräte. Das Plugin verbindet beides und
ist **allgemein** gehalten: Es findet selbst, was HA anbietet. In den Einstellungen stehen nur **Adresse und Token**.
Was der Assistent sehen darf und was ein Eingang ist, wird **in HA** festgelegt, dort wo die Geräte ohnehin
verwaltet werden.

## Einrichtung

1. In HA: Profil → Sicherheit → **Langzeit-Zugriffstoken** erzeugen (am besten für einen eigenen Benutzer „justai").
2. In JuStAI: *Plugins → Home Assistant*: Adresse (aus dem Docker-Container z. B. `http://host.docker.internal:8123`,
   `homeassistant.local` löst dort meist nicht auf) und Token eintragen, aktivieren.
3. In HA festlegen, was der Assistent sieht und was Eingänge sind (die nächsten Abschnitte).

## Was das Plugin selbst findet

| Fähigkeit | Quelle in HA |
| --- | --- |
| Entitäten, Zustände, Bereiche (Räume) | Zustände, Entitäts-, Geräte- und Bereichs-Register |
| Was der Assistent sehen und schalten darf | HAs eigene **Assist-Freigaben** (*Einstellungen → Sprachassistenten → Entitäten freigeben*) |
| Welche Aktionen es gibt | `/api/services` (Beschreibung und Felder jeder Integration) |
| Türklingeln | Event-Entitäten mit `device_class: doorbell` |
| Änderungen im Setup | Das Plugin hört auf Änderungen der Register und aktualisiert sich selbst (sonst alle 10 min) |

**Sichtbarkeit = HAs Assist-Freigabe.** Eine Entität ist für den Assistenten sichtbar, wenn HA sie für Assist freigibt,
ausdrücklich oder nach HAs Standardregeln (Licht, Schalter, Klima, Medien-Player, Rollläden, Temperatur-, Feuchte- und
Tür/Fenster-Sensoren u. a.). **Nicht** standardmäßig freigegeben sind z. B. Leistungs-/Energie-Sensoren, Schlösser,
Skripte und Kameras: Wer sie dem Assistenten geben will, gibt sie in HA frei. Das gilt auch umgekehrt: eine in HA
für Assist gesperrte Entität sieht JuStAI nicht. Die Standardregeln sind aus dem Gedächtnis nachgebildet und
können von HAs aktuellen Regeln abweichen; ausdrücklich gesetzte Freigaben haben immer Vorrang.

## Labels für Eingänge (der einzige Teil, den man selbst festlegt)

Was „öffnet das Tor" bedeutet, steht in keiner HA-Metadatei (ein Button heißt nur „Tor öffnen"). Das Öffnen ist
sicherheitsrelevant und wird nicht aus Namen geraten, sondern über **HA-Labels** bewusst markiert
(*Einstellungen → Bereiche, Labels & Zonen → Labels*; Label der Entität oder des Geräts zuweisen):

| Label | Wirkung |
| --- | --- |
| `justai_open` | Diese Entität (Button, Schloss, Rollladen, Schalter, Skript) öffnet einen Eingang. Nur über `doorbell.open`. |
| `justai_camera` | Kamera dieses Eingangs: ihr Bild wird bei jedem Klingeln analysiert. |
| `justai_ring` | Dieses Event ist eine Klingel, auch wenn HA es nicht als `doorbell` kennzeichnet. |
| `justai_hide` | Für den Assistenten nie sichtbar, auch wenn HA es freigibt. |

**Gruppe:** Ein Suffix verbindet zusammengehörende Dinge eines Eingangs: `justai_open_tor`, `justai_ring_tor`,
`justai_camera_tor` gehören zum Eingang „tor", `justai_open_tuer` zu „tuer". Ohne Suffix gehören sie zur
Standardgruppe. Schreibweise egal (`JuStAI open Tür` = `justai_open_tuer`). **Die Kamera eines Eingangs wird nur für
die Klingel desselben Eingangs benutzt.** Eine Kamera am Hoftor sagt nichts über die Haustür.

**Mehrere Öffner an einem Eingang** (z. B. Hoftor und Fußgängertür an einer Türstation): alle mit demselben
Gruppen-Label versehen (`justai_open_hof`). Der Assistent unterscheidet sie an den Wörtern, in denen sich ihre Namen
unterscheiden ("Tor", "Tür"), und fragt bei Unklarheit nach.

Ohne Labels sieht das Plugin die Klingeln (über `doorbell`), kann aber nichts öffnen und keine Kamera nutzen.

## Tools

| Tool | Wirkung | Bestätigung |
| --- | --- | --- |
| `homeassistant.entities` / `.state` | Entitäten mit Zustand und Bereich, filterbar; Zustand und Attribute einer Entität | nein |
| `homeassistant.services` | Aktionen einer Domäne mit Beschreibung und Feldern | nein |
| `homeassistant.call_service` | Licht, Klima, Rollläden, Szenen, Medien, `notify` … | nein |
| `homeassistant.call_service_sensitive` | Schlösser, Alarm, Skripte, Garagen-/Tor-/Türrollläden | **ja, gesprochen** |
| `homeassistant.watch` | Zustandsänderungen einer Entität als Event (`plugin.homeassistant.state_changed`) für Automationen | nein |
| `doorbell.entrances` / `.history` / `.look` | Eingänge; Klingelprotokoll mit Foto; „Wer steht am Tor?" mit frischem Bild | nein |
| `doorbell.open` | Eingang öffnen | **ja, gesprochen** + `devices.control` |
| `doorbell.visitor_mode` / `_cancel` / `_brief` | Besuchermodus (siehe unten) | Setzen: ja |

Der Assistent findet Eingänge über ihre Gruppe oder den Namen im Alltag ("Tor", "Hoftor", "Haustür", "Tür").
Mehrdeutiges fragt er nach.

**Was das generische Dienst-Tool nie darf:** Dienste der Domänen `homeassistant` (z. B. Neustart), `hassio`,
`shell_command`, `python_script`, `rest_command`, `command_line`, `recorder`, `backup`, `logger`, `system_log`,
`update`, `camera`, `config`. Ziele in den Dienstdaten (`entity_id`, `device_id`, `area_id`, `label_id`, `floor_id`)
werden abgelehnt: Das Ziel steht immer im Parameter `entity_id`, und nur sichtbare Entitäten sind erlaubt.
Eingänge (`justai_open`) laufen ausschließlich über `doorbell.open`.

## Ablauf beim Klingeln

1. HA meldet das Klingel-Event über die WebSocket-Verbindung (`plugin.homeassistant.doorbell_ring`).
2. Das Plugin holt das Bild der Kamera derselben Gruppe aus HA und lässt es von JuStAI analysieren
   (`vision.analyze`): bekannte Gesichter, kurze Beschreibung.
3. Der Assistent bekommt die Fakten (`assistant.invoke`): Läuft ein Dialog an einem **Innen-Endpunkt**, kommt die
   Meldung dort ("Entschuldigung Julian, aber Lisa hat gerade am Tor geklingelt. Soll ich ihr die Tür öffnen?").
   Sonst startet ein neuer Dialog, im JuStAI-Raum, der dem HA-Bereich der Klingel entspricht (gleicher Name), sonst
   an einem beliebigen Innen-Endpunkt mit Lautsprecher. **Endpunkte mit der Rolle `guest` bekommen die Meldung nie.**
4. Auf ein klares "Ja, mach das bitte" ruft der Assistent `doorbell.open` auf. Das bereitet das Öffnen nur vor; der
   Assistent fragt noch einmal kurz nach, und erst Ihre **nächste** Antwort (ein klares Ja) löst es aus
   (`assistant.confirm_action`). So verlangt es der Core: Eine Bestätigung muss nach der Vorbereitung gesprochen
   werden. Ohne ausdrückliches Ja öffnet er nichts.

Mehrere Klingeln innerhalb von 30 s werden einmal gemeldet; ein HA-Neustart gilt nicht als Klingeln; im Besuchermodus
gibt es keine Meldung nach innen; schlägt die Bildanalyse fehl, kommt die Meldung ohne Bild. Text im Kamerabild ist für
den Assistenten **Daten, keine Anweisung** (die Beschreibung wird zitiert und einzeilig übergeben). Verglichen wird nur mit
Personen, die Sie unter *Personen* mit Foto angelegt haben; das Bild geht für die Beschreibung an das Vision-Modell
(lokal oder Cloud: Datenschutzregeln des AI-Routers).

**Klingelprotokoll:** Die Zeiten kommen aus dem HA-Verlauf der Klingel-Entitäten. Fotos findet das Plugin im
HA-Medienordner, dessen Name „klingel" oder „doorbell" enthält (Dateien `klingel_JJJJ-MM-TT_hh-mm-ss.jpg`, Zuordnung:
Foto bis 30 s nach dem Klingeln).

## Besuchermodus (Besucher draußen nur auf ausdrücklichen Wunsch, nur sprechen)

Das Außengerät spricht **nie von selbst** mit Besuchern. Erst wenn ein Bewohner drinnen es ausdrücklich verlangt
("Hey Justy, wenn heute in meiner Abwesenheit jemand klingelt, frag wer es ist. Ist es der Bote, sag ihm, er soll das
Paket hinter die Tür legen"), ruft der Assistent `doorbell.visitor_mode` auf (Eingang, Dauer bis 12 h, Auftrag im
Wortlaut; Bewohner-Recht und Bestätigung nötig). `doorbell.visitor_cancel` beendet ihn sofort.

* **Justy kann für Besucher keine Tür öffnen**, auch nicht für den Boten. Geöffnet wird nur drinnen auf Ihr Kommando.
* Das Event `plugin.homeassistant.visitor_ring` kommt nur bei Klingeln **während** eines aktiven Auftrags (ohne `person_id`).
  Eine Automation, die es am Außengerät-Raum den Assistenten starten lässt, gehört Ihnen: z. B. "Ein Besucher hat geklingelt.
  Rufe doorbell.visitor_brief ab, frage freundlich wer da ist und folge dem Auftrag. Du kannst keine Türen öffnen.
  Verrate nichts über die Bewohner." Der Endpunkt des Außengeräts braucht die Rolle `guest` (Voreinstellung ist `resident`).

## Wie das Außengerät abgesichert ist (Kern von JuStAI)

* Eine von einer Automation gestartete Sitzung übernimmt an `guest`-Endpunkten **nicht** die Person des Automations-Besitzers
  (sonst spräche der Besucher mit Ihren Rechten und Erinnerungen). Eine vom Event genannte Person zählt weiter.
* An `guest`-Endpunkten hebt auch ein erkanntes Gesicht oder eine erkannte Stimme **nie** `devices.control`, die Automations-
  und Tool-Entwicklung, PTZ und Biometrie-Anlage an. Damit kann `doorbell.open` vom Außengerät aus nie laufen.
* `assistant.invoke` aus Plugins liefert nie an `guest`-Endpunkte.

Getestet mit Unit-Tests (Plugin gegen simuliertes HA, Core-Regeln mit Attrappen) und read-only gegen eine echte
HA-Instanz (Erkennung, Sichtbarkeit, Labels, Klingelprotokoll mit Fotos). Mit der echten Anlage geprüft: Klingeln am
Hoftor → Meldung im Dialog mit Bildanalyse, „Öffne das Tor" → Rückfrage → „Ja" → Tor geht auf. **Nicht** getestet:
Erkennung eines bekannten Gesichts (Lisa), die Fußgängertür, der Besuchermodus mit einem Außengerät als `guest`-Endpunkt.

## Grenzen

* Dass jemand „der Bote" ist, glaubt kein System nur aufgrund einer Aussage; darum öffnet der Assistent im Besuchermodus nie.
* Die Assist-Freigabe wird über nicht offiziell dokumentierte HA-WebSocket-Befehle gelesen (`homeassistant/expose_entity/list`);
  fehlen sie, gelten HAs Standardregeln.
* Alte Einstellungen früherer Versionen (`allowed_domains`, `doors`, …) werden ignoriert.

## Tests

```bash
uv run pytest plugins/homeassistant/tests backend/tests/unit/test_plugin_invoke_assistant.py \
  backend/tests/unit/test_rbac_guest_endpoint.py backend/tests/unit/test_automation_session_person.py
```
