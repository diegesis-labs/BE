# 7-reactions 리뷰 처분 — 2차

> `review-2.md`의 결함 2건(critical 0 · major 0 · minor 2)에 대한 처분. 2026-12-14.
> 고친 것 2건, 기각 0건, 사람 판단 필요 0건.
> 무인 처분은 ARC-1을 고치고 BEH-1을 사람 판단으로 넘겼다. 사람이 정한 뒤(2026-12-14) 대화형 세션에서 BEH-1을 고쳐 "고쳤다"로 옮겼다.

## 고쳤다

| ID | 심각도 | 처분 | 커밋 |
|---|---|---|---|
| ARC-1 | minor | E6-position.md:144의 `play` 상한을 "일곱 개 이하"로, epic-6/testcase.md의 TC-6.4.29를 `disliked`까지 열두 필드와 "`liked`, `disliked`를 뺀 필드가 `null`"로, TC-6.4.33을 "일곱 문장 이하"로 그 자리에서 고쳐 썼다. "E7이 더해 ~가 됩니다"라는 경위는 지우고 이유는 ADR-077, ADR-078 링크로만 남겼다 | `7c95035` |
| BEH-1 | minor | 사람이 정함(A). API.md 4.8절의 `400`에 "경로의 `id`와 본문이 함께 틀리면 `detail`에는 본문의 항목만 담기고 `id`의 항목은 담기지 않습니다"를 더했다. 코드는 그대로다. TC-7.3.6의 겹친 경우에 `detail`의 `field`를 단언했다(`tests/playback/test_router.py`의 `test_wrong_id_and_wrong_body_together_are_a_validation_error_of_the_body`, 깨진 JSON과 `position_ms` `-1`) | `917b259` · `8affc88` |

### ARC-1 상세

고친 값은 테스트가 이미 단언하던 값과 같다. 문장 수는 `tests/recommendation/test_router_integration.py:504`의 `<= 7`, 필드는 `tests/recommendation/test_router.py:108-121`의 `TRACK_FIELDS`(`disliked` 포함 열두 개)이다. 지정 곡 후보의 `disliked`가 `null`이 아니라 `false`인 것은 같은 파일 199~215행의 `DESIGNATED_JSON`이 단언한다.

리포트가 짚지 않은 E6-position.md:100, :279와 epic-6/testcase.md:217은 고치지 않았다. 세 문장은 "이 Epic에서는 `liked`가 `false`이고 실제 값은 E7이 채운다"는 Epic의 범위를 나누는 문장이며, 리포트도 279행을 그런 문장으로 보고 결함으로 올리지 않았다.

## 기각했다

없음

## 사람 판단 필요

없음. 처음 처분에서 넘긴 BEH-1은 사람이 정한 뒤 고쳐 "고쳤다"로 옮겼다. 아래 상세는 처음 처분 때 사람에게 낸 선택지다.

### BEH-1 상세

**사람이 정한 것(2026-12-14)**: A. 한쪽만 틀린 요청은 틀린 쪽이 `detail`에 정확히 담기고(TC-7.3.5, TC-7.3.6이 이미 단언한다), 겹친 경우는 프론트엔드가 서버에서 받은 선곡 ID를 잘못 다룰 때만 생기므로, 공통 층을 바꾸지 않고 계약에 지금의 동작을 적었다(`8affc88`). 새 단언은 지금의 동작을 고정하는 것이라 처음부터 초록이다(`917b259`). 아래는 처음 처분 때의 기록이다.

**재현.** 리포트의 실측을 사본이 아닌 이 worktree에서 다시 했다. `tests/playback/test_router.py`의 `fake_client`로 `POST /api/recommendations/abc/events`를 보낸 결과다. 확인용 테스트 파일은 돌린 뒤 지웠고 커밋하지 않았다.

| 본문 | 상태 | `detail`의 `field` |
|---|---|---|
| 맞는 본문 | 400 | `["id"]` |
| `{"type": "liked", "position_ms": -1}` | 400 | `["position_ms"]` |
| `{"type": 1}` | 400 | `["type", "position_ms"]` |
| `{not json` | 400 | `[""]` |

**원인.** `app/core/json_body.py:72`, `:81`의 `read_json_body`가 의존성 안에서 `RequestValidationError`를 바로 올린다. FastAPI(`.venv/.../fastapi/dependencies/utils.py`)의 `solve_dependencies`는 하위 의존성을 먼저 부르고(762행) 경로 매개변수를 그 뒤에 검증하므로(776행), 의존성이 올린 예외가 `id`의 오류가 모이기 전에 나간다. 리포트의 진술과 같다.

