# 5-music-bundle 리뷰 처분 — 2차

> `review-2.md`의 결함 7건(critical 0 · major 0 · minor 7)에 대한 처분. 2026-12-06.
> 고친 것 5건, 기각 0건, 사람 판단 필요 2건.

## 고쳤다

| ID | 심각도 | 처분 | 커밋 |
|---|---|---|---|
| BEH-1 | minor | `spec_read_errors`가 규격 밖 키와 `files.embeddings`가 함께 가리키는 이름이라도, 그 파일이 `vector_files`에 읽혀 있으면 그 이름의 오류를 뺀다. 재현은 `test_validation.py`·`test_music_validation.py`·`test_router_integration.py`·`test_router_music_integration.py`의 `..._vector_file_named_by_a_key_outside_the_spec_...`와 `..._naming_its_own_vector_file_...` | `c8fad10` `81ac48f` |
| TST-1 | minor | 키가 바뀐 기존 곡(track_a)을 새 곡(track_b)과 함께 저장하면 `RuntimeError`가 나고, 두 곡 모두 행과 버전이 남지 않는지 보는 `tests/music/test_repository.py::test_track_with_another_key_is_refused_even_if_saved_with_a_new_track`을 더했다 | `81ac48f` |
| TST-2 | minor | `test_account_id_unusable_as_a_host_makes_storage_that_always_fails`가 ERROR 기록 둘과 두 예외의 메시지마다 `ValueError`와 `R2_ACCOUNT_ID`가 있고 "비어 있"과 계정 ID의 값이 없는지 단언한다 | `c8fad10` `81ac48f` |
| ARC-1 | minor | README 57행과 229행은 값 목록을 빼고 CONFIGURATION 2절로 링크한다. 148행은 키 형식 문장을 빼고 `storage_key`로 확인하는 문장만 남겼다 | `03c139c` |
| ARC-2 | minor | INFRA.md 3.6절의 "E5에서 설정값으로 추가하며"를 "R2의 접속 정보(CONFIGURATION 3.5절)도 다른 운영의 값과 같은 방법으로 보관합니다"로 고쳤다 | `03c139c` |

### BEH-1 상세

- 리포트의 진술대로였다. 어댑터는 `files.tracks`에 적힌 벡터 파일을 JSONL로도 읽고, 그때 난 "UTF-8로 읽을 수 없는 바이트가 있습니다."가 `file` 이름만 단 채로 남았다. `spec_read_errors`는 그 이름이 `in_spec`(벡터 파일의 이름 포함)에 있다고 보고 남겼다. RED 커밋에서 책 묶음과 음악 묶음(`files.sentences`·`files.scenes`)의 경로는 리포트와 같은 detail로 422였고, 검증은 `book=None`·`tracks=None`이었다.
- 리포트가 권한 대로 어댑터는 그대로 두고 검증에서 가른다. 규격 안 문자열 키(JSONL 키)가 같은 이름을 가리키면 지금처럼 남긴다. 벡터 파일로 읽지 못했으면(`vector_files`에 없음) 그 이름의 오류도 모두 남긴다. 벡터의 읽기 오류와 JSONL의 읽기 오류가 이름으로 구별되지 않기 때문이다.

### TST-2 상세

- BEH-3의 로그 부분을 함께 고쳤다(아래 "사람 판단 필요"의 BEH-3). `_create_client`가 `BotoCoreError`가 아닌 `ValueError`를 받으면 메시지에 `R2_ACCOUNT_ID를 접속 주소의 호스트로 쓸 수 없다`를 넣는다. 그래서 로그와 예외가 그 값의 이름을 담는다. 값은 넣지 않는다.
- `BotoCoreError`를 먼저 받는다. botocore의 `InvalidRegionError`와 `UnknownEndpointError`는 `ValueError`이기도 해서, 순서가 거꾸로이면 계정 ID와 상관없는 실패에도 `R2_ACCOUNT_ID`라고 적게 되기 때문이다. 액세스 키나 비밀값에 줄바꿈, 공백, 5000자, 한글을 넣어 만들어 보았고 모두 클라이언트가 만들어졌다. 그러니 `ValueError`가 나는 입력은 계정 ID뿐이다.
- RED 커밋에서는 `R2_ACCOUNT_ID` 단언에서 빨갰다. 이 테스트의 나머지 단언(`ValueError`, "비어 있" 없음)은 그때도 초록이었다. 테스트의 결함이므로 아래의 돌연변이로 확인했다.

## 기각했다

없음

## 사람 판단 필요

