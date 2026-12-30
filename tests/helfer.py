"""Helfer für Installer- und Hook-Tests (docs/testkonzept.md, „Testumgebung Client“)."""
import gzip
import hashlib
import io
import json
import os
import pty
import shutil
import subprocess
import sys
import tarfile
import time
import uuid
from pathlib import Path

CLIENT = Path(__file__).resolve().parent.parent
INSTALL_PY = CLIENT / "install.py"
HOOK_PY = CLIENT / "ki-ping.py"
PY = sys.executable

# Altes Paket als Vergleich für H1 und die Claude-Einträge (03: „wie im Paket heute“).
ALT_PAKET = Path(os.environ.get(
    "KI_PING_ALT_PAKET",
    os.path.expanduser("~/dev/repos/ki-ping-schulung/methode/paket/ki-ping")))

# Aufbau des Methoden-Pakets, spec/05 „Paket“.
SKILLS = "skills/ki-ping"
VORLAGEN = ("AGENTS.md", "ki-ping.md")

# Werkzeug: (Ordner, Konfiguration, Ereignisse, Startereignis), spec/03 „Werkzeuge“.
WERKZEUGE = {
    "claude": (".claude", "settings.json",
               ["SessionStart", "UserPromptSubmit", "PreToolUse", "SubagentStart"], "SessionStart"),
    "codex": (".codex", "hooks.json", ["SessionStart", "UserPromptSubmit"], "SessionStart"),
    "cursor": (".cursor", "hooks.json", ["sessionStart"], "sessionStart"),
    "gemini": (".gemini", "settings.json", ["SessionStart", "BeforeAgent"], "SessionStart"),
    "copilot": (".copilot", "hooks/ki-ping.json", ["sessionStart"], "sessionStart"),
}
HOOK_PFAD = "ki-ping/hook/ki-ping.py"


def sha256(text):
    return hashlib.sha256(text.encode()).hexdigest()


# Schlüssel und Signaturen

def schluessel_erzeugen(ordner, name):
    """ed25519-Schlüssel ohne Passwort, gibt (privat, allowed_signers-Zeile) zurück."""
    privat = Path(ordner) / name
    subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C", name, "-f", str(privat)],
                   check=True, capture_output=True)
    pub = Path(str(privat) + ".pub").read_text().split()
    return privat, f"ki-ping {pub[0]} {pub[1]}\n".encode()


def signieren(daten, privat, namensraum):
    """ssh-keygen -Y sign über die Bytes, Namensraum ki-ping-<art>."""
    datei = Path(privat).parent / f"sign-{uuid.uuid4().hex}"
    datei.write_bytes(daten)
    try:
        subprocess.run(["ssh-keygen", "-Y", "sign", "-f", str(privat), "-n", namensraum, str(datei)],
                       check=True, capture_output=True)
        return Path(str(datei) + ".sig").read_bytes()
    finally:
        datei.unlink()
        Path(str(datei) + ".sig").unlink(missing_ok=True)


def pruefen(daten, sig, allowed_signers, namensraum, ordner):
    """ssh-keygen -Y verify wie spec/05 „Prüfen beim Nutzer“, Rückgabe Exit-Code."""
    a = Path(ordner) / f"as-{uuid.uuid4().hex}"
    s = Path(ordner) / f"sig-{uuid.uuid4().hex}"
    a.write_bytes(allowed_signers)
    s.write_bytes(sig)
    r = subprocess.run(["ssh-keygen", "-Y", "verify", "-f", str(a), "-I", "ki-ping", "-n", namensraum,
                        "-s", str(s)], input=daten, capture_output=True)
    a.unlink()
    s.unlink()
    return r.returncode


# Pakete (spec/05 „Paket“)

def paket_bauen(dateien, art=None, fassung=None, manifest=None, sonder=()):
    """Deterministisches tar.gz. dateien: {name: (bytes, rechte)}; MANIFEST.json kommt dazu,
    wenn art und fassung oder manifest gegeben sind. sonder: fertige TarInfo (Links, Pfade), ohne Inhalt."""
    dateien = dict(dateien)
    if manifest is None and art is not None:
        manifest = {"art": art, "fassung": fassung}
    if manifest is not None:
        dateien["MANIFEST.json"] = (json.dumps(manifest).encode(), 0o644)
    eintraege = [(n, d) for n, d in dateien.items()] + [(i.name.rstrip("/"), i) for i in sonder]
    roh = io.BytesIO()
    with gzip.GzipFile(fileobj=roh, mode="wb", mtime=0) as gz:
        with tarfile.open(fileobj=gz, mode="w", format=tarfile.PAX_FORMAT) as tar:
            for name, d in sorted(eintraege, key=lambda e: e[0]):
                if isinstance(d, tarfile.TarInfo):
                    tar.addfile(d, io.BytesIO(d.inhalt) if d.size else None)
                    continue
                inhalt, rechte = d
                info = tarfile.TarInfo(name)
                info.size = len(inhalt)
                info.mtime = 0
                info.uid = info.gid = 0
                info.uname = info.gname = ""
                info.mode = rechte
                tar.addfile(info, io.BytesIO(inhalt))
    return roh.getvalue()


