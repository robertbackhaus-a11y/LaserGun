# Copyright (C) 2026 Christian Holz
# SPDX-License-Identifier: GPL-3.0-or-later
"""SEC-01 – Schutz der Schreib-API vor fremden Webseiten, DNS-Rebinding und falschen Content-Types.

Alles läuft über den Flask-Testclient; weder eine Netzfreigabe noch ein echtes Netzwerk sind nötig.
Fernzugriffe werden über REMOTE_ADDR simuliert, Hostnamen über base_url bzw. Header.
"""
import os
import socket
import unittest
from unittest import mock

import app
from tests.apicase import REMOTE, ApiCase

EVIL = {"Origin": "http://evil.example"}


class HostValidation(ApiCase):
    def get(self, base_url, **kw):
        return self.c.get("/api/state", base_url=base_url, **kw)

    def test_local_host_names_pass(self):
        for base in ("http://localhost", "http://localhost:5001", "http://127.0.0.1:5001", "http://[::1]:5001"):
            self.assertEqual(self.get(base).status_code, 200, base)

    def test_lan_addresses_pass_without_loopback_checks(self):
        app.settings["net_enabled"] = True
        for base in ("http://192.168.1.20:5001", "http://10.0.0.7:5001", "http://[fe80::1]:5001"):
            self.assertEqual(self.get(base, environ_overrides=REMOTE).status_code, 200, base)

    def test_own_hostname_passes(self):
        own = socket.gethostname().lower()
        self.assertEqual(self.get(f"http://{own}:5001").status_code, 200)
        self.assertEqual(self.get(f"http://{own}.local:5001").status_code, 200)

    def test_rebinding_host_is_rejected_even_from_loopback(self):
        r = self.get("http://evil.example:5001")
        self.assertEqual(r.status_code, 403)
        self.assertIn("error", r.get_json())
        self.assertEqual(self.c.get("/", base_url="http://evil.example:5001").status_code, 403)

    def test_rebinding_host_cannot_change_state(self):
        r = self.c.post("/api/net", json={"enabled": True, "password": "abcd"}, base_url="http://evil.example:5001")
        self.assertEqual(r.status_code, 403)
        self.assertFalse(app.settings["net_enabled"])
        self.assertIsNone(app.settings["net_pw"])

    def test_port_mismatch_is_rejected(self):
        self.assertEqual(self.get("http://localhost:6000").status_code, 403)
        app.BIND["port"] = 6000
        self.assertEqual(self.get("http://localhost:6000").status_code, 200)

    def test_malformed_host_headers(self):
        for bad in ("", "local host", "user@localhost", "localhost/..", "localhost:abc", "[::1"):
            r = self.c.get("/api/state", headers={"Host": bad})
            self.assertIn(r.status_code, (400, 403), repr(bad))

    def test_extra_hosts_from_environment(self):
        self.assertEqual(self.get("http://trainingspc.fritz.box:5001").status_code, 403)
        with mock.patch.dict(os.environ, {"LASERGUN_ALLOWED_HOSTS": "Foo.example, trainingspc.fritz.box"}):
            self.assertEqual(self.get("http://trainingspc.fritz.box:5001").status_code, 200)
            self.assertEqual(self.get("http://foo.example").status_code, 200)
            self.assertEqual(self.get("http://bar.example").status_code, 403)

    def test_page_requests_get_plain_text_errors(self):
        r = self.c.get("/", base_url="http://evil.example")
        self.assertEqual((r.status_code, r.mimetype), (403, "text/plain"))


