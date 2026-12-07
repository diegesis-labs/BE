# 5-music-bundle 리뷰 처분 — 1차

> `review-1.md`의 결함 11건(critical 0 · major 3 · minor 8)에 대한 처분. 2026-12-06.
> 고친 것 11건, 기각 0건, 사람 판단 필요 0건.

## 고쳤다

| ID | 심각도 | 처분 | 커밋 |
|---|---|---|---|
| BEH-1 | major | 검증이 읽기 오류 가운데 그 종류의 규격에 있는 파일의 것만 `read_errors`로 고르고(`validation_common.spec_read_errors`), service는 그것만 거부 사유로 센다. 재현은 `tests/admin/test_router_integration.py`·`test_router_music_integration.py`·`test_service.py`·`test_validation.py`·`test_music_validation.py`의 BEH-1 테스트 | `2a31684` `42870e4` |
| COR-1 | major | `tracks` upsert에 `where=storage_key == excluded.storage_key`와 `RETURNING id`를 달고, 갱신되지 않은 곡이 있으면 `RuntimeError`를 올린다. 재현은 `tests/music/test_repository.py::test_concurrent_save_of_a_new_track_with_another_key_is_refused` | `2a31684` `42870e4` |
| TST-1 | major | 문장 기록기가 executemany를 매개변수 묶음마다 한 번씩 센다(`tests/support/statements.py`). 재현은 `tests/support/test_statements.py::test_recorded_statements_counts_executemany_once_per_parameter_set` | `2a31684` `42870e4` |
| COR-3 | minor | `_create_client`가 `ValueError`도 포트의 예외로 바꾸고, 그때 `object_storage_from_settings`가 부를 때마다 실패하는 `UnusableObjectStorage`를 넣는다. 재현은 `tests/adapters/test_storage.py`의 COR-3 테스트(계정 ID 넷)와 `test_router_music_integration.py::test_r2_account_id_unusable_as_a_host_fails_only_the_audio_paths` | `2a31684` `42870e4` |
| COR-4 | minor | `referenced_tracks`를 `asyncio.to_thread`로 돌린다. 재현은 `tests/admin/test_service.py::test_collecting_the_referenced_tracks_runs_off_the_event_loop` | `2a31684` `42870e4` |
| TST-2 | minor | `is_excluded`가 true인 곡의 곡 하나 응답(라우터 단위)과 목록·곡 하나 응답(통합)을 단언하는 테스트를 더했다 | `42870e4` |
| SEC-1 | minor | 검출기 테스트의 계정 ID 꼴 값을 `"ab" * 16`로 만든 값으로 바꿨다. 실제 값과의 대조는 아래 "실행으로 확인한 것" | `42870e4` |
| ARC-2 | minor | README의 R2 값이 비었을 때의 동작과 `.env.prod`의 필수 값, API.md 4.7절의 CORS 규칙을 정보를 맡은 절(CONFIGURATION 3.5·4.2절, INFRA 3.3절)로 가는 링크로 바꿨다. README 테스트는 링크와 4.2절의 필수 값을 본다 | `b4b4c8d` |
| ARC-3 | minor | CONFIGURATION 4.2절의 "`R2_`로 시작하는 네 값은 … E5부터 필수입니다"를 지웠다 | `b4b4c8d` |
| TST-4 | minor | 커밋은 소급하지 않는다. `.claude/commands/harness.md`의 step 설계 규칙 10에 "로직을 옮기며 넓히는 리팩터링 step도 RED를 남기게 지시한다"를 더했다 | `b4b4c8d` |
| BEH-3 | minor | 사용자가 A로 정했다(코드를 계약에 맞춘다). `inspect_tracks`는 찾을 말을 담을 수 없을 때에만 문장 없이 `0`을 돌려주고, 64비트를 넘는 `offset`이나 `limit`에는 수만 세고 쪽을 비운다. `ports.py`의 `TrackInspector` docstring, TC-5.5.11 테스트, `test_values_the_database_cannot_hold_are_not_sent`의 기대를 함께 고쳤다 | `b8903e6` `6a51de0` |

### BEH-1 상세

