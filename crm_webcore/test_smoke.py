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
        m = re.search(r'name="csrf" value="([^"]+)"', login.text)
        assert m, "CSRF token not present on login form"
        response = client.post(
            "/login",
            data={"csrf": m.group(1), "email": "admin@local.test", "password": "local-test-password-1234"},
            follow_redirects=False
        )
        assert response.status_code == 303, response.text
        dashboard = client.get("/")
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
    Path(path).unlink(missing_ok=True)

if __name__ == "__main__":
    test_login_and_first_lead()
    print("Smoke test passed")
