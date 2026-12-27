# EEG GrünLicht für Home Assistant

Mit dieser Integration verbindest du dein Home Assistant mit deinem Mitgliedskonto bei der Erneuerbare-Energie-Gemeinschaft **EEG Grünes Licht**. Home Assistant zeigt dann deine Mitgliedsdaten an, übernimmt die Viertelstundenwerte der EEG in seine Statistik und zeigt eine Vorschau, wann die EEG Strom übrig hat.

Die Teilnahme ist freiwillig. Die Verbindung geht immer von deinem Home Assistant aus nach außen, eine Portfreigabe am Router ist nicht nötig.

## Was die Integration kann

| Bereich | Inhalt | Status |
| --- | --- | --- |
| Verbindung | Kopplung mit dem Mitgliedskonto; Energiegemeinschaft, Mitgliedsnummer, Rolle, Zählpunkte und Verbindungsstatus als Sensoren | verfügbar |
| Viertelstunden- und Tageswerte | Viertelstundenwerte der EEG als Langzeitstatistik; Tageswerte des letzten vollständigen Tages für dich und für die ganze EEG, mit Anteil aus der EEG; Tageswerte der ganzen EEG als Verlauf (ab 0.6.0) | verfügbar, nur Empfang, abschaltbar |
| Überschuss-Vorschau | Vorschau der ganzen EEG bis Ende morgen: „EEG-Überschuss“, „EEG-Überschuss jetzt“ und „Nächstes Überschuss-Fenster“ | verfügbar ab 0.5.0, nur Empfang, standardmäßig aus |
| Haushaltsprofil | nach Freigabe an die EEG-Verwaltung: erkannte Geräte, ergänzende Angaben und Lieferverträge | verfügbar, standardmäßig aus |
| Meine Angaben | Geräte in „Meine Angaben“ eintragen: PV-Anlage, Batteriespeicher, Wärmepumpe und E-Auto mit Leistung bzw. Kapazität; eigene Freigabe | verfügbar ab 0.4.0, standardmäßig aus |
| Live-Erzeugung teilen | nach Freigabe je Viertelstunde der Mittelwert deiner PV-Leistung für die Vorschau der EEG | verfügbar ab 0.5.0, standardmäßig aus |
| Live-Netzbezug teilen | nach Freigabe je Viertelstunde Netzbezug und Netzeinspeisung aus den Netz-Zählern deines Energie-Dashboards, damit die EEG Verbrauch und Überschuss besser schätzen kann | verfügbar ab 0.5.0, standardmäßig aus |
| Fahrplan | Fahrplan der EEG für die Gerätesteuerung | geplant |

## Voraussetzungen

- Home Assistant 2024.11 oder neuer, empfohlen ist die aktuelle Version
- ein Mitgliedskonto im Mitgliederportal der EEG Grünes Licht

## Installation

### Über den Marketplace (Home Assistant 2026.11 und neuer)

Den Marketplace können nur Administratoren von Home Assistant verwenden.

1. Öffne in Home Assistant **Settings → Marketplace**. Beim ersten Besuch bestätigst du den Hinweis mit **I understand the risks and agree**.
2. Wähle **Add from link** und gib diese Adresse ein: `https://github.com/GruenLicht/ha-eeg-gruenlicht`. Beim ersten Mal verbindet Home Assistant den Marketplace mit GitHub: Du bekommst einen Code, gibst ihn auf https://github.com/login/device ein und bestätigst. Dafür brauchst du ein kostenloses GitHub-Konto.
3. Öffne „EEG GrünLicht“ und klicke **Install**. Danach geht es direkt mit der Einrichtung weiter (siehe unten), ein Neustart ist dafür nicht nötig.

### Auf eine neue Version aktualisieren (Marketplace)

1. Öffne **Settings → Marketplace → EEG GrünLicht**, dort das Menü **⋮** und wähle **Refresh information**. Damit holt Home Assistant den aktuellen Stand von GitHub.
2. Installiere das angebotene Update. Updates erscheinen auch unter **Settings → Updates**.
3. Starte Home Assistant neu. Erst danach läuft die neue Version. Home Assistant weist mit einer Reparaturmeldung darauf hin und kann den Neustart von dort aus starten.

### Über HACS (ältere Versionen von Home Assistant)

1. Öffne **HACS**, dann das Menü **⋮ → Custom repositories**.
2. Gib als Repository `https://github.com/GruenLicht/ha-eeg-gruenlicht` ein, als Typ **Integration**, und klicke **Add**.
3. Suche in HACS nach „EEG GrünLicht“ und klicke **Download**.
4. Starte Home Assistant neu.

### Von Hand

Kopiere den Ordner `custom_components/eeg_gruenlicht` aus diesem Repository nach `/config/custom_components/` in deinem Home Assistant und starte Home Assistant neu.

## Einrichtung

1. Öffne in Home Assistant **Settings → Devices & services → Add integration** und wähle **EEG GrünLicht**.
2. Öffne in einem zweiten Fenster das Mitgliederportal der EEG und dort **App verbinden**. Unter dem QR-Code steht ein 8-stelliger **Kurzcode**.
3. Gib den Kurzcode in Home Assistant ein und klicke **Submit**.
4. Home Assistant zeigt einen 6-stelligen Code. Im Portal erscheint gleichzeitig eine Anfrage von „Home Assistant“. Wenn dort derselbe Code steht, bestätige sie. Dafür hast du 2 Minuten.
5. Fertig: Es erscheint das Gerät **EEG GrünLicht** mit deinen Daten.

