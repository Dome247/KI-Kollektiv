"""Macht aus dem Text einer KI fertige Dateien.

Die KI schreibt nur den Inhalt. Die Datei baut diese App selbst, deshalb muss auf dem Rechner kein Programm der KI laufen.
"""
import csv
import io
import re
import uuid
from html import escape
from pathlib import Path

ENDUNGEN = {"xlsx", "docx", "pdf", "csv", "txt", "md", "json", "html", "css", "py"}
MAX_ZEICHEN = 2_000_000
ANWEISUNG = (
    " Verlangt der Mensch ausdrücklich eine Datei, schreib ihren vollständigen Inhalt zwischen eine Zeile "
    "<<<DATEI name.endung und eine Zeile DATEI>>> und sonst nur einen kurzen Satz. Die App baut daraus die Datei. Möglich: "
    + ", ".join(sorted(ENDUNGEN)) + ". Für xlsx schreib CSV mit Semikolon, Zahlen mit Dezimalpunkt und Formeln in "
    "englischer Schreibweise wie =SUM(B2:B9), Argumente mit Komma. Für docx und pdf schreib Markdown."
)
BLOCK = re.compile(r"^[ \t]*<<<DATEI[ \t]+([^\r\n]+)\r?\n(.*?)^[ \t]*DATEI>>>[ \t]*$", re.S | re.M)
ZAHL = re.compile(r"-?(0|[1-9]\d{0,14})(\.\d+)?")
# Nur gewöhnliche Rechenformeln. Verknüpfungen nach außen und Programmaufrufe bleiben harmloser Text.
FUNKTIONEN = {"SUM", "AVERAGE", "MIN", "MAX", "COUNT", "COUNTA", "COUNTIF", "COUNTIFS", "SUMIF", "SUMIFS", "SUMPRODUCT",
              "AVERAGEIF", "IF", "IFERROR", "AND", "OR", "NOT", "ROUND", "ROUNDUP", "ROUNDDOWN", "ABS", "INT", "MOD", "POWER",
              "SQRT", "MEDIAN", "STDEV", "VAR", "RANK", "LARGE", "SMALL", "PMT", "PV", "FV", "RATE", "NPER", "TODAY", "DATE",
              "YEAR", "MONTH", "DAY", "WEEKDAY", "VLOOKUP", "HLOOKUP", "INDEX", "MATCH", "CONCATENATE", "LEFT", "RIGHT",
              "MID", "LEN", "TEXT", "UPPER", "LOWER", "TRIM", "EXP", "LN", "LOG", "PI"}


def safe_formula(z):
    ohne_text = re.sub(r'"[^"]*"', "", z)
    return (len(z) < 1000 and not re.search(r"[|!\[\]{}'\\@#]", ohne_text) and '"' not in ohne_text
            and all(f.upper() in FUNKTIONEN for f in re.findall(r"([A-Za-z_][\w.]*)\s*\(", ohne_text)))


def clean_name(name):
    """Dateiname ohne Pfad. None, wenn die Dateiart nicht erlaubt ist."""
    name = re.sub(r"[^\w .()-]", "_", re.split(r"[\\/]", name.strip().strip("`\"'"))[-1]).strip(" .")
    stamm, _, endung = name.rpartition(".")
    return f"{stamm[:80].strip(' .') or 'Datei'}.{endung.lower()}" if endung.lower() in ENDUNGEN else None


def blocks(text):
    """Einfaches Markdown -> [(art, inhalt)]. Arten: h1 bis h3, punkt, nummer, code, tabelle, text"""
    out, code, absatz = [], None, []

    def ende():
        if absatz:
            out.append(("text", " ".join(absatz)))
            absatz.clear()
    for z in text.splitlines():
        if z.strip().startswith("```"):
            ende()
            if code is None:
                code = []
            else:
                out.append(("code", "\n".join(code)))
                code = None
        elif code is not None:
            code.append(z)
        elif not z.strip():
            ende()
        elif m := re.match(r"(#{1,6})\s+(.*)", z):
            ende()
            out.append((f"h{min(3, len(m[1]))}", m[2]))
        elif m := re.match(r"\s*([-*•]|\d+[.)])\s+(.*)", z):
            ende()
            out.append(("punkt" if m[1] in "-*•" else "nummer", m[2]))
        elif re.match(r"\s*\|.*\|\s*$", z):
            ende()
            zeile = [c.strip() for c in z.strip().strip("|").split("|")]
            if not all(re.fullmatch(r":?-+:?", c) for c in zeile):
                if out and out[-1][0] == "tabelle":
                    out[-1][1].append(zeile)
                else:
                    out.append(("tabelle", [zeile]))
        else:
            absatz.append(z.strip())
    ende()
    if code:
        out.append(("code", "\n".join(code)))
    return out


def _parts(text):
    """[(text, fett)]"""
    return [(t[2:-2], True) if len(t) > 4 and t.startswith("**") and t.endswith("**") else (t, False)
            for t in re.split(r"(\*\*[^*]+\*\*)", text) if t]


def _even(zeilen):
    breite = max(map(len, zeilen))
    return [z + [""] * (breite - len(z)) for z in zeilen]


