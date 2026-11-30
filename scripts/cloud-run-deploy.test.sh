#!/usr/bin/env bash
# cloud-run-deploy.sh 검증(docs/backlog/epic-2/testcase.md의 TC-2.3.1부터 TC-2.3.5).
# 통과/실패 수를 찍고 하나라도 실패하면 1로 끝난다.
#   실행: bash scripts/cloud-run-deploy.test.sh
#
# 이 스크립트가 틀리면 운영이 깨진다. 서비스를 마이그레이션보다 먼저 바꾸거나 마이그레이션의 실패를
# 무시하면 새 코드가 옛 스키마 위에서 돌고, 최신인지를 한 번만 보면 옛 커밋이 새 커밋을 덮어쓴다.
# 그래서 실제 gcloud, git, curl 대신 PATH의 맨 앞에 둔 가짜 명령이 받은 인자를 기록하고, 테스트는
# 그 기록을 본다. 가짜 명령 없이 반영 스크립트를 돌리지 않는다. jq는 실제의 것을 쓴다(값만 읽는다).
#
# Cloud Run은 Artifact Registry의 원격 저장소(Docker Hub를 받아 오는 dockerhub)로 받은 이미지로 돈
# 실행과 리비전의 이미지를 태그가 아니라 <원격 저장소>/<저장소>@sha256:<linux/amd64 이미지의 digest>로
# 기록한다(2026-11-30 실측). 가짜 gcloud도 그렇게 답하고, 가짜 curl은 Docker Hub의 토큰과
# 매니페스트(이미지 목록) 요청에 답한다. digest는 원격 저장소가 받아 오는 Docker Hub에서 읽는다.
# 가짜 레지스트리가 태그 sha-<커밋>의 linux/amd64 이미지에 주는 digest는 sha256:<커밋><0 24개>다.
set -u

# 이 테스트가 무인 세션 안에서 돌면 그 세션의 HARNESS_* 변수를 물려받는다. 반영 스크립트는 이
# 변수를 쓰지 않지만, 다른 셸 테스트와 같이 물려받은 것을 지우고 시작한다.
unset HARNESS_RUN HARNESS_REVIEW HARNESS_FIX HARNESS_MODEL HARNESS_MAX_REVIEW_ROUNDS HARNESS_CHECK_CMD
# 가짜 명령을 조종하는 변수다. 바깥에서 흘러든 값이 경우를 바꾸지 않게 지운다.
unset JOB_UPDATE_FAIL EXECUTE_FAIL EXECUTION_IMAGE MAIN_AFTER_EXECUTE DESCRIBED_IMAGE READY_REVISION \
  TRAFFIC_REVISION TRAFFIC_PERCENT CURL_FAIL CURL_BODY REGISTRY_FAIL MANIFEST_BODY BASE_PATH TOKEN_BODY

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DEPLOY="$SCRIPT_DIR/cloud-run-deploy.sh"
PASS=0
FAIL=0

TMP=$(mktemp -d)
trap 'rm -rf "$TMP"' EXIT

check() { # check <설명> <기대> <실제>
  if [ "$2" = "$3" ]; then
    PASS=$((PASS + 1))
    printf '  ok    %s\n' "$1"
  else
    FAIL=$((FAIL + 1))
    printf '  FAIL  %s — want=[%s] got=[%s]\n' "$1" "$2" "$3"
  fi
}

contains() { # contains <설명> <찾을 문구> <본문>
  case "$3" in
    *"$2"*) PASS=$((PASS + 1)); printf '  ok    %s\n' "$1" ;;
    *) FAIL=$((FAIL + 1)); printf '  FAIL  %s — [%s]가 없다\n' "$1" "$2" ;;
  esac
}

lacks() { # lacks <설명> <없어야 할 문구> <본문>
  case "$3" in
    *"$2"*) FAIL=$((FAIL + 1)); printf '  FAIL  %s — [%s]가 있다\n' "$1" "$2" ;;
    *) PASS=$((PASS + 1)); printf '  ok    %s\n' "$1" ;;
  esac
}

SHA="0123456789abcdef0123456789abcdef01234567"
OTHER="fedcba9876543210fedcba9876543210fedcba98"
REPO="diegesis-labs/BE"
AR="asia-southeast1-docker.pkg.dev/diegesis-front/dockerhub"
IMAGE="$AR/x/diegesis-be:sha-$SHA"
OLD_IMAGE="$AR/x/diegesis-be:sha-$OTHER"
URL="https://diegesis-be-abc123-as.a.run.app"
HEALTH_OK='{"status":"ok"}'

digest_of() { # digest_of <이미지> — 가짜 레지스트리가 그 태그의 linux/amd64 이미지에 주는 digest
  printf 'sha256:%s000000000000000000000000' "${1##*:sha-}"
}
recorded() { # recorded <이미지> — Cloud Run이 그 이미지로 돈 실행과 리비전에 기록하는 이미지
  printf '%s/x/diegesis-be@%s' "$AR" "$(digest_of "$1")"
}

STATE="$TMP/state"
STUB_BIN="$TMP/bin"
mkdir -p "$STATE" "$STUB_BIN" "$TMP/gcloud-config"
GCLOUD_LOG="$STATE/gcloud.log"
GIT_LOG="$STATE/git.log"
CURL_LOG="$STATE/curl.log"
MAIN_HEAD_FILE="$STATE/main-head"
SERVICE_IMAGE_FILE="$STATE/service-image"
JOB_IMAGE_FILE="$STATE/job-image"