- 리포트의 진술대로였다. `app/adapters/bundle.py:41`이 네 키를 모두 읽고, `app/admin/service.py`가 `bundle.errors`를 통째로 합쳤다. 또 검증도 `bundle.errors`가 있으면 책과 곡을 `None`으로 두었으므로(`validation.py`, `music_validation.py`) service만 고쳐서는 닫히지 않았다.
- 어댑터는 그대로 두었다. step5.md의 반증 조건이 "어댑터는 `bundle_type`을 보지 않는다"를 테스트로 고정했고, ADR-048은 어댑터가 "읽을 수 있는가"만 판단한다고 정했다. 그래서 규격을 아는 검증이 고른다.
- 고르는 규칙은 "규격에 없는 키에만 적힌 파일의 오류를 뺀다"이다. 규격에 있는 키도 같은 이름을 가리키면 남긴다. 기준이 되는 키 목록은 무시한 필드를 가르는 `_FILES_FIELDS`를 그대로 쓰므로, "그 키가 무시한 필드다"와 "그 파일의 오류를 응답하지 않는다"가 갈라지지 않는다.
- 기존 테스트 하나의 기대를 바꿨다. `test_service.py::test_book_shaped_bundle_marked_music_is_checked_as_a_music_bundle`은 `bundle_type`만 `music`인 책 묶음에서 `scenes.jsonl`의 읽기 오류가 detail에 실리기를 기대했다. `files.scenes`는 음악 묶음의 규격에 없는 키이므로, 이 기대가 바로 이 결함이다. 지금은 detail이 음악 묶음 검증의 오류와 정확히 같기를 기대한다. RED 커밋에서 이 변경이 빨간 것을 확인했다.

### COR-1 상세

- 리뷰가 낸 두 방법 가운데 upsert의 `where`를 골랐다. 갱신하지 않은 행도 `ON CONFLICT DO UPDATE`가 잠그며, 잠근 뒤의 값으로 견준다. `RETURNING`을 같은 문장에 붙였으므로 문장의 수는 늘지 않는다(TC-5.1.14가 그대로 초록).
- 예외는 `RuntimeError`이고 메시지에는 곡 ID만 넣는다. E5 S5.4가 "저장 중에 난 예외도 `BUNDLE_INVALID`로 바꾸지 않는다"고 정했으므로, 경합한 둘째 적재는 `500`이 되고 트랜잭션이 되돌려진다.
- 기존 테스트 하나의 기대를 바꿨다. `test_saving_a_track_again_keeps_its_storage_key_even_if_another_key_is_given`은 다른 키로 다시 저장하면 버전 2가 만들어지고 키는 그대로이기를 기대했다. 이것이 경합에서 남의 음원에 구간을 붙이는 동작 그 자체다. 이름을 `test_saving_a_track_again_with_another_key_is_refused_and_keeps_its_key`로 바꾸고, 예외가 나며 `tracks`와 버전이 그대로이기를 기대한다. 키를 덮어쓰는 구현은 여전히 빨갛다.

## 기각했다

없음

## 사람 판단 필요

없음. 무인 처분이 넘긴 항목은 사용자(백엔드 담당자)가 2026-12-06에 정했고, 위의 "고쳤다" 표로 옮겼다. 아래의 상세는 넘길 때의 기록이다.

### BEH-3 상세

- 무엇이 어긋나 있는가. `app/music/repository.py`의 `inspect_tracks`는 `offset`이나 `limit`이 bigint에 담기지 않으면 문장을 하나도 보내지 않고 `InspectedTrackPage(total_count=0, tracks=())`를 돌려준다. 포트의 docstring(`app/core/ports.py`의 `TrackInspector`)도 그렇게 적었다. 반면 API.md 4.12절은 `total_count`가 `q`에 맞는 곡 전체의 수라고 적었고, E5 S5.5는 "건너뛸 수가 그 수 이상이면 곡들은 빈 목록이고 수는 그대로"라고 적었다.
- 무인 처분이 고치지 않은 이유. step12.md 47행이 "64비트 정수를 넘는 `offset`을 받으면 문장을 보내지 않고 … 빈 쪽(전체의 수 `0`)을 돌려준다"고 명시했다. 그리고 `tests/music/test_repository_inspector.py`의 TC-5.5.11 테스트와 `test_values_the_database_cannot_hold_are_not_sent`가 그것을 단언한다. 고치려면 닫힌 step의 설계를 뒤집고 그 step이 정한 단언 둘을 바꿔야 한다. 문서끼리 어긋나므로 사람이 정한다.
- A(권장): 찾을 말을 담을 수 없을 때만 지금처럼 문장 없이 `0`을 돌려준다. `offset`이나 `limit`을 담을 수 없으면 count 문장은 보내고 쪽만 비운다. 바뀌는 것은 `inspect_tracks` 몇 줄, `ports.py`의 docstring 두 곳(`InspectedTrackPage`, `TrackInspector`), 위 두 테스트의 기대(전체의 수가 실제 수이고, 담을 수 없는 `offset`에는 count 문장 하나만 보냄)다. API.md와 E5는 그대로 맞다.
- B: API.md 4.12절에 "`offset`이 2^63 − 1을 넘으면 `total_count`는 `0`"을 적는다. 계약이 바뀌므로 프론트엔드 담당자의 리뷰를 받는다(DEVELOPMENT.md 6.4절). 코드와 테스트는 그대로다.

