#!/usr/bin/env bash
# main의 CI가 부르는 반영 스크립트. 마이그레이션 Job을 먼저 실행하고, 성공하면 Cloud Run 서비스의
# 이미지를 바꾼다(docs/ADR.md의 ADR-034, docs/backlog/epic-2/E2-deploy.md의 S2.3).
#
#   사용법:
#     GITHUB_SHA=<40자리 16진수> GITHUB_REPOSITORY=<소유자>/<저장소> \
#       scripts/cloud-run-deploy.sh docker.io/<이름>/<저장소>:sha-$GITHUB_SHA
#
#   GITHUB_SHA와 GITHUB_REPOSITORY는 GitHub Actions가 넣어 주는 환경변수다. 사람이 로컬에서 처음
#   배포를 확인할 때에도 같은 변수를 직접 넣어 부른다. gcloud에는 미리 로그인해 둔다.
#
#   순서:
#     1. 입력을 확인한다. 인자는 이미지 하나이고, 그 태그는 sha-$GITHUB_SHA여야 한다. latest와 다른
#        커밋의 sha- 태그는 받지 않는다. 틀리면 gcloud와 git을 부르지 않는다.
#     2. GITHUB_SHA가 아직 main의 최신인지 확인한다(git ls-remote). 아니면 아무것도 바꾸지 않고
#        끝난다. 더 새 커밋의 CI가 반영하기 때문이다.
#     3. 마이그레이션 Job의 이미지를 바꾸고, 실행해서 끝나기를 기다린다(--wait). 실패하면 서비스를
#        바꾸지 않는다. 새 코드가 옛 스키마 위에서 돌면 안 되기 때문이다.
#     4. 다시 main의 최신인지 확인한다. 마이그레이션을 기다리는 사이에 새 커밋이 합쳐졌으면 서비스를
#        바꾸지 않고 끝난다. 그 커밋의 CI가 서비스를 바꾼다. 마이그레이션은 앞으로만 가므로
#        되돌리지 않는다.
#     5. 서비스의 이미지를 바꾼다.
#     6. 서비스를 조회해 주소와 서비스가 쓰는 이미지를 읽고, 그 이미지가 반영한 이미지인지와
#        <주소>/api/health가 {"status":"ok"}를 답하는지 확인한다.
#     7. 반영한 이미지와 주소를 출력한다.
#
#   종료 코드:
#     0  반영했다. 또는 main에 더 새 커밋이 있어 건너뛰었다(이유를 출력한다).
#     1  main의 최신을 조회하지 못했거나, gcloud 명령이 실패했거나, 반영한 뒤의 확인이 어긋났다.
#     2  입력이 틀렸다. 아무것도 부르지 않았다.
#
# 이 스크립트는 서비스와 Job의 이미지만 바꾼다. 시크릿의 참조, 서비스 계정, 인스턴스 수 같은 설정은
# scripts/prod_env.py 한 곳에서 정하므로, 갱신 명령에 --image 말고 다른 설정 옵션을 넘기지 않는다.
# 순서는 concurrency 그룹이나 잠금이 아니라 반영 직전의 최신 확인으로 지킨다(ADR-034, ADR-014).
#
# - 아래 네 상수는 scripts/prod_env.py의 같은 이름의 상수와 값이 같아야 한다. 테스트가 둘을 대조하므로
#   한 줄에 하나씩 NAME="값" 꼴로 둔다.
# - 모든 gcloud 명령에 --project, --region, --quiet를 붙인다. 실행하는 사람이나 CI의 gcloud 기본
#   설정에 기대지 않고, 묻는 창 때문에 멈추지 않게 하기 위해서다.
# - gcloud, git, curl은 PATH에서 찾는다. 테스트가 PATH의 맨 앞에 가짜 명령을 둔다.
# - latest 태그를 쓰지 않는다. 거의 동시에 두 번 합쳐지면 latest가 옛 커밋을 가리킬 수 있다
#   (docs/INFRA.md 3.7절).
#
#   테스트: bash scripts/cloud-run-deploy.test.sh
set -euo pipefail

