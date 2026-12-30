"""Prüfen beim Nutzer: spec/05-release.md, R1–R8, je Szenario Installer und Hook (Integration).

Weg „hook“: installiert sind hook 1 und methode 1, der Server bietet eine Fassung 2 einer Art an,
der Hook startet, bei Art methode danach `aktualisieren` (D35: Start legt sie nur nach neu/).
Nicht installiert heißt dann auch: nichts in neu/. Weg „installer“: der Server bietet Fassung 1 an, der Installer läuft.
"""
import pytest
from helfer import SKILLS, abbild, dateien_unter, lizenziert, paket_bauen, sonder, tar_dateien

ARTEN = ["hook", "methode"]
WEGE = ["hook", "installer"]
ANDERE = {"hook": "methode", "methode": "hook"}


def zustand(u):
    return abbild(u.konfig, u.home / ".agents")


class Lauf:
    """Bereitet den Weg vor; `anbieten` legt ein Paket der Art an, `ausfuehren` startet."""

    def __init__(self, u, weg, art):
        self.u, self.weg, self.art = u, weg, art
        u.werkzeug_anlegen("claude")
        if weg == "hook":
            u.veroeffentlichen("hook", 1)
            u.veroeffentlichen("methode", 1)
            r = u.installieren(u.stub.code())
            assert r.returncode == 0, r.stdout + r.stderr
            self.fassung = 2
        else:
            u.veroeffentlichen(ANDERE[art], 1)
            self.fassung = 1
        self.projekt = u.projekt()

    def paket(self, **kw):
        return self.u.paket(self.art, self.fassung, **kw)

    def anbieten(self, paket=None, sig="echt"):
        """sig: 'echt', None (fehlt) oder Bytes."""
        paket = paket if paket is not None else self.paket()
        if sig == "echt":
            sig = self.u.signieren(paket, self.art)
        self.u.stub.veroeffentlichen(self.art, self.fassung, paket, sig)
        return paket

    def ausfuehren(self, env=None):
        self.vorher = zustand(self.u)
        if self.weg == "hook":
            self.r, _ = self.u.hook("SessionStart", self.projekt, start=True, env=env)
            if self.art == "methode":
                self.u.aktualisieren(env=env)
        else:
            self.r = self.u.installieren(self.u.stub.code(), env=env)
        return self.r

    def nicht_installiert(self):
        u = self.u
        if self.weg == "hook":
            assert self.r.returncode == 0, self.r.stderr
            assert "KI-Ping-Methode" in self.r.stdout, "alte Fassung läuft nicht"
            assert zustand(u) == self.vorher
        else:
            assert self.r.returncode != 0
            for a in ARTEN:
                assert not dateien_unter(u.konfig / a), a
            assert not u.skills.exists()
            assert u.lizenz_json.exists()
            assert (u.konfig / "allowed_signers").read_bytes() == u.keys["ki-ping"][1]
            assert u.werkzeug_konfig("claude").exists() is False


@pytest.fixture(params=WEGE)
def weg(request):
    return request.param


@pytest.fixture(params=ARTEN)
def art(request):
    return request.param


@pytest.fixture
def lauf(u, weg, art):
    return Lauf(u, weg, art)


def test_R1_echtes_paket_byte_genau(lauf):
    u = lauf.u
    paket = lauf.anbieten()
    r = lauf.ausfuehren()
    assert r.returncode == 0, r.stdout + r.stderr
    assert u.fassung(lauf.art) == lauf.fassung
    assert dateien_unter(u.konfig / lauf.art) == tar_dateien(paket)
    if lauf.art == "methode":
        skills = {n[len(SKILLS) + 1:]: b for n, b in tar_dateien(paket).items() if n.startswith(SKILLS + "/")}
        assert dateien_unter(u.skills) == {**skills, **lizenziert(u)}
    else:
        assert (u.konfig / "allowed_signers").read_bytes() == tar_dateien(paket)["allowed_signers"]


@pytest.mark.parametrize("was", ["paket", "signatur"])
def test_R2_byte_veraendert(lauf, was):
    paket = lauf.paket()
    sig = lauf.u.signieren(paket, lauf.art)
    if was == "paket":
        i = len(paket) // 2
        paket = paket[:i] + bytes([paket[i] ^ 1]) + paket[i + 1:]
    else:
        # ein Zeichen im Base64-Teil der Signatur (Zeile 3), gültiges Base64 bleibt
        zeilen = sig.split(b"\n")
        z = bytearray(zeilen[2])
        z[10] = ord("B") if z[10] != ord("B") else ord("C")
        zeilen[2] = bytes(z)
        sig = b"\n".join(zeilen)
    lauf.anbieten(paket, sig)
    lauf.ausfuehren()
    lauf.nicht_installiert()


