"""Exercise the browser pre-login CSRF handshake in login integration tests."""

from app.services.auth import WikiLogin


def stub_login(monkeypatch):
    calls = []

    def login(username, password):
        calls.append((username, password))
        return WikiLogin(username, {})

    monkeypatch.setattr("app.api.auth.wiki_clientlogin", login)
    monkeypatch.setattr(
        "app.api.auth.user_auth_info", lambda session: {"username": session["username"]}
    )
    return calls


def login_request(client, *, data, headers=None, **kwargs):
    client.base_url = "https://wiki.test"
    token = client.get("/api/auth/csrf").json()["csrf_token"]
    return client.post(
        "/api/auth/login",
        data=data,
        headers={
            "Origin": "https://wiki.test",
            "Sec-Fetch-Site": "same-origin",
            "X-CSRF-Token": token,
            **(headers or {}),
        },
        **kwargs,
    )
