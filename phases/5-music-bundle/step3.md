# Step 3: storage-settings

## 읽어야 할 파일

먼저 아래 파일들을 읽고 이 step의 근거와 설계 의도를 파악하라:

- `docs/backlog/epic-5/E5-music-bundle.md` — S5.2의 T5.2.2와 T5.2.4, "못 박을 것"의 설정과 `prod_env.py` 항목, S5.4의 `MUSIC_BUNDLE_SCHEMA_VERSION_NO` 항목
- `docs/backlog/epic-5/testcase.md` — TC-5.2.1, TC-5.2.11, TC-5.2.12, TC-5.4.21의 설정 부분(첫 문장)
- `docs/ADR.md` — **ADR-049**(받는 규격 버전 번호), **ADR-064**(R2 값이 비어 있을 때)
- `app/core/config.py`, `tests/core/test_config.py`, `tests/support/settings.py` — 설정 클래스와 그 테스트, `GOOGLE_CLIENT_SECRET`을 `SecretStr`로 둔 방식, `BOOK_BUNDLE_SCHEMA_VERSION_NO`
- `scripts/prod_env.py`의 `REQUIRED_KEYS`와 그것을 쓰는 검사, `tests/infra/test_prod_env.py`
- `compose.yaml`, `tests/infra/test_compose.py`
- `.env.example`

이전 step에서 만들어진 코드를 꼼꼼히 읽고, 설계 의도를 이해한 뒤 작업하라.

## 작업

음원 저장소의 설정값과 음악 묶음의 받는 규격 버전 번호를 설정 클래스에 더하고, 운영에 값을 반영하는 스크립트와 compose가 그 값을 다루게 한다. 값의 이름, 뜻, 기본값은 `docs/CONFIGURATION.md` 3.5절과 3.6절에 있다(이 프롬프트에 주입되어 있다).

### `app/core/config.py`

| 필드 | 환경변수 | 타입과 기본값 |
| --- | --- | --- |
| `r2_account_id` | `R2_ACCOUNT_ID` | `str`, 기본값 `""` |
| `r2_bucket` | `R2_BUCKET` | `str`, 기본값 `""` |
| `r2_access_key_id` | `R2_ACCESS_KEY_ID` | `str`, 기본값 `""` |
| `r2_secret_access_key` | `R2_SECRET_ACCESS_KEY` | `SecretStr`, 기본값 빈 값 |
| `audio_url_ttl_seconds` | `AUDIO_URL_TTL_SECONDS` | `int`, 1 이상 604800 이하, 기본값 `3600` |
| `music_bundle_schema_version_no` | `MUSIC_BUNDLE_SCHEMA_VERSION_NO` | `int`, 1 이상, 기본값 `1` |

- R2의 네 값이 없어도 설정이 만들어진다. 서버는 이 값 없이도 시작해야 한다(ADR-064).
- 범위를 벗어난 `AUDIO_URL_TTL_SECONDS`(`0`, `-1`, `604801`)와 `MUSIC_BUNDLE_SCHEMA_VERSION_NO`(`0`)는 설정을 만들 때 검증 오류가 난다.
- 설정 객체를 문자열로 바꿔도 `R2_SECRET_ACCESS_KEY`의 값이 드러나지 않는다.

`.env.example`에 이 여섯 값이 CONFIGURATION.md의 규칙대로 들어 있는지 확인하고, 빠진 것이 있으면 더한다(실제 값은 적지 않는다).

### `scripts/prod_env.py`

`.env.prod`에 `R2_ACCOUNT_ID`, `R2_BUCKET`, `R2_ACCESS_KEY_ID`, `R2_SECRET_ACCESS_KEY` 가운데 하나라도 없거나 빈 값이면, 틀린 키의 이름을 보여 주고 0이 아닌 종료 코드로 끝낸다. **운영의 리소스를 바꾸는 명령을 하나도 실행하기 전에** 멈춘다.

- `REQUIRED_KEYS`는 설정 클래스에서 기본값이 없는 필드로 만들어지는데, 이 네 값은 설정 클래스에서 필수가 아니다. 그래서 스크립트에 이름을 따로 적은 목록을 두고 기존의 필수 검사와 함께 검사한다.
- 기존의 검사는 "키가 없다"만 본다. 이 네 값은 **빈 값도** 거부한다.
- 출력에 값(특히 비밀값)을 찍지 않는다. 이름만 찍는다.

### `compose.yaml`

`api` 서비스의 `environment`에 `R2_ACCOUNT_ID`, `R2_BUCKET`, `R2_ACCESS_KEY_ID`, `R2_SECRET_ACCESS_KEY`, `AUDIO_URL_TTL_SECONDS`를 더한다. 기존의 `GOOGLE_CLIENT_ID: ${GOOGLE_CLIENT_ID:-}`와 같은 방식으로, 넘겨받은 값이 없어도 compose가 뜨게 기본값을 둔다(R2의 네 값은 빈 값, 유효 시간은 `3600`). 파일에 실제 값을 적지 않는다. `migrate` 서비스에는 더하지 않는다(마이그레이션은 음원 저장소를 쓰지 않고, 이 값들은 설정 클래스에서 필수가 아니다).

