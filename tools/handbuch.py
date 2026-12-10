"""Handbuch Störsucher 2,4/5 GHz als PDF erzeugen (docs/Handbuch.pdf).

Aufruf aus dem Projektordner (einmalig ``.venv/bin/pip install -e ".[handbuch]"``)::

    .venv/bin/python tools/handbuch.py

Braucht die Schriften Arial und Courier New aus macOS. Das Symbol kommt aus
``tools/macos_app.py``, der Screenshot aus ``docs/bildschirm.png``. Nach inhaltlichen
Änderungen der Software den Text unten anpassen und neu erzeugen.
"""
import datetime
import sys
import tempfile
from pathlib import Path
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (BaseDocTemplate, Frame, Image, NextPageTemplate, PageBreak,
                                PageTemplate, Paragraph, Spacer, Table, TableStyle)
from reportlab.platypus.tableofcontents import TableOfContents

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / "tools")]
from stoersucher import __version__  # noqa: E402
import macos_app  # noqa: E402

MONATE = ["Januar", "Februar", "März", "April", "Mai", "Juni", "Juli", "August", "September", "Oktober",
          "November", "Dezember"]
_heute = datetime.date.today()
OUT = str(ROOT / "docs" / "Handbuch.pdf")
SHOT = str(ROOT / "docs" / "bildschirm.png")
ICON = str(Path(tempfile.mkdtemp()) / "symbol.png")
macos_app.write_png(Path(ICON), macos_app.render_icon(1024))
VERSION = __version__
DATUM = f"{MONATE[_heute.month - 1]} {_heute.year}"

F = "/System/Library/Fonts/Supplemental/"
pdfmetrics.registerFont(TTFont("Arial", F + "Arial.ttf"))
pdfmetrics.registerFont(TTFont("Arial-Bold", F + "Arial Bold.ttf"))
pdfmetrics.registerFont(TTFont("Arial-Italic", F + "Arial Italic.ttf"))
pdfmetrics.registerFont(TTFont("Mono", F + "Courier New.ttf"))
pdfmetrics.registerFont(TTFont("Mono-Bold", F + "Courier New Bold.ttf"))
from reportlab.pdfbase.pdfmetrics import registerFontFamily
registerFontFamily("Arial", normal="Arial", bold="Arial-Bold", italic="Arial-Italic", boldItalic="Arial-Bold")
registerFontFamily("Mono", normal="Mono", bold="Mono-Bold", italic="Mono", boldItalic="Mono-Bold")

NAVY = colors.HexColor("#0f172a")
CYAN = colors.HexColor("#0e7490")      # dunkleres Türkis für Text auf Weiß
CYAN_L = colors.HexColor("#22d3ee")
ORANGE = colors.HexColor("#ea580c")
GREY = colors.HexColor("#475569")
LIGHT = colors.HexColor("#f1f5f9")
LINE = colors.HexColor("#cbd5e1")

body = ParagraphStyle("body", fontName="Arial", fontSize=10, leading=14.2, spaceAfter=5)
small = ParagraphStyle("small", parent=body, fontSize=8.6, leading=11.5, spaceAfter=0)
cell = ParagraphStyle("cell", parent=body, fontSize=8.8, leading=11.8, spaceAfter=0)
cellb = ParagraphStyle("cellb", parent=cell, fontName="Arial-Bold")
bullet = ParagraphStyle("bullet", parent=body, leftIndent=13, bulletIndent=2, spaceAfter=3)
h1 = ParagraphStyle("h1", fontName="Arial-Bold", fontSize=17, leading=21, textColor=NAVY, spaceBefore=4,
                    spaceAfter=9)
h2 = ParagraphStyle("h2", fontName="Arial-Bold", fontSize=12.2, leading=15.5, textColor=CYAN, spaceBefore=10,
                    spaceAfter=4)
code = ParagraphStyle("code", fontName="Mono", fontSize=8.6, leading=11.2, backColor=LIGHT, borderPadding=(5, 6, 5, 6),
                      leftIndent=6, rightIndent=6, spaceBefore=3, spaceAfter=9)
note = ParagraphStyle("note", parent=body, backColor=colors.HexColor("#fff7ed"), borderColor=ORANGE, borderWidth=0.8,
                      borderPadding=(6, 7, 6, 7), leftIndent=7, rightIndent=7, spaceBefore=5, spaceAfter=11)
info = ParagraphStyle("info", parent=note, backColor=colors.HexColor("#ecfeff"), borderColor=CYAN)


def C(t):
    """Inline-Code."""
    return f'<font name="Mono" size="9">{t}</font>'


NB = "\u00a0"


def nb(t):
    """Geschützte Leerzeichen vor % und in Bandnamen, damit nichts auseinanderbricht."""
    for a in (" %", "≈ ", "13 cm", "6 cm", "2,4 GHz", "5 GHz", "5,8 GHz"):
        t = t.replace(a, a.replace(" ", NB))
    return t


def P(t, st=body):
    return Paragraph(nb(t), st)


def B(items):
    return [Paragraph(nb(i), bullet, bulletText="•") for i in items]


def CODE(t):
    return Paragraph(t.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace("\n", "<br/>"), code)


def H1(t):
    p = Paragraph(t, h1)
    p._toc = (0, t)
    return p


def H2(t):
    p = Paragraph(t, h2)
    p._toc = (1, t)
    return p


