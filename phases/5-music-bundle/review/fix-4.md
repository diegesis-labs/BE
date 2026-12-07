# 5-music-bundle 리뷰 처분 — 4차

> `review-4.md`의 결함 5건(critical 0 · major 1 · minor 4)에 대한 처분. 2026-12-07.
> 고친 것 5건, 기각 0건, 사람 판단 필요 0건. ARC-1과 TST-3은 무인 처분이 사람 판단으로 넘겼고, 사용자가 2026-12-07에 둘 다 A로 정한 뒤 대화형 세션이 고쳤다.

## 고쳤다

| ID | 심각도 | 처분 | 커밋 |
|---|---|---|---|
| TST-1 | major | 마이그레이션을 끝까지 적용한 testcontainers DB에서 `pg_get_constraintdef`로 `ck_tracks_license_allowed`를 읽고, 따옴표 안의 값 집합이 `ALLOWED_LICENSES`, `EXPECTED_LICENSES`와 같은지 단언한다. `tests/music/test_models.py::test_the_migrated_constraint_allows_the_same_licenses_as_the_validation` | `2837a8f` |
| TST-2 | minor | 가지를 남기고 테스트를 두었다. 꼴이 맞는 계정 ID에서 `Session.client`가 순수한 `ValueError`를 던져도 `UnusableObjectStorage`가 되고, 이유에 `ValueError`가 있으며 `R2_ACCOUNT_ID`·계정 ID·토큰이 없는지 본다. 그 이유를 맞추려고 두 `except`를 `except (BotoCoreError, ValueError)` 하나로 합쳤다. `tests/adapters/test_storage.py::test_value_error_after_the_account_id_check_does_not_name_it` | `472a337` `0dbf1e9` `dc0269b` |
| ARC-2 | minor | E5 "닫은 결정"의 D-62 행에서 "라이선스와 관계없이 받고"를 빼고, 2026-12-07의 ADR-067 행(SPDX 식별자, 라이선스 목록, 검증과 `CHECK` 제약)을 더했다. 기록된 곳은 지금의 두 기록 문서대로 "ADR-067, D-62"로 적었다 | `cce6bb8` |

### TST-1 상세

- 리포트의 진술대로였다. 기존의 목록 비교(`test_the_validation_and_the_constraint_allow_the_same_licenses`)는 모델의 `sqltext`만 읽는다. DB 쪽 두 테스트는 서른두 값이 들어가는지와 정해 둔 거부 값이 막히는지만 본다.
- 지금의 코드는 맞으므로 새 테스트는 처음부터 초록이다. 그래서 RED 커밋을 두지 않았고, 아래의 돌연변이로 반증했다.
- 리포트의 근거에 있던 "모델의 식을 `lower(license) IN (…)`으로 바꿔도 초록"은 고치지 않았다. 모델의 `CHECK`는 DB에 걸리지 않고, 리포트의 해결 제안도 마이그레이션 쪽만 든다.

### TST-2 상세

- 리포트의 진술대로였다. 네트워크 없이 실제 boto3로 클라이언트를 만들어 봤다. 계정 ID `0123…`에 액세스 키·비밀값 여덟 가지(줄바꿈, U+0000, 한글, 5,000자, 공백, `:`/`?`/`#`가 든 값 등)의 64가지 조합을 넣었고, 따로 꼴이 맞는 계정 ID 셋(대문자, `F`×32, `0`×32)을 넣었다. 예외가 하나도 나지 않았다. 지금의 boto3로는 설정값으로 이 가지에 닿지 않는다.
- 가지를 지우지 않은 이유: `object_storage_from_settings`의 docstring은 "설정이 어떻든 만드는 일은 실패하지 않는다"고 하고, 이 의존성은 음원을 쓰지 않는 경로도 먼저 푼다. 앞으로의 boto3가 `ValueError`를 던지면 그 경로들이 500이 된다.
- 메시지를 바꾼 이유: 계정 ID의 꼴은 이미 검사했으므로, 이 가지의 원인을 "R2_ACCOUNT_ID를 호스트로 쓸 수 없다"고 적는 것은 틀린 이유다(리포트의 "영향(추정)"). 새 테스트는 옛 코드에서 `assert "R2_ACCOUNT_ID" not in message`로 빨갰다.
- `dc0269b`는 합친 가지 때문에 낡은 3차 테스트(`test_botocore_failure_unrelated_to_the_account_id_does_not_name_it`)의 docstring 한 문장을 고친 것이다. 단언은 바꾸지 않았다.

