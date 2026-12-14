# 7-reactions 리뷰 처분 — 1차

> `review-1.md`의 결함 10건(critical 0 · major 2 · minor 8)에 대한 처분. 2026-12-14.
> 고친 것 10건, 기각 0건, 사람 판단 필요 0건.
> 무인 처분은 7건을 고치고 COR-1·BEH-1·ARC-4를 사람 판단으로 넘겼다. 사람이 정한 뒤(2026-12-14) 대화형 세션에서 세 건을 고쳐 "고쳤다"로 옮겼다.

## 고쳤다

| ID | 심각도 | 처분 | 커밋 |
|---|---|---|---|
| TST-1 | major | 마이그레이션을 적용한 DB에서 `pg_get_constraintdef`로 `type`과 두 `streaming_service`의 CHECK를 읽고, 그 값 집합을 `get_args(ReactionType)`, 등록표의 서비스와 견준다. 위치는 `tests/playback/test_models.py`의 `test_value_lists_of_the_checks_match_the_reaction_type_and_the_registry`와, 그 정의를 읽는 함수의 테스트 `test_allowed_values_reads_both_forms_and_rejects_other_shapes`이다. testcase.md의 TC-7.1.2와 TC-7.1.3에도 적었다 | `7ca71ab` · `2f487bf` |
| TST-2 | major | TC-7.2.4에 (6)을 더했다. `reader`의 (`spotify`, `ID1`)이 남은 채로 대상(`rd2`)을 넣고 지운 뒤, (5) 뒤와 같아 ID1이 남는지 테이블을 통째로 견준다(`tests/playback/test_repository.py`). testcase.md의 TC-7.2.4에도 적었다 | `7ca71ab` · `2f487bf` |
| TST-3 | minor | 쌍이 둘인 대상의 넣기와 지우기를 TC-7.2.10으로 더했다(`tests/playback/test_repository.py`, 행 둘, 호출마다 문장 하나, 미리 둔 행 보존). 쌍이 둘인 지정 곡 후보의 표시는 TC-7.4.1에 매개변수 넷으로 더했다(`tests/recommendation/test_service_reactions.py`, `add_fake_service`) | `7ca71ab` · `2f487bf` |
| ARC-1 | minor | ADR 한눈에 보기의 ADR-070 행을 `확정 (후보의 상태를 읽는 포트와 app/playback/의 저장소를 넣는 것은 ADR-078)`로 고쳤다. ARCHITECTURE 8절의 위치 알림 문단에 ADR-078 링크를 더했다 | `2f487bf` |
| ARC-3 | minor | ADR-078의 "세 저장소의 세션은 요청의 세션 하나이므로"를 "두 경로가 쓰는 저장소는 모두 요청의 데이터베이스 세션 하나를 쓰므로"로 고쳤다. 결정의 내용은 바꾸지 않았다 | `2f487bf` |
| BEH-2 | minor | E6-position.md의 문장 수, epic-6/testcase.md의 TC-6.4.29(`track` 필드)와 TC-6.4.33(`play` 상한)에 E7이 더한 것을 ADR-077과 ADR-078의 링크로 밝혔다 | `2f487bf` |
| BEH-3 | minor | E7-reactions.md 35행의 변경 경위를 "`position_ms`의 범위는 ADR-078에 있습니다"로 바꿨다 | `2f487bf` |
| COR-1 | minor | 사람이 정함(A). 대상을 찾은 뒤 지워진 선곡 기록의 `500`을 알려진 한계로 둔다. ADR-078의 결정, 근거, 재검토 조건과 E7 S7.2의 "못 박을 것"에 적었다. 코드는 그대로다 | `063582f` |
| BEH-1 | minor | 사람이 정함(A). step 7이 `tests/spotify/test_router.py`(TC-6.8.16)에 더한 override와 import를 승인하고, E7-reactions.md의 "고쳐도 되는 앞 Epic의 테스트" 목록에 그 파일을 더했다 | `063582f` |
| ARC-4 | minor | 사람이 정함(A). `tests/playback/test_structure.py`를 지웠다. 다른 테스트에 이미 있던 단언은 옮기지 않고, 그 파일에만 있던 단언을 대상 파일의 테스트로 옮겼다(아래 상세) | `046bcc3` |