def TAB(rows, widths, head=True):
    data = [[P(c, cellb if (head and r == 0) else cell) for c in row] for r, row in enumerate(rows)]
    t = Table(data, colWidths=widths, repeatRows=1 if head else 0)
    st = [("GRID", (0, 0), (-1, -1), 0.4, LINE), ("VALIGN", (0, 0), (-1, -1), "TOP"),
          ("TOPPADDING", (0, 0), (-1, -1), 3.5), ("BOTTOMPADDING", (0, 0), (-1, -1), 3.5),
          ("LEFTPADDING", (0, 0), (-1, -1), 5), ("RIGHTPADDING", (0, 0), (-1, -1), 5)]
    if head:
        st.append(("BACKGROUND", (0, 0), (-1, 0), LIGHT))
    t.setStyle(TableStyle(st))
    return t


class Doc(BaseDocTemplate):
    def __init__(self, fn):
        super().__init__(fn, pagesize=A4, leftMargin=20 * mm, rightMargin=20 * mm, topMargin=22 * mm,
                         bottomMargin=20 * mm, title="Störsucher 2,4/5 GHz – Handbuch", author="Stefan Junger",
                         subject=f"Handbuch zu Version {VERSION}")
        fr = Frame(self.leftMargin, self.bottomMargin, self.width, self.height, id="f")
        self.addPageTemplates([PageTemplate("titel", [fr], onPage=lambda c, d: None),
                               PageTemplate("normal", [fr], onPage=self.deco)])

    def deco(self, c, d):
        c.saveState()
        w, h = A4
        c.setStrokeColor(LINE)
        c.setLineWidth(0.5)
        c.line(20 * mm, h - 14 * mm, w - 20 * mm, h - 14 * mm)
        c.setFont("Arial", 8)
        c.setFillColor(GREY)
        c.drawString(20 * mm, h - 12 * mm, "Störsucher 2,4/5 GHz – Handbuch")
        c.drawRightString(w - 20 * mm, h - 12 * mm, f"Version {VERSION}")
        c.drawString(20 * mm, 11 * mm, "github.com/sjunger/2g4-Monitor")
        c.drawRightString(w - 20 * mm, 11 * mm, f"Seite {d.page}")
        c.restoreState()

    def afterFlowable(self, f):
        if hasattr(f, "_toc"):
            lvl, text = f._toc
            key = f"s{id(f)}"
            self.canv.bookmarkPage(key)
            self.canv.addOutlineEntry(text, key, level=lvl, closed=False)
            if lvl == 0:   # Inhaltsverzeichnis: nur Kapitel; Unterabschnitte als PDF-Lesezeichen
                self.notify("TOCEntry", (lvl, text, self.page, key))



WIN_DIR = C("C:\\hackrf")
WIN_CFG = C('hackrf_sweep_path = "C:/hackrf/bin/hackrf_sweep.exe"')
WIN_PIP = C(".venv\\Scripts\\pip")
WIN_PY = C(".venv\\Scripts\\python")
SQL_BAK = C('sqlite3 data/stoersucher.db ".backup sicherung.db"')
story = []
W = A4[0] - 40 * mm

# --- Titelseite ---------------------------------------------------------------------------------
story += [Spacer(1, 18 * mm), Image(ICON, width=34 * mm, height=34 * mm), Spacer(1, 8 * mm),
          P("Störsucher 2,4/5 GHz", ParagraphStyle("t", fontName="Arial-Bold", fontSize=30, leading=36,
                                                      alignment=TA_CENTER, textColor=NAVY)),
          Spacer(1, 3 * mm),
          P("Handbuch", ParagraphStyle("t2", fontName="Arial", fontSize=18, leading=22, alignment=TA_CENTER,
                                       textColor=CYAN)),
          Spacer(1, 6 * mm),
          P("Zeitweise auftretende Störer im 2,4-GHz- und 5-GHz-Band sowie in den Amateurfunkbändern "
            "13 cm und 6 cm finden – mit HackRF One oder ESP32-C5. <b>Nur Empfang.</b>",
            ParagraphStyle("t3", parent=body, alignment=TA_CENTER, fontSize=11, leading=15, textColor=GREY)),
          Spacer(1, 10 * mm)]
iw = W
story.append(Image(SHOT, width=iw, height=iw * 1256 / 2914))
story += [Spacer(1, 8 * mm),
          P(f"Version {VERSION} · Stand {DATUM}", ParagraphStyle("t4", parent=body, alignment=TA_CENTER,
                                                                 textColor=GREY)),
          P("Stefan Junger · github.com/sjunger/2g4-Monitor · Lizenz GPL-3.0-or-later",
            ParagraphStyle("t5", parent=small, alignment=TA_CENTER, textColor=GREY)),
          NextPageTemplate("normal"), PageBreak()]

# --- Inhalt -------------------------------------------------------------------------------------
toc = TableOfContents()
toc.levelStyles = [ParagraphStyle("toc1", fontName="Arial", fontSize=11.5, leading=16, leftIndent=0),
                   ParagraphStyle("toc2", fontName="Arial", fontSize=9.2, leading=11.2, leftIndent=12)]
story += [P("Inhalt", h1), toc, PageBreak()]

