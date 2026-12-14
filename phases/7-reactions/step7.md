# Step 7: position-reactions

## 읽어야 할 파일

먼저 아래 파일들을 읽고 이 step의 근거와 설계 의도를 파악하라:

- `docs/backlog/epic-7/E7-reactions.md` — "못 박을 것 (Epic 전역)"(후보를 고르는 데 쓰지 않음, 문장의 수, 서비스 이름, 의존 방향, **고쳐도 되는 앞 Epic의 테스트 목록**), S7.4의 T7.4.1, T7.4.2와 "못 박을 것"
- `docs/backlog/epic-7/testcase.md` — 문서 머리의 "정상 상태", S7.4의 머리말, TC-7.4.1~TC-7.4.9
- `docs/backlog/epic-6/testcase.md` — 정상 상태(책, 장면, 곡, 구간, 지정 곡 `Song A`, `Song C`, `Song D`), TC-6.4.20(범위 (30, 40)의 다섯 후보와 순서), TC-6.4.33(문장의 수)
- `docs/API.md` 4.7절 — `track`의 표(`liked`, `disliked`), 재생 규칙 8번, 설명(좋아요와 싫어요는 후보를 고르는 데 쓰지 않는다), **동작 순서의 그림**(벡터 검색 → 좋아요와 싫어요 조회 → 서명 → 저장)
- `docs/ADR.md` — **ADR-078**(상태를 읽는 포트와 그 구현체를 넣는 곳, 문장의 수), **ADR-077**, **ADR-072**(위치 알림의 순서와 트랜잭션), **ADR-069**, **ADR-075**
- `docs/DECISIONS.md` — **D-74**, **D-75**
- `app/core/ports.py` — `ReactionStates`, `ReactionStateReader`(step 2)
- `app/playback/repository.py` — `PlaybackRepository.find_reaction_states`, `get_playback_repository`(step 4)
- `app/recommendation/service.py`, `app/recommendation/schemas.py`, `app/recommendation/router.py` — **전체를 읽는다.** 머리말, `Candidate`, `_play`, `_designated_builder`, `_embedding_builder`, `PositionTrack`, `get_position_service`, `_candidate`
- `tests/recommendation/test_service_keep.py`, `tests/recommendation/test_service_play.py`, `tests/recommendation/test_router.py`, `tests/recommendation/test_router_integration.py` — 이 step이 고칠 앞 Epic의 테스트. `PositionService`를 만드는 곳, `Candidate`를 만드는 곳, 가짜 포트를 끼운 실제 service의 앱, `get_position_service(...)`를 직접 부르는 곳, TC-6.4.33의 상한, `ALLOWED_APP_MODULES`
- `tests/support/recommendation.py` — `normal_fakes`, `NormalFakes`, `store_normal_books`, `store_normal_tracks`(곡을 다시 저장하면 새 버전이 된다), `normal_state_tracks`, `store_normal_logins`
- `tests/support/playback.py` — `FakeReactionStateReader`(step 2), `store_normal_reactions`(step 3)
- `tests/support/music.py` — `FakeObjectStorage`
- `tests/support/statements.py`, `tests/support/openapi.py`, `tests/support/streaming.py`

이전 step에서 만들어진 코드를 꼼꼼히 읽고, 설계 의도를 이해한 뒤 작업하라.

## 작업

위치 알림이 새 후보 목록을 낼 때 그 사용자의 좋아요와 싫어요 상태를 한 번 읽어 후보의 `liked`와 `disliked`를 채우고, 응답의 `track`에 `disliked`를 더한다. 후보를 고르는 규칙과 순서는 바꾸지 않는다.

이 step은 `app/recommendation/`의 `service`와 `schemas`, `router`를 함께 고친다. `service`의 생성자에 필수 인자가 생기면 `get_position_service`가 함께 바뀌지 않는 한 pyright가 빨개지므로, 두 Task(T7.4.1, T7.4.2)를 한 step으로 묶었다.

통합 테스트(`@pytest.mark.integration`)는 testcontainers가 Docker로 PostgreSQL을 띄우므로 **Docker가 꺼져 있어서 실패하면 `blocked`로 적고 멈춘다.**

**이 step은 TDD의 RED를 커밋으로 남긴다.** 순서는 다음과 같다.

