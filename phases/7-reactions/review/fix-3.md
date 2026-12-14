# 7-reactions 리뷰 처분 — 3차

> `review-3.md`의 결함 1건(critical 0 · major 0 · minor 1)에 대한 처분. 2026-12-14.
> 고친 것 1건, 기각 0건, 사람 판단 필요 0건.

## 고쳤다

| ID | 심각도 | 처분 | 커밋 |
|---|---|---|---|
| BEH-1 | minor | E7-reactions.md:194(S7.3 못 박을 것)와 `app/playback/router.py:16-20`의 독스트링에 "본문도 함께 틀리면 `detail`에는 본문의 항목만 담기고 `id`의 항목은 담기지 않는다(API.md 4.8절)"를 더했다. 코드의 동작은 그대로다 | `4ed9abe` |

### BEH-1 상세

리포트가 인용한 세 자리를 직접 열어 진술과 같음을 확인했다. `docs/API.md:947`은 예외를 적고, E7:194와 `router.py:16-17`은 예외 없이 "`field`는 `id`"라고 적었다.

- **E7:194.** 리포트의 첫 제안대로 예외 문장을 더하고 API.md 4.8절을 가리켰다. E7은 최신 결정만 담는 문서이므로 "2차 처분에서 정했다" 같은 경위는 적지 않았다.
- **`router.py` 독스트링.** 같은 예외에 그 원인을 한 문장 덧붙였다. `json_body`가 의존성 안에서 본문의 오류를 바로 올리고, FastAPI는 의존성을 경로 매개변수보다 먼저 푼다는 것이다. 원인은 `fix-2.md` BEH-1 상세의 진단과 같다. 이 worktree의 `.venv/.../fastapi/dependencies/utils.py`에서 하위 의존성을 푸는 `solve_dependencies`(726행)가 경로 매개변수의 검증 `request_params_to_args`(776행)보다 앞에 있음을 다시 확인했다.
- 독스트링은 로직이 아니므로 RED 커밋이 없다(DEVELOPMENT.md 4.1절, 리포트의 수정 우선순위). 동작은 TC-7.3.6의 `test_wrong_id_and_wrong_body_together_are_a_validation_error_of_the_body`가 이미 단언한다.
- 닫힌 `step6.md`의 81행과 106행은 그 step의 지시 기록이므로 고치지 않았다(리포트와 같다).

## 기각했다

없음

## 사람 판단 필요

없음

## 커밋

`4ed9abe` 문서와 독스트링(BEH-1)

RED 커밋은 없다. 이번에 고친 결함은 문서와 독스트링뿐이다.

## 검증

| 명령 | 결과 |
|---|---|
| `ruff check` | exit 0 |
| `ruff format --check` | exit 0 |
| `pyright` | exit 0 |
| `pytest` | 5328개 통과 (처분 전 5328개), 203.85s. testcontainers의 PostgreSQL로 통합 테스트까지 돌았다. 경고 1건은 `.venv`의 `fastapi/testclient.py`가 내는 `StarletteDeprecationWarning`이다 |

`scripts/check.sh --all`로 돌렸고, 전체 소요 시간은 약 216초다.

- 돌연변이 반증: 없음
- 실행으로 확인한 것: 없음. 고친 것이 문장뿐이라 동작은 위의 `pytest`와 TC-7.3.6으로 확인했다.

## 새로 발견한 것

- `docs/ADR.md:3543`(ADR-077의 "요청의 검증")도 "경로의 `id`가 UUID의 형식이 아니면 `400 VALIDATION_ERROR`입니다(`field`는 `id`)"라고 예외 없이 적는다. 고치지 않았다. ADR은 결정을 기록하는 문서라 무인 처분이 고치지 않는다. 또 이 문장은 `id`만 틀린 경우에는 맞다. 리뷰도 "2차 BEH-1의 근거가 놓인 곳"을 따로 보고 결함으로 올리지 않았다. 예외를 ADR-077에도 적을지는 사람이 정한다.
- 처분하는 동안 작업 트리의 `phases/7-reactions/MANUAL.md`에 커밋하지 않은 변경이 있었다. 사람이 진행 중인 TC-7.4.10 점검 기록(리뷰가 적은 것과 같다)이라 이 처분은 그 파일을 고치거나 커밋하지 않았다.

<!-- disposition: fixed=1 rejected=0 needs-human=0 -->
