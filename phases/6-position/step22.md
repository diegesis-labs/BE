# Step 22: token-cipher-adapter

## 읽어야 할 파일

먼저 아래 파일들을 읽고 이 step의 근거와 설계 의도를 파악하라:

- `docs/backlog/epic-6/E6-position.md` — "못 박을 것 (Epic 전역)"의 로그와 비밀값 항목, S6.6의 T6.6.4와 "못 박을 것"(암호화 항목, `cryptography`를 import하는 곳의 항목)
- `docs/backlog/epic-6/testcase.md` — 문서 머리 "정상 상태"의 Spotify 항목(암호화 키는 테스트가 만든다), TC-6.6.8, TC-6.6.10
- `docs/ADR.md` — **ADR-073**의 "저장", "끊어진 연결", 재검토 조건의 암호화 키 항목
- `app/core/ports.py`의 `TokenCipher`, `TokenDecryptError` — step 21이 선언했다. 독스트링의 약속을 읽는다
- `app/adapters/google.py` — 바깥 라이브러리의 예외를 포트의 예외로 바꾸면서 비밀이 예외의 문구와 원인(`__cause__`, `__context__`)에 남지 않게 하는 방식
- `tests/adapters/test_google.py`의 `exception_texts` — 예외와 그 원인들의 문구를 모아 비밀이 없는지 보는 방식
- `tests/infra/test_dependencies.py` — `RUNTIME_PACKAGES`와 그 두 테스트, `app_files_importing`, `test_only_bundle_adapter_imports_pyarrow`, `test_only_storage_adapter_imports_boto3_or_botocore`
- `pyproject.toml`의 `[project].dependencies` — `cryptography`가 이미 들어 있다

이전 step에서 만들어진 코드를 꼼꼼히 읽고, 설계 의도를 이해한 뒤 작업하라.

## 작업

Fernet으로 문자열을 암호화하고 복호화하는 어댑터를 만든다. `TokenCipher` 포트의 구현체다. 설정에서 이 어댑터를 만드는 함수와 "설정이 맞지 않을 때의 구현체"는 다음 step의 일이다.

**이 step은 TDD의 RED를 커밋으로 남긴다.** 순서는 다음과 같다.

1. 테스트를 먼저 쓴다. import가 되도록 시그니처만 있고 몸통이 `raise NotImplementedError`인 `app/adapters/token_cipher.py`를 함께 둔다.
2. 테스트를 돌려 **기대한 이유로** 실패하는 것을 눈으로 확인한다(수집 오류가 아니라 단언의 실패나 `NotImplementedError`).
3. 그 상태를 `test(6-position): RED — 토큰 암호화 어댑터`로 커밋한다. 이 커밋에는 구현이 없어야 한다.
4. 구현해서 초록으로 만든다.

### 의존성

`cryptography`는 `pyproject.toml`의 실행 의존성과 `uv.lock`에 **이미 들어 있다**(사람이 `uv add cryptography`로 넣었다). 이 step은 두 파일을 고치지 않고, 들어 있는지만 확인한다. 들어 있지 않으면 전제가 어긋난 것이므로 `blocked`로 적고 멈춘다.

### `app/adapters/token_cipher.py` (새 파일)

```python
def is_fernet_key(value: str) -> bool: ...

class FernetTokenCipher:            # TokenCipher 포트를 구조적으로 만족한다
    def __init__(self, key: str) -> None: ...
    def encrypt(self, plaintext: str) -> str: ...
    def decrypt(self, ciphertext: str) -> str: ...
```

못 박을 것:

- **Fernet을 쓴다.** `cryptography.fernet.Fernet`으로 암호화하고 복호화한다. 암호화를 직접 구현하거나 다른 방식(base64로 바꾸기만 하는 것, 직접 고른 AES 모드)을 쓰지 않는다. 암호문은 `cryptography`의 `Fernet`에 같은 키를 주면 그대로 복호화되는 Fernet 토큰이다(ADR-073).
- **평문은 UTF-8로 바꿔 암호화하고, 암호문은 문자열로 돌려준다.** 복호화는 그 반대다. 같은 평문을 두 번 암호화하면 암호문이 서로 다르다(Fernet이 그렇게 만든다). 암호문은 평문을 담고 있지 않다.
- **복호화의 실패는 `TokenDecryptError` 하나다.** 다른 키로 만든 암호문, 글자가 바뀐 암호문, 빈 문자열, 암호문이 아닌 문자열(평문 그대로, ASCII가 아닌 글자가 든 값)을 복호화하면 `TokenDecryptError`를 던진다. `cryptography`의 예외(`InvalidToken` 등)나 `ValueError`, `UnicodeError`를 그대로 올리지 않는다. 틀린 키로 값을 돌려주지 않는다.
- **예외의 문구에 평문, 암호문, 키를 넣지 않는다.** `TokenDecryptError`와 그 원인(`__cause__`, `__context__`)의 문구에도 없어야 한다. 이 파일은 평문, 암호문, 키를 로그에 남기지 않는다.
- **복호화에 유효 시간(`ttl`)을 걸지 않는다.** 저장된 refresh token은 연결한 뒤 여섯 달까지 쓰이며, 만료는 Spotify의 응답으로 안다(ADR-073). 오래전에 만든 암호문도 같은 키로 복호화된다.
- **`is_fernet_key`는 그 문자열이 Fernet의 키인지 답한다.** 32바이트를 base64url로 적은 값이어서 `Fernet`이 키로 받아들이면 `True`, 아니면 `False`다. 어떤 문자열을 받아도 예외를 올리지 않는다(빈 문자열, `not-a-fernet-key`, 길이가 다른 base64url, ASCII가 아닌 글자). 받은 값을 로그나 예외에 남기지 않는다.
- **`FernetTokenCipher(key)`는 키가 Fernet의 키가 아니면 `ValueError`를 던진다.** 문구에 키의 값을 넣지 않는다. 키가 맞는지 먼저 가려 부르는 것은 설정에서 어댑터를 만드는 다음 step의 일이다.
- **이 파일은 Fernet만 안다.** Spotify라는 이름, 설정 클래스(`app.core.config`), 설정값의 이름(`SPOTIFY_TOKEN_ENCRYPTION_KEY`), "설정이 맞지 않을 때의 구현체"를 이 파일에 두지 않는다. import하는 것은 `cryptography`와 `app.core.ports`(와 필요한 표준 라이브러리)뿐이다. `TokenCipher`는 서비스를 모르는 도구이기 때문이다(ADR-075).
- `app/` 안에서 `cryptography`를 import하는 파일은 이 파일뿐이다.
- 여러 키를 받는 방식(`MultiFernet`)과 키를 바꾸는 기능은 만들지 않는다.

### 테스트

- `tests/adapters/test_token_cipher.py` — TC-6.6.8.
  - 키는 테스트가 그때 `Fernet.generate_key()`로 만든다. **키의 글자를 파일에 적지 않는다.**
  - `refresh-1`을 두 번 암호화한다: 두 암호문이 서로 다르고, 둘 다 `refresh-1`을 담고 있지 않으며, 복호화하면 `refresh-1`이다. 암호문은 `gAAAA`로 시작하고, `cryptography`의 `Fernet`에 같은 키를 주어 직접 복호화해도 `refresh-1`이다.
  - 다른 키로 만든 암호문, 글자 하나를 바꾼 암호문, 빈 문자열, `refresh-1` 그대로를 복호화한다: 네 경우 모두 밖으로 나온 예외의 타입이 정확히 `TokenDecryptError`이고 `cryptography`의 예외가 아니다. 예외와 그 원인들(`__cause__`, `__context__`)의 문구에 `refresh-1`, 넘긴 암호문, 키가 없다.
  - `Fernet(key).encrypt_at_time(...)`으로 한 해 전의 시각에 만든 암호문을 복호화하면 평문이 나온다.
  - 한글처럼 ASCII가 아닌 평문도 암호화했다가 복호화하면 같은 값이다.
  - `is_fernet_key`: 테스트가 만든 키는 `True`, 빈 문자열과 `not-a-fernet-key`와 16바이트를 base64url로 적은 값과 ASCII가 아닌 글자가 든 값은 예외 없이 `False`다.
  - `FernetTokenCipher("not-a-fernet-key")`는 `ValueError`이고 문구에 그 값이 없다.
  - `FernetTokenCipher`가 `TokenCipher`를 구조적으로 만족한다(타입을 적은 대입).
  - 이 파일이 import하는 `app`의 모듈이 `app.core.ports`뿐이다(`tests/support/imports.py`의 `imported_modules`).
