#!/usr/bin/env python3
"""Installer der KI-Ping-Methode (ki-ping-lizenz spec/03). Aufruf: python3 install.py <code>

Prüfen und Übernehmen der Pakete kommt aus ki-ping.py daneben (spec/05).
"""
import importlib.util
import json
import os
import secrets
import shlex
import shutil
import sys
import urllib.error
from pathlib import Path

HIER = Path(__file__).resolve().parent
_spec = importlib.util.spec_from_file_location("ki_ping", HIER / "ki-ping.py")
kp = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(kp)

HOME = Path.home()
HOOK = kp.KONFIG / "hook" / "ki-ping.py"
MELDET = ("Beim Sitzungsstart meldet der Hook den Lizenzschlüssel, gesalzene Hashes von Projekt und Gerät "
          "und die installierten Fassungen, keine Inhalte und keine Pfade.")


def befehl(werkzeug, start=False):
    return f"python3 {shlex.quote(str(HOOK))} --werkzeug {werkzeug}" + (" --start" if start else "")


def json_schreiben(p, daten):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(daten, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


class Unlesbar(Exception):
    pass


def konfig_lesen(datei):
    """Vorhandene Konfiguration lesen, nicht lesbar: Unlesbar, damit nichts überschrieben wird (I5)."""
    if not datei.exists():
        return {}
    try:
        daten = json.loads(datei.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise Unlesbar(datei) from e
    if not isinstance(daten, dict):
        raise Unlesbar(datei)
    return daten


def gruppen_eintragen(datei, eintraege):
    """Hooks im Format von Claude Code, Codex, Gemini: {hooks: {Ereignis: [{matcher, hooks: [...]}]}}."""
    daten = konfig_lesen(datei)
    hooks = daten.setdefault("hooks", {})
    for ereignis, matcher, cmd in eintraege:
        gruppen = hooks.setdefault(ereignis, [])
        if any(h.get("command") == cmd for g in gruppen for h in g.get("hooks", [])):
            continue
        gruppe = {"matcher": matcher} if matcher else {}
        gruppe["hooks"] = [{"type": "command", "command": cmd}]
        gruppen.append(gruppe)
    return daten


def claude():
    datei = HOME / ".claude" / "settings.json"
    json_schreiben(datei, gruppen_eintragen(datei, [
        ("SessionStart", "startup|clear|compact", befehl("claude", True)),
        ("UserPromptSubmit", None, befehl("claude")),
        ("PreToolUse", "Write|Edit|MultiEdit", befehl("claude")),
        ("SubagentStart", None, befehl("claude")),
    ]))
    link = HOME / ".claude" / "skills" / "ki-ping"
    if not link.is_symlink() and not link.exists():
        link.parent.mkdir(parents=True, exist_ok=True)
        link.symlink_to(kp.SKILLS)


def codex():
    datei = HOME / ".codex" / "hooks.json"
    json_schreiben(datei, gruppen_eintragen(datei, [
        ("SessionStart", None, befehl("codex", True)),
        ("UserPromptSubmit", None, befehl("codex")),
    ]))


def cursor():
    datei = HOME / ".cursor" / "hooks.json"
    daten = konfig_lesen(datei)
    daten.setdefault("version", 1)
    liste = daten.setdefault("hooks", {}).setdefault("sessionStart", [])
    cmd = befehl("cursor", True)
    if not any(e.get("command") == cmd for e in liste):
        liste.append({"command": cmd})
    json_schreiben(datei, daten)


def gemini():
    datei = HOME / ".gemini" / "settings.json"
    daten = gruppen_eintragen(datei, [
        ("SessionStart", None, befehl("gemini", True)),
        ("BeforeAgent", None, befehl("gemini")),
    ])
    kontext = daten.setdefault("context", {})
    namen = kontext.get("fileName", "GEMINI.md")  # ohne Eintrag liest Gemini GEMINI.md
    namen = [namen] if isinstance(namen, str) else list(namen)
    if "AGENTS.md" not in namen:
        namen.append("AGENTS.md")
    kontext["fileName"] = namen
    json_schreiben(datei, daten)


def copilot():
    json_schreiben(HOME / ".copilot" / "hooks" / "ki-ping.json", {"version": 1, "hooks": {
        "sessionStart": [{"type": "command", "bash": befehl("copilot", True)}]}})


WERKZEUGE = [("Claude Code", ".claude", claude), ("Codex CLI", ".codex", codex), ("Cursor", ".cursor", cursor),
             ("Gemini CLI", ".gemini", gemini), ("Copilot", ".copilot", copilot)]


def lizenz_schreiben(lizenz):
    fd = os.open(kp.KONFIG / "lizenz.json", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(lizenz, f, indent=2)
    os.chmod(kp.KONFIG / "lizenz.json", 0o600)


def informieren():
    """Frage nach neuen Methoden-Fassungen (D35)."""
    antwort = input("Möchtest du über neue Fassungen der Methode informiert werden? [J/n] ")
    return antwort.strip().lower() not in ("n", "nein")


def bedingungen(server):
    """Bestätigung der Lizenzbedingungen vor dem Einlösen (D40), ohne Terminal Nein."""
    print(f"Lizenzbedingungen: {server.rstrip('/')}/bedingungen\nDie Methode hilft beim strukturierten Vorgehen, "
          "sie ersetzt aber nicht das Denken. Die Verantwortung für alles, was damit entsteht, bleibt bei dir "
          "(Abschnitt Verantwortung).")
    if not sys.stdin.isatty():
        return False
    return input("Akzeptierst du die Lizenzbedingungen? [ja/N] ").strip().lower() == "ja"


def abbruch(text):
    print(f"Abbruch: {text}")
    return 1


def main(args):
    if len(args) != 1:
        print("Aufruf: python3 install.py <code>")
        return 2
    server = os.environ.get("KI_PING_SERVER", "https://lizenz.kipp.ing")
    print(f"{MELDET} Datenschutzerklärung: {server.rstrip('/')}/datenschutz")
    if not shutil.which("ssh-keygen"):
        return abbruch("ssh-keygen fehlt, damit werden die Pakete geprüft. Bitte OpenSSH installieren, "
                       "der Link bleibt gültig.")
    if not bedingungen(server):
        return abbruch("Lizenzbedingungen nicht akzeptiert (Bestätigung im Terminal nötig), der Link bleibt gültig.")
    try:
        antwort = json.loads(kp.anfrage(server, "/api/einloesen", daten={"code": args[0]}))
    except urllib.error.HTTPError:
        return abbruch("Link ungültig, bitte neuen anfordern.")
    except OSError as e:
        return abbruch(f"Lizenzdienst nicht erreichbar ({e}).")

    kp.KONFIG.mkdir(parents=True, exist_ok=True)
    alt = kp.json_lesen(kp.KONFIG / "lizenz.json")
    lizenz = {"server": server, "schluessel": antwort["schluessel"], "salt": antwort["salt"],
              "name": antwort.get("name", ""),
              "geraet": alt.get("geraet") or secrets.token_hex(16)}
    lizenz_schreiben(lizenz)
    if not (kp.KONFIG / "allowed_signers").exists():
        shutil.copyfile(HIER / "allowed_signers", kp.KONFIG / "allowed_signers")

    erg = {}
    try:
        kp.holen(lizenz, erg, projekt="")
    except kp.FEHLER as e:
        return abbruch(f"Pakete nicht geladen ({e}). Nichts installiert.")
    neu = {}
    for art in ("hook", "methode"):
        if art not in erg:
            continue
        try:
            neu[art] = kp.pruefen(art, *erg[art])
        except kp.FEHLER as e:
            for pfad in neu.values():
                kp.aufraeumen(pfad)
            return abbruch(f"Paket {art} besteht die Prüfung nicht ({e}). Nichts installiert.")
    for art, pfad in neu.items():
        kp.ersetzen(art, pfad)

    eingetragen = []
    for name, ordner, eintragen in WERKZEUGE:
        if (HOME / ordner).is_dir():
            try:
                eintragen()
            except Unlesbar as e:
                print(f"{name} übersprungen: {e.args[0]} ist kein lesbares JSON, bitte von Hand prüfen.")
                continue
            eingetragen.append(name)
    lizenz["informieren"] = informieren()
    lizenz_schreiben(lizenz)
    print(f"Installiert: Hook Fassung {kp.installiert('hook')}, Methode Fassung {kp.installiert('methode')}. "
          f"Hook eingetragen für: {', '.join(eingetragen) or 'kein Werkzeug gefunden'}.")
    print("Im Projekt dem Agenten sagen: „Richte die KI-Ping-Methode ein.“")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
