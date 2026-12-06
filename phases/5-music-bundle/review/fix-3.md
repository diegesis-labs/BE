# 5-music-bundle 리뷰 처분 — 3차

> `review-3.md`의 결함 6건(critical 0 · major 0 · minor 6)에 대한 처분. 2026-12-07.
> 고친 것 6건, 기각 0건, 사람 판단 필요 0건.

## 고쳤다

| ID | 심각도 | 처분 | 커밋 |
|---|---|---|---|
| TST-1 | minor | 규격 안 JSONL 키(책 `files.scenes`·음악 `files.segments`), `files.embeddings`, 규격 밖 키가 함께 자기 벡터 파일을 가리킬 때 그 읽기 오류가 남는지 본다. 단위는 `test_validation.py`·`test_music_validation.py`의 `test_read_error_of_{scenes,segments}_naming_the_vector_file_is_kept_...`(규격 밖 키 0·1·2개), 경로는 `test_router_integration.py`·`test_router_music_integration.py`의 `..._as_{scenes,segments}_and_under_a_{music,book}_key_is_invalid` | `0c093eb` |
| TST-2 | minor | `tests/music/test_repository_inspector.py::test_values_the_database_cannot_hold_are_not_sent`의 담을 수 없는 `offset` 루프가 찾을 말 `None`·`"track"`(3곡)·`"quiet"`(1곡)을 모두 보내고 `total_count`를 각각 단언한다 | `0c093eb` |
| TST-3 | minor | `tests/adapters/test_storage.py::test_botocore_failure_unrelated_to_the_account_id_does_not_name_it`가 `Session.client`에서 `InvalidRegionError`·`UnknownEndpointError`·`DataNotFoundError`를 던지게 하고, `UnusableObjectStorage`인지와 로그·예외의 이유에 예외의 종류가 있고 `R2_ACCOUNT_ID`가 없는지 단언한다 | `0c093eb` |
| ARC-2 | minor | 사실은 INFRA 3.3절 "버킷" 행에 둔다. README "로컬에서 음원 기능 쓰기"와 CONFIGURATION 3.5절 머리 문장은 INFRA 3.3절로, ARCHITECTURE 8절의 `ObjectStorage` 행은 ADR-064로 링크한다 | `e7741a9` |
| BEH-1 | minor | 사용자가 B로 정했다(코드에서 검사한다). `_create_client`가 계정 ID를 16진수 32자(`ACCOUNT_ID_PATTERN`)로 검사해, 맞지 않으면 boto3에 넘기지 않고 `R2_ACCOUNT_ID`라는 이름만 담은 포트의 예외를 던진다. `object_storage_from_settings`는 그때 `UnusableObjectStorage`를 돌려주므로 서버는 뜨고 음원을 쓰는 경로만 500이다. 검사하는 형식은 처분 기록이 든 호스트 이름 한 마디보다 좁다. 재현은 `tests/adapters/test_storage.py`의 `test_malformed_account_id_is_refused_before_a_client_is_made`(값 열둘), 넓힌 `test_account_id_unusable_as_a_host_makes_storage_that_always_fails`, 가드 `test_account_id_of_32_hex_digits_makes_a_storage`, 그리고 `test_router_music_integration.py`의 넓힌 통합 테스트(값 넷). CONFIGURATION 3.5절의 문장도 그 형식으로 좁혔다 | `44f4c3b` `fee9dec` `904ef98` |
| ARC-1 | minor | 사용자가 B(BEH-1)를 골라 설정값의 검사 규칙이 생겼으므로 ADR-064에 남겼다. 결정에 "계정 ID의 형식이 틀렸을 때" 항목을, 근거에 경위를 더했다 | `904ef98` |

### TST-1 상세

- 리포트의 진술대로였다. 1차의 가드는 규격 안 JSONL 파일이 없는 경우와 벡터 파일을 읽지 못한 경우만 봤다. 규격 안 JSONL 키가 벡터로는 읽힌 파일을 가리키는 경우는 아무 테스트도 보지 않았다.
- 단위 테스트는 규격 밖 키가 없는 경우(`[none]`)도 함께 둔다. 리포트의 변형 ②는 규격 밖 키가 없어도 그 오류를 빼기 때문이다.
- 경로 테스트는 실제 `ZipBundleReader`를 지난다. detail의 `file`이 모두 그 벡터 파일인 422이고 행이 남지 않는지 본다.

### TST-3 상세

- 리포트의 진술대로였다. 기존 테스트의 입력은 모두 boto3가 순수한 `ValueError`를 내는 계정 ID였고, `BotoCoreError`는 목록 요청의 실패에만 쓰였다.
- `DataNotFoundError`는 `ValueError`가 아닌 `BotoCoreError`다. 이것을 넣은 까닭은 `BotoCoreError` 가지를 지우면 예외가 `object_storage_from_settings` 밖으로 새는 것도 잡기 위해서다.

