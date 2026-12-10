# Step 18: position-router

## 읽어야 할 파일

먼저 아래 파일들을 읽고 이 step의 근거와 설계 의도를 파악하라:

- `docs/backlog/epic-6/E6-position.md` — "못 박을 것 (Epic 전역)"(관문과 본문의 순서, 응답의 필드, `500`으로 응답하지 않는 것, SQL 문장의 수, 로그에 남기지 않는 것, 고칠 수 있는 앞 Epic의 테스트 목록), S6.4의 T6.4.5와 "못 박을 것"
- `docs/backlog/epic-6/testcase.md` — 문서의 머리("정상 상태", `ID1`, `ID2`, "가짜 서비스", 가짜 `ObjectStorage`, 상태를 바꾸는 요청의 `Origin`, "문장의 수를 세는 케이스는 관문이 보내는 문장을 빼고 센다"), TC-6.4.13, TC-6.4.28 ~ TC-6.4.36
- `docs/API.md` 2.2절, 2.3절, 2.4절, 4.7절 — `POST /api/books/{book_id}/position`의 요청과 응답의 예시, `track`의 필드 표, 오류의 표, "동작 순서"의 그림
- `docs/ADR.md` — **ADR-052**(문서에 오류를 모두 싣는다), **ADR-054**(없는 대상은 `404`), **ADR-055**(시각의 표기), **ADR-064**(R2의 설정이 비어 있을 때), **ADR-069**(지정 곡 후보의 형식), **ADR-070**(코드의 배치와 구현체를 넣는 곳), **ADR-071**(선곡 기록), **ADR-072**(판단의 세부, 서명과 저장의 순서), **ADR-075**(서비스의 필드는 등록표로 옮긴다), **ADR-076**(JSON 본문은 관문 뒤에 의존성으로 읽는다)
- `app/recommendation/service.py`, `tests/recommendation/test_service_keep.py`, `tests/recommendation/test_service_play.py` — step 16과 17이 만든 `PositionService`, `PositionNotice`, `Candidate`, `CandidateSegment`, `Keep`, `Play`, 모델이 없을 때 올리는 예외, 로그
- `app/recommendation/repository.py`, `app/recommendation/models.py`와 그 테스트 — step 14가 만든 `RecommendationRepository`, 의존성 함수 `get_recommendation_repository`, `recommendations`의 열 이름
- `app/core/json_body.py`, `tests/core/test_json_body.py` — step 6이 만든 `json_body`, `json_body_openapi`, `document_json_bodies`
- `app/books/router.py`, `tests/books/test_router_last_position.py`, `tests/books/test_router_last_position_integration.py` — **step 9가 쓴 본보기다.** 본문을 `json_body`로 받는 경로의 모양, "가짜 `service`"를 끼우는 방법, 관문보다 본문이 먼저인지를 깨진 JSON으로 보는 테스트, SQL 문장을 `service`를 직접 불러 세는 방법
- `app/core/streaming.py`, `tests/core/test_streaming.py` — step 1의 `streaming_fields`, `fields_from_refs`와 `spotify_track_id`라는 이름을 적을 수 있는 파일을 가리는 구조 테스트
- `app/admin/books_router.py`, `app/admin/books_schemas.py`, `tests/admin/test_books_router.py` — step 4가 응답의 서비스 필드를 `fields_from_refs`로 채우고, 형식이 등록표의 필드를 모두 가졌는지 본 방식
- `app/admin/schemas.py`, `app/admin/router.py` — `bundle_type`으로 갈리는 응답(`BundleLoadResponse`)을 선언하고 경로의 반환 타입으로 쓴 방식, 사전을 `model_validate`에 넘겨 응답을 만드는 `_response`, 설정을 의존성 함수 안에서 읽는 `get_bundle_service`
- `app/core/schemas.py` — `BodyInt`, `UtcDateTime`
- `app/core/storage.py`(`get_object_storage`, `set_object_storage_factory`), `app/adapters/storage.py`(R2의 설정이 비어 있을 때의 구현체)
- `app/books/repository.py`의 `get_books_repository`, `app/music/repository.py`의 `get_music_repository`, `app/core/config.py`의 `recommendation_top_k`와 `default_embedding_model`(step 10)
- `app/core/gate.py`(`require_user`, `CurrentUser`), `app/core/database.py`(`DbSession`이 요청의 끝에서 커밋하고 예외이면 되돌린다), `app/core/errors.py`(`raises`, `NOT_FOUND`)
- `app/main.py` — 라우터를 등록하는 순서와 주석의 문체
- `tests/test_main_routes.py`, `tests/test_main_openapi.py` — `EXPECTED_ROUTES`, `PUBLIC_ROUTES`, `test_origin_check_detector_reports_routes_without_origin_check`, `EXPECTED_ERRORS`, `USER_GATE_ERRORS`, `test_bundle_load_success_is_documented_as_a_union_split_by_bundle_type`
- `tests/support/recommendation.py`(step 11 ~ 14의 상수, 가짜 셋, `normal_fakes`, `store_normal_books`, `store_normal_tracks`, `save_normal_books`, `save_normal_tracks`, `add_normal_users`), `tests/support/streaming.py`(`ID1`, `ID2`, `add_fake_service`, `fake_ref`), `tests/support/music.py`(`FakeObjectStorage`, `sized_tracks`), `tests/support/books.py`(`sized_book`), `tests/support/statements.py`(`recorded_statements`), `tests/support/settings.py`(`TEST_FRONTEND_URL`)
- `tests/support/openapi.py`, `tests/support/test_openapi.py` — `operation`, `response_schema`, `documented_errors`, `mismatches`가 아는 키워드와 `format`
- `tests/books/test_router.py`(`auth_store`, `assert_error`), `tests/books/test_router_integration.py`(`execute`, `client`, 실제 응답을 문서와 견준 방식, 그리고 `add_login`이 허용 목록과 로그인 상태를 넣는 순서와 쿠키 값을 만드는 방법)
- `tests/admin/test_router_music_integration.py` — 가짜 음원 저장소를 `set_object_storage_factory`로 끼우는 방식, R2의 설정이 비어 있는 앱을 시험한 `test_without_r2_settings_books_load_and_music_fails_without_touching_the_network`
- `tests/admin/test_tracks_router.py` — `TestClient`로 부른 요청의 로그를 `caplog`으로 보는 테스트

이전 step에서 만들어진 코드를 꼼꼼히 읽고, 설계 의도를 이해한 뒤 작업하라.

## 작업

위치 알림의 경로 `POST /api/books/{book_id}/position`과 그 요청과 응답의 형식을 만들어 앱에 등록하고, 경로와 OpenAPI 문서의 테스트, 실제 데이터베이스로 도는 통합 테스트를 쓴다. Epic 문서의 T6.4.5다. `service`(step 16, 17), 저장소(step 12 ~ 14), 장면 선택(step 15)은 고치지 않는다.

이 step은 RED 커밋을 남기지 않는다. 다만 테스트를 구현보다 먼저 쓴다(`app/recommendation/router.py`는 `tests/recommendation/test_router.py`가 있어야 쓸 수 있다).

이 step의 테스트에는 통합 테스트가 있다. testcontainers가 Docker로 PostgreSQL을 띄우므로 **Docker가 꺼져 있어서 실패하면 `blocked`로 적고 멈춘다.**

### `app/recommendation/schemas.py` (새 파일)

```python
class PositionRequest(BaseModel):
    chapter_no: BodyInt
    first_sentence_idx: BodyInt
    last_sentence_idx: BodyInt
    current_recommendation_id: UUID | None      # 기본값이 없다. 반드시 있어야 하고 null을 받는다

class PositionSegment(BaseModel):
    start_ms: int
    end_ms: int

class PositionTrack(BaseModel):
    id: str | None
    title: str
    artist: str | None
    spotify_track_id: str | None
    audio_url: str | None
    audio_url_expires_at: UtcDateTime | None
    duration_ms: int | None
    segment: PositionSegment | None
    license: str | None
    attribution: str | None
    liked: bool

class PositionCandidate(BaseModel):
    recommendation_id: UUID
    selection_reason: Literal["designated", "embedding"]
    track: PositionTrack

class KeepResponse(BaseModel):
    action: Literal["keep"]

class PlayResponse(BaseModel):
    action: Literal["play"]
    candidates: list[PositionCandidate]

PositionResponse = Annotated[KeepResponse | PlayResponse, Field(discriminator="action")]
```

