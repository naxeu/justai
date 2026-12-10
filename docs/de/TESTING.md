# Tests und Teststatus

*Deutsch · [English](../TESTING.md)*

Stand: 2026-12-10. Dieses Dokument trennt klar zwischen **automatisiert getestet**,
**live gegen die laufende Docker-Instanz geprüft**, **mit echter Hardware geprüft**
und **nicht getestet**.

Am 2026-12-10 wurden Unit-Tests, Plugin-Tests, mypy und ruff erneut ausgeführt. Alle
übrigen Suiten (Audio, Datenbank, End-to-End, Frontend) und die Abnahmekriterien unten
stammen vom letzten vollständigen Lauf (2026-10-20) und wurden seitdem nicht wiederholt;
die neueren Live-Prüfungen stehen unter „Weitere Live-Prüfungen (2026-12-09/10)“.

## Testsuiten

| Suite | Ort | Braucht | Ergebnis |
| --- | --- | --- | --- |
| Unit | `backend/tests/unit` | nichts | 165 bestanden |
| Audio mit echten Modellen | `backend/tests/audio` | Modelle (`JUSTAI_TEST_MODELS_DIR`) | 9 bestanden; `test_speaker.py` schlägt in etwa 1 von 4 Läufen fehl (Piper-Synthese ist zufällig, fremde Stimme dann 0,49 statt < 0,45) |
| Datenbank | `backend/tests/db` | PostgreSQL + pgvector (`JUSTAI_TEST_DATABASE_URL`) | 3 bestanden |
| End-to-End | `backend/tests/e2e` | laufende Instanz (`JUSTAI_E2E_URL`, `JUSTAI_E2E_PASSWORD`), Gemini | 13 bestanden (siehe Hinweis) |
| Plugins | `plugins/homeassistant/tests`, `plugins/tapo/tests`, `plugins/example-weather/tests` | nichts | 28 + 12 + 6 bestanden (jedes Plugin wird getrennt ausgeführt) |
| Frontend | `frontend` | Node | `tsc` und ESLint fehlerfrei |
| Statische Analyse | ganzes Repo | – | ruff fehlerfrei, mypy `--strict` fehlerfrei (159 Dateien: Backend, SDK, Sandbox) |

```bash
uv run pytest backend/tests/unit
uv run python scripts/fetch_models.py .models
JUSTAI_TEST_MODELS_DIR=$PWD/.models uv run pytest backend/tests/audio
JUSTAI_TEST_DATABASE_URL=postgresql+asyncpg://justai:pw@127.0.0.1:55432/justai_test uv run pytest backend/tests/db
JUSTAI_E2E_URL=http://localhost:8080 JUSTAI_E2E_PASSWORD=… uv run pytest backend/tests/e2e
for p in example-weather homeassistant tapo; do uv run pytest plugins/$p/tests; done   # jedes Plugin getrennt aufrufen (eigene pytest-Konfiguration)
cd frontend && npm run typecheck && npm run lint
```

Eine Test-Datenbank startet man z. B. mit
`docker run -d --name j5-testdb -e POSTGRES_USER=justai -e POSTGRES_PASSWORD=pw -e POSTGRES_DB=justai_test -p 127.0.0.1:55432:5432 pgvector/pgvector:0.8.1-pg17`.

### Was die Suiten abdecken

* **Unit**: Event-Bus (Isolation, Duplikate, Hop-Limit), Output Router (alle
  Regeln), Tool-Executor (Rechte, Bestätigung, Timeout, Fehler), Display-Komponenten,
  Echo-Bausteine (Referenzpuffer, GCC-PHAT, Tracker), Wakeword-Arbitrierung (inkl.
  später Duplikate), Kalibrierung (Onset), KI-Router (Fallback, hängender Provider,
  Cooldown, Rollen-Autokonfiguration), Gesprächs-Zustandsautomat, Vision-Logik,
  Automationsmodell (inkl. Ergänzung fehlender Typen), PTZ-Regelung, statische
  Prüfung generierten Codes, Prompts der Plugin-Erzeugung, `FakePluginContext` (Jobs,
  Events, HTTP-Routen), fehlende Plugin-Einstellungen, Sprachsteuerung
  (Privatsphäre-Modus, Zuhörpause mit Wiedereinschalten), Login-Drosselung,
  Discovery-Zusammenführung, Akkukameras (`low_power`: vor einem Snapshot geweckt,
  kein Dauerstream für Video und Mikrofon, Probe-Infos bleiben erhalten), Zustellung von
  `assistant.invoke` (laufendes Gespräch gewinnt, nie an Gastgeräte), Rechte an
  `guest`-Endpunkten (eine erkannte Person erhält dort keine Gerätesteuerung; eine
  Automations-Session leiht dort nicht die Identität des Besitzers).