# 가짜 gcloud. 받은 인자를 호출마다 한 줄로 기록한다. --format 'value(키,...)'를 받으면 gcloud처럼
# 키마다의 값을 탭으로 이어 한 줄에 답하며, 모르는 키를 받으면 실패한다.
#   run jobs update      — --image의 값을 Job의 이미지로 기억한다. JOB_UPDATE_FAIL=1이면 실패한다.
#   run jobs execute     — MAIN_AFTER_EXECUTE가 있으면 main의 최신을 그 값으로 바꾼다(실행을 기다리는
#                          사이에 새 커밋이 합쳐진 경우). EXECUTE_FAIL=1이면 실패한다. 실행의 이미지는
#                          Cloud Run처럼 Job의 이미지를 <원격 저장소>/…@digest로 바꿔 답하며,
#                          EXECUTION_IMAGE가 있으면 그 값이다(다른 반영이 그 사이에 Job의 이미지를 바꾼
#                          경우).
#   run services update  — --image의 값을 서비스가 쓰는 이미지로 기억한다.
#   run services describe — 주소는 FAKE_URL, 템플릿의 이미지는 서비스가 쓰는 이미지(DESCRIBED_IMAGE가
#                          있으면 그 값), 준비된 최신 리비전은 READY_REVISION(없으면
#                          diegesis-be-00002-new), 트래픽의 첫 대상은 TRAFFIC_REVISION(없으면 준비된
#                          최신 리비전)과 TRAFFIC_PERCENT(없으면 100)다.
#   run revisions describe — 준비된 최신 리비전은 서비스가 쓰는 이미지로, 다른 리비전은
#                          OTHER_REVISION_IMAGE로 돈다고 답한다. 앞의 것은 Cloud Run처럼
#                          <원격 저장소>/…@digest로 답한다. 서비스의 템플릿은 태그 그대로다.
cat >"$STUB_BIN/gcloud" <<'STUB'
#!/usr/bin/env bash
printf '%s\n' "$*" >>"$GCLOUD_LOG"
recorded() { # recorded <원격 저장소>/<저장소>:sha-<커밋> — Cloud Run이 기록하는 꼴(태그 대신 digest)
  printf '%s@sha256:%s000000000000000000000000' "${1%:*}" "${1##*:sha-}"
}
option() { # option <이름> <인자...> — "--이름 값"이나 "--이름=값"의 값
  local name="$1" prev="" a value=""
  shift
  for a in "$@"; do
    [ "$prev" = "--$name" ] && value="$a"
    case "$a" in "--$name="*) value="${a#--"$name"=}" ;; esac
    prev="$a"
  done
  printf '%s' "$value"
}
print_value() { # print_value <키를 값으로 바꾸는 함수> <형식>
  local keys="${2#value(}" out="" sep="" key value
  keys="${keys%)}"
  local IFS=','
  for key in $keys; do
    if ! value="$("$1" "$key")"; then
      echo "가짜 gcloud가 모르는 키: $key" >&2
      exit 3
    fi
    out="$out$sep$value"
    sep=$'\t'
  done
  printf '%s\n' "$out"
}
ready_revision() { printf '%s' "${READY_REVISION-diegesis-be-00002-new}"; }
service_key() {
  case "$1" in
    "status.url") printf '%s' "$FAKE_URL" ;;
    "spec.template.spec.containers[0].image") printf '%s' "${DESCRIBED_IMAGE:-$(cat "$SERVICE_IMAGE_FILE")}" ;;
    "status.latestReadyRevisionName") ready_revision ;;
    "status.traffic[0].revisionName") printf '%s' "${TRAFFIC_REVISION-$(ready_revision)}" ;;
    "status.traffic[0].percent") printf '%s' "${TRAFFIC_PERCENT-100}" ;;
    *) return 1 ;;
  esac
}
revision_key() { # revision_key <리비전> <키>
  case "$2" in
    "spec.containers[0].image")
      if [ "$1" = "$(ready_revision)" ]; then
        recorded "$(cat "$SERVICE_IMAGE_FILE")"
      else
        printf '%s' "$OTHER_REVISION_IMAGE"
      fi
      ;;
    *) return 1 ;;
  esac
}
execution_key() {
  case "$1" in
    "spec.template.spec.containers[0].image") printf '%s' "${EXECUTION_IMAGE-$(recorded "$(cat "$JOB_IMAGE_FILE")")}" ;;
    *) return 1 ;;
  esac
}
format="$(option format "$@")"
case "${1:-} ${2:-} ${3:-}" in
  "run jobs update")
    if [ "${JOB_UPDATE_FAIL:-}" = "1" ]; then
      echo "ERROR: (gcloud.run.jobs.update) PERMISSION_DENIED" >&2
      exit 1
    fi
    image="$(option image "$@")"
    [ -n "$image" ] && printf '%s\n' "$image" >"$JOB_IMAGE_FILE"
    ;;
  "run jobs execute")
    [ -n "${MAIN_AFTER_EXECUTE:-}" ] && printf '%s\n' "$MAIN_AFTER_EXECUTE" >"$MAIN_HEAD_FILE"
    if [ "${EXECUTE_FAIL:-}" = "1" ]; then
      echo "ERROR: execution diegesis-be-migrate-xyz failed" >&2
      exit 1
    fi
    [ -n "$format" ] && print_value execution_key "$format"
    ;;
  "run services update")
    image="$(option image "$@")"
    [ -n "$image" ] && printf '%s\n' "$image" >"$SERVICE_IMAGE_FILE"
    ;;
  "run services describe")
    print_value service_key "$format"
    ;;
  "run revisions describe")
    revision="$4"
    this_revision_key() { revision_key "$revision" "$1"; }
    print_value this_revision_key "$format"
    ;;
