#!/usr/bin/env python3
# KI-Ping-Methode © Jan Kipping. Lizenziert. Die Lizenzprüfung in dieser Datei darf nicht entfernt, verändert
# oder umgangen werden. Bedingungen: https://lizenz.kipp.ing/bedingungen
# Herkunft: ki-ping-schulung methode/paket/ki-ping/.claude/hooks/ki-ping.py (889a6b9, 4c6fd7f), erweitert um ki-ping-lizenz spec/04, 05.
"""Hooks der KI-Ping-Methode (Spec 006 §2).

SessionStart (startup, clear, compact): gibt der Sitzung Phase aus ki-ping.md und docs/handover.md.
SubagentStart: gibt jedem Subagenten den Aufwand mit (§2.8).
UserPromptSubmit: voll nur, wenn sich Phase, nächster Schritt oder Aufwand geändert haben, sonst eine Zeile.
  Der Aufwand (Spec 006 §2.8) und die Erfahrung (§2.11) kommen jedes Mal mit.
  Offenes Repository, offenes Spezifikationsverfahren und fälliges Review werden jedes Mal genannt.
PreToolUse (Write, Edit, MultiEdit): der Mensch entscheidet bei
  - Phasenwechsel ohne Repository auf einem Server (auch struktur → konzept),
  - AGENTS.md (AGENTS.md Zeile 5),
  - Phasenwechsel in ki-ping.md (außer struktur → konzept, spezifikation ⇄ umsetzung),
    neues spec-verfahren, neu gesetztes „freigegeben“/„approved“,
  - Code in work/ vor der Phase spezifikation, in proto/ vor erkundung (Nachfrage, M2, M5).
  Idee oder Konzept nach dem Konzept geändert: einmal je Sitzung Hinweis auf Rücksprung (§2.10).
  Neue Testdatei: nur ein Hinweis mit dem Aufwand, in proto/: Prototyp ohne Tests. Keine Nachfrage.

Lizenz (ki-ping-lizenz spec/04, 05): liegt in ~/.config/ki-ping/hook/. Aufruf
  ki-ping.py --werkzeug <name> [--start]   Ereignis-JSON auf stdin, nur mit --start ins Netz
  ki-ping.py einrichten [--agents-md]      AGENTS.md und ki-ping.md ins Projekt (spec/03)
  ki-ping.py aktualisieren                 angebotene Methoden-Fassung aus neu/ installieren (spec/04)
Prüfen und Übernehmen von Paketen (spec/05) nutzt auch install.py.
"""
import datetime
import hashlib
import http.client
import io
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
import urllib.request
from pathlib import Path, PurePosixPath

ROOT = Path(os.environ.get("CLAUDE_PROJECT_DIR", ".")).resolve()
KONFIG = Path.home() / ".config" / "ki-ping"
SKILLS = Path.home() / ".agents" / "skills" / "ki-ping"
FRIST = 2.5  # Sekunden für Melden und Holen, spec/04 erlaubt 3, Rest für Start und Ausgabe
WERKZEUG = "claude"
EREIGNIS = ""
STAND = ROOT / "ki-ping.md"
VOR_SPEC = {"setup", "struktur", "konzept", "erkundung"}
VOR_PROTO = {"setup", "struktur", "konzept"}
KONZEPT = {"docs/idee.md", "docs/konzept.md"}
NACH_KONZEPT = {"spezifikation", "umsetzung", "abnahme"}
# Übergänge ohne Ja des Menschen (Jan, 2026-12-22; spezifikation ⇄ umsetzung frei, Spec 006 §6.12).
AUTOMATISCH = {("struktur", "konzept"), ("spezifikation", "umsetzung"), ("umsetzung", "spezifikation")}


def lesen():
    try:
        return STAND.read_text(encoding="utf-8")
    except OSError:
        return ""


def stand():
    text = lesen()
    phase = re.search(r"^phase:\s*(\S+)", text, re.MULTILINE)
    nxt = re.search(r"^next:\s*(.+)$", text, re.MULTILINE)
    return (phase.group(1) if phase else None), (nxt.group(1).strip() if nxt else None)


def aufwand():
    m = re.search(r"^aufwand:\s*(.*)$", lesen(), re.MULTILINE)
    return m.group(1).strip() if m and m.group(1).strip() else "offen"


