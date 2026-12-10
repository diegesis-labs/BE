# Step 20: spotify-settings

## 읽어야 할 파일

먼저 아래 파일들을 읽고 이 step의 근거와 설계 의도를 파악하라:

- `docs/backlog/epic-6/E6-position.md` — "못 박을 것 (Epic 전역)", S6.6의 T6.6.1과 "못 박을 것"의 설정과 `prod_env.py` 항목(첫 항목과 `scripts/prod_env.py` 항목)
- `docs/backlog/epic-6/testcase.md` — 문서 머리(Client ID의 예시), TC-6.6.1
- `docs/ADR.md` — **ADR-073**의 "설정값이 없을 때", **ADR-064**(R2의 값을 같은 방식으로 다룬 결정)
- `app/core/config.py`, `tests/core/test_config.py`, `tests/support/settings.py` — 설정 클래스와 그 테스트, R2의 네 값(`r2_account_id` 등)과 `r2_secret_access_key`를 `SecretStr`로 둔 방식, `SETTING_FIELDS`. step 10이 선곡 설정값 둘(`recommendation_top_k`, `default_embedding_model`)을 같은 파일들에 더해 두었다
- `scripts/prod_env.py`의 `REQUIRED_KEYS`, `PROD_REQUIRED_KEYS`, `check_values`(`DATABASE_URL`과 `FRONTEND_URL`의 꼴을 보는 방식), 그리고 모듈 독스트링의 "하는 일" 1번
- `tests/infra/test_prod_env.py` — `VALID`, `SECRET_VALUES`, `R2_VALUES`, TC-5.2.11의 테스트 셋(`R2_INVALID_FILES`를 쓰는 테스트, "다른 곳이 채워도 받지 않는다", "모두 있으면 … 건다"), 가짜 실행기 `FakeGcloud`
- `compose.yaml`, `tests/infra/test_compose.py`의 `STORAGE_SETTING_DEFAULTS`와 TC-5.2.12의 테스트 셋
- `.env.example`
- `tests/infra/test_readme_track_sql.py`의 `test_local_audio_section_names_the_r2_values_and_passes_them_to_compose`와 `test_prod_env_section_points_to_where_the_r2_values_are_required` — `PROD_REQUIRED_KEYS`를 도는 README의 테스트 둘

이전 step에서 만들어진 코드를 꼼꼼히 읽고, 설계 의도를 이해한 뒤 작업하라.

## 작업

Spotify 연결의 설정값 셋을 설정 클래스에 더하고, compose가 그 값을 서버에 넘기게 하고, 운영에 값을 반영하는 스크립트가 그 값을 필수로 검사하고 암호화 키가 Fernet의 키인지까지 검사하게 한다. 값의 이름, 뜻, 기본값은 `docs/CONFIGURATION.md` 3.7절과 4.2절에 있다(이 프롬프트에 주입되어 있다). 이 값을 읽어 어댑터를 만드는 일은 이후 step의 일이다.

**이 step은 TDD의 RED를 커밋으로 남긴다.** 순서는 다음과 같다.

1. 아래 "테스트"의 세 파일을 먼저 고친다. 구현 파일(`app/core/config.py`, `compose.yaml`, `scripts/prod_env.py`)은 건드리지 않는다.
2. 테스트를 돌려 **기대한 이유로** 실패하는 것을 눈으로 확인한다(수집 오류가 아니라, 설정 클래스에 필드가 없다는 실패, compose에 값이 없다는 실패, `prod_env.py`가 세 값을 필수로 보지 않는다는 실패, Fernet의 키가 아닌 암호화 키를 통과시킨다는 실패).
3. 그 상태를 `test(6-position): RED — Spotify 설정값`으로 커밋한다. 이 커밋에는 구현이 없어야 한다.
4. 구현해서 초록으로 만든다.

### `app/core/config.py`