## 기각했다

없음

## 사람이 정한 것

무인 처분이 아래 표로 넘겼고, 사용자가 두 항목 모두 A로 정했다(2026-12-07).

| ID | 심각도 | 정한 것 | 처분 |
|---|---|---|---|
| ARC-1 | minor | A: 받는 범위는 비기술적 결정이다 | `docs/DECISIONS.md`에 D-66을 새로 쓰고, D-62의 괄호 문장을 "첫 문장은 D-66이 대체했습니다"로 바꿨다. ADR-067은 범위를 D-66으로 링크하고 표기, 목록의 값, 막는 자리를 맡는다. E5 "닫은 결정", testcase.md, AI_CONTRACT.md 3.2절, INFRA.md의 가리킴을 D-66으로 맞췄다 |
| TST-3 | minor | A: U5를 뺀다 | MANUAL의 U5 행과 체크 항목, `sample-music-bad-license.zip`을 만드는 줄, Postman 컬렉션의 U5 요청을 지웠다. 같은 내용은 `tests/admin/test_router_music_integration.py::test_license_outside_the_allowed_list_is_bundle_invalid_and_nothing_is_saved`가 본다 |

아래는 무인 처분이 넘길 때 적은 내용이다.

### ARC-1 상세

- **무인 처분이 고치지 않은 이유**: 두 선택지 모두 결정을 맡은 문서(`docs/DECISIONS.md`, `docs/ADR.md`)를 고친다. 어느 쪽인지는 결정의 종류를 정하는 일이라 문서로 정해지지 않는다.
- **확인한 것**: ADR-067을 들인 `ae68ccf`의 커밋 메시지, ADR-067의 근거, `fix-3.md`, 이 세션까지의 기록에서 "D-62를 이렇게 적기로 했다"는 사용자의 결정을 찾지 못했다. 리포트의 추정은 확인되지 않았다.
- **A. 비기술적(제품의 범위)으로 본다**:
  - DECISIONS.md 끝에 2026-12-07의 새 D-번호를 둔다. 내용은 "받는 라이선스는 CC 계열과 퍼블릭 도메인의 라이선스 목록으로 좁히고, 목록 안에서는 조건과 관계없이 받는다. D-62의 첫 문장을 대체한다"이다.
  - D-62의 괄호 문장을 지우고 "(2026-12-07에 D-xx가 대체했습니다.)"만 남긴다.
  - ADR-067에서는 범위를 정하는 문장(재검토 조건의 "CC가 아닌 라이선스의 곡 …")을 그 D-번호로 링크하고, 표기와 막는 자리만 남긴다.
  - E5 "닫은 결정"의 2026-12-07 행의 기록된 곳을 "ADR-067, D-xx"로 고친다.
- **B. 기술적으로 본다**:
  - D-62의 괄호 문장을 지운다. "기술적 결정이 바뀌어도 `DECISIONS.md`는 고치지 않는다"는 규칙 때문이다.
  - 그러면 D-62의 "라이선스의 종류와 관계없이 받습니다"는 기록 그대로 남고, 좁힌 범위는 ADR-067에만 있다.
  - E5 "닫은 결정"의 2026-12-07 행의 기록된 곳에서 D-62를 뺀다.
- **권하는 것**: A다. 어떤 음원을 받을지는 D-22·D-57·D-62와 같은 제품 범위의 결정이고, 지금 D-62 칸 안에서 첫 문장과 괄호 문장이 서로 반대로 읽힌다. B를 고르면 DECISIONS.md만 읽은 사람은 여전히 "라이선스와 관계없이 받는다"고 읽는다.

### TST-3 상세

