# Epic 7 코드 리뷰 — 1차

대상 `feat-7-reactions` · `main...HEAD` (59파일, +11354/-93) · 커밋 `c77b4e7..c488ffb`
리뷰 일시 2026-12-14 · 차원별 모델 correctness=opus, security=opus, architecture=opus, test-coverage=opus, behavioral=opus
근거 문서: `docs/backlog/epic-7/` · `docs/DEVELOPMENT.md` · `docs/ARCHITECTURE.md` · `docs/ADR.md`(ADR-033, 070, 072, 075~078) · `docs/API.md` 4.7·4.8절 · `phases/7-reactions/step*.md`

모델은 배정 조건에 따라 모두 opus로 두었다. diff가 1,000줄을 넘고, `app/core/ports.py`의 포트 정의와 `app/main.py`의 조립을 바꿨으며, 새 SQL과 새 상태 변경 경로를 더했기 때문이다. 다섯 차원의 결과는 Agent 도구의 반환값으로 받았다.

## 종합 판정

| 차원 | critical | major | minor | 판정 |
|---|---|---|---|---|
| correctness | 0 | 0 | 1 | ✅ |
| security | 0 | 0 | 0 | ✅ |
| architecture | 0 | 0 | 3 | ✅ |
| test coverage | 0 | 2 | 1 | ⚠️ |
| behavioral | 0 | 0 | 3 | ✅ |
| **합계** | **0** | **2** | **8** | |

판정: critical 있으면 ❌ · major만 있으면 ⚠️ · minor 이하면 ✅ · 차원이 안 돌았으면 `미완`

**phase를 닫아도 되는가**: major 2건(TST-1, TST-2)을 닫은 뒤 가능하다. 두 건 모두 구현의 결함이 아니다. 테스트가 이 phase의 "못 박을 것"을 보장하지 못하는 자리이며(가짜 초록, 실측), 테스트 하나씩만 더하면 닫힌다.

## 실측

| 명령 | 결과 |
|---|---|
| `ruff check` | exit 0 — 위반 0 (All checks passed) |
| `ruff format --check` | exit 0 — 289파일 서식 일치 |
| `pyright` | exit 0 — 오류 0, 경고 0 |
| `pytest` | exit 0 — 5319개 통과, 건너뜀 0, xfail 0 (185.20s). testcontainers의 PostgreSQL로 통합 테스트까지 돌았다 |

`scripts/check.sh --all`의 전체 소요 시간은 3분 15초다.

## 결함

### correctness

| ID | 심각도 | 위치 | 위반 | 문제점 | 해결 제안 | 연관 |
|---|---|---|---|---|---|---|
| COR-1 | minor | `app/playback/service.py:67-70`, `app/recommendation/repository.py:150-162` | API §4.8(없는 기록은 404) | 대상을 찾은 뒤 반응 행을 넣기 전에 선곡 기록이 지워지면, FK 위반으로 404가 아니라 500이 된다. 트랜잭션은 통째로 되돌려지고, 발동은 사람이 SQL로 지울 때뿐이다 | 알려진 한계로 두는 것을 권한다. 잠금(`FOR KEY SHARE`)으로 막으려면 E7 S7.2의 "행을 잠그지 않는다"를 먼저 결정으로 바꿔야 한다 | — |

#### COR-1 상세

sub-agent가 `/tmp/claude-7r-review/correctness/test_race_delete.py`로 실측했다. `find_reaction_target` 직후에 다른 세션이 그 선곡 기록을 `DELETE`하고 커밋하게 했더니, `add_event`에서 `fk_playback_events_recommendation_id_recommendations` 위반(`IntegrityError`)이 났다. 응답은 500이고, 반응 행과 상태는 남지 않는다.