Die Viertelstundenwerte werden danach im Hintergrund geladen. Beim ersten Mal holt die Integration bis zu ein Jahr nach, das dauert einige Minuten. Bis zu welchem Tag echte Werte vorliegen, zeigt der Sensor **Viertelstundenwerte bis**.

## Freigaben: der Dialog in Schritten

Alles Weitere stellst du unter **Settings → Devices & services → EEG GrünLicht → Configure** ein. Der Dialog geht in Schritten:

1. **Freigaben:** was du einschaltest. Jede Freigabe zeigt ihr Ziel: **nur Empfang** (Home Assistant holt Daten und sendet dafür nichts), **für die EEG-Verwaltung**, **Meine Angaben** oder **EEG-Prognose**. Hier stellst du auch die Schwelle für „EEG-Überschuss jetzt“ ein.
2. **Geräte:** nur beim Haushaltsprofil und bei „Meine Angaben“.
3. **Strombezug, Einspeisung, Anmerkungen:** nur beim Haushaltsprofil.
4. **Live-Erzeugung teilen:** nur bei dieser Freigabe.
5. **Live-Netzbezug teilen:** nur bei dieser Freigabe.
6. **Das wird übertragen:** je Ziel, was nach dem Speichern übertragen wird, mit Hinweisen auf fehlende Zahlen. Mit **Submit** speicherst du.

Nach dem Speichern lädt Home Assistant die Integration neu und gleicht die Freigaben gleich mit der EEG ab.

## Viertelstundenwerte anzeigen

Die Werte stehen als Statistiken mit dem Namen „EEG GrünLicht …“ zur Verfügung: Verbrauch, Bezug aus der EEG, Bezug aus dem Netz, Erzeugung, Einspeisung in die EEG und Einspeisung ins Netz.

**Nicht als weitere Netzquelle ins Energie-Dashboard eintragen.** Die Werte der EEG beruhen auf denselben Zählerdaten wie dein Netzbezug und deine Einspeisung. Hast du im Energie-Dashboard schon deinen Zähler, deinen Wechselrichter oder einen anderen Netzbezug eingetragen und fügst die EEG-Werte als weitere Netzquelle hinzu, zählt Home Assistant dieselbe Energie doppelt.

Zeige die EEG-Werte stattdessen in einem eigenen Dashboard mit der Karte **Statistics graph**. Diese Vorlage zeigt die letzten 30 Tage als Tagessäulen:

```yaml
type: statistics-graph
title: EEG GrünLicht
chart_type: bar
period: day
days_to_show: 30
stat_types:
  - change
entities:
  - eeg_gruenlicht:KENNUNG_consumption
  - eeg_gruenlicht:KENNUNG_from_eeg
  - eeg_gruenlicht:KENNUNG_from_grid
  - eeg_gruenlicht:KENNUNG_production
  - eeg_gruenlicht:KENNUNG_to_eeg
  - eeg_gruenlicht:KENNUNG_to_grid
```

Ersetze `KENNUNG` durch die Kennung deines Mitgliedskontos. Die vollständigen Namen der Statistiken stehen beim Sensor **Viertelstundenwerte bis** unter den Attributen bei `statistic_ids`. Füge die Karte im Dashboard über **Add card → Manual** ein.

Gut zu wissen:

- Die EEG bekommt die Messwerte vom Netzbetreiber mit einigen Tagen Verzögerung, bei Wiener Netze derzeit etwa 10 bis 15 Tage. Bis dahin stehen für diese Tage Nullen in der Statistik.
- Die Integration lädt alle 12 Stunden die letzten 30 Tage neu. Verspätete oder korrigierte Werte ersetzen so die Nullen automatisch.
- Home Assistant speichert Statistik stündlich. Je vier Viertelstunden werden zu einer Stunde zusammengefasst.

## Tageswerte

Mit den Viertelstundenwerten holt Home Assistant alle 12 Stunden auch die Tageswerte der letzten 30 Tage, für dein Mitgliedskonto und für die ganze EEG. Die Sensoren zeigen den **letzten vollständigen Tag**; welcher Tag das ist, steht im Attribut `date`.

- Für dich: **Verbrauch**, **Bezug aus der EEG**, **Bezug aus dem Netz**, **Erzeugung**, **Einspeisung in die EEG**, **Einspeisung ins Netz** (jeweils „letzter Tag“, in kWh) und **Anteil aus der EEG** in Prozent.
- Für die ganze EEG: dieselben Werte mit „EEG gesamt:“ davor.
- Gab es an dem Tag keinen Verbrauch, ist der Anteil „unbekannt“, nicht 0.
- Die Sensoren selbst sind keine Zähler und zeigen immer nur den letzten vollständigen Tag. Für den Verlauf deiner eigenen Werte nimm die Viertelstundenwerte, für den Verlauf der ganzen EEG die Statistiken im nächsten Abschnitt.

### Verlauf der ganzen EEG (ab 0.6.0)