PROJECT="diegesis-front"
REGION="asia-southeast1"
SERVICE="diegesis-be"
JOB="diegesis-be-migrate"
readonly PROJECT REGION SERVICE JOB

readonly HEALTH_BODY='{"status":"ok"}'
readonly TAB=$'\t'

usage() {
  echo "사용법: GITHUB_SHA=<40자리 16진수> GITHUB_REPOSITORY=<소유자>/<저장소> $0 docker.io/<이름>/<저장소>:sha-\$GITHUB_SHA" >&2
}

reject() { # reject <이유> — 입력이 틀렸다. 아무것도 부르지 않고 2로 끝낸다.
  echo "오류: $1" >&2
  exit 2
}

fail() { # fail <이유>
  echo "오류: $1" >&2
  exit 1
}

# --- 1. 입력 확인 -----------------------------------------------------------------------------

if [ "$#" -ne 1 ]; then
  usage
  reject "인자는 반영할 이미지 하나여야 한다(받은 인자 ${#}개)."
fi
IMAGE="$1"
SHA="${GITHUB_SHA:-}"
REPOSITORY="${GITHUB_REPOSITORY:-}"

sha_pattern='^[0-9a-f]{40}$'
if ! [[ "$SHA" =~ $sha_pattern ]]; then
  reject "GITHUB_SHA는 40자리 소문자 16진수여야 한다(받은 값: '${SHA}')."
fi

repository_pattern='^[A-Za-z0-9-]+/[A-Za-z0-9._-]+$'
if ! [[ "$REPOSITORY" =~ $repository_pattern ]] || [ "${REPOSITORY#*/}" = "." ] || [ "${REPOSITORY#*/}" = ".." ]; then
  reject "GITHUB_REPOSITORY는 <소유자>/<저장소> 꼴이어야 한다(받은 값: '${REPOSITORY}')."
fi

# scripts/prod_env.py의 IMAGE_PATTERN과 같은 꼴이되, 태그는 이 커밋의 것만 받는다.
image_pattern="^docker\\.io/[a-z0-9]+([._-][a-z0-9]+)*/[a-z0-9]+([._-][a-z0-9]+)*:sha-${SHA}\$"
if ! [[ "$IMAGE" =~ $image_pattern ]]; then
  reject "이미지는 docker.io/<이름>/<저장소>:sha-${SHA} 꼴이어야 한다(받은 값: '${IMAGE}'). latest와 다른 커밋의 sha- 태그는 반영하지 않는다."
fi
readonly IMAGE SHA REPOSITORY

# --- 도우미 -----------------------------------------------------------------------------------

gcloud_run() { # gcloud_run <gcloud 인자...> — 모든 gcloud 명령에 프로젝트, 리전, --quiet를 붙인다.
  gcloud "$@" --project "$PROJECT" --region "$REGION" --quiet
}

# GITHUB_SHA가 아직 main의 최신인지 본다. 최신이면 돌아오고, 더 새 커밋이 있으면 이유를 출력하고
# 0으로 끝낸다. 조회가 실패하거나 결과가 비면 1로 끝낸다. 최신인지 모르는 채로 이어 가면 옛 커밋이
# 새 커밋을 덮어쓸 수 있기 때문이다.
ensure_latest() { # ensure_latest <건너뛸 때 덧붙일 설명>
  local remote="https://github.com/${REPOSITORY}" out head
  if ! out="$(GIT_TERMINAL_PROMPT=0 git ls-remote "$remote" refs/heads/main)"; then
    fail "main의 최신 커밋을 조회하지 못했다(git ls-remote ${remote} refs/heads/main). 최신인지 모르면 옛 커밋이 새 커밋을 덮어쓸 수 있어 반영하지 않는다."
  fi
  head="$(printf '%s\n' "$out" | awk '$2 == "refs/heads/main" && !found { print $1; found = 1 }')"
  if ! [[ "$head" =~ $sha_pattern ]]; then
    fail "main의 최신 커밋을 알 수 없다(git ls-remote ${remote} refs/heads/main의 결과가 비었거나 꼴이 틀렸다). 최신인지 모르면 옛 커밋이 새 커밋을 덮어쓸 수 있어 반영하지 않는다."
  fi
  if [ "$head" != "$SHA" ]; then
    echo "건너뜀: 더 새 커밋(${head})이 main에 있어 ${SHA}를 반영하지 않는다. $1"
    exit 0
  fi
}