| 필드 | 환경변수 | 타입과 기본값 |
| --- | --- | --- |
| `spotify_client_id` | `SPOTIFY_CLIENT_ID` | `str`, 기본값 `""` |
| `spotify_client_secret` | `SPOTIFY_CLIENT_SECRET` | `SecretStr`, 기본값 빈 값(`SecretStr("")`) |
| `spotify_token_encryption_key` | `SPOTIFY_TOKEN_ENCRYPTION_KEY` | `SecretStr`, 기본값 빈 값(`SecretStr("")`) |

- 세 값이 없거나 비어 있어도 설정이 만들어진다. 서버는 이 값 없이도 시작해야 하고, Spotify 연결의 경로만 실패해야 한다(ADR-073).
- **설정 클래스는 `SPOTIFY_TOKEN_ENCRYPTION_KEY`의 형식을 검사하지 않는다.** Fernet의 키가 아닌 값(예: `not-a-fernet-key`)이 들어와도 설정이 만들어진다. 형식이 틀린 키를 가려 "부를 때마다 실패하는 구현체"를 넣는 것은 어댑터를 설정에서 만드는 step의 일이다. 그래서 이 파일은 `cryptography`를 import하지 않는다.
- 설정 객체를 문자열로 바꿔도(`repr`, `str`, `str(model_dump())`) `SPOTIFY_CLIENT_SECRET`과 `SPOTIFY_TOKEN_ENCRYPTION_KEY`의 값이 드러나지 않는다.
- R2의 값 옆에 같은 방식의 주석을 단다(값이 없어도 서버가 뜨고, 운영에서 빠지는 것은 `scripts/prod_env.py`가 막는다). 주석에 Spotify의 주소(`accounts.spotify.com`, `api.spotify.com`)를 적지 않는다. 이후 step의 구조 테스트가 `app/` 안에서 그 글자가 든 파일을 어댑터 하나로 고정한다.

`.env.example`에는 세 값이 빈 값으로 이미 들어 있다. **고치지 않는다.** 들어 있는지만 확인하고, 그 파일을 복사한 상태에서 설정이 읽히는지는 테스트로 본다.

### `scripts/prod_env.py`

`.env.prod`에 `SPOTIFY_CLIENT_ID`, `SPOTIFY_CLIENT_SECRET`, `SPOTIFY_TOKEN_ENCRYPTION_KEY` 가운데 하나라도 없거나 빈 값이면, 또는 `SPOTIFY_TOKEN_ENCRYPTION_KEY`가 Fernet의 키가 아니면, 틀린 키의 이름과 이유를 보여 주고 0이 아닌 종료 코드로 끝낸다. **운영의 리소스를 바꾸는 명령도, 조회하는 명령도 하나도 실행하기 전에** 멈춘다.