# 1 ----------------------------------------------------------------------------------------------
story += [H1("1 Überblick"),
          P("Der Störsucher überwacht ein Frequenzband rund um die Uhr und hält fest, <b>wann</b> und <b>wo</b> "
            "etwas sendet, das sonst nicht da ist. So lassen sich zeitweise auftretende Störer finden, die WLAN, "
            "Bluetooth oder den Amateurfunk beeinträchtigen – etwa eine defekte Mikrowelle, eine Funkkamera oder "
            "ein in der EU nicht zugelassenes Gerät."),
          P("Die Bedienung erfolgt über eine Weboberfläche im Browser, am Rechner wie am Smartphone. Sie zeigt "
            "das Spektrum live, lernt den Normalzustand des Bands (Grundlinie) und meldet Abweichungen als "
            "<b>Ereignisse</b>, die gespeichert, gefiltert und exportiert werden können."),
          H2("Sicherheit: nur Empfang"),
          *B(["Die Software enthält <b>keinerlei Sendefunktion</b>.",
              "Die Antennenspeisung (Bias-Tee) des HackRF ist <b>immer aus</b> und nicht einschaltbar.",
              "Der Vorverstärker des HackRF ist standardmäßig aus. Beim Einschalten erscheint eine Warnung: Die "
              "maximale Eingangsleistung beträgt etwa −5 dBm. Bei starken Signalen in der Nähe ein "
              "Dämpfungsglied verwenden.",
              "Beim ESP32-C5 schickt die Software nur Abfrage- und Abstimmbefehle. Laut Firmware-Dokumentation "
              "kann aber die interne Funkkalibrierung des Chips beim Start und im Hintergrund kurz senden "
              "(siehe Kapitel 9)."]),
          H2("Was die Pegel bedeuten"),
          P("Alle Pegel sind <b>relative Werte in dB</b>, keine kalibrierten dBm. Die Software zeigt, <i>wo</i> "
            "und <i>wann</i> gesendet wird, nicht ob ein Gerät zu <i>stark</i> sendet. Wer einen Störer vermutet, "
            "kann ihn bei der Bundesnetzagentur (Funkstörungsannahme) melden."),
          H2("Unterstützte Bänder"),
          TAB([["Band", "Bereich", "Auflösung", "Raster (einblendbar)"],
               ["2,4 GHz", "2400–2500 MHz", "250 kHz", "WLAN 1–13, Bluetooth, Zigbee, QO-100, Bereiche, Funkvideo"],
               ["5 GHz", "5150–5925 MHz", "1 MHz", "WLAN 36–177, Bereiche (EU/SRD), Funkvideo 5,8 GHz"],
               ["13 cm", "2320–2450 MHz", "250 kHz", "Amateurfunk 13 cm (DARC 06/2015), QO-100, WLAN"],
               ["6 cm", "5650–5850 MHz", "250 kHz", "Amateurfunk 6 cm (DARC 11/2023), WLAN 5 GHz, Funkvideo"]],
              [22 * mm, 30 * mm, 22 * mm, W - 74 * mm]),
          Spacer(1, 4),
          P("Daneben lässt sich unter <i>Einstellungen › Empfang</i> ein eigener Bereich einstellen.", small),
          PageBreak()]

# 2 ----------------------------------------------------------------------------------------------
story += [H1("2 Voraussetzungen und Installation"),
          H2("Hardware"),
          *B(["<b>HackRF One</b> mit Antenne für das gewünschte Band (für 5 GHz und 6 cm eine dafür taugliche, "
              "z. B. Dualband-Antenne) – oder",
              "<b>ESP32-C5</b>-Board mit der ESP-SDR-Firmware (Kapitel 9), z. B. Waveshare ESP32-C5.",
              "Rechner mit macOS, Linux (Raspberry Pi OS) oder Windows; Python 3.11 oder neuer."]),
          H2("macOS"),
          CODE("brew install hackrf python@3.12\nhackrf_info"),
          P(f"{C('hackrf_info')} muss den HackRF melden („Found HackRF“)."),
          H2("Raspberry Pi (Raspberry Pi OS 64 Bit)"),
          CODE("sudo apt update\nsudo apt install -y hackrf python3 python3-venv git\nhackrf_info"),
          P(f"Meldet {C('hackrf_info')} einen Zugriffsfehler, den HackRF ab- und wieder anstecken, bei Bedarf "
            f"den Benutzer mit {C('sudo usermod -aG plugdev $USER')} der Gruppe {C('plugdev')} hinzufügen."),
          H2("Windows"),
          *B(["Python 3.11+ von python.org installieren (Option „Add to PATH“).",
              "HackRF-Programme (Release-Archiv von <i>greatscottgadgets/hackrf</i>) z. B. nach "
              f"{WIN_DIR} entpacken.",
              "Mit <b>Zadig</b> für „HackRF One“ den Treiber <b>WinUSB</b> einrichten.",
              f"In der Konfiguration {WIN_CFG} eintragen."]),
          H2("Software installieren"),
          CODE("git clone https://github.com/sjunger/2g4-Monitor.git stoersucher\ncd stoersucher\n"
               "python3 -m venv .venv\n.venv/bin/pip install -e \".[dev]\""),
          P(f"Unter Windows heißen die Pfade {WIN_PIP} und {WIN_PY}."),
          PageBreak()]