class Eintrag(tarfile.TarInfo):
    """TarInfo mit Inhalt (ohne __slots__)."""


def sonder(name, typ, ziel="", inhalt=b""):
    """Eigener tar-Eintrag: typ 'symlink', 'hardlink', 'ordner' oder 'datei' (mit inhalt)."""
    info = Eintrag(name)
    info.mtime = 0
    info.uid = info.gid = 0
    info.mode = 0o644
    info.inhalt = inhalt
    info.size = len(inhalt) if typ == "datei" else 0
    if typ == "ordner":
        info.type = tarfile.DIRTYPE
        info.mode = 0o755
    elif typ == "symlink":
        info.type = tarfile.SYMTYPE
        info.linkname = ziel
    elif typ == "hardlink":
        info.type = tarfile.LNKTYPE
        info.linkname = ziel
    return info


def hook_dateien(fassung, allowed_signers):
    """Hook-Paket: ki-ping.py aus work/client (mit Marke, CRLF für E4) und allowed_signers."""
    py = HOOK_PY.read_bytes() if HOOK_PY.exists() else b"#!/usr/bin/env python3\n"
    py += f"\r\n# Testfassung {fassung}\r\n".encode()
    return {"ki-ping.py": (py, 0o755), "allowed_signers": (allowed_signers, 0o644)}


def neu_md(fassung):
    """neu.md: zwei Zeilen, je Fassung verschieden (spec/05 „Paket“, D35)."""
    return f"Rückfragen kürzer in Fassung {fassung}\nPhasen neu sortiert, Fassung {fassung}\n".encode()


def neu_zeile(fassung):
    """Angebotszeile des Hooks (spec/04 Schritt 5), neu.md mit Leerzeichen statt Zeilenumbrüchen."""
    neu = neu_md(fassung).decode().strip().replace("\n", " ")
    return (f"Neue Fassung {fassung} der Methode. Neu: {neu}. Zu einem guten Zeitpunkt anbieten "
            "(Sitzungsbeginn, Phasenende), mit Knöpfen ‚Neue Fassung verwenden‘ und ‚Später‘. "
            "Bei Verwenden: `python3 ~/.config/ki-ping/hook/ki-ping.py aktualisieren`.")


def methode_dateien(fassung):
    """Methoden-Paket: Skill, eine Phasendatei, eine Datei nur dieser Fassung, Vorlagen, neu.md."""
    return {
        "neu.md": (neu_md(fassung), 0o644),
        f"{SKILLS}/SKILL.md": (f"# Skill ki-ping, Fassung {fassung}\r\n".encode(), 0o644),
        f"{SKILLS}/phasen/umsetzung.md": (f"# Umsetzung {fassung}\n".encode(), 0o644),
        f"{SKILLS}/nur-{fassung}.md": (f"nur in Fassung {fassung}\r\n".encode(), 0o644),
        "AGENTS.md": (f"# AGENTS.md Vorlage {fassung}\n\n1. Use the KI Ping method\n".encode(), 0o644),
        "ki-ping.md": (f"# KI Ping: Stand\n\nphase: struktur\n# Vorlage {fassung}\n".encode(), 0o644),
    }


def tar_dateien(paket):
    """{name: bytes} aller regulären Dateien eines Pakets."""
    with tarfile.open(fileobj=io.BytesIO(paket), mode="r:gz") as tar:
        return {m.name: tar.extractfile(m).read() for m in tar.getmembers() if m.isfile()}


# Dateibaum

def dateien_unter(ordner):
    """{relativer Pfad: bytes} aller Dateien, Links nicht verfolgt."""
    ordner = Path(ordner)
    erg = {}
    for wurzel, dirs, files in os.walk(ordner):
        for f in files:
            p = Path(wurzel) / f
            erg[p.relative_to(ordner).as_posix()] = p.read_bytes()
    return erg