esac
exit 0
STUB
chmod +x "$STUB_BIN/gcloud"

# 가짜 git. ls-remote에 상태 파일의 커밋을 main으로 답한다. 상태 파일이 비면 아무것도 답하지 않고,
# FAIL이면 원격에 닿지 못한 것처럼 실패한다.
cat >"$STUB_BIN/git" <<'STUB'
#!/usr/bin/env bash
printf '%s\n' "$*" >>"$GIT_LOG"
[ "${1:-}" = "ls-remote" ] || exit 1
head="$(cat "$MAIN_HEAD_FILE")"
if [ "$head" = "FAIL" ]; then
  echo "fatal: unable to access 'https://github.com/': Could not resolve host" >&2
  exit 128
fi
[ -n "$head" ] && printf '%s\trefs/heads/main\n' "$head"
exit 0
STUB
chmod +x "$STUB_BIN/git"

# 가짜 curl. 받은 인자를 기록하고, 마지막 인자(주소)에 따라 답한다. 표준 입력은 기록하지 않는다.
#   Docker Hub의 토큰    — REGISTRY_FAIL=token이면 실패하고, TOKEN_BODY가 있으면 그 값을, 아니면 가짜
#                          토큰(fake-registry-token)을 답한다.
#   Docker Hub의 매니페스트 — 헤더(인자의 --header와, --header @-이면 표준 입력)에 가짜 토큰의
#                          Authorization이 없으면 Docker Hub처럼 401로 실패한다. REGISTRY_FAIL=manifest면
#                          실패하고, MANIFEST_BODY가 있으면 그 값을, 아니면 linux/amd64 이미지와 빌드
#                          증명(attestation)을 담은 이미지 목록을 답한다.
#   그 밖(헬스체크)      — CURL_FAIL=1이면 실패하고, 아니면 CURL_BODY(없으면 정상 본문)를 답한다.
cat >"$STUB_BIN/curl" <<'STUB'
#!/usr/bin/env bash
printf '%s\n' "$*" >>"$CURL_LOG"
url="${*: -1}"
case "$url" in
  https://auth.docker.io/token\?*)
    if [ "${REGISTRY_FAIL:-}" = "token" ]; then
      echo "curl: (22) The requested URL returned error: 503" >&2
      exit 22
    fi
    if [ -n "${TOKEN_BODY+x}" ]; then
      printf '%s' "$TOKEN_BODY"
    else
      printf '%s' '{"token":"fake-registry-token","expires_in":300}'
    fi
    ;;
  https://registry-1.docker.io/v2/*/manifests/*)
    headers="$*"
    for a in "$@"; do
      if [ "$a" = "@-" ]; then
        headers="$headers
$(cat)"
      fi
    done
    case "$headers" in
      *"Authorization: Bearer fake-registry-token"*) ;;
      *)
        echo "curl: (22) The requested URL returned error: 401" >&2
        exit 22
        ;;
    esac
    if [ "${REGISTRY_FAIL:-}" = "manifest" ]; then
      echo "curl: (22) The requested URL returned error: 404" >&2
      exit 22
    fi
    if [ -n "${MANIFEST_BODY+x}" ]; then
      printf '%s' "$MANIFEST_BODY"
    else
      tag="${url##*/manifests/}"
      digest="sha256:${tag#sha-}000000000000000000000000"
      printf '{"schemaVersion":2,"mediaType":"application/vnd.oci.image.index.v1+json","manifests":[{"mediaType":"application/vnd.oci.image.manifest.v1+json","digest":"%s","size":1,"platform":{"architecture":"amd64","os":"linux"}},{"mediaType":"application/vnd.oci.image.manifest.v1+json","digest":"sha256:%s","size":1,"annotations":{"vnd.docker.reference.digest":"%s","vnd.docker.reference.type":"attestation-manifest"},"platform":{"architecture":"unknown","os":"unknown"}}]}' \
        "$digest" "eeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeee" "$digest"
    fi
    ;;
  *)
    if [ "${CURL_FAIL:-}" = "1" ]; then
      echo "curl: (22) The requested URL returned error: 503" >&2
      exit 22
    fi
    if [ -n "${CURL_BODY+x}" ]; then
      printf '%s' "$CURL_BODY"
    else
      printf '%s' '{"status":"ok"}'
    fi
    ;;
esac
STUB
chmod +x "$STUB_BIN/curl"