# 3 ----------------------------------------------------------------------------------------------
story += [H1("3 Starten und Beenden"),
          H2("Start per Doppelklick (macOS)"),
          P("Einmalig ein Programmsymbol „Störsucher“ auf dem Schreibtisch anlegen:"),
          CODE(".venv/bin/python tools/macos_app.py"),
          P("Ein Doppelklick startet den Störsucher mit der eingestellten Quelle im Hintergrund und öffnet die "
            "Oberfläche im Browser. Läuft er schon, öffnet sich nur die Oberfläche. Das Symbol lässt sich ins "
            f"Dock ziehen oder mit {C('--ziel /Applications')} in den Programme-Ordner legen. Es verwendet "
            f"{C('stoersucher.toml')} im Projektordner. Dauerhaft eingerichtet wird nichts (kein Anmeldeobjekt, "
            "kein Hintergrunddienst). Wird das Projekt verschoben oder startet das Symbol nach einem "
            "macOS-Update nicht mehr, das Symbol mit demselben Befehl neu anlegen."),
          H2("Start über die Kommandozeile"),
          CODE(".venv/bin/python -m stoersucher"),
          P(f"Danach im Browser {C('http://localhost:8240/')} öffnen. Fehlt der HackRF, zeigt die Oberfläche "
            "das an und verbindet automatisch, sobald er angesteckt wird."),
          H2("Beenden"),
          P("Mit dem roten Ein/Aus-Symbol oben rechts in der Oberfläche („Programm beenden“) oder im Terminal "
            "mit Strg+C. Beim Beenden werden laufende Ereignisse abgeschlossen und die Grundlinie gesichert."),
          H2("Weitere Betriebsarten"),
          TAB([["Zweck", "Befehl"],
               ["Ohne Hardware ausprobieren (simulierte Signale, keine echte Messung)",
                C(".venv/bin/python -m stoersucher --source simulator --interferer microwave")],
               ["Aufzeichnung abspielen", C(".venv/bin/python -m stoersucher --file aufnahme.txt --speed 1")],
               ["Nur Konsolenausgabe ohne Weboberfläche", C(".venv/bin/python -m stoersucher --dump")],
               ["Alle Optionen", C(".venv/bin/python -m stoersucher --help")]],
              [62 * mm, W - 62 * mm]),
          Spacer(1, 6),
          P("Die Quelle lässt sich auch in der Oberfläche unter <i>Einstellungen › Datenquelle</i> umschalten. "
            f"Werden Optionen wie {C('--source')} angegeben, gelten Änderungen in der Oberfläche nur bis zum "
            "Neustart."),
          PageBreak()]

# 4 ----------------------------------------------------------------------------------------------
story += [H1("4 Die Oberfläche"),
          P("Die Oberfläche hat vier Reiter: <b>Live</b>, <b>Ereignisse</b>, <b>Verlauf</b> und "
            "<b>Einstellungen</b>. Darüber zeigt die Statusleiste jederzeit:"),
          *B(["die Quelle und ihren Zustand (z. B. „HackRF verbunden“, „ESP32-C5 verbunden“),",
              "die Zahl der Durchläufe (Sweeps) je Sekunde,",
              "die Verstärkung (HackRF: LNA, VGA, Vorverstärker; ESP32: Stufe und Abtastrate),",
              "den Zustand der Überwachung und den Fortschritt der Lernphase.",
              "Rechts: Programm beenden und Farbschema (hell/dunkel/automatisch)."]),
          P("Auf dem Smartphone passt sich die Oberfläche an; Zoom und Pegel liegen dort hinter „Ansicht“."),
          P("<b>Cookie:</b> Nach Einwilligung speichert die Oberfläche Reiter, Kurven, Raster, Zoom, Pegelbereich "
            "und Farbschema für 7 Tage. Ohne Einwilligung wird nichts gespeichert. Widerruf unter "
            "<i>Einstellungen › System</i>."),
          H1("5 Live-Ansicht"),
          P("Oben das Spektrum, darunter der Wasserfall."),
          TAB([["Element", "Bedeutung"],
               ["Band", "2,4 GHz, 5 GHz, 13 cm oder 6 cm. Jedes Band hat seine eigene Grundlinie; beim "
                        "Zurückschalten muss nichts neu gelernt werden."],
               ["Kurven", "<b>Aktuell</b> (grau), <b>Mittel</b> (gleitender Mittelwert), <b>Max-Hold</b> (orange, "
                          "mit „Max“ zurücksetzen), <b>Grundlinie</b> (grün) mit Schwelle (grün gestrichelt), "
                          "<b>Dauerbelegung</b> (violett hinterlegt)."],
               ["Raster", "Kanäle und Bereiche des aktuellen Bands einblenden (WLAN, Bluetooth, Zigbee, QO-100, "
                          "Bereiche, Funkvideo, Amateurfunk). Es werden nur passende Raster angeboten."],
               ["Zoom", "Am Desktop Ziehen, Mausrad, Doppelklick = Gesamtansicht; am Smartphone zwei Finger. "
                        "Alternativ Eingabefelder und „Gesamt“."],
               ["Pegel", "Anzeigebereich in dB; „Auto“ passt ihn an die aktuellen Werte an."],
               ["Marker", "Klick bzw. Tippen setzt einen Marker; seine Werte stehen unter dem Spektrum. "
                          "Erneutes Tippen entfernt ihn. Die Cursoranzeige nennt die Kanäle an der Mausposition."],
               ["Standbild", "Hält die Anzeige an; die Messung läuft im Hintergrund weiter."],
               ["Wasserfall", "Neueste Zeile oben, Zeitraum einstellbar (Standard 5 Minuten). Jede Zeile zeigt "
                              "das Maximum ihres Zeitintervalls, damit kurze Störungen sichtbar bleiben."]],
              [26 * mm, W - 26 * mm]),
          Spacer(1, 6),
          P("Laufende Ereignisse sind im Spektrum rot hinterlegt, Ausschlussbereiche grau schraffiert. Bereiche "
            "außerhalb der EU-Zuteilung (2483,5–2500 MHz und 5875–5925 MHz) sind orange schraffiert und mit "
            "„nicht EU“ beschriftet; Kanäle dort erscheinen blass mit gestricheltem Rahmen."),
          PageBreak()]

