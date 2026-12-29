"""release.py: spec/05-release.md, „Paket“, „Release bei Jan“ und R9 (ohne --hochladen)."""
import io
import json
import tarfile
import time

import pytest
from helfer import (
    METHODE_QUELLE,
    hook_quelle,
    methode_quelle,
    pruefen,
    quell_git,
    quelle_taggen,
    release,
    release_ordner,
)

ARTEN = ["hook", "methode"]


def quelldateien(art, fassung, keys):
    return hook_quelle(fassung, keys["ki-ping"][1]) if art == "hook" else methode_quelle(fassung)


def erwartet(art, quelle):
    """{Paketpfad: (bytes, rechte)} ohne MANIFEST.json, aus den Quelldateien (spec/05 „Paket“)."""
    if art == "hook":
        return dict(quelle)
    q = METHODE_QUELLE + "/"
    erg = {}
    for pfad, d in quelle.items():
        rest = pfad[len(q):]
        if rest in ("AGENTS.md", "ki-ping.md", "neu.md"):
            erg[rest] = d
        elif rest.startswith(".claude/skills/ki-ping/"):
            erg["skills/ki-ping/" + rest[len(".claude/skills/ki-ping/"):]] = d
    return erg


@pytest.fixture
def aufbau(tmp_path, keys):
    """release.py im eigenen Ordner mit allowed_signers des Testschlüssels."""
    return release_ordner(tmp_path / "rel", keys["ki-ping"][1])


def bauen(aufbau, art, n, quelle, keys, aus, schluessel="ki-ping"):
    r, paket, sig = release(aufbau, art, n, quelle, keys[schluessel][0], aus)
    assert r.returncode == 0, r.stdout + r.stderr
    return paket.read_bytes(), sig.read_bytes()


def mitglieder(paket):
    with tarfile.open(fileobj=io.BytesIO(paket), mode="r:gz") as tar:
        return [(m, tar.extractfile(m).read() if m.isfile() else None) for m in tar.getmembers()]


@pytest.mark.parametrize("art", ARTEN)
def test_R9_zweimal_gebaut_gleiche_bytes(tmp_path, keys, aufbau, art):
    """Aus demselben Tag, auch in einem anderen Klon und später, entstehen dieselben Bytes."""
    quelle = quelle_taggen(tmp_path / "quelle", quelldateien(art, 3, keys), f"{art}-v3")
    eins, _ = bauen(aufbau, art, 3, quelle, keys, tmp_path / "aus1")
    time.sleep(1.1)
    zwei, _ = bauen(aufbau, art, 3, quelle, keys, tmp_path / "aus2")
    assert eins == zwei
    klon = tmp_path / "klon"
    quell_git(tmp_path, "clone", "-q", str(quelle), str(klon))
    drei, _ = bauen(aufbau, art, 3, klon, keys, tmp_path / "aus3")
    assert eins == drei


@pytest.mark.parametrize("art", ARTEN)
def test_R9_inhalt_aus_dem_tag(tmp_path, keys, aufbau, art):
    """Spätere Commits, geänderter Arbeitsbaum und fremde Dateien landen nicht im Paket."""
    v2 = quelldateien(art, 2, keys)
    quelle = quelle_taggen(tmp_path / "quelle", v2, f"{art}-v2")
    quelle_taggen(quelle, quelldateien(art, 3, keys), f"{art}-v3")
    for pfad in v2:
        (quelle / pfad).write_bytes(b"geaendert im Arbeitsbaum\n")
    neu = "neu.md" if art == "hook" else f"{METHODE_QUELLE}/.claude/skills/ki-ping/neu.md"
    (quelle / neu).write_bytes(b"nicht committet\n")
    paket, _ = bauen(aufbau, art, 2, quelle, keys, tmp_path / "aus")
    dateien = {m.name: inhalt for m, inhalt in mitglieder(paket) if m.isfile()}
    dateien.pop("MANIFEST.json")
    assert dateien == {p: d[0] for p, d in erwartet(art, v2).items()}


@pytest.mark.parametrize("art", ARTEN)
def test_R9_paket_aufbau(tmp_path, keys, aufbau, art):
    """spec/05 „Paket“: genau die Dateien, sortiert, Zeit 0, Besitzer 0, Rechte 644/755 wie im Tag,
    MANIFEST.json oben ohne ./, keine Links. Ablage als <aus>/<art>-<N>.tar.gz."""
    q = quelldateien(art, 4, keys)
    quelle = quelle_taggen(tmp_path / "quelle", q, f"{art}-v4")
    paket, _ = bauen(aufbau, art, 4, quelle, keys, tmp_path / "aus")
    liste = mitglieder(paket)
    namen = [m.name for m, _ in liste]
    assert namen == sorted(namen)
    assert len(namen) == len(set(namen))
    assert all(not n.startswith("./") and not n.startswith("/") for n in namen), namen
    for m, _ in liste:
        assert m.isfile() or m.isdir(), m.name  # keine Links, keine Sonderdateien
        assert m.mtime == 0 and m.uid == 0 and m.gid == 0, m.name
    soll = erwartet(art, q)
    dateien = {m.name: (inhalt, m.mode) for m, inhalt in liste if m.isfile()}
    manifest = dateien.pop("MANIFEST.json")
    assert manifest[1] == 0o644
    m = json.loads(manifest[0])
    assert (m["art"], m["fassung"]) == (art, 4)
    assert dateien == soll


@pytest.mark.parametrize("art", ARTEN)
def test_release_signatur_namensraum(tmp_path, keys, aufbau, art):
    """spec/05 „Release bei Jan“ 2: Signatur über die Paketbytes, prüfbar wie beim Nutzer (05, Prüfen 1),
    nur im Namensraum ki-ping-<art>."""
    quelle = quelle_taggen(tmp_path / "quelle", quelldateien(art, 5, keys), f"{art}-v5")
    paket, sig = bauen(aufbau, art, 5, quelle, keys, tmp_path / "aus")
    allowed = keys["ki-ping"][1]
    assert pruefen(paket, sig, allowed, f"ki-ping-{art}", tmp_path) == 0
    andere = "methode" if art == "hook" else "hook"
    assert pruefen(paket, sig, allowed, f"ki-ping-{andere}", tmp_path) != 0


@pytest.mark.parametrize("art", ARTEN)
def test_release_eigene_signatur_geprueft(tmp_path, keys, aufbau, art):
    """spec/05 „Release bei Jan“ 3: Schlüssel nicht in allowed_signers des Repos → release.py schlägt fehl."""
    quelle = quelle_taggen(tmp_path / "quelle", quelldateien(art, 6, keys), f"{art}-v6")
    r, _, _ = release(aufbau, art, 6, quelle, keys["fremd"][0], tmp_path / "aus")
    assert r.returncode != 0


def test_release_methode_ohne_neu_md(tmp_path, keys, aufbau):
    """spec/05 „Paket“ (D35): fehlt neu.md im Methoden-Tag, lehnt release.py ab."""
    dateien = methode_quelle(8)
    dateien.pop(f"{METHODE_QUELLE}/neu.md")
    quelle = quelle_taggen(tmp_path / "quelle", dateien, "methode-v8")
    r, _, _ = release(aufbau, "methode", 8, quelle, keys["ki-ping"][0], tmp_path / "aus")
    assert r.returncode != 0
