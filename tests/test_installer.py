"""Installer und Projekt einrichten: spec/03-installer.md, I1–I11."""
import json
import os
import re
import stat

import pytest
from helfer import (lizenziert, 
    ALT_PAKET,
    SKILLS,
    VORLAGEN,
    WERKZEUGE,
    abbild,
    dateien_unter,
    ki_ping_befehle,
    tar_dateien,
    unter_schluessel,
)


def bereit(u, *werkzeuge):
    for w in werkzeuge:
        u.werkzeug_anlegen(w)
    hook, _ = u.veroeffentlichen("hook", 1)
    methode, _ = u.veroeffentlichen("methode", 1)
    return hook, methode


def test_I1_installation(u):
    hook, methode = bereit(u, "claude")
    r = u.installieren(u.stub.code())
    assert r.returncode == 0, r.stdout + r.stderr
    assert re.search(r"meld", r.stdout + r.stderr, re.IGNORECASE), "Ausgabe nennt nicht, was gemeldet wird"
    assert stat.S_IMODE(u.lizenz_json.stat().st_mode) == 0o600
    werte = list(u.lizenz().values())
    assert u.stub.url in werte and u.stub.salt in werte and u.stub.schluessel[0] in werte
    u.geraete_id()
    assert (u.konfig / "allowed_signers").read_bytes() == u.keys["ki-ping"][1]
    assert dateien_unter(u.konfig / "hook") == tar_dateien(hook)
    assert dateien_unter(u.konfig / "methode") == tar_dateien(methode)
    skills = {n[len(SKILLS) + 1:]: b for n, b in tar_dateien(methode).items() if n.startswith(SKILLS + "/")}
    assert dateien_unter(u.skills) == {**skills, **lizenziert(u)}
    link = u.home / ".claude" / "skills" / "ki-ping"
    assert link.is_symlink() and link.resolve() == u.skills.resolve()


def test_I2_code_ungueltig(u):
    bereit(u, "claude")
    vorher = abbild(u.home)
    r = u.installieren("unbekannt")
    assert r.returncode != 0
    assert (r.stdout + r.stderr).strip()
    assert abbild(u.home) == vorher


def test_I3_ohne_ssh_keygen(u):
    bereit(u, "claude")
    code = u.stub.code()
    vorher = abbild(u.home)
    r = u.installieren(code, env=u.ohne_ssh_keygen())
    assert r.returncode != 0
    assert abbild(u.home) == vorher
    assert not u.stub.api("/api/einloesen")
    assert u.stub.codes[code] is False


@pytest.mark.parametrize("art", ["hook", "methode"])
def test_I4_paket_nicht_geprueft(u, art):
    bereit(u, "claude")
    einstellung = u.werkzeug_konfig("claude")
    einstellung.write_text('{"permissions": {"allow": ["Bash(ls)"]}}\n')
    paket = u.paket(art, 1)
    u.stub.veroeffentlichen(art, 1, paket, u.signieren(paket, art, "fremd"))
    r = u.installieren(u.stub.code())
    assert r.returncode != 0
    for a in ("hook", "methode"):
        assert not dateien_unter(u.konfig / a)
    assert not u.skills.exists()
    assert u.lizenz_json.exists()
    assert (u.konfig / "allowed_signers").read_bytes() == u.keys["ki-ping"][1]
    assert einstellung.read_text() == '{"permissions": {"allow": ["Bash(ls)"]}}\n'


# Fremde Einträge je Werkzeug (Format nach docs/erkundung.md, Quellen dort).
FREMD = {
    "claude": {"permissions": {"allow": ["Bash(ls)"]},
               "hooks": {"SessionStart": [{"hooks": [{"type": "command", "command": "echo fremd"}]}]}},
    "codex": {"hooks": {"SessionStart": [{"hooks": [{"type": "command", "command": "echo fremd"}]}]}},
    "cursor": {"version": 1, "hooks": {"sessionStart": [{"command": "echo fremd"}]}},
    "gemini": {"theme": "Default",
               "hooks": {"SessionStart": [{"hooks": [{"type": "command", "command": "echo fremd"}]}]}},
}


def eintraege_pruefen(u, name):
    _, _, ereignisse, start = WERKZEUGE[name]
    daten = json.loads(u.werkzeug_konfig(name).read_text())
    for ev in ereignisse:
        befehle = ki_ping_befehle(daten, ev)
        assert len(befehle) == 1, f"{name} {ev}: {befehle}"
        assert "--werkzeug" in befehle[0]
        assert ("--start" in befehle[0]) == (ev == start), f"{name} {ev}: {befehle[0]}"
    return daten