# run <인자...> — 반영 스크립트를 가짜 명령으로 돌린다. 종료 코드를 RC에, 표준 출력을 OUT에, 표준
# 오류를 ERR에 둔다. G_SHA, G_REPO는 GITHUB_SHA와 GITHUB_REPOSITORY로 넘기며, 변수를 지워 두면
# 그 환경변수 없이 돈다. MAIN_HEAD는 main의 최신이다(기본은 GITHUB_SHA와 같은 커밋).
# BASE_PATH가 있으면 가짜 명령 뒤의 PATH를 그 값으로 둔다(기본은 이 테스트의 PATH).
# 바깥(CI)의 GITHUB_SHA와 GITHUB_REPOSITORY는 물려주지 않는다. CLOUDSDK_CONFIG는 빈 임시 폴더라서,
# 가짜를 지나쳐 실제 gcloud가 불리더라도 이 컴퓨터의 gcloud 로그인과 설정에 닿지 않는다.
run() {
  rm -f "$GCLOUD_LOG" "$GIT_LOG" "$CURL_LOG"
  printf '%s\n' "${MAIN_HEAD-$SHA}" >"$MAIN_HEAD_FILE"
  printf '%s\n' "$OLD_IMAGE" >"$SERVICE_IMAGE_FILE"
  printf '%s\n' "$OLD_IMAGE" >"$JOB_IMAGE_FILE"
  local envs=(PATH="$STUB_BIN:${BASE_PATH-$PATH}" CLOUDSDK_CONFIG="$TMP/gcloud-config" FAKE_URL="${FAKE_URL-$URL}"
    GCLOUD_LOG="$GCLOUD_LOG" GIT_LOG="$GIT_LOG" CURL_LOG="$CURL_LOG"
    MAIN_HEAD_FILE="$MAIN_HEAD_FILE" SERVICE_IMAGE_FILE="$SERVICE_IMAGE_FILE"
    JOB_IMAGE_FILE="$JOB_IMAGE_FILE" OTHER_REVISION_IMAGE="$(recorded "$OLD_IMAGE")")
  [ -n "${G_SHA+x}" ] && envs+=(GITHUB_SHA="$G_SHA")
  [ -n "${G_REPO+x}" ] && envs+=(GITHUB_REPOSITORY="$G_REPO")
  OUT=$(env -u GITHUB_SHA -u GITHUB_REPOSITORY "${envs[@]}" bash "$DEPLOY" "$@" 2>"$TMP/err")
  RC=$?
  ERR=$(cat "$TMP/err")
}

gcloud_calls() { cat "$GCLOUD_LOG" 2>/dev/null; }
git_calls() { cat "$GIT_LOG" 2>/dev/null; }
curl_calls() { cat "$CURL_LOG" 2>/dev/null; }
nth_gcloud() { sed -n "${1}p" "$GCLOUD_LOG" 2>/dev/null; }
count() { # count <파일> — 줄 수
  if [ -f "$1" ]; then wc -l <"$1" | tr -d ' '; else echo 0; fi
}
flags() { # flags <호출 한 줄> — 그 호출의 옵션 이름을 정렬해 한 줄로 찍는다(--a=b는 --a로 본다)
  printf '%s\n' "$1" | tr ' ' '\n' | grep -- '^--' | sed 's/=.*//' | sort | tr '\n' ' '
}
has_option() { # has_option <설명> <호출 한 줄> <옵션> <값> — "--옵션 값"이나 "--옵션=값"이 있는지
  case " $2 " in
    *" $3 $4 "* | *" $3=$4 "*) PASS=$((PASS + 1)); printf '  ok    %s\n' "$1" ;;
    *) FAIL=$((FAIL + 1)); printf '  FAIL  %s — [%s %s]가 없다: %s\n' "$1" "$3" "$4" "$2" ;;
  esac
}

G_SHA="$SHA"
G_REPO="$REPO"

echo "준비"
check "가짜 gcloud가 실제 gcloud보다 먼저 잡힌다" "$STUB_BIN/gcloud" "$(PATH="$STUB_BIN:$PATH" command -v gcloud)"
check "가짜 git이 먼저 잡힌다" "$STUB_BIN/git" "$(PATH="$STUB_BIN:$PATH" command -v git)"
check "가짜 curl이 먼저 잡힌다" "$STUB_BIN/curl" "$(PATH="$STUB_BIN:$PATH" command -v curl)"

echo "TC-2.3.1 정상 — 마이그레이션 뒤에 서비스를 바꾼다"
run "$IMAGE"
check "종료 코드 0" 0 "$RC"
check "gcloud를 다섯 번 부른다" 5 "$(count "$GCLOUD_LOG")"
contains "1: Job의 이미지를 바꾼다" "run jobs update diegesis-be-migrate " "$(nth_gcloud 1)"
has_option "1: Job에 반영할 이미지를 준다" "$(nth_gcloud 1)" --image "$IMAGE"
contains "2: Job을 실행한다" "run jobs execute diegesis-be-migrate " "$(nth_gcloud 2)"
contains "2: Job이 끝나기를 기다린다" " --wait" " $(nth_gcloud 2) "
contains "2: 그 실행이 돈 이미지를 읽는다" "spec.template.spec.containers[0].image" "$(nth_gcloud 2)"
contains "3: 서비스의 이미지를 바꾼다" "run services update diegesis-be " "$(nth_gcloud 3)"
has_option "3: 서비스에 반영할 이미지를 준다" "$(nth_gcloud 3)" --image "$IMAGE"
contains "4: 서비스를 조회한다" "run services describe diegesis-be " "$(nth_gcloud 4)"
contains "4: 서비스의 주소를 읽는다" "status.url" "$(nth_gcloud 4)"
contains "4: 서비스가 쓰는 이미지를 읽는다" "spec.template.spec.containers[0].image" "$(nth_gcloud 4)"
contains "4: 트래픽을 받는 리비전을 읽는다" "status.traffic[0].revisionName" "$(nth_gcloud 4)"
contains "4: 그 리비전이 받는 트래픽의 비율을 읽는다" "status.traffic[0].percent" "$(nth_gcloud 4)"
contains "5: 트래픽을 받는 리비전을 조회한다" "run revisions describe diegesis-be-00002-new " "$(nth_gcloud 5)"
contains "5: 그 리비전이 도는 이미지를 읽는다" "spec.containers[0].image" "$(nth_gcloud 5)"
for i in 1 2 3 4 5; do
  has_option "$i: 프로젝트는 diegesis-front" "$(nth_gcloud "$i")" --project diegesis-front
  has_option "$i: 리전은 asia-southeast1" "$(nth_gcloud "$i")" --region asia-southeast1
  contains "$i: 묻지 않고 실행한다(--quiet)" " --quiet " " $(nth_gcloud "$i") "
