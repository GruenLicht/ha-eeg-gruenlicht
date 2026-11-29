# EEG GrünLicht für Home Assistant

Mit dieser Integration verbindest du dein Home Assistant mit deinem Mitgliedskonto bei der Erneuerbare-Energie-Gemeinschaft **EEG Grünes Licht**. Home Assistant zeigt dann deine Mitgliedsdaten an und übernimmt die Viertelstundenwerte der EEG in seine Statistik, zum Beispiel für ein eigenes Dashboard.

Die Teilnahme ist freiwillig. Die Verbindung geht immer von deinem Home Assistant aus nach außen, eine Portfreigabe am Router ist nicht nötig.

## Was die Integration kann

| Stufe | Inhalt | Status |
| --- | --- | --- |
| 1 | Kopplung mit dem Mitgliedskonto; Energiegemeinschaft, Mitgliedsnummer, Rolle, Zählpunkte und Verbindungsstatus als Sensoren | verfügbar |
| 2 | Viertelstundenwerte der EEG als Langzeitstatistik: Verbrauch, Bezug aus der EEG, Bezug aus dem Netz, Erzeugung, Einspeisung in die EEG, Einspeisung ins Netz | verfügbar, abschaltbar |
| 3 | Haushaltsprofil nach Freigabe an die EEG-Verwaltung melden: erkannte Geräte (Wechselrichter, Batterie, Wärmepumpe, Wallbox, E-Auto, Zähler), ergänzende Angaben und Lieferverträge | verfügbar, standardmäßig aus |
| 3+ | Geräte in „Meine Angaben“ eintragen: PV-Anlage, Batteriespeicher, Wärmepumpe und E-Auto mit Leistung bzw. Kapazität; eigene Freigabe, unabhängig vom Haushaltsprofil | verfügbar ab 0.4.0, standardmäßig aus |
| 4 | Fahrplan der EEG für die Gerätesteuerung | geplant |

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

## Haushaltsprofil an die EEG melden (Stufe 3)

Die EEG möchte ihren Mitgliedern individuellere Angebote machen. Dafür kannst du ihr freiwillig melden, welche Energiegeräte und welche Lieferverträge du hast.

Das Haushaltsprofil geht an die EEG-Verwaltung. In „Meine Angaben“ erscheint es nicht; dafür gibt es die eigene Freigabe im nächsten Abschnitt.

1. Öffne **Settings → Devices & services → EEG GrünLicht → Configure** und schalte **Haushaltsprofil melden · für die EEG-Verwaltung** ein.
2. **Geräte:** Home Assistant zeigt die erkannten Geräte (siehe „Erkannte Geräte“). Wähle aus, welche du meldest, und ergänze, was Home Assistant nicht weiß, zum Beispiel die Leistung der PV-Anlage.
3. **Strombezug:** Lieferant, Produkt und Art des Tarifs.
4. **Einspeisung:** Wer deinen Überschussstrom abnimmt, falls du eine Erzeugungsanlage hast.
5. **Anmerkungen:** Weitere Geräte oder Anmerkungen, freiwillig.
6. **Das wird übertragen:** Home Assistant zeigt je Ziel, was nach dem Speichern übertragen wird. Klicke **Submit**.

Übertragen werden je Gerät Gerätetyp, Hersteller, Modell, der Name der Home-Assistant-Integration, über die es eingebunden ist (zum Beispiel „fronius“), und Kennwerte wie die Batteriekapazität. Dazu kommen deine Angaben im Dialog, also die Lieferverträge und das Feld „Weitere Geräte oder Anmerkungen“, sowie der Zeitpunkt deiner Freigabe, die Version der Integration und der Zweck der Meldung. Messwerte, die Gerätenamen aus deinem Home Assistant und Seriennummern werden nie übertragen. Das Profil wird einmal täglich aktualisiert. Sehen dürfen es der Vorstand der EEG und Berechtigte, also vom Vorstand beauftragte Entwickler, soweit sie ein konkretes Angebot umsetzen.

## Geräte in „Meine Angaben“ eintragen

„Meine Angaben“ ist dein Profil im Mitgliederportal und in der App GrünLicht. Statt die Geräte dort von Hand einzutragen, kann Home Assistant das für dich übernehmen.

Das ist eine eigene Freigabe. Nur wenn sie eingeschaltet ist, erscheinen die Geräte in „Meine Angaben“, auch wenn du das Haushaltsprofil meldest.