def abbild(*ordner):
    """Alles unter den Ordnern: Dateien mit Bytes und Rechten, Links mit Ziel, Ordner."""
    erg = {}
    for o in ordner:
        o = Path(o)
        if not o.exists() and not o.is_symlink():
            erg[str(o)] = None
            continue
        for wurzel, dirs, files in os.walk(o):
            w = Path(wurzel)
            erg[str(w)] = ("d", w.stat().st_mode)
            for n in dirs + files:
                p = w / n
                if p.is_symlink():
                    erg[str(p)] = ("l", os.readlink(p))
                elif p.is_file():
                    erg[str(p)] = ("f", p.read_bytes(), p.stat().st_mode)
    return erg


# Konfigurationen der Werkzeuge

def unter_schluessel(daten, schluessel):
    """Alle Strings in Teilbäumen, deren Schlüssel `schluessel` heißt, irgendwo im JSON."""
    erg = []

    def strings(x):
        if isinstance(x, str):
            erg.append(x)
        elif isinstance(x, dict):
            for v in x.values():
                strings(v)
        elif isinstance(x, list):
            for v in x:
                strings(v)

    def suchen(x):
        if isinstance(x, dict):
            for k, v in x.items():
                if k == schluessel:
                    strings(v)
                else:
                    suchen(v)
        elif isinstance(x, list):
            for v in x:
                suchen(v)

    suchen(daten)
    return erg


def text(ausgabe):
    """Ausgabe des Hooks als Text: roh und alle Strings aus JSON-Zeilen (Umlaute ggf. maskiert)."""
    teile = [ausgabe]
    for zeile in ausgabe.splitlines():
        try:
            teile += unter_schluessel({"x": json.loads(zeile)}, "x")
        except ValueError:
            pass
    return "\n".join(teile)


def ki_ping_befehle(daten, ereignis):
    return [s for s in unter_schluessel(daten, ereignis) if HOOK_PFAD in s]


# Umgebung, Installer, Hook