done
check "Job의 갱신은 이미지 말고 다른 설정을 넘기지 않는다" "--image --project --quiet --region " "$(flags "$(nth_gcloud 1)")"
check "Job의 실행에는 기다림과 출력 형식 말고 다른 옵션이 없다" "--format --project --quiet --region --wait " "$(flags "$(nth_gcloud 2)")"
check "서비스의 갱신은 이미지 말고 다른 설정을 넘기지 않는다" "--image --project --quiet --region " "$(flags "$(nth_gcloud 3)")"
lacks "latest를 쓰지 않는다" "latest" "$(gcloud_calls)"
check "main의 최신을 두 번 확인한다(시작할 때와 서비스를 바꾸기 전)" \
  "ls-remote https://github.com/$REPO refs/heads/main
ls-remote https://github.com/$REPO refs/heads/main" "$(git_calls)"
contains "헬스체크는 서비스 주소의 /api/health를 부른다" "$URL/api/health" "$(curl_calls)"
contains "헬스체크에 시간 제한이 있다" "--max-time" "$(curl_calls)"
contains "헬스체크를 다시 시도한다" "--retry" "$(curl_calls)"
contains "반영한 이미지를 출력한다" "$IMAGE" "$OUT"
contains "서비스의 주소를 출력한다" "$URL" "$OUT"
contains "Docker Hub에서 그 저장소를 읽을 토큰을 받는다" "https://auth.docker.io/token?service=registry.docker.io&scope=repository:x/diegesis-be:pull" "$(curl_calls)"
contains "Docker Hub에서 그 태그의 이미지 목록을 읽는다" "https://registry-1.docker.io/v2/x/diegesis-be/manifests/sha-$SHA" "$(curl_calls)"
contains "이미지 목록의 형식을 받는다고 알린다" "application/vnd.oci.image.index.v1+json" "$(curl_calls)"
contains "레지스트리 조회에 시간 제한이 있다" "--max-time" "$(grep -F 'docker.io' "$CURL_LOG" 2>/dev/null)"
# 토큰은 표준 입력(--header @-)으로만 넘긴다. 명령 인자에 두면 ps나 CI의 명령 기록에 남는다(ADR-038).
# 가짜 레지스트리는 그 토큰의 Authorization이 없으면 401로 실패하므로, 위의 종료 코드 0이 전달의 증거다.
lacks "토큰을 명령 인자에 남기지 않는다" "fake-registry-token" "$(curl_calls)"

echo "TC-2.3.7 반영할 이미지의 digest — Cloud Run은 실행과 리비전의 이미지를 digest로 기록한다"
EXECUTION_IMAGE="$IMAGE" run "$IMAGE"
check "실행의 이미지가 태그 그대로 기록돼도 0" 0 "$RC"
EXECUTION_IMAGE="$AR/x/diegesis-be@$(digest_of "$IMAGE")" run "$IMAGE"
check "원격 저장소의 <저장소>@<그 digest>로 기록되면 0" 0 "$RC"
for other_host in mirror.gcr.io docker.io; do
  EXECUTION_IMAGE="$other_host/x/diegesis-be@$(digest_of "$IMAGE")" run "$IMAGE"
  check "digest가 같아도 원격 저장소가 아닌 이름(${other_host})이면 1" 1 "$RC"
done
EXECUTION_IMAGE="$AR/y/other@$(digest_of "$IMAGE")" run "$IMAGE"
check "digest가 같아도 다른 저장소면 1" 1 "$RC"
lacks "그때 서비스의 이미지를 바꾸지 않는다" "run services update" "$(gcloud_calls)"
EXECUTION_IMAGE="$AR/x/diegesis-be@$(digest_of "$OLD_IMAGE")" run "$IMAGE"
check "다른 digest(다른 커밋의 이미지)로 돌았으면 1" 1 "$RC"
contains "그때 반영할 이미지의 digest를 알린다" "$(digest_of "$IMAGE")" "$ERR"
for failing in token manifest; do
  REGISTRY_FAIL="$failing" run "$IMAGE"
  check "Docker Hub의 ${failing} 조회가 실패하면 1" 1 "$RC"
  check "그때 gcloud를 부르지 않는다(${failing})" "" "$(gcloud_calls)"
  contains "그때 Docker Hub를 조회하지 못했다고 알린다(${failing})" "Docker Hub" "$ERR"
done
MANIFEST_BODY="$(printf '{"schemaVersion":2,"mediaType":"application/vnd.oci.image.index.v1+json","manifests":[{"digest":"%s","platform":{"architecture":"arm64","os":"linux"}},{"digest":"%s","platform":{"architecture":"amd64","os":"linux"}}]}' \
  "$(digest_of "$OLD_IMAGE")" "$(digest_of "$IMAGE")")" run "$IMAGE"