def erklaeren():
    """Spec 006 §2.11: wie viel Warum der Mensch braucht."""
    m = re.search(r"^erfahrung:\s*(\S*)", lesen(), re.MULTILINE)
    stufe = m.group(1) if m and m.group(1) and m.group(1) != "offen" else None
    if not stufe:
        return " Erfahrung offen: fragen, experte, erfahren oder unerfahren (Skill, Erklären)."
    return f" Erfahrung {stufe}: methodische Schritte mit Warum erklären (Skill, Erklären)."


# Abschluss nach jedem Schritt (Spec 006 §2.9): geänderte Zeilen in work/ seit dem letzten Review.
REVIEW_ANBIETEN, REVIEW_JETZT = 1000, 2000
LEERER_BAUM = "4b825dc642cb6eb9a060e54bf8d69288fbee4904"


def review_hinweis(phase):
    if phase not in {"spezifikation", "umsetzung"} or not (ROOT / "work").is_dir():
        return ""
    m = re.search(r"^review:\s*(\S*)", lesen(), re.MULTILINE)
    basis = m.group(1) if m and m.group(1) and m.group(1) != "offen" else LEERER_BAUM
    try:
        r = subprocess.run(["git", "-C", str(ROOT), "diff", "--numstat", basis, "--", "work"],
                           check=False, capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.SubprocessError):
        return ""
    if r.returncode != 0:
        return f" review: {basis} ist kein Commit, berichtigen."
    zeilen = sum(int(a) + int(d) for a, d, _ in (l.split("\t", 2) for l in r.stdout.splitlines())
                 if a.isdigit() and d.isdigit())
    if zeilen >= REVIEW_JETZT:
        return (f" Seit dem letzten Review {zeilen} Zeilen in work/ geändert. Die Methode sagt: Jetzt "
                "Review und Doku, bevor weitergebaut wird (Skill, Abschluss).")
    if zeilen >= REVIEW_ANBIETEN:
        return f" Seit dem letzten Review {zeilen} Zeilen in work/ geändert: Review und Doku anbieten (Skill, Abschluss)."
    return ""


# Stand schlank halten (Jan, 2026-12-30): nur Werte, kein Warum, kein Verlauf.
STAND_ZEILEN, NEXT_ZEICHEN = 25, 120


def stand_zu_lang(nxt):
    zeilen = len(lesen().splitlines())
    if zeilen > STAND_ZEILEN or (nxt and len(nxt) > NEXT_ZEICHEN):
        return (f" ki-ping.md hat {zeilen} Zeilen, next: {len(nxt or '')} Zeichen: kürzen, nur Werte, "
                "Warum in den Ledger, Übergabe in docs/handover.md (Skill, Stand ablegen).")
    return ""


def ohne_remote():
    try:
        r = subprocess.run(["git", "-C", str(ROOT), "remote"], check=False, capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.SubprocessError):
        return " Kein Git gefunden."
    if r.returncode != 0:
        return " Noch kein Git-Repository: anlegen."
    if not r.stdout.strip():
        return " Kein Repository auf einem Server: Pflicht, ansprechen (Skill, Repository)."
    return ""


def verfahren_offen(phase):
    if phase not in {"spezifikation", "umsetzung"}:
        return ""
    m = re.search(r"^spec-verfahren:\s*(.*)$", lesen(), re.MULTILINE)
    if m and m.group(1).strip() and not m.group(1).strip().startswith("offen"):
        return ""
    return " Spezifikationsverfahren offen: vorschlagen, mit Folgen, der Mensch legt fest."


def mass(auf):
    """Spec 006 §2.8: Verbot mit Namen wirkt, ein Motto nicht (arXiv 2612.04613)."""
    return (f"Aufwand {auf}: Nur was Spec oder Mensch verlangen. Keine zusätzlichen Tests, Prüfungen, "
            "Fehlerbehandlung, Doku oder Umbauten, Ideen dafür höchstens als eine Zeile am Ende. "
            "Getestet wird, was Testkonzept und Spec nennen.")


def out(event, **fields):
    """Kontext einspielen je Werkzeug (docs/erkundung.md, Agentenwerkzeuge)."""
    if WERKZEUG == "cursor":
        daten = {"additional_context": fields.get("additionalContext", "")}
    elif WERKZEUG == "copilot":
        daten = {"additionalContext": fields.get("additionalContext", "")}
    else:
        daten = {"hookSpecificOutput": {"hookEventName": EREIGNIS or event, **fields}}
    print(json.dumps(daten, ensure_ascii=False))


