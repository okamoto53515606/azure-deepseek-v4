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
import hashlib
import hmac
import html
import json
import os
import time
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

# ログインセッション（署名付き Cookie）
SESSION_SECRET = os.environ.get("SESSION_SECRET", "demo-session-secret-change-me")
SESSION_TTL = int(os.environ.get("SESSION_TTL", "600"))

# 簡易レート制限（コンテナ単位。分散環境では WAF / DynamoDB 等が必要）
RATE_LIMIT_MAX = int(os.environ.get("RATE_LIMIT_MAX", "10"))
RATE_LIMIT_WINDOW = int(os.environ.get("RATE_LIMIT_WINDOW", "300"))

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


def _cookie_jar(event: dict) -> dict[str, str]:
    # HTTP API (payload 2.0) は Cookie を event["cookies"] に入れて渡してくる。
    # Function URL などでは headers の Cookie を使うため、両方をマージする。
    lowered = {str(k).lower(): str(v) for k, v in (event.get("headers") or {}).items()}
    items = list(event.get("cookies") or []) + str(lowered.get("cookie", "")).split(";")
    jar: dict[str, str] = {}
    for item in items:
        name, _, value = str(item).strip().partition("=")
        if name:
            jar[name] = value
    return jar


def _sign(payload: str) -> str:
    return hmac.new(SESSION_SECRET.encode("utf-8"), payload.encode("utf-8"), hashlib.sha256).hexdigest()


def _make_session(username: str) -> str:
    expires = int(time.time()) + SESSION_TTL
    payload = f"{username}|{expires}"
    raw = f"{payload}|{_sign(payload)}"
    return base64.urlsafe_b64encode(raw.encode("utf-8")).decode("ascii").rstrip("=")


def _session_user(event: dict) -> str | None:
    token = _cookie_jar(event).get("demo_session")
    if not token:
        return None
    try:
        padded = token + "=" * (-len(token) % 4)
        raw = base64.urlsafe_b64decode(padded.encode("ascii")).decode("utf-8")
        username, expires, signature = raw.rsplit("|", 2)
        if not hmac.compare_digest(signature, _sign(f"{username}|{expires}")):
            return None
        if int(expires) < int(time.time()):
            return None
        return username
    except (ValueError, binascii.Error, UnicodeDecodeError):
        return None


def _session_cookie(username: str) -> str:
    return (
        f"demo_session={_make_session(username)}; Path=/; Max-Age={SESSION_TTL}; "
        "HttpOnly; SameSite=Lax; Secure"
    )


def _client_ip(event: dict) -> str:
    http = ((event.get("requestContext") or {}).get("http") or {})
    return str(http.get("sourceIp") or "unknown")


_FAILURES: dict[str, list[float]] = {}


def _rate_limited(key: str) -> bool:
    now = time.monotonic()
    hits = [t for t in _FAILURES.get(key, []) if now - t < RATE_LIMIT_WINDOW]
    if hits:
        _FAILURES[key] = hits
    else:
        _FAILURES.pop(key, None)
    return len(hits) >= RATE_LIMIT_MAX


def _retry_after_seconds(key: str) -> int:
    """制限解除までの残り秒数（最も古い失敗がウィンドウから外れるまで）。"""
    now = time.monotonic()
    hits = [t for t in _FAILURES.get(key, []) if now - t < RATE_LIMIT_WINDOW]
    if not hits:
        return 0
    return max(1, int(RATE_LIMIT_WINDOW - (now - min(hits))) + 1)