# 6 ----------------------------------------------------------------------------------------------
story += [H1("6 Dauerüberwachung"),
          H2("Ablauf"),
          *B(["<b>Lernphase:</b> Nach dem Start lernt die Software die Grundlinie, also den typischen Pegel je "
              "Frequenz. Sie dauert standardmäßig 10 Minuten; der Fortschritt steht in der Statusleiste. In "
              "dieser Zeit sollte der gesuchte Störer möglichst <i>nicht</i> aktiv sein.",
              "<b>Ereignis:</b> Liegt der Pegel (über 2 s geglättet) mindestens 10 dB über der Grundlinie, und "
              "das mindestens 2 s lang, entsteht ein Ereignis. Aussetzer bis 3 s gehören noch zum selben "
              "Ereignis (Lückentoleranz); beendet wird es erst unter Schwelle minus 3 dB (Hysterese).",
              "<b>Anpassung:</b> Die Grundlinie folgt laufend dem Band (Median über 60 Minuten). Sie wird "
              "gespeichert und nach einem Neustart weiterverwendet.",
              "<b>Feste Verstärkung:</b> Während der Überwachung bleibt die Verstärkung fest. Wird sie geändert, "
              "beginnt nach einer Rückfrage eine neue Lernphase."]),
          P("Alle Werte sind unter <i>Einstellungen › Überwachung</i> einstellbar. Mit „Grundlinie neu lernen“ "
            "(Reiter <i>Ereignisse</i>) beginnt die Lernphase von vorn – nützlich, wenn der Störer während der "
            "Lernphase lief."),
          H2("Ausschlussbereiche"),
          P("Bekannte Signale wie das eigene WLAN lassen sich ausschließen, damit sie keine Ereignisse "
            "auslösen:"),
          *B(["<i>Einstellungen › Überwachung</i>: „+ Bereich“ für einen beliebigen Bereich oder "
              "„+ WLAN-Kanal …“ zur Auswahl eines Kanals (2,4 und 5 GHz). Danach „Speichern“.",
              "In den Details eines Ereignisses: „Als Ausschlussbereich übernehmen“."]),
          H2("Dauerbelegungen"),
          P("Ein Sender, der ständig aktiv ist und schon während der Lernphase lief (z. B. eine immer "
            "eingeschaltete Funkkamera), wird Teil der Grundlinie und erzeugt deshalb kein Ereignis. Solche "
            "Sender sucht die Software in der Grundlinie selbst: Alle 10 s wird die Grundlinie mit ihrem lokalen "
            "Rauschboden verglichen. Bereiche mehr als 6 dB darüber erscheinen im Reiter <i>Ereignisse</i> im "
            "Kasten <b>„Dauerbelegungen“</b> und im Live-Spektrum violett hinterlegt. Ungestörte Bereiche liegen "
            "typisch unter 5 dB, Dauersender 25–40 dB über dem Boden."),
          P("Eine eigene, dauerhaft stark genutzte WLAN-Verbindung kann als Dauerbelegung erscheinen – dafür "
            "gibt es die Ausschlussbereiche.", small),
          PageBreak()]

# 7 ----------------------------------------------------------------------------------------------
story += [H1("7 Ereignisse"),
          P("Der Reiter <i>Ereignisse</i> listet alle gespeicherten Ereignisse, laufende sind markiert. Ihre Zahl "
            "steht auch am Reiter."),
          H2("Filtern, sortieren, exportieren, löschen"),
          *B(["<b>Filter:</b> Band, Zeitraum (letzte Stunde, 24 h, 7 Tage, 30 Tage, alle, benutzerdefiniert), "
              "Frequenzbereich, Mindestdauer, Mindestpegel und „nur nicht EU“. Mit „Filtern“ anwenden, "
              "„Zurücksetzen“ stellt die Vorgabe (letzte 24 h) wieder her.",
              "<b>Sortieren</b> per Klick auf die Spaltenköpfe; es werden je 200 geladen („Weitere laden“).",
              "<b>CSV-Export</b> übernimmt die aktuellen Filter (Semikolon, Dezimalkomma, UTF-8; direkt in "
              "Excel oder LibreOffice zu öffnen).",
              "<b>Löschen …</b> entfernt nach einer Rückfrage mit Anzahl <b>endgültig</b> die angezeigten "
              "Ereignisse – ohne Filter alle, mit Filter nur die passenden. Noch laufende Ereignisse bleiben; "
              "Verlauf, Dauerbelegungen und Grundlinien sind nicht betroffen."]),
          P("Hinweis: Der Zeitraum steht standardmäßig auf „letzte 24 h“. Um alles zu löschen, zuerst „alle“ "
            "wählen und „Filtern“ klicken.", note),
          H2("Details"),
          P("Ein Klick auf ein Ereignis zeigt Frequenz, Breite, Spitzenpegel, mittlere Überhöhung, "
            "Tastverhältnis, Verstärkung, Zuteilung, berührte Kanäle und einen Spektrum-Schnappschuss zum "
            "Spitzenzeitpunkt. „Im Live-Spektrum zeigen“ zoomt auf den Bereich und setzt einen Marker."),
          P("Das <b>Tastverhältnis</b> (Anteil der Durchläufe mit Überschreitung) hilft bei der Einordnung: "
            "Dauerträger ≈ 100 %, Mikrowelle ≈ 50–90 %, WLAN-Verkehr meist unter 40 %."),
          H2("Kennzeichnungen"),
          TAB([["Kennzeichnung", "Bedeutung"],
               ["nicht EU (orange)", "Das Ereignis liegt überwiegend außerhalb der EU-Zuteilung (Mitte in der Zone "
                                    "oder mindestens die Hälfte der Breite): 2483,5–2500 MHz (z. B. WLAN-Kanal 14, "
                                    "nur Japan) oder 5875–5925 MHz (z. B. US UNII-4). Ausläufer zählen nicht."],
               ["Funkvideo? (violett)", "Vermutung: höchstens 4 MHz neben einem Funkvideo-Kanal (2,4 GHz: "
                                        "2414/2432/2450/2468 MHz; 5,8 GHz: Bänder A/B/E/F/R), 3–26 MHz breit, "
                                        "Tastverhältnis ≥ 70 %. WLAN sendet in Bursts und wird so nicht "
                                        "verwechselt."]],
              [36 * mm, W - 36 * mm]),
          H1("8 Verlauf"),
          *B(["<b>Heatmap</b> aus Frequenz (waagerecht) und Zeit (senkrecht, neueste oben) für eine Stunde, einen "
              "Tag oder eine Woche; mit den Pfeiltasten blättern, „Jetzt“ springt zurück. Wählbar sind das "
              "Maximum je Zeile (zeigt kurze Störungen) oder der Mittelwert (zeigt Dauerbelegung).",
              "<b>Band</b> wählbar (2,4 GHz, 5 GHz, 13 cm, 6 cm).",
              "<b>Ereignisse</b> sind als weiße Rahmen eingezeichnet; ein Klick öffnet die Details.",
              "<b>Tageszeit-Histogramm:</b> Ereignisse je Stunde über 7–90 Tage, wahlweise als Raster "
              "Wochentag × Stunde. Regelmäßige Muster (mittags, abends, werktags) helfen, den Verursacher zu "
              "finden."]),
          PageBreak()]