### TST-1 상세

실측한 정의는 두 꼴이다. 값이 여럿인 IN은 `CHECK ((type = ANY (ARRAY['started'::text, …])))`이고, 값이 하나인 IN은 `CHECK ((streaming_service = 'spotify'::text))`다. 판정 함수 `allowed_values`는 두 꼴만 `fullmatch`로 받고 열 이름까지 돌려준다. 그래서 CHECK를 OR로 고쳐 쓰거나 다른 열을 보게 바꿔도 빨개진다. Epic 5 4차 TST-1과 달리 모델의 `CheckConstraint` 글자가 아니라, 마이그레이션이 만든 DB의 정의를 읽는다.

### TST-3 상세

`likes`와 `dislikes`의 CHECK가 등록표 밖의 서비스를 거부하므로, 저장소 테스트에서는 쌍 둘을 (`spotify`, `ID1`)과 (`spotify`, `ID2`)로 만들었다. 저장소는 서비스를 보지 않으므로 "쌍마다 한 행"의 뜻은 같다. service 테스트는 실제로 서비스가 둘일 때의 모양대로 (`spotify`, `ID1`)과 (`fake`, `f123`)을 쓴다. 매개변수는 첫 쌍에만, 둘째 쌍에만, 좋아요는 첫 쌍에 싫어요는 둘째 쌍에, 후보의 쌍이 아닌 `ID2`에만 상태를 두는 넷이다.

## 기각했다

없음

## 사람 판단 필요

없음. 처음 처분에서 넘긴 COR-1, BEH-1, ARC-4는 사람이 정한 뒤 고쳐 "고쳤다"로 옮겼다. 아래의 세 상세는 처음 처분 때 사람에게 낸 선택지이며, 각 상세의 첫 줄에 고른 것을 적었다.

### COR-1 상세

- **사람이 정한 것(2026-12-14)**: A. 경위는 ADR-078의 근거에, 지금의 동작은 E7 S7.2에 적었다(`063582f`).
- **A — 알려진 한계로 둔다.** 이 경로는 사람이 SQL로 선곡 기록을 지울 때에만 생긴다(README의 예시 지우기, ADR-077). 응답은 500이며, 반응의 행과 상태는 함께 되돌려져 남지 않는다(리뷰 실측). 코드는 바꾸지 않는다. 한계를 적을 곳으로는 ADR-078의 결과 절이나 E7 문서의 범위 밖이 있다.
- **B — 잠근다.** `find_reaction_target`이 `FOR KEY SHARE`로 선곡 기록을 잠그면, 요청이 끝날 때까지 그 행을 지우지 못한다. E7 S7.2의 "행을 잠그지 않습니다"를 바꾸고 ADR-078에 기록해야 한다. 그리고 TC-7.2.1의 테스트에서 잠그지 않는다고 단언한 자리(`tests/recommendation/test_repository_reaction_target.py:108`의 `locks_rows`)도 고쳐야 한다.
- **C — 404로 바꾼다.** 저장소가 `fk_playback_events_recommendation_id_recommendations` 위반을 "없음"으로 바꾸고, `service`가 그것을 `NOT_FOUND`로 낸다. 실패한 트랜잭션을 `get_db_session`이 커밋하지 않고 되돌리는지 확인해야 한다. 또 S7.3의 "`service`는 저장소의 예외를 잡지 않습니다"와 부딪치지 않도록 예외의 경계를 정해야 한다.

### BEH-1 상세

**사람이 정한 것(2026-12-14)**: A. 아래 문장을 거의 그대로 E7-reactions.md의 목록에 더했다(`063582f`).

