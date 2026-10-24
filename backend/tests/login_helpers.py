"""Exercise the browser pre-login CSRF handshake in login integration tests."""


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