Die Tageswerte der ganzen EEG speichert Home Assistant zusätzlich als Langzeitstatistik, ein Wert je Tag. Es sind sechs Statistiken mit den Namen „EEG GrünLicht EEG gesamt: Verbrauch“, „… Bezug aus der EEG“, „… Bezug aus dem Netz“, „… Erzeugung“, „… Einspeisung in die EEG“ und „… Einspeisung ins Netz“, jeweils in kWh. Den Anteil aus der EEG gibt es nur als Sensor, nicht als Verlauf.

- Beim ersten Mal, und erneut nach einer neuen Kopplung oder einem Wechsel der EEG, holt Home Assistant die Tageswerte der EEG der letzten 12 Monate nach, soweit die EEG sie hat. Dafür fragt es in Abschnitten zu höchstens 62 Tagen nacheinander ab, mit einer Pause von 30 Sekunden dazwischen; das dauert etwa drei Minuten. Wird es dabei unterbrochen, etwa durch einen Neustart oder weil die EEG gerade nicht erreichbar ist, setzt es später an derselben Stelle fort.
- Danach braucht der Verlauf keine eigenen Abfragen: Home Assistant übernimmt die Tageswerte, die es ohnehin alle 12 Stunden für die letzten 30 Tage holt. Ein verspäteter oder korrigierter Tag in diesem Zeitraum ersetzt den bisherigen Wert, und die Summen aller späteren Tage stimmen wieder.
- Es stehen nur vollständige Tage in der Statistik, jeweils mit Beginn um Mitternacht (österreichische Zeit), auch an den Tagen der Zeitumstellung.
- Die Namen der Statistiken enthalten die Kennung deiner EEG. Den vollständigen Namen findest du bei den Sensoren „EEG gesamt: …“ unter den Attributen bei `statistic_id`.

Diese Vorlage für die Karte **Statistics graph** zeigt die letzten 12 Monate als Monatssäulen:

```yaml
type: statistics-graph
title: EEG gesamt
chart_type: bar
period: month
days_to_show: 365
stat_types:
  - change
entities:
  - eeg_gruenlicht:eeg_KENNUNG_consumption
  - eeg_gruenlicht:eeg_KENNUNG_from_eeg
  - eeg_gruenlicht:eeg_KENNUNG_production
  - eeg_gruenlicht:eeg_KENNUNG_to_eeg
```

Ersetze `KENNUNG` wie oben beschrieben und füge die Karte im Dashboard über **Add card → Manual** ein. Für Tagessäulen nimm `period: day` und zum Beispiel `days_to_show: 30`. Auch diese Werte gehören nicht ins Energie-Dashboard: Es sind Summen der ganzen EEG, nicht dein Haushalt.

## Überschuss-Vorschau der EEG

Die Vorschau zeigt, wann die ganze EEG voraussichtlich mehr Strom erzeugt, als ihre Mitglieder verbrauchen. Sie enthält nur Summen der Gemeinschaft, keine Werte einzelner Mitglieder. Sie ist standardmäßig aus; schalte im Dialog **Überschuss-Vorschau abrufen · nur Empfang** ein. Dann holt Home Assistant sie eine Minute nach jeder Viertelstunde; sie reicht bis Ende morgen.

- **EEG-Überschuss** (kW): erwarteter Überschuss in der laufenden Viertelstunde. Ein negativer Wert heißt, die EEG braucht mehr, als sie erzeugt. In den Attributen stehen Erzeugung, Verbrauch und das Verfahren der laufenden Viertelstunde sowie unter `forecast` die ganze Vorschau.
- **EEG-Überschuss jetzt**: an, wenn der erwartete Überschuss die Schwelle erreicht. Die Schwelle stellst du im ersten Schritt des Dialogs ein, Standard ist 4 kW.
- **Nächstes Überschuss-Fenster**: Beginn des nächsten zusammenhängenden Zeitraums über der Schwelle, auch wenn er gerade läuft; Ende und erwartete kW stehen in den Attributen. Erreicht die Vorschau die Schwelle bis Ende morgen nicht, zeigt der Sensor **Unbekannt**.
- Ist die Vorschau gerade nicht erreichbar, gilt die zuletzt geholte weiter, bis sie abläuft. Gibt es keine Vorschau, sind die Sensoren nicht verfügbar.
- Die EEG schaltet die Vorschau erst frei, wenn sie genau genug ist. Bis dahin zeigen die drei Sensoren **Nicht verfügbar**, auch wenn du die Vorschau eingeschaltet hast. Du musst nichts tun: Home Assistant fragt weiter alle 15 Minuten nach, und die Sensoren erscheinen, sobald die EEG die Vorschau freischaltet.

**Noch eine Vorschau:** Wie genau sie ist, wird gerade ausgewertet. Für eine EEG, in die gerade viele Mitglieder gewechselt sind, können die Werte einige Wochen zu niedrig liegen, bis genug Messwerte der neuen Mitglieder vorliegen.

### Beispiel: Auto bei EEG-Überschuss laden

Diese Automation schaltet die Wallbox ein, solange die EEG seit 10 Minuten Überschuss hat, und wieder aus, wenn er 10 Minuten lang fehlt. Ersetze `switch.wallbox_laden` durch den Schalter deiner Wallbox. Die Kennung von „EEG-Überschuss jetzt“ kann bei dir anders lauten; du findest sie beim Gerät **EEG GrünLicht**.

