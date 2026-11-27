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
#        되돌리지 않는다. 그리고 3의 실행이 반영할 이미지로 돌았는지 확인한다. 반영끼리는 서로를
#        기다리지 않으므로, 다른 반영이 Job의 이미지를 바꾼 직후에 실행이 시작됐을 수 있다.
#     5. 서비스의 이미지를 바꾼다.
#     6. 서비스를 조회해 주소, 서비스가 쓰는 이미지, 트래픽을 읽는다. 그 이미지가 반영한 이미지인지,
#        트래픽을 모두 받는 리비전이 있고 그 리비전이 반영한 이미지로 도는지, <주소>/api/health가
#        {"status":"ok"}를 답하는지 확인한다. 사람이 반영을 되돌리려고 이전 리비전으로 트래픽을
#        옮겨 두었으면 새 리비전은 트래픽을 받지 않는다. 그때는 트래픽을 옮기지 않고 실패로 끝내며,
#        트래픽을 최신 리비전으로 돌리는 명령을 알린다.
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
# 조회 결과를 나눌 때 탭 대신 쓰는 구분자. 탭은 read가 공백으로 보아 빈 칸을 건너뛰지만, 이 문자는
# 공백이 아니라서 빈 칸도 자리를 지킨다.
readonly SEP=$'\x1f'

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
# --format은 출력만 정한다. 그 실행이 돈 이미지를 표준 출력에 찍게 한다.
if ! executed_image="$(gcloud_run run jobs execute "$JOB" --wait \
  --format 'value(spec.template.spec.containers[0].image)')"; then
  fail "마이그레이션(Job ${JOB}의 실행)이 실패했다. 새 코드가 옛 스키마 위에서 돌지 않도록 서비스를 바꾸지 않는다."
fi

# --- 4. 다시 최신인지 확인 --------------------------------------------------------------------

ensure_latest "마이그레이션은 끝났으며 되돌리지 않는다. 서비스는 그 커밋의 CI가 바꾼다."

# 여기까지 왔으면 이 커밋이 아직 최신이다. 그런데 실행이 다른 이미지로 돌았다면, 옛 커밋의 반영이
# 이 반영의 Job 갱신과 실행 사이에 Job의 이미지를 바꾼 것이다. 그러면 이 커밋의 마이그레이션이
# 돌았다고 볼 수 없다.
if [ "$executed_image" != "$IMAGE" ]; then
  fail "마이그레이션 실행이 반영할 이미지(${IMAGE})가 아니라 '${executed_image}'로 돌았다. 다른 반영과 겹친 것으로 보인다. 새 코드가 옛 스키마 위에서 돌지 않도록 서비스를 바꾸지 않는다. 이 커밋의 CI를 다시 돌린다."
fi

# --- 5. 서비스 --------------------------------------------------------------------------------

echo "서비스 ${SERVICE}의 이미지를 ${IMAGE}로 바꾼다."
if ! gcloud_run run services update "$SERVICE" --image "$IMAGE"; then
  fail "서비스 ${SERVICE}의 이미지를 바꾸지 못했다."
fi

# --- 6. 확인 ----------------------------------------------------------------------------------

# value() 형식은 값을 탭으로 나눠 한 줄에 찍는다. 빈 값이 있어도 자리가 밀리지 않도록 탭의 수를
# 확인하고, 탭을 공백이 아닌 구분자로 바꿔 나눈다. 트래픽은 첫 대상만 본다. 첫 대상이 100%를 받으면
# 다른 대상은 트래픽을 받지 않는다.
if ! described="$(gcloud_run run services describe "$SERVICE" \
  --format 'value(status.url,spec.template.spec.containers[0].image,status.traffic[0].revisionName,status.traffic[0].percent)')"; then
  fail "서비스 ${SERVICE}를 조회하지 못했다."
fi
tabs="${described//[^$TAB]/}"
if [ "${#tabs}" -ne 3 ]; then
  fail "서비스 ${SERVICE}의 조회 결과에서 주소, 이미지, 트래픽을 읽지 못했다."
fi
IFS="$SEP" read -r url served_image traffic_revision traffic_percent <<<"${described//$TAB/$SEP}"

if [ "$served_image" != "$IMAGE" ]; then
  fail "서비스 ${SERVICE}가 쓰는 이미지(${served_image})가 반영한 이미지(${IMAGE})와 다르다."
fi

# 템플릿의 이미지가 맞아도, 사람이 이전 리비전으로 트래픽을 옮겨 두었으면 새 리비전은 트래픽을 받지
# 않는다. 그래서 트래픽을 모두 받는 리비전이 반영한 이미지로 도는지를 본다. 트래픽은 옮기지 않는다.
# CI는 이미지 말고 다른 설정을 바꾸지 않으며, 트래픽을 옮겨 둔 것은 사람의 판단이기 때문이다.
restore="되돌린 이유가 해결됐으면 사람이 'gcloud run services update-traffic ${SERVICE} --to-latest --project ${PROJECT} --region ${REGION}'으로 트래픽을 최신 리비전으로 돌린다. 이 스크립트는 트래픽을 옮기지 않는다."
if [ -z "$traffic_revision" ] || [ "$traffic_percent" != "100" ]; then
  fail "서비스 ${SERVICE}에 트래픽을 모두 받는 리비전이 없다(트래픽의 첫 대상: ${traffic_revision:-읽지 못함}, ${traffic_percent:-?}%). 새 코드가 서빙되는지 알 수 없다. ${restore}"
fi
if ! serving_image="$(gcloud_run run revisions describe "$traffic_revision" \
  --format 'value(spec.containers[0].image)')"; then
  fail "트래픽을 받는 리비전 ${traffic_revision}을 조회하지 못했다."
fi
if [ "$serving_image" != "$IMAGE" ]; then
  fail "서비스 ${SERVICE}의 트래픽을 모두 받는 리비전 ${traffic_revision}이 반영한 이미지(${IMAGE})가 아니라 '${serving_image}'로 돈다. 이전 리비전으로 트래픽을 옮겨 둔 상태이면 새 코드가 서빙되지 않는다. ${restore}"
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
