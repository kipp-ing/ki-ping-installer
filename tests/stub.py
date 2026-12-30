"""Teststub des Lizenzdienstes nach spec/01-lizenzdienst.md (Schnittstelle), eine Lizenz.

Einstellbar: Status, neueste Fassungen, Pakete und Signaturen, Verzögerung, Fehlercode,
abgebrochene Downloads. Jede Anfrage steht in `anfragen`.
"""
import json
import re
import secrets
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


class Stub:
    def __init__(self):
        self.salt = secrets.token_hex(16)
        self.name = "Erika Muster"
        self.codes = {}            # code -> eingelöst (bool)
        self.schluessel = []       # ausgegebene Schlüssel
        self.status = "gueltig"
        self.fassung = {"hook": 0, "methode": 0}
        self.pakete = {}           # (art, fassung) -> bytes
        self.signaturen = {}       # (art, fassung) -> bytes
        self.verzoegerung = 0.0    # Sekunden, jede Anfrage
        self.verzoegerung_paket = 0.0
        self.zusatz = {}           # weitere Felder in der Antwort auf melden (H10)
        self.melden_roh = None     # roher Body der Antwort auf melden, Code 200 (H4)
        self.fehler = None         # HTTP-Code für jede API-Antwort
        self.abbrechen = set()     # Pfade, deren Download mittendrin abbricht
        self.anfragen = []         # {methode, pfad, kopf, body}
        stub = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *a):
                pass

            def do_GET(self):
                stub._bearbeiten(self, "GET")

            def do_POST(self):
                stub._bearbeiten(self, "POST")

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        self._faden = threading.Thread(target=self.server.serve_forever, daemon=True)
        self._faden.start()

    # Einstellen

    def code(self):
        c = secrets.token_urlsafe(16)
        self.codes[c] = False
        return c

    def veroeffentlichen(self, art, fassung, paket, signatur):
        """Paket und Signatur (None: fehlt) ablegen, Fassung wird die neueste."""
        self.pakete[(art, fassung)] = paket
        if signatur is None:
            self.signaturen.pop((art, fassung), None)
        else:
            self.signaturen[(art, fassung)] = signatur
        self.fassung[art] = fassung

    def stop(self):
        self.server.shutdown()
        self.server.server_close()

    def api(self, pfad):
        """Anfragen an einen Pfad (Präfix)."""
        return [a for a in self.anfragen if a["pfad"].startswith(pfad)]

    # Schnittstelle

    def _bearbeiten(self, h, methode):
        laenge = int(h.headers.get("Content-Length") or 0)
        body = h.rfile.read(laenge) if laenge else b""
        self.anfragen.append({"methode": methode, "pfad": h.path,
                              "kopf": {k.lower(): v for k, v in h.headers.items()}, "body": body})
        if self.verzoegerung:
            time.sleep(self.verzoegerung)
        if self.fehler:
            return self._senden(h, self.fehler, b"{}")
        pfad = h.path
        if methode == "POST" and pfad == "/api/einloesen":
            return self._einloesen(h, body)
        if methode == "POST" and pfad == "/api/melden":
            return self._melden(h, body)
        m = re.fullmatch(r"/api/paket/(hook|methode)/(\d+)(\.sig)?", pfad)
        if methode == "GET" and m:
            return self._paket(h, m.group(1), int(m.group(2)), bool(m.group(3)))
        return self._senden(h, 404, b"{}")

    def _gueltiger_schluessel(self, h):
        kopf = h.headers.get("Authorization", "")
        return kopf.startswith("Bearer ") and kopf[7:] in self.schluessel

    def _einloesen(self, h, body):
        try:
            code = json.loads(body).get("code")
        except ValueError:
            code = None
        if code not in self.codes or self.codes[code]:
            return self._senden(h, 410, b'{"fehler": "Link ungueltig"}')
        self.codes[code] = True
        s = secrets.token_hex(32)
        self.schluessel.append(s)
        return self._json(h, 200, {"schluessel": s, "salt": self.salt, "name": self.name})

    def _melden(self, h, body):
        if not self._gueltiger_schluessel(h):
            return self._senden(h, 401, b"{}")
        if self.melden_roh is not None:
            return self._senden(h, 200, self.melden_roh)
        methode = self.fassung["methode"] if self.status == "gueltig" else None
        return self._json(h, 200, {**self.zusatz, "status": self.status, "hook": self.fassung["hook"],
                                   "methode": methode})

    def _paket(self, h, art, fassung, sig):
        if not self._gueltiger_schluessel(h):
            return self._senden(h, 401, b"{}")
        if art == "methode" and self.status != "gueltig":
            return self._senden(h, 403, b"{}")
        if self.verzoegerung_paket:
            time.sleep(self.verzoegerung_paket)
        daten = (self.signaturen if sig else self.pakete).get((art, fassung))
        if daten is None:
            return self._senden(h, 404, b"{}")
        if h.path in self.abbrechen:
            h.send_response(200)
            h.send_header("Content-Type", "application/octet-stream")
            h.send_header("Content-Length", str(len(daten)))
            h.end_headers()
            h.wfile.write(daten[: len(daten) // 2])
            h.wfile.flush()
            h.close_connection = True
            return
        return self._senden(h, 200, daten, "application/octet-stream")

    def _json(self, h, code, daten):
        return self._senden(h, code, json.dumps(daten).encode())

    def _senden(self, h, code, daten, typ="application/json"):
        h.send_response(code)
        h.send_header("Content-Type", typ)
        h.send_header("Content-Length", str(len(daten)))
        h.end_headers()
        h.wfile.write(daten)