선곡 기록을 지우는 것은 README의 예시 지우기 SQL처럼 언제나 사람이 일부러 하는 일이다(ADR-077 근거). 그래서 발동 조건이 좁고, 이 phase가 만든 경로가 아니라고 보아 minor로 두었다. 해결 제안 (가)의 잠금은 E7 S7.2 "못 박을 것"의 "호출 하나에 SQL 한 문장이며 행을 잠그지 않습니다"와 부딪친다. 그래서 고치려면 결정을 먼저 바꿔야 한다.

### security

결함 없음.

### architecture

| ID | 심각도 | 위치 | 위반 | 문제점 | 해결 제안 | 연관 |
|---|---|---|---|---|---|---|
| ARC-1 | minor | `docs/ADR.md:87`, `docs/ARCHITECTURE.md:611` | D-42(ADR.md 머리말의 상태 표기) | ADR-078이 위치 알림의 포트(`ReactionStateReader`)와 주입 폴더(`app/playback/`)를 더했는데, ADR-070 행은 아무 표시 없이 `확정`이다. 그래서 ADR-070만 읽으면 포트가 넷으로 읽힌다 | ADR-070 행을 `확정 (상태를 읽는 포트와 app/playback/의 주입은 ADR-078)`으로 고친다. ARCHITECTURE 611행의 근거 링크에 ADR-078을 더한다 | — |
| ARC-3 | minor | `docs/ADR.md:3609` | D-17(GLOSSARY "세션을 단독으로 쓰지 않는다") | "세 저장소의 세션은 요청의 세션 하나이므로"에서 "세션"을 단독으로 썼다. 또 저장소의 수(반응 기록은 둘, 위치 알림은 넷)와 "세"가 맞지 않는다 | "두 경로가 쓰는 저장소는 모두 요청의 데이터베이스 세션 하나를 쓰므로"처럼 고친다 | — |
| ARC-4 | minor | `tests/playback/test_structure.py:1` | DEVELOPMENT.md 4.2절(테스트 파일의 위치는 대상 파일로 정한다) | 대응하는 `app/` 파일이 없는 테스트 파일이 레포에서 처음 생겼다. step6.md 123행이 이 위치를 지시했다 | TC-7.3.14의 단언을 대상 파일별 테스트로 나눠 옮긴다. 이 형태를 유지하려면 4.2절에 구조 테스트의 자리를 적는다 | — |

ARC-2는 BEH-2에, ARC-5는 BEH-1에 합쳤다.

### test coverage

| ID | 심각도 | 위치 | 위반 | 문제점 | 해결 제안 | 연관 |
|---|---|---|---|---|---|---|
| TST-1 | major | `tests/playback/test_models.py:433`, `tests/playback/test_models.py:406`, `tests/playback/test_models.py:713`, `tests/playback/test_models.py:821`, `tests/core/test_ports.py:1406` | E7 S7.1 못 박을 것("`type`은 여섯 값만", "`streaming_service`는 등록표의 서비스만"), TC-7.1.2, TC-7.1.3 | 마이그레이션의 두 CHECK 목록에 값(`skipped`, `youtube`)을 더해도 테스트가 모두 초록이다(실측). DB의 CHECK 정의를 `ReactionType`이나 등록표와 견주는 테스트가 없다 | 마이그레이션을 적용한 DB에서 `pg_get_constraintdef`로 세 CHECK를 읽는다. 그 값 집합이 `get_args(ReactionType)`, 그리고 `{e.service for e in streaming_services()}`와 같은지 단언한다 | — |
| TST-2 | major | `tests/playback/test_repository.py:350`, `tests/playback/test_repository.py:388-391`, `docs/backlog/epic-7/testcase.md:45` | E7 S7.2 못 박을 것("다른 대상의 행을 건드리지 않습니다"), TC-7.2.4 | `remove_dislike`가 곡 ID를 보지 않고 그 사용자의 같은 서비스 쌍을 모두 지워도 테스트가 모두 초록이다(실측). 싫어요의 쌍을 지우는 단계가 저장소 테스트에 없다 | (spotify, ID1)과 (spotify, ID2)를 모두 싫어요한 상태에서 대상(`rd2`)으로 `remove_dislike`를 부른다. 그리고 ID1의 행이 남는지 테이블을 통째로 견준다. testcase.md TC-7.2.4에도 이 단계를 적는다 | — |
| TST-3 | minor | `tests/playback/test_repository.py:86-98`, `tests/recommendation/test_service_reactions.py:144-176` (대상: `app/playback/repository.py:252,271`, `app/recommendation/service.py:360-361`) | E7 S7.2·S7.4 못 박을 것("쌍마다 한 행, 한 문장", "하나라도 상태가 있으면 `true`") | 쌍이 둘 이상인 대상과 후보를 다루는 테스트가 없다. 그래서 첫 쌍만 보거나 `issuperset`으로 판정해도 초록이다(실측). 등록된 서비스가 하나뿐이어서 지금은 생길 수 없는 경로다 | 쌍이 둘인 `ReactionTarget`으로 넣기와 지우기를 불러 행 둘과 문장 하나를 단언한다. 쌍이 둘인 지정 곡 후보는 한쪽 쌍에만 상태를 주고 `true`를 단언한다(`add_fake_service`) | — |

