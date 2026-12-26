"""Prüft Stub und Paket-/Signatur-Helfer selbst (Auftrag), damit rote Tests am Code liegen."""
import io
import json
import tarfile
import urllib.error
import urllib.request

import pytest
from helfer import paket_bauen, pruefen, sonder


def anfrage(stub, methode, pfad, daten=None, schluessel=None):
    body = None if daten is None else json.dumps(daten).encode()
    req = urllib.request.Request(stub.url + pfad, data=body, method=methode)
    if schluessel:
        req.add_header("Authorization", f"Bearer {schluessel}")
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()


def test_stub_einloesen_melden_paket(u):
    s = u.stub
    paket, sig = u.veroeffentlichen("methode", 2)
    code = s.code()
    st, body = anfrage(s, "POST", "/api/einloesen", {"code": code})
    assert st == 200
    antwort = json.loads(body)
    assert antwort["salt"] == s.salt
    assert anfrage(s, "POST", "/api/einloesen", {"code": code})[0] == 410
    assert anfrage(s, "POST", "/api/einloesen", {"code": "unbekannt"})[0] == 410
    k = antwort["schluessel"]
    assert anfrage(s, "POST", "/api/melden", {}, None)[0] == 401
    st, body = anfrage(s, "POST", "/api/melden", {}, k)
    assert json.loads(body) == {"status": "gueltig", "hook": 0, "methode": 2}
    assert anfrage(s, "GET", "/api/paket/methode/2", schluessel=k) == (200, paket)
    assert anfrage(s, "GET", "/api/paket/methode/2.sig", schluessel=k) == (200, sig)
    assert anfrage(s, "GET", "/api/paket/methode/2")[0] == 401
    s.status = "gesperrt"
    st, body = anfrage(s, "POST", "/api/melden", {}, k)
    assert json.loads(body)["methode"] is None
    assert anfrage(s, "GET", "/api/paket/methode/2", schluessel=k)[0] == 403


def test_stub_abbruch(u):
    s = u.stub
    u.veroeffentlichen("hook", 1)
    s.schluessel.append("k")
    s.abbrechen.add("/api/paket/hook/1")
    req = urllib.request.Request(s.url + "/api/paket/hook/1", headers={"Authorization": "Bearer k"})
    with pytest.raises(Exception), urllib.request.urlopen(req, timeout=10) as r:
        r.read()


def test_paket_deterministisch_und_signatur(u, keys):
    a = u.paket("methode", 3)
    assert a == u.paket("methode", 3)
    with tarfile.open(fileobj=io.BytesIO(a), mode="r:gz") as tar:
        namen = [m.name for m in tar.getmembers()]
        assert namen == sorted(namen)
        assert all(m.mtime == 0 and m.uid == 0 and m.gid == 0 for m in tar.getmembers())
        assert json.loads(tar.extractfile("MANIFEST.json").read()) == {"art": "methode", "fassung": 3}
    sig = u.signieren(a, "methode")
    gilt = keys["ki-ping"][1]
    assert pruefen(a, sig, gilt, "ki-ping-methode", u.tmp) == 0
    assert pruefen(a + b"x", sig, gilt, "ki-ping-methode", u.tmp) != 0
    assert pruefen(a, sig, gilt, "ki-ping-hook", u.tmp) != 0
    assert pruefen(a, u.signieren(a, "methode", "fremd"), gilt, "ki-ping-methode", u.tmp) != 0


def test_paket_sonderpfade(u):
    p = paket_bauen({}, "methode", 1, sonder=[sonder("/abs/x", "datei"), sonder("l", "symlink", "/etc"),
                                              sonder("h", "hardlink", "MANIFEST.json")])
    with tarfile.open(fileobj=io.BytesIO(p), mode="r:gz") as tar:
        m = {x.name: x for x in tar.getmembers()}
    assert "/abs/x" in m and m["l"].issym() and m["h"].islnk()
