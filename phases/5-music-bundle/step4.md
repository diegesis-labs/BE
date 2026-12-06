# Step 4: storage-adapter

## 읽어야 할 파일

먼저 아래 파일들을 읽고 이 step의 근거와 설계 의도를 파악하라:

- `docs/backlog/epic-5/E5-music-bundle.md` — "못 박을 것 (Epic 전역)", S5.2 전체
- `docs/backlog/epic-5/testcase.md` — 문서 머리, S5.2의 머리말, TC-5.2.2 ~ TC-5.2.10
- `docs/API.md` 4.7절 — `audio_url`의 형태와 예시
- `docs/INFRA.md` 3.3절 — 버킷, 토큰, 접속 주소
- `docs/ADR.md` — **ADR-062**(키, 서명하는 도구, 주소의 형태), **ADR-064**, **ADR-065**(목록 요청으로 확인)
- `app/core/ports.py`의 `ObjectStorage`, `SignedUrl`, `ObjectStorageError` — step 1
- `app/core/storage.py` — step 1의 `set_object_storage_factory`, `get_object_storage`
- `app/core/config.py` — step 3이 더한 `r2_*`, `audio_url_ttl_seconds`
- `app/adapters/bundle.py`의 `from_settings`, `app/main.py` — 어댑터를 설정에서 만들고 앱에 잇는 방식
- `tests/infra/test_dependencies.py` — `test_only_bundle_adapter_imports_pyarrow`와 그 도우미
- `tests/infra/test_compose_smoke.py` — compose 스모크

이전 step에서 만들어진 코드를 꼼꼼히 읽고, 설계 의도를 이해한 뒤 작업하라.

## 작업

Cloudflare R2와 통신하는 어댑터를 만들고 앱에 잇는다. R2는 S3 호환 API를 내주므로 boto3의 S3 클라이언트를 쓴다(ADR-062).

### 의존성

`uv add boto3`로 실행 의존성에 넣는다. boto3는 타입 정보를 싣고 있지 않으므로, pyright가 통과하도록 **개발 의존성으로 타입 스텁을 더하거나(`boto3-stubs[s3]`), 어댑터 안에 쓰는 메서드만 적은 작은 `Protocol`을 두어 클라이언트를 그 타입으로 다룬다.** 어느 쪽이든 pyright의 설정을 프로젝트 전체에서 느슨하게 만들지 않는다.

### `app/adapters/storage.py`

```python
AUDIO_PREFIX = "audio/"

class R2ObjectStorage:
    def __init__(
        self,
        *,
        account_id: str,
        bucket: str,
        access_key_id: str,
        secret_access_key: str,
        ttl_seconds: int,
        client: <S3 클라이언트> | None = None,       # 테스트가 가짜를 넣는다. 없으면 직접 만든다
        now: Callable[[], datetime] = <UTC 현재 시각>,
    ) -> None: ...
    def sign_get_url(self, key: str) -> SignedUrl: ...
    def find_missing_keys(self, keys: Sequence[str]) -> list[str]: ...

class UnconfiguredObjectStorage:
    def __init__(self, missing: Sequence[str]) -> None: ...   # 비어 있는 설정값의 이름
    def sign_get_url(self, key: str) -> SignedUrl: ...        # 언제나 ObjectStorageError
    def find_missing_keys(self, keys: Sequence[str]) -> list[str]: ...   # 언제나 ObjectStorageError

def object_storage_from_settings(settings: Settings) -> ObjectStorage: ...
```

못 박을 것:

- **주소의 형태.** 서명된 주소는 `https://<계정 ID>.r2.cloudflarestorage.com/<버킷 이름>/<키>?<서명 쿼리>`다. 접속 주소(`endpoint_url`)는 `https://<계정 ID>.r2.cloudflarestorage.com`이고, **버킷 이름을 호스트가 아니라 경로에 넣는 형태(path-style)를 클라이언트 설정에 명시한다.** 라이브러리의 기본값에 맡기지 않는다. 프론트엔드의 콘텐츠 보안 정책이 이 호스트를 허용해 두었기 때문이다. 서명은 SigV4(`AWS4-HMAC-SHA256`)이고 리전은 `auto`다.
- **서명은 계산만 한다.** `sign_get_url`은 네트워크에 요청하지 않는다. 객체를 받는(`get_object`) `GET`용 주소만 만든다. 올리거나 지우는 주소를 만드는 코드를 두지 않는다.
- **만료.** 서명 쿼리의 유효 시간(`X-Amz-Expires`)은 `ttl_seconds`이고, `SignedUrl.expires_at`은 `now()`에 `ttl_seconds`를 더한 UTC 시각이다.
- **없는 키 찾기.** 버킷의 `audio/` 아래의 키 목록을 **끝까지** 받아(목록 요청, 한 번에 1,000개, 이어받기 값으로 다음 쪽) 받은 키와 견준다. 첫 쪽만 보면 음원이 1,000개를 넘을 때 있는 음원을 없다고 답한다. 받은 키 가운데 `audio/`로 시작하지 않는 키는 없는 것으로 답한다. 받은 키가 비어 있으면 요청하지 않고 빈 목록을 돌려준다. 돌려주는 순서는 받은 순서다(ADR-065).
- **버킷에 쓰지 않는다.** 어댑터가 저장소에 하는 요청은 목록을 받는 것뿐이다. 객체를 올리거나, 지우거나, 덮어쓰는 호출을 이 파일에 두지 않는다. 백엔드의 토큰은 읽기 전용이고 로컬과 운영이 같은 버킷을 쓴다(ADR-064).
- **실패.** 연결 오류, 시간 초과, 권한 없음, 버킷 없음, 해석할 수 없는 응답은 모두 `ObjectStorageError`로 바꿔 던진다(원래 예외를 원인으로 잇는다). boto3와 botocore의 예외가 그대로 나가면 안 되고, 빈 목록으로 바꿔도 안 된다. 둘째 쪽에서 실패해도 같다.
- **시간 제한.** 클라이언트에 연결과 응답의 시간 제한을 명시한다(각각 몇 초 단위). 저장소가 답하지 않을 때 적재 요청이 끝없이 기다리면 안 된다. 재시도의 횟수도 정해 둔다.
- **설정이 비어 있을 때.** `object_storage_from_settings`는 네 값(`r2_account_id`, `r2_bucket`, `r2_access_key_id`, `r2_secret_access_key`)이 모두 있으면 `R2ObjectStorage`를, 하나라도 비어 있으면 `UnconfiguredObjectStorage`를 돌려준다. 만드는 일 자체는 실패하지 않는다. `UnconfiguredObjectStorage`는 두 기능 모두에서 `ObjectStorageError`를 던지고, **비어 있는 설정값의 이름**(`R2_ACCOUNT_ID` 같은 환경변수 이름)을 로그에 남긴다. 값은 남기지 않는다.
- **로그.** 액세스 키 ID, 비밀값, 서명된 주소의 쿼리를 로그에 남기지 않는다.
- `app/` 안에서 boto3와 botocore를 import하는 파일은 이 파일뿐이다.

### `app/main.py`

`create_app()`에서 `set_object_storage_factory(app, object_storage_from_settings)`를 부른다. `create_app()`은 지금처럼 설정을 읽지 않는다.

### 테스트

테스트를 먼저 쓴다.

- `tests/adapters/test_storage.py` — TC-5.2.2부터 TC-5.2.8까지. 가짜 클라이언트는 받은 호출과 인자를 기록하고, 정해 둔 응답이나 예외를 돌려준다. TC-5.2.2와 TC-5.2.3의 서명은 **실제 boto3로** 계산하되 소켓을 여는 함수(`socket.socket.connect` 등)를 부르면 실패하는 것으로 바꾼다. 계정 ID는 `0123456789abcdef0123456789abcdef`, 키와 비밀값은 테스트용 가짜 문자열을 쓴다. TC-5.2.6의 예외는 botocore의 실제 예외 클래스로 만든다.
- `tests/test_main.py` — TC-5.2.9. R2 값 없이 만든 앱이 `GET /api/health`에 `200`을 준다.
- `tests/infra/test_dependencies.py` — TC-5.2.10. boto3가 실행 의존성이고, `app/` 아래에서 `boto3`나 `botocore`를 import하는 파일이 `app/adapters/storage.py`뿐이다. 그 파일에 `put_object`, `delete_object`, `delete_objects`, `upload_file`, `upload_fileobj`, `copy_object`, `generate_presigned_post` 같은 쓰기 호출의 이름이 없는지도 본다.

## Acceptance Criteria

```bash
uv run pytest tests/adapters/test_storage.py tests/test_main.py tests/infra/test_dependencies.py -v
scripts/check.sh
```

**반증 조건** — 아래의 틀린 구현으로도 초록이면 그 테스트가 틀린 것이다.