1. Öffne **Settings → Devices & services → EEG GrünLicht → Configure** und schalte **Geräte in „Meine Angaben“ eintragen · Meine Angaben** ein. Das Haushaltsprofil kann dabei aus bleiben.
2. **Geräte:** Wähle die erkannten Geräte aus und ergänze, was Home Assistant nicht weiß: Leistung der PV-Anlage, Kapazität des Batteriespeichers, elektrische Leistung der Wärmepumpe, Ladeleistung der Wallbox oder „Ich habe ein E-Auto“. Lässt du ein Feld leer, meldet Home Assistant dafür keinen Wert.
3. **Das wird übertragen:** Home Assistant zeigt, was in „Meine Angaben“ eingetragen wird, und weist auf fehlende Zahlen hin, zum Beispiel „Wärmepumpe ohne Leistung: In ‚Meine Angaben‘ steht nur ‚ja‘.“ Klicke **Submit**. Ist das Haushaltsprofil aus, folgen keine Fragen zu Lieferverträgen.

Im Portal und in der App stehen die Werte danach mit der Herkunft **aus Home Assistant**. Übertragen werden nur diese acht Angaben: PV-Anlage ja und Leistung, Batteriespeicher ja und Kapazität, Wärmepumpe ja und Leistung, E-Auto ja und Ladeleistung der Wallbox. Hersteller, Modelle und Anmerkungen gehen nicht in „Meine Angaben“. Home Assistant meldet nur, was es weiß, nie ein „nein“. Eine Ladeleistung heißt immer auch „E-Auto: ja“.

- Was du in „Meine Angaben“ selbst eingetragen hast, bleibt. Meldet Home Assistant einen anderen Wert, erscheint er dort als Vorschlag, den du mit einem Klick übernehmen kannst.
- Die Angaben werden einmal täglich und nach jeder Änderung im Dialog abgeglichen. Gemeldet wird nur, was sich geändert hat. Wählst du ein Gerät ab, nimmt Home Assistant die Meldung zurück.
- Für Stellvertreter-Konten nimmt die EEG keine Meldungen an.

## Erkannte Geräte

Home Assistant sucht in seiner Geräteliste nach Wechselrichtern, Batteriespeichern, Wärmepumpen, Wallboxen, E-Autos und Zählern, zum Beispiel aus den Integrationen von Fronius, SMA, Hoymiles (über OpenDTU, AhoyDTU oder Hoymiles WiFi), Daikin Onecta, ebusd und vielen Wallbox- und Fahrzeug-Integrationen.

- **Ein Gerät über mehrere Integrationen:** Ist ein Gerät doppelt eingebunden, zum Beispiel über Fronius und Fronius Modbus, steht es nur einmal in der Liste. Zusammengeführt wird bei gleicher Seriennummer und, wenn keine Seriennummer bekannt ist, bei gleichem Typ, Hersteller und Modell aus verschiedenen Integrationen. Kennwerte wie die Batteriekapazität zählen dabei nur einmal. Die Seriennummer verwendet Home Assistant nur für diesen Abgleich, übertragen wird sie nie.
- **Daikin Onecta:** Altherma-Geräte gelten als Wärmepumpe, Split-Geräte als Klimaanlage. Klimaanlagen zeigt Home Assistant derzeit nur an; übertragen werden sie noch nicht, und sie zählen in „Meine Angaben“ nicht als Wärmepumpe.
- **Nicht oder falsch erkannt:** Öffne im Schritt **Geräte** den Abschnitt **Geräte von Hand zuordnen** und wähle je Typ das passende Gerät aus deinem Home Assistant. Ein so zugeordnetes Gerät wird mit diesem Typ gemeldet, solange die Zuordnung besteht.

## Ergebnis der Meldungen

Nach jeder neuen Meldung zeigt Home Assistant unter **Notifications** das Ergebnis: angenommen, teilweise angenommen (mit den abgelehnten Angaben) oder abgelehnt mit Grund, zum Beispiel „Für Stellvertreter-Konten nimmt die EEG keine Meldungen an.“ Auch das Löschen des Haushaltsprofils und das Ende der Freigabe für „Meine Angaben“ erscheinen dort. Der tägliche Abgleich ohne Änderung erzeugt keine neue Meldung.

Dauerhaft steht das Ergebnis in den Diagnose-Sensoren **Haushaltsprofil: Ergebnis** und **Meine Angaben: Ergebnis**. War die EEG nicht erreichbar, zeigen sie **Fehlgeschlagen**; Home Assistant versucht es dann beim nächsten Abgleich erneut.

## Freigaben ändern und Verbindung trennen

Unter **Settings → Devices & services → EEG GrünLicht → Configure** schaltest du drei Dinge unabhängig voneinander ein oder aus: den Import der Viertelstundenwerte, die Meldung des Haushaltsprofils und die Geräte in „Meine Angaben“. Nach dem Speichern lädt Home Assistant die Integration neu und gleicht die Freigaben gleich mit der EEG ab.