### 테스트

테스트를 먼저 쓴다.

- `tests/core/test_config.py` — TC-5.2.1, TC-5.4.21의 설정 부분.
- `tests/infra/test_prod_env.py` — TC-5.2.11. 네 값 가운데 하나가 없는 경우와 하나가 빈 값인 경우를 **네 값 각각에 대해** 본다. 명령을 실행하는 함수는 기존 테스트와 같은 가짜를 쓴다.
- `tests/infra/test_compose.py` — TC-5.2.12.

## Acceptance Criteria

```bash
uv run pytest tests/core/test_config.py tests/infra/test_prod_env.py tests/infra/test_compose.py -v
scripts/check.sh
```

**반증 조건** — 아래의 틀린 구현으로도 초록이면 그 테스트가 틀린 것이다.

- R2의 값을 필수 필드로 두어도 초록이면 TC-5.2.1이 틀렸다(R2 값 없이 설정을 만드는 테스트가 있어야 한다).
- `AUDIO_URL_TTL_SECONDS`의 상한을 빼도 초록이면 틀렸다(`604800`은 받고 `604801`은 거부한다).
- `r2_secret_access_key`를 `str`로 두어도 초록이면 틀렸다(`repr`과 `str` 모두에서 값이 없어야 한다).
- `prod_env.py`가 키가 있는지만 보고 빈 값을 통과시켜도 초록이면 TC-5.2.11이 틀렸다.
- `prod_env.py`가 운영을 바꾸는 명령을 실행한 뒤에 검사해도 초록이면 TC-5.2.11이 틀렸다(가짜가 받은 명령을 본다).
- compose의 R2 값에 기본값이 없어 `.env.local` 없이 띄우면 경고나 오류가 나도 초록이면 TC-5.2.12가 틀렸다.

## 검증 절차

1. 위 AC 커맨드를 실행한다.
2. 아키텍처 체크리스트를 확인한다:
   - `docs/ARCHITECTURE.md` 8절의 코드 구조와 의존 방향을 따르는가?
   - `docs/ADR.md`의 기술 스택을 벗어나지 않았는가?
   - `docs/DEVELOPMENT.md`의 "반드시 지킬 규칙"을 위반하지 않았는가?
3. 결과에 따라 `phases/5-music-bundle/index.json`의 해당 step을 업데이트한다:
   - 성공 → `"status": "completed"`, `"summary": "산출물 한 줄 요약"` (더한 설정 필드의 이름, `prod_env.py`에 둔 목록의 이름과 검사가 불리는 곳, compose에 더한 환경변수를 적는다)
   - 수정 3회 시도 후에도 실패 → `"status": "error"`, `"error_message": "구체적 에러 내용"`
   - 사용자 개입 필요 (API 키, 외부 인증, 수동 설정 등) → `"status": "blocked"`, `"blocked_reason": "구체적 사유"` 후 즉시 중단

## 금지사항

- `STORAGE_BACKEND`, `STORAGE_LOCAL_DIR` 같은 로컬 저장소의 설정값을 만들지 마라. 이유: 로컬 저장소를 두지 않는다(ADR-064).
- `app/adapters/storage.py`를 만들거나 boto3를 의존성에 넣지 마라. 이유: 다음 step의 일이다.
- R2의 값이 비어 있다고 설정 클래스가 실패하게 만들지 마라. 이유: 서버는 그 값 없이도 뜨고, 음원을 쓰는 기능만 실패해야 한다(ADR-064).
- `.env.prod`, `.env.local`을 만들거나 읽지 마라. 이유: 사람의 파일이며 비밀값이 들어 있다.
- 운영에 명령을 실제로 실행하지 마라(`gcloud`). 이유: 테스트는 가짜로 확인한다.
- 실제 Cloudflare 계정 ID, R2 토큰의 값을 코드, 테스트, 주석, `index.json`의 summary에 적지 마라. 예시에는 `0123456789abcdef0123456789abcdef`를 쓴다. 이유: 이 레포는 공개다.
- 테스트에서 R2나 다른 네트워크에 요청하지 마라. 이유: 검사는 토큰이 없는 CI에서 돈다(ADR-064).
- 테스트를 구현에 맞춰 느슨하게 고치지 마라(예: "오류 하나"를 "오류가 하나 이상"으로). 이유: testcase.md의 합격 기준이 기준이다. 합격 기준과 규격이 서로 어긋나 보이면 `blocked`로 적고 멈춘다.
- 기존 테스트를 깨뜨리지 마라
- `MANUAL.md`의 항목을 체크하지 마라. 이유: 그 항목은 사람이 직접 본 것만 체크한다.