@pytest.mark.parametrize("fall", ["fremder_schluessel", "fehlt"])
def test_R3_signatur_fremd_oder_fehlt(lauf, fall):
    paket = lauf.paket()
    sig = lauf.u.signieren(paket, lauf.art, "fremd") if fall == "fremder_schluessel" else None
    lauf.anbieten(paket, sig)
    lauf.ausfuehren()
    lauf.nicht_installiert()


@pytest.mark.parametrize("fall", ["namensraum", "manifest_art", "manifest_fassung"])
def test_R4_namensraum_oder_manifest(lauf, fall):
    u, art, n = lauf.u, lauf.art, lauf.fassung
    if fall == "namensraum":
        paket = lauf.paket()
        sig = u.signieren(paket, art, namensraum=f"ki-ping-{ANDERE[art]}")
    else:
        manifest = {"art": ANDERE[art], "fassung": n} if fall == "manifest_art" else {"art": art, "fassung": n + 1}
        paket = lauf.paket(manifest=manifest)
        sig = "echt"
    lauf.anbieten(paket, sig)
    lauf.ausfuehren()
    lauf.nicht_installiert()


@pytest.mark.parametrize("fall", ["gleich", "kleiner"])
def test_R5_fassung_nicht_groesser(u, art, fall):
    """Nur Hook: installiert ist Fassung 2, angeboten echt signiert 2 (anderer Inhalt) oder 1."""
    u.werkzeug_anlegen("claude")
    u.veroeffentlichen(ANDERE[art], 1)
    u.veroeffentlichen(art, 1)
    u.veroeffentlichen(art, 2)
    r = u.installieren(u.stub.code())
    assert r.returncode == 0, r.stdout + r.stderr
    assert u.fassung(art) == 2
    if fall == "gleich":
        dazu = {f"{SKILLS}/anders.md" if art == "methode" else "anders.txt": (b"anders\n", 0o644)}
        u.veroeffentlichen(art, 2, u.paket(art, 2, dazu=dazu))
    else:
        u.stub.fassung[art] = 1
    p = u.projekt()
    vorher = zustand(u)
    r, _ = u.hook("SessionStart", p, start=True)
    assert r.returncode == 0, r.stderr
    assert zustand(u) == vorher


@pytest.mark.parametrize("was", ["paket", "signatur"])
def test_R6_download_bricht_ab(lauf, was):
    lauf.anbieten()
    lauf.u.stub.abbrechen.add(f"/api/paket/{lauf.art}/{lauf.fassung}" + (".sig" if was == "signatur" else ""))
    lauf.ausfuehren()
    lauf.nicht_installiert()


def test_R6_ssh_keygen_fehlt(u, art):
    """Nur Hook (Installer: I3)."""
    lauf = Lauf(u, "hook", art)
    lauf.anbieten()
    lauf.ausfuehren(env=u.ohne_ssh_keygen())
    lauf.nicht_installiert()


R7_FAELLE = ["absolut", "punkte_raus", "punkte_innen", "symlink", "hardlink"]


@pytest.mark.parametrize("fall", R7_FAELLE)
def test_R7_pfad_unsicher(lauf, fall):
    u = lauf.u
    ziel = u.home / "ausbruch.txt"
    eintrag = {
        "absolut": sonder(str(ziel), "datei"),
        "punkte_raus": sonder("../../../ausbruch.txt", "datei"),
        "punkte_innen": sonder("a/../b.txt", "datei"),
        "symlink": sonder("link.txt", "symlink", str(ziel)),
        "hardlink": sonder("hart.txt", "hardlink", "MANIFEST.json"),
    }[fall]
    dateien = {n: (b, 0o644) for n, b in tar_dateien(lauf.paket()).items()}
    paket = paket_bauen(dateien, sonder=[eintrag])
    lauf.anbieten(paket)
    lauf.ausfuehren()
    lauf.nicht_installiert()
    assert not ziel.exists()
    assert not (u.home / ".config" / "ausbruch.txt").exists()