class OriginValidation(ApiCase):
    def test_foreign_origin_is_rejected_for_every_writing_method(self):
        for method, path in (("post", "/api/test/clear"), ("post", "/api/settings"), ("post", "/api/net"),
                             ("post", "/api/restart"), ("post", "/api/session/start"), ("delete", "/api/sessions/1"),
                             ("post", "/login")):
            r = getattr(self.c, method)(path, json={}, headers=EVIL)
            self.assertEqual(r.status_code, 403, f"{method} {path}")

    def test_simple_cross_site_post_is_blocked(self):
        # text/plain-Formular einer fremden Seite: früher von get_json(force=True) akzeptiert
        r = self.c.post("/api/net", data='{"enabled": true, "password": "abcd"}', content_type="text/plain", headers=EVIL)
        self.assertEqual(r.status_code, 403)
        self.assertFalse(app.settings["net_enabled"])
        self.assertIsNone(app.settings["net_pw"])
        r = self.c.post("/api/restart", headers=EVIL)
        self.assertEqual(r.status_code, 403)

    def test_origin_null_and_garbage_rejected(self):
        for origin in ("null", "file://", "ftp://localhost", "http://", "javascript:alert(1)", "http://[::1"):
            r = self.c.post("/api/test/clear", json={}, headers={"Origin": origin})
            self.assertEqual(r.status_code, 403, origin)

    def test_same_origin_passes(self):
        for base in ("http://localhost", "http://localhost:5001", "http://127.0.0.1:5001"):
            r = self.c.post("/api/test/clear", json={}, base_url=base, headers={"Origin": base})
            self.assertEqual(r.status_code, 200, base)

    def test_origin_with_other_port_or_host_is_rejected(self):
        for origin in ("http://localhost:3000", "http://127.0.0.1:5001", "http://localhost.evil.example:5001"):
            r = self.c.post("/api/test/clear", json={}, base_url="http://localhost:5001", headers={"Origin": origin})
            self.assertEqual(r.status_code, 403, origin)

    def test_scheme_is_not_compared(self):
        # Der Server spricht nur HTTP; Host und Port müssen übereinstimmen (z. B. TLS-Proxy bleibt möglich).
        r = self.c.post("/api/test/clear", json={}, base_url="http://localhost:5001", headers={"Origin": "https://localhost:5001"})
        self.assertEqual(r.status_code, 200)

    def test_fetch_metadata_cross_site_is_rejected(self):
        r = self.c.post("/api/test/clear", json={}, headers={"Sec-Fetch-Site": "cross-site"})
        self.assertEqual(r.status_code, 403)
        r = self.c.post("/api/test/clear", json={}, headers={"Sec-Fetch-Site": "same-origin"})
        self.assertEqual(r.status_code, 200)

    def test_requests_without_origin_still_work(self):
        # Qt (Flask-Testclient), run.py (urllib) und curl senden keinen Origin-Header
        self.assertEqual(self.c.post("/api/test/clear", json={}).status_code, 200)
        self.assertEqual(self.c.delete("/api/sessions/9999").status_code, 200)

    def test_get_requests_are_not_origin_checked(self):
        self.assertEqual(self.c.get("/api/state", headers=EVIL).status_code, 200)

    def test_lan_controller_with_matching_origin(self):
        app.settings["net_enabled"] = True
        self.jpost("/api/net", {"password": "abcd"})
        base = "http://192.168.1.20:5001"
        with mock.patch.object(app.time, "sleep"):
            r = self.c.post("/login", data={"pw": "abcd"}, base_url=base, headers={"Origin": base}, environ_overrides=REMOTE)
        self.assertEqual(r.status_code, 302)
        r = self.c.post("/api/test/clear", json={}, base_url=base, headers={"Origin": base}, environ_overrides=REMOTE)
        self.assertEqual(r.status_code, 200)
        r = self.c.post("/api/test/clear", json={}, base_url=base, headers=EVIL, environ_overrides=REMOTE)
        self.assertEqual(r.status_code, 403)

    def test_origin_check_precedes_role_check(self):
        app.settings["net_enabled"] = True
        r = self.c.post("/api/test/clear", json={}, headers=EVIL, environ_overrides=REMOTE)
        self.assertEqual(r.status_code, 403)
        self.assertNotIn("Zuschauer", r.get_json()["error"])