- **모든 필드에 기본값을 두지 않는다.** `null`이 될 수 있는 필드도 `= None`을 적지 않는다. 그래야 OpenAPI 문서에서 모든 필드가 `required`로 실리고, 값이 없는 필드가 응답에서 빠지지 않는다(`app/books/schemas.py`와 `app/admin/books_schemas.py`의 머리말과 같은 규칙).
- **요청의 세 정수는 `app/core/schemas.py`의 `BodyInt`다.** JSON의 정수만 받고(`"1"`, `true`, `1.5`는 검증 실패), **범위의 제약이 없다.** `0`, `-1`, `2147483648`, `9223372036854775808`은 형식에 맞는 값이다. 없는 챕터는 `service`가 `404`로, 범위 밖의 문장은 챕터를 찾은 뒤에 `400`으로 가린다(ADR-072).
- **`current_recommendation_id`는 `UUID | None`이고 기본값이 없다.** 필드가 빠진 본문은 `400`이고, `null`은 받는다. `"abc"`, `123`, 빈 문자열은 `400`이다. 빠진 것을 `null`로 받지 않는다.
- **`PositionRequest`는 다른 모델을 품지 않는다.** `json_body`는 스키마에 `$defs`가 생기는 중첩된 형식을 `ValueError`로 거부한다. 위의 네 필드는 `$defs`를 만들지 않는다.
- **두 응답은 `action`으로 갈리는 서로 다른 모델이다.** `KeepResponse`에는 `candidates`가 없다. 두 모양을 한 모델로 합쳐 `candidates`를 선택 필드로 두지 않는다. `PositionResponse`를 위처럼 판별 필드를 적은 합으로 선언하고 경로 함수의 반환 타입으로 쓰면, FastAPI가 문서의 `200`을 `oneOf`(두 모델의 `$ref`)와 `discriminator`(`propertyName`이 `action`, `mapping`이 `keep`과 `play`)로 싣는다. `app/admin/schemas.py`의 `BundleLoadResponse`가 같은 방식이다.
- **`spotify_track_id`는 이름을 적어 선언한다.** OpenAPI 문서에 실려야 프론트엔드가 문서에서 타입을 만들 수 있기 때문이다(ADR-075). 이 파일은 그 이름을 적어도 되는 `schemas` 파일이다. 등록표에 서비스가 더해지면 이 형식에 그 서비스의 필드를 한 줄 더하며, 그것을 TC-6.4.13의 테스트가 알린다.
- **`audio_url_expires_at`은 `app/core/schemas.py`의 `UtcDateTime`이다.** 시각을 이 파일에서 따로 문자열로 만들지 않는다(ADR-055).
- 선언만 둔다. 판정하는 함수나 변환하는 함수를 이 파일에 두지 않는다.
- 머리말에 이 파일이 맡는 것(위치 알림의 요청과 응답의 형식), 기본값을 두지 않는 이유, 응답을 두 모델로 나눈 이유를 지금의 사실로 적는다.

### `app/recommendation/router.py` (새 파일)

```python
router = APIRouter(
    prefix="/api/books",
    tags=["recommendation"],
    dependencies=[Depends(require_user)],
)


def get_position_service(
    scenes: Annotated[BooksRepository, Depends(get_books_repository)],
    search: Annotated[MusicRepository, Depends(get_music_repository)],
    store: Annotated[RecommendationRepository, Depends(get_recommendation_repository)],
    storage: Annotated[ObjectStorage, Depends(get_object_storage)],
) -> PositionService: ...


PositionServiceDependency = Annotated[PositionService, Depends(get_position_service)]


@router.post("/{book_id}/position", openapi_extra=json_body_openapi(PositionRequest))
@raises(NOT_FOUND)
async def notify_position(
    book_id: str,
    body: Annotated[PositionRequest, Depends(json_body(PositionRequest))],
    user: Annotated[CurrentUser, Depends(require_user)],
    service: PositionServiceDependency,
) -> PositionResponse: ...
```

못 박을 것:

- **관문과 출처 확인이 본문보다 먼저다.** 관문은 라우터의 `dependencies`가 건다. 본문은 **경로 함수의 매개변수로 직접 받지 않고** `json_body(PositionRequest)`를 의존성으로 받으며, 문서에는 `openapi_extra=json_body_openapi(PositionRequest)`로 싣는다(ADR-076). `body: PositionRequest`로 적으면 FastAPI가 관문보다 먼저 본문을 JSON으로 해석해, 로그인하지 않은 요청의 깨진 JSON에 `401`이 아니라 `400`이 나간다. `app/books/router.py`의 `save_last_position`이 같은 모양이다.
- **구현체는 세 폴더의 의존성 함수로 넣는다**(ADR-070). `SceneReader`는 `get_books_repository`의 `BooksRepository`, `VectorSearch`는 `get_music_repository`의 `MusicRepository`, `RecommendationStore`는 `get_recommendation_repository`의 `RecommendationRepository`, `ObjectStorage`는 `app/core/storage.py`의 `get_object_storage`다. 세 저장소의 세션은 요청의 세션 하나이므로, 위치 알림이 읽고 쓰는 것은 한 트랜잭션이다. 저장소를 이 파일에서 직접 만들지 않고(`RecommendationRepository(session)`), `app/adapters/`를 import하지 않는다.
- **설정은 `get_position_service` 안에서 읽는다.** `get_settings()`의 `default_embedding_model`과 `recommendation_top_k`를 `PositionService`의 `default_embedding_model`과 `top_k`로 넘긴다(`app/admin/router.py`의 `get_bundle_service`가 같은 방식이다). 값을 이 파일에 다시 적거나 모듈의 변수에 담아 두지 않는다. `PositionService`는 요청마다 새로 만든다.
- **경로 함수는 옮기기만 한다.** 본문의 네 값을 `PositionNotice`에 담아 `service.notify(book_id, user.id, notice)`를 부르고, 돌려받은 `Keep`을 `KeepResponse`로, `Play`를 `PlayResponse`로 바꾼다. 책을 찾거나, 범위를 검사하거나, 장면을 고르거나, 저장소와 음원 저장소를 직접 부르는 코드를 경로에 두지 않는다. `service`가 올린 예외를 잡지 않는다.
- **검증의 순서는 형식(`400`), 책과 챕터(`404`), 범위(`400`)다**(ADR-072). 형식은 `json_body`가, 나머지는 `service`가 가린다.
- **`keep`의 본문은 `{"action": "keep"}`뿐이다.** `candidates`를 담지 않는다.
- **`play`의 본문은 `action`과 `candidates`다.** 후보가 하나도 없으면 `candidates`는 빈 목록이다. 후보의 순서는 `Play.candidates`의 순서 그대로다. 후보를 섞거나 줄이거나 다시 정렬하지 않는다.
- **후보의 값은 `Candidate`의 값 그대로다.** `track.id`는 `track_id`, `segment`는 `CandidateSegment`의 두 값(`None`이면 `null`), 나머지는 같은 이름의 값이다. `audio_url`의 글자를 고치지 않는다. `None`인 값은 `null`로 나가며 필드를 빼지 않는다. `response_model_exclude_none` 같은 선택지를 켜지 않는다.
- **서비스의 필드는 등록표로 채운다.** `track`의 서비스 필드(지금은 `spotify_track_id` 하나)의 값은 `app/core/streaming.py`의 `fields_from_refs(candidate.refs)`가 돌려준 사전으로 채운다. 그 사전은 표의 모든 필드를 키로 가지며(쌍이 없으면 값이 `None`), 표에 없는 서비스의 쌍은 버린다. 나머지 값과 그 사전을 합친 사전을 `model_validate`에 넘겨 `PositionTrack`을 만든다(`app/admin/books_router.py`와 `app/admin/router.py`의 `_response`가 같은 방식이다). `refs`를 돌며 서비스의 이름으로 쌍을 직접 찾지 않고, 첫 쌍만 꺼내지 않는다.
- **이 파일에 `spotify`라는 낱말을 적지 않는다**(코드, 주석, 독스트링. 대소문자를 가리지 않는다). 이 파일은 `schemas` 파일이 아니므로 step 1의 구조 테스트(`tests/core/test_streaming.py`)가 주석까지 센다.
- **문서.** 이 경로의 문서에 `200`, `400`, `401`, `403`(`NOT_ALLOWED`, `ORIGIN_MISMATCH`), `404`, `500`이 실린다. `404`는 `@raises(NOT_FOUND)`가, `401`과 `403`의 `NOT_ALLOWED`는 관문이, `403`의 `ORIGIN_MISMATCH`와 `500`은 앱에 등록된 것이, `400`과 요청 본문은 `json_body_openapi`가 싣는다. **범위 위반의 `400`을 `raises`나 `responses`로 또 적지 않는다.** 형식의 `400`과 같은 응답이며, 겹쳐 적으면 문서를 만드는 코드가 `RuntimeError`를 낸다. `500`도 따로 적지 않는다.
- 로그인한 사용자는 `Depends(require_user)`로 받는다. 라우터의 `dependencies`에 건 것과 같은 함수이므로 한 요청에서 한 번만 돈다. 사용자의 ID를 본문이나 주소에서 받지 않는다.
- `book_id`는 형식을 검사하지 않는다. 형식에 맞지 않는 값과 U+0000이 든 값은 저장소가 "없음"으로 알려 `404`가 된다(ADR-054).
- 이 파일은 로그를 남기지 않는다. 위치 알림의 로그는 `service`가 남긴다(step 17).
- **이 파일은 ID를 만들지 않는다.** 선곡 ID는 저장소가 데이터베이스에서 받아 `service`가 후보에 붙인 값이다(step 14). 경로와 의존성 함수에서 `uuid.uuid4()`를 쓰지 않는다. `tests/core/test_security.py`가 `app/` 아래에서 임의의 값을 만드는 곳을 `app/core/security.py` 하나로 묶어 둔다.
- **의존 방향.** 이 파일이 import하는 `app/`의 모듈은 `app.core`의 것, `app.books.repository`, `app.music.repository`, 같은 폴더의 `repository`, `schemas`, `service`뿐이다. `app.adapters`, `app.spotify`, `app.books.service`, `app.admin`, `sqlalchemy`를 import하지 않는다.
- 머리말에 이 라우터가 맡는 것(위치 알림 하나), 본문을 `json_body`로 받는 이유(ADR-076), 검증의 순서(ADR-072), 구현체를 넣는 방법(ADR-070), 쓰는 테이블이 `recommendations` 하나이고 읽은 위치를 저장하지 않는다는 것을 지금의 사실로 적는다. `app/books/router.py`의 머리말과 같은 문체로 쓴다.