- 세 값은 설정 클래스에서 필수가 아니므로 `REQUIRED_KEYS`에 저절로 들어가지 않는다. R2의 네 값을 적어 둔 `PROD_REQUIRED_KEYS`에 세 이름을 더한다. 새 목록이나 새 검사 함수를 만들지 않는다.
- 빈 값은 `check_values`가 설정 클래스의 모든 키에서 이미 거부한다. 그 동작을 바꾸지 않는다.
- 출력에 값(특히 secret과 암호화 키)을 찍지 않는다. 이름과 이유만 찍는다.
- **암호화 키의 형식은 `check_values`가 `FRONTEND_URL`의 꼴을 보는 것과 같은 자리에서, 같은 방식으로 본다.** `SPOTIFY_TOKEN_ENCRYPTION_KEY`의 값이 비어 있지 않은데 Fernet의 키가 아니면 그 키의 문제 하나(`Problem`)를 더한다. 이유의 문구는 무엇이 틀렸는지를 말하되(예: "Fernet의 키가 아니다") 값도, 값의 길이도, 값의 일부도 담지 않는다. 그러면 gcloud를 부르기 전에, 다른 문제들과 함께 한 번에 알려진다.
  - **Fernet의 키인지는 `cryptography.fernet.Fernet`에 그 값을 주어 만들어 보는 것으로 가른다.** 만들어지면 키이고, `ValueError`가 올라오면 키가 아니다(`cryptography` 51에서 `not-a-fernet-key`, 16바이트를 base64url로 적은 값, ASCII가 아닌 글자가 든 값, 따옴표가 붙은 값이 모두 `ValueError`다). 길이(44자)나 정규식으로 직접 가리지 않는다. 서버가 그 키를 받는지도 같은 `Fernet`이 정하므로, 직접 가리면 이 스크립트를 통과한 키를 서버가 받지 않는 일이 생긴다. 만든 `Fernet` 객체는 버리고, 암호화나 복호화를 하지 않는다.
  - `Fernet`이 올린 예외의 문구를 출력이나 이유에 옮기지 않는다. 예외를 다시 올리지도 않는다.
  - `cryptography`는 실행 의존성에 이미 들어 있다(`pyproject.toml`). 이 스크립트가 직접 import한다. `app/adapters/` 아래에 키를 가리는 함수를 만들어 불러오지 않는다(그 폴더의 암호화 어댑터는 이후 step이 만든다).
  - **값이 없거나 빈 값이면 형식의 문제를 더하지 않는다.** 그 키의 문제는 "필수 키가 없다"나 "값이 비어 있다" 하나뿐이어야 한다.
  - 형식을 보는 값은 `SPOTIFY_TOKEN_ENCRYPTION_KEY` 하나다. Client ID와 secret의 형식은 보지 않는다(Spotify가 정한 형식이 문서에 없다).
- `PROD_REQUIRED_KEYS`의 주석과 모듈 독스트링의 설명이 R2만 말하고 있으면 Spotify의 세 값도 함께 말하게 고친다. 독스트링의 "하는 일" 1번에 암호화 키의 형식을 본다는 것을 더한다.

### `compose.yaml`

`api` 서비스의 `environment`에 `SPOTIFY_CLIENT_ID`, `SPOTIFY_CLIENT_SECRET`, `SPOTIFY_TOKEN_ENCRYPTION_KEY`를 더한다. 기존의 `R2_ACCOUNT_ID: ${R2_ACCOUNT_ID:-}`와 같은 방식으로, 같은 이름의 변수에서 받고 기본값은 빈 값이다. 넘겨받은 값이 없어도 compose가 경고 없이 떠야 한다. 파일에 실제 값을 적지 않는다. `migrate` 서비스에는 더하지 않는다(마이그레이션은 Spotify를 쓰지 않고, 이 값들은 설정 클래스에서 필수가 아니다. `docs/CONFIGURATION.md` 2절). 왜 넘기는지와 값이 비어 있을 때 무엇이 실패하는지를 R2의 주석과 같은 방식으로 한두 줄 적는다.

### 테스트

- `tests/support/settings.py` — 이후 step의 테스트가 함께 쓸 상수를 더한다: `TEST_SPOTIFY_CLIENT_ID = "0123456789abcdef0123456789abcdef"`, `TEST_SPOTIFY_CLIENT_SECRET = "test-secret"`, `TEST_SPOTIFY_FRONTEND_URL = "http://127.0.0.1:5173"`. `app_env` fixture(`tests/conftest.py`)는 고치지 않는다. 따로 넣지 않은 테스트에서는 세 값이 비어 있는 것이 기본이다.
- `tests/core/test_config.py` — TC-6.6.1의 설정 부분.
  - `SETTING_FIELDS`에 세 필드의 이름을 더한다.
  - `test_copy_of_env_example_is_read`에 세 값이 빈 값으로 읽힌다는 단언을 더한다.
  - R2의 테스트와 같은 구성으로 새 테스트를 쓴다: 세 값이 환경변수에도 `.env.local`에도 없을 때 설정이 만들어지고 세 값이 빈 값이다, 세 값이 빈 문자열로 있어도 만들어진다, 셋 가운데 하나만 빠져도 만들어지고 빠진 값만 비어 있다, 환경변수와 `.env.local`에서 읽는다, `SPOTIFY_TOKEN_ENCRYPTION_KEY=not-a-fernet-key`로도 설정이 만들어진다, 세 값을 모두 넣은 설정 객체의 `repr`, `str`, `str(model_dump())`에 secret과 암호화 키의 값이 없다.
  - secret과 암호화 키의 테스트 값은 다른 문자열과 헷갈리지 않는 고유한 가짜 문자열로 둔다(기존의 `TEST_R2_SECRET_ACCESS_KEY`와 같은 방식). Client ID는 `0123456789abcdef0123456789abcdef`다.