1. 아래의 새 테스트를 먼저 쓰고, 앞 Epic의 테스트를 아래 "앞 Epic의 테스트 가운데 고칠 것"만큼 고친다. import와 생성이 되도록 시그니처만 먼저 바꾼다. `PositionService`의 생성자에 `reactions`를 더하고 `get_position_service`가 그것을 넣게 하며, `Candidate`에 `disliked`를 더하되 두 빌더는 `liked`와 `disliked`를 지금처럼 언제나 `False`로 채운다. 상태를 읽지 않는다. 응답의 `disliked`도 아직 더하지 않는다.
2. 테스트를 돌려 새 테스트가 **기대한 이유로**(상태를 읽지 않아 표시가 모두 `false`, 읽기의 호출이 없음, 응답에 `disliked`가 없음) 실패하고, 고친 앞 Epic의 테스트는 통과하는 것을 눈으로 확인한다.
3. 그 상태를 `test(7-reactions): RED — 후보의 좋아요와 싫어요 표시`로 커밋한다. 이 커밋에는 상태를 읽어 표시를 채우는 구현과 응답의 `disliked`가 없어야 한다.
4. 구현해서 초록으로 만든다.

### `service` — `app/recommendation/service.py`

```python
@dataclass(frozen=True)
class Candidate:
    ...                 # 지금의 필드 그대로
    liked: bool
    disliked: bool      # 새 필드. liked 바로 뒤

class PositionService:
    def __init__(
        self,
        *,
        scenes: SceneReader,
        search: VectorSearch,
        store: RecommendationStore,
        storage: ObjectStorage,
        reactions: ReactionStateReader,   # 새 인자
        default_embedding_model: str,
        top_k: int,
    ) -> None: ...
```

`_play`의 순서(API.md 4.7절의 그림): 임베딩 모델 → 지정 곡 후보 → 장면의 벡터와 벡터 검색 → **상태 읽기** → 서명 → 저장. 못 박을 것:

- **새 후보 목록 하나에 한 번 읽는다.** 지정 곡 후보와 임베딩 후보를 모두 정한 뒤, 서명과 저장보다 먼저 `reactions.find_reaction_states(user_id, track_ids=…, segment_ids=…, refs=…)`를 **한 번** 부른다. `track_ids`와 `segment_ids`는 임베딩 후보의 곡 ID와 구간 ID, `refs`는 지정 곡 후보의 쌍 전부다(겹쳐 넘겨도 된다). 후보마다 부르지 않는다.
- **후보가 하나도 없으면 읽지 않는다.** 지정 곡 후보도 임베딩 후보도 없으면 부르지 않고 지금처럼 빈 후보 목록의 `Play`다. `Keep`인 요청(장면이 없음, 같은 장면)도 읽지 않는다.
- **표시의 규칙**(API.md 4.7절의 `track` 표).
  - 임베딩 후보: `liked`는 그 곡 ID가 `liked_track_ids`에 있는지, `disliked`는 그 구간 ID가 `disliked_segment_ids`에 있는지다.
  - 지정 곡 후보: `liked`는 그 후보의 쌍 가운데 하나라도 `liked_refs`에 있는지, `disliked`는 하나라도 `disliked_refs`에 있는지다.
  - 우리 곡의 상태와 지정 곡의 상태를 섞지 않는다. 좋아요를 구간으로, 싫어요를 곡으로 견주지 않는다.
- **후보의 목록과 순서는 상태와 관계없다.** 싫어요한 구간과 지정 곡도 빼거나 뒤로 미루지 않고, 좋아요한 것을 앞으로 당기지 않는다. `VectorSearch`에 넘기는 값, `designated_tracks`, 저장에 넘기는 후보는 지금과 같다(D-75).
- **읽기의 예외를 잡지 않는다.** 읽다가 실패하면 예외가 그대로 올라가고 서명과 저장을 하지 않는다. 모두 `false`로 바꿔 응답하지 않는다(ADR-072).
- **서비스의 이름을 모른다.** 쌍을 그대로 넘기고, 돌려받은 쌍과 값으로만 견준다. 이 파일에 `spotify`라는 글자를 더하지 않는다(ADR-075).
- **로그는 지금과 같다.** 좋아요와 싫어요의 수를 더하지 않는다.
- 머리말(모듈 독스트링)을 이 뒤의 사실로 고친다. 5번의 순서에 상태 읽기를 넣고, "포트 넷"을 다섯으로, `Play`인 요청의 문장을 "여섯 문장 이하"에서 "일곱 문장 이하"로, 상태 읽기도 포트의 기능마다 한 번이라는 것을 적는다. `Candidate`의 독스트링에 남은 "liked는 이 Epic에서 언제나 False다"는 지금의 규칙(그 사용자의 상태, API.md 4.7절)으로 고친다.