### `app/main.py`

- `create_app()`에서 `app.include_router(...)`로 이 라우터를 등록한다. 자리는 독자용 책 라우터(`books_router`)의 바로 뒤다. import의 이름은 다른 라우터의 관례(`from app.recommendation.router import router as recommendation_router`)를 따르고, 다른 등록에 붙은 것과 같은 문체의 주석을 한두 줄 단다(관문을 지난 사용자의 경로이며 음원 저장소는 이미 앱에 넣어 둔 것을 쓴다는 것).
- 이 밖의 것은 고치지 않는다. 음원 저장소를 넣는 `set_object_storage_factory`, `document_json_bodies`, 에러 처리의 등록은 지금 그대로 쓴다.

### 테스트 도우미 — `tests/support/openapi.py`

`mismatches`는 모르는 키워드와 `format`을 만나면 `ValueError`를 올린다. 위치 알림의 `play` 응답의 스키마에는 지금의 도우미가 모르는 것이 둘 있다. `recommendation_id`의 `format: uuid`와 `selection_reason`의 `enum`이다. 실제 응답을 문서와 견주려면 도우미가 이 둘을 알아야 한다.

- `format`이 `uuid`인 문자열은 `uuid.UUID`로 읽히고, 다시 문자열로 바꾼 값이 받은 값과 같아야 한다(하이픈이 든 소문자 표기). 아니면 어긋난 곳으로 알린다.
- `enum`은 값이 그 목록 가운데 하나여야 한다. 아니면 어긋난 곳으로 알린다.
- 그 밖의 모르는 키워드와 `format`에는 지금처럼 `ValueError`를 올린다. 머리말의 "다루는 것"의 목록을 지금의 사실로 고친다.
- 이 약속의 테스트를 `tests/support/test_openapi.py`에 **더한다.** 맞는 값과 어긋난 값(UUID가 아닌 문자열, 대문자로 적은 UUID, 목록에 없는 값)을 본다. 그 파일의 있는 테스트와 단언은 고치지 않는다.

### 테스트 도우미 — `tests/support/recommendation.py`에 더할 것

```python
def store_normal_logins(url: str) -> dict[str, str]: ...   # {"reader": 쿠키 값, "other": 쿠키 값}
```

- "정상 상태"의 두 사용자가 관문을 지나게 만드는 동기 함수다. `store_normal_books`와 같은 방식으로 앱과 다른 엔진을 쓰며, `TestClient`로 경로를 부르는 통합 테스트가 쓴다.
- 사용자의 행은 **step 14의 `add_normal_users`로 넣는다.** 사용자를 이 함수에서 다시 만들지 않는다. 그래서 `reader`와 `other`의 ID는 `READER_ID`, `OTHER_ID`이고, 가짜를 쓰는 테스트와 같은 값이다.
- 그 뒤에 두 이메일을 `allowed_emails`에 `user`로 넣고, 사람마다 로그인 상태(`login_sessions`)를 만들어 그 쿠키 값을 돌려준다. 허용 목록을 로그인 상태보다 먼저 넣는다. 로그인 상태가 허용 목록에 들어간 시각보다 늦게 만들어져야 관문을 지난다(`tests/books/test_router_integration.py`의 `add_login`이 지키는 순서이며, 쿠키 값과 그 해시를 만드는 방법도 그 함수를 따른다).
- 이 파일에 이미 있는 상수, 가짜, 도우미의 값과 동작은 바꾸지 않는다. 더하기만 한다.
- 약속의 테스트를 `tests/support/test_recommendation.py`에 더한다(`@pytest.mark.integration`). 돌려받은 두 쿠키 값이 서로 다르고, `users`의 행이 둘이며 ID가 `READER_ID`, `OTHER_ID`이고, 그 쿠키로 부른 `GET /api/books`가 `200`이다.

### 테스트 — `tests/recommendation/test_router.py` (새 파일, `unit`)

`tests/books/test_router_last_position.py`와 같은 방법으로 앱을 만든다(`create_app()`, `get_login_lookup`을 `FakeAuthStore`로 덮어쓴다). `tests/books/test_router.py`의 상수와 도우미는 import해서 쓰고, fixture는 이 파일에 둔다. 요청마다 `Origin: TEST_FRONTEND_URL`을 붙인다. 데이터베이스를 쓰지 않는다.

- **"가짜 `service`"**는 `app.dependency_overrides[get_position_service]`로 끼우는 객체다. `notify`가 받은 `(book_id, user_id, notice)`를 `calls`에 남기고, 테스트가 정해 둔 `Keep()`이나 `Play(...)`를 돌려준다. 가짜가 돌려주는 `Candidate`의 `recommendation_id`는 테스트가 고정한 UUID다(`uuid.uuid5` 등). 실제 `service`를 쓰는 테스트에서는 선곡 ID를 테스트가 정하지 않고 응답에서 읽는다(가짜 저장소와 데이터베이스가 만든다).
- **"실제 `service`와 가짜 포트"**는 `get_books_repository`, `get_music_repository`, `get_recommendation_repository`, `get_object_storage`를 step 11의 `normal_fakes()`의 세 가짜와 `FakeObjectStorage`로 덮어써서 만든다. 이때 `get_position_service`는 덮어쓰지 않는다. 설정의 `DEFAULT_EMBEDDING_MODEL`은 `monkeypatch.setenv`로 `m4`로 두고 `get_settings.cache_clear()`를 부른다(기본값은 `muq-mulan`이고 가짜에는 그 모델이 없다).
- 책 ID는 `tests/support/recommendation.py`의 `BOOK_A`(`book-a`), `BOOK_B`(`book-b`)를 쓴다. testcase.md의 `book_a`, `book_b`는 케이스가 책을 부르는 이름이다.
- 곡 ID는 `tests/support/streaming.py`의 `ID1`, `ID2`만 쓰고, 같은 값을 이 파일에 다시 적지 않는다. 가짜 서비스의 쌍은 `fake_ref`로만 만든다.

**TC-6.4.28 — 형식 (가짜 `service`)**

- 형식이 틀린 본문은 모두 `400 VALIDATION_ERROR`이고 가짜 `service`가 불리지 않는다. 매개변수로 돌린다. `detail`의 `field`를 함께 본다.
  - JSON이 아닌 본문(`{not json`) → `field`가 빈 문자열
  - `current_recommendation_id`가 빠진 본문(세 정수는 맞다) → `current_recommendation_id`
  - `last_sentence_idx`가 빠진 본문 → `last_sentence_idx`
  - 빈 객체 → 네 필드 모두
  - `chapter_no`, `first_sentence_idx`, `last_sentence_idx`가 각각 `"1"`, `true`, `1.5`인 본문(아홉 경우) → 그 필드
  - `current_recommendation_id`가 `"abc"`, `123`, 빈 문자열인 본문 → `current_recommendation_id`
  - 응답의 상태가 `422`가 아니다. 본문의 키가 `{code, message, detail}`이고 `detail`의 항목마다 키가 `{field, reason}`이다.