리뷰가 실측한 바로는, override를 지우면 TC-6.8.16의 매개변수 네 개가 실패한다. `refuse_network`가 새 의존성 `get_playback_repository`의 DB 접속을 막기 때문이다. 그래서 B를 고르면 T7.4.2의 주입 방식부터 다시 정해야 한다. A를 고르면 E7 문서의 목록에 다음 한 항목을 더한다: "`tests/spotify/test_router.py`의 TC-6.8.16. 새 의존성(`get_playback_repository`)을 덮어쓰는 override와 그 import만큼만 고칩니다." 이 승인은 사람의 몫이므로 무인 처분에서 목록을 고치지 않았다.

### ARC-4 상세

**사람이 정한 것(2026-12-14)**: A. 옮긴 곳은 다음과 같다(`046bcc3`).

- `app/playback/models.py`의 import, `app/playback/` 전체의 `spotify` 글자, `app/` 전체의 `playback_events`를 고치는 코드와 그 판정 함수 → `tests/playback/test_models.py`
- `app/playback/schemas.py`의 import → `tests/playback/test_schemas.py`(새 파일)
- `app/recommendation/models.py`가 `app.playback`을 import하지 않음 → `tests/recommendation/test_models.py`
- `app/music/` 전체가 `app.playback`을 import하지 않음 → `tests/music/test_models.py`(폴더 전체를 훑으므로 그 폴더의 `models.py`의 테스트에 붙였다)

옮긴 단언은 위반을 하나씩 잠깐 넣어 그 테스트만 빨개지는 것을 확인했다. `models.py`와 `schemas.py`에 `app.spotify`·`app.adapters`의 import, `schemas.py`에 `Spotify` 글자, `app/recommendation/models.py`와 `app/music/models.py`에 `app.playback`의 import, `app/music/`에 `app.playback`을 import하는 새 파일, `app/books/repository.py`에 `DELETE FROM playback_events`를 넣어 봤다. 확인한 뒤 되돌렸다.

아래는 처음 처분 때의 기록이다.

아래 단언은 이미 대상 파일별 테스트에도 있다. A를 고르면 `test_structure.py`에서 빼도 된다.

| `test_structure.py`의 단언 | 같은 것을 보는 대상별 테스트 |
|---|---|
| `app/playback/service.py`는 `app.core`만 import | `tests/playback/test_service.py:388` |
| `app/playback/repository.py`는 다른 폴더를 import하지 않음 | `tests/playback/test_repository.py:844` |
| `app/recommendation/`의 `repository.py`, `service.py`, `scene_choice.py`는 `app.playback`을 import하지 않음 | `tests/recommendation/test_repository_reaction_target.py:182`, `tests/recommendation/test_service_play.py:805`, `:813` |
| `app/playback/`의 `router.py`, `repository.py`, `service.py`에 `spotify`가 없음 | `tests/playback/test_router.py:623`, `tests/playback/test_repository.py:858`, `tests/playback/test_service.py:221` |

아래 단언은 `test_structure.py`에만 있다.

- `app/playback/models.py`와 `schemas.py`의 import
- `app/recommendation/models.py`와 `app/music/`의 모든 파일이 `app.playback`을 import하지 않음
- `app/playback/`에서 `spotify` 글자가 있는 파일은 `models.py`뿐임. 폴더 전체를 훑으므로, 나중에 더해지는 파일도 잡는다
- `app/` 전체에 `playback_events`를 고치거나 지우는 코드가 없음. 판정 함수의 테스트도 함께 있다

A를 고르면, 폴더 전체를 훑는 마지막 두 단언은 한 대상 파일에 붙여야 한다. 예를 들어 `playback_events`를 선언하고 `spotify`를 적어도 되는 유일한 파일인 `app/playback/models.py`의 테스트(`tests/playback/test_models.py`)가 있다. Epic 6의 TC-6.1.13이 등록표의 테스트(`tests/core/test_streaming.py`)에 붙은 것과 같은 방식이다. 이 위치는 닫힌 step6.md 123행이 지시했으므로 step 파일은 고치지 않는다. B는 개발 절차의 규칙을 바꾸는 것이므로 DECISIONS.md에 기록해야 한다.