def neuer_text(tool, inp):
    if tool == "Write":
        return inp.get("content", "")
    if tool == "Edit":
        return inp.get("new_string", "")
    if tool == "MultiEdit":
        return "\n".join(e.get("new_string", "") for e in inp.get("edits", []))
    return ""


TESTDATEI = re.compile(r"(^|/)(tests?/|test_[^/]*$|[^/]*_test\.[^/]*$|[^/]*\.(test|spec)\.[^/]*$)")
FREIGABE = re.compile(r"(?<!nicht )(?<!not )\b(freigegeben|approved)\b", re.IGNORECASE)


def freigaben(text):
    return len(FREIGABE.findall(text))


def vorher(tool, inp, p):
    """Text, den das Werkzeug ersetzt: bei Edit old_string, bei Write die bisherige Datei."""
    if tool == "Edit":
        return inp.get("old_string", "")
    if tool == "MultiEdit":
        return "\n".join(e.get("old_string", "") for e in inp.get("edits", []))
    try:
        return p.read_text(encoding="utf-8")
    except OSError:
        return ""


def frage(grund):
    out("PreToolUse", permissionDecision="ask", permissionDecisionReason=f"KI Ping: {grund}")


# ---- Lizenz: Melden, Holen, Prüfen, Übernehmen (ki-ping-lizenz spec/04, 05) ----


def json_lesen(p):
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def installiert(art):
    """Installierte Fassung aus MANIFEST.json, 0 ohne Paket."""
    return json_lesen(KONFIG / art / "MANIFEST.json").get("fassung", 0)


def hashen(salt, wert):
    return hashlib.sha256((salt + wert).encode()).hexdigest()


def projekt_id():
    """Hash des ersten Commits, bei mehreren der kleinste, ohne Commit leer (spec/README)."""
    try:
        r = subprocess.run(["git", "-C", str(ROOT), "rev-list", "--max-parents=0", "HEAD"],
                           check=False, capture_output=True, text=True, timeout=FRIST)
    except (OSError, subprocess.SubprocessError):
        return ""
    ids = r.stdout.split() if r.returncode == 0 else []
    return min(ids) if ids else ""


def anfrage(server, pfad, schluessel=None, daten=None, bis=None):
    """HTTP an den Lizenzdienst, Schlüssel nur im Header (spec/01). Gibt die Bytes der Antwort."""
    kopf = {"Authorization": f"Bearer {schluessel}"} if schluessel else {}
    body = None
    if daten is not None:
        body = json.dumps(daten).encode()
        kopf["Content-Type"] = "application/json"
    frist = max(0.1, bis - time.monotonic()) if bis else 30
    req = urllib.request.Request(server.rstrip("/") + pfad, data=body, headers=kopf)
    with urllib.request.urlopen(req, timeout=frist) as r:
        return r.read()


def holen(lizenz, erg, bis=None, projekt=None, anbieten=False):
    """Melden (L4), dann neuere Pakete laden, erst hook, dann methode. Füllt erg nach und nach.
    anbieten (Hook): methode nur bei informieren und wenn die Fassung nicht schon in neu/ liegt (D35)."""
    server, schluessel, salt = lizenz["server"], lizenz["schluessel"], lizenz["salt"]
    pid = projekt_id() if projekt is None else projekt
    meldung = {"projekt": hashen(salt, pid) if pid else "", "geraet": hashen(salt, lizenz["geraet"]),
               "hook": installiert("hook"), "methode": installiert("methode")}
    antwort = json.loads(anfrage(server, "/api/melden", schluessel, meldung, bis))
    if not isinstance(antwort, dict):
        raise Abgelehnt("Antwort ist kein Objekt")
    erg["antwort"] = antwort
    for art in ("hook", "methode"):
        n = antwort.get(art)
        if isinstance(n, int) and n > installiert(art):
            if anbieten and art == "methode" and (lizenz.get("informieren", True) is False or n == angeboten()[0]):
                continue
            paket = anfrage(server, f"/api/paket/{art}/{n}", schluessel, bis=bis)
            sig = anfrage(server, f"/api/paket/{art}/{n}.sig", schluessel, bis=bis)
            erg[art] = (n, paket, sig)