class ContentTypes(ApiCase):
    def test_json_endpoints_reject_other_content_types(self):
        for ct in ("text/plain", "application/x-www-form-urlencoded", "multipart/form-data; boundary=x", "text/html"):
            r = self.c.post("/api/settings", data='{"threshold": 10}', content_type=ct)
            self.assertEqual(r.status_code, 415, ct)
            self.assertIn("application/json", r.get_json()["error"])
        self.assertEqual(app.settings["threshold"], 45)

    def test_json_with_charset_is_accepted(self):
        r = self.c.post("/api/settings", data='{"threshold": 50}', content_type="application/json; charset=utf-8")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(app.settings["threshold"], 50)
        self.jpost("/api/settings", {"threshold": 45})

    def test_invalid_json_is_400(self):
        for body in ("{", "not json", "", "[1, 2]", "42", '"text"', "null"):
            r = self.c.post("/api/settings", data=body, content_type="application/json")
            self.assertEqual(r.status_code, 400, repr(body))
            self.assertIn("error", r.get_json())

    def test_every_json_route_rejects_a_non_object(self):
        for path in ("/api/net", "/api/fit", "/api/session/start", "/api/settings", "/api/camera", "/api/exposure",
                     "/api/sim/preview", "/api/sim/start", "/api/game/style", "/api/game/preview", "/api/game/start",
                     "/api/drill/start"):
            r = self.c.post(path, data="[]", content_type="application/json")
            self.assertEqual(r.status_code, 400, path)
            r = self.c.post(path, data="{}", content_type="text/plain")
            self.assertEqual(r.status_code, 415, path)

    def test_bodyless_posts_keep_working(self):
        r = self.c.post("/api/session/stop")
        self.assertEqual((r.status_code, r.get_json()["error"]), (400, "Keine Session aktiv."))
        self.assertEqual(self.c.post("/api/test/clear").status_code, 200)

    def test_json_body_on_routes_that_ignore_it_is_fine(self):
        self.assertEqual(self.c.post("/api/test/clear", json={"x": 1}).status_code, 200)

    def test_foreign_content_type_on_bodyless_route_with_body_is_rejected(self):
        r = self.c.post("/api/test/clear", data="x=1", content_type="application/x-www-form-urlencoded")
        self.assertEqual(r.status_code, 415)

    def test_login_form_still_works_and_json_is_rejected(self):
        r = self.c.post("/login", data={"pw": "x"})
        self.assertEqual(r.status_code, 200)
        r = self.c.post("/login", json={"pw": "x"})
        self.assertEqual(r.status_code, 415)

    def test_error_responses_are_json_for_api_paths(self):
        r = self.c.get("/api/gibtsnicht")
        self.assertEqual((r.status_code, r.mimetype), (404, "application/json"))
        r = self.c.put("/api/state", json={})
        self.assertEqual((r.status_code, r.mimetype), (405, "application/json"))
        self.assertEqual(self.c.get("/seite-gibtsnicht").mimetype, "text/html")


class LocalVersusNetwork(ApiCase):
    def test_remote_roles_are_unchanged(self):
        r = self.c.get("/api/state", environ_overrides=REMOTE)
        self.assertEqual(r.status_code, 403)                   # Freigabe aus
        app.settings["net_enabled"] = True
        self.assertEqual(self.c.get("/api/state", environ_overrides=REMOTE).get_json()["access"]["role"], "viewer")
        r = self.c.post("/api/test/clear", json={}, environ_overrides=REMOTE)
        self.assertEqual(r.status_code, 403)
        self.assertIn("Zuschauer", r.get_json()["error"])

    def test_loopback_variants_count_as_local(self):
        for addr in ("127.0.0.1", "::1", "::ffff:127.0.0.1"):
            s = self.c.get("/api/state", environ_overrides={"REMOTE_ADDR": addr}).get_json()
            self.assertEqual(s["access"]["role"], "local", addr)

    def test_non_loopback_and_garbage_addresses_count_as_remote(self):
        for addr in ("192.168.1.1", "::ffff:192.168.1.1", "fe80::1", "unbekannt", ""):
            r = self.c.get("/api/state", environ_overrides={"REMOTE_ADDR": addr})
            self.assertEqual(r.status_code, 403, addr)          # Freigabe aus → abgewiesen

    def test_local_only_endpoints_remain_local_only(self):
        app.settings["net_enabled"] = True
        for path in ("/api/net", "/api/restart"):
            r = self.c.post(path, json={}, environ_overrides=REMOTE)
            self.assertEqual((r.status_code, r.get_json()["error"]), (403, "Nur am Rechner selbst."))


class QtPathUnaffected(ApiCase):
    """Die Qt-Oberfläche ruft die API über den Testclient ohne Origin auf (siehe desktop.GET/POST/DELETE)."""

    def test_calls_as_issued_by_desktop_py(self):
        self.assertEqual(self.c.get("/api/state").status_code, 200)
        self.assertEqual(self.c.post("/api/settings", json={"threshold": 45}).status_code, 200)
        self.assertEqual(self.c.post("/api/hit/delete_last", json={}).status_code, 200)
        self.assertEqual(self.c.delete("/api/sessions/1").status_code, 200)
        self.assertEqual(self.c.get("/diag").status_code, 200)
        self.assertEqual(self.c.get("/sim/pdf?real=5&sim=25&stage=all").status_code, 200)

    def test_single_instance_probe_as_issued_by_run_py(self):
        # run.py: urllib mit Host 127.0.0.1:<PORT>, Content-Type JSON, Body {}
        r = self.c.get("/api/state", base_url="http://127.0.0.1:5001")
        self.assertEqual(r.status_code, 200)


if __name__ == "__main__":
    unittest.main()