- 형식이 맞는 본문은 가짜 `service`에 보낸 값 그대로 닿는다.
  - `current_recommendation_id`가 `null`인 본문 → 가짜가 받은 호출이 `(책 ID, 쿠키의 사용자의 ID, PositionNotice(보낸 세 정수, None))`과 같다.
  - `current_recommendation_id`가 UUID인 본문 → `PositionNotice`의 그 값이 같은 `UUID` 객체다(문자열이 아니다).
  - `chapter_no`가 `0`, `-1`, `9223372036854775808`인 본문, `first_sentence_idx`가 `-1`인 본문 → 그 값 그대로 닿는다. 큰 정수는 본문을 바이트로 적어 보낸다.
- 가짜 `service`가 받은 사용자의 ID는 쿠키의 사용자의 것이다. `user`인 사람과 `admin`인 사람이 모두 부를 수 있다(둘 다 `200`).

**TC-6.4.29 — 응답의 본문 (가짜 `service`)**

기대하는 JSON은 **테스트에 글자 그대로 적는다.** 응답 형식이나 `fields_from_refs`로 기대값을 만들지 않는다.

- 가짜가 `Keep()`을 돌려주면 응답은 `200`이고 본문이 정확히 `{"action": "keep"}`이다.
- 가짜가 지정 곡 후보 하나와 임베딩 후보 하나의 `Play`를 돌려주면 본문의 키가 정확히 `action`, `candidates`이고 `action`이 `play`다.
  - 후보의 키는 정확히 `recommendation_id`, `selection_reason`, `track`이고, `track`의 키는 두 후보 모두 정확히 `id`, `title`, `artist`, `spotify_track_id`, `audio_url`, `audio_url_expires_at`, `duration_ms`, `segment`, `license`, `attribution`, `liked`다.
  - 지정 곡 후보(`title` `Song A`, `artist` `Artist A`, `refs`가 `(StreamingTrackRef("spotify", ID1),)`)는 `selection_reason`이 `designated`, `spotify_track_id`가 `ID1`, `liked`가 `false`이고, `id`, `audio_url`, `audio_url_expires_at`, `duration_ms`, `segment`, `license`, `attribution`이 `null`이다.
  - 임베딩 후보("정상 상태"의 `track_a`의 `a1`)는 `selection_reason`이 `embedding`, `id`가 `track_a`, `segment`가 정확히 `{"start_ms": 0, "end_ms": 40000}`, `spotify_track_id`가 `null`이며, `audio_url`이 가짜가 준 값과 글자 하나까지 같다.
  - `recommendation_id`는 가짜가 준 UUID의 문자열 표기다. 후보의 순서는 가짜가 준 순서다.
- `audio_url_expires_at`은 `YYYY-MM-DDTHH:MM:SSZ`의 표기다. 가짜가 마이크로초가 있고 시간대가 UTC가 아닌 시각(예: `+09:00`의 `22:00:00.123456`)을 주면 본문에는 UTC로 바꾼 초 단위의 값(`13:00:00Z`)이 나간다.
- 지정 곡 후보의 `artist`가 `None`이면 본문에 `"artist": null`로 나가고 필드가 빠지지 않는다.
- 가짜가 `Play(candidates=())`를 돌려주면 본문이 정확히 `{"action": "play", "candidates": []}`다.
- **쌍에서 필드로.** `refs`가 `(fake_ref("f123"), StreamingTrackRef("spotify", ID1))`인 지정 곡 후보의 `spotify_track_id`는 `ID1`이다(표에 없는 서비스의 쌍이 앞에 있어도 된다). `refs`가 `(fake_ref("f123"),)`뿐인 후보는 `spotify_track_id`가 `null`이고 오류가 아니다.
- 두 본문(`keep`, `play`)이 문서의 `200` 스키마에 맞는다(`mismatches`가 빈 목록이다). 두 모양을 섞은 `{"action": "keep", "candidates": []}`와 `candidates`가 빠진 `{"action": "play"}`는 `mismatches`가 어긋난 곳을 알린다.

**TC-6.4.30 — 관문과 출처 확인 (가짜 `service`)**

- 맞는 본문으로: 쿠키 없이 → `401 NOT_AUTHENTICATED`. 허용 목록에서 빠진 사람의 쿠키 → `403 NOT_ALLOWED`. `Origin` 없이(쿠키는 맞다) → `403 ORIGIN_MISMATCH`. `Origin: https://evil.example` → `403 ORIGIN_MISMATCH`.
- 없는 책의 주소도 쿠키 없이 `401`이다(`404`가 아니다).
- **형식이 틀린 본문도 쿠키 없이 `401`이다(`400`이 아니다).** 깨진 JSON(`{not json`)과 타입만 틀린 본문(`{"chapter_no": "1", "first_sentence_idx": 0, "last_sentence_idx": 0, "current_recommendation_id": null}`)을 **둘 다** 보내고, 빈 본문과 빈 객체도 본다. **깨진 JSON을 빼지 않는다.** 타입만 틀린 본문은 본문을 매개변수로 받는 틀린 구현에서도 `401`이 나오므로, 그것만으로는 이 규칙을 확인하지 못한다. 허용 목록에서 빠진 사람의 쿠키로 깨진 JSON을 보내면 `403 NOT_ALLOWED`다.
- 이 모든 경우에 가짜 `service`가 불리지 않는다. "실제 `service`와 가짜 포트"의 앱에서도 본다. 관문에서 거절된 요청 뒤에 세 가짜의 `calls`와 `FakeObjectStorage`의 `calls`가 비어 있다.

**TC-6.4.31 — 문서 (가짜 `service`)**

- `POST /api/books/{book_id}/position`의 문서에서 응답의 상태 코드가 정확히 `200`, `400`, `401`, `403`, `404`, `500`이다. `422`가 없다. 이 경로의 메서드가 `POST` 하나다.
- 오류의 `code`가 `documented_errors`로 읽어 정확히 `{400: {VALIDATION_ERROR}, 401: {NOT_AUTHENTICATED}, 403: {NOT_ALLOWED, ORIGIN_MISMATCH}, 404: {NOT_FOUND}, 500: {INTERNAL_ERROR}}`다.
- `200`의 스키마가 `oneOf`이고 갈래가 정확히 `#/components/schemas/KeepResponse`와 `#/components/schemas/PlayResponse`의 둘이다. `discriminator`의 `propertyName`이 `action`이고 `mapping`이 `keep`을 `KeepResponse`로, `play`를 `PlayResponse`로 보낸다(`tests/test_main_openapi.py`의 `test_bundle_load_success_is_documented_as_a_union_split_by_bundle_type`가 같은 것을 본 방식을 따른다).
- `KeepResponse`의 `properties`가 정확히 `action` 하나이고 `candidates`가 없다. `PlayResponse`의 `properties`가 정확히 `action`, `candidates`다. 두 스키마 모두 모든 필드가 `required`다.
- `PositionCandidate`와 `PositionTrack`의 스키마에서 `properties`의 키가 계약의 필드와 정확히 같고 모두 `required`다. `PositionTrack`의 `audio_url_expires_at`이 `format`이 `date-time`인 문자열이거나 `null`이다.
- 요청 본문이 필수이고, `application/json`의 스키마가 `#/components/schemas/PositionRequest`를 가리키며, `components.schemas`의 그 스키마가 `PositionRequest.model_json_schema()`와 통째로 같다. 네 필드가 `required`이고, 세 정수의 타입이 `integer`이며 `minimum`이 없다.
- 이 step이 더한 여섯 모델(`PositionRequest`, `PositionSegment`, `PositionTrack`, `PositionCandidate`, `KeepResponse`, `PlayResponse`)이 `components.schemas`에 그 이름 그대로 있고, 모듈 경로가 붙은 이름(`app__recommendation__…`)이 없다.
- 이 경로가 `tests/test_main_routes.py`의 `PUBLIC_ROUTES`에 없고, 그 파일의 `STATE_CHANGING_METHODS`에 드는 메서드다. 두 목록의 검사는 아래 "고치는 기존 테스트"가 맡는다.

**TC-6.4.13 — 등록표와 응답 형식 (응답 쪽)**

