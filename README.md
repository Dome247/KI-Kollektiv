# KI-Kollektiv

Desktop-App, die Claude, ChatGPT und DeepSeek gemeinsam an einer Frage arbeiten lässt.

![Python](https://img.shields.io/badge/Python-3.13-blue) Prototyp für Windows, entwickelt mit Claude Code.

## Starten
Benötigt wird [Python](https://www.python.org/downloads/) (getestet mit 3.13). Projekt herunterladen, entpacken, dann
`KI-Kollektiv starten.bat` doppelklicken. Ohne Schlüssel läuft die Demo (der Zusatz `--demo` erzwingt sie).
Für echte Antworten in den Einstellungen API-Schlüssel eintragen. Der Knopf „Anmelden und Schlüssel holen“ öffnet die passende Seite:
- Claude: https://platform.claude.com
- ChatGPT: https://platform.openai.com
- DeepSeek: https://platform.deepseek.com

Die API wird getrennt nach Verbrauch bezahlt. ChatGPT Plus und Claude Pro enthalten kein API-Guthaben. Teurere Abos
(ChatGPT Pro und Business, Claude Max und Team) enthalten monatliches API-Guthaben, das man erst freischalten muss.

## Ablauf
1. **Meldung:** Ein kleines, billiges Modell jedes Anbieters schätzt ein, ob sein großes Modell etwas beiträgt.
2. **Auswahl:** Die Selbsteinschätzung wird mit deinen Bewertungen verrechnet. Dasselbe Thema zählt dreifach, derselbe
   Bereich einfach, alles andere kaum. Den Zuschlag bekommt, wer mit den geringsten Gesamtkosten bis zum Ziel auskommt. Wenig
   erprobte KIs bekommen einen kleinen Neugier-Bonus.
3. **Arbeit:** *Automatisch* ist die Voreinstellung: Statt aller drei ordnet nur eine kleine KI die Anfrage ein. Die App teilt sie dann
   selbst zu und holt weitere KIs nur dazu, wenn das die Kosten bis zum Ziel senkt. Ausdrückliche Wünsche („Frag Claude“) gehen vor.
   In einer Lernphase probiert die App je Bereich wenig erprobte KIs aus. Die Mehrkosten stehen getrennt als Entwicklungskosten unter „Verbrauch“,
   dort steht auch der Realwert des Hubs: was dieselben Ziele mit nur einer KI gekostet hätten, und woran es lag, wenn er teurer war.
   Die übrigen Arbeitsweisen sind zum Selbstwählen. *Empfehlung*: zeigt nur, welche KI sich lohnt, samt Preis und Grundlage. Dafür arbeiten nur die kleinen
   Modelle. *Sparsam*: nur einer antwortet. *Team*: die anderen ergänzen nur Fehlendes. *Gemeinsam*: alle antworten, lesen
   sich gegenseitig, berichtigen Fehler, und eine KI schreibt das gemeinsame Ergebnis. *Alle*: unabhängige Antworten,
   die sich danach per Knopf ebenso zusammenführen lassen.
   Beiträge, die du als hilfreich bewertest, sind in den nächsten Fragen des Gesprächs als Grundlage gekennzeichnet.
   Fotos, PDFs, Word-, Excel- und Textdateien lassen sich anhängen. Aus Dokumenten wird auf deinem Rechner reiner Text gelesen.
   ChatGPT erzeugt und ändert Bilder, alle drei suchen bei aktuellen Fragen im Internet. Ein Bild kostet etwa 1 bis 2
   US-Cent, eine Suche bei Claude und ChatGPT 1 US-Cent plus Tokens, bei DeepSeek nur die Tokens. Der geschätzte Preis steht da, bevor es losgeht.
   Für Bilder verlangt OpenAI eventuell eine bestätigte Organisation.
   Auf Wunsch entstehen Dateien (Excel, Word, PDF, CSV und andere). Die KI schreibt nur den Inhalt, die App baut daraus
   die Datei. Auf dem Rechner läuft dafür kein Programm der KI.
   Mit *Ordner* gibst du einen Ordner frei, bis du ihn schließt oder die App beendest. Die KIs sehen die Dateinamen, fordern
   einzelne Dateien an und schlagen Änderungen an Textdateien vor. Lesen und Schreiben übernimmt die App. Geändert wird
   erst nach deinem Klick, vorher entsteht eine Kopie im Profil. Löschen können die KIs nichts.
   Im freigegebenen Ordner entsteht ein **Wissensgraph** (`.ki-kollektiv/wissen.json`). Verweise zwischen Dateien findet
   die App selbst, weitere Zusammenhänge merken sich die KIs beim Lesen. Zu jeder Frage geht nur der passende Teil mit,
   deshalb müssen die anderen KIs weniger Dateien lesen. Ändert sich eine Quelldatei, gilt das Wissen daraus als veraltet.
   Graphen anderer Ordner oder Personen lassen sich zusammenführen, gleiche Begriffe verschmelzen dabei.
   **Über mich** zeigt den Wissensgraphen über dich. Er startet mit allen bisher besprochenen Themen, das kostet keine Tokens.
   Sagst du in einer Frage etwas Dauerhaftes über dich, hält die antwortende KI es fest, und die App prüft, dass es aus deinen
   eigenen Worten stammt. Was lange nicht vorkam, verblasst (einmal Genanntes nach etwa 90 Tagen, oft Genanntes viel später),
   Neues löst Veraltetes ab. Du kannst alles ansehen, bestätigen, ergänzen, löschen oder ausschalten.
   *Im Original öffnen* kopiert die Frage und öffnet die Webseite des Anbieters. Die Antwort von dort lässt sich
   einfügen, bewerten und von den anderen KIs lesen.
4. **Lernen:** Jede Bewertung verändert den Kompetenzgraphen. Alte Bewertungen verblassen (Halbwertszeit 90 Tage), nach
   einem Modellwechsel zählt frühere Erfahrung nur noch zu 30 %. Wer oft nichts zu ergänzen hat, wird seltener gefragt.
   Passende Antworten aus früheren Gesprächen, die du als hilfreich bewertet hast, gehen an die KIs mit (abschaltbar).
   Die Modelle selbst werden dabei nicht verändert.

## Profil und Schutz vor Versehen
Beim ersten Start legst du ein Profil an. Es gilt für dein Windows-Konto und liegt nur auf deinem Rechner.
- Verlauf, Bewertungen und Bilder liegen in `.ki-kollektiv` in deinem Benutzerordner, nicht im Projektordner. Daten
  älterer Versionen ziehen beim Start um.
- Vor dem Senden warnt die App, wenn etwas nach Passwort, Schlüssel, IBAN, Kartennummer, E-Mail-Adresse, Telefonnummer,
  Anschrift oder Geburtsdatum aussieht. Namen und Inhalte von Fotos erkennt sie nicht.
- Bewertungen teilen ist ausgeschaltet, bis du es im Profil erlaubst.
- Aus einem freigegebenen Ordner gehen versteckte Dateien und solche, die nach Zugangsdaten heißen, nie an eine KI.
  Dateien mit erkannten persönlichen Angaben hält die App zurück, solange die Warnung eingeschaltet ist.
- Der Wissensgraph im Arbeitsordner ist für Git unsichtbar. Verbindungen mit erkannten persönlichen Angaben nimmt er nicht auf.
- Der Graph über dich liegt nur im lokalen Profil und wird nie geteilt. Je Frage gehen passende und einige aktuelle Angaben an
  die KIs, die antworten. Besprochene Themen gehen nur mit, wenn sie zur Frage passen. Angaben mit erkannten Kontaktdaten, Passwörtern oder Kontonummern nimmt er nicht auf.
- Bilder und Dateien lassen sich nicht in Projekt- oder Git-Ordner speichern.

## Gemeinsame Erfahrung
Wer möchte, teilt seine Bewertungen als Datei mit reinen Zahlen. Sie dienen anderen als Startwissen, eigene Bewertungen
zählen immer mehr. Eine einzelne Person hat nur begrenztes Gewicht und lässt sich mit allen Bewertungen ausschließen.
Wie das geht, steht in [gemeinschaft](gemeinschaft/README.md). Hochgeladen wird nie etwas automatisch.

## Datenschutz
Jede Frage geht an alle Anbieter, deren Schlüssel eingetragen ist, zusammen mit einer Liste bisheriger Themen und
Bewertungsquoten. Schlüssel liegen in der Windows-Anmeldeinformationsverwaltung, alles Übrige lokal im Ordner `.ki-kollektiv`.

Der Anfang angehängter Dokumente geht schon bei der Meldung an alle verbundenen KIs, der ganze Inhalt an die KIs, die
antworten. Das gilt auch für spätere Fragen im selben Gespräch. Fotos werden vorher verkleinert und verlieren dabei
Angaben wie den Aufnahmeort.

Mit *Aus Früherem lernen* gehen bis zu zwei passende, als hilfreich bewertete Antworten samt der damaligen Frage auch an
die anderen KIs. Wer das nicht möchte, nimmt das Häkchen vor dem Fragen heraus.

## Dateien
- `modelle.json`: Modelle und Preise. Preise ändern sich, bitte gelegentlich prüfen.
- `kollektiv/kompetenz.py`: Lernregeln. Die Stellschrauben stehen ganz oben.
- `kollektiv/gemeinschaft.py`: Erfahrung anderer prüfen, zusammenfassen, Personen ausschließen
- `kollektiv/koordinator.py`: Ablauf einer Runde
- `kollektiv/dateien.py`: baut Excel, Word und PDF aus dem Text einer KI
- `kollektiv/anbieter.py`: Verbindung zu den Anbietern
- `kollektiv/kosten.py`: Realkosten in Euro aus Listenwert und Wechselkurs, bei Abos aus Monatspreis und Wochenkontingent
- Tabelle `ziele`: Fragen und Kosten bis zum erreichten Ziel. Danach wählt `kollektiv/kompetenz.py` die KI mit den geringsten erwarteten Gesamtkosten
- `kollektiv/arbeitsordner.py`: freigegebener Ordner, Lesen, Änderungsvorschläge, Rückgängig
- `kollektiv/wissen.py`: Wissensgraph des Arbeitsordners, Auswahl für Fragen, Zusammenführen
- `kollektiv/person.py`: Wissensgraph über den Menschen, Auffrischen, Verblassen, Ablösen
- `kollektiv/profil.py`: lokales Profil und Erkennung persönlicher Angaben
- `.ki-kollektiv/erfahrung.db` im Benutzerordner: Fragen, Antworten, Bewertungen und Messwerte (Tabelle `messungen`: Tokens, Zeit und Kosten
  jedes Aufrufs, auch der Meldungen), nur auf diesem Rechner

Tests: `.venv\Scripts\python -m pytest`

## Lizenz
[MIT-Lizenz](LICENSE), © 2026 Dome247. Du darfst das Programm frei nutzen, verändern und weitergeben, auch kommerziell.
Bedingung: Der Urheberhinweis und der Lizenztext bleiben in Kopien und wesentlichen Teilen erhalten.

Über eine sichtbare Quellenangabe freue ich mich: „KI-Kollektiv von Dome247, https://github.com/Dome247/KI-Kollektiv“