- path-style을 명시하지 않아 호스트가 `diegesis-music.0123….r2.cloudflarestorage.com`이 되어도 초록이면 TC-5.2.2가 틀렸다(호스트와 경로를 정확히 견준다).
- `expires_at`을 현재 시각 그대로 돌려주거나 `ttl_seconds`를 무시해도 초록이면 TC-5.2.2가 틀렸다(유효 시간을 `3600`이 아닌 값으로도 본다).
- 서명하면서 저장소에 요청해도(`head_object` 등) 초록이면 TC-5.2.3이 틀렸다.
- 목록의 첫 쪽만 봐도 초록이면 TC-5.2.4가 틀렸다(셋째 쪽에만 있는 키가 "있음"이어야 한다).
- 접두 없이 버킷 전체를 읽어도 초록이면 TC-5.2.4가 틀렸다(요청의 접두를 본다).
- `audio/track_a.mp3`가 목록에 있을 때 `track_a.mp3`나 `other/track_a.mp3`를 있다고 답해도 초록이면 TC-5.2.5가 틀렸다.
- 연결 오류를 잡아 빈 목록(모두 있음)이나 받은 키 전체(모두 없음)를 돌려줘도 초록이면 TC-5.2.6이 틀렸다.
- 설정이 비어 있을 때 `object_storage_from_settings`가 예외를 던지거나, 구현체가 빈 주소를 돌려줘도 초록이면 TC-5.2.8이 틀렸다(네 값을 하나씩 비운 경우를 모두 본다).
- R2 값이 없으면 `create_app()`이나 헬스체크가 실패해도 초록이면 TC-5.2.9가 틀렸다.
- `app/admin/`의 파일이 boto3를 import해도 초록이면 TC-5.2.10이 틀렸다.

## 검증 절차

1. 위 AC 커맨드를 실행한다.
2. 아키텍처 체크리스트를 확인한다:
   - `docs/ARCHITECTURE.md` 8절의 코드 구조와 의존 방향을 따르는가?
   - `docs/ADR.md`의 기술 스택을 벗어나지 않았는가?
   - `docs/DEVELOPMENT.md`의 "반드시 지킬 규칙"을 위반하지 않았는가?
3. 결과에 따라 `phases/5-music-bundle/index.json`의 해당 step을 업데이트한다:
   - 성공 → `"status": "completed"`, `"summary": "산출물 한 줄 요약"` (두 클래스와 `object_storage_from_settings`의 시그니처, boto3의 타입을 다룬 방법(스텁인지 Protocol인지), 시간 제한과 재시도의 값, 가짜 클라이언트가 있는 곳을 적는다)
   - 수정 3회 시도 후에도 실패 → `"status": "error"`, `"error_message": "구체적 에러 내용"`
   - 사용자 개입 필요 (API 키, 외부 인증, 수동 설정 등) → `"status": "blocked"`, `"blocked_reason": "구체적 사유"` 후 즉시 중단

## 금지사항

- 로컬 폴더에서 음원을 읽는 어댑터나 `/api/dev/audio` 같은 경로를 만들지 마라. 이유: 로컬에서도 R2의 버킷을 읽는다(ADR-064).
- 객체를 하나씩 확인하는 요청(`head_object`)으로 음원이 있는지 확인하지 마라. 이유: 곡의 수만큼 요청하게 된다. 목록 요청으로 확인하기로 했다(ADR-065).
- 테스트에서 실제 R2에 요청하지 마라. `.env.local`의 값을 읽지 마라. 이유: 검사는 토큰이 없는 CI에서 돈다.
- `app/admin/`의 service나 경로에서 이 어댑터를 쓰게 고치지 마라. 이유: 이후 step의 일이다.
- 서명된 주소를 담아 두는 캐시를 만들지 마라. 이유: 주소는 요청할 때마다 새로 만든다(ADR-063).
- pyright나 ruff의 설정을 프로젝트 전체에서 느슨하게 고치지 마라. 이유: boto3 하나 때문에 다른 코드의 검사가 약해진다.
- 실제 Cloudflare 계정 ID, R2 토큰의 값을 코드, 테스트, 주석, `index.json`의 summary에 적지 마라. 예시에는 `0123456789abcdef0123456789abcdef`를 쓴다. 이유: 이 레포는 공개다.
- 테스트에서 R2나 다른 네트워크에 요청하지 마라. 이유: 검사는 토큰이 없는 CI에서 돈다(ADR-064).
- 테스트를 구현에 맞춰 느슨하게 고치지 마라(예: "오류 하나"를 "오류가 하나 이상"으로). 이유: testcase.md의 합격 기준이 기준이다. 합격 기준과 규격이 서로 어긋나 보이면 `blocked`로 적고 멈춘다.
- 기존 테스트를 깨뜨리지 마라
- `MANUAL.md`의 항목을 체크하지 마라. 이유: 그 항목은 사람이 직접 본 것만 체크한다.