```yaml
alias: Auto bei EEG-Überschuss laden
mode: single
triggers:
  - trigger: state
    entity_id: binary_sensor.eeg_grunlicht_eeg_uberschuss_jetzt
    to: "on"
    for: "00:10:00"
  - trigger: state
    entity_id: binary_sensor.eeg_grunlicht_eeg_uberschuss_jetzt
    to: "off"
    for: "00:10:00"
actions:
  - choose:
      - conditions:
          - condition: state
            entity_id: binary_sensor.eeg_grunlicht_eeg_uberschuss_jetzt
            state: "on"
        sequence:
          - action: switch.turn_on
            target:
              entity_id: switch.wallbox_laden
    default:
      - action: switch.turn_off
        target:
          entity_id: switch.wallbox_laden
```

**Mit evcc:** evcc regelt das Laden selbst und lädt im Modus „PV“ nur mit dem Überschuss deiner eigenen Anlage. Schalte deshalb nicht die Wallbox, sondern stelle in der Automation den Lademodus deines Ladepunkts um, zum Beispiel bei EEG-Überschuss auf „Min+PV“ oder „Schnell“ und danach zurück auf „PV“. In der evcc-Integration für Home Assistant ist der Lademodus eine Auswahl-Entität (`select`) je Ladepunkt; statt `switch.turn_on` nimmst du dann `select.select_option`.

## Haushaltsprofil an die EEG melden

Die EEG möchte ihren Mitgliedern individuellere Angebote machen und ihre Tarife gestalten. Dafür kannst du ihr freiwillig melden, welche Energiegeräte und welche Lieferverträge du hast.

Das Haushaltsprofil geht an die EEG-Verwaltung. In „Meine Angaben“ erscheint es nicht; dafür gibt es die eigene Freigabe im nächsten Abschnitt.

1. Schalte im Dialog **Haushaltsprofil melden · für die EEG-Verwaltung** ein.
2. **Geräte:** Home Assistant zeigt die erkannten Geräte (siehe „Erkannte Geräte“). Wähle aus, welche du meldest, und ergänze, was Home Assistant nicht weiß, zum Beispiel die Leistung der PV-Anlage.
3. **Strombezug:** Lieferant, Produkt und Art des Tarifs. Steht dein Tarif nicht in der Liste, wähle **anderer Tarif** und trage den Namen ein.
4. **Einspeisung:** Wer deinen Überschussstrom abnimmt, falls du eine Erzeugungsanlage hast; auch hier gibt es **anderer Tarif**.
5. **Anmerkungen:** Weitere Geräte oder Anmerkungen, freiwillig.
6. **Das wird übertragen:** prüfen und mit **Submit** speichern.

Übertragen werden je Gerät Gerätetyp, Hersteller, Modell, der Name der Home-Assistant-Integration, über die es eingebunden ist (zum Beispiel „fronius“), und Kennwerte wie die Batteriekapazität. Dazu kommen deine Angaben im Dialog, also die Lieferverträge und das Feld „Weitere Geräte oder Anmerkungen“, sowie der Zeitpunkt deiner Freigabe, die Version der Integration und der Zweck der Meldung. Messwerte, die Gerätenamen aus deinem Home Assistant und Seriennummern werden nie übertragen. Das Profil wird einmal täglich aktualisiert.

Sehen dürfen es der Vorstand der EEG und Berechtigte, also vom Vorstand beauftragte Entwickler, soweit sie ein konkretes Angebot umsetzen. Stromlieferant und Tarif sowie Abnehmer und Einspeisetarif sehen außerdem Administratoren der EEG-Verwaltung in einer Auswertung der Tarife, je Mitglied.

Hast du vor Version 0.5.0 eingewilligt, galt der Zweck „individuellere Angebote der EEG“. Home Assistant meldet diesen Zweck weiter, bis du den Dialog einmal neu durchgehst und speicherst; die Zusammenfassung weist dann auf den erweiterten Zweck hin.

## Geräte in „Meine Angaben“ eintragen

„Meine Angaben“ ist dein Profil im Mitgliederportal und in der App GrünLicht. Statt die Geräte dort von Hand einzutragen, kann Home Assistant das für dich übernehmen.

Das ist eine eigene Freigabe. Nur wenn sie eingeschaltet ist, erscheinen die Geräte in „Meine Angaben“, auch wenn du das Haushaltsprofil meldest.

1. Schalte im Dialog **Geräte in „Meine Angaben“ eintragen · Meine Angaben** ein. Das Haushaltsprofil kann dabei aus bleiben.
2. **Geräte:** Wähle die erkannten Geräte aus und ergänze, was Home Assistant nicht weiß: Leistung der PV-Anlage, Kapazität des Batteriespeichers, elektrische Leistung der Wärmepumpe, Ladeleistung der Wallbox oder „Ich habe ein E-Auto“. Lässt du ein Feld leer, meldet Home Assistant dafür keinen Wert.
3. **Das wird übertragen:** Home Assistant zeigt, was in „Meine Angaben“ eingetragen wird, und weist auf fehlende Zahlen hin, zum Beispiel „Wärmepumpe ohne Leistung: In ‚Meine Angaben‘ steht nur ‚ja‘.“ Klicke **Submit**. Ist das Haushaltsprofil aus, folgen keine Fragen zu Lieferverträgen.