def test_R8_neuer_schluessel(u):
    """Echt signiertes Hook-Paket mit neuem allowed_signers: danach gilt nur der neue Schlüssel."""
    lauf = Lauf(u, "hook", "hook")
    neu = u.keys["neu"][1]
    lauf.anbieten(u.paket("hook", 2, allowed_signers=neu))
    r = lauf.ausfuehren()
    assert r.returncode == 0, r.stderr
    assert (u.konfig / "allowed_signers").read_bytes() == neu
    # alter Schlüssel gilt nicht mehr
    u.veroeffentlichen("methode", 2)
    vorher = zustand(u)
    r, _ = u.hook("SessionStart", lauf.projekt, start=True)
    assert r.returncode == 0, r.stderr
    assert zustand(u) == vorher
    # neuer Schlüssel gilt
    u.veroeffentlichen("methode", 3, schluessel="neu")
    r, _ = u.hook("SessionStart", lauf.projekt, start=True)
    assert r.returncode == 0, r.stderr
    r = u.aktualisieren()
    assert r.returncode == 0, r.stdout + r.stderr
    assert u.fassung("methode") == 3


@pytest.mark.parametrize("fall", ["methode_paket", "hook_fremd_signiert"])
def test_R8_allowed_signers_kein_anderer_weg(u, fall):
    lauf = Lauf(u, "hook", "methode" if fall == "methode_paket" else "hook")
    vorher = (u.konfig / "allowed_signers").read_bytes()
    fremd = u.keys["fremd"][1]
    if fall == "methode_paket":
        paket = u.paket("methode", 2, dazu={"allowed_signers": (fremd, 0o644)})
        lauf.anbieten(paket)
    else:
        paket = u.paket("hook", 2, allowed_signers=fremd)
        lauf.anbieten(paket, u.signieren(paket, "hook", "fremd"))
    r = lauf.ausfuehren()
    assert r.returncode == 0, r.stderr
    assert (u.konfig / "allowed_signers").read_bytes() == vorher


def test_R1_mit_verzeichniseintraegen(lauf):
    """Wie ein normal gebautes tar: Ordner als eigene Einträge."""
    u = lauf.u
    dateien = {n: (b, 0o644) for n, b in tar_dateien(lauf.paket()).items()}
    ordner = sorted({"/".join(n.split("/")[:i]) for n in dateien for i in range(1, n.count("/") + 1)})
    paket = paket_bauen(dateien, sonder=[sonder(o + "/", "ordner") for o in ordner])
    lauf.anbieten(paket)
    r = lauf.ausfuehren()
    assert r.returncode == 0, r.stdout + r.stderr
    assert u.fassung(lauf.art) == lauf.fassung
    assert dateien_unter(u.konfig / lauf.art) == tar_dateien(paket)


@pytest.mark.parametrize("fall", ["ohne", "doppelt"])
def test_R4_manifest_fehlt_oder_doppelt(lauf, fall):
    dateien = {n: (b, 0o644) for n, b in tar_dateien(lauf.paket()).items()}
    manifest = dateien.pop("MANIFEST.json")[0]
    extra = [] if fall == "ohne" else [sonder("MANIFEST.json", "datei", inhalt=manifest),
                                       sonder("MANIFEST.json", "datei", inhalt=manifest)]
    lauf.anbieten(paket_bauen(dateien, sonder=extra))
    lauf.ausfuehren()
    lauf.nicht_installiert()


def test_R4_methode_ohne_skills(u, weg):
    lauf = Lauf(u, weg, "methode")
    dateien = {n: (b, 0o644) for n, b in tar_dateien(lauf.paket()).items() if not n.startswith(SKILLS + "/")}
    lauf.anbieten(paket_bauen(dateien))
    lauf.ausfuehren()
    lauf.nicht_installiert()


def test_R7_doppelter_pfad(lauf):
    u = lauf.u
    dateien = {n: (b, 0o644) for n, b in tar_dateien(lauf.paket()).items()}
    name = sorted(n for n in dateien if n != "MANIFEST.json")[0]
    inhalt = dateien.pop(name)[0]
    extra = [sonder(name, "datei", inhalt=inhalt), sonder(name, "datei", inhalt=b"zweiter Inhalt\n")]
    lauf.anbieten(paket_bauen(dateien, sonder=extra))
    lauf.ausfuehren()
    lauf.nicht_installiert()
    if lauf.weg == "installer":
        erlaubt = {"lizenz.json", "allowed_signers"}
        assert {p.name for p in u.konfig.iterdir()} <= erlaubt