- **무인 처분이 고치지 않은 이유**: MANUAL.md의 항목은 사람이 다룬다(review-fix 5절). U5의 이유는 "사람이 Postman으로 직접 보기로 했다"로 끝나서, 사람이 정해 더한 항목일 수 있다. 리포트도 "빼기 전에 사람에게 확인한다"고 적었다. 그리고 워킹트리의 MANUAL.md에는 사람이 고치는 중인, 커밋하지 않은 변경이 있다(262행).
- **확인한 것**: `tests/admin/test_router_music_integration.py:486`의 `test_license_outside_the_allowed_list_is_bundle_invalid_and_nothing_is_saved`가 실제 경로와 마이그레이션을 적용한 PostgreSQL에서 `422 BUNDLE_INVALID`, 그 줄, `reason`의 `license`, 음악 행이 없음, 저장소에 묻지 않음을 단언한다. 그리고 422는 검증이 저장 전에 내므로, 응답으로는 `CHECK` 제약이 있는지 알 수 없다. 이번 TST-1의 테스트가 그 제약을 직접 본다.
- **A. U5를 뺀다**: MANUAL의 표에서 U5 행과 체크 항목을 지운다. `samples/sample-music-bad-license.zip`을 만드는 부분과 `manual.postman_collection.json`의 그 요청도 함께 뺄지 정한다. 테스트로 덮였으므로 **MANUAL의 그 항목을 지워도 된다.**
- **B. 이유를 고쳐 남긴다**: 이유에서 "고친 마이그레이션의 제약과"를 지운다. E·G 항목처럼 "compose로 빌드한 서버에서 이 묶음이 `422`이고 T1의 `version_count`가 그대로인 것을 종단으로 본다"로 고친다. 그리고 사람이 확인해 체크한다.

## 커밋

`2837a8f` 테스트(TST-1) · `472a337` RED(TST-2) · `0dbf1e9` 코드(TST-2) · `dc0269b` 테스트 docstring(TST-2) · `cce6bb8` 문서(ARC-2)

## 검증

`scripts/check.sh --all`을 `cce6bb8`에서 돌렸다(157초). 그 뒤의 `dc0269b`는 테스트의 docstring만 고쳤고, `ruff check`, `ruff format --check`, `tests/adapters/test_storage.py`(76개 통과)를 다시 돌렸다.

| 명령 | 결과 |
|---|---|
| `ruff check` | exit 0 |
| `ruff format --check` | exit 0 — 200파일 |
| `pyright` | exit 0 — 오류 0, 경고 0 |
| `pytest` | exit 0 — 3610개 통과, 건너뜀 0 (처분 전 3608개). testcontainers로 띄운 PostgreSQL+pgvector의 통합 테스트를 포함한다 |

- **돌연변이 반증**: 모두 `.git` 없이 복사한 `/tmp/claude-review-fix-5mb-r4.ybBI/`에서 했다. 원본 레포의 `migrations/`와 `app/`는 바꾸지 않았다.
  - TST-1, 리포트의 변형: 마이그레이션의 `CHECK`에만 `'CC-BY-3.5'`를 더했다. 그다음 따로 `'GPL-3.0-only'`를 더했다. 두 경우 모두 `tests/music/test_models.py`의 39개 가운데 새 테스트 하나만 빨갰다(`Extra items in the left set: 'CC-BY-3.5'`). 나머지 38개는 초록이었고, 리포트의 진술과 맞다. 마이그레이션을 되돌리자 39개가 모두 초록이었다.
  - TST-2, 리포트의 변형 둘과 옛 코드: `tests/adapters/test_storage.py`의 76개 가운데 새 테스트 하나만 빨갰다. 되돌리자 76개가 모두 초록이었다.
    - `ValueError`를 받지 않음(`except BotoCoreError`만 남김): 예외가 `object_storage_from_settings` 밖으로 샜다
    - 메시지에 원래 예외의 메시지를 넣음(`{exc}`): 계정 ID와 토큰이 이유에 남았다
    - `ValueError`만 따로 받아 `R2_ACCOUNT_ID`를 적는 옛 꼴: `R2_ACCOUNT_ID`가 이유에 남았다
- **실행으로 확인한 것**:
  - TST-2: 위 상세의 64가지 조합과 계정 ID 셋. 실제 boto3로 클라이언트를 만들어 `ValueError`가 나지 않음을 봤다.
  - ARC-2: `tests/infra`와 `tests/support`가 모두 초록이다(1103개).

## 새로 발견한 것

- 워킹트리의 `phases/5-music-bundle/MANUAL.md` 262행에 사람이 고친, 커밋하지 않은 변경이 처분 전부터 있다. S1의 `Access-Control-Allow-Origin`을 "없다"에서 "있다. http://localhost:5173"으로 고쳤다. 이 처분의 커밋에 넣지 않았고 그대로 두었다. 그래서 처분이 끝나도 워킹트리가 깨끗하지 않다.
- 전례: TST-1(major)을 `.claude/skills/phase-review/references/dimensions.md`의 test coverage 전례에 한 줄 더했다.

<!-- disposition: fixed=5 rejected=0 needs-human=0 -->
