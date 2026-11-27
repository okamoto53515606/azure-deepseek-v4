#!/usr/bin/env bash
# reCAPTCHA Enterprise デモを AWS Lambda Function URL（公開）へデプロイする
#
#   使い方: ./deploy.sh
#   前提  : AWS CLI 認証済み、zip コマンドあり
#
# 既定値はデモ用。必要なら環境変数で上書きする。
set -euo pipefail

REGION="${REGION:-us-east-1}"
FUNCTION_NAME="${FUNCTION_NAME:-recaptcha-v2-demo}"
ROLE_NAME="${ROLE_NAME:-recaptcha-v2-demo-role}"
RUNTIME="python3.13"

RECAPTCHA_SITE_KEY="${RECAPTCHA_SITE_KEY:-}"
RECAPTCHA_PROJECT_ID="${RECAPTCHA_PROJECT_ID:-}"
# Assessments API 用の API キー。シークレットなのでリポジトリに既定値を置かない。
RECAPTCHA_API_KEY="${RECAPTCHA_API_KEY:-}"
RECAPTCHA_ACTION="${RECAPTCHA_ACTION:-LOGIN}"

BASIC_USER="${BASIC_USER:-admin}"
BASIC_PASS="${BASIC_PASS:-admin}"
LOGIN_USER="${LOGIN_USER:-admin}"
LOGIN_PASS="${LOGIN_PASS:-admin}"

# セッション Cookie の署名鍵（デモ既定値。本番では Secrets Manager 等で管理）
SESSION_SECRET="${SESSION_SECRET:-demo-session-secret-change-me}"
SESSION_TTL="${SESSION_TTL:-600}"
# ログイン失敗の簡易レート制限（コンテナ単位）
RATE_LIMIT_MAX="${RATE_LIMIT_MAX:-10}"
RATE_LIMIT_WINDOW="${RATE_LIMIT_WINDOW:-300}"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BUILD_DIR="$(mktemp -d)"
trap 'rm -rf "$BUILD_DIR"' EXIT

if [ -z "$RECAPTCHA_SITE_KEY" ] || [ -z "$RECAPTCHA_PROJECT_ID" ] || [ -z "$RECAPTCHA_API_KEY" ]; then
  cat >&2 <<'EOS'
reCAPTCHA の設定が不足しています。GCP で作成した値を環境変数で指定してください。

  export RECAPTCHA_PROJECT_ID=<GCP プロジェクト ID>
  export RECAPTCHA_SITE_KEY=<reCAPTCHA キー ID（6L...）>
  export RECAPTCHA_API_KEY=<Assessments 用 API キー>
  ./deploy.sh

EOS
  exit 1
fi

echo "== 1/6 パッケージ作成 =="
cp "$SCRIPT_DIR/app.py" "$BUILD_DIR/app.py"
# zip コマンドが無い環境でも動くよう Python で固める
python3 - "$BUILD_DIR" <<'PY'
import os
import sys
import zipfile

build_dir = sys.argv[1]
with zipfile.ZipFile(os.path.join(build_dir, "function.zip"), "w", zipfile.ZIP_DEFLATED) as archive:
    archive.write(os.path.join(build_dir, "app.py"), "app.py")
PY

echo "== 2/6 IAM ロール確認 =="
if ! aws iam get-role --role-name "$ROLE_NAME" >/dev/null 2>&1; then
  cat > "$BUILD_DIR/trust.json" <<'JSON'
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Effect": "Allow",
      "Principal": { "Service": "lambda.amazonaws.com" },
      "Action": "sts:AssumeRole"
    }
  ]
}
JSON
  aws iam create-role \
    --role-name "$ROLE_NAME" \
    --assume-role-policy-document "file://$BUILD_DIR/trust.json" >/dev/null
  aws iam attach-role-policy \
    --role-name "$ROLE_NAME" \
    --policy-arn "arn:aws:iam::aws:policy/service-role/AWSLambdaBasicExecutionRole"
  echo "   ロール作成。反映待ち 10 秒..."
  sleep 10
fi
ROLE_ARN="$(aws iam get-role --role-name "$ROLE_NAME" --query 'Role.Arn' --output text)"

ENVIRONMENT="Variables={RECAPTCHA_SITE_KEY=$RECAPTCHA_SITE_KEY,RECAPTCHA_PROJECT_ID=$RECAPTCHA_PROJECT_ID,RECAPTCHA_API_KEY=$RECAPTCHA_API_KEY,RECAPTCHA_ACTION=$RECAPTCHA_ACTION,BASIC_USER=$BASIC_USER,BASIC_PASS=$BASIC_PASS,LOGIN_USER=$LOGIN_USER,LOGIN_PASS=$LOGIN_PASS,SESSION_SECRET=$SESSION_SECRET,SESSION_TTL=$SESSION_TTL,RATE_LIMIT_MAX=$RATE_LIMIT_MAX,RATE_LIMIT_WINDOW=$RATE_LIMIT_WINDOW}"