- `tests/infra/test_prod_env.py` — TC-6.6.1의 `prod_env.py` 부분.
  - `R2_VALUES`와 같은 방식으로 `SPOTIFY_VALUES`(세 키와 가짜 값)를 두고, `VALID`와 `SECRET_VALUES`에 더한다. **암호화 키의 가짜 값은 진짜 Fernet의 키여야 하므로, 파일에 적어 두지 않고 모듈을 읽을 때 `Fernet.generate_key().decode()`로 만든다**(Client ID와 secret의 가짜 값은 적어 둔다). `VALID`의 키가 늘면 키의 목록이나 수를 적어 둔 기존 단언(예: 서비스와 Job에 거는 참조의 기대값에서 `**dict.fromkeys(R2_VALUES, 1)`을 쓰는 곳)이 달라진다. 그런 단언은 **세 값을 더한 것으로만** 고친다. 단언을 느슨하게 하거나 지우지 않는다.
  - 세 값 가운데 하나가 없는 경우와 하나가 빈 값인 경우를 **세 값 각각에 대해**(여섯 경우) 본다: 종료 코드가 `2`이고, 알린 키가 그 키 하나뿐이고, 가짜 실행기가 받은 호출이 하나도 없고(`fake.calls == []`), 출력에 `SECRET_VALUES`와 Client ID의 값이 없다.
  - **형식이 틀린 암호화 키.** `VALID`에서 `SPOTIFY_TOKEN_ENCRYPTION_KEY`만 아래 값으로 바꾼 `.env.prod`를 각각 넘긴다(`pytest.mark.parametrize`): `not-a-fernet-key`, 16바이트를 base64url로 적은 값(길이만 다른 base64url), `!` 44자(길이만 맞는 값), ASCII가 아닌 글자가 든 값, 표준 base64(`+`와 `/`)로 적은 32바이트(`base64.b64encode(b"\xfb\xff" * 16).decode()`). 다섯 경우 모두 종료 코드가 `2`이고, 알린 키가 `SPOTIFY_TOKEN_ENCRYPTION_KEY` 하나뿐이고, `fake.calls == []`이고, 출력에 넘긴 값과 `SECRET_VALUES`의 값이 없다. 값이 짧아 다른 글자와 우연히 겹치지 않도록, 넘긴 값이 출력에 없는지는 값 전체로 견준다.
  - 암호화 키가 빈 값인 경우(위의 여섯 경우 가운데 하나)에 그 키의 문제가 **하나만** 알려진다(빈 값과 형식을 따로 두 번 알리지 않는다).
  - `check_values`를 직접 불러, `VALID`는 문제가 없고 `not-a-fernet-key`를 넣은 값은 문제가 정확히 하나이며 그 이유의 문구에 넘긴 값이 없는지를 본다.
  - 파일에 없는 `SPOTIFY_CLIENT_SECRET`을 환경변수나 작업 폴더의 `.env.local`이 채워도 받지 않는다(R2의 같은 테스트와 같은 방식).
  - 세 값이 모두 있으면 검사를 통과하고, 세 값이 시크릿의 표준 입력으로만 넘어가며 서비스와 Job에 걸린다. 명령의 인자와 출력에 값이 없다.
  - 모듈 독스트링에 TC-6.6.1을 적는다.
