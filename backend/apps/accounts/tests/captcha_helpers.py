from unittest.mock import patch


def captcha_payload(client, **headers):
    with patch("apps.accounts.login_security.new_code", return_value="A2B3C"):
        response = client.get("/api/auth/captcha/", **headers)
    assert response.status_code == 200, response.json()
    return {"captcha_id": response.data["captcha_id"], "captcha_answer": "A2B3C"}
