#!/usr/bin/env python3
"""Paket bauen, signieren, gegenprüfen und hochladen (ki-ping-lizenz spec/05, „Release bei Jan“).

  release.py <art> <N> --quelle <repo> --schluessel <privat> --aus <ordner> [--hochladen <ssh-ziel>]

Quelle ist der Tag <art>-v<N> im Quell-Repo, nie der Arbeitsbaum. Gleicher Tag, gleiche Bytes (R9):
nur Dateien, keine Ordnereinträge, sortiert, Zeit 0, Besitzer 0, Rechte 755/644 aus dem Git-Modus, gzip-Zeit 0.
"""
import argparse
import importlib.util
import io
import json
import struct
import subprocess
import sys
import tarfile
import tempfile
import zlib
from pathlib import Path

HIER = Path(__file__).resolve().parent
_spec = importlib.util.spec_from_file_location("ki_ping", HIER / "ki-ping.py")
kp = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(kp)

# Art: (Unterordner im Quell-Repo, {Pfad dort: Pfad im Paket}); ein Pfad mit / am Ende nimmt den ganzen Baum.
QUELLEN = {
    "hook": ("", {"ki-ping.py": "ki-ping.py", "allowed_signers": "allowed_signers"}),
    "methode": ("methode/paket/ki-ping/", {"AGENTS.md": "AGENTS.md", "ki-ping.md": "ki-ping.md", "neu.md": "neu.md",
                                            ".claude/skills/ki-ping/": "skills/ki-ping/"}),
}
UPLOAD = "/home/jan/lizenz"


def git(repo, *args):
    return subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True).stdout


def dateien(repo, art, n):
    """{Pfad im Paket: (Bytes, Rechte)} aus dem Tag <art>-v<N>."""
    tag = f"refs/tags/{art}-v{n}"
    basis, abbild = QUELLEN[art]
    erg = {}
    for zeile in git(repo, "ls-tree", "-r", "-z", "--full-tree", tag).split(b"\0"):
        if not zeile:
            continue
        kopf, pfad = zeile.decode().split("\t", 1)
        modus, _, sha = kopf.split()
        if not pfad.startswith(basis):
            continue
        rel = pfad[len(basis):]
        for von, nach in abbild.items():
            if rel == von or (von.endswith("/") and rel.startswith(von)):
                erg[nach + rel[len(von):]] = (git(repo, "cat-file", "blob", sha), 0o755 if modus == "100755" else 0o644)
    return erg


def paket(art, n, inhalt):
    """Deterministisches tar.gz mit MANIFEST.json oben."""
    inhalt = dict(inhalt)
    inhalt["MANIFEST.json"] = (json.dumps({"art": art, "fassung": n}).encode() + b"\n", 0o644)
    roh = io.BytesIO()
    with tarfile.open(fileobj=roh, mode="w", format=tarfile.PAX_FORMAT) as tar:
        for name in sorted(inhalt):
            daten, rechte = inhalt[name]
            info = tarfile.TarInfo(name)
            info.size = len(daten)
            info.mtime = 0
            info.uid = info.gid = 0
            info.uname = info.gname = ""
            info.mode = rechte
            tar.addfile(info, io.BytesIO(daten))
    return gz(roh.getvalue())


def gz(daten):
    """gzip von Hand, Kopf fest (Zeit 0, XFL 2, OS 255): GzipFile schreibt je Python-Fassung andere Bytes."""
    z = zlib.compressobj(9, zlib.DEFLATED, -15)
    roh = z.compress(daten) + z.flush()
    return b"\x1f\x8b\x08\x00\x00\x00\x00\x00\x02\xff" + roh + struct.pack("<II", zlib.crc32(daten), len(daten) & 0xFFFFFFFF)


def neuester_hook(repo, unter=None):
    """Neuester Tag hook-v<k> im Repo, mit unter nur k < unter; None ohne solchen Tag."""
    nummern = [int(t[6:]) for t in git(repo, "tag", "-l", "hook-v*").decode().split() if t[6:].isdigit()]
    nummern = [k for k in nummern if unter is None or k < unter]
    return f"refs/tags/hook-v{max(nummern)}" if nummern else None


def signers(art, quelle, n):
    """allowed_signers, das die Nutzer gerade haben: hook aus dem vorigen hook-v*-Tag (erste Fassung: aus dem eigenen),
    methode aus dem neuesten hook-v* dieses Repos, sonst main."""
    if art == "hook":
        ref = neuester_hook(quelle, n) or f"refs/tags/hook-v{n}"
        return git(quelle, "show", f"{ref}:allowed_signers")
    return git(HIER, "show", f"{neuester_hook(HIER) or 'main'}:allowed_signers")


def gegenpruefen(art, n, daten, sig, erlaubt):
    """Prüfroutine des Hooks (ki-ping.py pruefen) mit eigenem Konfigurationsordner."""
    with tempfile.TemporaryDirectory() as t:
        kp.KONFIG = Path(t)
        (kp.KONFIG / "allowed_signers").write_bytes(erlaubt)
        kp.aufraeumen(kp.pruefen(art, n, daten, sig))


def main(argv=None):
    a = argparse.ArgumentParser(description="KI-Ping-Paket bauen, signieren, prüfen, hochladen (spec/05)")
    a.add_argument("art", choices=sorted(QUELLEN))
    a.add_argument("n", type=int, metavar="N")
    a.add_argument("--quelle", required=True, type=Path)
    a.add_argument("--schluessel", required=True, type=Path)
    a.add_argument("--aus", required=True, type=Path)
    a.add_argument("--hochladen", metavar="SSH-ZIEL")
    o = a.parse_args(argv)

    inhalt = dateien(o.quelle, o.art, o.n)
    if o.art == "methode" and "neu.md" not in inhalt:
        sys.exit(f"neu.md fehlt im Tag methode-v{o.n}: vor dem Tag schreiben, was diese Fassung neu bringt.")
    daten = paket(o.art, o.n, inhalt)
    o.aus.mkdir(parents=True, exist_ok=True)
    datei = o.aus / f"{o.art}-{o.n}.tar.gz"
    sigdatei = Path(f"{datei}.sig")
    datei.write_bytes(daten)
    sigdatei.unlink(missing_ok=True)
    subprocess.run(["ssh-keygen", "-Y", "sign", "-f", str(o.schluessel), "-n", f"ki-ping-{o.art}", str(datei)],
                   check=True)
    try:
        gegenpruefen(o.art, o.n, daten, sigdatei.read_bytes(), signers(o.art, o.quelle, o.n))
    except kp.FEHLER as e:
        sys.exit(f"Gegenprüfung fehlgeschlagen: {e}")
    print(f"{datei} und {sigdatei.name} gebaut, signiert, geprüft.")

    if o.hochladen:
        subprocess.run(["scp", str(datei), str(sigdatei), f"{o.hochladen}:{UPLOAD}/upload/"], check=True)
        befehl = (f"cd {UPLOAD} && docker compose exec -T web php bin/lizenz release {o.art} {o.n} "
                  f"/upload/{datei.name} /upload/{sigdatei.name}")
        subprocess.run(["ssh", o.hochladen, befehl], check=True)


if __name__ == "__main__":
    main()