### 응답 형식 — `app/recommendation/schemas.py`

- `PositionTrack`에 `disliked: bool`을 `liked` 바로 뒤에 더한다. 기본값이 없고 `null`이 될 수 없다. 그래서 `track`은 정확히 `id`, `title`, `artist`, `spotify_track_id`, `audio_url`, `audio_url_expires_at`, `duration_ms`, `segment`, `license`, `attribution`, `liked`, `disliked`의 열두 필드다.
- 독스트링에 남은 "liked는 언제나 false"의 뜻을 지금의 규칙으로 고친다. 그 밖의 선언은 고치지 않는다.

### 경로 — `app/recommendation/router.py`

- `get_position_service`가 `reactions: Annotated[PlaybackRepository, Depends(get_playback_repository)]`를 받아 `PositionService`에 넘긴다. 구현체는 `app/playback/repository.py`의 의존성 함수로 넣는다(ADR-078). 세션은 요청의 세션 하나다.
- `_candidate`가 `"disliked": candidate.disliked`를 담는다. `liked`와 바꿔 담지 않는다.
- 머리말을 이 뒤의 사실로 고친다(포트의 구현체를 받는 의존성 함수에 `get_playback_repository`를 더하고, 위치 알림이 `likes`와 `dislikes`를 읽기만 한다는 것). `app/recommendation/`에서 `app.playback`을 import하는 파일은 이 경로 파일 하나다.

### 앞 Epic의 테스트 가운데 고칠 것

Epic 문서의 목록에 있는 것만, 적힌 만큼만 고친다. 목록에 없는 테스트의 기대값을 고쳐야 한다면 `blocked`로 적고 멈춘다.

- **`PositionService`를 만드는 곳**(`tests/recommendation/test_service_keep.py`, `test_service_play.py`): `reactions`에 `FakeReactionStateReader()`를 넘긴다. **앞 Epic의 테스트에는 그 테스트의 `calls`와 따로 된 목록의 가짜를 넘긴다.** 그래야 그 테스트가 견주는 호출의 목록이 바뀌지 않는다.
- **`Candidate`를 만들거나 견주는 곳**(`test_service_play.py`, `test_router.py`): `disliked=False`를 더한다.
- **생성자와 레코드의 모양을 고정한 곳**(`test_service_keep.py`): `test_constructor_takes_exactly_the_four_ports_and_two_settings`의 매개변수 목록에 `"reactions"`를 `"storage"` 뒤에, 타입의 사전에 `"reactions": ReactionStateReader`를 더한다. 테스트의 이름은 그대로 둔다. `test_records_have_the_declared_fields_and_are_frozen`의 `Candidate` 필드에 `"disliked": bool`을 `"liked"` 뒤에 더한다. 그 밖의 단언은 고치지 않는다.
- **`liked`가 `false`라고 단언하거나 `track`의 필드 목록을 고정한 곳**(`test_router.py`, `test_service_play.py`, `test_router_integration.py`): 응답의 기대값에 `"disliked": false`를, 필드 목록에 `disliked`를 더한다. 상태가 없으므로 `liked`의 값은 그대로 `false`다.
- **가짜 포트를 끼운 실제 service의 앱**(`test_router.py`): `get_playback_repository`도 `FakeReactionStateReader()`로 덮어쓴다. 덮어쓰지 않으면 실제 저장소가 데이터베이스에 닿는다.
- **`get_position_service(...)`를 직접 부르는 곳**(`test_router_integration.py`): `reactions=PlaybackRepository(session)`을 같은 세션으로 넘긴다.
- **TC-6.4.33의 상한**(`test_router_integration.py`): `play`의 문장 수 상한을 `6`에서 `7`로 바꾼다. 다른 상한(장면이 없는 범위 한 문장, `keep` 두 문장)은 고치지 않는다.
- **import 목록**(`test_router.py`의 `ALLOWED_APP_MODULES`): `"app.playback.repository"`를 더한다.
- `tests/test_main_openapi.py`에 위치 알림의 `track` 스키마의 필드를 고정한 단언이 있으면 `disliked`를 더한다.
- **`tests/support/recommendation.py`는 고치지 않는다.** `NormalFakes`에 상태 읽기의 가짜를 넣으려고 `tests/support/playback.py`를 import하면, `tests/support/playback.py`가 이미 `tests/support/recommendation.py`를 import하므로 순환 import가 된다. 새 테스트에서는 `FakeReactionStateReader(calls=fakes.calls)`처럼 같은 `calls`를 넘겨 만든다.