Im Portal und in der App stehen die Werte danach mit der Herkunft **aus Home Assistant**. Übertragen werden nur diese acht Angaben: PV-Anlage ja und Leistung, Batteriespeicher ja und Kapazität, Wärmepumpe ja und Leistung, E-Auto ja und Ladeleistung der Wallbox. Hersteller, Modelle und Anmerkungen gehen nicht in „Meine Angaben“. Home Assistant meldet nur, was es weiß, nie ein „nein“. Eine Ladeleistung heißt immer auch „E-Auto: ja“.

- Was du in „Meine Angaben“ selbst eingetragen hast, bleibt. Meldet Home Assistant einen anderen Wert, erscheint er dort als Vorschlag, den du mit einem Klick übernehmen kannst.
- Die Angaben werden einmal täglich und nach jeder Änderung im Dialog abgeglichen. Gemeldet wird nur, was sich geändert hat. Wählst du ein Gerät ab, nimmt Home Assistant die Meldung zurück.
- Ist die Abrechnung der EEG gerade nicht erreichbar, merkt sich die EEG die angekommenen Angaben, und Home Assistant meldet nach etwa einer Stunde erneut („wird nachgereicht“).
- Für Stellvertreter-Konten nimmt die EEG keine Meldungen an.

## Live-Erzeugung teilen

Mit dieser Freigabe hilfst du der EEG, ihre Erzeugung besser zu schätzen und die Überschuss-Vorschau zu verbessern. Ziel ist **EEG-Prognose**.

1. Schalte im Dialog **Live-Erzeugung teilen · EEG-Prognose** ein.
2. **Live-Erzeugung teilen:** Wähle den Sensor für die Leistung deiner PV-Anlage (Home Assistant schlägt einen aus deinem Wechselrichter vor), trage die Größe der Anlage in kWp ein (0,1 bis 100) und setze den Haken bei der Einwilligung.
3. **Das wird übertragen:** prüfen und mit **Submit** speichern.

Der Sensor muss eine Leistung in W oder kW liefern und eine Statistik in Home Assistant haben (state_class „measurement“), wie bei den Leistungssensoren der Wechselrichter-Integrationen üblich; sonst weist der Dialog ihn ab.

Übertragen wird je abgeschlossener Viertelstunde der Mittelwert der Leistung aus den 5-Minuten-Statistiken von Home Assistant, in kW, dazu die kWp und der Zeitpunkt deiner Einwilligung. Sonst nichts: kein Verbrauch, keine Werte von vor deiner Einwilligung. Home Assistant sendet alle 15 Minuten; ist die EEG nicht erreichbar, holt es bis zu 24 Stunden nach.

- Die EEG verwendet die Werte nur als Summe aller Anlagen und bewahrt sie 13 Monate auf.
- Schaltest du die Freigabe ab oder entfernst du die Integration, löscht die EEG alle übermittelten Werte.
- Teilt schon eine andere Home-Assistant-Instanz deines Mitgliedskontos die Live-Erzeugung, sendet diese Instanz nichts und zeigt das im Sensor **Live-Erzeugung: Ergebnis**.
- Werte, die die EEG nicht annimmt (zum Beispiel unplausibel hohe), sendet Home Assistant nicht erneut; der Sensor zählt sie.

## Live-Netzbezug teilen

Mit dieser Freigabe hilft dein Home Assistant der EEG, ihren aktuellen Verbrauch und Überschuss besser zu schätzen und vorherzusagen. Die Zählerwerte des Netzbetreibers treffen erst nach Tagen ein; deine Werte vergleicht die EEG später mit diesen Zählerwerten. Ziel ist **EEG-Prognose**. Die Freigabe ist unabhängig von der Live-Erzeugung; du kannst beide einzeln einschalten.

Voraussetzung: Im Energie-Dashboard von Home Assistant (**Settings → Dashboards → Energy**) ist dein Netzanschluss mit einem Zähler für den Netzbezug eingetragen, als fortlaufender Energiezähler (Wh, kWh oder MWh), und wenn du einspeist, auch mit einem für die Netzeinspeisung. Andere Sensoren verwendet die Freigabe nicht, auch keine Leistungssensoren. Fehlt dieser Zähler, lässt sich die Freigabe nicht einschalten, und der Dialog sagt dir, was fehlt.

1. Schalte im Dialog **Live-Netzbezug teilen · EEG-Prognose** ein.
2. **Live-Netzbezug teilen:** Der Dialog zeigt die Zähler aus deinem Energie-Dashboard. Setze den Haken bei der Einwilligung.
3. **Das wird übertragen:** prüfen und mit **Submit** speichern.

Übertragen wird je abgeschlossener Viertelstunde die bezogene und, wenn Home Assistant sie misst, die eingespeiste Energie, umgerechnet in kW (Energie in kWh mal 4), getrennt wie die Register deines Stromzählers und nicht miteinander verrechnet. Hast du für eine Richtung mehrere Zähler eingetragen, zum Beispiel für Hoch- und Niedertarif, zählen sie zusammen. Dazu kommt der Zeitpunkt deiner Einwilligung. Sonst nichts: keine Werte von vor deiner Einwilligung, keine Namen oder Kennungen der Zähler. Home Assistant sendet alle 15 Minuten; ist die EEG nicht erreichbar, holt es bis zu 24 Stunden nach.

