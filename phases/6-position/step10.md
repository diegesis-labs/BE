# Step 10: selection-settings

## 읽어야 할 파일

먼저 아래 파일들을 읽고 이 step의 근거와 설계 의도를 파악하라:

- `docs/backlog/epic-6/E6-position.md` — "못 박을 것 (Epic 전역)"(앞 Epic의 테스트를 고칠 수 있는 목록), S6.3의 T6.3.1, S6.3의 "못 박을 것" 가운데 설정값의 항목
- `docs/backlog/epic-6/testcase.md` — TC-6.3.1
- `docs/ADR.md` — **ADR-072**(위치 알림이 쓰는 임베딩 모델을 정하는 방법)
- `app/core/config.py` — 설정 클래스, 범위를 `Field(default=..., ge=1)`로 적는 방식, `field_validator`를 쓰는 방식, `get_settings`
- `tests/core/test_config.py` — `SETTING_FIELDS`, `isolated_env`, `write_dotenv`, `set_required_env`, `error_locations`, 범위를 벗어난 값의 테스트(`AUDIO_URL_TTL_SECONDS`, `MUSIC_BUNDLE_SCHEMA_VERSION_NO`), `test_copy_of_env_example_is_read`, `test_dotenv_with_values_not_in_class_is_read`
- `tests/support/settings.py` — 설정의 환경변수 이름이 설정 클래스에서 만들어지는 방식
- `compose.yaml` — `api`와 `migrate`의 `environment`, `${이름:-기본값}`으로 값을 넘겨받는 방식
- `tests/infra/test_compose.py` — `STORAGE_SETTING_DEFAULTS`와 그것을 쓰는 세 테스트(`test_api_gets_storage_setting_from_same_named_variable`, `test_api_storage_setting_has_default`, `test_migrate_does_not_get_storage_settings`)
- `.env.example` — "선곡" 절의 두 줄
- `scripts/prod_env.py`의 `SETTING_KEYS`와 `REQUIRED_KEYS` — 운영에 반영하는 키가 설정 클래스에서 만들어지는 방식(이 step은 이 파일을 고치지 않는다)

이전 step에서 만들어진 코드를 꼼꼼히 읽고, 설계 의도를 이해한 뒤 작업하라.

## 작업

선곡의 설정값 둘을 설정 클래스에 더하고, compose의 `api` 서비스가 두 값을 넘겨받게 한다. 값의 이름, 뜻, 기본값은 `docs/CONFIGURATION.md` 3.4절에 있다(이 프롬프트에 주입되어 있다). 이 값을 읽어 쓰는 코드(위치 알림)는 뒤의 step이 만든다.

**이 step은 TDD의 RED를 커밋으로 남긴다.** 순서는 다음과 같다.

1. 테스트를 먼저 쓴다(`tests/core/test_config.py`, `tests/infra/test_compose.py`). `app/core/config.py`와 `compose.yaml`은 아직 고치지 않는다.
2. 테스트를 돌려 **기대한 이유로** 실패하는 것을 눈으로 확인한다(수집 오류가 아니라 단언의 실패, 없는 속성, compose에 없는 키).
3. 그 상태를 `test(6-position): RED — 선곡 설정값`으로 커밋한다. 이 커밋에는 설정 클래스와 compose의 변경이 없어야 한다.
4. 구현해서 초록으로 만든다.

### `app/core/config.py`

| 필드 | 환경변수 | 타입과 기본값 |
| --- | --- | --- |
| `recommendation_top_k` | `RECOMMENDATION_TOP_K` | `int`, 1 이상, 기본값 `10` |
| `default_embedding_model` | `DEFAULT_EMBEDDING_MODEL` | `str`, 빈 값과 공백만 있는 값을 거부, 기본값 `muq-mulan` |