@pytest.mark.parametrize("name", sorted(WERKZEUGE))
def test_I5_werkzeug(u, name):
    bereit(u, name)
    ordner = u.home / WERKZEUGE[name][0]
    if name == "copilot":
        fremd = ordner / "hooks" / "fremd.json"
        fremd.parent.mkdir()
        fremd.write_text('{"version": 1, "hooks": {"sessionStart": [{"type": "command", "bash": "echo fremd"}]}}')
        fremd_vorher = fremd.read_bytes()
    else:
        u.werkzeug_konfig(name).write_text(json.dumps(FREMD[name]))
    r = u.installieren(u.stub.code())
    assert r.returncode == 0, r.stdout + r.stderr
    daten = eintraege_pruefen(u, name)
    if name == "copilot":
        assert fremd.read_bytes() == fremd_vorher
    else:
        start = WERKZEUGE[name][3]
        assert "echo fremd" in unter_schluessel(daten, start)
        for k in FREMD[name]:
            if k != "hooks":
                assert daten[k] == FREMD[name][k]
    for anderes in WERKZEUGE:
        if anderes != name:
            assert not (u.home / WERKZEUGE[anderes][0]).exists(), anderes


def test_I5_claude_wie_im_paket(u):
    """Claude Code: Ereignisse und Matcher wie in .claude/settings.json des Pakets heute."""
    alt = ALT_PAKET / ".claude" / "settings.json"
    if not alt.exists():
        pytest.skip(f"altes Paket fehlt: {alt}")
    bereit(u, "claude")
    r = u.installieren(u.stub.code())
    assert r.returncode == 0, r.stdout + r.stderr
    alt_hooks = json.loads(alt.read_text())["hooks"]
    neu_hooks = json.loads(u.werkzeug_konfig("claude").read_text())["hooks"]
    assert set(neu_hooks) == set(alt_hooks)
    for ev, gruppen in alt_hooks.items():
        matcher = {g.get("matcher") for g in gruppen}
        neu = [g for g in neu_hooks[ev] if ki_ping_befehle({ev: g}, ev)]
        assert len(neu) == 1 and neu[0].get("matcher") in matcher, (ev, neu)


def test_I6_zweiter_lauf(u):
    bereit(u, *WERKZEUGE)
    r = u.installieren(u.stub.code())
    assert r.returncode == 0, r.stdout + r.stderr
    gid = u.geraete_id()
    r = u.installieren(u.stub.code())
    assert r.returncode == 0, r.stdout + r.stderr
    assert u.geraete_id() == gid
    for name in WERKZEUGE:
        eintraege_pruefen(u, name)
    gemini = json.loads(u.werkzeug_konfig("gemini").read_text())
    namen = gemini["context"]["fileName"]
    assert (namen.count("AGENTS.md") if isinstance(namen, list) else 1) == 1


@pytest.mark.parametrize("vorher", [None, "GEMINI.md", ["GEMINI.md", "CONTEXT.md"]])
def test_I7_gemini_context(u, vorher):
    bereit(u, "gemini")
    if vorher is not None:
        u.werkzeug_konfig("gemini").write_text(json.dumps({"context": {"fileName": vorher}}))
    r = u.installieren(u.stub.code())
    assert r.returncode == 0, r.stdout + r.stderr
    namen = json.loads(u.werkzeug_konfig("gemini").read_text())["context"]["fileName"]
    namen = [namen] if isinstance(namen, str) else namen
    assert "AGENTS.md" in namen
    if vorher is None:
        assert namen == ["GEMINI.md", "AGENTS.md"]
    for alt in ([vorher] if isinstance(vorher, str) else vorher or []):
        assert alt in namen


@pytest.fixture
def leeres_projekt(installiert):
    p = installiert.tmp / "leer"
    p.mkdir()
    return p


def test_I8_einrichten_fehlende(installiert, leeres_projekt):
    u = installiert
    r = u.einrichten(leeres_projekt)
    assert r.returncode == 0, r.stdout + r.stderr
    for name in VORLAGEN:
        assert (leeres_projekt / name).read_bytes() == (u.konfig / "methode" / name).read_bytes()