### 새 단위 테스트 — `tests/recommendation/test_service_reactions.py` (`unit`)

`normal_fakes()`의 세 가짜, `FakeObjectStorage`, 그리고 같은 `calls`를 넘긴 `FakeReactionStateReader`로 `PositionService`를 만든다(`default_embedding_model="m4"`, `top_k=10`). 구간과 장면의 ID는 `fakes.segment_ids`, `fakes.scene_ids`에서 꺼낸다.

- **TC-7.4.1.** 가짜가 좋아요한 곡 `track_a`, 좋아요한 쌍 `ID2`, 싫어요한 구간 `a2`, 싫어요한 쌍 `ID1`을 돌려주게 하고 범위 (30, 40)으로 받는다. 다섯 후보의 순서와 (`liked`, `disliked`)를 글자 그대로의 기대값으로 견준다. 가짜는 한 번 불렸고, 받은 사용자, 곡 ID의 집합 {`track_a`, `track_b`}, 구간 ID의 집합 {`b1`, `a2`, `a1`}, 쌍의 집합 {`ID1`, `ID2`}를 견준다.
- **TC-7.4.2.** 두 `keep`과 `t2`에서 가짜가 불리지 않는다. `t1`에서 한 번 불리고 곡과 구간이 빈 목록, 쌍이 `ID1` 하나다.
- **TC-7.4.3.** 가짜가 예외를 던지면 그 예외가 올라오고 `save_candidates`가 `calls`에 없다. 정상일 때 `calls`에서 `find_reaction_states`가 `search_segments`보다 뒤, `save_candidates`보다 앞이다.
- **TC-7.4.4.** 상태가 없을 때와 다섯 후보의 곡, 구간, 쌍을 모두 좋아요하고 싫어요한 상태일 때 각각 받는다. 두 결과에서 `liked`와 `disliked`를 뺀 후보(`dataclasses.replace`로 두 값을 맞춘 것)가 같고, 저장에 넘긴 후보와 `search_segments`가 받은 값이 같다. 둘째 경우의 표시는 모두 `true`다.

### 새 단위 테스트 — `tests/recommendation/test_router_reactions.py` (`unit`)

`tests/recommendation/test_router.py`의 방식(가짜 `service`를 `get_position_service`로 끼움)을 따른다.

- **TC-7.4.5.** 가짜 `service`가 지정 곡 후보 하나(`liked=True`, `disliked=False`)와 임베딩 후보 하나(`liked=False`, `disliked=True`)의 `Play`를 돌려줄 때, 두 후보의 `track`이 정확히 열두 필드이고 두 표시가 준 값 그대로다. 기대하는 JSON은 글자 그대로 적는다. OpenAPI 문서의 `PositionTrack`에서 `disliked`가 `required`이고 `type: boolean`이며 `null`을 받지 않는다(`anyOf`에 `null`이 없다).
- **조립.** `get_position_service`를 덮어쓰지 않고 세 저장소, 음원 저장소, `get_playback_repository`를 가짜로 덮어쓴 앱에서 `s2`의 범위 (30, 40)을 받으면, 상태 읽기의 가짜가 한 번 불리고 응답의 표시가 그 가짜의 상태를 따른다. 상태 읽기의 구현체가 `get_playback_repository`에서 오는 것을 본다.

### 새 통합 테스트 — `tests/recommendation/test_router_reactions_integration.py` (`integration`)

`tests/recommendation/test_router_integration.py`의 방식을 따른다. 앱은 `create_app()`, 음원 저장소는 `FakeObjectStorage`, 설정의 `DEFAULT_EMBEDDING_MODEL`은 `m4`다. 상태는 `store_normal_books`, `store_normal_tracks`, `store_normal_logins`로 만든다(위치 알림이 선곡 기록을 만들므로 `store_normal_reactions`는 쓰지 않아도 된다). 반응은 실제 경로 `POST /api/recommendations/{id}/events`로 보낸다. 상태를 바꾸는 요청이므로 `Origin`을 붙인다.