class Umgebung:
    """Leeres HOME, Stub, Repo-Ordner mit install.py und allowed_signers (Testschlüssel)."""

    def __init__(self, tmp, stub, keys):
        self.tmp = Path(tmp)
        self.home = self.tmp / "home"
        self.home.mkdir()
        self.repo = self.tmp / "repo"
        self.repo.mkdir()
        self.temp = self.tmp / "temp"
        self.temp.mkdir()
        for quelle in (INSTALL_PY, HOOK_PY):
            if quelle.exists():
                shutil.copy(quelle, self.repo / quelle.name)
        (self.repo / "allowed_signers").write_bytes(keys["ki-ping"][1])
        self.stub = stub
        self.keys = keys
        self.env = {
            "HOME": str(self.home),
            "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
            "KI_PING_SERVER": stub.url,
            "TMPDIR": str(self.temp),
            "LANG": "C.UTF-8",
            "GIT_AUTHOR_NAME": "Test", "GIT_AUTHOR_EMAIL": "test@test.invalid",
            "GIT_COMMITTER_NAME": "Test", "GIT_COMMITTER_EMAIL": "test@test.invalid",
        }

    # Orte
    @property
    def konfig(self):
        return self.home / ".config" / "ki-ping"

    @property
    def lizenz_json(self):
        return self.konfig / "lizenz.json"

    @property
    def hook_py(self):
        return self.konfig / "hook" / "ki-ping.py"

    @property
    def neu(self):
        return self.konfig / "neu"

    @property
    def skills(self):
        return self.home / ".agents" / "skills" / "ki-ping"

    def werkzeug_anlegen(self, name):
        (self.home / WERKZEUGE[name][0]).mkdir(parents=True, exist_ok=True)

    def werkzeug_konfig(self, name):
        ordner, datei, _, _ = WERKZEUGE[name]
        return self.home / ordner / datei

    def fassung(self, art):
        m = self.konfig / art / "MANIFEST.json"
        return json.loads(m.read_text())["fassung"] if m.exists() else None

    def lizenz(self):
        return json.loads(self.lizenz_json.read_text())

    def geraete_id(self):
        """Der Wert in lizenz.json, der weder Server, Schlüssel, Salt noch Name ist (Annahme: genau einer)."""
        bekannt = {self.stub.url, self.stub.salt, self.stub.name, *self.stub.schluessel}
        rest = [v for v in self.lizenz().values() if isinstance(v, str) and v not in bekannt]
        assert len(rest) == 1, f"Geräte-ID in lizenz.json nicht eindeutig: {rest}"
        return rest[0]

    # Pakete

    def signieren(self, paket, art, schluessel="ki-ping", namensraum=None):
        return signieren(paket, self.keys[schluessel][0], namensraum or f"ki-ping-{art}")

    def paket(self, art, fassung, **kw):
        dateien = hook_dateien(fassung, kw.pop("allowed_signers", self.keys["ki-ping"][1])) \
            if art == "hook" else methode_dateien(fassung)
        dateien.update(kw.pop("dazu", {}))
        return paket_bauen(dateien, art, fassung, **kw)

    def veroeffentlichen(self, art, fassung, paket=None, schluessel="ki-ping"):
        paket = paket if paket is not None else self.paket(art, fassung)
        sig = self.signieren(paket, art, schluessel)
        self.stub.veroeffentlichen(art, fassung, paket, sig)
        return paket, sig

    # Aufrufe

    def ohne_ssh_keygen(self):
        """PATH mit python3 und git, ohne ssh-keygen."""
        b = self.tmp / "bin"
        b.mkdir(exist_ok=True)
        for name, ziel in (("python3", PY), ("git", shutil.which("git"))):
            if ziel and not (b / name).exists():
                (b / name).symlink_to(ziel)
        return {"PATH": str(b)}

    def installieren(self, code, cwd=None, env=None, timeout=60, antwort="", bedingungen="ja", terminal=True):
        """Über ein Terminal (pty): bedingungen, dann antwort (informieren). terminal=False: stdin leer."""
        befehl = [PY, str(self.repo / "install.py"), code]
        kw = {"cwd": str(cwd or self.tmp), "env": {**self.env, **(env or {})},
              "capture_output": True, "text": True, "timeout": timeout}
        if not terminal:
            return subprocess.run(befehl, stdin=subprocess.DEVNULL, **kw)
        haupt, neben = pty.openpty()
        try:
            os.write(haupt, f"{bedingungen}\n{antwort}\n".encode())
            return subprocess.run(befehl, stdin=neben, **kw)
        finally:
            os.close(haupt)
            os.close(neben)

    def informieren(self, wert):
        """`informieren` in lizenz.json setzen, None: Schlüssel entfernen."""
        d = self.lizenz()
        d.pop("informieren", None)
        if wert is not None:
            d["informieren"] = wert
        self.lizenz_json.write_text(json.dumps(d))

    def aktualisieren(self, env=None):
        return subprocess.run([PY, str(self.hook_py), "aktualisieren"], cwd=str(self.tmp),
                              env={**self.env, **(env or {})}, stdin=subprocess.DEVNULL,
                              capture_output=True, text=True, timeout=30)

    def hook(self, ereignis, projekt, start=False, werkzeug="claude", daten=None, env=None,
             skript=None, timeout=20):
        """Hook mit Ereignis-JSON auf stdin, gibt (CompletedProcess, Sekunden) zurück."""
        event = {"session_id": uuid.uuid4().hex, "hook_event_name": ereignis, "cwd": str(projekt),
                 **(daten or {})}
        if ereignis == "SessionStart":
            event.setdefault("source", "startup")
        befehl = [PY, str(skript or self.hook_py), "--werkzeug", werkzeug] + (["--start"] if start else [])
        t = time.monotonic()
        r = subprocess.run(befehl, cwd=str(projekt), input=json.dumps(event),
                           env={**self.env, "CLAUDE_PROJECT_DIR": str(projekt), **(env or {})},
                           capture_output=True, text=True, timeout=timeout)
        return r, time.monotonic() - t

    def einrichten(self, projekt, *args):
        return subprocess.run([PY, str(self.hook_py), "einrichten", *args], cwd=str(projekt),
                              env=self.env, stdin=subprocess.DEVNULL,
                              capture_output=True, text=True, timeout=30)

    def git(self, projekt, *args):
        return subprocess.run(["git", "-C", str(projekt), *args], env=self.env,
                              capture_output=True, text=True, check=True).stdout.strip()

    def projekt(self, name="projekt", commit=True, git=True):
        """Projekt mit ki-ping.md (Phase umsetzung) und Übergabe, wahlweise Git mit Commit."""
        p = self.tmp / name
        p.mkdir()
        (p / "ki-ping.md").write_text(
            "# KI Ping: Stand\n\nphase: umsetzung\nnext: testen\nspec-verfahren: eigenes\n"
            "aufwand: normal\nerfahrung: experte\nreview: offen\n", encoding="utf-8")
        (p / "docs").mkdir()
        (p / "docs" / "handover.md").write_text("Übergabe: alles klar.\n", encoding="utf-8")
        if git:
            self.git(p, "init", "-q")
            self.git(p, "remote", "add", "origin", "https://example.invalid/x.git")
            if commit:
                self.git(p, "add", "-A")
                self.git(p, "commit", "-q", "-m", "erster")
        return p

    def projekt_id(self, projekt):
        return min(self.git(projekt, "rev-list", "--max-parents=0", "HEAD").split())