#### TST-1 상세

sub-agent가 별도 worktree에서 마이그레이션 `28b0e1c5802c`만 고쳤다. `ck_playback_events_type_allowed`에 `'skipped'`를, 두 `streaming_service_allowed`에 `'youtube'`를 더했고 모델은 그대로 두었다. 그 뒤 `pg_get_constraintdef`로 DB에 바뀐 정의가 실린 것을 확인했다. 그 상태에서 `tests/playback tests/core tests/infra/test_readme_bundle_sql.py tests/recommendation/test_router_reactions_integration.py`를 돌렸고, 1009개가 통과했다.

orchestrator가 코드를 읽어 원인을 확인했다.

- 제약 정의를 통째로 견주는 쿼리(`test_models.py:402-406`)는 `contype NOT IN ('n', 'c')`로 CHECK를 뺀다.
- CHECK를 다루는 테스트는 두 가지뿐이다. 하나는 이름만 보는 테스트(433행)이고, 다른 하나는 목록 밖의 특정 값(`paused`, `LIKED`, `""`, `apple`)이 거부되는지만 보는 테스트다.
- `test_ports.py:1406`의 독스트링은 "요청 형식과 `playback_events.type`의 CHECK가 같은 값을 쓴다"고 적었지만, 이를 견주는 단언은 없다.

Epic 5의 4차 TST-1(major)과 같은 꼴이다. alembic check는 CHECK의 내용을 견주지 않으므로, 모델과 마이그레이션이 어긋나도 아무 검사도 알리지 않는다.

#### TST-2 상세

sub-agent가 실측했다. `remove_dislike`의 쌍 조건을 `DislikeModel.streaming_service.in_([r.service for r in target.refs])`로 바꿨고, 이는 곡 ID를 보지 않는 조건이다. 그 상태에서 `tests/playback tests/recommendation tests/infra/test_readme_bundle_sql.py tests/support`를 돌렸고, 1023개가 통과했다.

orchestrator가 테스트를 읽어 확인했다. TC-7.2.4의 저장소 테스트에서 `remove_dislike`를 부르는 곳은 구간 대상(`ra1`) 두 번뿐이다(388-391행). 통합 케이스에서 싫어요의 쌍을 지울 때에도(TC-7.3.9의 (7), TC-7.4.6의 (6)) 그 사용자의 싫어요 쌍은 언제나 하나뿐이다.

좋아요는 사정이 다르다. TC-7.2.3의 (6)이 ID1이 있는 상태에서 rd2(ID2)를 지우므로, 같은 결함을 잡는다.

