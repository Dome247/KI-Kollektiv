# KI-Kollektiv

Desktop-App, die Claude, ChatGPT und DeepSeek gemeinsam an einer Frage arbeiten lässt.

![Python](https://img.shields.io/badge/Python-3.13-blue) Prototyp für Windows, entwickelt mit Claude Code.

## Starten
Benötigt wird [Python](https://www.python.org/downloads/) (getestet mit 3.13). Projekt herunterladen, entpacken, dann
`KI-Kollektiv starten.bat` doppelklicken. Ohne Schlüssel läuft die Demo (der Zusatz `--demo` erzwingt sie).
Für echte Antworten in den Einstellungen API-Schlüssel eintragen:
- Claude: https://platform.claude.com
- ChatGPT: https://platform.openai.com
- DeepSeek: https://platform.deepseek.com

Die API wird getrennt nach Verbrauch bezahlt. ChatGPT Plus und Claude Pro enthalten kein API-Guthaben. Teurere Abos
(ChatGPT Pro und Business, Claude Max und Team) enthalten monatliches API-Guthaben, das man erst freischalten muss.

## Ablauf
1. **Meldung:** Ein kleines, billiges Modell jedes Anbieters schätzt ein, ob sein großes Modell etwas beiträgt.
2. **Auswahl:** Die Selbsteinschätzung wird mit deinen Bewertungen verrechnet. Dasselbe Thema zählt dreifach, derselbe
   Bereich einfach, alles andere kaum. Hohe Kosten ziehen bis zu 10 Punkte ab. Wenig
   erprobte KIs bekommen einen kleinen Neugier-Bonus.
3. **Arbeit:** *Empfehlung*: zeigt nur, welche KI sich lohnt, samt Preis und Grundlage. Dafür arbeiten nur die kleinen
   Modelle. *Sparsam*: nur einer antwortet. *Team*: die anderen ergänzen nur Fehlendes. *Alle*: unabhängige Antworten.
   Beiträge, die du als hilfreich bewertest, sind in den nächsten Fragen des Gesprächs als Grundlage gekennzeichnet.
   Fotos, PDFs, Word- und Textdateien lassen sich anhängen. Aus Dokumenten wird auf deinem Rechner reiner Text gelesen.
   Bilder erzeugen und Internetsuche sind vorbereitet, für Zugänge über API-Schlüssel aber noch nicht angebunden.
4. **Lernen:** Jede Bewertung verändert den Kompetenzgraphen. Alte Bewertungen verblassen (Halbwertszeit 90 Tage), nach
   einem Modellwechsel zählt frühere Erfahrung nur noch zu 30 %. Wer oft nichts zu ergänzen hat, wird seltener gefragt.
   Die Modelle selbst werden dabei nicht verändert.

## Gemeinsame Erfahrung
Wer möchte, teilt seine Bewertungen als Datei mit reinen Zahlen. Sie dienen anderen als Startwissen, eigene Bewertungen
zählen immer mehr. Eine einzelne Person hat nur begrenztes Gewicht und lässt sich mit allen Bewertungen ausschließen.
Wie das geht, steht in [gemeinschaft](gemeinschaft/README.md). Hochgeladen wird nie etwas automatisch.

## Datenschutz
Jede Frage geht an alle Anbieter, deren Schlüssel eingetragen ist, zusammen mit einer Liste bisheriger Themen und
Bewertungsquoten. Schlüssel liegen in der Windows-Anmeldeinformationsverwaltung, alles Übrige lokal im Ordner `daten`.

Der Anfang angehängter Dokumente geht schon bei der Meldung an alle verbundenen KIs, der ganze Inhalt an die KIs, die
antworten. Das gilt auch für spätere Fragen im selben Gespräch. Fotos werden vorher verkleinert und verlieren dabei
Angaben wie den Aufnahmeort.

## Dateien
- `modelle.json`: Modelle und Preise. Preise ändern sich, bitte gelegentlich prüfen.
- `kollektiv/kompetenz.py`: Lernregeln. Die Stellschrauben stehen ganz oben.
- `kollektiv/gemeinschaft.py`: Erfahrung anderer prüfen, zusammenfassen, Personen ausschließen
- `kollektiv/koordinator.py`: Ablauf einer Runde
- `kollektiv/anbieter.py`: Verbindung zu den Anbietern
- `daten/erfahrung.db`: Fragen, Antworten, Bewertungen und Messwerte (Tabelle `messungen`: Tokens, Zeit und Kosten
  jedes Aufrufs, auch der Meldungen), nur auf diesem Rechner

Tests: `.venv\Scripts\python -m pytest`

## Lizenz
[MIT-Lizenz](LICENSE), © 2026 Dome247. Du darfst das Programm frei nutzen, verändern und weitergeben, auch kommerziell.
Bedingung: Der Urheberhinweis und der Lizenztext bleiben in Kopien und wesentlichen Teilen erhalten.

Über eine sichtbare Quellenangabe freue ich mich: „KI-Kollektiv von Dome247, https://github.com/Dome247/KI-Kollektiv“