- `tests/infra/test_compose.py` — TC-6.6.1의 compose 부분. `STORAGE_SETTING_DEFAULTS`와 같은 방식으로 세 값과 빈 기본값의 표를 두고, `api`가 세 값을 같은 이름의 변수에서 받는지, 기본값이 빈 값인지, `migrate`가 세 값을 받지 않는지를 본다.
- `tests/infra/test_readme_track_sql.py` — `PROD_REQUIRED_KEYS`에 세 이름을 더하면 깨지는 README의 테스트를 고친다.
  - `test_local_audio_section_names_the_r2_values_and_passes_them_to_compose`는 `PROD_REQUIRED_KEYS` 전체를 돌며 README의 "로컬에서 음원 기능 쓰기" 절에 그 이름이 있는지 본다. 목록에 Spotify의 세 이름이 들어가면 이 테스트가 실패한다. **그 반복을 `PROD_REQUIRED_KEYS`가 아니라 R2의 네 이름을 적은 튜플로 바꾼다**(`R2_ACCOUNT_ID`, `R2_BUCKET`, `R2_ACCESS_KEY_ID`, `R2_SECRET_ACCESS_KEY`. 이 파일에 상수로 둔다). 이 테스트가 보려는 것은 처음부터 R2의 네 값이다. `.env.local`, compose 명령, `--env-file`을 보는 **다른 단언은 그대로 둔다.**
  - `test_prod_env_section_points_to_where_the_r2_values_are_required`도 `PROD_REQUIRED_KEYS`를 돌지만 고치지 않는다. 이 테스트가 읽는 `docs/CONFIGURATION.md` 4.2절의 "필수 값" 줄에는 Spotify의 세 이름이 이미 있어, 목록을 넓힌 뒤에도 통과한다. 통과하지 않으면 테스트나 문서를 고치지 말고 `blocked`로 적고 멈춘다.
  - 이 고침은 RED 커밋에 함께 넣어도 된다(고친 테스트는 구현 앞에서도 뒤에서도 초록이다).

앞 Epic의 테스트 가운데 이 step이 고칠 수 있는 것은 위의 네 파일(`tests/core/test_config.py`, `tests/infra/test_prod_env.py`, `tests/infra/test_compose.py`, `tests/infra/test_readme_track_sql.py`)뿐이고, 넷째 파일은 위에 적은 한 곳만 고친다. 다른 테스트의 기대값을 고쳐야 통과한다면 고치지 말고 `blocked`로 적고 멈춘다.

## Acceptance Criteria

```bash
uv run pytest tests/core/test_config.py tests/infra/test_prod_env.py tests/infra/test_compose.py tests/infra/test_readme_track_sql.py -v
git log --oneline | grep "test(6-position): RED — Spotify 설정값"
scripts/compose-smoke.sh    # compose.yaml을 고쳤다. Spotify의 세 값 없이 서버와 마이그레이션이 떠야 한다.
scripts/check.sh
```

**반증 조건** — 아래의 틀린 구현으로도 초록이면 그 테스트가 틀린 것이다.