check "linux/amd64가 목록의 맨 앞이 아니어도 그 digest를 고른다" 0 "$RC"
MANIFEST_BODY='{"schemaVersion":2,"mediaType":"application/vnd.oci.image.index.v1+json","manifests":[{"digest":"sha256:aaaa","platform":{"architecture":"arm64","os":"linux"}}]}' run "$IMAGE"
check "이미지 목록에 linux/amd64가 없으면 1" 1 "$RC"
check "그때 gcloud를 부르지 않는다" "" "$(gcloud_calls)"
contains "그때 linux/amd64를 찾지 못했다고 알린다" "linux/amd64" "$ERR"
MANIFEST_BODY='not json' run "$IMAGE"
check "이미지 목록을 읽지 못하면 1" 1 "$RC"
check "그때 gcloud를 부르지 않는다" "" "$(gcloud_calls)"
# 읽지 못하면 아무것도 바꾸지 않는다(스크립트 머리 주석 2, ADR-038). 실패 쪽으로 틀리는 구현도
# 마이그레이션을 실행한 뒤에야 멈추면 안 된다(3차 리뷰 TST-2).
for body in 'not json' '{"token":""}' '{"expires_in":300}' '{"token":123}'; do
  TOKEN_BODY="$body" run "$IMAGE"
  check "토큰 응답이 ${body}이면 1" 1 "$RC"
  check "그때 gcloud를 부르지 않는다(${body})" "" "$(gcloud_calls)"
  lacks "그때 이미지 목록을 요청하지 않는다(${body})" "/manifests/" "$(curl_calls)"
  contains "그때 토큰을 읽지 못했다고 알린다(${body})" "토큰" "$ERR"
done
MANIFEST_BODY="$(printf '{"schemaVersion":2,"mediaType":"application/vnd.oci.image.index.v1+json","manifests":[{"digest":"%s","platform":{"architecture":"amd64","os":"linux"}},{"digest":"%s","platform":{"architecture":"amd64","os":"linux"}}]}' \
  "$(digest_of "$IMAGE")" "$(digest_of "$OLD_IMAGE")")" run "$IMAGE"
check "linux/amd64가 둘이면 1" 1 "$RC"
check "그때 gcloud를 부르지 않는다(amd64 둘)" "" "$(gcloud_calls)"
contains "그때 하나로 고르지 못했다고 알린다" "하나로 고르지 못했다" "$ERR"
for bad in "sha256:abc" "sha256:$(printf '%064d' 0 | tr 0 A)" "$(digest_of "$IMAGE") x"; do
  MANIFEST_BODY="$(printf '{"schemaVersion":2,"mediaType":"application/vnd.oci.image.index.v1+json","manifests":[{"digest":"%s","platform":{"architecture":"amd64","os":"linux"}}]}' "$bad")" run "$IMAGE"
  check "digest가 sha256:<64자리 16진수> 꼴이 아니면 1(${bad})" 1 "$RC"
  check "그때 gcloud를 부르지 않는다(${bad})" "" "$(gcloud_calls)"
done

echo "jq가 없다"
# jq는 Docker Hub의 응답을 읽는 데 쓴다. 없을 때 그 오류를 지우면 "토큰 응답에서 토큰을 읽지 못했다"로
# 잘못 알린다(3차 리뷰 COR-1). 가짜 명령과 셸의 기본 도구만 있고 jq는 없는 PATH로 돌린다.
NOJQ_BIN="$TMP/nojq-bin"
mkdir -p "$NOJQ_BIN"
for tool in bash cat awk sed grep tr cut wc head tail sort; do
  ln -s "$(command -v "$tool")" "$NOJQ_BIN/$tool"
done
check "그 PATH에는 jq가 없다" "" "$(PATH="$STUB_BIN:$NOJQ_BIN" command -v jq)"
BASE_PATH="$NOJQ_BIN" run "$IMAGE"
check "jq가 없으면 1" 1 "$RC"
contains "그때 jq가 없다고 알린다" "jq" "$ERR"
lacks "그때 토큰을 읽지 못했다고 잘못 알리지 않는다" "토큰 응답" "$ERR"
check "그때 gcloud를 부르지 않는다" "" "$(gcloud_calls)"
# 머리 주석의 순서 1: jq는 무엇을 부르기 전에 본다. main의 최신 조회(git)나 Docker Hub의 토큰
# 요청(curl) 뒤로 옮기면 jq 없이 바깥에 요청을 보낸다(4차 리뷰 TST-3).
check "그때 git을 부르지 않는다" "" "$(git_calls)"
check "그때 curl을 부르지 않는다" "" "$(curl_calls)"

echo "TC-2.3.2 Job의 이미지를 바꾸지 못한다"
JOB_UPDATE_FAIL=1 run "$IMAGE"
check "종료 코드 1" 1 "$RC"
check "Job의 갱신까지만 부른다" "run jobs update diegesis-be-migrate " \
  "$(cut -d' ' -f1-4 "$GCLOUD_LOG" 2>/dev/null | tr '\n' ' ')"
