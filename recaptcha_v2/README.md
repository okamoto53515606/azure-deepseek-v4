# reCAPTCHA v2（reCAPTCHA Enterprise / checkbox）デモ on AWS Lambda + API Gateway HTTP API

Google reCAPTCHA の **新しい方（reCAPTCHA Enterprise の checkbox キー = 従来の v2 相当）** を使った、
公開 URL 上のダミーログイン画面です。

- 画面全体を **HTTP Basic 認証**（`admin` / `admin`）で保護
- その内側に **ログイン ID / パスワード**（`admin` / `admin`）＋ reCAPTCHA チェックボックス
- サーバー側で **reCAPTCHA のトークンを先に検証**し、成功したときだけ資格情報を評価
- ログイン成功時は **署名付き Cookie（`demo_session`）でセッションを発行**し、
  リロードしても「ログイン成功」画面を維持（`POST /logout` で解除）

> reCAPTCHA Classic（旧 v2/v3 キー）は 2026/Q1 に API アクセスが停止済みのため、
> `enterprise.js` + `g-recaptcha`（`integrationType=CHECKBOX`）で実装しています。

## 公開エンドポイント

| 用途 | URL |
| --- | --- |
| **ブラウザ用（推奨）** | `https://mmh4753023.execute-api.us-east-1.amazonaws.com/` |
| 参考（Function URL） | `https://dklybhdxyggyvcirosbuq24vw40rsjqh.lambda-url.us-east-1.on.aws/` |

### Function URL で Basic 認証ダイアログが出ない理由

Lambda Function URL と API Gateway REST API (v1) は、**401 応答の `WWW-Authenticate` を
`x-amzn-Remapped-www-authenticate` にリネーム**して返します（AWS の仕様）。
ブラウザは `WWW-Authenticate` を見て初めて認証ダイアログを出すため、
Function URL を直接開くとダイアログが出ず 401 の本文が表示されます。
**API Gateway HTTP API (v2) にはこの制限がない**ため、公開 URL は HTTP API 側にしています。

```bash
# Function URL: ヘッダが壊れている
curl -s -D - -o /dev/null https://<url-id>.lambda-url.us-east-1.on.aws/ | grep -i authenticate
# x-amzn-Remapped-www-authenticate: Basic realm="recaptcha-v2-demo", charset="UTF-8"

# HTTP API: ブラウザが認識できる
curl -s -D - -o /dev/null https://<api-id>.execute-api.us-east-1.amazonaws.com/ | grep -i authenticate
# www-authenticate: Basic realm="recaptcha-v2-demo", charset="UTF-8"
```

> VS Code の Simple Browser（内蔵ブラウザ）は Webview のため、そもそも Basic 認証ダイアログを
> 表示できません。Chrome / Edge / Firefox などの通常ブラウザで開いてください。

## 構成

```mermaid
flowchart LR
    B[ブラウザ] -->|Basic 認証 admin/admin| G2[API Gateway HTTP API<br>v2] --> L[Lambda: app.py<br>Python 3.13]
    B -.->|ダイアログ不可| U[Lambda Function URL<br>参考用]
    L -->|HTML/フォーム| B
    B -->|enterprise.js 読み込み<br>g-recaptcha トークン| G[www.google.com/recaptcha]
    L -->|POST assessments<br>?key=API_KEY| A[recaptchaenterprise.googleapis.com]
    A -->|valid / action / score| L
```

| 項目 | 値 |
| --- | --- |
| リージョン | `us-east-1` |
| ランタイム | Python 3.13（x86_64 / 256MB / 10秒） |
| 関数名 | `recaptcha-v2-demo` |
| IAM ロール | `recaptcha-v2-demo-role`（`AWSLambdaBasicExecutionRole` のみ） |
| 公開設定 | API Gateway HTTP API（`$default` ステージ・自動デプロイ）＋ Function URL `AuthType: NONE` |
| reCAPTCHA | Enterprise checkbox キー（`allowAllDomains: true`） |
| GCP プロジェクト | `okamo1-153103` |

## ファイル

| ファイル | 内容 |
| --- | --- |
| `app.py` | Lambda ハンドラ（Basic 認証 / ログイン画面 / Assessments API 呼び出し） |
| `deploy.sh` | パッケージ作成 → IAM ロール → Lambda → Function URL → API Gateway HTTP API まで一括デプロイ |
| `destroy.sh` | API Gateway・Lambda 関数・Function URL・IAM ロールを削除 |
| `e2e_test.py` | Playwright による E2E 確認（任意。`pip install playwright` が必要） |
| `_test_login.png` | E2E 成功時の画面キャプチャ |

