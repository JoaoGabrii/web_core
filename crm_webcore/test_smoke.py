"""Non-network smoke tests for the WebCore CRM."""
import os
import re
import tempfile
from pathlib import Path

def test_login_and_first_lead():
    from fastapi.testclient import TestClient
    fd, path = tempfile.mkstemp(suffix=".sqlite3")
    os.close(fd)
    os.unlink(path)
    os.environ["DATABASE_URL"] = "sqlite:///" + path
    os.environ["SESSION_SECRET"] = "temporary-test-session-secret-only"
    os.environ["ADMIN_BOOTSTRAP_EMAIL"] = "admin@local.test"
    os.environ["ADMIN_BOOTSTRAP_PASSWORD"] = "local-test-password-1234"
    os.environ["COOKIE_SECURE"] = "false"

    # Import only after env vars are configured.
    import app as crm
    with TestClient(crm.app) as client:
        health = client.get("/healthz")
        assert health.status_code == 200, health.text
        login = client.get("/login")
        assert login.status_code == 200, login.text
        assert "wc-login-symbol" in login.text, "Approved orbital logo missing on login"
        assert "webcore-orbit.webp" in login.text, "Logo asset not linked"
        assert 'rel="icon"' in login.text, "CRM favicon missing"
        icon_response = client.get("/assets/webcore-orbit.webp")
        assert icon_response.status_code == 200 and len(icon_response.content) > 500

        m = re.search(r'name="csrf" value="([^"]+)"', login.text)
        assert m, "CSRF token not present on login form"
        response = client.post(
            "/login",
            data={"csrf": m.group(1), "email": "admin@local.test", "password": "local-test-password-1234"},
            follow_redirects=False
        )
        assert response.status_code == 303, response.text
        # The sidebar should use the same brand identity.\n        sidebar = client.get("/leads")\n        assert "wc-logo-symbol" in sidebar.text\n        dashboard = client.get("/")
        assert dashboard.status_code == 200, dashboard.text
        listed = client.get("/leads")
        assert listed.status_code == 200, listed.text
        csrf = re.search(r'name="csrf" value="([^"]+)"', listed.text)
        assert csrf
        new = client.post(
            "/leads/new",
            data={"csrf": csrf.group(1), "name": "Empresa Demo", "company": "Empresa Demo", "phone": "(18) 99999-1234", "source": "Prospecção"},
            follow_redirects=False
        )
        assert new.status_code == 303, new.text
        existing = client.get("/leads")
        assert "Empresa Demo" in existing.text
        # Full commercial workspace is linked and loads on an empty account.
        for route, label in [
            ("/metricas", "Métricas comerciais"),
            ("/funil", "Funil comercial"),
            ("/inbox", "Inbox"),
            ("/servicos", "Serviços e valores"),
            ("/negocios", "Propostas e valores"),
            ("/agenda", "Reuniões e apresentações"),
        ]:
            resp = client.get(route)
            assert resp.status_code == 200, (route, resp.status_code, resp.text[:500])
            assert label in resp.text, (route, resp.text[:350])
        # Admin creates a catalog service. Price and monthly fee must persist.
        catalog = client.post(
            "/servicos", follow_redirects=False,
            data={"csrf": csrf.group(1), "name": "Site institucional",
                  "category": "Site institucional", "price": "2.500,00",
                  "monthly": "120,00", "description": "Projeto e painel de controle"},
        )
        assert catalog.status_code == 303, catalog.text
        with crm.DB() as db:
            from commercial import Service
            service = db.query(Service).filter_by(name="Site institucional").first()
            assert service and service.price_cents == 250000 and service.monthly_cents == 12000
            lead = db.query(crm.Lead).filter_by(name="Empresa Demo").one()
            lead_id, service_id = lead.id, service.id
        offer = client.post(
            "/negocios", follow_redirects=False,
            data={"csrf": csrf.group(1), "lead_id": lead_id,
                  "service_id": service_id, "setup": "3.000,00", "monthly": "150,00",
                  "notes": "Duas unidades"},
        )
        assert offer.status_code == 303, offer.text
        assert "3.000,00" in client.get("/negocios?lead=" + str(lead_id)).text
        # Meeting must carry service and value, not just a generic link.
        meeting = client.post(
            "/agenda", follow_redirects=False,
            data={"csrf": csrf.group(1), "lead_id": lead_id,
                  "service_id": service_id, "starts_at": "2026-12-04T15:30",
                  "subject": "Apresentação", "expected": "3.000,00",
                  "monthly": "150,00", "meet_url": "https://meet.google.com/abc-defg-hij",
                  "notes": "Mostrar catálogo"},
        )
        assert meeting.status_code == 303, meeting.text
        agenda = client.get("/agenda?lead=" + str(lead_id))
        assert "Site institucional" in agenda.text and "3.000,00" in agenda.text
        inbox = client.get("/inbox?lead=" + str(lead_id))
        assert inbox.status_code == 200
        assert "Site institucional" in inbox.text
        conv = client.get("/api/inbox/conversation/" + str(lead_id))
        assert conv.status_code == 200 and "html" in conv.json()
        funnel = client.get("/funil")
        assert "Empresa Demo" in funnel.text
        moved = client.post(
            "/funil/mover", follow_redirects=False,
            data={"csrf":csrf.group(1),"lead_id":lead_id,"stage":"Proposta enviada"},
        )
        assert moved.status_code == 303
        with crm.DB() as db:
            assert db.get(crm.Lead,lead_id).stage == "Proposta enviada"
    Path(path).unlink(missing_ok=True)

if __name__ == "__main__":
    test_login_and_first_lead()
    print("Smoke test passed")