- 세 값 가운데 하나라도 필수 필드로 두어도 초록이면 TC-6.6.1이 틀렸다(세 값 없이 설정을 만드는 테스트와, 하나씩만 뺀 테스트가 있어야 한다).
- `spotify_client_secret`이나 `spotify_token_encryption_key`를 `str`로 두어도 초록이면 TC-6.6.1이 틀렸다(`repr`, `str`, `str(model_dump())` 모두에서 두 값이 없어야 한다).
- 설정 클래스가 암호화 키의 형식을 검사해 `not-a-fernet-key`로는 설정이 만들어지지 않아도 초록이면 TC-6.6.1이 틀렸다(값이 틀려도 서버는 시작해야 한다).
- `prod_env.py`가 세 값을 필수로 보지 않아 세 값 없이 운영에 반영해도 초록이면 TC-6.6.1이 틀렸다.
- `prod_env.py`가 키가 있는지만 보고 빈 값을 통과시켜도 초록이면 TC-6.6.1이 틀렸다(여섯 경우를 모두 본다).
- `prod_env.py`가 암호화 키의 형식을 보지 않아 `not-a-fernet-key`로 운영에 반영해도 초록이면 TC-6.6.1이 틀렸다.
- `prod_env.py`가 길이가 44자인지만 보거나 base64url의 글자인지만 봐서, `!` 44자나 16바이트의 base64url을 통과시켜도 초록이면 TC-6.6.1이 틀렸다(다섯 값을 모두 본다).
- `prod_env.py`가 형식을 지나치게 좁게 봐서 `Fernet.generate_key()`로 만든 키를 거부해도 초록이면 TC-6.6.1이 틀렸다(세 값이 모두 맞는 `VALID`는 끝까지 반영되어야 한다).
- `prod_env.py`가 형식이 틀렸다고 알리면서 그 값이나 `Fernet`의 예외 문구에 섞인 값을 출력해도 초록이면 TC-6.6.1이 틀렸다.
- `prod_env.py`가 빈 암호화 키를 "값이 비어 있다"와 "Fernet의 키가 아니다"로 두 번 알려도 초록이면 TC-6.6.1이 틀렸다(알린 문제의 목록을 통째로 견준다).
- `prod_env.py`가 gcloud를 부른 뒤에(조회만 했더라도) 검사해도 초록이면 TC-6.6.1이 틀렸다(가짜가 받은 호출이 비어 있어야 한다. 형식이 틀린 경우도 같다).
- `prod_env.py`가 없는 값의 이름을 알리지 않거나, 맞는 키까지 함께 알려도 초록이면 TC-6.6.1이 틀렸다(알린 키의 목록을 통째로 견준다).
- compose의 `api`에 세 값이 없거나, 기본값이 없어(`${SPOTIFY_CLIENT_ID}`) 값 없이 띄울 때 경고가 나도 초록이면 TC-6.6.1이 틀렸다.
- compose가 세 값을 다른 이름의 변수에서 받거나 `migrate`에도 넘겨도 초록이면 틀렸다.
- README의 "로컬에서 음원 기능 쓰기" 절에서 R2의 네 이름 가운데 하나를 지워도 초록이면 `tests/infra/test_readme_track_sql.py`를 잘못 고친 것이다(네 이름을 모두 견줘야 한다).

## 검증 절차

1. 위 AC 커맨드를 실행한다. RED 커밋이 로그에 있는지 확인한다. `scripts/compose-smoke.sh`는 Docker가 필요하고 이미지를 빌드하느라 몇 분이 걸린다. Docker가 꺼져 있어서 실패하면 `blocked`로 적고 멈춘다.
2. 아키텍처 체크리스트를 확인한다:
   - `docs/ARCHITECTURE.md` 8절의 코드 구조와 의존 방향을 따르는가?
   - `docs/ADR.md`의 기술 스택을 벗어나지 않았는가?
   - `docs/DEVELOPMENT.md`의 "반드시 지킬 규칙"을 위반하지 않았는가?
3. 결과에 따라 `phases/6-position/index.json`의 해당 step을 업데이트한다:
   - 성공 → `"status": "completed"`, `"summary": "산출물 한 줄 요약"` (더한 설정 필드의 이름과 타입, `PROD_REQUIRED_KEYS`에 더한 이름, `check_values`가 암호화 키의 형식을 가리는 방법과 이유의 문구, compose의 `api`에 더한 환경변수, `tests/support/settings.py`에 더한 상수의 이름, `tests/infra/test_prod_env.py`의 `VALID`를 넓히며 고친 기존 단언, `tests/infra/test_readme_track_sql.py`에서 바꾼 반복을 적는다)
   - 수정 3회 시도 후에도 실패 → `"status": "error"`, `"error_message": "구체적 에러 내용"`
   - 사용자 개입 필요 (API 키, 외부 인증, 수동 설정 등) → `"status": "blocked"`, `"blocked_reason": "구체적 사유"` 후 즉시 중단