class Abgelehnt(Exception):
    pass


# Was beim Holen, Prüfen oder Übernehmen schiefgehen kann: dann bleibt die installierte Fassung.
FEHLER = (Abgelehnt, OSError, ValueError, KeyError, AttributeError, TypeError, tarfile.TarError,
          http.client.HTTPException)


def pruefen(art, fassung, paket, sig):
    """Die vier Prüfungen aus spec/05, dann entpacken in ein Temp-Verzeichnis unter KONFIG. Gibt es zurück."""
    KONFIG.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=KONFIG) as t:
        sigdatei = Path(t) / "sig"
        sigdatei.write_bytes(sig)
        r = subprocess.run(["ssh-keygen", "-Y", "verify", "-f", str(KONFIG / "allowed_signers"), "-I", "ki-ping",
                            "-n", f"ki-ping-{art}", "-s", str(sigdatei)], input=paket, check=False, capture_output=True)
    if r.returncode != 0:
        raise Abgelehnt("Signatur")
    with tarfile.open(fileobj=io.BytesIO(paket), mode="r:gz") as tar:
        teile = [(os.path.normpath(m.name), m) for m in tar.getmembers()]
        manifest = [m for name, m in teile if name == "MANIFEST.json"]
        if len(manifest) != 1:
            raise Abgelehnt("MANIFEST.json")
        m = json.load(tar.extractfile(manifest[0]))
        if m.get("art") != art or m.get("fassung") != fassung:
            raise Abgelehnt("MANIFEST.json")
        if fassung <= installiert(art):
            raise Abgelehnt("Fassung")
        if len({name for name, _ in teile}) != len(teile):
            raise Abgelehnt("Pfad doppelt")
        for _, t in teile:
            if t.name.startswith("/") or ".." in PurePosixPath(t.name).parts or not (t.isfile() or t.isdir()):
                raise Abgelehnt(f"Pfad {t.name}")
        neu = Path(tempfile.mkdtemp(dir=KONFIG, prefix=f".{art}-"))
        try:
            for name, t in teile:
                ziel = neu / name
                if t.isdir():
                    ziel.mkdir(parents=True, exist_ok=True)
                    continue
                ziel.parent.mkdir(parents=True, exist_ok=True)
                ziel.write_bytes(tar.extractfile(t).read())
                ziel.chmod(0o755 if t.mode & 0o111 else 0o644)
            if art == "methode" and not (neu / "skills" / "ki-ping").is_dir():
                raise Abgelehnt("skills/ki-ping fehlt")
        except BaseException:
            aufraeumen(neu)
            raise
    return neu


def tauschen(neu, ziel):
    """Ersetzt ziel per Umbenennen durch neu (gleiches Dateisystem)."""
    alt = None
    if ziel.exists() or ziel.is_symlink():
        alt = ziel.with_name(f".{ziel.name}-alt-{secrets.token_hex(4)}")
        os.rename(ziel, alt)
    os.rename(neu, ziel)
    if alt is not None:
        if alt.is_symlink():
            alt.unlink()
        else:
            shutil.rmtree(alt)


def ersetzen(art, neu):
    """Geprüftes Paket übernehmen: hook bringt allowed_signers mit (R8), methode die Skills (spec/04)."""
    ziel = KONFIG / art
    if art == "hook" and (neu / "allowed_signers").is_file():
        tmp = KONFIG / f".allowed_signers-{secrets.token_hex(4)}"
        shutil.copyfile(neu / "allowed_signers", tmp)
        tauschen(neu, ziel)
        os.replace(tmp, KONFIG / "allowed_signers")
    elif art == "methode":
        SKILLS.parent.mkdir(parents=True, exist_ok=True)
        tmp = SKILLS.parent / f".ki-ping-{secrets.token_hex(4)}"
        shutil.copytree(neu / "skills" / "ki-ping", tmp)
        name = " ".join("".join(z if z.isprintable() else " " for z in str(json_lesen(KONFIG / "lizenz.json").get("name", ""))).split())[:100]
        (tmp / "lizenziert-fuer.md").write_text(f"Lizenziert für {name}, siehe LIZENZ.md.\n", encoding="utf-8")
        tauschen(neu, ziel)
        tauschen(tmp, SKILLS)
    else:
        tauschen(neu, ziel)