그런 구현이 들어가면 사용자는 Spotify 곡 하나의 싫어요를 취소할 때 다른 Spotify 곡들의 싫어요까지 잃는다. 원인은 testcase.md TC-7.2.4의 설계에서 이 단계가 빠진 것이다. 그래도 S7.2가 요구한 것을 테스트가 보장하지 못하므로 major로 올렸다.

### behavioral

| ID | 심각도 | 위치 | 위반 | 문제점 | 해결 제안 | 연관 |
|---|---|---|---|---|---|---|
| BEH-1 | minor | `tests/spotify/test_router.py:52`, `tests/spotify/test_router.py:74`, `tests/spotify/test_router.py:1154` | E7 못 박을 것 16번(E7-reactions.md:120-128), step7.md 금지사항("적힌 것보다 더 고치지 마라") | 허용 목록에 없는 앞 Epic 테스트(TC-6.8.16)를 고쳤는데, step이 멈추지 않고 `completed`로 끝났다. 단언은 그대로이고 override 한 줄과 import 두 줄만 더했다 | 사람이 이 수정을 승인하고, E7 문서 120~128행의 목록에 이 파일(새 포트의 가짜를 넘기는 만큼)을 더한다 | ARC-5 |
| BEH-2 | minor | `docs/backlog/epic-6/E6-position.md:144`, `docs/backlog/epic-6/testcase.md:132`, `docs/backlog/epic-6/testcase.md:128` | CLAUDE.md "결정을 기록하는 규칙"(D-42, D-43), ADR-078 | E6 문서는 아직 TC-6.4.33의 `play` 상한을 "여섯", TC-6.4.29의 `track`을 `liked`까지의 11필드로 적는다. 이 phase가 고친 테스트는 7과 12필드를 단언한다 | E6 문서의 다른 자리(`liked`)처럼, 두 자리에 "E7이 일곱(ADR-078)과 `disliked`를 더함"을 링크로 밝힌다 | ARC-2 |
| BEH-3 | minor | `docs/backlog/epic-7/E7-reactions.md:35` | CLAUDE.md "결정을 기록하는 규칙"(변경 경위를 적지 않는다) | "`position_ms`의 상한은 그 뒤에 ADR-078이 보충했습니다"라는 변경 경위가 Epic 문서에 들어갔다. 이 경위는 ADR-078의 맥락에 이미 있다 | "`position_ms`의 범위는 ADR-078에 있습니다"처럼 링크만 남긴다 | — |

#### BEH-1 상세

sub-agent가 실측했다. 레포의 사본에서 1154행의 override만 지우고 TC-6.8.16을 돌렸더니, 파라미터 네 개가 모두 실패했다. `refuse_network`가 새 의존성 `get_playback_repository`의 DB 접속을 막기 때문이다.

T7.4.2(`get_position_service`가 `get_playback_repository`로 주입)를 계약대로 구현하면, 이 테스트는 덮어쓰지 않는 한 반드시 깨진다. 그러니 원인은 E7 문서의 허용 목록이 이 파일을 빠뜨린 것이다.

E7의 "멈춤" 조건은 "기대값을 고쳐야 한다면"이고 기대값은 바뀌지 않았으므로, 그 조건은 걸리지 않는다. 다만 step7 금지사항의 문구("적힌 것보다 더 고치지 마라")는 어겼다. step7 summary가 "사람 확인 필요"로 스스로 밝혔으므로 이 리뷰에서 기록을 맞춘다.

## 수정 우선순위