## 커밋

`2a31684` RED(BEH-1 · COR-1 · COR-3 · COR-4 · TST-1) · `42870e4` 코드(BEH-1 · COR-1 · COR-3 · COR-4 · TST-1 · TST-2 · SEC-1) · `b4b4c8d` 문서(ARC-2 · ARC-3 · TST-4)

RED 커밋에서 새로 쓴 테스트는 모두 기대한 이유로 빨갰다. BEH-1은 검증이 책과 곡을 돌려주지 않거나 경로가 규격 밖 파일의 오류로 422를 냈다. COR-1은 `DID NOT RAISE RuntimeError`였다. COR-3은 boto3의 `ValueError: Invalid endpoint`로, 경로에서는 책 묶음이 500이었다. COR-4는 곡 파일을 훑은 스레드가 이벤트 루프의 스레드였다. TST-1은 executemany 한 번이 문장 하나로 기록됐다. 과잉 필터링을 막는 BEH-1의 가드 테스트(`test_unread_book_file_is_reported_even_if_a_key_outside_the_spec_names_it_too`)는 RED 커밋에서도 초록이다. 이 테스트는 재현 테스트가 아니라 가드이고, 아래의 돌연변이로 확인했다.

## 검증

`scripts/check.sh --all`을 문서 커밋 뒤에 돌렸다.

| 명령 | 결과 |
|---|---|
| `ruff check` | exit 0 |
| `ruff format --check` | exit 0 |
| `pyright` | exit 0 — 오류 0, 경고 0 |
| `pytest` | 3501개 통과, 건너뜀 0 (처분 전 3480개). testcontainers로 띄운 PostgreSQL+pgvector의 통합 테스트를 포함한다 |

- 돌연변이 반증 (모두 넣어 본 뒤 `git checkout`으로 되돌렸다):
  - TST-1: 벡터 저장을 `session.execute(insert(SegmentEmbeddingModel), list(chunk))`(executemany)로 바꾸니 TC-5.1.14가 `assert (2007 - 8) <= 20`로 빨갰다. 리뷰 때에는 같은 변경이 초록이었다.
  - TST-2: `get_track`의 응답을 `is_excluded=False`로 고정하니 라우터 단위와 통합 테스트가 빨갰다. 목록의 응답을 `is_excluded=False`로 고정하니 통합 테스트가 빨갰다.
  - BEH-1 가드: `spec_read_errors`가 언제나 빈 튜플을 돌려주게 하니 검증의 가드 테스트(`read_errors`가 비어 있음)와 service의 가드 테스트(`RuntimeError`)가 빨갰다.
  - ARC-2: README 절에서 4.2절로 가는 링크를 지우니, 또 CONFIGURATION 4.2절의 필수 값에서 `R2_SECRET_ACCESS_KEY`를 지우니, 바꾼 README 테스트가 각각 빨갰다. 두 파일은 복사본으로 되돌렸다.
- 실행으로 확인한 것:
  - SEC-1의 `(추정)`. 값을 출력하지 않도록 `grep -c`로 `.env.local`과 `.env.prod`(메인 체크아웃)에서 `9f3c2a1b…`가 나오는 횟수를 셌다. 둘 다 `0`이다. 그러니 설정해 둔 실제 계정 ID는 아니다. 그리고 원격의 `feat-5-music-bundle`은 `abe0184`에 있어 이 phase의 커밋은 아직 공개되지 않았다.
  - COR-3의 경로. 소켓 감시를 건 통합 테스트에서 `R2_ACCOUNT_ID="bad id"`일 때 책 묶음은 200, `GET /api/admin/tracks`는 200, 정상 음악 묶음은 500이고 소켓 시도는 0이었다.

## 새로 발견한 것

- COR-1을 고친 뒤 "같은 새 곡을 서로 다른 음원으로 담은 묶음 둘이 동시에 올라오면 뒤의 것이 `500`"이 된다. testcase.md의 "판정하지 않는 것"과 API.md 4.9절은 다른 경합(서로 다른 두 곡이 같은 음원)의 `500`만 적었다. 이 경합도 적을지는 사람이 정한다. 고치지 않았다.
- COR-3을 고친 뒤 R2 값의 형식이 틀렸을 때의 동작(음원을 쓰는 경로만 `500`이고 로그에 이유가 남음)은 값이 비었을 때와 같다. CONFIGURATION.md 3.5절은 비었을 때만 적었다. 고치지 않았다.

<!-- disposition: fixed=11 rejected=0 needs-human=0 -->
