"""Function URL 上のデモを Playwright で E2E 確認するスクリプト（任意）

    pip install playwright
    python e2e_test.py https://<url-id>.lambda-url.us-east-1.on.aws/

実キー（テストオプションなし）の場合、ヘッドレスブラウザでは画像チャレンジが出るため
チェックボックスは通りません。E2E を通すには `--testing-challenge=nocaptcha` の
テスト用キーに一時的に切り替えてから実行してください。
"""

from __future__ import annotations

import base64
import os
import sys
from urllib.parse import urlparse

from playwright.sync_api import sync_playwright

URL = sys.argv[1] if len(sys.argv) > 1 else os.environ.get("DEMO_URL", "")
if not URL:
    sys.exit("usage: python e2e_test.py <Function URL>")

HOST = urlparse(URL).hostname
USER = os.environ.get("BASIC_USER", "admin")
PASSWORD = os.environ.get("BASIC_PASS", "admin")


def _auth_header() -> str:
    raw = base64.b64encode(f"{USER}:{PASSWORD}".encode()).decode()
    return f"Basic {raw}"


def _route_auth(route):
    headers = dict(route.request.headers)
    headers["authorization"] = _auth_header()
    route.continue_(headers=headers)


def main() -> int:
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True, args=["--no-sandbox"])
        context = browser.new_context(locale="ja-JP")
        # gstatic 等へ Authorization を漏らさないよう、対象ホストだけに付与する
        context.route(f"https://{HOST}/**", _route_auth)
        page = context.new_page()

        page.goto(URL, wait_until="domcontentloaded", timeout=30000)
        page.wait_for_selector("iframe[title='reCAPTCHA']", timeout=25000)
        page.wait_for_timeout(1500)
        page.frame_locator("iframe[title='reCAPTCHA']").locator(".recaptcha-checkbox-border").click()

        for _ in range(30):
            page.wait_for_timeout(500)
            if not page.locator("#submit").is_disabled():
                break
        else:
            print("NG: reCAPTCHA が完了しませんでした（画像チャレンジが出ている可能性）")
            return 1

        page.fill("input[name='username']", USER)
        page.fill("input[name='password']", PASSWORD)
        page.click("#submit")
        page.wait_for_load_state("domcontentloaded", timeout=30000)
        page.wait_for_timeout(1000)

        text = page.locator("body").inner_text()
        cookies = {c["name"] for c in context.cookies()}
        ok = "ログイン成功" in text and "demo_session" in cookies
        print(("OK: " if ok else "NG: ") + text.strip().splitlines()[0][:60])
        print(f"    session cookie: {'demo_session' in cookies}")
        browser.close()
        return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