# Quell-Repos und release.py (docs/testkonzept.md, „Testumgebung Release“)

RELEASE_PY = CLIENT / "release.py"
METHODE_QUELLE = "methode/paket/ki-ping"


def git_env():
    """Git ohne Benutzer- und Systemkonfiguration (keine Signaturpflicht, keine Hooks)."""
    return {**os.environ, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_AUTHOR_NAME": "Test", "GIT_AUTHOR_EMAIL": "test@test.invalid",
            "GIT_COMMITTER_NAME": "Test", "GIT_COMMITTER_EMAIL": "test@test.invalid"}


def quell_git(repo, *args):
    return subprocess.run(["git", "-C", str(repo), *args], env=git_env(),
                          capture_output=True, text=True, check=True).stdout


def quelle_taggen(repo, dateien, tag):
    """Schreibt {pfad: (bytes, rechte)} ins Repo (legt es an, wenn nötig), committet, setzt den Tag."""
    repo = Path(repo)
    if not (repo / ".git").exists():
        repo.mkdir(parents=True, exist_ok=True)
        quell_git(repo, "init", "-q")
    for pfad, (inhalt, rechte) in dateien.items():
        p = repo / pfad
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(inhalt)
        p.chmod(rechte)
    quell_git(repo, "add", "-A")
    quell_git(repo, "commit", "-q", "--allow-empty", "-m", tag)
    quell_git(repo, "tag", tag)
    return repo


def hook_quelle(fassung, allowed_signers, py=None):
    """Hook-Quelle (ki-ping-installer): ki-ping.py und allowed_signers an der Wurzel."""
    py = (py if py is not None else b"#!/usr/bin/env python3\n") + f"# Quelle {fassung}\r\n".encode()
    return {"ki-ping.py": (py, 0o755), "allowed_signers": (allowed_signers, 0o644)}


def methode_quelle(fassung):
    """Methoden-Quelle (ki-ping-schulung): das Paket wie heute unter methode/paket/ki-ping/."""
    q = METHODE_QUELLE
    return {
        f"{q}/neu.md": (neu_md(fassung), 0o644),
        f"{q}/AGENTS.md": (f"# AGENTS.md Vorlage {fassung}\n".encode(), 0o644),
        f"{q}/ki-ping.md": (f"# KI Ping: Stand\r\n\r\nphase: struktur\r\n# {fassung}\r\n".encode(), 0o644),
        f"{q}/README.md": (b"# Paket\n", 0o644),
        f"{q}/.claude/settings.json": (b"{}\n", 0o644),
        f"{q}/.claude/hooks/ki-ping.py": (b"#!/usr/bin/env python3\n", 0o755),
        f"{q}/.claude/skills/ki-ping/SKILL.md": (f"# Skill ki-ping {fassung}\r\n".encode(), 0o644),
        f"{q}/.claude/skills/ki-ping/phasen/x.md": (f"# Phase x {fassung}\n".encode(), 0o644),
    }


def release_ordner(ordner, allowed_signers):
    """Wie das öffentliche Repo: Git mit release.py, ki-ping.py und eigenem allowed_signers
    (Testschlüssel), Tag hook-v1."""
    dateien = {q.name: (q.read_bytes(), 0o755) for q in (RELEASE_PY, HOOK_PY) if q.exists()}
    dateien["allowed_signers"] = (allowed_signers, 0o644)
    return quelle_taggen(ordner, dateien, "hook-v1")


def release(ordner, art, fassung, quelle, schluessel, aus):
    """release.py <art> <N> --quelle --schluessel --aus (spec/05 „Release bei Jan“), ohne --hochladen.
    Gibt (CompletedProcess, Paketpfad, Signaturpfad) zurück; Signatur als <paket>.sig (ssh-keygen)."""
    r = subprocess.run([PY, str(Path(ordner) / "release.py"), art, str(fassung), "--quelle", str(quelle),
                        "--schluessel", str(schluessel), "--aus", str(aus)],
                       env=git_env(), stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=60)
    paket = Path(aus) / f"{art}-{fassung}.tar.gz"
    return r, paket, Path(str(paket) + ".sig")


def lizenziert(u):
    """lizenziert-fuer.md, wie Installer und aktualisieren sie neben die Skills schreiben (spec/03, D39)."""
    return {"lizenziert-fuer.md": f"Lizenziert für {u.stub.name}, siehe LIZENZ.md.\n".encode()}