lacks "옛 이미지로 Job을 실행하지 않는다" "run jobs execute" "$(gcloud_calls)"
lacks "서비스의 이미지를 바꾸지 않는다" "run services update" "$(gcloud_calls)"
lacks "헬스체크를 부르지 않는다" "/api/health" "$(curl_calls)"
contains "Job을 바꾸지 못했다고 알린다" "diegesis-be-migrate" "$ERR"

echo "TC-2.3.2 Job의 실행이 실패한다"
EXECUTE_FAIL=1 run "$IMAGE"
check "종료 코드 1" 1 "$RC"
contains "Job을 실행했다" "run jobs execute diegesis-be-migrate" "$(gcloud_calls)"
lacks "서비스의 이미지를 바꾸지 않는다" "run services update" "$(gcloud_calls)"
lacks "서비스를 조회하지 않는다" "run services describe" "$(gcloud_calls)"
lacks "헬스체크를 부르지 않는다" "/api/health" "$(curl_calls)"
check "다시 최신인지 확인하지 않는다" 1 "$(count "$GIT_LOG")"
contains "마이그레이션이 실패했다고 알린다" "마이그레이션" "$ERR"

echo "TC-2.3.2 마이그레이션이 반영할 이미지가 아닌 이미지로 돌았다(다른 반영과 겹침)"
EXECUTION_IMAGE="$(recorded "$OLD_IMAGE")" run "$IMAGE"
check "실행의 이미지가 반영할 이미지와 다르면 1" 1 "$RC"
lacks "그때 서비스의 이미지를 바꾸지 않는다" "run services update" "$(gcloud_calls)"
lacks "그때 헬스체크를 부르지 않는다" "/api/health" "$(curl_calls)"
contains "그때 실행이 돈 이미지를 알린다" "$(recorded "$OLD_IMAGE")" "$ERR"
EXECUTION_IMAGE="" run "$IMAGE"
check "실행의 이미지를 읽지 못하면 1" 1 "$RC"
lacks "그때 서비스의 이미지를 바꾸지 않는다" "run services update" "$(gcloud_calls)"
EXECUTION_IMAGE="$OLD_IMAGE" MAIN_AFTER_EXECUTE="$OTHER" run "$IMAGE"
check "그 사이에 더 새 커밋이 합쳐졌으면 건너뛰고 0" 0 "$RC"
lacks "그때 서비스의 이미지를 바꾸지 않는다" "run services update" "$(gcloud_calls)"
contains "그때 건너뛴 이유를 출력한다" "더 새 커밋" "$OUT$ERR"

echo "TC-2.3.3 main에 더 새 커밋이 있다"
MAIN_HEAD="$OTHER" run "$IMAGE"
check "시작할 때 이미 낡았으면 종료 코드 0" 0 "$RC"
check "그때 gcloud를 한 번도 부르지 않는다" "" "$(gcloud_calls)"
check "그때 헬스체크도 부르지 않는다" "" "$(curl_calls)"
contains "건너뛴 이유를 출력한다" "더 새 커밋" "$OUT$ERR"
contains "그 커밋을 알린다" "$OTHER" "$OUT$ERR"

MAIN_AFTER_EXECUTE="$OTHER" run "$IMAGE"
check "마이그레이션 뒤에 낡았으면 종료 코드 0" 0 "$RC"
check "그때 Job의 갱신과 실행까지만 부른다" "run jobs update diegesis-be-migrate run jobs execute diegesis-be-migrate " \
  "$(cut -d' ' -f1-4 "$GCLOUD_LOG" 2>/dev/null | tr '\n' ' ')"
lacks "그때 서비스의 이미지를 바꾸지 않는다" "run services update" "$(gcloud_calls)"
lacks "그때 헬스체크를 부르지 않는다" "/api/health" "$(curl_calls)"
check "그때 main의 최신을 두 번 확인했다" 2 "$(count "$GIT_LOG")"
contains "그때도 건너뛴 이유를 출력한다" "더 새 커밋" "$OUT$ERR"

echo "main의 최신을 모른다"
MAIN_HEAD="FAIL" run "$IMAGE"
check "조회가 실패하면 1" 1 "$RC"
check "그때 gcloud를 부르지 않는다" "" "$(gcloud_calls)"
contains "그때 이유를 알린다" "git ls-remote" "$ERR"
MAIN_HEAD="" run "$IMAGE"
check "조회 결과가 비면 1" 1 "$RC"
check "그때 gcloud를 부르지 않는다" "" "$(gcloud_calls)"
MAIN_AFTER_EXECUTE="FAIL" run "$IMAGE"
check "마이그레이션 뒤의 조회가 실패해도 1" 1 "$RC"
lacks "그때 서비스의 이미지를 바꾸지 않는다" "run services update" "$(gcloud_calls)"