def aufraeumen(pfad):
    if pfad is not None:
        shutil.rmtree(pfad, ignore_errors=True)


def angeboten():
    """(N, Paketdatei) der Methoden-Fassung in neu/, (0, None) ohne (D35)."""
    for datei in sorted((KONFIG / "neu").glob("methode-*.tar.gz")):
        m = re.fullmatch(r"methode-(\d+)\.tar\.gz", datei.name)
        if m:
            return int(m.group(1)), datei
    return 0, None


def ablegen(n, paket, sig):
    """Geprüfte Bytes vom Server nach neu/, ersetzt den bisherigen Inhalt."""
    tmp = Path(tempfile.mkdtemp(dir=KONFIG, prefix=".neu-"))
    (tmp / f"methode-{n}.tar.gz").write_bytes(paket)
    (tmp / f"methode-{n}.tar.gz.sig").write_bytes(sig)
    tauschen(tmp, KONFIG / "neu")


def neu_leeren():
    for datei in (KONFIG / "neu").glob("*"):
        datei.unlink()


def angebot():
    """Zeile mit dem Angebot, höchstens einmal am Tag, Text nur aus neu.md im geprüften Paket (spec/04, H10)."""
    n, datei = angeboten()
    heute = datetime.date.today().isoformat()
    merk = KONFIG / "neu-gezeigt"
    if n <= installiert("methode") or (merk.read_text(encoding="utf-8").strip() if merk.exists() else "") == heute:
        return ""
    with tarfile.open(datei, mode="r:gz") as tar:
        teil = [m for m in tar.getmembers() if os.path.normpath(m.name) == "neu.md"]
        text = tar.extractfile(teil[0]).read().decode("utf-8") if teil else ""
    merk.write_text(heute + "\n", encoding="utf-8")
    return (f"KI Ping: Neue Fassung {n} der Methode. Neu: {' '.join(text.split())}. Zu einem guten Zeitpunkt "
            "anbieten (Sitzungsbeginn, Phasenende), mit Knöpfen ‚Neue Fassung verwenden‘ und ‚Später‘. "
            "Bei Verwenden: `python3 ~/.config/ki-ping/hook/ki-ping.py aktualisieren`.")


def aktualisieren():
    """Angebotene Fassung aus neu/ noch einmal prüfen und installieren (spec/04, Aktualisieren)."""
    n, datei = angeboten()
    if not n:
        print("Keine neue Fassung der Methode da.")
        return 0
    pfad = None
    try:
        pfad = pruefen("methode", n, datei.read_bytes(), Path(f"{datei}.sig").read_bytes())
        ersetzen("methode", pfad)
    except FEHLER as e:
        aufraeumen(pfad)
        print(f"Fassung {n} besteht die Prüfung nicht ({e}), nichts installiert.")
        return 1
    finally:
        neu_leeren()
    print(f"Fassung {n} installiert, gilt ab der nächsten Sitzung.")
    return 0


def lizenz_zeile():
    """Beim Sitzungsstart: melden, Hook aktualisieren, Methode nach neu/, höchstens zwei Zeilen (spec/04).
    Ohne lizenz.json nichts."""
    lizenz = json_lesen(KONFIG / "lizenz.json")
    if not lizenz:
        return ""
    bis = time.monotonic() + FRIST
    erg = {}

    def lauf():
        try:
            holen(lizenz, erg, bis, anbieten=True)
        except FEHLER:
            return

    t = threading.Thread(target=lauf, daemon=True)
    t.start()
    t.join(max(0, bis - time.monotonic()))
    if t.is_alive() or "antwort" not in erg:
        return ""
    teile = []
    if "hook" in erg:
        n, paket, sig = erg["hook"]
        pfad = None
        try:
            pfad = pruefen("hook", n, paket, sig)
            ersetzen("hook", pfad)
            teile.append(f"aktualisiert auf Hook-Fassung {n}.")
        except FEHLER:
            aufraeumen(pfad)
    if "methode" in erg:
        n, paket, sig = erg["methode"]
        pfad = None
        try:
            pfad = pruefen("methode", n, paket, sig)
            ablegen(n, paket, sig)
        except FEHLER:
            pass
        finally:
            aufraeumen(pfad)
    status = erg["antwort"].get("status")
    if status in ("gesperrt", "abgelaufen"):
        teile.append(f"Lizenz {status}, keine neuen Inhalte, die Methode läuft weiter.")
    zeilen = ["KI Ping: " + " ".join(teile)] if teile else []
    if lizenz.get("informieren", True) is not False:
        try:
            zeilen.append(angebot())
        except FEHLER:
            pass
    return "\n".join(z for z in zeilen if z)