- Hast du bei der EEG mehrere Bezugszähler, misst Home Assistant aber nur einen, kannst du die Freigabe trotzdem einschalten; deine Werte gehen dann aber nicht in die Schätzung ein.
- In der Mitgliederverwaltung sieht niemand deine einzelnen Werte, dort steht nur, ob die Freigabe eingeschaltet ist. Wie lange die EEG die Werte aufbewahrt, steht in der [Datenschutzerklärung der EEG](https://eeg-gruenlicht.at/datenschutz).
- Schaltest du die Freigabe ab oder entfernst du die Integration, löscht die EEG alle übermittelten Werte.
- Teilt schon eine andere Home-Assistant-Instanz deines Mitgliedskontos den Netzbezug, sendet diese Instanz nichts und zeigt das im Sensor **Live-Netzbezug: Ergebnis**.
- Werte, die die EEG nicht annimmt, sendet Home Assistant nicht erneut; der Sensor zählt sie.

## Erkannte Geräte

Home Assistant sucht in seiner Geräteliste nach Wechselrichtern, Batteriespeichern, Wärmepumpen, Klimaanlagen, Wallboxen, E-Autos und Zählern, zum Beispiel aus den Integrationen von Fronius, SMA, Hoymiles (über OpenDTU, AhoyDTU oder Hoymiles WiFi), Daikin Onecta, ebusd und vielen Wallbox- und Fahrzeug-Integrationen.

- **Ein Gerät über mehrere Integrationen:** Ist ein Gerät doppelt eingebunden, zum Beispiel über Fronius und Fronius Modbus, steht es nur einmal in der Liste. Zusammengeführt wird bei gleicher Seriennummer und, wenn keine Seriennummer bekannt ist, bei gleichem Typ, Hersteller und Modell aus verschiedenen Integrationen. Kennwerte wie die Batteriekapazität zählen dabei nur einmal. Die Seriennummer verwendet Home Assistant nur für diesen Abgleich, übertragen wird sie nie.
- **Daikin Onecta:** Altherma-Geräte gelten als Wärmepumpe, Split-Geräte als Klimaanlage. Klimaanlagen gehen ins Haushaltsprofil, zählen in „Meine Angaben“ aber nicht als Wärmepumpe.
- **Nicht oder falsch erkannt:** Öffne im Schritt **Geräte** den Abschnitt **Geräte von Hand zuordnen** und wähle je Typ das passende Gerät aus deinem Home Assistant. Ein so zugeordnetes Gerät wird mit diesem Typ gemeldet, solange die Zuordnung besteht.

## Ergebnis der Meldungen

Nach jeder neuen Meldung zeigt Home Assistant unter **Notifications** das Ergebnis: angenommen, teilweise angenommen (mit den abgelehnten Angaben) oder abgelehnt mit Grund, zum Beispiel „Für Stellvertreter-Konten nimmt die EEG keine Meldungen an.“ Auch das Löschen des Haushaltsprofils und das Ende einer Freigabe erscheinen dort. Der regelmäßige Abgleich ohne Änderung erzeugt keine neue Meldung.

Dauerhaft steht das Ergebnis in den Diagnose-Sensoren **Haushaltsprofil: Ergebnis**, **Meine Angaben: Ergebnis**, **Live-Erzeugung: Ergebnis** und **Live-Netzbezug: Ergebnis**. Nach deiner Einwilligung zeigen Live-Erzeugung und Live-Netzbezug **Wartet auf die erste Viertelstunde**, bis Home Assistant die erste abgeschlossene Viertelstunde gesendet hat. War die EEG nicht erreichbar, zeigen die Sensoren **Fehlgeschlagen** bzw. **Wird nachgereicht**; Home Assistant versucht es nach etwa einer Stunde erneut, Live-Erzeugung und Live-Netzbezug beim nächsten Senden.

## Diagnose-Datei

Wird ein Gerät nicht oder falsch erkannt, hilft die Diagnose-Datei. Du lädst sie unter **Settings → Devices & services → EEG GrünLicht**, Menü **⋮**, mit **Download diagnostics** herunter. Sie enthält die Version der Integration und von Home Assistant, welche Freigaben eingeschaltet sind, die Einheiten des Sensors für die Live-Erzeugung und der Zähler für den Live-Netzbezug, je Gerät Integration, Hersteller, Modell und erkannten Typ, welche Einträge zusammengeführt wurden und warum, energiebezogene Geräte, die nicht erkannt wurden, mit Grund, und das Ergebnis der letzten Meldungen. Sie enthält keine Gerätenamen, Seriennummern, Messwerte, Mitgliedsnummern, Zählpunkte und keine Zugangsdaten. Die Datei bleibt bei dir, bis du sie selbst weitergibst.

## Freigaben ändern und Verbindung trennen

Im Dialog schaltest du jede Freigabe unabhängig von den anderen ein oder aus.

- **Haushaltsprofil abschalten:** Home Assistant löscht dein Haushaltsprofil bei der EEG. Erreicht es die EEG gerade nicht, versucht es das nach etwa einer Stunde und danach einmal täglich erneut.
- **Geräte in „Meine Angaben“ abschalten:** Die Freigabe endet. Die zuletzt gemeldeten Angaben bleiben in „Meine Angaben“ stehen, Home Assistant aktualisiert sie aber nicht mehr. Ändern oder löschen kannst du sie dort selbst.
- **Live-Erzeugung abschalten:** Die EEG löscht alle übermittelten Werte.
- **Live-Netzbezug abschalten:** Die EEG löscht alle übermittelten Werte.
- **Viertelstunden- und Tageswerte oder Überschuss-Vorschau abschalten:** Home Assistant holt nichts mehr. Bereits übernommene Viertelstundenwerte und der Verlauf der ganzen EEG bleiben in der Statistik deines Home Assistant. Schaltest du die Werte wieder ein, setzt Home Assistant den Verlauf fort und füllt die Lücke auf.
- **Integration entfernen:** Home Assistant löscht zuerst ein gemeldetes Haushaltsprofil bei der EEG, beendet die Freigaben für „Meine Angaben“ (die Angaben bleiben dort stehen) und für Live-Erzeugung und Live-Netzbezug und meldet zuletzt die Verbindung ab. Die übernommenen Viertelstundenwerte und der Verlauf der ganzen EEG bleiben in der Statistik deines Home Assistant; wie du sie löschst, steht unter „Statistiken in Home Assistant löschen“. Richtest du die Integration in derselben EEG wieder ein, schreibt Home Assistant den Verlauf der EEG in derselben Statistik weiter und holt dafür einmal die letzten 12 Monate erneut ab.
- **Verbindung im Mitgliederportal trennen:** Im Mitgliederportal siehst du die Verbindung „Home Assistant“ in deiner Geräteliste und kannst sie dort jederzeit trennen. Dabei löscht die EEG sofort ein gemeldetes Haushaltsprofil. Home Assistant fragt danach nach einem neuen Kurzcode.
- **Verbindung abgelaufen:** Eine Verbindung läuft ab, wenn sich Home Assistant 30 Tage lang nicht bei der EEG gemeldet hat, spätestens aber nach 180 Tagen. Dann fragt Home Assistant nach einem neuen Kurzcode. Die Freigabe für „Meine Angaben“ endet dadurch derzeit nicht.
- **Neuer Kurzcode:** Deine Einstellungen im Dialog bleiben erhalten. Mit der neuen Verbindung meldet Home Assistant wieder, was eingeschaltet ist. Willst du eine Freigabe beenden, während Home Assistant nach einem neuen Kurzcode fragt, gib zuerst den neuen Kurzcode ein und schalte die Freigabe dann ab.

Erreicht Home Assistant die EEG beim Entfernen der Integration nicht, zum Beispiel ohne Internetverbindung, bleiben ein gemeldetes Haushaltsprofil und die Freigaben vorerst bei der EEG bestehen. Die EEG löscht das Haushaltsprofil und die Werte der Live-Erzeugung automatisch, wenn 30 Tage lang keine Verbindung bestand, nach der Höchstdauer der Verbindung von 180 Tagen und wenn du keinen aktiven Zählpunkt mehr hast. Sofort gelöscht wird beides, wenn du die Verbindung im Mitgliederportal trennst; das Haushaltsprofil auch, wenn du an office@eeg-gruenlicht.at schreibst.

## Statistiken in Home Assistant löschen

Die Integration löscht keine Statistiken, auch nicht, wenn du sie entfernst. Willst du die übernommenen Viertelstundenwerte oder den Verlauf der ganzen EEG loswerden, löschst du sie in Home Assistant selbst (geprüft mit Home Assistant 2026.12):

1. Entferne zuerst die Integration. Solange sie eingerichtet ist, schreibt Home Assistant bei der nächsten Abfrage wieder Werte in die Statistiken.
2. Öffne **Settings → Tools → Statistics** und suche nach „EEG GrünLicht“.
3. Klicke in der Zeile einer Statistik rechts auf das Symbol mit Papierkorb und Uhr. Es öffnet sich **Delete statistics in a time range**.
4. Wähle einen Zeitraum, der den ganzen Verlauf abdeckt, und klicke auf **Delete**. Gelöschte Werte lassen sich nicht wiederherstellen.
5. Wiederhole das für jede Statistik, die du löschen willst: sechs für deine Viertelstundenwerte und sechs für den Verlauf der ganzen EEG („EEG gesamt: …“).

Der Name einer Statistik bleibt danach ohne Werte in der Liste stehen. Richtest du die Integration später wieder ein, füllt Home Assistant den Verlauf der ganzen EEG wieder für die letzten 12 Monate auf.

## Wechsel der EEG oder neuer Mitgliedsdatensatz

Wechselst du in eine andere EEG, bekommst du dort einen neuen Mitgliedsdatensatz. Die bisherige Verbindung hängt am alten Datensatz und wird in der Regel getrennt. Gibst du dann einen neuen Kurzcode ein, meldet Home Assistant „Der Kurzcode gehört zu einem anderen Mitgliedsdatensatz“.

So richtest du die Integration neu ein:

1. Entferne die Integration unter **Settings → Devices & services → EEG GrünLicht**, Menü **⋮**, **Delete**.
2. Richte sie wie unter „Einrichtung“ beschrieben mit einem neuen Kurzcode neu ein.
3. Schalte deine Freigaben im Dialog neu ein.

Was dabei mit deinen Statistiken geschieht:

- Die Namen der Statistiken enthalten die Kennung deines Mitgliedsdatensatzes. Die bisherigen Statistiken bleiben unverändert in Home Assistant erhalten, bekommen aber keine neuen Werte mehr.
- Nach der Neueinrichtung legt Home Assistant neue Statistiken unter der neuen Kennung an und holt die Werte nach, soweit die EEG sie für den neuen Datensatz hat.
- In eigenen Dashboards und Karten tauschst du die alte Kennung gegen die neue aus. Die neuen Namen stehen beim Sensor **Viertelstundenwerte bis** unter `statistic_ids`.
- Der Verlauf der ganzen EEG hängt an der Kennung der EEG, nicht an deinem Mitgliedsdatensatz. Bleibst du in derselben EEG, geht er in denselben Statistiken weiter. Wechselst du in eine andere EEG, beginnt Home Assistant neue Statistiken für die neue EEG und holt deren letzte 12 Monate nach; die Statistiken der bisherigen EEG bleiben unverändert stehen.
- Brauchst du die alten Statistiken nicht mehr, löschst du sie in Home Assistant selbst, wie unter „Statistiken in Home Assistant löschen“ beschrieben; die Integration löscht sie nicht.

## Datenschutz

- Home Assistant holt nur die Daten deines eigenen Mitgliedskontos (alle 30 Minuten die Mitgliedsdaten, alle 12 Stunden die Viertelstunden- und Tageswerte der letzten 30 Tage) sowie Summen der ganzen EEG (Tageswerte und Überschuss-Vorschau), ohne Bezug zu einzelnen Mitgliedern. Die Tageswerte der ganzen EEG holt Home Assistant beim ersten Mal, und erneut nach einer neuen Kopplung oder einem Wechsel der EEG, für bis zu 12 Monate zurück und speichert sie als Verlauf. Diese Daten bleiben in deinem Home Assistant, die Integration gibt sie nicht weiter.
- An die EEG geht, was für die Verbindung nötig ist: der öffentliche Teil eines eigenen Geräteschlüssels, die Gerätebezeichnung „Home Assistant (EEG GrünLicht \<Version\>)“ mit der Version zum Zeitpunkt der Kopplung und der Zeitpunkt der letzten Abfrage. Bei jedem Start und einmal täglich meldet die Integration außerdem ihre aktuelle Version, welche Freigaben eingeschaltet sind und dass sie keine Geräte steuert.
- Die Verwaltung der EEG, also der Vorstand und von ihm mit der Verwaltung beauftragte Personen, sieht in der Mitgliederliste je Verbindung: Gerätebezeichnung, Version, seit wann die Verbindung besteht, den letzten Kontakt, ob sie aktiv ist, welche Freigaben eingeschaltet sind und, wenn du das Haushaltsprofil meldest, das Datum der letzten Meldung. Den Inhalt des Haushaltsprofils zeigt die Mitgliederliste nicht.
- Das Haushaltsprofil geht nur nach deiner Freigabe an die EEG. Lieferant und Tarif daraus sehen Administratoren der EEG-Verwaltung in einer Auswertung der Tarife. Schaltest du die Freigabe ab, wird das Profil gelöscht.
- Die Geräte in „Meine Angaben“ gehen nur nach der eigenen Freigabe an die EEG. Endet diese Freigabe, bleiben die Angaben in „Meine Angaben“ stehen und werden nur nicht mehr aktualisiert.
- Die Live-Erzeugung geht nur nach deiner ausdrücklichen Einwilligung an die EEG: der Mittelwert der PV-Leistung je Viertelstunde und die kWp, kein Verbrauch. Die EEG verwendet die Werte nur als Summe, bewahrt sie 13 Monate auf und löscht sie, wenn du die Freigabe beendest.
- Der Live-Netzbezug geht nur nach deiner eigenen, ausdrücklichen Einwilligung an die EEG: je Viertelstunde Netzbezug und, wenn Home Assistant sie misst, Netzeinspeisung am Netzanschluss in kW, dazu der Zeitpunkt der Einwilligung. Welche Zähler das sind und ihre 5-Minuten-Werte bleiben in deinem Home Assistant. In der Mitgliederverwaltung steht nur, ob die Freigabe eingeschaltet ist. Schaltest du die Freigabe ab, löscht die EEG die Werte.
- Seriennummern deiner Geräte verwendet Home Assistant nur, um doppelt eingebundene Geräte zu erkennen. Übertragen werden sie nie.
- Die Diagnose-Datei lädst nur du selbst herunter; die Integration sendet sie nicht.
- Wofür die EEG die Daten verwendet und wie lange sie sie aufbewahrt, steht in der [Datenschutzerklärung der EEG](https://eeg-gruenlicht.at/datenschutz).
- Die Verbindung ist an einen Geräteschlüssel gebunden. Sein privater Teil liegt nur in deinem Home Assistant (und in dessen Backups) und wird nie übertragen. Ein abgefangener Zugangstoken allein nützt einem Angreifer daher nichts.

## Entwicklung

```
pip install pytest-homeassistant-custom-component
pytest
```

Die Tests laufen bei jedem Push und Pull Request auch auf GitHub, zweimal: in der Zeitzone der Testumgebung und in einer Zeitzone, in der schon der nächste Tag ist. Lokal geht das zweite mit `EEG_TEST_TIME_ZONE=Pacific/Kiritimati pytest`.

## Lizenz

[Apache License 2.0](LICENSE)