# 9 ----------------------------------------------------------------------------------------------
story += [H1("9 ESP32-C5 als Empfänger"),
          P("Statt des HackRF kann ein ESP32-C5-Board als günstiger Empfänger dienen: <i>Einstellungen › "
            "Datenquelle › ESP32-C5</i>. Es läuft entweder der HackRF oder der ESP32."),
          H2("Firmware"),
          P("Einmalig die <b>ESP-SDR-Firmware</b> von ESPARGOS aufspielen, mit dem Browser-Installer von "
            "ESP-WebSDR (Chrome oder Edge). Der Störsucher flasht nichts und enthält keine Firmware."),
          TAB([["Was", "Adresse"],
               ["Browser-Installer", C("https://espargos.net/espsdr/app/flash.html")],
               ["Firmware-Quelltext (GPL-3.0)", C("https://github.com/ESPARGOS/esp-sdr")],
               ["Browser-Viewer ESP-WebSDR", C("https://github.com/ESPARGOS/esp-web-sdr")]],
              [50 * mm, W - 50 * mm]),
          Spacer(1, 6),
          P("Andere Firmware (z. B. die osmosdr-Firmware aus HAM-Digi) wird nicht unterstützt. Ihr "
            "USB-Anschluss ist für das Übertragen von Rohdaten über ganze Bänder zu langsam.", small),
          H2("Anschluss"),
          P("USB-Datenkabel. Der Port wird automatisch gesucht (Espressif-USB sowie CH34x-, CP210x- und "
            f"FTDI-Wandler). Bei mehreren Geräten den Port unter <i>Einstellungen › Datenquelle</i> eintragen "
            f"(macOS z. B. {C('/dev/cu.usbmodem…')}). Der Browser-Viewer von ESP-WebSDR darf nicht gleichzeitig "
            "verbunden sein, sonst meldet die Software „Port … ist belegt“."),
          P("<b>Nur Empfang – mit Einschränkung:</b> Der Störsucher schickt dem ESP32 ausschließlich Abfrage- und "
            "Abstimmbefehle; alle anderen werden vor dem Senden abgewiesen. Laut Firmware-Dokumentation kann die "
            "interne Funkkalibrierung des Chips beim Start und im Hintergrund kurz senden. Der ESP32-C5 ist also "
            "nicht vollständig funkstill. Darauf hat diese Software keinen Einfluss.", note),
          H2("Unterschiede zum HackRF"),
          *B(["<b>Messweise:</b> Standard 80 MS/s mit automatisch passender analoger Bandbreite (48 MHz), nutzbar "
              "ca. 43 MHz je Ausschnitt. 2,4 GHz braucht 3, 13 cm 4, 6 cm 6 und 5 GHz 22 Abstimmschritte (ca. 0,1 s "
              "bzw. 1,3 s je Durchlauf).",
              "<b>Momentaufnahmen:</b> Sehr kurze Pulse werden eher verpasst; der Detektor „Spitzenwert“ hilft.",
              "<b>Empfangsbereich:</b> laut Hersteller getestet 2200–2650 MHz und 5180–5800 MHz; darüber ungewiss.",
              "<b>Abstimmfrequenz:</b> Um jede Abstimmfrequenz liegt ein Rest des Chips; er wird ausgeblendet und "
              "aus den Nachbarn ergänzt. Die Abstimmfrequenzen wechseln je Durchlauf, sodass jede Frequenz "
              "gemessen wird.",
              "<b>Spiegel:</b> Sehr starke Signale können schwach gespiegelt um die Abstimmfrequenz erscheinen "
              "(Spiegelabstand ca. 27–29 dB).",
              "<b>Verstärkung</b> fest (Stufe der Chip-Tabelle, kein dB; −1 = Mitte), damit die Pegel über Tage "
              "vergleichbar bleiben.",
              "<b>Pegel</b> nicht mit dem HackRF vergleichbar; jedes Gerät hat eine eigene Grundlinie.",
              "<b>Nicht neben einem laufenden HackRF betreiben:</b> Der HackRF strahlt beim Empfang seinen "
              "Oszillator schwach ab; der ESP32 daneben zeigt dann schmale Scheinsignale."]),
          PageBreak()]