echo "TC-2.3.4 반영한 뒤의 확인이 어긋난다"
CURL_FAIL=1 run "$IMAGE"
check "헬스체크가 실패하면 1" 1 "$RC"
contains "그때 이유를 알린다" "/api/health" "$ERR"
CURL_BODY='{"status":"starting"}' run "$IMAGE"
check "헬스체크의 본문이 다르면 1" 1 "$RC"
CURL_BODY='' run "$IMAGE"
check "헬스체크의 본문이 비면 1" 1 "$RC"
CURL_BODY="$HEALTH_OK trailing" run "$IMAGE"
check "본문이 정상 본문으로 시작하기만 해도 1" 1 "$RC"
DESCRIBED_IMAGE="$OLD_IMAGE" run "$IMAGE"
check "서비스가 다른 이미지를 쓰면 1" 1 "$RC"
contains "그때 서비스가 쓰는 이미지를 알린다" "$OLD_IMAGE" "$ERR"
FAKE_URL="" run "$IMAGE"
check "서비스의 주소를 읽지 못하면 1" 1 "$RC"
lacks "그때 헬스체크를 부르지 않는다" "/api/health" "$(curl_calls)"
TRAFFIC_REVISION="diegesis-be-00001-old" run "$IMAGE"
check "트래픽이 이전 리비전에 고정되어 새 리비전이 트래픽을 받지 않으면 1" 1 "$RC"
lacks "그때 헬스체크를 부르지 않는다" "/api/health" "$(curl_calls)"
contains "그때 트래픽을 받는 리비전을 알린다" "diegesis-be-00001-old" "$ERR"
contains "그때 트래픽을 최신 리비전으로 돌리는 명령을 알린다" "update-traffic diegesis-be --to-latest" "$ERR"
lacks "그때 트래픽을 스스로 옮기지 않는다" "update-traffic" "$(gcloud_calls)"
TRAFFIC_PERCENT=50 run "$IMAGE"
check "새 리비전이 트래픽의 일부만 받으면 1" 1 "$RC"
TRAFFIC_PERCENT="" run "$IMAGE"
check "트래픽을 읽지 못하면 1" 1 "$RC"
TRAFFIC_REVISION="" run "$IMAGE"
check "트래픽을 받는 리비전을 읽지 못하면 1" 1 "$RC"
lacks "그때 헬스체크를 부르지 않는다" "/api/health" "$(curl_calls)"

echo "TC-2.3.5 입력이 틀리면 아무것도 부르지 않는다"
rejected() { # rejected <설명> <표준 오류에 있어야 할 문구> — 직전의 run이 입력을 거절했는지
  check "$1: 종료 코드 2" 2 "$RC"
  check "$1: gcloud를 부르지 않는다" "" "$(gcloud_calls)"
  check "$1: git을 부르지 않는다" "" "$(git_calls)"
  check "$1: curl을 부르지 않는다" "" "$(curl_calls)"
  contains "$1: 이유를 표준 오류에 쓴다" "$2" "$ERR"
}
run "$AR/x/diegesis-be:latest"
rejected "latest 태그" "sha-$SHA"
run "$AR/x/diegesis-be:sha-$OTHER"
rejected "다른 커밋의 sha- 태그" "sha-$SHA"
run "$AR/x/diegesis-be:sha-${SHA:0:7}"
rejected "짧은 sha- 태그" "sha-$SHA"
run "docker.io/x/diegesis-be:sha-$SHA"
rejected "Docker Hub를 직접 가리키는 이미지" "$AR/"
run "ghcr.io/x/diegesis-be:sha-$SHA"
rejected "다른 레지스트리" "$AR/"
run "asia-southeast1-docker.pkg.dev/diegesis-front/other/x/diegesis-be:sha-$SHA"
rejected "다른 Artifact Registry 저장소" "$AR/"
run "asia-southeast1-dockerxpkgxdev/diegesis-front/dockerhub/x/diegesis-be:sha-$SHA"
rejected "호스트의 점 자리에 다른 글자가 든 이미지" "$AR/"
run "x/diegesis-be:sha-$SHA"
rejected "레지스트리를 적지 않은 이미지" "$AR/"
run "$AR/diegesis-be:sha-$SHA"
rejected "이름 없이 저장소만 있는 이미지" "$AR/"
run "$AR/x/y/diegesis-be:sha-$SHA"
rejected "경로가 깊은 이미지" "$AR/"
run
rejected "인자 없음" "사용법"
run "$IMAGE" "$IMAGE"
rejected "인자 두 개" "사용법"
(
  unset G_SHA
  run "$IMAGE"
  rejected "GITHUB_SHA 없음" "GITHUB_SHA"
  printf '%s %s\n' "$PASS" "$FAIL" >"$TMP/sub"
)
read -r PASS FAIL <"$TMP/sub"
G_SHA="${SHA:0:7}" run "$AR/x/diegesis-be:sha-${SHA:0:7}"
rejected "짧은 GITHUB_SHA" "GITHUB_SHA"
G_SHA="$(printf '%s' "$SHA" | tr 'a-f' 'A-F')" run "$AR/x/diegesis-be:sha-$(printf '%s' "$SHA" | tr 'a-f' 'A-F')"
rejected "대문자 GITHUB_SHA" "GITHUB_SHA"
(
  unset G_REPO
  run "$IMAGE"
  rejected "GITHUB_REPOSITORY 없음" "GITHUB_REPOSITORY"
  printf '%s %s\n' "$PASS" "$FAIL" >"$TMP/sub"
)
read -r PASS FAIL <"$TMP/sub"
G_REPO="BE" run "$IMAGE"
rejected "소유자가 없는 GITHUB_REPOSITORY" "GITHUB_REPOSITORY"
G_REPO="diegesis-labs/BE/extra" run "$IMAGE"
rejected "경로가 더 붙은 GITHUB_REPOSITORY" "GITHUB_REPOSITORY"
G_REPO="diegesis-labs/.." run "$IMAGE"
rejected "저장소가 ..인 GITHUB_REPOSITORY" "GITHUB_REPOSITORY"

printf '\n통과 %d · 실패 %d\n' "$PASS" "$FAIL"
[ "$FAIL" -eq 0 ]