- `streaming_fields()`가 알려 주는 필드의 이름이 모두 `PositionTrack.model_fields`에 있다. step 4가 `AdminMentionedTrack`에 한 것과 같은 방법으로 본다. 형식 쪽의 이름을 테스트에 다시 적어 견주지 않는다(표를 읽어 견준다).
- 이 검사는 표에 줄을 더하면 실패해야 한다. 검사를 함수로 두고, `add_fake_service(monkeypatch)`로 가짜 서비스를 더한 뒤 그 함수가 `fake_track_id`가 없다고 알리는 것을 본다.
- `recommendations`의 열 쪽은 step 14가 본다.

**조립과 구조 (실제 `service`와 가짜 포트)**

- 범위 (30, 40), `null`로 부르면 `200`이고 `play`이며, 후보가 순서대로 `Song A`(지정 곡, `spotify_track_id`가 `ID1`), `Song C`(지정 곡, `ID2`), `b1`, `a2`, `a1`의 다섯이다. 가짜 저장소가 받은 `save_candidates`의 사용자가 쿠키의 사용자의 ID다.
- 범위 (50, 59) → 본문이 정확히 `{"action": "keep"}`이다.
- `RECOMMENDATION_TOP_K`를 `2`로 두면(`monkeypatch.setenv` 뒤 `get_settings.cache_clear()`) `FakeVectorSearch`가 받은 k가 `2`이고, `DEFAULT_EMBEDDING_MODEL`을 `other4`로 두면 가짜 저장소가 `find_embedding_model_id`에서 받은 이름이 `other4`다. 설정의 두 값이 `service`까지 간다는 것을 본다.
- 한 요청에서 `get_position_service`가 만든 `service`가 받은 세 저장소가 `get_books_repository`, `get_music_repository`, `get_recommendation_repository`의 결과다(덮어쓴 가짜가 불렸다는 것으로 본다).
- `app/recommendation/router.py`의 내용에 `spotify`라는 글자가 없다(소문자로 바꿔 찾는다).
- `app/recommendation/router.py`가 import하는 `app/`의 모듈이 위 "의존 방향"의 것뿐이다(`tests/support/imports.py`의 `imported_modules`). `app.adapters`, `app.spotify`를 import하지 않음을 따로 단언한다.

### 테스트 — `tests/recommendation/test_router_integration.py` (새 파일, `integration`)

실제 데이터베이스를 쓴다. `tests/books/test_router_integration.py`의 `execute`와 `client` fixture의 방식을 따른다(도우미는 import해서 쓴다).

- **상태.** `store_normal_books(clean_db)`와 `store_normal_tracks(clean_db)`로 "정상 상태"를 넣고, 돌려받은 `StoredBooks.scene_ids`와 `StoredTracks.segment_ids`로 장면과 구간의 ID를 안다. 사용자 `reader`와 `other`의 로그인 상태는 위의 `store_normal_logins(clean_db)`로 만들고 돌려받은 쿠키 값을 쓴다. 사용자의 ID는 `READER_ID`, `OTHER_ID`다. **사용자를 이 파일에서 다시 만들지 않는다.** `tests/books/test_router_integration.py`의 `add_login`으로 같은 이메일의 사용자를 따로 넣지 않는다(`users`의 행이 겹친다).
- **선곡 ID.** 선곡 ID와 후보 목록의 ID는 데이터베이스가 만든다(step 14. `app/` 아래에서는 `uuid.uuid4()`를 쓸 수 없다). 테스트는 선곡 ID를 응답에서 읽어 다음 요청에 붙이며, 미리 정한 ID를 저장소나 `service`에 넘겨 기록을 만들지 않는다. "저장소에 없는 선곡 ID"가 필요하면 `uuid.uuid5`처럼 고정한 값을 쓴다.
- **설정.** `DEFAULT_EMBEDDING_MODEL`을 `m4`로, `RECOMMENDATION_TOP_K`를 케이스가 정한 값으로 `monkeypatch.setenv`에 넣고 `get_settings.cache_clear()`를 부른다. `clean_db`가 `DATABASE_URL`을 바꾸며 캐시를 비우므로, 이 값은 `clean_db`를 받은 뒤에 넣는다.
- **음원 저장소.** `tests/support/music.py`의 `FakeObjectStorage`를 `set_object_storage_factory`로 끼운다(`tests/admin/test_router_music_integration.py`의 방식). 이 가짜는 부를 때마다 키와 순번이 든 서로 다른 주소를 돌려준다. testcase.md의 머리가 적은 주소의 모양(`https://signed.example/<키>?sig=<순번>`)은 "키와 순번이 든 주소"의 예이며, 이 가짜의 주소도 같은 구실을 한다.
- **앱.** `500`을 응답으로 보려면 `TestClient(app, raise_server_exceptions=False)`로 만든다.
- **`recommendations`의 행**은 SQL로 읽는다. 열의 이름은 `app/recommendation/models.py`에서 확인한다.
- 책 ID는 `BOOK_A`, `BOOK_B`다. 따로 적지 않으면 `reader`의 쿠키로 `BOOK_A`의 1장에 보낸다.

**TC-6.4.32 — 흐름 (`RECOMMENDATION_TOP_K`는 `2`)**

차례로 여덟 번 보내고, 요청마다 `recommendations`의 행을 본다.

1. 범위 (30, 40), `null` → `play`이고 후보가 넷이다(`Song A`, `Song C`, `b1`, `a2`). 행이 넷 생긴다.
2. 범위 (41, 49), 1번의 첫 후보의 ID → `keep`이고 행이 늘지 않는다.
3. 범위 (45, 55), 1번의 마지막 후보의 ID → `keep`이고 행이 늘지 않는다.
4. 범위 (60, 70), 1번의 첫 후보의 ID → `play`이고 `s3`의 행이 둘 생긴다. `s3`의 벡터와 세 구간의 유사도는 모두 `0`이라 어느 두 구간이 뽑히는지는 구간 ID의 순서에 달렸다. 그래서 후보의 수와 행의 장면만 보고, 어느 구간인지는 단언하지 않는다.
5. `other`의 쿠키로 범위 (30, 40), 1번의 첫 후보의 ID → `play`이고 `other`의 행이 넷 생긴다.
6. 범위 (20, 32), 1번의 첫 후보의 ID → `keep`이다. 이 범위에는 `s1`의 문장 10개와 `s2`의 문장 3개가 걸친다는 전제를 테스트에 적어 둔다.
7. 범위 (10, 20), `null` → `play`이고 `s1`의 행이 둘 생긴다(`a1`, `a2`).
8. 범위 (20, 32), 7번의 첫 후보의 ID → `play`이고 `s2`의 행이 넷 생긴다.

- 끝난 뒤 행은 모두 열여섯이다.
- `play`인 응답마다, 응답의 선곡 ID가 모두 `recommendations.id`에 있고, 그 행들을 `rank_idx`로 정렬한 `id`의 순서가 응답의 후보 순서와 같으며, 행의 장면이 고른 장면(`StoredBooks.scene_ids`)이고 행의 사용자가 그 쿠키의 사용자다. 한 응답의 행은 `candidate_list_id`가 모두 같고, 다른 응답의 것과 다르다.
- 1번의 응답에서 지정 곡 후보의 `track`은 `spotify_track_id`가 `ID1`, `ID2`이고 `audio_url`이 `null`이며, 임베딩 후보의 `audio_url`은 가짜가 준 주소다. `FakeObjectStorage`가 받은 `sign_get_url`은 임베딩 후보의 수만큼이다.
- 1번의 `play` 응답과 2번의 `keep` 응답이 문서의 `200` 스키마에 맞는다(`mismatches`).

**TC-6.4.33 — 문장의 수**

testcase.md는 관문이 보내는 문장을 빼고 센다. 그래서 step 9가 TC-6.2.10을 푼 것과 같은 방법으로, HTTP 요청이 아니라 **경로가 쓰는 것과 같은 방법으로 조립한 `service`**를 비동기 테스트에서 직접 부르며 센다. 테스트의 세션(`db_session_factory`)으로 `BooksRepository`, `MusicRepository`, `RecommendationRepository`를 만들고 `get_position_service(책 저장소, 음악 저장소, 선곡 기록 저장소, FakeObjectStorage())`를 **함수로 불러** `service`를 얻은 뒤, `recorded_statements(db_engine)`으로 `service.notify(...)`가 보낸 문장을 모은다. `recorded_statements`는 테스트 자신의 이벤트 루프에 있는 엔진에만 쓸 수 있으므로 `TestClient`로 띄운 앱에는 쓰지 못한다. 상태는 비동기 도우미(`save_normal_books`, `save_normal_tracks`, step 14의 `add_normal_users`)로 넣고, `notify`에는 `READER_ID`를 넘긴다. `store_normal_logins`와 `tests/books/test_router_integration.py`의 `execute`는 이벤트 루프를 새로 돌리는 동기 함수라 비동기 테스트 안에서 부르지 못한다. 이 테스트에는 로그인 상태가 필요 없다. `get_position_service`가 설정을 읽으므로 `DEFAULT_EMBEDDING_MODEL`과 `RECOMMENDATION_TOP_K`를 넣고 캐시를 비운 뒤에 부른다.

