#!/usr/bin/env bash
# main의 CI가 부르는 반영 스크립트. 마이그레이션 Job을 먼저 실행하고, 성공하면 Cloud Run 서비스의
# 이미지를 바꾼다(docs/ADR.md의 ADR-034, docs/backlog/epic-2/E2-deploy.md의 S2.3).
#
#   사용법:
#     GITHUB_SHA=<40자리 16진수> GITHUB_REPOSITORY=<소유자>/<저장소> \
#       scripts/cloud-run-deploy.sh docker.io/<이름>/<저장소>:sha-$GITHUB_SHA
#
#   테스트: bash scripts/cloud-run-deploy.test.sh
set -euo pipefail

PROJECT="diegesis-front"
REGION="asia-southeast1"
SERVICE="diegesis-be"
JOB="diegesis-be-migrate"

exit 1