| # | 결함 | ID | 규모 |
|---|---|---|---|
| 1 | 싫어요의 쌍을 지울 때 다른 쌍이 남는지 보는 저장소 테스트가 없음 | TST-2 | 테스트 한 단계와 testcase.md TC-7.2.4 한 문장 |
| 2 | 마이그레이션이 만든 CHECK의 값 목록을 `ReactionType`·등록표와 견주는 테스트가 없음 | TST-1 | 통합 테스트 하나(`pg_get_constraintdef`를 읽어 집합 비교) |
| 3 | 쌍이 둘 이상인 대상과 지정 곡 후보의 테스트가 없음 | TST-3 | 저장소 테스트 하나, service 단위 테스트 하나 |
| 4 | 허용 목록 밖 앞 Epic 테스트의 수정을 사람이 승인하고 E7 목록에 기록 | BEH-1 | 사람 판단, E7 문서 한 줄 |
| 5 | E6 문서의 문장 수와 `track` 필드 목록이 최신 결정과 어긋남 | BEH-2 | 문서 세 자리 |
| 6 | 대상 찾기와 반응 넣기 사이에 선곡 기록이 지워지면 500 | COR-1 | 사람 판단(알려진 한계로 둘지, 결정을 바꿔 잠글지) |
| 7 | ADR-070 상태 표기, ADR-078의 "세션" 단독 사용, E7의 변경 경위 문장 | ARC-1, ARC-3, BEH-3 | 문서 문구 몇 줄 |
| 8 | 대응하는 `app/` 파일이 없는 구조 테스트 파일 | ARC-4 | 테스트 이동, 또는 DEVELOPMENT.md 4.2절 한 줄 |

## 이전 라운드 대조

1차 리뷰이므로 해당 없음.

## 잘 된 것 (재검증 불필요)

- **관문과 출처 확인의 순서**: 새 라우터는 `dependencies=[Depends(require_user)]`로 관문을 걸고, 본문은 `json_body` 의존성으로 관문 뒤에 읽는다. 그래서 쿠키 없이 보낸 요청은 `id`가 UUID가 아니어도, 본문이 깨져도 401이다. 허용 목록 밖의 요청은 403이다(security 실측, TC-7.3.7).
- **다른 사용자의 기록**: 다른 사용자의 기록은 `find_reaction_target`의 SELECT 한 문장이 `id`와 `user_id`를 함께 조건으로 걸러 낸다. 없는 기록, 다른 사용자의 기록, 다른 책의 기록에서 나는 404의 본문은 바이트까지 같다(security 실측, TC-7.3.10).
- **두 DELETE와 상태 읽기의 사용자 조건**: 두 DELETE는 언제나 `user_id` 조건을 건다. 빈 대상이면 문장을 보내지 않으므로, 조건이 빈 DELETE가 나가는 길이 없다. 위치 알림이 상태를 읽을 때에도 그 사용자의 행만 읽는다.
- **멱등과 동시 요청**: 넣기는 충돌 대상 없는 `INSERT … ON CONFLICT DO NOTHING` 한 문장이고, 지우기는 `DELETE` 한 문장이며, 먼저 읽지 않는다. 같은 반응이 동시에 와도 오류가 없다. TC-7.2.5는 `pg_stat_activity`로 둘째 트랜잭션이 실제로 잠금을 기다리는 것까지 확인한다. 교착 경로도 없다(correctness 판독).
- **한 트랜잭션**: 반응 행과 상태 변경은 요청의 데이터베이스 세션 하나에서 저장된다. 상태 변경이 실패하면 반응 행도 남지 않는다(TC-7.3.11).
- **`playback_events`에는 넣기만 한다**: `app/`에 이 테이블을 고치거나 지우는 문장이 없다.
- **문장 수**: 반응 기록은 관문 뒤에 3문장 이하다. 위치 알림은 `play`가 7문장 이하이고, `keep`과 빈 후보 목록에서는 상태를 읽지 않는다. 문장 수 기록기는 executemany를 묶음마다 센다.
- **위치 알림의 흐름**: 상태는 벡터 검색 뒤, 서명과 저장 전에 한 번 읽는다. 읽기가 실패하면 예외가 그대로 올라가고 선곡 기록이 남지 않는다. `VectorSearch`, `designated_tracks`, `app/music`, `app/books`, `scene_choice`는 diff가 없다(D-75).
- **표시 규칙**: 임베딩 후보의 좋아요는 곡, 싫어요는 구간으로 정한다. 지정 곡 후보는 쌍 가운데 하나라도 상태가 있는지(`isdisjoint`)로 정하며, 두 종류의 상태를 섞지 않는다. 곡을 다시 적재한 뒤의 표시도 ADR-022와 같다.
- **테이블과 마이그레이션**: 컬럼, NULL 허용, CHECK, UNIQUE(`NULLS NOT DISTINCT` 없음), FK의 CASCADE, 인덱스가 ARCHITECTURE 6절과 ADR-077과 같다. 리비전 체인은 한 줄이고, downgrade는 세 테이블만 지운다.
- **OpenAPI**: 새 경로에는 204(본문 없음), 400, 401, 403, 404, 500이 실리고, 422와 `HTTPValidationError`는 없다. `ReactionRequest`에는 enum 여섯 값과 0~2147483647의 범위가 실린다. `PositionTrack.disliked`는 null이 될 수 없는 필수 boolean이다(architecture·behavioral 실측).
- **의존 방향과 서비스 이름**: 교차 import는 ADR-078이 허용한 두 경로 파일뿐이다. `app/playback/service.py`는 `app.core`만 import한다. `app/playback/`에서 `spotify` 글자가 있는 파일은 `models.py` 하나다.
- **로그**: 로그에는 사용자, 선곡, 종류, 위치만 남는다. 엔진이 `hide_parameters=True`라서 500의 추적에도 바인딩 값이 실리지 않는다.
- **TDD 순서**: step 1, 3, 4, 5, 6, 7의 RED 커밋이 구현 커밋보다 먼저 있다. step 0과 2는 선언 파일만 다뤄 RED 커밋을 지시받지 않았다.
- **TC 대응**: TC-7.1.1~7.4.9마다 테스트가 있고, 크기나 존재만 보는 단언이 없다. 가짜 `FakeReactionStateReader`는 받은 값으로 걸러 돌려주므로, 가짜가 자기 자신을 단언하는 구조가 아니다.