## 금지사항

- 세 값이 비어 있거나 암호화 키의 형식이 틀렸다고 설정 클래스가 실패하게 만들지 마라. 이유: 서버는 그 값 없이도 뜨고, Spotify 연결의 경로만 실패해야 한다(ADR-073).
- `scripts/prod_env.py`에서 암호화 키의 형식을 길이나 정규식으로 직접 가리지 마라. 이유: 서버가 키를 받는지는 `cryptography`의 `Fernet`이 정한다. 판정이 갈리면 이 스크립트를 통과한 키로 운영의 Spotify 연결이 모두 `500`이 된다.
- 테스트 파일에 Fernet의 키를 글자로 적어 두지 마라. 이유: 이 레포는 공개이고, 적어 둔 키는 진짜 키와 구별되지 않는다. `Fernet.generate_key()`로 만든다.
- `SPOTIFY_REDIRECT_URI`, `SPOTIFY_SCOPE` 같은 다른 Spotify 설정값을 만들지 마라. 이유: 돌아올 주소는 `FRONTEND_URL`로 만들고 권한은 코드의 상수다(ADR-073, ADR-074). 설정값은 `docs/CONFIGURATION.md` 3.7절의 셋뿐이다.
- Apple Music을 비롯한 다른 스트리밍 서비스의 설정값을 만들지 마라. 이유: 이번에 붙이는 서비스는 Spotify 하나다(ADR-075).
- `app/core/ports.py`, `app/core/spotify.py`, `app/adapters/spotify.py`, `app/adapters/token_cipher.py`를 만들거나 고치지 마라. 이유: 이후 step의 일이다.
- `.env.example`, `docs/CONFIGURATION.md`를 고치지 마라. 이유: 세 값과 그 설명이 이미 들어 있다.
- `README.md`를 고치지 마라. README의 "로컬에서 음원 기능 쓰기" 절에 Spotify의 설정값 이름을 더해 테스트를 통과시키지 마라. 이유: 그 절은 음원 기능의 절이고, Spotify의 값은 이후 step이 쓰는 README의 절이 다룬다. 깨지는 테스트는 위에 적은 대로 테스트의 반복을 R2의 네 이름으로 바꿔 고친다.
- `tests/infra/test_readme_track_sql.py`에서 위에 적은 반복 말고 다른 단언을 고치거나 지우지 마라. 이유: 앞 Epic이 README를 지키는 테스트다.
- `.env`, `.env.local`, `.env.prod`를 만들거나 읽지 마라. 이유: 사람의 파일이며 비밀값이 들어 있다.
- 운영에 명령을 실제로 실행하지 마라(`gcloud`). 이유: 테스트는 가짜 실행기로 확인한다.
- 실제 Spotify의 Client ID와 secret, 암호화 키, 토큰을 코드, 테스트, 주석, `index.json`의 summary에 적지 마라. Client ID의 예시에는 `0123456789abcdef0123456789abcdef`를 쓴다. 이유: 이 레포는 공개다.
- 테스트에서 Spotify나 다른 네트워크에 요청하지 마라. 이유: 검사는 자격 증명이 없는 CI에서 돈다(ADR-064).
- 테스트를 구현에 맞춰 느슨하게 고치지 마라(예: "알린 키가 그 키 하나"를 "그 키가 들어 있다"로). 이유: testcase.md의 합격 기준이 기준이다. 합격 기준과 규격이 서로 어긋나 보이면 `blocked`로 적고 멈춘다.
- 기존 테스트를 깨뜨리지 마라
- `MANUAL.md`의 항목을 체크하지 마라. 이유: 그 항목은 사람이 직접 본 것만 체크한다.
