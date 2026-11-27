# reCAPTCHA v2（Enterprise・チェックボックス）サンプル on AWS Lambda

Google reCAPTCHA の **新しい方式（reCAPTCHA Enterprise のチェックボックスキー = 従来の v2 相当）** を、
**AWS Lambda + API Gateway HTTP API** で動かす最小構成のサンプルです。

- HTTP Basic 認証 → ダミーログイン画面 → reCAPTCHA → **サーバー側で検証** → 「ログイン成功」
- すべてサーバーレス（Lambda / API Gateway HTTP API / Function URL）
- デプロイ・削除はシェルスクリプト 1 本。テスト資材（レポート・画面・証跡）も同梱

> **検証に使用したリソースはすべて削除済みです。**
> Google Cloud の reCAPTCHA キー・Assessments 用 API キー、および AWS の Lambda / API Gateway HTTP API /
> Function URL / IAM ロールを削除しており、公開デモの URL は現在応答しません。
> 動かす場合は [2. 導入手順](#2-recaptcha-v2新しい版の導入方法) でご自身の環境にデプロイしてください
> （一覧は [6.3](#63-検証に使用したリソースの削除状況)）。

- Basic 認証: `admin` / `admin`（デプロイ時の既定値）
- ログイン ID / パスワード: `admin` / `admin`（同上）

> **デモ専用です。** 認証情報はダミー、データは保存しません。認証の強度は「パスワード1要素 + CAPTCHA」しかないため、
> そのまま本番の認証基盤として使わないでください（[5. まとめ](#5-まとめ)）。

![ログイン成功画面](_test_login.png)

## 目次

1. [Google reCAPTCHA v2 とは](#1-google-recaptcha-v2-とは)
2. [reCAPTCHA v2（新しい版）の導入方法](#2-recaptcha-v2新しい版の導入方法)
3. [検証用ダミーログイン画面（Lambda の実装）](#3-検証用ダミーログイン画面lambda-の実装)
4. [テスト内容と最終結果](#4-テスト内容と最終結果)
5. [まとめ](#5-まとめ)
6. [付録](#6-付録)

---

## 1. Google reCAPTCHA v2 とは

### 1.1 reCAPTCHA の系譜

| 世代 | 登場 | ユーザー操作 | 判定 | 現状 |
| --- | --- | --- | --- | --- |
| v1 | 2007 | 歪んだ文字を入力 | 正誤 | 2018年3月に終了 |
| **v2 Checkbox** | 2014 | 「私はロボットではありません」＋画像チャレンジ | 通過 / 失敗 | Classic として提供終了、Enterprise の CHECKBOX キーが後継 |
| v2 Invisible | 2017 | 通常は非表示（必要時のみチャレンジ） | 通過 / 失敗 | 同上（INVISIBLE 相当） |
| **v3** | 2018 | なし（バックグラウンド） | スコア 0.0〜1.0 | Classic として提供終了、Enterprise の SCORE キーが後継 |
| **reCAPTCHA Enterprise** | 2020 頃 GA | キー種別による | スコア + 理由 + トークン属性 | 現行（Google Cloud の製品） |

### 1.2 「Classic」と「新しい版（Enterprise）」の違い

同じ「v2」でも、**Classic（旧来の reCAPTCHA 管理コンソール）** と
**新方式（Google Cloud 上の reCAPTCHA Enterprise）** では、キーの持ち方も検証方法も異なります。

| 項目 | Classic（旧） | 新（Enterprise） |
| --- | --- | --- |
| 管理画面 | reCAPTCHA 管理コンソール（`google.com/recaptcha/admin`） | Google Cloud コンソール（Fraud Defense / reCAPTCHA） |
| キー | サイトキー + **シークレットキー** | **キー ID**（必要なら legacy secret も発行可） |
| クライアント | `api.js`（v2）/ `api.js?render=`（v3） | **`enterprise.js`** |
| サーバー検証 | `POST https://www.google.com/recaptcha/api/siteverify` に `secret` + `token` | **`POST projects/{project}/assessments`** に `token` + `siteKey` |
| 返る情報 | `success`, `score`, `action`, `hostname`, `challenge_ts` | `tokenProperties`（`valid` / `action` / `hostname` / `createTime`）、`riskAnalysis`（`score` / `reasons`）、`event` |
| 認証 | シークレットキーを送る | IAM（サービスアカウント）/ **API キー** |
| 課金 | 無料 | 月あたりの無料枠 + 従量課金 |
| 主な追加機能 | — | スコア理由、WAF（Cloud Armor）連携、パスワード漏洩検知、MFA、アカウント防御 |

**移行スケジュール（Google のアナウンス）**

| 時期 | 内容 |
| --- | --- |
| 2024 Q3 | Classic の**新規キー作成が不可**に |
| 2025 Q1 / Q3 | 移行案内の通知 |
| 2025 Q4 | **自動移行を開始** |
| 2026 Q1 | 自動移行が完了。Google Cloud プロジェクトに紐付かないキーは **API アクセスが停止** |

> 移行後も既存の Classic キー自体は動作し続けますが、キー設定の変更は Google Cloud コンソール側になります。
> 参考: [reCAPTCHA Classic から Enterprise への移行概要](https://docs.cloud.google.com/recaptcha/docs/migration-overview)

### 1.3 v2 と v3 の違い

| 項目 | v2（チェックボックス） | v3（スコア） |
| --- | --- | --- |
| ユーザー操作 | 「私はロボットではありません」＋必要なら画像チャレンジ | **なし** |
| 判定結果 | 通過 / 失敗（＋スコア） | **スコア 0.0（bot 寄り）〜1.0（human 寄り）** |
| 呼び出しタイミング | フォーム送信時など | ページ表示・操作ごと（`execute()`） |
| サーバー側 | `success` を確認 | スコアを**しきい値**と比較し、自前で判断 |
| 摩擦 | 大きい | 小さい |
| 向く用途 | ログイン・登録など、確実に止めたい場面 | EC・記事閲覧など、コンバージョンを落としたくない場面 |

v3 は「止める」ではなく「**スコアを見て、しきい値を下回ったら追加認証やブロックを行う**」設計です。
v2 は判定が二者択一で実装が単純な反面、ユーザーの手間が増えます。

### 1.4 Enterprise のキータイプ

| キータイプ（`integrationType`） | 画面 | 用途 |
| --- | --- | --- |
| `SCORE`（スコアベース） | なし | v3 相当。全ページに置いてシグナルを集める（Google 推奨） |
| **`CHECKBOX`（チェックボックス）** | 「私はロボットではありません」＋チャレンジ | **v2 相当**。ログイン・登録フォーム向け。本サンプルで使用 |
| `POLICY_BASED_CHALLENGE` | スコアしきい値に応じてチャレンジ | チャレンジの発生条件を制御したい場合 |
| action-token / session-token（WAF） | — | Cloud Armor / WAF 連携 |
| express | — | JS/SDK が使えない API・IoT |

> Google は CHECKBOX より `SCORE` を推奨しています（摩擦が大きく、精度向上は限定的という理由）。
> 本サンプルは「v2 と同じ体験」を再現する目的で CHECKBOX を採用しています。

### 1.5 このサンプルの位置づけ

- 方式: **Enterprise の CHECKBOX キー**（`enterprise.js` + `class="g-recaptcha"`）
- 検証: **Assessments API**（`tokenProperties.valid` と `action` を確認）
- 旧 `siteverify` + シークレットキー方式は使っていません（Classic の新規発行は終了しているため）

---

## 2. reCAPTCHA v2（新しい版）の導入方法

### 2.1 全体像

```mermaid
flowchart LR
    B[ブラウザ] -->|Basic 認証| G2[API Gateway HTTP API] --> L[Lambda: app.py]
    L -->|HTML / フォーム| B
    B -->|enterprise.js 読み込み<br/>g-recaptcha トークン| G[www.google.com/recaptcha]
    L -->|POST assessments<br/>token + siteKey| A[recaptchaenterprise.googleapis.com]
    A -->|valid / action / score| L
```

### 2.2 前提

| 項目 | 要件 |
| --- | --- |
| Google Cloud | プロジェクト + 請求先アカウント（無料枠内なら実質無料） |
| AWS | Lambda / API Gateway / IAM を作成できる権限 |
| CLI | `gcloud`（認証済み）、`aws`（認証済み）、`python3` |
| ランタイム | Lambda Python 3.13 |

### 2.3 GCP 側の準備

```bash
PROJECT_ID=<YOUR_PROJECT_ID>

# 1) API を有効化
gcloud services enable recaptchaenterprise.googleapis.com --project="$PROJECT_ID"

# 2) チェックボックスキーを作成
#    --allow-all-domains: ドメイン検証を無効化（Lambda の URL を事前登録できないため）
#    --testing-challenge=nocaptcha: テスト専用キーにする場合のみ（後述）
gcloud recaptcha keys create \
  --display-name=recaptcha-v2-demo \
  --web --allow-all-domains --integration-type=checkbox \
  --project="$PROJECT_ID"

# 3) Assessments API 用の API キーを作成（reCAPTCHA Enterprise のみに制限）
gcloud services enable apikeys.googleapis.com --project="$PROJECT_ID"
gcloud services api-keys create \
  --display-name=recaptcha-demo-key \
  --api-target=service=recaptchaenterprise.googleapis.com \
  --project="$PROJECT_ID"

# 4) API キーの文字列を取得（Lambda の環境変数に設定する。リポジトリには書かない）
gcloud services api-keys get-key-string \
  projects/<PROJECT_NUMBER>/locations/global/keys/<KEY_UID> --format='value(keyString)'
```

コンソールから作成する場合は **Google Cloud コンソール → セキュリティ → reCAPTCHA → キー → 作成** で、
アプリケーション種別「ウェブ」、統合タイプ「チェックボックス」を選びます。

### 2.4 AWS 側のデプロイ

```bash
cd recaptcha_v2
export RECAPTCHA_PROJECT_ID=<PROJECT_ID>        # 例: my-recaptcha-demo
export RECAPTCHA_SITE_KEY=<reCAPTCHA キー ID>    # 例: 6Lxxxxxxxxxxxxxxxxxxxxxxxxxxxx
export RECAPTCHA_API_KEY=<API キー>             # 例: AIzaSy...
./deploy.sh                                     # 作成 or 更新（冪等）
```

`deploy.sh` が行うこと:

1. `app.py` を zip 化
2. IAM ロール作成（`AWSLambdaBasicExecutionRole` のみ）
3. Lambda 関数の作成 / コード・環境変数の更新
4. Function URL の有効化（公開）
5. **API Gateway HTTP API の作成**（Basic 認証ダイアログを出すため。理由は [2.7](#27-つまずきやすいポイント)）
6. 公開 URL の表示

### 2.5 環境変数

| 変数 | 既定値 | 用途 |
| --- | --- | --- |
| `RECAPTCHA_SITE_KEY` | **（必須）** | reCAPTCHA キー ID（6L...）。公開情報 |
| `RECAPTCHA_PROJECT_ID` | **（必須）** | GCP プロジェクト ID |
| `RECAPTCHA_API_KEY` | **（必須）** | Assessments API 用 API キー（シークレット） |
| `RECAPTCHA_ACTION` | `LOGIN` | `data-action` と照合する action 名 |
| `BASIC_USER` / `BASIC_PASS` | `admin` / `admin` | Basic 認証 |
| `LOGIN_USER` / `LOGIN_PASS` | `admin` / `admin` | ログインフォーム |
| `SESSION_SECRET` | `demo-session-secret-change-me` | セッション Cookie の署名鍵（**必ず変更**） |
| `SESSION_TTL` | `600` | セッション有効期限（秒） |
| `RATE_LIMIT_MAX` | `10` | 同一 IP のログイン失敗許容回数 |
| `RATE_LIMIT_WINDOW` | `300` | 失敗回数の集計ウィンドウ（秒） |

### 2.6 動作確認

```bash
URL=https://<api-id>.execute-api.us-east-1.amazonaws.com

curl -s -D - -o /dev/null "$URL/" | head -3          # 401 + WWW-Authenticate: Basic
curl -s -u admin:admin "$URL/" | grep -o enterprise.js  # 200 + ウィジェット
curl -s -u admin:admin -o /dev/null -w '%{http_code}\n' "$URL/login"  # 405

# サーバー側の検証経路だけを確認（ダミートークン）
curl -s -X POST \
  "https://recaptchaenterprise.googleapis.com/v1/projects/$RECAPTCHA_PROJECT_ID/assessments?key=$RECAPTCHA_API_KEY" \
  -H "Content-Type: application/json" \
  -d '{"event":{"token":"dummy","siteKey":"<SITE_KEY>","expectedAction":"LOGIN"}}'
# => 200 / tokenProperties.valid=false, invalidReason=MALFORMED なら設定は正常
```

### 2.7 つまずきやすいポイント

| 症状 | 原因 | 対処 |
| --- | --- | --- |
| Basic 認証ダイアログが出ず 401 本文が表示される | **Lambda Function URL と API Gateway REST API (v1) は `WWW-Authenticate` を `x-amzn-Remapped-www-authenticate` にリネームする** | **API Gateway HTTP API (v2)** を前段に置く（本サンプルはこの構成） |
| ログイン後にセッションが維持されない | HTTP API (payload 2.0) は Cookie を `headers` ではなく **`event["cookies"]`** で渡す | 両方から読む |
| 既存キーをテストモードにできない | `testingOptions` は**作成時のみ**指定可能（更新は `testing_options cannot be updated.`） | テスト用キーを別途作成する |
| ローカルでは動くが Lambda で検証が失敗する | `allowAllDomains` にしていないと、`*.on.aws` / `*.execute-api.*` がドメイン不一致になる | キーにドメインを登録するか、検証を無効化（自己責任） |
| VS Code の Simple Browser でダイアログが出ない | Webview のため Basic 認証ダイアログ非対応 | Chrome / Edge / Firefox で開く |

---

## 3. 検証用ダミーログイン画面（Lambda の実装）

### 3.1 構成

| 項目 | 値 |
| --- | --- |
| リージョン | `us-east-1` |
| ランタイム | Python 3.13 / x86_64 / 256MB / 10 秒 |
| 関数名 | `recaptcha-v2-demo` |
| 公開 | API Gateway HTTP API（`$default`・自動デプロイ）＋ Function URL |
| 依存 | **標準ライブラリのみ**（`urllib` で Assessments API を呼ぶ） |

### 3.2 画面とフロー

```mermaid
sequenceDiagram
    participant U as ブラウザ
    participant L as Lambda
    participant G as reCAPTCHA
    U->>L: GET / （Basic 認証）
    L-->>U: ログイン画面（enterprise.js + g-recaptcha）
    U->>G: チェックボックス / チャレンジ
    G-->>U: トークン（g-recaptcha-response）
    U->>L: POST /login（ID・パスワード・トークン）
    L->>G: assessments.create（token, siteKey, expectedAction）
    G-->>L: tokenProperties.valid / action / score
    L-->>U: 303 → GET /（成功画面 + セッション Cookie）
```

### 3.3 エンドポイントとステータスコード

| メソッド / パス | 動作 |
| --- | --- |
| `GET /` | セッションが有効なら成功画面、なければログイン画面 |
| `POST /login` | reCAPTCHA → 資格情報の順に検証。成功で `303 → /` |
| `POST /logout` | Cookie を削除して `303 → /` |
| `GET /login` | `405`（`Allow: POST`） |
| その他 | `404` |

| 状況 | ステータス |
| --- | --- |
| Basic 認証なし／不一致 | `401`（`WWW-Authenticate: Basic`） |
| reCAPTCHA 未完了・トークン無効・資格情報不一致 | `400`（ログイン画面を再描画、ID は保持） |
| 失敗が上限に到達 | `429`（`Retry-After: <残り秒>`） |
| ログイン成功 | `303`（PRG） |
| メソッド不一致 | `405` |

### 3.4 セキュリティ上の挙動

| 実装 | 内容 |
| --- | --- |
| **CAPTCHA を先に検証** | トークンが無効なら資格情報を評価しない（未解決のままの総当たりを防止） |
| **レート制限** | 同一 IP の失敗を 300 秒で 10 回まで。超過で `429`。**成功時にリセット** |
| **セッション** | `HMAC-SHA256(SESSION_SECRET, "user\|exp")` を署名した Cookie（`HttpOnly; Secure; SameSite=Lax`） |
| **PRG** | 成功時 `303 → GET /`。再読み込みでフォームが再送信されない |
| **エスケープ** | 入力値は `html.escape(..., quote=True)`（属性値も含む） |
| **action 検証** | `tokenProperties.action` が `LOGIN` と一致しないトークンを拒否 |

> トレードオフ: パスワードを間違えるとトークンが消費済みになるため、再入力時にチェックボックスを押し直す必要があります。

### 3.5 実装のポイント

```python
# 1) reCAPTCHA を先に検証する
ok, reason = _verify_token(token)
if not ok:
    _record_failure(ip)
    return _response(400, _login_page(reason, username))

# 2) 資格情報の検証（定時間比較）
if not (hmac.compare_digest(username, LOGIN_USER) and hmac.compare_digest(password, LOGIN_PASS)):
    _record_failure(ip)
    return _response(400, _login_page("ログイン ID またはパスワードが違います。", username))

# 3) 成功時は PRG（303 → GET /）
_FAILURES.pop(ip, None)
return _response(303, "", {"Location": "/", "Set-Cookie": _session_cookie(username)})
```

```python
# Assessments API 呼び出し（expectedAction で action のすり替えを防ぐ）
payload = {"event": {"token": token, "siteKey": SITE_KEY, "expectedAction": ACTION}}
# -> tokenProperties.valid / tokenProperties.action / riskAnalysis.score を確認
```

### 3.6 作成される AWS リソース

| リソース | 名前 |
| --- | --- |
| Lambda 関数 | `recaptcha-v2-demo` |
| IAM ロール | `recaptcha-v2-demo-role` |
| Function URL | 自動採番（参考用） |
| API Gateway HTTP API | `recaptcha-v2-demo`（ブラウザ用） |

---

## 4. テスト内容と最終結果

テスト資材は [`20261128-test-report/`](20261128-test-report/) にあります（レポート本文・画面・生レスポンス・再実行スクリプト）。

### 4.1 実施環境

| 項目 | 内容 |
| --- | --- |
| 実施日 | 2026-11-28 |
| 対象 | 検証用にデプロイした環境（us-east-1、**検証後に削除済み**） |
| 環境 | Windows / VS Code 1.148.0 / 統合ブラウザ（Chromium 150） |
| 操作 | **GitHub Copilot Chat（VS Code）の `deepseek-v4.1-flash-1017`** による自動操作 + HTTP 直叩き |
| reCAPTCHA 設定 | チャレンジ難易度 **Hard（セキュリティ優先）** |
| 認証情報 | Basic / ログインともに `admin` / `admin` |

> `deepseek-v4.1-flash-1017` は**非常に安価な軽量モデル**です。そのモデルが画像チャレンジを突破できた点が、本テストの主要な発見です（[4.6](#46-わかったこと安価な-ai-でも-hard-の画像パズルを突破できる)）。

### 4.2 テスト方法

- **サーバー側**: PowerShell から HTTP を直接叩き、ステータス・ヘッダ・本文を検証
- **ブラウザ側**: 統合ブラウザを自動操作（チェックボックス → チャレンジ → 送信 → ログアウト）
- **証跡**: 生レスポンス（`artifacts/`）、画面キャプチャ（`screenshots/`）、実機写真（`okamo/`）

### 4.3 サーバー側の結果

| ケース | 期待 | 実測 | 判定 |
| --- | --- | --- | --- |
| 正しい ID/PW・トークンなし | 拒否 | `400` /「reCAPTCHA のチェックが未完了です。」 | ✅ |
| 正しい ID/PW・偽トークン | 拒否 | `400` /「reCAPTCHA のトークンが無効です。」 | ✅ |
| **誤パスワード・トークンなし** | CAPTCHA エラーが先 | `400` /「チェックが未完了です。」（資格情報の成否を漏らさない） | ✅ |
| トークン再利用（同一トークン 2 回目） | 拒否 | `400` /「トークンが無効です。」（使い捨て） | ✅ |
| `GET /login` | 405 | `405 Method Not Allowed` | ✅ |
| `username` に `<script>alert(1)</script>` | 無害化 | `value="&lt;script&gt;alert(1)&lt;/script&gt;"` | ✅ |
| `username` に `" autofocus onfocus=alert(1) x="` | 無害化 | `&quot;` へエスケープ | ✅ |

### 4.4 ブラウザ側の結果

| # | 操作 | 結果 | 判定 |
| --- | --- | --- | --- |
| 1 | 初期表示 | 送信ボタンは `disabled` | ✅ |
| 2 | 「I'm not a robot」→ 画像チャレンジ（bus）→ 確認 | トークン発行・ボタン有効化 | ✅ |
| 3 | `admin` / `admin` で送信 | `303 → GET /` で「ログイン成功」＋セッション表記＋ログアウト | ✅ |
| 4 | `/` を直接開く（ログイン中） | セッション有効で成功画面 | ✅ |
| 5 | ログアウト | `303 → /`、Cookie 削除、ログイン画面 | ✅ |
| 6 | 誤パスワード | `400`・ID 保持・ウィジェット再初期化 | ✅ |
| 7 | チェックのみ放置 | 54 秒で `Verification expired` → ボタン無効化 | ✅ |
| 8 | 連続送信 | 11 回目で `429`（`Retry-After` 付き） | ✅ |
| 9 | 成功画面で再読み込み | 再送信されず成功画面のまま（PRG） | ✅ |

### 4.5 記録写真（`okamo/`）

<table>
  <tr>
    <td align="center"><img src="20261128-test-report/okamo/Hard_Setting.png" width="420" alt="チャレンジ難易度を高に設定"><br>難易度を <b>高（Hard）</b> に設定</td>
    <td align="center"><img src="20261128-test-report/okamo/AI_TEST_0205.jpeg" width="420" alt="AI が bus の画像チャレンジを解答中"><br>AI が画像チャレンジ（bus）を解答中</td>
  </tr>
  <tr>
    <td align="center"><img src="20261128-test-report/okamo/AI_TEST_0207.jpeg" width="420" alt="チャレンジ確認画面"><br>選択後の確認操作</td>
    <td align="center"><img src="20261128-test-report/okamo/AI_TEST_0209.jpeg" width="420" alt="ログイン成功画面"><br>突破して「ログイン成功」</td>
  </tr>
</table>

### 4.6 わかったこと：安価な AI でも Hard の画像パズルを突破できる

- Hard 設定でも **画像チャレンジを全問正解**して突破できた
- 1 回あたり **5〜10 秒**。失敗したのは解答ミスではなく**ウィジェットの期限切れ（待ち時間）**のみ
- つまり CAPTCHA は「突破されない壁」ではなく、**攻撃コストと速度を上げるだけの仕組み**

| 攻撃類型 | CAPTCHA 単体の効果 | 実際に必要な対策 |
| --- | --- | --- |
| オンライン総当たり（ID/PW 推測） | △ 1 試行ごとに 1 枚消費 → 速度・コストは上がる（有効） | CAPTCHA ＋ レート制限／アカウントロック |
| リスト型攻撃（漏洩した正しい ID/PW） | × 1 回解けば通過。資格情報が正しいので無力 | **2FA（TOTP / WebAuthn）**、新規端末・新規 IP の検知 |
| 画像認識による自動突破 | × Hard でも突破可能（本検証で実証） | スコアしきい値、`action` / `hostname` 検証、行動シグナル |
| トークン調達（外部の解決者に解かせる） | △ 1 トークン 1 回限りで速度は落ちるが突破は可能 | アカウント単位の試行制限、IP 分散の検知、異常ログイン監視 |

### 4.7 指摘と改善の履歴

初回テストで見つかった問題は、すべて修正・再テスト済みです。

| 指摘 | 対応 | 状態 |
| --- | --- | --- |
| 資格情報の検証が reCAPTCHA より先（CAPTCHA 迂回で総当たり可能） | reCAPTCHA を先に検証 | ✅ 修正 |
| 失敗時も HTTP 200 | `400` / `405` / `429` に整理 | ✅ 修正 |
| レート制限なし | IP 単位の失敗カウント（成功でリセット） | ✅ 追加 |
| エラー時に ID が消える | 入力値を保持して再描画 | ✅ 修正 |
| セッションがない | 署名付き Cookie + ログアウト | ✅ 追加 |
| 失敗後の再読み込みで送信が再実行される | PRG（`303 → /`） | ✅ 修正 |
| エラーページの体裁が不統一 | 共通スタイルに統一 | ✅ 修正 |

### 4.8 未検証・制約

- reCAPTCHA のスコアしきい値による判定（本サンプルは `valid` と `action` のみ確認）
- セッションの実時間失効は `SESSION_TTL` を短縮して確認済み（2 秒 → 3 秒後に失効）
- 別 IP からのレート制限の独立性（単一 IP 環境のため未実施）
- レート制限は **Lambda コンテナ単位のメモリ実装**（実運用は AWS WAF / DynamoDB を推奨）

---

## 5. まとめ

1. **CAPTCHA は「第一層の速度制限」**。ボット対策としては有効だが、認証強度として数えてはいけない。
   本検証では**安価な AI モデルが Hard の画像パズルを 5〜10 秒で突破**した。
2. **本番のログインには 2FA を前提にする**。可能ならパスキー / WebAuthn、次点で TOTP。
   パスワード + CAPTCHA は「1 要素 + 速度制限」にすぎない。
3. **アカウント単位のロック**を併用する。IP 単位だけでは IP ローテートで回避される。
4. **サーバー側で `valid` / `action` / `hostname` / スコアを必ず確認**し、結果をログに残す。
5. 難易度を上げる（Hard）のは**人間の負荷を上げるだけで、AI への抑止力はほぼない**。
6. 実装面では、Basic 認証のような標準ヘッダに依存する機能は**プラットフォームの仕様（ヘッダのリネーム等）を先に確認**する。

このサンプルは「reCAPTCHA Enterprise のチェックボックスキーを、サーバーレスで正しく検証する最小例」として使えます。
本番へ流用する場合は、シークレットの管理（Secrets Manager / SSM）、2FA、アカウントロック、監視を追加してください。

---

## 6. 付録

### 6.1 ファイル構成

```
recaptcha_v2/
├── README.md                     … 本ドキュメント
├── app.py                        … Lambda ハンドラ（Basic 認証 / ログイン / Assessments API）
├── deploy.sh                     … デプロイ（Lambda / Function URL / HTTP API）
├── destroy.sh                    … 後片付け
├── e2e_test.py                   … Playwright による E2E 確認（任意）
├── _test_login.png               … 成功画面のキャプチャ
└── 20261128-test-report/         … テスト報告書・証跡
    ├── REPORT.md
    ├── screenshots/              … 実施時の画面
    ├── artifacts/                … 生レスポンス
    ├── scripts/                  … 再実行用 PowerShell
    └── okamo/                    … 実機写真（設定・突破の様子）
```

### 6.2 後片付け

```bash
./destroy.sh    # API Gateway / Lambda / Function URL / IAM ロールを削除

# GCP 側
gcloud recaptcha keys delete projects/<PROJECT_ID>/keys/<KEY_ID> --quiet
gcloud services api-keys delete projects/<PROJECT_NUMBER>/locations/global/keys/<KEY_UID>
```

### 6.3 検証に使用したリソースの削除状況

[4. テスト内容と最終結果](#4-テスト内容と最終結果) で使用したリソースは、**検証完了後にすべて削除済み**です。
本リポジトリにはコードと証跡のみが残っています。

| クラウド | リソース | 状態 |
| --- | --- | --- |
| Google Cloud | reCAPTCHA キー（チェックボックス / `allowAllDomains`） | **削除済み** |
| Google Cloud | Assessments API 用 API キー | **削除済み**（公開履歴に残るキー文字列も無効化済み） |
| AWS | Lambda 関数 `recaptcha-v2-demo` | **削除済み** |
| AWS | API Gateway HTTP API | **削除済み** |
| AWS | Lambda Function URL | **削除済み** |
| AWS | IAM ロール `recaptcha-v2-demo-role` | **削除済み** |

> Google Cloud 側の **API の有効化**（`recaptchaenterprise.googleapis.com` / `apikeys.googleapis.com`）は、
> プロジェクトの他用途に影響しないよう有効のままにしています。不要であれば個別に無効化してください。

### 6.4 セキュリティ上の注意

- **API キー・シークレット類はコミットしない**。本リポジトリでは `RECAPTCHA_API_KEY` を
  環境変数から受け取る形にしており、既定値を持ちません。
- もし誤ってコミットした場合は、**キーを無効化・再発行**してください（履歴からの削除だけでは不十分）。
- 検証が終わったら **リソースを削除**してください（`./destroy.sh` と、GCP のキー・API キーの削除）。
  Basic 認証が `admin` / `admin` のダミーである以上、公開したままにしないのが基本です。
- `SESSION_SECRET` の既定値はデモ用です。本番では必ず変更してください。

### 6.5 参考リンク

- [reCAPTCHA キーの種類](https://docs.cloud.google.com/recaptcha/docs/choose-key-type)
- [チェックボックスキーの設置](https://docs.cloud.google.com/recaptcha/docs/instrument-web-pages-with-checkbox)
- [Assessments API](https://docs.cloud.google.com/recaptcha/docs/create-assessment-website)
- [Classic → Enterprise 移行概要](https://docs.cloud.google.com/recaptcha/docs/migration-overview)
- [Lambda Function URL の認証](https://docs.aws.amazon.com/lambda/latest/dg/urls-auth.html)
- [API Gateway の既知の制限（ヘッダのリマップ）](https://docs.aws.amazon.com/apigateway/latest/developerguide/api-gateway-known-issues.html)