# 10 ---------------------------------------------------------------------------------------------
story += [H1("10 Einstellungen"),
          P("Änderungen werden mit „Speichern“ übernommen und in der Konfigurationsdatei gesichert; "
            "„Verwerfen“ lädt den gespeicherten Stand neu."),
          TAB([["Bereich", "Inhalt"],
               ["Empfang", "Band oder eigener Bereich, Bin-Breite; HackRF: LNA, VGA, Vorverstärker (mit Warnung); "
                           "ESP32: Verstärkungsstufe. Antennenspeisung immer aus."],
               ["Anzeige", "Mittelung, Bildrate, Wasserfall-Zeitraum und Farbskala, Kalibrier-Offset, Farbschema."],
               ["Datenquelle", "HackRF, ESP32-C5, Simulator oder Aufzeichnung; Pfad zu hackrf_sweep, "
                               "Seriennummer; ESP32: Port, Abtastrate, FFT-Größe, Bandbreite, Messdauer, Detektor."],
               ["Überwachung", "Ein/aus, Lernphase, Zeitfenster und Perzentil der Grundlinie, Schwelle, "
                               "Mindestdauer, Hysterese, Lückentoleranz, Zusammenfassen, Ausschlussbereiche."],
               ["Speicherung", "Aufbewahrung, Höchstzahl Ereignisse, Schreibintervall, Rohdaten-Ringpuffer "
                               "(„Rohdaten herunterladen“)."],
               ["Netzwerk & Zugang", "Erreichbar für (nur dieser Rechner / Heimnetz), Port, Passwort, API-Token, "
                                     "„Programm neu starten“."],
               ["System", "Systeminfo, Cookie löschen, Programm beenden."]],
              [32 * mm, W - 32 * mm]),
          Spacer(1, 6),
          P(f"Alle Werte stehen in {C('stoersucher.toml')}; eine Vorlage mit allen Schlüsseln liegt in "
            f"{C('stoersucher.example.toml')}, die Beschreibung in {C('docs/konfiguration.md')}."),
          H1("11 Zugriff im Heimnetz und Zugangsschutz"),
          P(f"Standardmäßig ist die Oberfläche nur auf dem eigenen Rechner erreichbar ({C('http://localhost:8240/')}). "
            "Für den Zugriff vom Smartphone <i>Einstellungen › Netzwerk & Zugang › Erreichbar für: Heimnetz</i> "
            "wählen, speichern und „Programm neu starten“. Beim Start nennt das Programm die Adressen im Heimnetz."),
          *B(["<b>Passwort</b> setzen (dringend empfohlen im Netzwerkbetrieb). Die Anmeldung gilt 30 Tage; eine "
              "Änderung meldet alle anderen Geräte ab. Ohne Oberfläche: "
              f"{C('python -m stoersucher --config stoersucher.toml passwort')}.",
              "<b>API-Token</b> für Skripte (wird nur einmal angezeigt): Header "
              f"{C('Authorization: Bearer &lt;token&gt;')}.",
              "Gespeichert werden nur Hashes. Nach 5 Fehlversuchen in 5 Minuten wird 60 s gesperrt; ändernde "
              "Anfragen fremder Webseiten werden abgewiesen.",
              "Die Verbindung ist unverschlüsselt (HTTP) und für das Heimnetz gedacht. Den Port nicht im Router "
              "freigeben."]),
          PageBreak()]

# 12 ---------------------------------------------------------------------------------------------
story += [H1("12 Betrieb als Dienst (Raspberry Pi)"),
          P("Für die Überwachung rund um die Uhr läuft das Programm als systemd-Dienst: Start beim Booten, "
            "Neustart bei Fehlern, Watchdog gegen Hänger. Ein abgezogener HackRF wird selbst erkannt."),
          CODE("git clone https://github.com/sjunger/2g4-Monitor.git stoersucher\ncd stoersucher\n"
               "sudo deploy/install.sh --netzwerk"),
          P(f"Ohne {C('--netzwerk')} ist die Oberfläche nur lokal erreichbar; {C('--dry-run')} zeigt nur an, was "
            "geschehen würde. Ein erneuter Aufruf aktualisiert Programm und Dienst; Konfiguration und Daten "
            "bleiben. Danach ein Passwort setzen und den Dienst neu starten."),
          TAB([["Aufgabe", "Befehl"],
               ["Status", C("systemctl status stoersucher")],
               ["Protokoll live", C("journalctl -u stoersucher -f")],
               ["Neu starten", C("sudo systemctl restart stoersucher")],
               ["Anhalten / Starten", C("sudo systemctl stop|start stoersucher")],
               ["Entfernen", C("sudo deploy/uninstall.sh") + " (mit " + C("--alles") + " auch Daten)"]],
              [36 * mm, W - 36 * mm]),
          Spacer(1, 5),
          P(f"Ablage: Programm {C('/opt/stoersucher')}, Konfiguration {C('/etc/stoersucher/stoersucher.toml')}, "
            f"Daten {C('/var/lib/stoersucher')}, Protokolle {C('/var/log/stoersucher')}.", small),
          H1("13 Daten und Speicherung"),
          *B([f"<b>Datenbank</b> {C('data/stoersucher.db')} (SQLite): Ereignisse mit Spektrum-Schnappschuss und "
              "eine verdichtete Historie (je Minute Maximum und Mittelwert je Frequenz). 30 Tage belegen je nach "
              "Band etwa 40–70 MB.",
              "<b>Aufbewahrung</b> standardmäßig 30 Tage; Älteres wird beim Start und alle 6 Stunden gelöscht.",
              "<b>Grundlinien</b> je Band und Gerät als Dateien in " + C("data/") + ".",
              "<b>Schonender Schreibbetrieb</b> für SD-Karten: Historie gebündelt alle 5 Minuten.",
              "<b>Rohdaten</b> werden standardmäßig nicht gespeichert; optional ein Ringpuffer im Arbeitsspeicher.",
              f"<b>Sicherung</b> bei laufendem Programm: {SQL_BAK}.",
              f"<b>Protokolle</b> in {C('logs/stoersucher.log')} (rotierend)."]),
          PageBreak()]