- "정상 상태"에서(`m4`, k는 `10`):
  - 장면이 없는 범위 (50, 59), `null` → 문장이 **정확히 하나**다.
  - 같은 장면의 `keep`(범위 (30, 40)으로 받은 선곡 ID를 붙인 범위 (41, 49)) → **두 문장 이하**이고, 어느 문장에도 `INSERT`가 없다.
  - `null`인 `play`(범위 (10, 20)) → **여섯 문장 이하**이고, `recommendations`에 넣는 문장이 **하나**다.
  - 선곡 ID가 있는 `play`(`s2`에서 받은 ID를 붙인 범위 (10, 20)) → **여섯 문장 이하**다.
- **장면 300개와 구간 2,000개.** `sized_book("big-book", chapter_count=1, scene_count=300)`과 `sized_tracks(track_count=200, segment_count=2000, model=("test-random", 512))`를 더 저장하고, `DEFAULT_EMBEDDING_MODEL`을 `test-random`으로 둔다(`sized_book`의 장면은 `test-random`의 벡터를 가지며, 이 모델은 마이그레이션이 넣어 둔 것이다). 큰 책과 큰 곡은 `tests/support/books.py`의 `save_and_commit`과 `tests/support/music.py`의 `save_tracks_and_commit`으로 넣는다(`save_normal_tracks`는 구간의 `external_id`가 곡에 걸쳐 겹치면 `ValueError`를 올린다). `big-book`의 1장에 범위 (0, 299)를 보내면 장면 300개가 모두 화면에 걸친다.
  - k가 `1`일 때와 `10`일 때의 `null`인 `play`, 선곡 ID가 있는 `play`(문장 하나짜리 다른 범위, 예를 들어 (5, 5)에서 받은 ID), 같은 범위에 방금 받은 ID를 붙인 `keep`을 각각 센다.
  - 종류마다 문장의 수가 "정상 상태"에서 센 수와 **같다.** k가 `1`일 때와 `10`일 때도 같다. 응답의 후보의 수는 k와 같다(후보가 정말 늘었는데 문장이 늘지 않았다는 것을 본다).
- **세는 대상이 비어 있지 않다는 것을 먼저 단언한다**(문장을 하나도 모으지 못하면 이 검사는 언제나 초록이다). `recorded_statements`는 `executemany`를 매개변수 묶음의 수만큼 세므로, 후보마다 한 줄씩 넣는 저장은 이 검사에 걸린다.
- 이 검사가 빨갛고 원인이 앞 step의 저장소나 `service`에 있으면(장면이나 후보마다 문장을 보낸다), 이 step에서 고치지 않고 `blocked`로 적고 멈춘다.

**TC-6.4.34 — 실패와 트랜잭션**

- **서명의 실패.** `FakeObjectStorage(error=ObjectStorageError(...))`를 끼우고 범위 (10, 20), `null` → `500 INTERNAL_ERROR`다. 요청이 끝난 뒤 `recommendations`에 행이 없다. 응답 본문에 가짜가 던진 예외의 문구가 없다(문구에 테스트만 아는 낱말을 넣어 두고 본문에 없는지 본다).
- **R2의 설정이 비어 있는 실제 구현체.** 음원 저장소를 바꿔 끼우지 않은 `create_app()`을 쓴다. 테스트의 설정에서 R2의 네 값이 비어 있다는 전제를 먼저 단언한다(`tests/admin/test_router_music_integration.py`의 같은 테스트의 방식).
  - 범위 (10, 20), `null` → `500 INTERNAL_ERROR`이고 행이 없다. 본문에 설정값의 이름이 든 예외의 문구가 없다.
  - 범위 (50, 59), `null` → `200`이고 `keep`이다.
  - `BOOK_B`의 범위 (0, 10), `null` → `200`이고 `play`이며, 후보가 `Song D`의 지정 곡 하나다(`BOOK_B`의 장면에는 `m4`의 벡터가 없다). 행이 하나 생긴다.
  - 이 테스트는 네트워크에 요청하지 않는다. 빈 설정의 구현체는 요청을 보내지 않고 예외를 던진다.
- **저장의 실패.** `app.dependency_overrides[get_recommendation_repository]`에, 요청의 세션(`DbSession`)을 받아 실제 `RecommendationRepository`를 감싼 객체를 돌려주는 함수를 넣는다. 감싼 객체는 `find_embedding_model_id`와 `find_scene_id`를 실제 저장소에 그대로 넘기고, `save_candidates`는 **실제 저장소의 `save_candidates`를 부른 뒤에** 예외를 던진다. 범위 (30, 40), `null` → `500 INTERNAL_ERROR`이고, 요청이 끝난 뒤 `recommendations`에 행이 **하나도 없다.** 저장을 부른 뒤에 예외를 던져야 "행이 없다"가 요청의 트랜잭션이 되돌려졌다는 뜻이 된다. 음원 저장소는 정상인 가짜다.
- 세 경우의 `500` 본문이 문서의 `500` 스키마에 맞는다.

**TC-6.4.35 — 읽은 위치와 로그 (k는 `10`)**

- 범위 (30, 40), `null`의 `play`와, 그 첫 후보의 ID를 붙인 범위 (41, 49)의 `keep`을 보낸다. 그 뒤 `reading_progress`에 행이 없고, `GET /api/books/book-a`의 `last_position`이 `null`이다.
- 이어서 `PUT /api/books/book-a/last-position`으로 `(1, 30)`을 저장한다(`204`). `recommendations`의 행의 수가 저장하기 전과 같다(다섯).
- 그동안의 로그를 `caplog`으로 모은다(`caplog.set_level(logging.DEBUG)`).
  - 로그에 `s2`의 장면 ID(`StoredBooks.scene_ids["s2"]`의 문자열), `play`, `keep`, 후보의 수(지정 곡 `2`, 임베딩 `3`), `m4`가 있다.
  - 로그에 응답의 `audio_url`이 하나도 없고, 그 주소의 쿼리(`?` 뒤의 글자)가 없으며, 곡의 제목(`Song A`, `Quiet Streets`, `Moonlight Sonata`)과 `ID1`, `ID2`가 없다. 가짜의 주소를 testcase.md의 모양으로 두고 싶으면 `FakeObjectStorage(signed=[...])`에 `?sig=<순번>`이 든 주소를 넣고 `sig=`가 로그에 없는지 본다.

**TC-6.4.36 — 없는 대상과 범위**

차례로 보내고, 요청마다 상태와 `code`를 본다.

- 없는 책에 범위 (30, 20) → `404 NOT_FOUND`.
- 없는 책에 `chapter_no`가 `"1"`인 본문 → `400 VALIDATION_ERROR`.
- `BOOK_A`에 `chapter_no`가 `3`, `0`, `-1`, `2147483648`, `9223372036854775808`인 본문(범위는 (10, 20)) → 다섯 번 모두 `404 NOT_FOUND`.
- 1장에 범위 (90, 100), (30, 20), (0, 9223372036854775808) → 세 번 모두 `400 VALIDATION_ERROR`이고 `detail`이 `field`가 `last_sentence_idx`인 항목 하나다.
- 2장에 범위 (90, 110) → `400 VALIDATION_ERROR`이고 `detail`이 `field`가 `first_sentence_idx`인 항목 하나다.
- 범위 위반의 `400`은 본문의 모양이 형식 검사의 `400`과 같다. 둘째 요청의 응답과 견주어 본문의 키, `code`, `message`가 같고 `detail`의 항목의 키가 같은지 보고, 문서에 실린 `400`의 스키마에도 맞는지 본다(`conforms_to_documented_error`).
- U+0000이 든 `book_id`(주소에 `%00`)에 맞는 본문 → `404`다.
- 어느 요청도 `500`이 아니고, 모든 요청 뒤에 `recommendations`에 행이 없다. `FakeObjectStorage`의 `calls`가 비어 있다.

### 고치는 기존 테스트

Epic 문서의 목록에 있는 것만, 아래만큼만 고친다.