- 두 값이 없어도 설정이 만들어지고, 기본값이 `10`과 `muq-mulan`이다.
- `RECOMMENDATION_TOP_K`가 `0`, 음수, 정수가 아닌 값이면 설정을 만들 때 검증 오류가 난다. 서버가 시작하지 않는다. 상한은 두지 않는다.
- `DEFAULT_EMBEDDING_MODEL`이 빈 값이거나 공백만 있는 값이면 검증 오류가 난다.
- **그 이름의 모델이 `embedding_models`에 등록되어 있는지는 시작할 때 확인하지 않는다**(`docs/CONFIGURATION.md` 3.4절). 설정을 만들 때 데이터베이스에 접속하지 않는다. 받는 이름의 목록을 코드에 적어 두고 견주지도 않는다. 이유: 모델은 테이블에 행을 더해 늘리며(`docs/ARCHITECTURE.md` 7절), 등록되지 않은 이름은 위치 알림이 실패로 알린다.
- 필드 위에 주석으로 값의 뜻과 `docs/CONFIGURATION.md` 3.4절을 적는다(다른 필드와 같은 방식).

### `compose.yaml`

`api` 서비스의 `environment`에 두 줄을 더한다. 기존의 `AUDIO_URL_TTL_SECONDS: ${AUDIO_URL_TTL_SECONDS:-3600}`과 같은 방식이다.

```yaml
RECOMMENDATION_TOP_K: ${RECOMMENDATION_TOP_K:-10}
DEFAULT_EMBEDDING_MODEL: ${DEFAULT_EMBEDDING_MODEL:-muq-mulan}
```

- 넘겨받은 값이 없어도 compose가 경고 없이 뜨게 기본값을 둔다. 기본값은 설정 클래스의 기본값과 같다.
- **`migrate` 서비스에는 더하지 않는다.** 마이그레이션 컨테이너는 선곡을 하지 않는다(`docs/CONFIGURATION.md` 2절).

### 고치지 않고 확인만 하는 것

- `.env.example`에는 이미 `RECOMMENDATION_TOP_K=10`과 `DEFAULT_EMBEDDING_MODEL=muq-mulan`이 "선곡" 절에 있다. 고치지 않는다. 두 줄이 없거나 값이 다르면 `blocked`로 적고 멈춘다.
- `docs/CONFIGURATION.md`는 이미 두 값을 지금의 사실로 적고 있다. 고치지 않는다.
- `scripts/prod_env.py`는 키를 설정 클래스에서 만든다. 두 값은 기본값이 있어 운영의 필수 값이 아니다. 고치지 않는다. `tests/infra/test_prod_env.py`는 고치지 않은 채 통과해야 한다.
- `tests/support/settings.py`의 환경변수 이름 목록은 설정 클래스에서 저절로 만들어진다. 고치지 않는다.

### 테스트

**`tests/core/test_config.py` — TC-6.3.1의 설정 부분**

이 파일은 앞 Epic의 테스트 가운데 고칠 수 있는 목록에 있다. 아래만 고치고 더한다.

- `SETTING_FIELDS`에 `recommendation_top_k`와 `default_embedding_model`을 더한다.
- `test_dotenv_with_values_not_in_class_is_read`의 `.env.local`에서 `RECOMMENDATION_TOP_K=10` 줄을 뺀다. 그 값은 이제 설정 클래스에 있어서 "클래스에 없는 값"의 예가 아니다. 나머지 줄과 단언은 그대로 둔다.
- `test_copy_of_env_example_is_read`에 `recommendation_top_k == 10`과 `default_embedding_model == "muq-mulan"`의 단언을 더한다.
- 새 테스트:
  - 두 환경변수 없이 만든 설정의 값이 `10`과 `"muq-mulan"`이다.
  - `RECOMMENDATION_TOP_K`가 `1`이면 받고 값이 `1`이다. `25`도 받는다.
  - `RECOMMENDATION_TOP_K`가 `0`, `-1`, `abc`, `1.5`이면 검증 오류이고, 오류의 위치가 `recommendation_top_k`다(`error_locations`). 매개변수로 돌린다.
  - `DEFAULT_EMBEDDING_MODEL`이 빈 값, 공백 하나, 공백 여럿과 탭이면 검증 오류이고, 오류의 위치가 `default_embedding_model`이다.
  - `DEFAULT_EMBEDDING_MODEL`이 `test-random`, `laion-clap-music`, 어디에도 등록되지 않은 이름(`none-model`)이면 그대로 받는다. 이 테스트는 데이터베이스 없이 돈다(`unit`).
  - 환경변수로 준 값과 `.env.local`에 적은 값을 둘 다 읽는다(이 파일이 다른 값에 쓰는 방식).