- **Haushaltsprofil abschalten:** Home Assistant löscht dein Haushaltsprofil bei der EEG. Erreicht es die EEG gerade nicht, versucht es das beim nächsten Start und danach einmal täglich erneut.
- **Geräte in „Meine Angaben“ abschalten:** Die Freigabe endet. Die zuletzt gemeldeten Angaben bleiben in „Meine Angaben“ stehen, Home Assistant aktualisiert sie aber nicht mehr. Ändern oder löschen kannst du sie dort selbst.
- **Viertelstundenwerte abschalten:** Home Assistant lädt keine neuen Werte mehr. Bereits übernommene Werte bleiben in der Statistik deines Home Assistant.
- **Integration entfernen:** Home Assistant löscht zuerst ein gemeldetes Haushaltsprofil bei der EEG, beendet dann die Freigabe für „Meine Angaben“ (die Angaben bleiben dort stehen) und meldet zuletzt die Verbindung ab. Die übernommenen Viertelstundenwerte bleiben in der Statistik deines Home Assistant.
- **Verbindung im Mitgliederportal trennen:** Im Mitgliederportal siehst du die Verbindung „Home Assistant“ in deiner Geräteliste und kannst sie dort jederzeit trennen. Dabei löscht die EEG ein gemeldetes Haushaltsprofil. Home Assistant fragt danach nach einem neuen Kurzcode.
- **Verbindung abgelaufen:** Läuft die Verbindung ab, zum Beispiel weil sich Home Assistant 30 Tage lang nicht bei der EEG gemeldet hat, fragt Home Assistant nach einem neuen Kurzcode. Die Freigabe für „Meine Angaben“ endet dadurch derzeit nicht.
- **Neuer Kurzcode:** Deine Einstellungen unter **Configure** bleiben erhalten. Mit der neuen Verbindung meldet Home Assistant wieder, was eingeschaltet ist. Willst du eine Freigabe beenden, während Home Assistant nach einem neuen Kurzcode fragt, gib zuerst den neuen Kurzcode ein und schalte die Freigabe dann ab.

Erreicht Home Assistant die EEG beim Entfernen der Integration nicht, zum Beispiel ohne Internetverbindung, bleiben ein gemeldetes Haushaltsprofil und die Freigabe für „Meine Angaben“ vorerst bei der EEG bestehen. Die EEG löscht das Haushaltsprofil automatisch, wenn sich Home Assistant 30 Tage lang nicht mehr gemeldet hat. Sofort gelöscht wird es, wenn du die Verbindung im Mitgliederportal trennst oder an office@eeg-gruenlicht.at schreibst.

## Datenschutz

- Home Assistant holt nur die Daten deines eigenen Mitgliedskontos: alle 30 Minuten die Mitgliedsdaten, alle 12 Stunden die Viertelstundenwerte der letzten 30 Tage. Sie bleiben in deinem Home Assistant, die Integration gibt sie nicht weiter.
- An die EEG geht in Stufe 1 und 2, was für die Verbindung nötig ist: der öffentliche Teil eines eigenen Geräteschlüssels, die Gerätebezeichnung „Home Assistant (EEG GrünLicht \<Version\>)“ mit der Version zum Zeitpunkt der Kopplung und der Zeitpunkt der letzten Abfrage. Bei jedem Start und einmal täglich meldet die Integration außerdem ihre aktuelle Version, welche Freigaben eingeschaltet sind und dass sie keine Geräte steuert.
- Die Verwaltung der EEG, also der Vorstand und von ihm mit der Verwaltung beauftragte Personen, sieht in der Mitgliederliste je Mitglied: ob eine Verbindung besteht und ob sie aktiv ist (letzter Kontakt vor weniger als 2 Stunden), die Version der Integration, welche Freigaben eingeschaltet sind, seit wann die Verbindung besteht, den letzten Kontakt und, wenn du das Haushaltsprofil meldest, das Datum der letzten Meldung. Den Inhalt des Haushaltsprofils zeigt die Mitgliederliste nicht.
- Das Haushaltsprofil geht nur nach deiner Freigabe an die EEG. Schaltest du die Freigabe ab, wird es gelöscht.
- Die Geräte in „Meine Angaben“ gehen nur nach der eigenen Freigabe an die EEG. Endet diese Freigabe, bleiben die Angaben in „Meine Angaben“ stehen und werden nur nicht mehr aktualisiert.
- Seriennummern deiner Geräte verwendet Home Assistant nur, um doppelt eingebundene Geräte zu erkennen. Übertragen werden sie nie.
- Die Verbindung ist an einen Geräteschlüssel gebunden. Sein privater Teil liegt nur in deinem Home Assistant (und in dessen Backups) und wird nie übertragen. Ein abgefangener Zugangstoken allein nützt einem Angreifer daher nichts.

## Entwicklung

```
pip install pytest-homeassistant-custom-component
pytest
```

## Lizenz

[Apache License 2.0](LICENSE)