- `tests/test_main_routes.py`
  - `EXPECTED_ROUTES`에 `("POST", "/api/books/{book_id}/position")`을 더한다. **`PUBLIC_ROUTES`는 고치지 않는다.** 그래야 "공개 경로가 아닌 경로는 모두 로그인을 요구한다"와 "상태를 바꾸는 경로는 모두 출처를 확인한다"의 두 검사가 이 경로를 저절로 본다.
  - `test_origin_check_detector_reports_routes_without_origin_check`가 보고된 경로의 집합을 정확히 견준다. 그 집합에 `("POST", "/api/books/{book_id}/position")`을 더하고, `statuses.pop(("POST", "/api/books/{book_id}/position")) == 401` 한 줄을 더한다(출처 확인이 없어도 관문에서 `401`이다). 주석도 지금의 사실에 맞춘다.
- `tests/test_main_openapi.py`: `EXPECTED_ERRORS`에 아래를 더한다.

  ```python
  ("POST", "/api/books/{book_id}/position"): {
      **USER_GATE_ERRORS,
      400: {"VALIDATION_ERROR"},
      403: {"NOT_ALLOWED", "ORIGIN_MISMATCH"},
      404: {"NOT_FOUND"},
  },
  ```

- `tests/admin/test_tracks_router.py`의 경로 목록은 공개 경로를 견주는 것이라 고칠 것이 없다. 깨지면 `PUBLIC_ROUTES`를 건드린 것이다.
- 한 모듈이 import하는 `app/`의 모듈을 고정한 테스트는 이 step에서 고칠 것이 없다. 이 step은 앞 Epic의 모듈에 import를 더하지 않는다.
- 이 밖의 앞 Epic의 테스트를 고쳐야 통과한다면 `blocked`로 적고 멈춘다.

## Acceptance Criteria

```bash
uv run pytest tests/recommendation/test_router.py tests/recommendation/test_router_integration.py -v
uv run pytest tests/recommendation tests/core/test_streaming.py tests/core/test_json_body.py tests/core/test_security.py tests/support/test_openapi.py tests/support/test_recommendation.py tests/test_main_routes.py tests/test_main_openapi.py tests/admin/test_tracks_router.py -v
git diff --exit-code HEAD -- app/recommendation/service.py app/recommendation/scene_choice.py app/recommendation/repository.py app/recommendation/models.py app/books/ app/music/ app/core/ app/adapters/ tests/recommendation/test_service_keep.py tests/recommendation/test_service_play.py tests/admin/test_tracks_router.py
scripts/check.sh
```

셋째 줄은 step을 커밋하기 전의 작업 트리에서, 이 step이 고치면 안 되는 파일이 바뀌지 않았는지 본다.

**반증 조건** — 아래의 틀린 구현으로도 초록이면 그 테스트가 틀린 것이다.

- 문자열 `"1"`이나 `true`를 정수로 받아도, `1.5`를 받아도 초록이면 TC-6.4.28이 틀렸다.
- `current_recommendation_id`에 기본값 `None`을 두어 빠진 본문을 `null`로 받아도 초록이면 TC-6.4.28이 틀렸다.
- `current_recommendation_id`를 문자열로 받아, UUID가 아닌 `"abc"`를 `service`에 넘기거나 "없는 기록"으로 다뤄 `200`을 내도 초록이면 TC-6.4.28이 틀렸다.
- 요청 형식에 "1 이상"의 제약을 걸어 `chapter_no`가 `0`이나 `-1`인 요청을 `400`으로 끝내도 초록이면 TC-6.4.28이 틀렸다(그 값이 가짜 `service`에 닿아야 한다).
- 형식이 틀린 본문에 `422`로 응답해도, 가짜 `service`에 다른 사용자의 ID(본문이나 주소에서 읽은 값)가 넘어가도 초록이면 TC-6.4.28이 틀렸다.
- `keep`의 본문에 `candidates`를 담아도(빈 목록이든 `null`이든) 초록이면 TC-6.4.29가 틀렸다(본문을 통째로 견준다).
- `null`인 필드를 응답에서 빼도, `track`에 계약에 없는 필드(`refs`, `track_id`, `fake_track_id`)를 더해도 초록이면 TC-6.4.29가 틀렸다(키의 집합을 정확히 견준다).
- 후보의 순서를 바꿔도, `audio_url`의 쿼리를 떼거나 주소를 고쳐도 초록이면 TC-6.4.29가 틀렸다.
- `audio_url_expires_at`을 `+00:00`으로 끝나는 표기나 마이크로초가 붙은 표기, 시간대를 바꾸지 않은 값으로 내도 초록이면 TC-6.4.29가 틀렸다.
- 쌍의 첫 값만 꺼내 `spotify_track_id`에 `f123`을 담아도, 표에 없는 서비스의 쌍에서 오류를 내도 초록이면 TC-6.4.29가 틀렸다.
- 기대하는 JSON을 응답 형식이나 `fields_from_refs`로 만들어 견주었다면 TC-6.4.29는 아무것도 확인하지 못한다. 기대값은 글자 그대로 적는다.
- 쿠키 없이 깨진 JSON(`{not json`)을 보냈을 때 `400`이 나가도 초록이면 TC-6.4.30이 틀렸다. 본문을 경로 함수의 매개변수로 직접 받으면 이렇게 된다.
- 관문보다 본문이 먼저인지를 **타입만 틀린 본문으로만 시험해도 초록이면 TC-6.4.30이 틀렸다.** 그 본문은 틀린 구현에서도 `401`이다.
- 라우터에서 관문을 빼도, 출처 확인을 거치지 않게 해도 초록이면 TC-6.4.30과 `tests/test_main_routes.py`가 틀렸다. `PUBLIC_ROUTES`에 이 경로를 넣어야 통과한다면 구현이 틀린 것이다.
- 두 응답을 한 모델로 합쳐 `candidates`를 선택 필드로 실어도 초록이면 TC-6.4.31이 틀렸다(`200`이 `oneOf`의 두 갈래이고 `KeepResponse`의 `properties`가 `action` 하나다).
- 판별 필드를 적지 않아 `200`이 `anyOf`로 실려도, 문서에서 오류가 하나라도 빠져도(`ORIGIN_MISMATCH`, `404`, `400`), `422`가 남아도 초록이면 TC-6.4.31이 틀렸다.
- 요청 본문의 스키마가 `PositionRequest`와 달라도, `current_recommendation_id`가 `required`에 없어도 초록이면 TC-6.4.31이 틀렸다.
- 등록표에 줄을 더했는데 `PositionTrack`에 그 필드가 없어도 초록이면 TC-6.4.13이 틀렸다(`add_fake_service` 뒤에 검사가 실패하는 것을 본다). 형식의 필드 이름을 테스트에 적어 놓고 견주면 표가 늘어도 초록이다.
- `get_position_service`가 `top_k`나 모델의 이름을 설정이 아닌 고정한 값으로 넘겨도 초록이면 조립의 테스트가 틀렸다.
- `keep`에서 기록을 남겨도(2번, 3번, 6번 뒤에 행이 는다) 초록이면 TC-6.4.32가 틀렸다.
- 다른 사용자의 선곡 ID로 `keep`을 내도 초록이면 TC-6.4.32가 틀렸다(5번).
- 두 장면이 걸친 화면에서 언급된 곡이 있는 `s2`가 아니라 문장이 많은 `s1`을 골라도 초록이면 TC-6.4.32가 틀렸다(6번이 `keep`이고 8번의 행이 `s2`의 것이다).
- 지정 곡을 k에 세어 1번의 후보가 둘이어도, 응답의 순서와 `rank_idx`의 순서가 달라도 초록이면 TC-6.4.32가 틀렸다.
- 장면마다 언급된 곡이나 벡터를 따로 읽어 문장이 장면의 수만큼 늘어도, 후보마다 `INSERT`를 보내 문장이 k만큼 늘어도 초록이면 TC-6.4.33이 틀렸다(장면 300개가 걸친 범위와 k `10`에서 센다).
- 문장을 하나도 모으지 못했는데 초록이면 TC-6.4.33이 틀렸다.
- 서명에 실패한 요청이 후보의 일부를 기록에 남겨도, 저장이 실패한 요청의 행이 남아도(저장소나 경로가 커밋한다) 초록이면 TC-6.4.34가 틀렸다. 감싼 저장소가 실제 저장을 부르기 전에 예외를 던지면 이 검사는 아무것도 확인하지 못한다.
- R2의 설정이 비어 있을 때 `keep`이나 지정 곡 후보만의 `play`까지 `500`이 되어도 초록이면 TC-6.4.34가 틀렸다. 거꾸로 서명이 필요한 요청이 빈 후보나 `audio_url`이 `null`인 후보로 `200`이 되어도 틀렸다.
- `500`의 본문에 예외의 문구가 실려도 초록이면 TC-6.4.34가 틀렸다.
- 위치 알림이 `reading_progress`에 행을 넣어도, 읽은 위치의 저장이 `recommendations`에 행을 넣어도 초록이면 TC-6.4.35가 틀렸다.
- 로그에 서명된 주소나 곡의 제목이 남아도 초록이면 TC-6.4.35가 틀렸다. 거꾸로 장면의 ID, 응답의 종류, 후보의 수, 모델의 이름 가운데 하나가 없어도 초록이면 틀렸다.
- 범위를 책보다 먼저 검사해 없는 책의 (30, 20)에 `400`을 내도, 없는 챕터를 `400`으로 응답해도, `2147483648`이나 `9223372036854775808`에서 데이터베이스의 오류로 `500`이 나가도 초록이면 TC-6.4.36이 틀렸다.
- 범위 위반의 `400`이 형식 검사의 `400`과 다른 모양이어도, (30, 20)의 `detail`이 `first_sentence_idx`의 항목이거나 항목이 둘이어도 초록이면 TC-6.4.36이 틀렸다.
- `app/recommendation/router.py`에 `spotify_track_id`나 `Spotify`라는 글자를 적어도 초록이면 구조의 테스트가 틀렸다.