- `tests/infra/test_dependencies.py` — TC-6.6.10의 의존성 쪽. 이 파일은 앞 Epic의 테스트이지만 의존성의 목록을 고정한 파일이라 이 Epic이 고칠 수 있다. 기존 단언의 기대값은 바꾸지 않고 더하기만 한다.
  - `RUNTIME_PACKAGES`에 `"cryptography"`를 **이유를 적은 주석과 함께** 더한다(예: 토큰을 암호화하는 어댑터 `app/adapters/token_cipher.py`가 저장할 refresh token을 Fernet으로 암호화한다, ADR-073). 그러면 기존의 두 테스트(`test_server_package_is_a_runtime_dependency`, `test_lockfile_installs_server_package_without_dev_dependencies`)가 `cryptography`가 실행 의존성이고 개발 의존성이 아니며 `uv.lock`의 운영 의존성에 있는지를 함께 본다.
  - `pyarrow`와 `boto3`의 테스트와 같은 방식으로, `app/` 아래에서 `cryptography`를 import하는 파일이 `app/adapters/token_cipher.py` 하나와 **같다**는 테스트를 더한다(부분집합이 아니라 같음).
  - 파일 머리의 독스트링에 이 내용을 한 문단 더한다.

## Acceptance Criteria

```bash
uv run pytest tests/adapters/test_token_cipher.py tests/infra/test_dependencies.py -v
git log --oneline | grep "test(6-position): RED — 토큰 암호화 어댑터"
scripts/check.sh
```

**반증 조건** — 아래의 틀린 구현으로도 초록이면 그 테스트가 틀린 것이다.

- 평문을 그대로 돌려주거나 base64로 바꾸기만 하는 암호화로도 초록이면 TC-6.6.8이 틀렸다(암호문에 평문이 없는지, 다른 키로 복호화되지 않는지, `cryptography`의 `Fernet`으로 복호화되는지를 본다).
- 같은 평문의 암호문이 언제나 같아도 초록이면 TC-6.6.8이 틀렸다.
- 틀린 키나 깨진 암호문으로도 값을 돌려주는(예외를 잡아 빈 문자열이나 받은 값을 돌려주는) 복호화로도 초록이면 TC-6.6.8이 틀렸다.
- 복호화의 실패가 `cryptography`의 `InvalidToken`이나 `ValueError`로 그대로 나가도 초록이면 TC-6.6.8이 틀렸다(네 경우를 모두 본다. 빈 문자열과 평문 그대로는 깨진 암호문과 다른 길로 실패한다).
- 복호화에 유효 시간을 걸어 오래된 암호문을 거부해도 초록이면 틀렸다.
- 예외의 문구에 평문이나 암호문이 들어 있어도 초록이면 틀렸다.
- `is_fernet_key`가 길이만 보고 44자의 아무 문자열에 `True`를 답하거나, 틀린 값에 예외를 올려도 초록이면 틀렸다.
- `app/core/`나 다른 어댑터가 `cryptography`를 import해도 초록이면 TC-6.6.10이 틀렸다(import하는 파일의 집합을 같음으로 견준다).
- `cryptography`를 개발 의존성으로 옮기거나 `RUNTIME_PACKAGES`에 이유 없이 더해도 초록이면 TC-6.6.10이 틀렸다(이유의 주석은 사람이 리뷰에서 본다. 테스트는 실행 의존성과 `uv.lock`을 본다).