| ID | 심각도 | 무엇을 정해야 하는가 | 선택지 |
|---|---|---|---|
| BEH-2 | minor | 같은 새 곡을 서로 다른 음원으로 담은 묶음 둘이 경합하면 뒤의 것이 500이다. API.md 4.9절 1010행("그다음 `version_no`를 받는다")과 873행(음원 이름을 바꾸면 `BUNDLE_INVALID`) 어느 쪽과도 맞지 않는다 | A: 500을 받아들이고 API.md·testcase.md·ADR-065에 적는다 / B: 경합도 `BUNDLE_INVALID`로 응답하게 코드와 E5 S5.4를 바꾼다 |
| BEH-3 | minor | 형식이 틀린 `R2_ACCOUNT_ID`일 때의 동작(서버는 뜨고 음원을 쓰는 경로만 500)이 CONFIGURATION 3.5절에 없다. 로그의 이름은 고쳤고(`81ac48f`), 남은 것은 문서의 규칙이다 | A: 3.5절에 "비었을 때와 같이 동작한다"를 한 문장 더한다 / B: 시작할 때 형식을 검사해 서버가 뜨지 않게 한다 |

### BEH-2 상세

- 무인 처분이 고치지 않은 이유. 리포트가 권한 수정은 API.md 4.9절에 문장을 더하고 ADR-065에 "받아들인다"는 경위를 남기는 것이다. 이는 결정을 맡은 문서를 지금의 코드에 맞추는 일이다. 1차 `fix-1.md`의 "새로 발견한 것" 1도 "이 경합도 적을지는 사람이 정한다"로 남겼다.
- A(리뷰 권장). 코드는 그대로 둔다. 바뀌는 곳은 셋이다.
  - API.md 4.9절 1010행 옆에 한 문장을 더한다. 예: "같은 새 곡을 서로 다른 음원 파일로 담은 묶음 둘이 동시에 올라오면 나중의 요청은 `500 INTERNAL_ERROR`이고 아무것도 적재되지 않습니다."
  - testcase.md "이 Epic에서 판정하지 않는 것"의 332행 옆에 한 줄을 더한다.
  - ADR-065 근거의 마지막 항목(동시 적재의 500)에 이 경합도 받아들인다는 것을 더한다.
  - 기존 동작을 설명하는 한 문장이므로 계약 PR을 따로 열지 않고 phase PR에 넣을 수 있다.
- B. 저장소가 `RuntimeError` 대신 도메인 예외를 올리고, service가 그것을 `tracks.jsonl`의 그 곡 줄을 가리키는 `BUNDLE_INVALID`로 바꾼다. E5 S5.4의 "저장 중에 난 예외도 `BUNDLE_INVALID`로 바꾸지 않습니다"와 어긋나므로 Epic 문서도 바뀌고, 4.9절의 응답 경로가 바뀌므로 DEVELOPMENT.md 6.4절의 계약 절차를 따른다.

### BEH-3 상세

- 무인 처분이 고치지 않은 이유. 3.5절에 문장을 더하는 것은 설정값의 규칙을 더하는 일이다. ADR-064가 "서버는 뜨고 음원을 쓰는 기능만 실패한다"를 고른 것은 값이 **비어 있을 때**이다. 그 근거도 CI와 토큰이 없는 개발자의 환경이 값 없이 뜨는 것이었다. 형식이 틀린 값에도 같은 동작을 쓸지는 1차 COR-3의 무인 처분이 정했고, 사람이 정한 기록은 없다.
- 이미 고친 것. `UnusableObjectStorage`의 로그와 예외가 `R2_ACCOUNT_ID`라는 이름을 담는다(위 TST-2 상세). A와 B 어느 쪽에도 해가 없는 변경이다.
- A(리뷰 권장). 3.5절의 "네 값 가운데 하나라도 비어 있어도…" 문단에 한 문장을 더한다. 예: "`R2_ACCOUNT_ID`가 접속 주소의 호스트로 쓸 수 없는 값이면 비어 있을 때와 같이 동작하며, 로그에 그 이름을 남깁니다."
  - 리포트가 주의한 대로 "형식이 틀리면"으로 넓게 쓰지 않는다. `a@b`, `a#b`, `a/b`는 클라이언트가 만들어지고 다른 호스트로 서명된다.
  - 이 동작을 ADR-064의 연장으로 볼지는 사람이 정한다. 연장으로 보면 경위를 ADR-064에 한 줄 남긴다.
- B. 설정 클래스가 `R2_ACCOUNT_ID`의 형식을 검사해서, 맞지 않으면 서버가 시작하지 않게 한다. `UnusableObjectStorage`를 없애고 3.5절에 형식의 규칙을 적는다. 시작을 막는 범위를 정하려면 ADR-064의 "값이 비어 있을 때" 후보 비교와 같은 따짐이 필요하다.