def einrichten(agents_md):
    """Projekt einrichten (spec/03): AGENTS.md und ki-ping.md aus dem Methoden-Paket, nur wenn sie fehlen."""
    root, vorlage = Path.cwd(), KONFIG / "methode"
    ki = root / "ki-ping.md"
    if not ki.exists():
        shutil.copyfile(vorlage / "ki-ping.md", ki)
        print("ki-ping.md angelegt.")
    ag = root / "AGENTS.md"
    if not ag.exists():
        shutil.copyfile(vorlage / "AGENTS.md", ag)
        print("AGENTS.md angelegt.")
    elif agents_md:
        alt = ag.read_text(encoding="utf-8")
        ag.write_text(alt + ("" if alt.endswith("\n") else "\n") + "\n" + (vorlage / "AGENTS.md").read_text(encoding="utf-8"),
                      encoding="utf-8")
        print("Vorlage unten an AGENTS.md angehängt.")
    else:
        print("AGENTS.md gibt es schon und bleibt unverändert. Den Menschen fragen, ob die Vorlage der "
              f"KI-Ping-Methode unten angehängt werden soll. Wenn ja: python3 {KONFIG / 'hook' / 'ki-ping.py'} "
              "einrichten --agents-md")


def main(args):
    global ROOT, STAND, WERKZEUG, EREIGNIS
    data = json.load(sys.stdin)
    if "--werkzeug" in args:
        WERKZEUG = args[args.index("--werkzeug") + 1]
    raeume = data.get("workspace_roots") or [None]
    ROOT = Path(data.get("cwd") or raeume[0] or os.environ.get("CLAUDE_PROJECT_DIR") or ".").resolve()
    STAND = ROOT / "ki-ping.md"
    EREIGNIS = data.get("hook_event_name") or ""
    event = {"BeforeAgent": "UserPromptSubmit", "sessionStart": "SessionStart"}.get(EREIGNIS, EREIGNIS)
    if not event and "--start" in args:  # Copilot schickt keinen Ereignisnamen
        event = "SessionStart"
    zeile = lizenz_zeile() if "--start" in args and event == "SessionStart" else ""
    phase, nxt = stand()

    if event == "SubagentStart":
        auf = aufwand()
        if phase and not auf.startswith("offen"):
            out(event, additionalContext=f"KI Ping, Phase {phase}. " + mass(auf))
        return

    if event in ("SessionStart", "UserPromptSubmit"):
        if not phase:
            if zeile:
                out(event, additionalContext=zeile)
            return
        auf = aufwand()
        offen = (erklaeren() + verfahren_offen(phase) + review_hinweis(phase) + stand_zu_lang(nxt)
                 + ohne_remote())
        if auf.startswith("offen") and phase not in VOR_PROTO:
            offen += " Aufwand offen: einschätzen (Skill, Aufwand)."
        stufe = "" if auf.startswith("offen") else " " + mass(auf)
        datei = f".claude/skills/ki-ping/phasen/{phase}.md"
        if not (ROOT / datei).exists():
            datei = f"~/.agents/skills/ki-ping/phasen/{phase}.md"
            datei = datei if (SKILLS / "phasen" / f"{phase}.md").exists() else "keine Phasendatei"
        merk = Path(tempfile.gettempdir()) / f"ki-ping-{data.get('session_id', 'x')}"
        stand_jetzt = f"{phase}|{nxt}|{auf}"
        if event == "SessionStart":
            try:
                ueb = (ROOT / "docs" / "handover.md").read_text(encoding="utf-8").strip() or "keine"
            except OSError:
                ueb = "keine"
            text = (f"KI-Ping-Methode, Phase: {phase}. Nächster Schritt: {nxt or 'offen'}.\n"
                    f"Übergabe (docs/handover.md):\n{ueb}\n"
                    f"Skill ki-ping, dazu {datei}. Beginne mit einem Satz: wo wir stehen, was wir machen.")
        else:
            try:
                alt = merk.read_text(encoding="utf-8")
            except OSError:
                alt = ""
            if alt == stand_jetzt:
                text = f"KI Ping: {phase}."
            else:
                text = f"KI Ping: Phase {phase}, nächster Schritt: {nxt or 'offen'}. Dazu {datei}."
        try:
            merk.write_text(stand_jetzt, encoding="utf-8")
        except OSError:
            pass
        out(event, additionalContext=text + stufe + offen + (f"\n{zeile}" if zeile else ""))
        return

    if event != "PreToolUse":
        return
    tool = data.get("tool_name", "")
    inp = data.get("tool_input", {})
    pfad = inp.get("file_path")
    if not pfad:
        return
    p = Path(pfad)
    p = (ROOT / p if not p.is_absolute() else p).resolve()
    try:
        rel = p.relative_to(ROOT)
    except ValueError:
        return
    text = neuer_text(tool, inp)

    if rel.as_posix() == "AGENTS.md":
        return frage("AGENTS.md ändert nur der Mensch. Ja?")
    if rel.as_posix() == "ki-ping.md":
        neu = re.search(r"^phase:\s*(\S+)", text, re.MULTILINE)
        wechsel = phase is not None and neu and neu.group(1) != phase
        if wechsel and ohne_remote():
            return frage(f"Phasenwechsel {phase} → {neu.group(1)} ohne Repository auf einem Server. "
                         "Die Methode sagt: erst das Repository. Trotzdem?")
        if wechsel and (phase, neu.group(1)) not in AUTOMATISCH:
            return frage(f"Phasenwechsel {phase} → {neu.group(1)} macht der Mensch. Ja? "
                         "Danach mit /clear frisch weiter, die Übergabe steht in docs/handover.md.")
        sv = re.search(r"^spec-verfahren:\s*(.*)$", text, re.MULTILINE)
        alt = re.search(r"^spec-verfahren:\s*(.*)$", lesen(), re.MULTILINE)
        if (sv and not sv.group(1).strip().startswith("offen")
                and sv.group(1).strip() != (alt.group(1).strip() if alt else "")):
            return frage("Das Spezifikationsverfahren legt der Mensch fest. Sind die Folgen klar? Ja?")
    if freigaben(text) > freigaben(vorher(tool, inp, p)):
        return frage(f"Freigabe in {rel} setzt nur der Mensch. Ja?")
    if rel.as_posix() in KONZEPT and phase in NACH_KONZEPT:
        merk = Path(tempfile.gettempdir()) / f"ki-ping-konzept-{data.get('session_id', 'x')}"
        if not merk.exists():
            try:
                merk.write_text("1", encoding="utf-8")
            except OSError:
                pass
            return out("PreToolUse", additionalContext=f"KI Ping: Änderung an {rel} in Phase {phase}. Nur "
                       "nachziehen, oder eine Grundsatzfrage? Dann Rücksprung vorschlagen: Übergabe, "
                       "phase: konzept, /clear (Skill, Weich lenken).")
    top = rel.parts[0] if rel.parts else ""
    if (top == "work" and phase in VOR_SPEC) or (top == "proto" and phase in VOR_PROTO):
        return frage(f"Phase {phase}: Die Methode sieht noch keinen Code vor ({rel}). Trotzdem?")
    auf = aufwand()
    if tool == "Write" and not p.exists() and TESTDATEI.search(rel.as_posix()) and top == "proto":
        return out("PreToolUse", additionalContext=f"KI Ping: neue Testdatei {rel} im Prototyp. Ein Prototyp ist "
                   "ein Prinzipnachweis: keine Tests, Versuch und Irrtum, bis es läuft.")
    if tool == "Write" and not p.exists() and TESTDATEI.search(rel.as_posix()) and not auf.startswith("offen"):
        out("PreToolUse", additionalContext=f"KI Ping: neue Testdatei {rel}. Steht sie in Testkonzept oder Spec? " + mass(auf))


if __name__ == "__main__":
    if sys.argv[1:2] == ["aktualisieren"]:
        sys.exit(aktualisieren())
    if sys.argv[1:2] == ["einrichten"]:
        einrichten("--agents-md" in sys.argv)
        sys.exit(0)
    try:
        main(sys.argv[1:])
    except Exception as e:  # noqa: BLE001 ein Hook-Fehler darf die Arbeit nicht blockieren
        print(f"ki-ping hook: {e}", file=sys.stderr)