- **TC-7.4.6.** 여섯 단계를 차례로 보내고 후보마다 (`liked`, `disliked`)를 견준다. 후보는 `segment`의 시작 위치나 `spotify_track_id`와 `title`로 가리킨다. (3)의 후보의 순서, 곡, 구간이 (1)과 같다.
- **TC-7.4.7.** `ra1`에 해당하는 후보(`s2`의 `a1`)에 `liked`와 `disliked`를 보낸 뒤, `normal_state_tracks()`의 `track_a`에서 구간만 `a3`(0~40000, 벡터 `[1,0,0,0]`) 하나로 바꾼 곡을 `store_normal_tracks`로 다시 저장한다(새 버전이 된다). `s1`의 범위 (10, 20)의 후보가 `a3`과 `b1`이고, `a3`은 (`true`, `false`), `b1`은 (`false`, `false`)다. 벡터의 모델 이름은 지금의 정상 상태의 곡이 쓰는 것과 같게 한다.
- **TC-7.4.8.** 다섯 후보에 모두 `disliked`를 보내고 다시 받으면 `play`이고, 처음과 같은 다섯 후보가 같은 순서이며 모두 `disliked`가 `true`다. `recommendations`에 다섯 행이 더해진다. 다시 받은 후보 하나의 선곡 ID를 붙여 보내면 `keep`이다.
- **TC-7.4.9.** 문장은 관문을 빼고 센다. 테스트의 세션으로 만든 저장소들을 `get_position_service(...)`에 넘겨 조립한 `service`를 테스트의 이벤트 루프에서 부르며 `recorded_statements`로 센다(TC-6.4.33과 같은 방법). 장면이 없는 범위 한 문장, 같은 장면의 `keep` 두 문장 이하, `null`인 `play`와 선곡 ID가 있는 `play`는 일곱 문장 이하, `t2`의 `play`도 센다. `reader`의 `likes`와 `dislikes`에 쌍의 행을 500개씩(곡 ID는 `filler-000`~`filler-499`처럼 실제 곡을 가리킬 수 없는 값) 넣은 뒤와, k를 `1`과 `10`으로 바꾼 뒤에도 수가 같다. `keep`과 `t2`의 문장에 `likes`와 `dislikes`가 없다. 벡터 검색의 문장(`track_segments`를 읽는 문장)에도 두 테이블이 없다. `likes`나 `dislikes`를 읽는 문장은 `play`마다 정확히 하나다.

## Acceptance Criteria

```bash
git log --oneline | grep "test(7-reactions): RED — 후보의 좋아요와 싫어요 표시"
uv run pytest tests/recommendation tests/playback tests/test_main_routes.py tests/test_main_openapi.py tests/core -v
scripts/check.sh
```

**반증 조건** — 아래의 틀린 구현으로도 초록이면 그 테스트가 틀린 것이다.

- 임베딩 후보의 `liked`를 구간으로, `disliked`를 곡으로 견줘도 초록이면 TC-7.4.1이 틀렸다(같은 곡 `track_a`의 `a1`과 `a2`가 다른 `disliked`를 가지는 상태로 본다).
- 지정 곡 후보의 표시를 우리 곡의 상태로 정해도, `liked_refs`와 `disliked_refs`를 바꿔 견줘도 초록이면 TC-7.4.1이 틀렸다.
- 후보마다 상태를 읽어도(호출이 다섯 번) 초록이면 TC-7.4.1과 TC-7.4.9가 틀렸다.
- `keep`이나 빈 후보 목록에서 상태를 읽어도 초록이면 TC-7.4.2와 TC-7.4.9가 틀렸다.
- 저장한 뒤에 상태를 읽어도, 읽기의 예외를 잡아 모두 `false`로 응답해도 초록이면 TC-7.4.3이 틀렸다.
- 싫어요한 후보를 빼거나 뒤로 미뤄도, 좋아요한 후보를 앞으로 당겨도 초록이면 TC-7.4.4와 TC-7.4.8이 틀렸다.
- `disliked`를 `PositionTrack`에 `bool | None = None`으로 더해도, `_candidate`가 `liked`를 `disliked`에 담아도 초록이면 TC-7.4.5가 틀렸다.
- 상태를 장면이나 책으로 갈라 읽어도, 다른 사용자의 상태가 보여도, 취소한 뒤에도 `true`여도 초록이면 TC-7.4.6이 틀렸다.
- 곡의 좋아요를 곡의 버전에 달아 새 버전에서 `false`가 되어도, 옛 구간의 싫어요가 새 구간 `a3`에 옮겨져도 초록이면 TC-7.4.7이 틀렸다.
- 좋아요와 싫어요를 두 문장으로 읽어 `play`가 여덟 문장이 되어도, 벡터 검색의 SQL이 `dislikes`를 읽어도 초록이면 TC-7.4.9가 틀렸다.