* **Plugins**: Home Assistant gegen ein simuliertes HA (Labels, HAs Freigabe-Regeln,
  ausgeblendete gefährliche Dienste, gesprochene Bestätigung für Schlösser und Türen,
  Klingel-Ablauf mit Bildtext als Daten, Besuchermodus, eine Sprechanlage mit Tor und
  Fußgängertür) und der Tapo-Treiber (Energiemodi, kein Verbindungsaufbau beim Health-Check
  einer Akkukamera, Aufwecken).
* **Audio**: Selbstgespräch mit echten Modellen in einem simulierten Raum
  ([AUDIO.md](AUDIO.md#getestet)).
* **DB**: dauerhaftes Vergessen im Gedächtnis ([MEMORY.md](MEMORY.md)).
* **E2E**: zwei simulierte Räume mit akustischem Echo, echte lokale STT/TTS/Wakeword,
  Gemini als LLM: Gespräch, Raum-Routing, kein Echo, Timeout, doppelte Wakewords,
  parallele Gespräche, Display-Kopplung mit Bestätigung, proaktive Automation,
  Gespräch fortsetzen (gleiche Stimme 0,82 → fortgesetzt, Rückfrage „wie viele Einwohner
  hat sie?“ richtig auf Rom bezogen; andere Stimme 0,26 → neues Gespräch),
  Sprech-Automation startet einen Dialog, Stimmprofil: aus echter Gesprächssprache
  angelegt (3 Proben), beim nächsten „Hey Jarvis“ mit gleicher Stimme erkannt
  (Ähnlichkeit 0,75), andere Stimme nicht. Der Ablauf „im Gespräch anlegen lassen“
  hat beim ersten Lauf funktioniert; Wiederholungen scheiterten am erschöpften
  Gemini-Kontingent (429), nicht an der Funktion.
  Geräte-App: ein skriptgesteuertes Browser-Gerät koppelt sich mit Mikrofon,
  Lautsprecher und Kamera, bekommt automatisch einen Endpoint mit 4 Rollen,
  liefert Snapshots; „Hey Jarvis“ und eine Frage über das WebSocket-Mikrofon
  starten ein Gespräch, die Antwort kommt als Audio beim Gerät an.

**Hinweis zu E2E:** Die Suite nutzt das konfigurierte Cloud-LLM (Gemini). Am
2026-10-15 lieferte Gemini zeitweise gleichzeitig 429 (Kontingent erschöpft) für
`gemini-3.8-flash` und 503 (Überlastung) für den Fallback. In diesem Fall
antwortet der Assistent korrekt mit einer Fehlermeldung, und drei Tests schlugen
fehl. Die direkte Wiederholung bestand 5/5, obwohl im selben Zeitraum 8 weitere
429/503-Fehler über die Fallback-Kette abgefangen wurden. Für stabile Läufe ein
lokales LLM als zusätzlichen Fallback eintragen.

## Abnahmekriterien

Legende: ✅ nachgewiesen · 🟡 teilweise (was fehlt, steht dabei) · ⏳ offen.

| # | Kriterium | Status | Nachweis |
| --- | --- | --- | --- |
| 1 | Geräteerkennung | ✅ | Netzwerksuche findet die **Tapo C200** in 6 s, schlägt den Tapo-Treiber mit Modell „C200“ vor und erkennt sie als bereits angelegt. Eingerichtet zeigt sie die gemessenen Fähigkeiten (Video, Audio rein/raus, Snapshot). PTZ fehlt in der Liste, weil dafür das Cloud-Passwort fehlt. Das ist korrekt ermittelt, nicht geraten. Die C410 (Akku) war damals meist im Schlaf; ihr Aufwachverhalten wurde später gemessen (siehe „Weitere Live-Prüfungen (2026-12-09/10)“). |
| 2 | Raumzuordnung | ✅ | Echte Hardware: C200 (Kamera, Mikrofon, Lautsprecher) als Endpoint „Poolhaus Kamera“ im Raum Poolhaus. E2E: kombinierte Geräte pro Raum. |
| 3 | Sprachgespräch | ✅ | Echte Hardware: „Hey Jarvis“ an der C200 → Session → Antwort (Gemini Live) über den Lautsprecher der C200. E2E: Pipeline-Modus mit Antwort im selben Raum. |
| 4 | Keine Echo-Schleife | ✅ | Echte Hardware (C200): keine Selbstauslösung. Audio-Tests: Antwort enthält absichtlich das Wakeword → kein Wake, kein durchgelassenes Echo. E2E: keine Echo-Turns im Transkript. |
| 5 | Timeout | ✅ | Echte Hardware und E2E: Ende durch Inaktivität (`end_reason = inactivity`), danach ist wieder ein Wakeword nötig. |
| 6 | Keine falsche Raumausgabe | ✅ | E2E: Küchenlautsprecher bekommt kein einziges Frame, wenn im Wohnzimmer gefragt wird. Unit: Output-Router-Regeln. |
| 7 | Doppelte Wakewords | ✅ | E2E: dasselbe Wakeword in zwei Räumen (leiser in der Küche) → genau eine Session, im lauteren Raum. Unit: Arbitrierung inkl. verspäteter Duplikate. Mit zwei echten Mikrofonen nicht getestet (C410 nicht dauerhaft erreichbar). |
| 8 | Parallele Gespräche | ✅ | E2E: zwei Räume in getrennten Arbitrierungsgruppen fragen gleichzeitig, jeder bekommt seine Antwort. |
| 9 | Personenregistrierung | 🟡 | Vorstellen per Sprache (`identity.introduce`), Einwilligung mit Nachweis und Registrierung mit Qualitätsprüfung sind implementiert; `identity.register_face` verlangt eine ausdrückliche Bestätigung (Mechanismus unit-getestet). **Offen:** der Ablauf mit einer echten Person vor der Kamera. |
| 10 | Wiedererkennung | 🟡 | YuNet/SFace sind im Container geladen (Plugin `vision-opencv` läuft, Gesichtsprüfung in der Vision-Pipeline aktiv); Abstimmung über starke und schwache Treffer ist implementiert. **Offen:** Test mit echter Person. |
| 11 | PTZ-Tracking | 🟡 | Regelung unit-getestet (Totzone, Schrittweite, Rate, Zielbindung, Heimkehr, manuelle Übersteuerung). Echte C200: manuelles Schwenken funktioniert (rechts und zurück, per Bildvergleich bestätigt). **Offen:** Verfolgen einer Person. |
| 12 | Erinnerung | ✅ | Live: „Merk dir …“ in Session A, richtige Antwort in neuer Session B. Vergessen mit Rückfrage; dauerhaft (DB-Test und live). |
| 13 | Automation | 🟡 | Live: der Satz aus dem Kriterium (mit Personenname) legt eine korrekte Automation an. E2E: das Erkennungs-Event startet im richtigen Raum eine proaktive Begrüßung, `once` greift. **Offen:** Auslösung durch eine echte Gesichtserkennung (hängt an 9/10). |
| 14 | Display-Ausgabe | ✅ | E2E: Display im Wohnzimmer gekoppelt und gewählt. Echter Browser: Dashboard mit Kurs, Chart und Tabelle gerendert. |
| 15 | Display-Bestätigung | ✅ | E2E: das Tool wartet nachweislich auf das `ack`. Echter Browser: `ack` nach dem Zeichnen; Hintergrundseite meldet sofort „nicht sichtbar“, statt Erfolg vorzutäuschen. |
| 16 | Provider-Wechsel | ✅ | Live: Rolle `conversation` nur per Konfiguration auf einen neuen OpenAI-kompatiblen Endpoint umgestellt (Gemini über dessen OpenAI-Schnittstelle); die Antwort kam laut Nutzungsprotokoll von `oai:gemini-oai`. Keine Codeänderung. Fallback bei Überlastung (503/429) im Betrieb beobachtet. |
| 17 | Plugin-Installation | ✅ | Live: Zip hochgeladen → als `untrusted` in der Sandbox → Start ohne Rechte abgelehnt → Recht gewährt → aktiv, Tool erscheint, der Assistent nutzt es → deaktiviert → Tool verschwindet. |
| 18 | Tool-Entwicklung | ✅ | Live: „Kalenderwoche und Wochentag zu einem Datum“ → Spezifikation, Code, Tests → statische Prüfung → Tests in der Sandbox (2 bestanden) → Sicherheitsreview → Freigabe → der Assistent beantwortet „KW von 24.12.2026?“ korrekt mit dem neuen Tool → Deaktivierung. Live (2026-10-20): „ein Plugin, das alle 5 Minuten prüft, ob es in Bozen zu regnen anfängt, und Bescheid sagt“ → Plugin mit Tool, Hintergrundjob und Event-Typ; einmal überarbeitet; freigegeben → läuft in der Sandbox, der Event-Typ `plugin.gen-rain-monitor.rain_started` steht im Katalog und wird für Automationen angeboten. **Offen:** ein echter Regenbeginn, der eine Automation auslöst. |
| 19 | Neustart | ✅ | `docker compose down` + `up`: Räume, Geräte, Endpoints, Plugins (aktiv), Personen, Erinnerungen, Automationen, KI- und Systemeinstellungen identisch. Zusätzlich Backup in ein getrenntes Projekt wiederhergestellt. |
| 20 | Fehlerbehandlung | ✅ | Live: die C410 ist meist offline, die C200 arbeitet unbeeinflusst. Neustarts einzelner Dienste: Medienserver → Kameras nach 2 s wieder da; Datenbank → API nach 3 s; Sandbox → Sandbox-Plugins nach 44 s automatisch neu gestartet. Ein fehlschlagendes Plugin (fehlende Rechte) wird `failed` markiert, alles andere läuft weiter. Gemini-Überlastung: Fallback statt Ausfall. Unit: Bus-Fehlerisolation, hängende Provider. |

### Weitere Live-Prüfungen (2026-10-20)

* **Privatsphäre-Modus per Sprache** (Textchat an die C200): „schalte die Kamera aus“ →
  Privatsphäre-Modus an, direkt an der Kamera mit pytapo geprüft; „wieder an“ → aus.
* **Zuhörpause**: „hör hier eine Minute nicht zu“ → Wakeword am Endpoint aus, eine
  einmalige Automation hat es nach 60 s wieder eingeschaltet und lief genau einmal.
* **E2E mit englischem System-Prompt**: 13/13 bestanden (Fragen auf Deutsch und
  Italienisch).

### Weitere Live-Prüfungen (2026-12-09/10)

* **Home Assistant** ([HOMEASSISTANT.md](HOMEASSISTANT.md)), nur lesend gegen eine echte
  HA-Installation: Erkennung, Sichtbarkeit, Labels, Klingelprotokoll mit Fotos. Mit echter
  Klingel und echtem Tor: Klingeln am Hoftor → der Assistent meldet es im Gespräch mit einer
  Analyse des Kamerabilds → „Öffne das Tor“ → eine Rückfrage → „Ja“ → das Tor geht auf.
  **Nicht getestet:** Erkennung eines bekannten Gesichts an der Tür, die Fußgängertür, der
  Besuchermodus mit einem Außengerät als `guest`-Endpunkt. Die Regeln für `guest`-Endpunkte
  sind nur durch Unit-Tests abgedeckt.
* **Tapo C410 (Akkukamera)**, Firmware 1.2.1 ([DEVICES.md](DEVICES.md)): Ein Verbindungsaufbau
  zu Port 8800 weckt die schlafende Kamera in etwa einer Sekunde, sie bleibt rund 30 s wach,
  ein Ping weckt sie nicht. Außerdem wacht sie alle paar Minuten von selbst für 3 bis 6 s auf;
  das ist kein Bewegungssignal. Lautsprecher: Ein Testton war zu hören; JuStAI weckt die
  Kamera, der Ton kommt nach etwa 6 s an. **Nicht getestet:** der Akkumodus über mehrere Tage
  an der Kamera, RTSP/ONVIF (nur die Ports 8800 und 443 antworten).

### Was nur der Benutzer machen kann (offene Punkte)

* **9/10/13 mit echter Person**: vor die C200 stellen, „Ich bin …“ sagen, der
  Gesichtsregistrierung zustimmen. Später erneut vor die Kamera gehen; die
  Begrüßungs-Automation sollte dann auslösen.
* **11**: Im Gerät *Tapo C200* das Tapo-Cloud-Passwort oder ein Kamerakonto
  (Tapo-App → Kamera → Erweitert → Kamerakonto) eintragen, dann `ptz.follow`.
* **Barge-in mit echter Hardware**: Die C200 schaltet ihr Mikrofon während der
  Wiedergabe stumm, damit ist Unterbrechen physikalisch unmöglich. Für einen Test
  braucht es ein Gerät mit echtem Full-Duplex (z. B. USB-Freisprecheinrichtung).
* **Display auf einem Fernseher**: bisher nur im Desktop-Browser geprüft.
* **Installationsskript** (`scripts/install.sh`, 2026-10-16, als eigenes
  Compose-Projekt neben der laufenden Instanz): per `curl … | bash` in leerem
  Ordner (klont von GitHub, Ports 8080/8443 belegt → 8081/8444, LAN-IP erkannt,
  zufälliges Passwort angezeigt und Anmeldung damit erfolgreich); interaktiv in
  einem Pseudo-Terminal (eigenes Passwort, Anmeldung erfolgreich, `.env` mit Rechten
  600); erneuter Aufruf (behält `.env`, baut neu). HTTPS über die LAN-IP mit dem
  CA-Zertifikat geprüft. Nicht getestet: Docker-Neuinstallation auf einem Rechner
  ohne Docker.
* **Geräte-App auf echten Handys/Tablets**: Setup-Seite, Kopplung und
  Einstellungskarte im Desktop-Browser geprüft, der Medienweg per E2E-Test.
  Headless-Chrome mit simulierter Kamera/Mikrofon und strenger Autoplay-Regel:
  nach dem Koppeln und nach einem Neuladen ohne Berührung kommen Kamerabilder und
  Mikrofon an; das Livebild (MJPEG) läuft in der Admin-UI. Echo-
  Unterdrückung des Browsers, Hintergrundverhalten mobiler Browser und die
  Zertifikatsinstallation auf Android/iOS sind noch nicht auf echten Geräten
  getestet.

## Durch Live-Tests gefundene und behobene Fehler

Live-Prüfungen gegen die laufende Instanz haben Fehler gefunden, die keine
Unit-Tests abgedeckt hatten:

| Fehler | Behebung |
| --- | --- |
| Vergessenes kam durch die Gedächtnis-Extraktion der alten Session zurück | Grabsteine, DB-Test |
| Dashboard stürzte nach dem Login ab (`_cooldowns` als Rolle in `/api/ai/status`) | eigenes Feld, defensive UI |
| „Begrüße X das nächste Mal“: Modell ließ `type` weg und nutzte den Namen statt der ID; Antwort blieb leer | Typen ergänzen, Namen auflösen, Validierungsdetails an das Modell, Ersatzantwort |
| Sandbox-Testlauf je nach Zufalls-Verzeichnisname nicht importierbar | fester Pfad, `pythonpath` |
| Generierter Klassenname umbenannt, Tests fanden ihn nicht | Alias statt Umbenennen |
| Zweites Tool-Projekt mit gleichem Namen brach ab (Unique-Constraint) | eindeutige Plugin-IDs |
| „Wo ist das nächste McDonald's?“: der Assistent behauptete, kein Internet zu haben, und lehnte auch auf zweimalige Bitte ab, ein Plugin zu bauen; der System-Prompt erwähnte `tools.develop` nicht, eine Websuche gab es nicht | Google-Suche von Gemini neben den eigenen Tools (Realtime und Pipeline), Standort des Hauses in den Einstellungen und im Prompt, Prompt-Regel, `tools.develop` anzubieten und zu starten; Unit-Tests, E2E per Sprache (Realtime), live per Textchat |
| Plugin-Erzeugung brach ab („Replacement index 0 out of range“) nach der Übersetzung des Prompts | geschweifte Klammern im Prompt maskiert, Unit-Test |
| Tests generierter Plugins schlugen fehl („'dict' object is not callable“): das Modell übergab JSON direkt als HTTP-Route | `FakePluginContext` akzeptiert `dict`/`list`/`str`/Funktionen als Routen, Unit-Test |
| Deaktivieren der C200 hing über 2 Minuten (Gerät als deaktiviert markiert, Verbindungen blieben) | `Supervisor.stop` wartete unbegrenzt auf Tasks, die auf Abbruch nicht reagieren, und verschluckte dabei den eigenen Abbruch. Jetzt: höchstens 5 s, dann Warnung mit der Stelle, an der der Task hängt; jeder Schritt beim Stoppen eines Geräts (Audio, Vision, Treiber, go2rtc) höchstens 10 s, langsame Schritte werden mit Namen geloggt. Live: Deaktivieren 0,2–0,3 s |
| Kameralautsprecher (C200) stumm, obwohl alle Bytes an der Kamera ankamen; auch nach go2rtc- und Kamera-Neustart. Eine frische zweite Verbindung und die Tapo-App waren hörbar | eigene, pro Gespräch neu geöffnete Lautsprecher-Verbindung (`<stream>_talk`), Schließen nach 90 s Stille; Zustellprüfung erkennt jetzt auch Kameraverbindungen, die go2rtc als Consumer führt ([AUDIO.md](AUDIO.md)). Testton danach technisch zugestellt (Login 4,1 s) |
| Erinnerung „in einer Viertelstunde“ wiederholte sich alle 5 s (18× in 1,5 min, dann erst durch das Limit von 20 Läufen pro Stunde gestoppt) | Der Zeitplaner prüfte bei `at`-Triggern `run_count` an seiner zwischengespeicherten Kopie, die nur die Datenbank hochzählte. Jetzt: einmalig über den Auslösezeitpunkt, `at`-Automationen werden nach dem Lauf deaktiviert, Cache nach jedem Lauf neu geladen. Unit-Test und live geprüft (1 Lauf, danach deaktiviert) |
| „Hey Jarvis, wie spät ist es?“ ohne Pause blieb unbeantwortet: Audio zwischen Wakeword und bereiter Session (1,4–1,7 s) wurde verworfen | behoben: Puffer pro Endpoint, Wiedergabe ab dem Wakeword mit VAD-Entscheidung Pause/keine Pause, Pipeline ignoriert Kurz-Äußerungen; E2E in beiden Modi ([AUDIO.md](AUDIO.md#sprechen-ohne-pause-nach-dem-wakeword)) |
| Installation: mit geändertem `JUSTAI_HTTPS_PORT` (z. B. 8444, weil 8443 belegt) lauschte der Core im Container auf 8444, Docker leitete aber auf 8443 weiter – HTTPS nicht erreichbar | behoben: Container-Port fest 8443, `JUSTAI_HTTPS_PORT` nur noch Host-Port und Anzeige |
| Geräte-App: Livebild in der Admin-UI „nicht verfügbar“ (fragte MP4 von go2rtc an, App-Kameras haben keinen Stream); nach dem automatischen Neuladen bei Updates keine Kamera/kein Mikrofon mehr, bis jemand tippt | behoben: MJPEG-Livebild, Selbststart, Ton per Berührung nachholbar; im Browser geprüft |
| Display: doppelte Achsenbeschriftung, „Gespräch“-Anzeige durch Text-Chats, unklare Fehler bei unsichtbarer Seite, kein Neuladen nach Updates | behoben, im Browser geprüft |
| Zeitzone der Einstellungen wurde von Automationen ignoriert; Schalter ohne Funktion in den Einstellungen | verdrahtet bzw. entfernt |
| Kein Schutz gegen Passwort-Raten, keine Security-Header | Drosselung, CSP u. a. |
| Discovery schlug für Tapo den ONVIF-Treiber vor (ohne Lautsprecher) | herstellerspezifischer Treiber hat Vorrang |
| Nach einem Neustart von go2rtc blieben alle Kameras unerreichbar (Streams nur im Speicher) | Watchdog stellt Streams wieder her; live: 2 s |
| Erste Ausgabe nach einer Pause unhörbar (Kanal nach 2 min geschlossen, Neuaufbau zu langsam) | Kanal bleibt offen, Sprache wartet auf Bereitschaft |
| Ton blieb nach Kamera-Reconnect dauerhaft stumm (go2rtc holte ab, lieferte aber nicht an die Kamera) | Zustellungsprüfung an go2rtc, automatischer Neuaufbau |

## Bekannte Instabilität

Die beiden Full-Duplex-Tests in `backend/tests/audio` sind nicht deterministisch,
weil Piper die Testsprache bei jedem Lauf leicht anders erzeugt. Im Mittel schlägt
etwa einer von drei bis sechs Läufen fehl: mal wird eine echte Unterbrechung zu spät
erkannt, mal (seltener seit der Toleranz um die geschätzte Echoverzögerung) Echo als
Unterbrechung gewertet. Half Duplex, der Modus der C200, ist davon nicht betroffen.
Offen: reproduzierbare Testsprache und eine Abstimmung über viele Varianten.

## Nicht automatisiert getestet

* Konsolidierung des Gedächtnisses (Zusammenführen, Widersprüche)
* Realtime-Modus (Gemini Live) nur manuell mit der C200, nicht in der E2E-Suite
* Plugin-Abhängigkeiten und Updates hochgeladener Plugins
* Retention-Job
* Lastverhalten mit vielen Kameras
* Home Assistant: was nicht ausprobiert wurde, steht unter „Weitere Live-Prüfungen (2026-12-09/10)“
* Akkukamera-Modus über mehrere Tage (Akkulaufzeit)