def _record_failure(key: str) -> None:
    _FAILURES.setdefault(key, []).append(time.monotonic())
    if len(_FAILURES) > 1000:  # 念のためのメモリ保護
        now = time.monotonic()
        for name in list(_FAILURES):
            hits = [t for t in _FAILURES[name] if now - t < RATE_LIMIT_WINDOW]
            if hits:
                _FAILURES[name] = hits
            else:
                del _FAILURES[name]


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
      <input type="text" name="username" required autofocus value="{username}">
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
  .box {{ text-align: center; }}
  h1 {{ font-size: 32px; margin: 0 0 10px; }}
  .meta {{ margin: 0 0 18px; font-size: 13px; color: #166534; }}
  button {{
    padding: 8px 18px; border: 1px solid #86efac; border-radius: 8px;
    background: #fff; color: #14532d; font-size: 13px; cursor: pointer;
  }}
</style>
</head>
<body>
<main class="box">
  <h1>ログイン成功</h1>
  <p class="meta">{username} としてログイン中（セッション {ttl} 秒）</p>
  <form action="logout" method="post"><button type="submit">ログアウト</button></form>
</main>
</body>
</html>
"""

MESSAGE_PAGE = """<!DOCTYPE html>
<html lang="ja">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title}</title>
<style>
  body {{
    margin: 0; min-height: 100vh; display: grid; place-items: center;
    background: #f2f4f8; color: #1f2933;
    font-family: system-ui, -apple-system, "Segoe UI", "Hiragino Sans", "Noto Sans JP", sans-serif;
  }}
  .card {{
    width: min(420px, calc(100vw - 32px)); background: #fff; border-radius: 12px;
    padding: 28px; box-shadow: 0 10px 30px rgba(15, 23, 42, .12); text-align: center;
  }}
  h1 {{ margin: 0 0 10px; font-size: 20px; }}
  p {{ margin: 0 0 8px; font-size: 14px; color: #475569; }}
  .retry {{ font-weight: 700; color: #b91c1c; }}
  a {{
    display: inline-block; margin-top: 18px; padding: 10px 18px; border-radius: 8px;
    background: #2563eb; color: #fff; text-decoration: none; font-size: 14px;
  }}
</style>
</head>
<body>
<main class="card">
  <h1>{title}</h1>
  <p>{message}</p>
  {retry_html}
  <a href="/">ログイン画面へ</a>
</main>
</body>
</html>
"""


def _error_page(title: str, message: str, retry_seconds: int = 0) -> str:
    retry_html = (
        f'<p class="retry">あと {retry_seconds} 秒で再試行できます。</p>' if retry_seconds else ""
    )
    return MESSAGE_PAGE.format(
        title=html.escape(title),
        message=html.escape(message),
        retry_html=retry_html,
    )


def _success_page(username: str) -> str:
    return SUCCESS_PAGE.format(username=html.escape(username), ttl=SESSION_TTL)


def _login_page(error: str | None = None, username: str = "") -> str:
    error_html = f'<p class="error">{html.escape(error)}</p>' if error else ""
    return LOGIN_PAGE.format(
        error=error_html,
        site_key=html.escape(SITE_KEY, quote=True),
        action=html.escape(ACTION, quote=True),
        username=html.escape(username, quote=True),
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
def _method_not_allowed(allow: str) -> dict:
    return _response(
        405,
        _error_page("405 Method Not Allowed", "この操作は許可されていません。"),
        {"Allow": allow},
    )


def _handle_login(event: dict) -> dict:
    ip = _client_ip(event)
    if _rate_limited(ip):
        retry = _retry_after_seconds(ip)
        print(f"[login] rate limited: ip={ip} retry_after={retry}")
        return _response(
            429,
            _error_page(
                "試行回数が多すぎます",
                "ログインの失敗が続いたため、一時的に制限しています。",
                retry,
            ),
            {"Retry-After": str(retry)},
        )

    body = event.get("body") or ""
    if event.get("isBase64Encoded"):
        body = base64.b64decode(body).decode("utf-8", "replace")
    form = urllib.parse.parse_qs(body)

    username = (form.get("username") or [""])[0]
    password = (form.get("password") or [""])[0]
    token = (form.get("g-recaptcha-response") or [""])[0]

    # 1) reCAPTCHA を先に検証する（未解決のまま資格情報を総当たりさせない）
    ok, reason = _verify_token(token)
    if not ok:
        _record_failure(ip)
        return _response(400, _login_page(reason, username))

    # 2) 資格情報の検証
    ok_user = hmac.compare_digest(username, LOGIN_USER)
    ok_pass = hmac.compare_digest(password, LOGIN_PASS)
    if not (ok_user and ok_pass):
        _record_failure(ip)
        print(f"[login] failed: user={username!r} ip={ip}")
        return _response(400, _login_page("ログイン ID またはパスワードが違います。", username))

    print(f"[login] success: user={username!r} ip={ip}")
    # 成功したらその IP の失敗カウントをリセットする
    _FAILURES.pop(ip, None)
    # PRG: 成功は 303 で GET / にリダイレクト（再読み込みでの再送信を防ぐ）
    return _response(
        303,
        "",
        {"Location": "/", "Set-Cookie": _session_cookie(username)},
    )


def handler(event, context):  # noqa: ARG001 - context は未使用
    headers = event.get("headers") or {}
    if not _basic_auth_ok(headers):
        return _unauthorized()

    http = (event.get("requestContext", {}) or {}).get("http", {}) or {}
    method = str(http.get("method", "GET")).upper()
    path = (event.get("rawPath") or "/").rstrip("/") or "/"

    if path == "/":
        if method in ("GET", "HEAD"):
            user = _session_user(event)
            if user:
                return _response(200, _success_page(user))
            return _response(200, _login_page())
        return _method_not_allowed("GET, HEAD")

    if path == "/login":
        if method != "POST":
            return _method_not_allowed("POST")
        return _handle_login(event)

    if path == "/logout":
        if method != "POST":
            return _method_not_allowed("POST")
        return _response(
            303,
            "",
            {
                "Location": "/",
                "Set-Cookie": "demo_session=; Path=/; Max-Age=0; HttpOnly; SameSite=Lax; Secure",
            },
        )

    if path == "/favicon.ico":
        return {"statusCode": 204, "headers": {"Cache-Control": "no-store"}, "body": ""}

    return _response(404, _error_page("404 Not Found", "ページが見つかりません。"))