## 使い方

```bash
cd recaptcha_v2
./deploy.sh     # デプロイ（冪等：2回目以降は code/config 更新）
./destroy.sh    # 後片付け
```

デプロイ後に表示される **`★ ブラウザ用 URL`（HTTP API）** を開くと、ブラウザが Basic 認証を要求します。
`admin` / `admin` を入力 → ログイン画面で `admin` / `admin` と reCAPTCHA を入力 → 「ログイン成功」。

### 環境変数（`deploy.sh` の既定値）

| 変数 | 既定値 | 用途 |
| --- | --- | --- |
| `RECAPTCHA_SITE_KEY` | `6LfrKzUuAAAAAFfu9A2S2wuT0Z1LEhVJ4aEHDKeP` | サイトキー（公開情報） |
| `RECAPTCHA_PROJECT_ID` | `okamo1-153103` | GCP プロジェクト ID |
| `RECAPTCHA_API_KEY` | `AIzaSy...pfEQ` | Assessments API 用 Google API キー（デモ専用・reCAPTCHA Enterprise API のみに制限） |
| `RECAPTCHA_ACTION` | `LOGIN` | `data-action` と照合する action 名 |
| `BASIC_USER` / `BASIC_PASS` | `admin` / `admin` | Basic 認証 |
| `LOGIN_USER` / `LOGIN_PASS` | `admin` / `admin` | ログインフォーム |
| `SESSION_SECRET` | `demo-session-secret-change-me` | セッション Cookie の署名鍵（本番では必ず変更） |
| `SESSION_TTL` | `600` | セッションの有効期限（秒） |
| `RATE_LIMIT_MAX` | `10` | 同一 IP のログイン失敗許容回数 |
| `RATE_LIMIT_WINDOW` | `300` | 失敗回数の集計ウィンドウ（秒） |

## 動作確認

```bash
URL=https://<api-id>.execute-api.us-east-1.amazonaws.com/

curl -s -o /dev/null -w '%{http_code}\n' "$URL"                # 401（WWW-Authenticate: Basic）
curl -s -u admin:admin "$URL" | grep -o 'enterprise.js'          # 200 + widget
curl -s -u admin:bad   -o /dev/null -w '%{http_code}\n' "$URL"  # 401
```

### E2E テスト結果（実測）

| 確認項目 | 結果 |
| --- | --- |
| Basic 認証なし（HTTP API） | `401` + `www-authenticate: Basic realm="recaptcha-v2-demo"` |
| Basic 認証が誤り | `401` |
| Basic 認証チャレンジに資格情報で応答 | `200`／ログイン画面＋`enterprise.js` のウィジェット描画（ブラウザのダイアログと同じ経路） |
| 実キーをヘッドレスブラウザで開く | 画像チャレンジ（消火栓）が表示 → 実際に検証されている |
| テストモードキー（`NOCAPTCHA`）でログイン | チェックボックス → 送信 → **ログイン成功**（`_test_login.png`） |
| 成功後の再読み込み | `303 → GET /` のため再送信されず、成功画面のまま（PRG） |
| セッション Cookie | `demo_session` を `HttpOnly; Secure; Path=/` で発行、リロード後もログイン状態を維持 |
| ログアウト | `POST /logout` → `303 /`、Cookie 削除、ログイン画面に戻る |
| 誤パスワード＋偽トークン | `400`／「reCAPTCHA のトークンが無効です」（**資格情報は評価されない**） |
| 同一 IP で 11 回失敗 | 11 回目から `429` + `Retry-After: <残り秒>` |
| `GET /login` | `405` + `Allow: POST` |
| Lambda ログ（CloudWatch） | `valid=True action=LOGIN hostname=<url-id>.lambda-url.us-east-1.on.aws score=0.9` |
| Function URL の 401 | `x-amzn-Remapped-www-authenticate` にリネームされ、ダイアログは出ない |

> 実キー（テストオプションなし）では、ヘッドレスブラウザは Bot 判定されやすく画像チャレンジが出ます。
> E2E を通すときだけ `--testing-challenge=nocaptcha` のキーへ一時的に切り替えて実施しました（検証後に削除済み）。

```bash
python e2e_test.py "$URL"   # Playwright が必要
```

サーバー側の検証経路（ダミートークンで API 設定を確認）:

