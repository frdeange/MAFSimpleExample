#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")"

ask_required() {
  local prompt="$1"
  local value=""
  while [[ -z "$value" ]]; do
    read -r -p "$prompt" value
    value="$(echo "$value" | xargs)"
    if [[ -z "$value" ]]; then
      echo "This value is required."
    fi
  done
  echo "$value"
}

PROJECT_NAME="$(ask_required "Project name (project_name): ")"
LOCATION="$(ask_required "Azure region (location, e.g. spaincentral): ")"

SUBSCRIPTION_ID=""
read -r -p "Subscription ID (optional, press Enter to use active one): " SUBSCRIPTION_ID
SUBSCRIPTION_ID="$(echo "$SUBSCRIPTION_ID" | xargs)"

echo
echo "Running checks and plan..."
terraform fmt -check -recursive
terraform init
terraform validate

PLAN_CMD=(terraform plan -out tfplan -var "project_name=${PROJECT_NAME}" -var "location=${LOCATION}")
if [[ -n "$SUBSCRIPTION_ID" ]]; then
  PLAN_CMD+=( -var "subscription_id=${SUBSCRIPTION_ID}" )
fi
"${PLAN_CMD[@]}"

echo
echo "Plan generated at tfplan."
read -r -p "Apply now? (yes/no): " APPLY_ANSWER
APPLY_ANSWER="$(echo "$APPLY_ANSWER" | tr '[:upper:]' '[:lower:]' | xargs)"

if [[ "$APPLY_ANSWER" == "yes" ]]; then
  terraform apply tfplan
else
  echo "Apply canceled. You can apply later with: terraform apply tfplan"
fi
