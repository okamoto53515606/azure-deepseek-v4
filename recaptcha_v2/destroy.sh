#!/usr/bin/env bash
# デモ用リソース（Lambda 関数 / Function URL / IAM ロール）を削除する
#
#   使い方: ./destroy.sh
set -euo pipefail

REGION="${REGION:-us-east-1}"
FUNCTION_NAME="${FUNCTION_NAME:-recaptcha-v2-demo}"
ROLE_NAME="${ROLE_NAME:-recaptcha-v2-demo-role}"

API_ID="$(aws apigatewayv2 get-apis --region "$REGION" \
  --query "Items[?Name=='$FUNCTION_NAME'].ApiId | [0]" --output text 2>/dev/null || true)"
if [ -n "$API_ID" ] && [ "$API_ID" != "None" ]; then
  echo "API Gateway (HTTP API) を削除: $API_ID"
  aws apigatewayv2 delete-api --api-id "$API_ID" --region "$REGION"
else
  echo "API Gateway (HTTP API) は存在しません"
fi

if aws lambda get-function --function-name "$FUNCTION_NAME" --region "$REGION" >/dev/null 2>&1; then
  if aws lambda get-function-url-config --function-name "$FUNCTION_NAME" --region "$REGION" >/dev/null 2>&1; then
    echo "Function URL 設定を削除"
    aws lambda delete-function-url-config --function-name "$FUNCTION_NAME" --region "$REGION"
  fi
  echo "Lambda 関数を削除: $FUNCTION_NAME"
  aws lambda delete-function --function-name "$FUNCTION_NAME" --region "$REGION"
else
  echo "Lambda 関数は存在しません: $FUNCTION_NAME"
fi

if aws iam get-role --role-name "$ROLE_NAME" >/dev/null 2>&1; then
  echo "IAM ロールを削除: $ROLE_NAME"
  aws iam detach-role-policy \
    --role-name "$ROLE_NAME" \
    --policy-arn "arn:aws:iam::aws:policy/service-role/AWSLambdaBasicExecutionRole" >/dev/null 2>&1 || true
  aws iam delete-role --role-name "$ROLE_NAME"
else
  echo "IAM ロールは存在しません: $ROLE_NAME"
fi

echo "完了"
