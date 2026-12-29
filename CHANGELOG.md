# Versionshinweise

Die Anleitung steht im [README](README.md).

## 0.6.0

### Neu in 0.6.0

- **Verlauf der ganzen EEG:** Home Assistant speichert die Tageswerte der ganzen EEG als Langzeitstatistik, ein Wert je Tag: sechs Statistiken in kWh für Verbrauch, Bezug aus der EEG, Bezug aus dem Netz, Erzeugung, Einspeisung in die EEG und Einspeisung ins Netz. Es sind Summen der Gemeinschaft, ohne Werte einzelner Mitglieder.
- **Nachholen:** Beim ersten Start holt Home Assistant die letzten 12 Monate nach, soweit die EEG sie hat. Das dauert etwa drei Minuten. Nach einer neuen Kopplung oder einem Wechsel der EEG holt es sie erneut; bei einem Wechsel der EEG beginnt eine neue Reihe von Statistiken.
- **Anzeigen:** Die Anleitung enthält eine Vorlage für die Karte „Statistics graph“. Den Namen jeder Statistik zeigt der passende Sensor „EEG gesamt: …“ im Attribut `statistic_id`.
- **Löschen:** Wie Sie die Statistiken in Home Assistant selbst löschen, steht in der Anleitung unter „Statistiken in Home Assistant löschen“.
- Die Diagnose-Datei zeigt den Stand des Verlaufs.

### Nach dem Update

- **Aktualisieren:** Settings → Marketplace → EEG GrünLicht → ⋮ → Refresh information, Update installieren, Home Assistant neu starten (mit HACS: Update in HACS, dann neu starten).
- **Keine neue Einwilligung nötig:** Der Verlauf gehört zur Freigabe „Viertelstunden- und Tageswerte“ und ist nur Empfang. Die Werte bleiben in Ihrem Home Assistant.
- Die Werte gehören nicht ins Energie-Dashboard: Es sind Summen der ganzen EEG, nicht Ihr Haushalt.

Anleitung: [README](README.md). Datenschutz: https://eeg-gruenlicht.at/datenschutz

## 0.5.0

### Neu in 0.5.0

- **Tageswerte:** Sensoren für den letzten vollständigen Tag, für Sie und für die ganze EEG: Verbrauch, Bezug aus der EEG, Bezug aus dem Netz, Erzeugung, Einspeisung in die EEG, Einspeisung ins Netz und Anteil aus der EEG.
- **Überschuss-Vorschau der EEG** (nur Empfang, standardmäßig aus): „EEG-Überschuss“, „EEG-Überschuss jetzt“ und „Nächstes Überschuss-Fenster“. Solange die EEG die Vorschau nicht freigeschaltet hat, zeigen die Sensoren „Nicht verfügbar“; sie erscheinen von selbst, sobald sie freigeschaltet ist. Die Anleitung enthält ein Beispiel für eine Automation, die ein E-Auto bei EEG-Überschuss lädt.
- **Live-Erzeugung teilen** (eigene Freigabe, standardmäßig aus): je Viertelstunde die mittlere Leistung Ihrer PV-Anlage, damit die EEG ihre Erzeugung besser schätzen kann.
- **Live-Netzbezug teilen** (eigene Freigabe, standardmäßig aus): je Viertelstunde Netzbezug und Netzeinspeisung aus den Netz-Zählern Ihres Energie-Dashboards, damit die EEG Verbrauch und Überschuss besser schätzen kann.
- **Dialog in Schritten:** Vor dem Speichern zeigt „Das wird übertragen“, was an die EEG geht. Ergebnisse sehen Sie als Benachrichtigung und in Diagnose-Sensoren; die Diagnose-Datei hilft, wenn ein Gerät nicht erkannt wird.
- **Haushaltsprofil:** Zweck erweitert auf „individuellere Angebote der EEG und die Gestaltung der EEG-Tarife“. Stromlieferant und Einspeisung wählen Sie aus der Liste der EEG oder tragen sie selbst ein; die Tarifarten heißen wie in der App. Klimaanlagen werden erkannt, Geräte lassen sich von Hand zuordnen.
- **Neuer Mitgliedsdatensatz:** Bekommen Sie bei der EEG einen neuen Mitgliedsdatensatz, sagt Ihnen Home Assistant, dass Sie die Integration neu einrichten müssen.
- Verweise auf die Datenschutzerklärung der EEG in den Dialogen.

### Nach dem Update

- **Aktualisieren:** Settings → Marketplace → EEG GrünLicht → ⋮ → Refresh information, Update installieren, Home Assistant neu starten (mit HACS: Update in HACS, dann neu starten).
- **Alle neuen Freigaben sind aus.** Ohne Ihre Einwilligung sendet Home Assistant nichts Neues; bestehende Freigaben bleiben, wie sie sind.
- **Haushaltsprofil:** Haben Sie schon eines gemeldet, gilt weiter der bisherige Zweck. Sind Sie mit dem erweiterten Zweck einverstanden, öffnen Sie **Configure**, gehen Sie die Schritte durch und speichern Sie mit **Submit**.
- **Live-Netzbezug:** Dafür muss im Energie-Dashboard Ihr Netzanschluss mit einem Zähler für den Netzbezug eingetragen sein.

## 0.4.0

- **Geräte in „Meine Angaben“ eintragen** (eigene Freigabe, standardmäßig aus): Home Assistant trägt PV-Anlage, Batteriespeicher, Wärmepumpe und E-Auto samt Leistung in Ihr Profil „Meine Angaben“ im Mitgliederportal und in der App ein. Die Freigabe ist unabhängig vom Haushaltsprofil.
- Die Verwaltung der EEG sieht die Version der Integration und welche Freigaben eingeschaltet sind.