# 14 ---------------------------------------------------------------------------------------------
fehler = [
    ["Meldung / Beobachtung", "Ursache und Abhilfe"],
    ["„Kein HackRF gefunden“", f"Gerät nicht angesteckt oder Kabel defekt; {C('hackrf_info')} prüfen. Die Software "
                               "verbindet automatisch neu."],
    ["„Kein Zugriff auf den HackRF“", "Ein anderes Programm nutzt das Gerät, oder es fehlen Rechte (Linux)."],
    ["„USB-Fehler“", "Wackelkontakt, USB-Hub ohne eigene Stromversorgung, zu langes Kabel."],
    ["„Keine Daten von hackrf_sweep“", "Gerät hängt: abziehen und wieder anstecken. Die Software startet neu."],
    ["„Server getrennt“", "Programm läuft nicht mehr oder Netzwerk unterbrochen. Die Oberfläche verbindet neu."],
    ["Symbol startet nicht", "Eine frühere Instanz hängt; das Symbol erkennt das und startet neu (ca. 10 s). "
                             "Notfalls „Python“ in der Aktivitätsanzeige beenden und HackRF kurz abziehen."],
    ["Port 8240 belegt", f"Läuft schon eine Instanz? Sonst anderen Port mit {C('--port')} wählen."],
    ["Sehr viele Ereignisse bei WLAN", "Normaler WLAN-Verkehr bei hoher Last: eigenes WLAN ausschließen, "
                                       "ggf. Schwelle erhöhen."],
    ["Störer wird nicht erkannt", "Lief er während der Lernphase? Dann bei ausgeschaltetem Störer „Grundlinie neu "
                                  "lernen“. Bei häufigen Störern das Perzentil senken (z. B. 30 %). Auch den Kasten "
                                  "„Dauerbelegungen“ prüfen."],
    ["Smartphone erreicht die Oberfläche nicht", "Heimnetz eingestellt und neu gestartet? Gleiches WLAN (Gast-WLAN "
                                                 "trennt Geräte)? Firewall des Rechners prüfen."],
    ["Passwort vergessen", f"{C('python -m stoersucher --config … passwort')} setzt ein neues; dann neu starten."],
    ["„Port … ist belegt“ (ESP32)", "ESP-WebSDR im Browser oder ein serieller Monitor hält den Port: dort trennen."],
    ["„Keine Antwort vom ESP32“", "ESP-SDR-Firmware fehlt, falscher Port oder Board im Bootloader (RESET drücken)."],
    ["„Firmware zu alt“ (ESP32)", "Aktuelle ESP-SDR-Firmware mit dem Installer aufspielen."],
    ["Schmale Spitzenpaare beim ESP32", "Nur wenn ein HackRF daneben läuft: dessen Oszillator strahlt schwach ab. "
                                        "Geräte nicht gleichzeitig nebeneinander betreiben."],
    ["Dienst startet nicht (Pi)", f"{C('journalctl -u stoersucher -n 50')} zeigt die Ursache."],
]
story += [H1("14 Fehlerbehebung"), TAB(fehler, [52 * mm, W - 52 * mm]), PageBreak()]

# 15 ---------------------------------------------------------------------------------------------
story += [H1("15 Anhang"),
          H2("Wichtige Konfigurationswerte"),
          TAB([["Schlüssel", "Standard", "Bedeutung"],
               [C("source.type"), "hackrf", "hackrf, esp32, simulator oder replay"],
               [C("sweep.band"), "2g4", "2g4, 5g, 13cm, 6cm oder eigen"],
               [C("sweep.lna_gain_db / vga_gain_db"), "16 / 20", "HackRF-Verstärkung (0–40 in 8er, 0–62 in 2er "
                                                                 "Schritten)"],
               [C("sweep.amp_enable"), "false", "Vorverstärker HackRF (max. −5 dBm Eingang)"],
               [C("esp32.port"), "leer", "serieller Port, leer = automatisch suchen"],
               [C("esp32.sample_rate_mhz"), "80", "Abtastrate je Ausschnitt (empfohlen 80)"],
               [C("esp32.bandwidth_mhz"), "0", "analoge Bandbreite, 0 = automatisch"],
               [C("esp32.gain_index"), "−1", "Verstärkungsstufe, −1 = Mitte"],
               [C("esp32.detector"), "mittel", "mittel oder max (fängt kurze Pulse besser)"],
               [C("monitor.learning_minutes"), "10", "Lernphase in Minuten"],
               [C("monitor.threshold_db / min_duration_s"), "10 / 2", "Ereignis: X dB über Grundlinie für T s"],
               [C("monitor.occupancy_threshold_db"), "6", "Schwelle für Dauerbelegungen"],
               [C("storage.retention_days"), "30", "Aufbewahrung in Tagen"],
               [C("web.host / web.port"), "127.0.0.1 / 8240", "0.0.0.0 = im Heimnetz erreichbar"]],
              [62 * mm, 26 * mm, W - 88 * mm]),
          H2("Weitere Dokumentation"),
          *B([f"{C('docs/konfiguration.md')} – alle Konfigurationsschlüssel",
              f"{C('docs/api.md')} – REST-API und WebSocket für eigene Skripte",
              f"{C('docs/architektur.md')} – Aufbau und Erweiterungspunkte (Quellen, Detektoren, Raster)",
              f"{C('CHANGELOG.md')} – Änderungen je Version"]),
          H2("Lizenz"),
          P("GNU General Public License, Version 3 oder später (GPL-3.0-or-later). Die Quelle „esp32“ setzt das "
            "dokumentierte serielle Protokoll der ESP-SDR-Firmware (ESPARGOS, GPL-3.0) eigenständig um. "
            "Quelltext: github.com/sjunger/2g4-Monitor"),
          ]

doc = Doc(OUT)
doc.multiBuild(story)
print("ok", OUT)