```bash
curl -s -X POST \
  "https://recaptchaenterprise.googleapis.com/v1/projects/okamo1-153103/assessments?key=<API_KEY>" \
  -H "Content-Type: application/json" \
  -d '{"event":{"token":"dummy","siteKey":"<SITE_KEY>","expectedAction":"LOGIN"}}'
# => 200 / tokenProperties.valid=false, invalidReason=MALFORMED なら設定は正常
```

## パズル（画像チャレンジ）のテスト方法

reCAPTCHA Enterprise の checkbox キーは、リスク判定が低いユーザーには チェックボックスを押すだけで通します。
画像パズルは、リスクが高いと判定されたときだけ表示されます。

### 1. 通常の確認（パズルが出ないケース）

1. Chrome / Edge / Firefox で公開 URL を開く（VS Code の Simple Browser は不可）
2. Basic 認証に `admin` / `admin`
3. ログイン画面で `admin` / `admin` を入力し、**「私はロボットではありません」** をクリック
4. 「ログイン成功」と表示されれば OK（このとき CloudWatch に `valid=True action=LOGIN score=...` が残る）

### 2. パズルを意図的に出す方法

同じクライアントから何度も成功させるとリスク判定が下がるため、以下のいずれかで条件を変えると出やすくなります。

| 方法 | 手順 |
| --- | --- |
| シークレットウインドウ | `Ctrl+Shift+N`（Chrome/Edge）/ `Ctrl+Shift+P`（Firefox）で開いてアクセス |
| 別のネットワーク | スマホのテザリングや VPN 経由でアクセス |
| ヘッドレスブラウザ | `python e2e_test.py "$URL"` を実行（下記） |
| キーの操作 | GCP コンソールでキーの「チャレンジのセキュリティ」を **Hard** に変更（即時反映されない場合あり） |

ヘッドレスブラウザでの再現例（実測）：

```bash
python e2e_test.py "$URL"
# NG: reCAPTCHA が完了しませんでした（画像チャレンジが出ている可能性）
# → bframe に「消火栓の画像をすべて選択してください」が表示される
```

### 3. パズルが出たときの操作

1. 指示（例：「消火栓の画像をすべて選択してください」）に従って画像を選択
2. **[確認]** をクリック
3. 正解するとチェックボックスが完了し、[ログイン] ボタンが有効になる
4. 送信すると Assessments API で `valid=True` が返り、「ログイン成功」

> パズルを解いたかどうかはスコアに反映されます。CloudWatch Logs の
> `[recaptcha] valid=... action=... score=...` で確認できます。

### 4. 自動テストを通したい場合（テストモードキー）

本番キーでは Bot 判定されるため、E2E を自動化するときは **チャレンジを出さないテスト用キー** を一時的に使います。

```bash
# 1) NOCAPTCHA のテストキーを作成（キー作成時にしか指定できない）
gcloud recaptcha keys create --display-name=recaptcha-e2e-temp \
  --web --allow-all-domains --integration-type=checkbox \
  --testing-challenge=nocaptcha --testing-score=0.9 --project=okamo1-153103

# 2) そのキーで再デプロイ
RECAPTCHA_SITE_KEY=<作成したキー> ./deploy.sh
python e2e_test.py "$URL"        # OK: ログイン成功

# 3) 実キーに戻して、テストキーを削除
./deploy.sh
gcloud recaptcha keys delete projects/okamo1-153103/keys/<作成したキー> --project=okamo1-153103 --quiet
```

> `testingOptions` は**作成後に変更できません**（`testing_options cannot be updated.`）。
> 既存キーをテストモードに切り替えることはできないため、テスト用キーを別に作る必要があります。

## GCP 側リソース

```bash
gcloud recaptcha keys create --display-name=aws-lambda-recaptcha-v2-demo \
  --web --allow-all-domains --integration-type=checkbox --project=okamo1-153103

gcloud services api-keys create --display-name=aws-lambda-recaptcha-demo \
  --api-target=service=recaptchaenterprise.googleapis.com --project=okamo1-153103
```

削除する場合:

```bash
gcloud recaptcha keys delete projects/okamo1-153103/keys/6LfrKzUuAAAAAFfu9A2S2wuT0Z1LEhVJ4aEHDKeP
gcloud services api-keys delete projects/618998311123/locations/global/keys/5af061ab-3767-4b67-8eba-741b1a2d483b
```

## コンソールに出る警告について