def test_I8_ki_ping_md_bleibt(installiert, leeres_projekt):
    u = installiert
    (leeres_projekt / "ki-ping.md").write_bytes(b"phase: eigene\r\n")
    r = u.einrichten(leeres_projekt)
    assert r.returncode == 0, r.stdout + r.stderr
    assert (leeres_projekt / "ki-ping.md").read_bytes() == b"phase: eigene\r\n"
    assert (leeres_projekt / "AGENTS.md").read_bytes() == (u.konfig / "methode" / "AGENTS.md").read_bytes()


def test_I9_agents_md_vorhanden(installiert, leeres_projekt):
    u = installiert
    alt = b"# Eigene Regeln\n\n1. nichts anfassen\n"
    (leeres_projekt / "AGENTS.md").write_bytes(alt)
    r = u.einrichten(leeres_projekt)
    assert (leeres_projekt / "AGENTS.md").read_bytes() == alt
    assert "AGENTS.md" in r.stdout and re.search(r"frag", r.stdout, re.IGNORECASE), r.stdout
    r = u.einrichten(leeres_projekt, "--agents-md")
    assert r.returncode == 0, r.stdout + r.stderr
    neu = (leeres_projekt / "AGENTS.md").read_bytes()
    vorlage = (u.konfig / "methode" / "AGENTS.md").read_bytes()
    assert neu.startswith(alt)
    assert neu[len(alt):].strip() == vorlage.strip()


def test_I10_schluessel_nicht_im_projekt(u):
    bereit(u, *WERKZEUGE)
    p = u.projekt()
    r = u.installieren(u.stub.code(), cwd=p)
    assert r.returncode == 0, r.stdout + r.stderr
    r = u.einrichten(p)
    assert r.returncode == 0, r.stdout + r.stderr
    schluessel = u.stub.schluessel[0].encode()
    for wurzel, _, dateien in os.walk(p):
        for d in dateien:
            pfad = os.path.join(wurzel, d)
            with open(pfad, "rb") as f:
                assert schluessel not in f.read(), pfad


@pytest.mark.parametrize("name", sorted(set(WERKZEUGE) - {"copilot"}))
def test_I5_kaputte_konfiguration_bleibt(u, name):
    bereit(u, name)
    kaputt = b'{"hooks": {kaputt\n'
    u.werkzeug_konfig(name).write_bytes(kaputt)
    u.installieren(u.stub.code())
    assert u.werkzeug_konfig(name).read_bytes() == kaputt


FRAGE = "Möchtest du über neue Fassungen der Methode informiert werden? [J/n]"


@pytest.mark.parametrize("antwort,erwartet", [("n", False), ("nein", False), ("", True), ("j", True)])
def test_I11_informieren_gefragt(u, antwort, erwartet):
    bereit(u, "claude")
    r = u.installieren(u.stub.code(), antwort=antwort)
    assert r.returncode == 0, r.stdout + r.stderr
    assert FRAGE in r.stdout + r.stderr, r.stdout + r.stderr
    assert u.lizenz()["informieren"] is erwartet


@pytest.mark.parametrize("kw", [{"bedingungen": "n"}, {"bedingungen": ""}, {"terminal": False}],
                         ids=["nein", "leer", "ohne-terminal"])
def test_I12_bedingungen_nicht_akzeptiert(u, kw):
    bereit(u, "claude")
    code = u.stub.code()
    vorher = abbild(u.home)
    r = u.installieren(code, **kw)
    assert r.returncode != 0
    assert "/bedingungen" in r.stdout + r.stderr
    assert abbild(u.home) == vorher
    assert not u.stub.api("/api/einloesen")
    assert u.stub.codes[code] is False


def test_I13_name_eine_zeile(u):
    bereit(u, "claude")
    u.stub.name = "Erika\nMuster\x1b[31m " + "x" * 200
    r = u.installieren(u.stub.code())
    assert r.returncode == 0, r.stdout + r.stderr
    text = (u.skills / "lizenziert-fuer.md").read_text(encoding="utf-8")
    assert text.count("\n") == 1 and "\x1b" not in text
    assert text.startswith("Lizenziert für Erika Muster")
    assert len(text) < 100 + len("Lizenziert für , siehe LIZENZ.md.\n") + 1


def test_I11_zweiter_lauf_ueberschreibt(u):
    bereit(u, "claude")
    r = u.installieren(u.stub.code(), antwort="j")
    assert r.returncode == 0, r.stdout + r.stderr
    assert u.lizenz()["informieren"] is True
    r = u.installieren(u.stub.code(), antwort="n")
    assert r.returncode == 0, r.stdout + r.stderr
    assert FRAGE in r.stdout + r.stderr, r.stdout + r.stderr
    assert u.lizenz()["informieren"] is False