**무인 처분에서 고치지 않은 이유.** 리포트 진술은 맞지만, 어느 쪽이 맞는 동작인지 문서가 정하지 않는다. API §4.8의 "경로의 `id`가 UUID의 형식이 아닌 경우입니다. `detail`의 `field`는 `id`입니다"와 E7-reactions.md:193은 `id`만 틀린 경우의 문장으로도, 겹친 경우까지 덮는 문장으로도 읽힌다. API §2.3도 `detail`이 잘못된 필드를 모두 담는다고 정하지 않는다. TC-7.3.6은 겹친 경우에 상태 코드만 요구한다. 그래서 A는 결정을 맡은 문서(API.md)를 고치는 것이고, B는 ADR-076이 정한 공통 층의 동작을 바꾸는 것이다. 둘 다 이 스킬의 "무인 처분이 하지 않는 것"에 걸린다.

- **A — 계약에 지금의 동작을 적는다.** API §4.8의 `400` 항목에 "경로의 `id`와 본문이 함께 틀리면 `detail`에는 본문의 항목만 담깁니다." 한 문장을 더한다. 코드는 바꾸지 않는다. 원하면 TC-7.3.6에 겹친 경우의 `detail`이 본문의 항목이라는 단언을 더해 이 동작을 고정한다. 이미 있는 동작을 설명하는 한 문장이다. 프론트엔드가 UUID가 아닌 `id`를 보내는 것은 프로그램의 실수일 때뿐이다(리포트의 판단).
- **B — 공통 층이 경로의 오류도 담는다.** `json_body`가 바로 올리지 않고, 경로 매개변수의 오류와 함께 모아 올리게 바꾼다. FastAPI는 의존성이 경로 매개변수를 보기 전에 풀리므로, `json_body`가 경로 매개변수의 형식을 알거나(예: 형식을 인자로 받기) 오류를 미뤘다가 경로 함수 쪽에서 합쳐야 한다. `position`, `last-position` 경로도 같은 의존성을 쓰므로 영향을 함께 본다. ADR-076에 보충을 남기고 TC-7.3.6에 `detail`이 `id`와 본문의 항목을 함께 담는다는 단언을 더한다. ADR-076의 재검토 조건이 경계하는 "FastAPI의 내부 순서에 기대는 방식"에 가까워지는지도 따져야 한다.

### 1차에서 넘긴 사람 판단 3건

`fix-1.md`의 COR-1, BEH-1, ARC-4는 이 처분 때 아직 정해지지 않았다. 그 뒤 사람이 정했고(2026-12-14), 결과는 `fix-1.md`에 옮겼다. 2차 리뷰도 이 3건을 다시 세지 않았으므로 이번 처분의 합계에 넣지 않았다. 선택지는 `fix-1.md`의 "사람 판단 필요"에 그대로 있다.

## 커밋

`7c95035` 문서(ARC-1) · 사람이 정한 뒤 `917b259` 테스트(BEH-1) · `8affc88` 문서(BEH-1)

RED 커밋은 없다. 이번에 고친 결함은 문서뿐이다.

## 검증

| 명령 | 결과 |
|---|---|
| `ruff check` | exit 0 — All checks passed |
| `ruff format --check` | exit 0 — 289파일 서식 일치 |
| `pyright` | exit 0 — 오류 0, 경고 0 |
| `pytest` | 5326개 통과 (처분 전 5326개), 189.72s. testcontainers의 PostgreSQL로 통합 테스트까지 돌았다. 경고 1건은 `.venv`의 `fastapi/testclient.py`가 내는 `StarletteDeprecationWarning`이다 |
| 사람이 정한 BEH-1을 고친 뒤 `scripts/check.sh --all` | 네 검사 모두 exit 0. `pytest`는 5328개 통과(1차의 사람 판단 3건을 고친 뒤 5327개에 TC-7.3.6의 매개변수 하나가 늘었다), 186.92s |

- 돌연변이 반증: 없음
- 실행으로 확인한 것: BEH-1의 재현(위 표). 확인용 테스트 파일은 돌린 뒤 지웠다.

## 새로 발견한 것

- 없음

<!-- disposition: fixed=2 rejected=0 needs-human=0 -->