**`tests/infra/test_compose.py` — TC-6.3.1의 compose 부분**

`STORAGE_SETTING_DEFAULTS`와 그 세 테스트의 방식을 따른다. 선곡의 두 값을 담은 사전(`RECOMMENDATION_TOP_K`는 `10`, `DEFAULT_EMBEDDING_MODEL`은 `muq-mulan`)을 두고 아래를 본다.

- `api`의 `environment`에 두 이름이 있고, 값이 같은 이름의 변수에서 온다.
- 넘겨받은 값이 없을 때의 기본값이 `10`과 `muq-mulan`이다. 설정 클래스의 기본값과 같은지도 견준다.
- `migrate`의 `environment`에는 두 이름이 없다.
- 이 파일에 `api`의 환경변수 목록을 통째로 고정한 단언이 있으면 두 이름을 더한다. 그 밖의 기존 단언은 고치지 않는다.

## Acceptance Criteria

```bash
uv run pytest tests/core/test_config.py tests/infra/test_compose.py tests/infra/test_prod_env.py tests/support/test_settings.py -v
git log --oneline | grep "test(6-position): RED — 선곡 설정값"
git diff --exit-code HEAD -- .env.example docs/ scripts/prod_env.py tests/infra/test_prod_env.py
scripts/compose-smoke.sh
scripts/check.sh
```

셋째 줄은 step을 커밋하기 전의 작업 트리에서, 이 step이 고치면 안 되는 파일이 바뀌지 않았는지 본다. 넷째 줄은 `compose.yaml`을 바꾸는 step이 돌리는 compose 스모크다(`docs/DEVELOPMENT.md` 2절). Docker가 필요하고 이미지를 빌드하느라 몇 분이 걸린다. Docker가 꺼져 있어서 실패하면 `blocked`로 적고 멈춘다.

**반증 조건** — 아래의 틀린 구현으로도 초록이면 그 테스트가 틀린 것이다.

- `RECOMMENDATION_TOP_K=0`을 받아도 초록이면 TC-6.3.1이 틀렸다. `-1`이나 `abc`를 받아도 틀렸다.
- 기본값이 `10`과 `muq-mulan`이 아니어도(예: `5`, `test-random`), 두 값을 필수 필드로 두어 값 없이 설정을 만들지 못해도 초록이면 TC-6.3.1이 틀렸다.
- `DEFAULT_EMBEDDING_MODEL`의 빈 값은 거부하지만 공백만 있는 값을 받아도 초록이면 TC-6.3.1이 틀렸다(`min_length=1`만으로는 공백을 받는다).
- 받는 모델의 이름을 `muq-mulan`과 `test-random`으로 제한해 `none-model`을 거부해도 초록이면 틀렸다(등록 여부는 시작할 때 확인하지 않는다).
- compose의 `api`가 두 값 가운데 하나라도 넘기지 않아도, 기본값이 없어 값 없이 띄우면 경고가 나도, 기본값이 설정 클래스와 달라도 초록이면 TC-6.3.1이 틀렸다.
- `migrate`에 두 값을 넘겨도 초록이면 compose의 테스트가 틀렸다.
- `SETTING_FIELDS`를 고치지 않아도 초록이면 설정 필드의 목록을 보는 테스트가 틀렸다.