## 검증 절차

1. 위 AC 커맨드를 실행한다. RED 커밋이 로그에 있는지 확인한다.
2. 아키텍처 체크리스트를 확인한다:
   - `docs/ARCHITECTURE.md` 8절의 코드 구조와 의존 방향을 따르는가?
   - `docs/ADR.md`의 기술 스택을 벗어나지 않았는가?
   - `docs/DEVELOPMENT.md`의 "반드시 지킬 규칙"을 위반하지 않았는가?
3. 결과에 따라 `phases/6-position/index.json`의 해당 step을 업데이트한다:
   - 성공 → `"status": "completed"`, `"summary": "산출물 한 줄 요약"` (`is_fernet_key`와 `FernetTokenCipher`의 시그니처, 키가 틀릴 때와 복호화가 실패할 때 던지는 예외, `tests/infra/test_dependencies.py`에 더한 것을 적는다)
   - 수정 3회 시도 후에도 실패 → `"status": "error"`, `"error_message": "구체적 에러 내용"`
   - 사용자 개입 필요 (API 키, 외부 인증, 수동 설정 등) → `"status": "blocked"`, `"blocked_reason": "구체적 사유"` 후 즉시 중단

## 금지사항

- `pyproject.toml`과 `uv.lock`을 고치지 마라. `uv add`, `uv lock --upgrade`를 실행하지 마라. 이유: `cryptography`는 이미 들어 있고, 다른 패키지의 버전이 함께 바뀌면 이 step과 상관없는 검사가 달라진다.
- 설정에서 어댑터를 만드는 함수, "설정이 맞지 않을 때의 구현체", `app/adapters/spotify.py`를 만들지 마라. `app/main.py`를 고치지 마라. 이유: 다음 step의 일이다.
- 이 파일에 Spotify의 이름이나 설정값의 이름을 적지 마라. `app.core.config`를 import하지 마라. 이유: 암호화는 서비스를 모르는 도구로 둔다(ADR-075).
- 암호화를 직접 구현하거나 Fernet이 아닌 방식을 쓰지 마라. 이유: 결정이 Fernet이고(ADR-073), 사람이 점검에서 저장된 값이 Fernet의 암호문 꼴인지를 본다.
- 여러 키를 받는 방식(`MultiFernet`)이나 키를 바꾸는 기능을 만들지 마라. 이유: 재검토 조건에 남겨 둔 일이다(ADR-073).
- 평문, 암호문, 키를 로그와 예외의 문구에 남기지 마라. 이유: 로그를 볼 수 있는 사람이 사용자의 Spotify 계정에 접근할 수 있게 되면 안 된다.
- `app/spotify/` 아래의 파일을 만들지 마라. 이유: 저장소는 암호문만 받으며, 이후 step의 일이다.
- 실제 암호화 키와 토큰을 코드, 테스트, 주석, `index.json`의 summary에 적지 마라. 키는 테스트가 그때 만들고, 평문의 예시는 `refresh-1`이다. 이유: 이 레포는 공개다.
- 테스트에서 Spotify나 다른 네트워크에 요청하지 마라. 이유: 검사는 자격 증명이 없는 CI에서 돈다(ADR-064).
- 테스트를 구현에 맞춰 느슨하게 고치지 마라. 이유: testcase.md의 합격 기준이 기준이다. 합격 기준과 규격이 서로 어긋나 보이면 `blocked`로 적고 멈춘다.
- 기존 테스트를 깨뜨리지 마라
- `MANUAL.md`의 항목을 체크하지 마라. 이유: 그 항목은 사람이 직접 본 것만 체크한다.
