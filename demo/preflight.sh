#!/usr/bin/env bash
# Pre-flight for a recording: stack status, site URL, (optional) front-page refresh, Knowledge Base ingestion, the live
# scenario gate and (optional) the demo-state reset. Reads .env and .demo-password; prints neither.
#
#   demo/preflight.sh                      checks + scenario gate
#   demo/preflight.sh --refresh-front-page also re-runs the front-page refresh Lambda
#   demo/preflight.sh --reset              also resets the demo state (listings, wallet, orders, confirmations)
#   demo/preflight.sh --skip-scenarios     skip the scenario gate (about 2 minutes)
set -euo pipefail
cd "$(dirname "$0")/.."
set -a; source .env; set +a

REFRESH=0; RESET=0; SCENARIOS=1
for arg in "$@"; do
  case "$arg" in
    --refresh-front-page) REFRESH=1 ;;
    --reset) RESET=1 ;;
    --skip-scenarios) SCENARIOS=0 ;;
    *) echo "unknown option: $arg" >&2; exit 2 ;;
  esac
done

echo "== Stacks"
aws cloudformation describe-stacks \
  --query "Stacks[?starts_with(StackName,'PokeManager')].[StackName,StackStatus]" --output text | column -t
NOT_READY=$(aws cloudformation describe-stacks \
  --query "Stacks[?starts_with(StackName,'PokeManager') && !ends_with(StackStatus,'_COMPLETE')].StackName" --output text)
if [ -n "$NOT_READY" ]; then echo "Not ready: $NOT_READY" >&2; exit 1; fi

SITE=$(aws cloudformation describe-stacks --stack-name PokeManagerWeb \
  --query "Stacks[0].Outputs[?OutputKey=='SiteUrl'].OutputValue" --output text)
echo "== Site: $SITE (HTTP $(curl -s -o /dev/null -w '%{http_code}' "$SITE/"))"

if [ "$REFRESH" = 1 ]; then
  echo "== Front-page refresh"
  FN=$(aws cloudformation describe-stacks --stack-name PokeManagerPipeline \
    --query "Stacks[0].Outputs[?OutputKey=='RefreshFrontPageName'].OutputValue" --output text)
  aws lambda invoke --function-name "$FN" /dev/stdout; echo
fi

echo "== Knowledge Base ingestion"
KB=$(aws cloudformation describe-stacks --stack-name PokeManagerKnowledge \
  --query "Stacks[0].Outputs[?OutputKey=='KnowledgeBaseId'].OutputValue" --output text)
DS=$(aws cloudformation describe-stacks --stack-name PokeManagerKnowledge \
  --query "Stacks[0].Outputs[?OutputKey=='DataSourceId'].OutputValue" --output text)
aws bedrock-agent list-ingestion-jobs --knowledge-base-id "$KB" --data-source-id "$DS" \
  --query "ingestionJobSummaries[0].[status,updatedAt]" --output text

if [ "$SCENARIOS" = 1 ]; then
  echo "== Scenario gate against the live Gateway"
  PM_LIVE=1 .venv/bin/python -m pytest tests/scenarios -q
fi

if [ "$RESET" = 1 ]; then
  echo "== Demo state reset"
  DEMO_PASSWORD="$(cat .demo-password)" .venv/bin/python scripts/seed.py --demo --env-from-stack
fi

echo "== Photos in demo/photos"
ls demo/photos
echo "Ready. Window A: frank@example.com. Window B (private): admin@example.com on /admin. Window C: the console tabs in demo/cheat-sheet.md."