## 기각했다

없음

## 사람 판단 필요

없음. 무인 처분이 넘긴 두 항목은 사용자(백엔드 담당자)가 2026-12-07에 정했고, 위의 "고쳤다" 표로 옮겼다. 아래의 상세는 넘길 때의 기록이다. 사용자의 지시에 따라 이 수정 뒤에는 리뷰 세션을 다시 띄우지 않는다.

### BEH-1 상세

- **무인 처분이 고치지 않은 이유**: A는 CONFIGURATION 3.5절의 설정값 규칙을 코드에 맞춰 좁히는 일이다. B는 2차 BEH-3에서 사람이 고른 "빈 값과 같이 다룬다"가 어디까지인지 정하는 일이다. 어느 쪽이 맞는지 문서로 정해지지 않았다. 리포트도 "처분 세션이 사람에게 넘길 수 있다"고 적었다.
- **재현**: 네트워크를 막고 `R2ObjectStorage`를 직접 만들어 리포트의 진술을 확인했다.
  - `bad id`: 만들 때 `ObjectStorageError`가 나고 메시지에 `R2_ACCOUNT_ID`가 있다. 문서대로다.
  - `a:80`: `R2ObjectStorage`가 만들어지고, 서명할 때 원인 `EndpointResolutionError`로 실패한다. 원인의 메시지에 그 값이 있고, 예외의 메시지에 `R2_ACCOUNT_ID`가 없다.
  - `a/b`: 서명이 성공하고 호스트는 `a`다.
  - `https://<계정 ID>.r2.cloudflarestorage.com`: 서명이 성공하고 호스트는 `https:`다.
- **A. 문장을 좁힌다**: 바뀌는 곳은 CONFIGURATION 3.5절의 한 문장뿐이고, 코드는 그대로다.
  - 문장의 예: "`R2_ACCOUNT_ID`에 공백이나 줄바꿈이 들었거나 너무 길어 클라이언트를 만들 수 없는 값이면 비어 있을 때와 같이 동작하며, 로그에는 값이 아니라 그 이름을 남깁니다."
  - 남는 동작: `a:80` 같은 값은 음원을 쓰는 경로가 500이고 로그에 값이 남는다. `a/b`나 전체 주소는 다른 호스트로 서명돼 곡 조회가 200이고, 음악 묶음 적재가 그 호스트로 요청한다.
- **B. 코드에서 검사한다**: `object_storage_from_settings`(또는 `_create_client`)가 계정 ID를 호스트 이름 한 마디(영문자·숫자·`-`, 63자 이하)로 검사한다. 맞지 않으면 `UnusableObjectStorage`를 돌려준다.
  - 바뀌는 곳: RED 테스트와 코드, 그리고 3.5절 문장(검사하는 형식으로 좁힘)이다.
  - 바뀌는 동작: 위의 셋도 음원을 쓰는 경로가 500이고, 로그에 이름만 남는다.
  - 서버는 여전히 뜨므로 2차 BEH-3의 A와 어긋나지 않는다.
- **권하는 것**: B다. 전체 주소를 넣는 것은 가장 흔할 실수인데, 지금은 오류 없이 깨진 주소를 돌려주어 운영 확인(TC-5.6.15) 전까지 드러나지 않는다. 다만 B는 2차가 "결함이 아니다"로 정한 다른 호스트로 서명되는 동작을 바꾸므로, 그 판단을 뒤집는 것도 함께 정해야 한다.

### ARC-1 상세

- **무인 처분이 고치지 않은 이유**: ADR.md는 결정을 맡은 문서다. `fix-2.md`의 BEH-3 상세는 "이 동작을 ADR-064의 연장으로 볼지는 사람이 정한다"고 넘겼다. 그런데 그 답은 `fix-2.md`, 커밋 `1d9590c`·`c4fcaa3`, 세션 기록 어디에도 없다. 리포트가 추정한 "사소한 변경으로 보고 기록하지 않기로 정함"도 확인하지 못했다.
- **BEH-1과 함께 정할 까닭**: ADR-064에 남길 문장의 내용("어떤 값을 빈 값과 같이 다루는가")이 BEH-1의 A·B에 따라 달라진다.
- **A. 기록한다**: ADR-064 근거의 "값이 비어 있을 때" 항목 뒤에 한 줄을 더한다. ADR-065에 2차 BEH-2의 경위를 남긴 것과 같은 방식이다. 담을 것은 셋이다.
  - 계정 ID가 BEH-1에서 정한 범위의 값이면 빈 값과 같이 다룬다는 것
  - 시작을 막는 안(2차 BEH-3의 B)을 고르지 않은 이유. 같은 계열의 `FRONTEND_URL`(ADR-027)과 `AUDIO_URL_TTL_SECONDS`는 형식이 틀리면 시작을 막는다. 그러니 이와 다르게 고른 까닭은 사용자가 적는다(처분 기록에는 없다)
  - 2026-12-06에 사용자가 정했다는 것