## 검증 절차

1. 위 AC 커맨드를 실행한다.
2. 아키텍처 체크리스트를 확인한다:
   - `docs/ARCHITECTURE.md` 8절의 코드 구조와 의존 방향을 따르는가?
   - `docs/ADR.md`의 기술 스택을 벗어나지 않았는가?
   - `docs/DEVELOPMENT.md`의 "반드시 지킬 규칙"을 위반하지 않았는가?
3. 결과에 따라 `phases/6-position/index.json`의 해당 step을 업데이트한다:
   - 성공 → `"status": "completed"`, `"summary": "산출물 한 줄 요약"` (`app/recommendation/schemas.py`의 모델 여섯과 `PositionResponse`의 이름, `POST /api/books/{book_id}/position`의 경로 함수와 `get_position_service`가 받는 의존성과 읽는 설정, `app/main.py`에 등록한 자리, `tests/support/openapi.py`가 새로 아는 `format: uuid`와 `enum`, `tests/support/recommendation.py`에 더한 `store_normal_logins`, 새 테스트 파일 둘과 그 안의 "가짜 `service`"와 `recommendations`의 행을 읽는 도우미의 이름, `tests/test_main_routes.py`와 `tests/test_main_openapi.py`에 더한 줄, 문장의 수를 `service`를 직접 불러 센 방법과 센 수를 적는다. README의 step과 Spotify 연결의 step이 이 도우미를 가져다 쓴다)
   - 수정 3회 시도 후에도 실패 → `"status": "error"`, `"error_message": "구체적 에러 내용"`
   - 사용자 개입 필요 (API 키, 외부 인증, 수동 설정 등) → `"status": "blocked"`, `"blocked_reason": "구체적 사유"` 후 즉시 중단

## 금지사항

- 본문을 경로 함수의 매개변수로 직접 선언하지 마라(`body: PositionRequest`, `Body(...)`). 이유: FastAPI가 관문보다 먼저 본문을 해석해, 로그인하지 않은 요청의 깨진 JSON에 `400`이 나간다(ADR-076).
- `PUBLIC_ROUTES`에 이 경로를 더하지 마라. 이유: 새 경로를 관문 없이 열지 않는다.
- 요청 형식의 정수에 범위의 제약을 걸지 마라. `current_recommendation_id`에 기본값을 두지 마라. 이유: 없는 챕터는 `404`이고, 빠진 필드를 `null`로 받으면 프론트엔드의 실수가 새 후보 목록으로 조용히 바뀐다(ADR-072, E6 S6.4 "못 박을 것").
- 두 응답을 한 모델로 합치거나 `keep`에 `candidates`를 담지 마라. 이유: 프론트엔드가 문서에서 만든 타입으로 `action`을 보고 갈래를 가른다(ADR-052, API.md 4.7절).
- 응답의 필드를 계약에 없는 이름으로 더하거나, 값이 없는 필드를 빼지 마라. 이유: 계약은 API.md 4.7절이다.
- `app/recommendation/router.py`에 `spotify`라는 낱말을 적지 마라(주석과 독스트링도 같다). `refs`에서 서비스의 이름으로 쌍을 직접 찾지 마라. 이유: 서비스의 필드 이름은 등록표와 `schemas`, `models` 파일에만 적는다(ADR-075).
- 경로 함수에서 책을 찾거나, 범위를 검사하거나, 장면을 고르거나, 저장소와 음원 저장소를 직접 부르지 마라. 이유: 규칙은 `service`에 있고, 경로는 형식과 사용자를 넘기고 결과를 옮기기만 한다.
- 경로나 의존성 함수에서 커밋하거나 세션을 새로 열지 마라. 이유: 트랜잭션의 끝은 요청의 세션이 정하며, 실패한 요청은 선곡 기록을 하나도 남기지 않아야 한다(ADR-072).
- `service`가 올린 예외를 경로에서 잡아 `200`이나 다른 오류로 바꾸지 마라. 이유: 서명의 실패와 등록되지 않은 모델은 `500`으로 드러나야 한다(ADR-072).
- 범위 위반의 `400`과 `500`을 `raises`나 `responses`로 문서에 또 적지 마라. 이유: 이미 실리는 응답이며, 겹치면 문서를 만드는 코드가 실패한다.
- `app/recommendation/service.py`, `scene_choice.py`, `repository.py`, `models.py`, `app/books/`, `app/music/`, `app/core/`, `app/adapters/`를 고치지 마라. 이유: 앞 step이 끝낸 층이다. 고쳐야 통과한다면 `blocked`로 멈춘다.
- 읽은 위치를 저장하거나 읽는 코드를 이 경로에 더하지 마라. 이유: 위치 알림은 읽은 위치를 저장하지 않는다(ADR-072).
- 재생 이벤트, 좋아요, 연결 여부의 경로나 필드를 더하지 마라. 이유: 이 Epic의 범위 밖이다. `liked`는 언제나 `false`다.
- `docs/` 아래의 문서를 고치지 마라. 이유: 계약은 이 phase 전에 확정됐다. 문서와 구현이 어긋나 보이면 `blocked`로 멈춘다.
- TC-6.4.37(`manual`)을 이 step에서 수행하거나 자동 테스트로 옮기지 마라. 이유: 사람이 실제 R2와 예시 묶음으로 보는 항목이다.
- Spotify 트랙 ID를 지어내지 마라. 테스트의 값은 `tests/support/streaming.py`의 `ID1`과 `ID2`만 쓰고, 그 값을 다른 파일에 다시 적지 마라. 이유: 지어낸 ID가 다른 곡을 가리킬 수 있다(D-68).
- 실제 Cloudflare 계정 ID, R2 토큰의 값을 코드, 테스트, 주석, `index.json`의 summary에 적지 마라. 예시에는 `0123456789abcdef0123456789abcdef`를 쓴다. 이유: 이 레포는 공개다.
- 테스트에서 R2, Spotify, 그 밖의 네트워크에 요청하지 마라. 이유: 검사는 자격 증명이 없는 CI에서 돈다(ADR-064).
- 기존 테스트의 기대값을 바꾸지 마라. `tests/support/test_openapi.py`의 있는 단언과 `tests/support/recommendation.py`에 이미 있는 상수, 가짜, 도우미의 값과 동작을 고치지 마라. 이유: 고치는 것은 위에 적은 목록의 줄뿐이고, 도우미에는 더하기만 한다. 앞 step의 테스트가 그것에 기댄다.
- 통합 테스트에서 사용자를 다시 만들지 마라(`add_login`이나 SQL로 `users`에 따로 넣지 마라). 이유: "정상 상태"의 사용자는 step 14의 `add_normal_users`가 넣으며, 가짜를 쓰는 테스트와 같은 ID를 써야 한다.
- `app/` 아래에서 `uuid.uuid4()`, `secrets`, `random`으로 ID를 만들지 마라. `tests/core/test_security.py`를 고치지 마라. 테스트가 선곡 ID를 미리 정해 저장소에 넘기는 길을 만들지 마라. 이유: 선곡 ID와 후보 목록의 ID는 데이터베이스가 만든다(step 14).
- 테스트를 구현에 맞춰 느슨하게 고치지 마라(예: 본문을 통째로 견주던 것을 "`action`이 있다"로). 이유: testcase.md의 합격 기준이 기준이다. 합격 기준과 규격이 서로 어긋나 보이면 `blocked`로 적고 멈춘다.
- 기존 테스트를 깨뜨리지 마라
- `MANUAL.md`의 항목을 체크하지 마라. 이유: 그 항목은 사람이 직접 본 것만 체크한다.