## 커밋

`c8fad10` RED(BEH-1 · BEH-3 · TST-2) · `81ac48f` 코드(BEH-1 · BEH-3의 로그 · TST-1 · TST-2) · `03c139c` 문서(ARC-1 · ARC-2)

RED 커밋에서 새로 쓴 테스트 10개가 모두 기대한 이유로 빨갰다.

- BEH-1의 6개: 경로는 벡터 파일의 JSONL 읽기 오류로 422였고, 검증은 오류가 없는데도 `book`과 `tracks`가 `None`이었다.
- 저장소의 4개: `assert 'R2_ACCOUNT_ID' in 'R2의 설정값으로 음원 저장소를 쓸 수 없다: 음원 저장소의 클라이언트를 만들지 못했다 (ValueError)'`로 빨갰다.
- TST-1의 테스트는 지금의 코드에서 초록이어야 하는 테스트다. 그래서 RED 커밋에 넣지 않고 코드 커밋에 넣었다. 1차의 TST-2·SEC-1과 같은 처리다.

## 검증

`scripts/check.sh --all`을 문서 커밋 뒤에 돌렸다.

| 명령 | 결과 |
|---|---|
| `ruff check` | exit 0 |
| `ruff format --check` | exit 0 |
| `pyright` | exit 0 — 오류 0, 경고 0 |
| `pytest` | 3508개 통과, 건너뜀 0 (처분 전 3501개). testcontainers로 띄운 PostgreSQL+pgvector의 통합 테스트를 포함한다 |

- 돌연변이 반증 (모두 넣어 본 뒤 복사본으로 되돌렸다):
  - TST-1: `app/music/repository.py`의 `if refused:`를 `if not written:`으로 바꿨다. 새 테스트는 `DID NOT RAISE RuntimeError`로 빨갰고, 1차의 두 재현 테스트는 리포트대로 초록이었다.
  - TST-2: `object_storage_from_settings`가 `UnusableObjectStorage` 대신 `UnconfiguredObjectStorage(["R2_ACCOUNT_ID"])`를 돌려주게 했다. 또 이유를 빈 문자열로 넘기게 했다. 둘 다 `ValueError` 단언에서 빨갰다. 메시지에 boto3 예외의 본문(계정 ID가 든 주소)을 넣었을 때는 계정 ID 값 단언에서 빨갰다.
  - BEH-1의 과잉 필터링: 두 가지를 넣어 보았다. `ignored = outside - in_spec`(벡터 파일 이름을 따로 보지 않음)과, `vector_files`를 보지 않고 벡터 파일 이름이면 늘 빼는 변형이다. 둘 다 1차의 가드 `test_read_errors_keep_the_book_files_even_if_a_key_outside_the_spec_names_them_too`(벡터 파일을 읽지 못한 경우)가 빨갰다.
- 실행으로 확인한 것:
  - `_create_client`에 계정 ID는 정상인 채로 액세스 키와 비밀값만 이상한 값(줄바꿈, 공백, 5000자, 한글)을 넣었다. 모두 클라이언트가 만들어졌고, `bad id`만 `ValueError`였다.
  - botocore의 예외 가운데 `ValueError`이기도 한 것을 찾았다. `InvalidRegionError`와 `UnknownEndpointError`였다.
  - ARC-1·ARC-2: `tests/infra`와 `tests/support`가 모두 초록이다(1103개). 바꾼 README 문장을 단언하는 테스트가 없다는 리포트의 진술과 맞다. "로컬에서 음원 기능 쓰기" 절의 네 키 이름과 "곡 지우기" 절의 `audio/`는 그대로 있다.

## 새로 발견한 것

- 규격 밖 JSONL 키가 그 묶음의 벡터 파일을 가리키고 그 벡터 파일이 깨져 있으면, 422의 detail에 같은 파일의 오류가 둘 실린다. "UTF-8로 읽을 수 없는 바이트가 있습니다."(규격 밖 키로 JSONL로 읽은 것)와 "Parquet 파일로 읽을 수 없습니다."(벡터 파일)다. `ZipBundleReader`와 `spec_read_errors`로 직접 확인했다. 묶음은 맞게 거부되고 군더더기 오류 하나가 더할 뿐이며, 이름만으로는 두 오류를 가를 수 없다. 고치지 않았다.
- 전례: 이번 라운드는 minor뿐이므로 `.claude/skills/phase-review/references/dimensions.md`에 더하지 않았다.

<!-- disposition: fixed=5 rejected=0 needs-human=2 -->