- **B. 기각한다**: ADR-064의 결정을 그대로 넓힌 것이라 새 결정이 아니라고 본다. 이 경우 ARC-1을 기각으로 옮기고 그 판단을 적는다.

## 커밋

`0c093eb` 테스트(TST-1 · TST-2 · TST-3) · `e7741a9` 문서(ARC-2)

세 TST는 모두 가짜 초록의 결함이다. 지금의 코드는 맞으므로 새 테스트는 처음부터 초록이다. 그래서 RED 커밋을 두지 않았고, 아래의 돌연변이로 테스트가 틀린 구현을 거르는지 확인했다.

## 검증

`scripts/check.sh --all`을 문서 커밋 뒤에 돌렸다(141초).

| 명령 | 결과 |
|---|---|
| `ruff check` | exit 0 |
| `ruff format --check` | exit 0 — 200파일 |
| `pyright` | exit 0 — 오류 0, 경고 0 |
| `pytest` | exit 0 — 3519개 통과, 건너뜀 0 (처분 전 3508개). testcontainers로 띄운 PostgreSQL+pgvector의 통합 테스트를 포함한다 |

- **돌연변이 반증**: 모두 원본을 `/tmp/claude-review-fix-5mb-r3/`에 둔 채 넣어 보고 되돌렸다. 되돌린 뒤 `git diff app/`는 비어 있다.
  - TST-1, 리포트의 변형 ①: `in_spec |= in_spec_vectors`, `ignored = outside - (in_spec - vector_files)`. 새 테스트 8개 가운데 6개가 빨갰다.
    - 단위는 규격 밖 키가 있는 `[one]`·`[two]`에서 `read_errors`가 비었다.
    - 경로 둘은 service의 `RuntimeError`("검증이 오류 없이 끝났지만 …")로 실패했다.
    - 초록인 둘은 `[none]`이다. 규격 밖 키가 없으면 이 변형도 맞게 동작한다.
  - TST-1, 리포트의 변형 ②: `ignored = (outside - in_spec - unread_vectors) | (in_spec_vectors & vector_files)`. 새 테스트 8개가 모두 빨갰다.
  - TST-2, 리포트의 변형: 담을 수 없는 `offset`이면 `_matching_tracks` 없이 `select(func.count()).select_from(TrackModel)`로 센다. 빨간 단언은 `(2**63, 'quiet')`에서 `total_count: 3 != 1`이었다. 같은 파일의 나머지 46개는 초록이었고, 리포트의 진술과 맞다.
  - TST-3, 리포트의 네 변형: 새 테스트의 매개변수만 빨갰고, 같은 파일의 나머지 48개는 초록이었다.
    - `except`의 순서를 거꾸로 함: 2개(`InvalidRegionError`, `UnknownEndpointError`)
    - 두 가지를 `except (BotoCoreError, ValueError)`의 `R2_ACCOUNT_ID` 문구로 합침: 3개
    - `BotoCoreError` 가지에도 `R2_ACCOUNT_ID`를 넣음: 3개
    - `BotoCoreError` 가지를 지움: 3개. `DataNotFoundError`는 밖으로 샜다
- **실행으로 확인한 것**:
  - BEH-1: 위의 "재현"과 같다.
  - ARC-2: `tests/infra`와 `tests/support`가 모두 초록이다(1103개). 바꾼 세 링크의 앵커는 이미 쓰이던 것과 글자가 같다. 쓰이던 곳은 CONFIGURATION 3.5절 표의 `INFRA.md#33-음원-저장소cloudflare-r2`와 기존의 `ADR.md#adr-064-로컬에서도-r2의-음원-버킷을-읽는다`다.

## 새로 발견한 것

- 리포트가 든 네 곳 밖에도 "로컬도 같은 버킷을 읽는다"를 적은 곳이 셋 있다. 고치지 않았다.
  - `docs/API.md:722`는 이 사실에서 "로컬의 `audio_url`도 같은 형태"라는 프론트엔드용 결론을 이끈다.
  - `docs/backlog/epic-5/E5-music-bundle.md:18`은 Epic의 맥락을 설명한다.
  - `docs/backlog/epic-5/E5-music-bundle.md:118`은 금지사항의 이유로 든다.
  - 셋 모두 ADR-064로 링크하며, 사실을 다시 정하기보다 이유로 쓴다.
- 전례: 이번 라운드는 minor뿐이므로 `.claude/skills/phase-review/references/dimensions.md`에 더하지 않았다.

<!-- disposition: fixed=6 rejected=0 needs-human=0 -->
