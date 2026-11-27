"""reCAPTCHA Enterprise（checkbox キー = 旧 v2 相当）デモ

AWS Lambda Function URL（AuthType: NONE）で動作するサンプル。
- HTTP Basic 認証（既定: admin / admin）でページ全体を保護
- その内側にログイン ID / パスワード（既定: admin / admin）のダミーログイン画面
- reCAPTCHA のトークンをサーバー側で Enterprise Assessments API に検証依頼し、
  成功したら「ログイン成功」とだけ表示する

環境変数:
    RECAPTCHA_SITE_KEY     reCAPTCHA Enterprise のサイトキー（公開情報）
    RECAPTCHA_PROJECT_ID   GCP プロジェクト ID（例: okamo1-153103）
    RECAPTCHA_API_KEY      Assessments API 用の Google API キー（サーバー側のみ）
    RECAPTCHA_ACTION       期待する action 名（既定: LOGIN）
    BASIC_USER / BASIC_PASS   Basic 認証の資格情報（既定: admin / admin）
    LOGIN_USER / LOGIN_PASS   ログインフォームの資格情報（既定: admin / admin）
"""

from __future__ import annotations

import base64
import binascii
import hmac
import html
import json
import os
import urllib.error
import urllib.parse
import urllib.request

SITE_KEY = os.environ.get("RECAPTCHA_SITE_KEY", "")
PROJECT_ID = os.environ.get("RECAPTCHA_PROJECT_ID", "")
API_KEY = os.environ.get("RECAPTCHA_API_KEY", "")
ACTION = os.environ.get("RECAPTCHA_ACTION", "LOGIN")

BASIC_USER = os.environ.get("BASIC_USER", "admin")
BASIC_PASS = os.environ.get("BASIC_PASS", "admin")
LOGIN_USER = os.environ.get("LOGIN_USER", "admin")
LOGIN_PASS = os.environ.get("LOGIN_PASS", "admin")

ASSESSMENT_URL = "https://recaptchaenterprise.googleapis.com/v1/projects/{project}/assessments"


# --------------------------------------------------------------------------- #
# HTTP ヘルパー
# --------------------------------------------------------------------------- #
def _response(status: int, body: str, extra_headers: dict[str, str] | None = None) -> dict:
    headers = {
        "Content-Type": "text/html; charset=utf-8",
        "Cache-Control": "no-store",
        "X-Content-Type-Options": "nosniff",
        "X-Frame-Options": "DENY",
        "Referrer-Policy": "no-referrer",
    }
    if extra_headers:
        headers.update(extra_headers)
    return {
        "statusCode": status,
        "headers": headers,
        "body": body,
        "isBase64Encoded": False,
    }


def _basic_auth_ok(headers: dict[str, str]) -> bool:
    lowered = {str(k).lower(): str(v) for k, v in (headers or {}).items()}
    auth = lowered.get("authorization", "")
    scheme, _, encoded = auth.partition(" ")
    if scheme.lower() != "basic" or not encoded:
        return False
    try:
        decoded = base64.b64decode(encoded, validate=True).decode("utf-8")
    except (binascii.Error, UnicodeDecodeError):
        return False
    user, _, password = decoded.partition(":")
    return hmac.compare_digest(user, BASIC_USER) and hmac.compare_digest(password, BASIC_PASS)


# --------------------------------------------------------------------------- #
# 画面
# --------------------------------------------------------------------------- #
LOGIN_PAGE = """<!DOCTYPE html>
<html lang="ja">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>サンプルログイン</title>
<script src="https://www.google.com/recaptcha/enterprise.js" async defer></script>
<style>
  :root {{ color-scheme: light; }}
  * {{ box-sizing: border-box; }}
  body {{
    margin: 0; min-height: 100vh; display: grid; place-items: center;
    background: #f2f4f8; color: #1f2933;
    font-family: system-ui, -apple-system, "Segoe UI", "Hiragino Sans", "Noto Sans JP", sans-serif;
  }}
  .card {{
    width: min(420px, calc(100vw - 32px)); background: #fff; border-radius: 12px;
    padding: 32px 28px; box-shadow: 0 10px 30px rgba(15, 23, 42, .12);
  }}
  h1 {{ margin: 0 0 6px; font-size: 22px; }}
  .hint {{ margin: 0 0 20px; font-size: 13px; color: #64748b; }}
  label {{ display: block; margin-bottom: 14px; font-size: 14px; font-weight: 600; }}
  input[type=text], input[type=password] {{
    display: block; width: 100%; margin-top: 6px; padding: 10px 12px;
    border: 1px solid #cbd5e1; border-radius: 8px; font-size: 15px;
  }}
  input:focus {{ outline: 2px solid #2563eb; outline-offset: 1px; border-color: #2563eb; }}
  .g-recaptcha {{ margin: 18px 0; }}
  button {{
    width: 100%; padding: 12px; border: 0; border-radius: 8px;
    background: #2563eb; color: #fff; font-size: 15px; font-weight: 700; cursor: pointer;
  }}
  button:disabled {{ background: #94a3b8; cursor: not-allowed; }}
  .error {{
    margin: 0 0 16px; padding: 10px 12px; border-radius: 8px;
    background: #fef2f2; border: 1px solid #fecaca; color: #b91c1c; font-size: 13px;
  }}
</style>
</head>
<body>
<main class="card">
  <h1>サンプルログイン</h1>
  <p class="hint">Basic 認証の内側にあるダミーログイン画面です（ID / パスワード: admin / admin）。</p>
  {error}
  <form action="login" method="post" autocomplete="off">
    <label>ログイン ID
      <input type="text" name="username" required autofocus>
    </label>
    <label>パスワード
      <input type="password" name="password" required>
    </label>
    <div class="g-recaptcha"
         data-sitekey="{site_key}"
         data-action="{action}"
         data-callback="onRecaptchaSuccess"
         data-expired-callback="onRecaptchaExpired"></div>
    <button type="submit" id="submit" disabled>ログイン</button>
  </form>
</main>
<script>
  function onRecaptchaSuccess() {{ document.getElementById('submit').disabled = false; }}
  function onRecaptchaExpired() {{ document.getElementById('submit').disabled = true; }}
</script>
</body>
</html>
"""