def _xlsx(text, ziel):
    from openpyxl import Workbook
    from openpyxl.styles import Font
    from openpyxl.utils import get_column_letter
    text = text.strip("\n")
    kopf = text.split("\n", 1)[0]
    blatt = (wb := Workbook()).active
    breiten = {}
    for r, zeile in enumerate(csv.reader(io.StringIO(text), delimiter=max(";\t,", key=kopf.count)), 1):
        for s, wert in enumerate(zeile, 1):
            wert = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", wert.strip())[:32000]
            feld = blatt.cell(r, s)
            if ZAHL.fullmatch(wert):
                feld.value = float(wert) if "." in wert else int(wert)
            else:
                feld.value = wert
                if wert.startswith("=") and not safe_formula(wert):
                    feld.data_type = "s"
            if r == 1:
                feld.font = Font(bold=True)
            if not wert.startswith("="):
                breiten[s] = min(60, max(breiten.get(s, 8), len(wert) + 2))
    for s, b in breiten.items():
        blatt.column_dimensions[get_column_letter(s)].width = b
    blatt.freeze_panes = "A2"
    wb.save(ziel)


def _docx(text, ziel):
    from docx import Document
    doc = Document()

    def fill(absatz, inhalt):
        for t, fett in _parts(inhalt):
            absatz.add_run(t).bold = fett or None
    for art, x in blocks(text):
        if art[0] == "h":
            fill(doc.add_heading(level=int(art[1])), x)
        elif art == "tabelle":
            zeilen = _even(x)
            t = doc.add_table(len(zeilen), len(zeilen[0]), style="Table Grid")
            for i, z in enumerate(zeilen):
                for j, wert in enumerate(z):
                    fill(t.cell(i, j).paragraphs[0], wert)
        elif art == "code":
            doc.add_paragraph().add_run(x).font.name = "Consolas"
        else:
            fill(doc.add_paragraph(style={"punkt": "List Bullet", "nummer": "List Number"}.get(art)), x)
    doc.save(ziel)


def _pdf(text, ziel):
    from reportlab.lib import colors
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    from reportlab.platypus import Paragraph, Preformatted, SimpleDocTemplate, Spacer, Table, TableStyle
    st, fett = getSampleStyleSheet(), ("<b>", "</b>")
    try:  # Arial kennt mehr Zeichen als die eingebaute Schrift.
        ordner = Path("C:/Windows/Fonts")
        pdfmetrics.registerFont(TTFont("Arial", ordner / "arial.ttf"))
        pdfmetrics.registerFont(TTFont("Arial-Fett", ordner / "arialbd.ttf"))
        for s in ("Normal", "Heading1", "Heading2", "Heading3"):
            st[s].fontName = "Arial" if s == "Normal" else "Arial-Fett"
        fett = ('<font name="Arial-Fett">', "</font>")
    except Exception:
        pass
    st["Normal"].fontSize, st["Normal"].leading = 11, 15

    def satz(x, stil="Normal", **k):
        return Paragraph("".join(f"{fett[0]}{escape(t)}{fett[1]}" if f else escape(t) for t, f in _parts(x)), st[stil], **k)
    teile, nr = [], 0
    for art, x in blocks(text):
        nr = nr + 1 if art == "nummer" else 0
        if art[0] == "h":
            teile.append(satz(x, f"Heading{art[1]}"))
        elif art == "tabelle":
            teile += [Table([[satz(c) for c in z] for z in _even(x)], style=TableStyle(
                [("GRID", (0, 0), (-1, -1), .5, colors.grey), ("VALIGN", (0, 0), (-1, -1), "TOP")])), Spacer(1, 8)]
        elif art == "code":
            teile += [Preformatted(x, st["Code"], maxLineLength=90), Spacer(1, 8)]
        else:
            teile += [satz({"punkt": "• ", "nummer": f"{nr}. "}.get(art, "") + x), Spacer(1, 6)]
    SimpleDocTemplate(str(ziel), title=Path(ziel).stem).build(teile or [Spacer(1, 1)])


def extract(text, ordner):
    """-> (Text ohne Dateiinhalte, [{id, name}], [Fehlermeldungen])"""
    fertig, fehler = [], []

    def build(m):
        name, inhalt = clean_name(m[1]), m[2]
        if not name or len(inhalt) > MAX_ZEICHEN or len(fertig) >= 5:
            fehler.append(f"Die Datei „{m[1].strip()[:80]}“ konnte nicht erstellt werden: Dateiart nicht erlaubt oder zu groß.")
            return ""
        endung = name.rsplit(".", 1)[1]
        nr = f"{uuid.uuid4().hex}.{endung}"
        Path(ordner).mkdir(parents=True, exist_ok=True)
        ziel = Path(ordner) / nr
        try:
            if bauen := {"xlsx": _xlsx, "docx": _docx, "pdf": _pdf}.get(endung):
                bauen(inhalt, ziel)
            else:  # Die Kennung am Anfang braucht Excel, damit Umlaute in CSV stimmen.
                ziel.write_text(inhalt, "utf-8-sig" if endung == "csv" else "utf-8")
        except Exception:
            ziel.unlink(missing_ok=True)
            fehler.append(f"Die Datei „{name}“ konnte aus dem Text der KI nicht erstellt werden.")
            return ""
        fertig.append({"id": nr, "name": name})
        return ""
    rest = BLOCK.sub(build, text)
    return re.sub(r"\n{3,}", "\n\n", rest).strip(), fertig, fehler