| 表示 | 意味 | 対応 |
| --- | --- | --- |
| ドメインの所有権の確認が無効です | `allowAllDomains: true` のため | Lambda Function URL の `*.on.aws` は事前登録できないため意図的。必要ならキーにドメインを追加し、検証を有効化 |
| トークンはリクエストされているがスコアがリクエストされていません | Assessments API がまだ1回も呼ばれていない | ログインを1回成功させれば消える |

## セキュリティ上の挙動

### 検証順序（reCAPTCHA → 資格情報）

`POST /login` は **reCAPTCHA のトークンを先に検証**し、成功した場合だけ資格情報を評価します。
そのため、未解決の CAPTCHA でパスワードを総当たりすることはできません。

> トレードオフ：パスワードを間違えるとトークンが消費済みになるため、再入力時に
> チェックボックスをもう一度押す必要があります。

### ステータスコード

| 状況 | ステータス | 備考 |
| --- | --- | --- |
| Basic 認証なし／不一致 | `401` | `WWW-Authenticate: Basic` を返す（ブラウザがダイアログ表示） |
| reCAPTCHA 未完了・トークン無効 | `400` | ログイン画面を再描画（入力した ID は保持） |
| 資格情報の不一致 | `400` | 同上 |
| 失敗が上限に到達 | `429` | `Retry-After: <残り秒>`、残り時間と戻るリンク付きのエラーページ |
| ログイン成功 | `303` | `Location: /` にリダイレクトし、`GET /` で成功画面を表示（PRG） |
| メソッド不一致（例: `GET /login`） | `405` | `Allow: POST` |
| 存在しないパス | `404` | — |

> ログイン失敗に `401` を使っていない理由：`401` + `WWW-Authenticate` は Basic 認証の
> 再要求と区別できず、ブラウザが資格情報ダイアログを再表示してしまうためです。

### レート制限

同一ソース IP の**失敗回数**をメモリ上でカウントし、`RATE_LIMIT_MAX`（既定 10 回）/
`RATE_LIMIT_WINDOW`（既定 300 秒）を超えると `429` を返します。

- **ログイン成功時にその IP のカウントをリセット**します（正しい資格情報で入り直せば即座に復帰）
- `429` 画面には**残り待ち時間**とログイン画面へのリンクを表示し、`Retry-After` も実際の残り秒数を返します
- 制限中は CAPTCHA の判定より先に弾きます（無駄なアセスメント消費を防ぐ）

> Lambda のコンテナは複数起動しうるため、この制限は**コンテナ単位**です。
> 本番で確実に効かせるには AWS WAF のレートベースルールや DynamoDB での共有カウンタを使ってください。
> また IP 単位のため、共有 NAT 環境では巻き添えが起こります。アカウント単位のロックも併用してください。

### POST-Redirect-Get（PRG）

`POST /login` が成功した場合は `303 See Other` で `GET /` にリダイレクトします。
成功画面は GET で描画するため、**ブラウザで再読み込みしてもフォーム再送信（トークン無効エラー）になりません**。

### ログインセッション

成功時に `demo_session` を `HttpOnly; Secure; SameSite=Lax; Path=/; Max-Age=600` で発行します。
値は `HMAC-SHA256(SESSION_SECRET, "<user>|<exp>")` で署名しており、改ざんされても無効になります。

- `GET /` はセッションが有効なら「ログイン成功」画面を返す（リロードしてもログイン状態を維持）
- `POST /logout` で Cookie を削除して `/` に `303` リダイレクト
- 署名鍵は `SESSION_SECRET`。デモ既定値のままにせず、必ず変更してください

## 前提と注意

- **デモ専用です。** Basic 認証の資格情報・セッション署名鍵・Google API キーは `deploy.sh` に直書きしています。公開リポジトリに置く場合は Secrets Manager / SSM パラメータストアへ移してください。
- レート制限は Lambda コンテナ内のメモリで保持しているため、コンテナが増えると実際の上限は緩くなります（本番は AWS WAF を推奨）。
- Function URL は `AuthType: NONE` のため、URL を知っていれば誰でも到達できます（Basic 認証のみが防御）。
- reCAPTCHA の `hostname` 検証は行っていません（`allowAllDomains` のため）。本番ではキーにドメインを登録し、`tokenProperties.hostname` を検証してください。
- CSRF トークンは未実装です（デモのため）。
- reCAPTCHA のアクセシビリティ（音声）チャレンジは既定で有効のままです。無効化は非推奨（アクセシビリティ上の理由）。
- 課金：reCAPTCHA Enterprise は月 10,000 アセスメントまで無料枠。Lambda / Function URL は実行時間に応じた従量課金。
