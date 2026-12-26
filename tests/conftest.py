import pytest
from helfer import Umgebung, schluessel_erzeugen
from stub import Stub


@pytest.fixture(scope="session")
def keys(tmp_path_factory):
    """Testschlüssel: ki-ping (gilt), fremd, neu (R8). {name: (privat, allowed_signers-Zeile)}."""
    ordner = tmp_path_factory.mktemp("schluessel")
    return {n: schluessel_erzeugen(ordner, n) for n in ("ki-ping", "fremd", "neu")}


@pytest.fixture
def stub():
    s = Stub()
    yield s
    s.stop()


@pytest.fixture
def u(tmp_path, stub, keys):
    return Umgebung(tmp_path, stub, keys)


@pytest.fixture
def installiert(u):
    """Claude Code vorhanden, hook und methode Fassung 1 installiert, Anfragen geleert."""
    u.werkzeug_anlegen("claude")
    u.veroeffentlichen("hook", 1)
    u.veroeffentlichen("methode", 1)
    r = u.installieren(u.stub.code())
    assert r.returncode == 0, r.stdout + r.stderr
    u.stub.anfragen.clear()
    return u