## 이 리뷰가 판정하지 않은 것

- `docs/backlog/epic-7/testcase.md`의 "이 Epic에서 판정하지 않는 것"은 판정하지 않았다.
  - 프론트엔드가 반응을 보내는 때와 재생 규칙
  - `position_ms`가 실제 재생 위치와 맞는지
  - CSV 내보내기의 형식(E9)
  - 서로 반대인 반응이 동시에 왔을 때 어느 쪽이 남는지
  - 응답 시간
  - 실제 Spotify로 재생하며 보내는 반응
- `phases/7-reactions/MANUAL.md`의 TC-7.4.10은 사람이 확인한다. compose 서버, 실제 예시 묶음, R2 값, Postman 21개 요청, D1~D3 SQL이 그 내용이다. 두 항목 모두 "테스트로 덮을 수 없는 이유"가 적혀 있고, 같은 동작은 TC-7.3.9와 TC-7.4.6이 통합 테스트로 단언한다.
- TC-7.4.11(운영 확인)은 PR을 `main`에 합친 뒤의 일이다.
- 참고로 남기며, 결함으로 올리지 않았다. `docs/ARCHITECTURE.md` 8절의 ADR-075 문단(617행)은 `app/spotify/`를 import하지 않는 폴더를 나열하는데, 여기에 `app/playback/`이 없다. 이 제약은 지금 E7 못 박을 것 11번과 TC-7.3.14에만 있다. 다음에 8절을 고치는 Epic이 볼 일이다.
- 기각한 sub-agent 지적은 2건이다(근거 불일치 0 · 범위 밖 0 · 중복 2). ARC-2는 BEH-2와, ARC-5는 BEH-1과 같은 결함이라 behavioral 쪽에 합쳤다.

<!-- verdict: critical=0 major=2 minor=8 -->