if aws lambda get-function --function-name "$FUNCTION_NAME" --region "$REGION" >/dev/null 2>&1; then
  echo "== 3/6 既存関数を更新 =="
  aws lambda update-function-code \
    --function-name "$FUNCTION_NAME" --region "$REGION" \
    --zip-file "fileb://$BUILD_DIR/function.zip" >/dev/null
  aws lambda wait function-updated --function-name "$FUNCTION_NAME" --region "$REGION"
else
  echo "== 3/6 関数を新規作成 =="
  aws lambda create-function \
    --function-name "$FUNCTION_NAME" --region "$REGION" \
    --runtime "$RUNTIME" --handler app.handler \
    --architectures x86_64 --memory-size 256 --timeout 10 \
    --role "$ROLE_ARN" \
    --zip-file "fileb://$BUILD_DIR/function.zip" >/dev/null
  aws lambda wait function-active --function-name "$FUNCTION_NAME" --region "$REGION"
fi

echo "== 4/6 環境変数を設定 =="
aws lambda update-function-configuration \
  --function-name "$FUNCTION_NAME" --region "$REGION" \
  --environment "$ENVIRONMENT" >/dev/null
aws lambda wait function-updated --function-name "$FUNCTION_NAME" --region "$REGION"

echo "== 5/6 Function URL を有効化 =="
if ! aws lambda get-function-url-config --function-name "$FUNCTION_NAME" --region "$REGION" >/dev/null 2>&1; then
  aws lambda create-function-url-config \
    --function-name "$FUNCTION_NAME" --region "$REGION" \
    --auth-type NONE >/dev/null
  aws lambda add-permission \
    --function-name "$FUNCTION_NAME" --region "$REGION" \
    --statement-id FunctionURLAllowPublicAccess \
    --action lambda:InvokeFunctionUrl \
    --principal '*' \
    --function-url-auth-type NONE >/dev/null
  # Function URL 経由の呼び出しには lambda:InvokeFunction も必要
  aws lambda add-permission \
    --function-name "$FUNCTION_NAME" --region "$REGION" \
    --statement-id FunctionURLAllowPublicAccessInvoke \
    --action lambda:InvokeFunction \
    --principal '*' \
    --invoked-via-function-url >/dev/null
fi

FUNCTION_URL="$(aws lambda get-function-url-config \
  --function-name "$FUNCTION_NAME" --region "$REGION" \
  --query 'FunctionUrl' --output text)"

echo "== 6/6 API Gateway (HTTP API) を作成 =="
# Function URL は 401 の WWW-Authenticate を x-amzn-Remapped-www-authenticate に
# リネームしてしまうため、ブラウザの Basic 認証ダイアログが出ない。
# API Gateway HTTP API (v2) はリネームしないので、こちらを公開 URL にする。
ACCOUNT_ID="$(aws sts get-caller-identity --query Account --output text)"
API_ID="$(aws apigatewayv2 get-apis --region "$REGION" \
  --query "Items[?Name=='$FUNCTION_NAME'].ApiId | [0]" --output text)"
if [ -z "$API_ID" ] || [ "$API_ID" = "None" ]; then
  API_ID="$(aws apigatewayv2 create-api \
    --name "$FUNCTION_NAME" --protocol-type HTTP --region "$REGION" \
    --target "arn:aws:lambda:$REGION:$ACCOUNT_ID:function:$FUNCTION_NAME" \
    --query 'ApiId' --output text)"
fi
# HTTP API から Lambda を呼ぶ許可（冪等：既にあれば無視）
aws lambda add-permission \
  --function-name "$FUNCTION_NAME" --region "$REGION" \
  --statement-id apigateway-invoke \
  --action lambda:InvokeFunction \
  --principal apigateway.amazonaws.com \
  --source-arn "arn:aws:execute-api:$REGION:$ACCOUNT_ID:$API_ID/*" >/dev/null 2>&1 || true

HTTP_API_URL="https://$API_ID.execute-api.$REGION.amazonaws.com/"

cat <<EOF

デプロイ完了
  ★ ブラウザ用 URL (Basic 認証ダイアログあり)
    $HTTP_API_URL

  Function URL (参考)
    $FUNCTION_URL
    ※ Function URL は WWW-Authenticate をリネームするため、ブラウザの
      認証ダイアログは出ません（curl -u admin:admin では利用可）。

  Basic 認証   : $BASIC_USER / $BASIC_PASS
  ログイン     : $LOGIN_USER / $LOGIN_PASS
  リージョン   : $REGION

削除する場合: ./destroy.sh
EOF