# --- 2. 최신인지 확인 -------------------------------------------------------------------------

ensure_latest "아무것도 바꾸지 않았다. 그 커밋의 CI가 반영한다."

# --- 3. 마이그레이션 --------------------------------------------------------------------------

echo "마이그레이션 Job ${JOB}의 이미지를 ${IMAGE}로 바꾼다."
if ! gcloud_run run jobs update "$JOB" --image "$IMAGE"; then
  fail "마이그레이션 Job ${JOB}의 이미지를 바꾸지 못했다. 서비스를 바꾸지 않는다."
fi

echo "마이그레이션 Job ${JOB}을 실행하고 끝나기를 기다린다."
if ! gcloud_run run jobs execute "$JOB" --wait; then
  fail "마이그레이션(Job ${JOB}의 실행)이 실패했다. 새 코드가 옛 스키마 위에서 돌지 않도록 서비스를 바꾸지 않는다."
fi

# --- 4. 다시 최신인지 확인 --------------------------------------------------------------------

ensure_latest "마이그레이션은 끝났으며 되돌리지 않는다. 서비스는 그 커밋의 CI가 바꾼다."

# --- 5. 서비스 --------------------------------------------------------------------------------

echo "서비스 ${SERVICE}의 이미지를 ${IMAGE}로 바꾼다."
if ! gcloud_run run services update "$SERVICE" --image "$IMAGE"; then
  fail "서비스 ${SERVICE}의 이미지를 바꾸지 못했다."
fi

# --- 6. 확인 ----------------------------------------------------------------------------------

# value() 형식은 값을 탭으로 나눠 한 줄에 찍는다. 앞의 값(주소)이 비어도 자리가 밀리지 않도록
# read 대신 첫 탭을 기준으로 나눈다.
if ! described="$(gcloud_run run services describe "$SERVICE" \
  --format 'value(status.url,spec.template.spec.containers[0].image)')"; then
  fail "서비스 ${SERVICE}를 조회하지 못했다."
fi
case "$described" in
  *"$TAB"*) ;;
  *) fail "서비스 ${SERVICE}의 조회 결과에서 주소와 이미지를 읽지 못했다." ;;
esac
url="${described%%"$TAB"*}"
served_image="${described#*"$TAB"}"

if [ "$served_image" != "$IMAGE" ]; then
  fail "서비스 ${SERVICE}가 쓰는 이미지(${served_image})가 반영한 이미지(${IMAGE})와 다르다."
fi
case "$url" in
  https://?*) ;;
  *) fail "서비스 ${SERVICE}의 주소를 읽지 못했다(받은 값: '${url}')." ;;
esac

health_url="${url}/api/health"
echo "헬스체크 ${health_url}를 부른다."
if ! body="$(curl --silent --show-error --fail --max-time 10 \
  --retry 5 --retry-delay 3 --retry-all-errors "$health_url")"; then
  fail "헬스체크(${health_url})가 실패했다."
fi
if [ "$body" != "$HEALTH_BODY" ]; then
  fail "헬스체크(${health_url})의 본문이 ${HEALTH_BODY}가 아니다(받은 본문: '${body}')."
fi

# --- 7. 결과 ----------------------------------------------------------------------------------

echo "반영했다: 이미지 ${IMAGE}, 주소 ${url}"