## 검증 절차

1. 위 AC 커맨드를 실행한다. RED 커밋이 로그에 있는지 확인한다.
2. 아키텍처 체크리스트를 확인한다:
   - `docs/ARCHITECTURE.md` 8절의 코드 구조와 의존 방향을 따르는가?
   - `docs/ADR.md`의 기술 스택을 벗어나지 않았는가?
   - `docs/DEVELOPMENT.md`의 "반드시 지킬 규칙"을 위반하지 않았는가?
3. 결과에 따라 `phases/7-reactions/index.json`의 해당 step을 업데이트한다:
   - 성공 → `"status": "completed"`, `"summary": "산출물 한 줄 요약"` (`Candidate.disliked`, `PositionService`의 `reactions`와 상태를 읽는 자리, 표시의 규칙, `PositionTrack.disliked`, `get_position_service`의 새 의존성, 고친 앞 Epic의 테스트와 그 내용, 새 테스트 파일 셋을 적는다)
   - 수정 3회 시도 후에도 실패 → `"status": "error"`, `"error_message": "구체적 에러 내용"`
   - 사용자 개입 필요 (API 키, 외부 인증, 수동 설정 등) → `"status": "blocked"`, `"blocked_reason": "구체적 사유"` 후 즉시 중단

## 금지사항

- `VectorSearch`의 시그니처와 `app/music/repository.py`의 검색 SQL, `designated_tracks`를 고치지 마라. 좋아요와 싫어요로 후보를 빼거나 순서를 바꾸지 마라. 이유: 좋아요와 싫어요는 후보를 고르는 데 쓰지 않는다(D-75).
- `app/recommendation/service.py`에서 `app.playback`을 import하지 마라. 이유: `service`는 `app/core/`의 포트에만 기댄다. 구현체는 경로가 `app/playback/`의 의존성 함수로 넣는다(ARCHITECTURE.md 8절, ADR-078).
- `app/recommendation/`의 `models.py`, `repository.py`, `scene_choice.py`를 고치지 마라. `app/playback/`의 파일과 `app/core/ports.py`를 고치지 마라. 이유: 저장소와 포트는 앞의 step이 확정했다. 맞지 않아 보이면 `blocked`로 적고 멈춘다.
- `keep`의 판단, 장면 선택, 후보의 순서, 임베딩 모델을 찾는 방법을 바꾸지 마라. 이유: 위치 알림의 다른 동작은 Epic 6의 계약이다.
- 위치 알림의 로그에 좋아요와 싫어요의 수나 지정 곡의 곡 ID를 더하지 마라. 이유: 로그는 Epic 6과 같다(Epic 문서 "못 박을 것").
- 앞 Epic의 테스트를 "앞 Epic의 테스트 가운데 고칠 것"에 적힌 것보다 더 고치지 마라. 특히 TC-6.4.33의 `keep`과 장면 없는 범위의 상한, 후보의 순서를 견주는 단언을 고치지 마라. 이유: 앞 Epic의 테스트는 그 Epic의 계약을 지키는 장치다.
- `tests/support/recommendation.py`에서 `tests/support/playback.py`를 import하지 마라. 이유: 순환 import가 된다.
- `docs/` 아래의 문서와 `README.md`를 고치지 마라. 이유: 계약은 이 phase 전에 확정됐다. 문서와 구현이 어긋나 보이면 `blocked`로 멈춘다.
- 실제 곡을 가리킬 수 있는 Spotify 트랙 ID를 지어내지 마라. 테스트에는 `ID1`, `ID2`와 형식에 맞지 않는 채움 값만 쓴다. 이유: 지어낸 ID가 다른 곡을 가리킬 수 있다(D-68).
- 테스트에서 R2, Spotify, 그 밖의 네트워크에 요청하지 마라. 이유: 검사는 자격 증명이 없는 CI에서 돈다(ADR-064).
- 테스트를 구현에 맞춰 느슨하게 고치지 마라. 이유: testcase.md의 합격 기준이 기준이다. 합격 기준과 계약이 서로 어긋나 보이면 `blocked`로 적고 멈춘다.
- 기존 테스트를 깨뜨리지 마라
- `MANUAL.md`의 항목을 체크하지 마라. 이유: 그 항목은 사람이 직접 본 것만 체크한다.