## 검증 절차

1. 위 AC 커맨드를 실행한다. RED 커밋이 로그에 있는지 확인한다.
2. 아키텍처 체크리스트를 확인한다:
   - `docs/ARCHITECTURE.md` 8절의 코드 구조와 의존 방향을 따르는가?
   - `docs/ADR.md`의 기술 스택을 벗어나지 않았는가?
   - `docs/DEVELOPMENT.md`의 "반드시 지킬 규칙"을 위반하지 않았는가?
3. 결과에 따라 `phases/6-position/index.json`의 해당 step을 업데이트한다:
   - 성공 → `"status": "completed"`, `"summary": "산출물 한 줄 요약"` (설정 클래스의 두 필드 이름과 기본값과 검증 규칙, compose의 `api`에 더한 두 줄과 `migrate`에는 없다는 것, `tests/core/test_config.py`에서 고친 곳(`SETTING_FIELDS`, 뺀 줄), 등록되지 않은 모델의 이름도 설정은 받는다는 것을 적는다)
   - 수정 3회 시도 후에도 실패 → `"status": "error"`, `"error_message": "구체적 에러 내용"`
   - 사용자 개입 필요 (API 키, 외부 인증, 수동 설정 등) → `"status": "blocked"`, `"blocked_reason": "구체적 사유"` 후 즉시 중단

## 금지사항

- 설정을 만들 때 데이터베이스에 접속하거나 모델의 이름을 정해 둔 목록과 견주지 마라. 이유: 등록 여부는 시작할 때 확인하지 않으며, 등록되지 않은 이름은 위치 알림이 실패로 알린다(`docs/CONFIGURATION.md` 3.4절).
- 두 값을 읽어 쓰는 코드(위치 알림의 `service`, 벡터 검색)를 만들지 마라. `app/recommendation/`을 만들지 마라. 이유: 뒤의 step의 일이며, 한 step은 한 층만 다룬다.
- 사용자마다의 선곡 설정(`user_settings`)이나 모델을 고르는 다른 설정값을 더하지 마라. 이유: 이번 범위는 모든 사용자에게 적용되는 기본값 둘뿐이다(ADR-072).
- `RECOMMENDATION_TOP_K`에 상한을 두지 마라. 이유: 계약에 상한이 없다(`docs/CONFIGURATION.md` 3.4절).
- `.env.example`, `docs/` 아래의 문서, `scripts/prod_env.py`를 고치지 마라. 이유: 이미 지금의 값을 담고 있거나 설정 클래스에서 저절로 따라온다. 어긋나 보이면 `blocked`로 멈춘다.
- `compose.yaml`의 `migrate` 서비스에 두 값을 넘기지 마라. 다른 서비스의 줄을 고치지 마라. 이유: 마이그레이션 컨테이너는 선곡을 하지 않는다.
- `compose.yaml`과 테스트에 실제 비밀값을 적지 마라. `.env`, `.env.local`, `.env.prod`를 읽지 마라. 이유: 비밀값은 저장소와 로그에 남기지 않는다.
- 앞 Epic의 테스트는 `tests/core/test_config.py`와 `tests/infra/test_compose.py`를 위에 적은 만큼만 고친다. 그 밖의 앞 Epic의 테스트를 고쳐야 통과한다면 `blocked`로 적고 멈춰라. 이유: 고칠 수 있는 테스트의 목록은 Epic 문서가 정한다.
- 테스트를 구현에 맞춰 느슨하게 고치지 마라(예: 기본값을 견주던 것을 "값이 있다"로). 이유: testcase.md의 합격 기준이 기준이다. 합격 기준과 규격이 서로 어긋나 보이면 `blocked`로 적고 멈춘다.
- 기존 테스트를 깨뜨리지 마라
- `MANUAL.md`의 항목을 체크하지 마라. 이유: 그 항목은 사람이 직접 본 것만 체크한다.