SUCCESS_PAGE = """<!DOCTYPE html>
<html lang="ja">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>ログイン成功</title>
<style>
  body {{
    margin: 0; min-height: 100vh; display: grid; place-items: center;
    background: #f0fdf4; color: #14532d;
    font-family: system-ui, -apple-system, "Segoe UI", "Hiragino Sans", "Noto Sans JP", sans-serif;
  }}
  h1 {{ font-size: 32px; margin: 0; }}
</style>
</head>
<body><h1>ログイン成功</h1></body>
</html>
"""


def _login_page(error: str | None = None) -> str:
    error_html = f'<p class="error">{html.escape(error)}</p>' if error else ""
    return LOGIN_PAGE.format(
        error=error_html,
        site_key=html.escape(SITE_KEY, quote=True),
        action=html.escape(ACTION, quote=True),
    )


def _unauthorized() -> dict:
    body = (
        "<!DOCTYPE html><html lang=\"ja\"><head><meta charset=\"utf-8\">"
        "<title>401 Unauthorized</title></head><body>"
        "<h1>401 Unauthorized</h1><p>Basic 認証が必要です。</p></body></html>"
    )
    return _response(401, body, {"WWW-Authenticate": 'Basic realm="recaptcha-v2-demo", charset="UTF-8"'})


# --------------------------------------------------------------------------- #
# サーバー側検証（reCAPTCHA Enterprise Assessments API）
# --------------------------------------------------------------------------- #
def _create_assessment(token: str) -> dict:
    url = ASSESSMENT_URL.format(project=urllib.parse.quote(PROJECT_ID, safe=""))
    if API_KEY:
        url += "?key=" + urllib.parse.quote(API_KEY, safe="")

    payload = {
        "event": {
            "token": token,
            "siteKey": SITE_KEY,
            "expectedAction": ACTION,
        }
    }
    request = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json; charset=utf-8"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=5) as response:
            return json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "replace")[:400]
        raise RuntimeError(f"Assessments API error ({exc.code}): {detail}") from None


def _verify_token(token: str) -> tuple[bool, str]:
    """トークンを検証し (成功可否, 失敗理由) を返す。"""
    if not token:
        return False, "reCAPTCHA のチェックが未完了です。チェックボックスを押してください。"
    if not (SITE_KEY and PROJECT_ID):
        return False, "サーバー側の reCAPTCHA 設定が不足しています（環境変数を確認してください）。"

    try:
        result = _create_assessment(token)
    except Exception as exc:  # noqa: BLE001 - デモなので理由をそのまま画面に出す
        print(f"[recaptcha] assessment failed: {exc}")
        return False, "reCAPTCHA の検証に失敗しました。しばらくしてから再度お試しください。"

    token_props = result.get("tokenProperties", {}) or {}
    risk = result.get("riskAnalysis", {}) or {}
    print(
        "[recaptcha] valid=%s action=%s hostname=%s score=%s reasons=%s"
        % (
            token_props.get("valid"),
            token_props.get("action"),
            token_props.get("hostname"),
            risk.get("score"),
            ",".join(risk.get("reasons", []) or []),
        )
    )

    if not token_props.get("valid"):
        return False, "reCAPTCHA のトークンが無効です。もう一度チェックしてください。"
    if token_props.get("action") != ACTION:
        return False, "reCAPTCHA の action が一致しません。"

    return True, ""


# --------------------------------------------------------------------------- #
# Lambda ハンドラ
# --------------------------------------------------------------------------- #
def handler(event, context):  # noqa: ARG001 - context は未使用
    headers = event.get("headers") or {}
    if not _basic_auth_ok(headers):
        return _unauthorized()

    method = (
        (event.get("requestContext", {}) or {}).get("http", {}) or {}
    ).get("method", "GET").upper()
    path = (event.get("rawPath") or "/").rstrip("/") or "/"

    if path == "/" and method in ("GET", "HEAD"):
        return _response(200, _login_page())

    if path == "/login" and method == "POST":
        body = event.get("body") or ""
        if event.get("isBase64Encoded"):
            body = base64.b64decode(body).decode("utf-8", "replace")
        form = urllib.parse.parse_qs(body)

        username = (form.get("username") or [""])[0]
        password = (form.get("password") or [""])[0]
        token = (form.get("g-recaptcha-response") or [""])[0]

        ok_user = hmac.compare_digest(username, LOGIN_USER)
        ok_pass = hmac.compare_digest(password, LOGIN_PASS)
        if not (ok_user and ok_pass):
            return _response(200, _login_page("ログイン ID またはパスワードが違います。"))

        ok, reason = _verify_token(token)
        if not ok:
            return _response(200, _login_page(reason))

        return _response(200, SUCCESS_PAGE)

    if path == "/favicon.ico":
        return {"statusCode": 204, "headers": {"Cache-Control": "no-store"}, "body": ""}

    return _response(404, "<!DOCTYPE html><html><body><h1>404 Not Found</h1></body></html>")
