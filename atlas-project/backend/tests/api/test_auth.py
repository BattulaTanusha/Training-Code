from fastapi.testclient import TestClient

from atlas.api.app import create_app
from atlas.ingest import IngestSettings


def _login(client: TestClient) -> dict[str, str]:
    response = client.post(
        "/auth/login",
        json={"username": "test-user", "password": "test-password"},
    )
    assert response.status_code == 200
    return response.json()


def test_login_protects_chat_and_logout_revokes_token(monkeypatch):
    monkeypatch.setenv("ATLAS_AUTH_USERNAME", "test-user")
    monkeypatch.setenv("ATLAS_AUTH_PASSWORD", "test-password")
    monkeypatch.setenv("ATLAS_JWT_SECRET", "unit-test-secret-with-enough-length")

    with TestClient(create_app(IngestSettings())) as client:
        denied = client.post("/chat/stream", json={"message": "hello"})
        assert denied.status_code == 401

        bad_login = client.post(
            "/auth/login", json={"username": "test-user", "password": "wrong"}
        )
        assert bad_login.status_code == 401

        tokens = _login(client)
        old_access = tokens["access_token"]
        old_refresh = tokens["refresh_token"]
        headers = {"Authorization": f"Bearer {old_access}"}

        me = client.get("/auth/me", headers=headers)
        assert me.status_code == 200
        assert me.json()["username"] == "test-user"

        stream = client.post(
            "/chat/stream", json={"message": "VPN issue"}, headers=headers
        )
        assert stream.status_code == 200
        assert "text/event-stream" in stream.headers["content-type"]
        assert "event: token" in stream.text

        # Refresh rotates both credentials; the previous refresh token is invalid.
        refreshed = client.post("/auth/refresh", json={"refresh_token": old_refresh})
        assert refreshed.status_code == 200
        new_tokens = refreshed.json()
        assert new_tokens["access_token"] != old_access
        assert new_tokens["refresh_token"] != old_refresh

        old_refresh_reuse = client.post(
            "/auth/refresh", json={"refresh_token": old_refresh}
        )
        assert old_refresh_reuse.status_code == 401

        # Reuse detection revokes the whole session, including the rotated access token.
        revoked = client.post(
            "/chat/stream",
            json={"message": "VPN issue"},
            headers={"Authorization": f"Bearer {new_tokens['access_token']}"},
        )
        assert revoked.status_code == 401


def test_refresh_token_rotation_and_logout(monkeypatch):
    monkeypatch.setenv("ATLAS_AUTH_USERNAME", "test-user")
    monkeypatch.setenv("ATLAS_AUTH_PASSWORD", "test-password")
    monkeypatch.setenv("ATLAS_JWT_SECRET", "unit-test-secret-with-enough-length")

    with TestClient(create_app(IngestSettings())) as client:
        tokens = _login(client)
        refreshed = client.post(
            "/auth/refresh", json={"refresh_token": tokens["refresh_token"]}
        )
        assert refreshed.status_code == 200
        current = refreshed.json()

        logout = client.post(
            "/auth/logout",
            headers={"Authorization": f"Bearer {current['access_token']}"},
        )
        assert logout.status_code == 204

        after_logout = client.post(
            "/auth/refresh", json={"refresh_token": current["refresh_token"]}
        )
        assert after_logout.status_code == 401