## 커밋

`7ca71ab` 테스트(TST-1 · TST-2 · TST-3) · `2f487bf` 문서(TST-1 · TST-2 · TST-3의 testcase.md, ARC-1 · ARC-3 · BEH-2 · BEH-3) · 사람이 정한 뒤 `046bcc3` 테스트(ARC-4) · `063582f` 문서(COR-1 · BEH-1)

RED 커밋은 없다. 고친 결함에 구현의 결함이 없었기 때문이다. TST-1~3은 모두 가짜 초록이었고, 구현은 리포트가 말한 대로 맞았다. 그래서 새 단언은 처음부터 초록이며, 대신 아래의 돌연변이 반증으로 빨개지는 것을 확인했다.

## 검증

| 명령 | 결과 |
|---|---|
| `ruff check` | exit 0 |
| `ruff format --check` | exit 0 |
| `pyright` | exit 0 — 오류 0 |
| `pytest` | 5326개 통과 (처분 전 5319개). 건너뜀 0, xfail 0, 183.69s. testcontainers의 PostgreSQL로 통합 테스트까지 돌았다 |
| 사람이 정한 세 건을 고친 뒤 `scripts/check.sh --all` | 네 검사 모두 exit 0. `pytest`는 5327개 통과(ARC-4가 지운 파일의 6개를 옮긴 7개로 바꿨다), 208.51s |

- 돌연변이 반증: 가짜 구현을 잠깐 넣어 새 단언이 빨개지는 것을 확인했고, 확인한 뒤 `git checkout`으로 되돌렸다. 커밋에는 들어가지 않았다.
  - TST-1: 마이그레이션 `28b0e1c5802c`의 `type` CHECK에 `'skipped'`를, 두 `streaming_service` CHECK에 `'youtube'`를 더하면 `test_value_lists_…`가 실패했다. `dislikes`의 CHECK에만 `'youtube'`를 더해도 실패했다(`AssertionError: dislikes`).
  - TST-2: `remove_dislike`의 조건을 `segment_id == … OR streaming_service.in_([r.service for r in target.refs])`(곡 ID를 보지 않음)로 바꾸면 TC-7.2.4가 `after_6`에서 실패했다.
  - TST-3(저장소): `_add_states`가 첫 쌍만 넣게(`refs[:1]`) 하면 `likes_after_insert`에서 실패했다. `_target_condition`이 첫 쌍만 보게 하면 `likes_after_delete`에서 실패했다.
  - TST-3(service): `isdisjoint`를 `issuperset`으로 바꾸면 매개변수 셋(첫 쌍, 둘째 쌍, 나눈 상태)이 실패했다. 첫 쌍만 보게 바꾸면 매개변수 둘(둘째 쌍, 나눈 상태)이 실패했다.
- 실행으로 확인한 것: 없음

## 새로 발견한 것

- `pytest`의 요약에 경고 1건이 있다. `.venv`의 `fastapi/testclient.py`를 import할 때 나는 `StarletteDeprecationWarning`("`httpx` 대신 `httpx2`")이다. 이번 처분이 건드린 파일과는 관계가 없다. 고치지 않았다.
- TST-1의 새 테스트는 DB의 CHECK를 코드의 목록과 견준다. 하지만 모델(`app/playback/models.py`)의 `CheckConstraint` 글자를 마이그레이션과 견주는 테스트는 없다. 실행할 때의 DB는 마이그레이션이 만들므로 동작에는 영향이 없다. 다만 다음 마이그레이션을 autogenerate할 때 모델의 글자를 믿으면 어긋날 수 있다. 고치지 않았다.

<!-- disposition: fixed=10 rejected=0 needs-human=0 -->
