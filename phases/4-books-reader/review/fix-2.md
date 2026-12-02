# 4-books-reader 리뷰 처분 — 2차

> `review-2.md`의 결함 6건(critical 0 · major 0 · minor 6)에 대한 처분. 2026-12-02.
> 고친 것 6건, 기각 0건, 사람 판단 필요 0건.

## 고쳤다

| ID | 심각도 | 처분 | 커밋 |
|---|---|---|---|
| COR-1 | minor | `_from_real`이 자릿수마다 가장 가까운 표기 다음에 내림과 올림도 시험해 2^-96이 `1.2621775e-29`로 나온다. 재현 테스트는 `tests/books/test_repository_real.py`(power-of-two 등) | `ee2270f` `1586e25` |
| TST-1 | minor | `_from_real`을 직접 부르는 단위 테스트(독립 오라클로 고정 표본 1만여 개의 왕복과 가장 짧은 자릿수를 단언)와, 4~8자리 라벨을 더한 `INEXACT_LABELS`로 repository와 경로 통합 테스트를 돌린다 | `ee2270f` `9efbecc` `d3bb693` |
| TST-2 | minor | TC-4.2.3의 세 경우를 `BOOKS_LOADED_TOGETHER`(`tests/support/books.py`)로 옮겨 `inspect_books`에도 돌린다(`test_inspect_books_orders_books_loaded_at_the_same_time_by_id`) | `9efbecc` `d3bb693` |
| TST-3 | minor | 벡터 컬럼 검사를 별칭과 따옴표에 상관없이 식별자 `embedding`을 잡는 `(?<!\w)embedding(?!\w)`로 바꾸고, 이름 준 별칭·따옴표·별칭의 count를 검출기 테스트와 실제 문장 테스트에 더했다 | `9efbecc` `d3bb693` |
| TST-4 | minor | 두 통합 테스트(`tests/books/test_router_integration.py`, `tests/admin/test_books_router_integration.py`)의 200 챕터 응답에 caplog(DEBUG)로 본문과 캡션이 로그에 없는지 보는 테스트를 더했다 | `9efbecc` |
| ARC-1 | minor | 리포트가 짚은 도우미를 `tests/support/`의 `statements.py`, `books.py`, `inspected_books.py`, `imports.py`로 옮기고 각 도우미의 테스트를 같은 폴더에 두었다 | `f2b742c` |

### COR-1 상세

- 리포트가 짚은 원인 그대로였다. 2의 거듭제곱에서는 아래쪽 반올림 구간이 위쪽의 절반이라, 가장 가까운 8자리(`1.2621774e-29`)가 구간 밖이고 반대쪽(`1.2621775e-29`)이 같은 32비트 실수다.
- 수정은 `Decimal`로 읽은 값의 정확한 십진 전개를 자릿수마다 `ROUND_HALF_EVEN`, `ROUND_FLOOR`, `ROUND_CEILING`으로 잘라 차례로 시험한다. 가장 가까운 표기를 먼저 보므로, 고치기 전에 맞던 값은 결과가 같다.
- `Decimal`의 `quantize`는 무한대와 NaN에서 예외를 내므로, 0(부호 포함)과 함께 유한하지 않은 값은 그대로 돌려준다. 고치기 전의 코드도 이 값들을 그대로 돌려줬다. 묶음 경로로는 들어오지 않는다(리포트 "잘 된 것").
- 재현 테스트의 기대값은 구현과 다른 방법(`shortest_digits`)으로 구한다. 32비트 실수의 반올림 구간을 `Fraction`으로 정확히 구하고, 구간을 양쪽으로 4분의 1씩 넓힌 범위의 십진수를 자릿수가 적은 것부터 모두 시험한다.

### TST-1 상세

- 리포트는 "고정 시드"를 제안했다. 레포의 ruff가 `random` 모듈을 잡으므로(`S311`, ADR-027), 시드 대신 고정된 곱셈 규칙(`n * 2654435761 mod (0x3F800000 + 1)`)으로 [0, 1]의 비트를 고르게 골랐다. 여기에 모든 2의 거듭제곱과 10의 거듭제곱 및 그 이웃을 더해 2^-96이 반드시 들어간다. 부호는 양쪽을 모두 본다.
- 경로 통합 테스트(`tests/admin/test_books_router_integration.py:507`의 테스트)도 `INEXACT_LABELS` 여섯 쌍으로 parametrize하고, 응답 JSON의 표기까지 본다. 이 값을 두 파일이 함께 쓰므로 `tests/support/books.py`에 두었다(ARC-1과 같은 규칙).

### ARC-1 상세

- 옮긴 것:
  - `recorded_statements`, `recorded_commits`, `locks_rows`와 잠금 검출기 테스트 → `tests/support/statements.py`, `test_statements.py`. 기록 도우미에는 테스트가 없었으므로 문장의 순서와 커밋의 수를 보는 통합 테스트 둘을 더했다.
  - `with_reversed_scene_ids`, `store_book` → `tests/support/books.py`. 그 테스트는 `tests/support/test_books.py`에 더했다.
  - `full_inspector`, `sample_chapter`, `sample_version`과 이것들이 쓰는 값(`sample_book`, `another_book`, `another_version`, `at`, `FIRST_SENTENCE`, `CAPTION`) → `tests/support/inspected_books.py`. `tests/support/books.py`의 `another_book()`(저장할 책)과 이름이 겹쳐 모듈을 나눴다. 테스트는 `test_inspected_books.py`다.
  - `imported_modules`와 그 검출기 테스트 → `tests/support/imports.py`, `test_imports.py`. main에 있던 `tests/admin/test_router.py`의 정의를 옮긴 것이다.
- 한 파일만 쓰는 검출기(`reads_scenes`, `reads_vectors`)는 "여러 테스트가 함께 쓰는 도우미"가 아니므로 그 테스트 파일에 두었다.
- 남긴 것: 리포트가 "기존의 교차 import까지 함께 정리할지는 사람이 정한다"고 한 main의 `tests/infra/test_make_sample_bundles.py:50`, `tests/admin/test_validation_vectors.py:29`는 건드리지 않았다. `tests/admin/test_books_router_integration.py:32`도 main의 도우미 모듈(`tests/admin/test_router_integration.py`의 `add_admin_login` 등)을 가져오는 같은 무리이며, 리포트의 위치 목록에도 없어 그대로 두었다. 정리하려면 이 세 곳을 함께 옮긴다.

## 기각했다

없음

## 사람 판단 필요

없음

## 커밋

`ee2270f` RED(COR-1 · TST-1) · `1586e25` 코드(COR-1) · `f2b742c` 테스트(ARC-1) · `9efbecc` 테스트(TST-1 · TST-2 · TST-3 · TST-4) · `d3bb693` 문서(TST-1 · TST-2 · TST-3)

## 검증

`scripts/check.sh --all`, 처분의 마지막 커밋(`d3bb693`) 위에서 돌렸다. 통합 테스트는 testcontainers로 띄운 PostgreSQL과 pgvector에서 돌았다.

| 명령 | 결과 |
|---|---|
| `ruff check` | exit 0 — All checks passed |
| `ruff format --check` | exit 0 — 168 files already formatted |
| `pyright` | exit 0 — 0 errors, 0 warnings, 0 informations |
| `pytest` | exit 0 — 2552개 통과, 경고 1개(Starlette의 httpx DeprecationWarning) (처분 전 2498개) |

- 돌연변이 반증: 가짜 구현을 하나씩 넣고 해당 테스트만 돌린 뒤 되돌렸다(파일 해시로 복구 확인). 모두 빨갛고, 의도한 단언에서 실패했다.
  - COR-1·TST-1(단위): `_from_real`을 `round(value, 3)`, `.3g`, `.6g`, `round(value, 6)`, `.7g`로 → 각각 7~12개 실패. 고치기 전의 구현(가장 가까운 표기만) → power-of-two, negative-power, 표본 테스트 3개 실패
  - TST-1(통합): 같은 다섯 구현 → `round3`·`.3g`·`.6g`·`round6`은 repository와 경로 테스트의 4~8자리 두 쌍(4개), `.7g`는 `(0.12345679, 0.99999994)` 쌍(2개) 실패
  - TST-2: `inspect_books`의 `ORDER BY` 삭제, `created_at`만 남김 → a-book-b-book, six-books 실패. `COLLATE "C"`를 뺌 → code-point-order 실패
  - TST-3: `inspect_chapter`에 `aliased(SceneEmbeddingModel, name="v")`의 `count(v.embedding)` 질의, `name="vec"` 엔티티를 통째로 읽는 질의 → 둘 다 TC-4.4.10이 `assert not any(reads_vectors(...))`에서 실패
  - TST-4: `get_chapter`에 본문을, `inspect_chapter`에 본문을, 캡션만을 WARNING으로 남기는 줄 → 각각 새 통합 테스트가 caplog 단언에서 실패
- 실행으로 확인한 것: COR-1의 수정 구현을 레포 밖에서 같은 오라클과 [0, 1]의 32비트 실수 300,512개(곱셈 규칙 표본에 2와 10의 거듭제곱과 이웃을 더한 것)로 대조했다. 가장 짧지 않은 결과 0개, 왕복 실패 0개, 음수의 대칭 어긋남 0개였고, 고치기 전의 구현과 결과가 다른 값은 `0x0f800000`(2^-96) 하나였다. 리포트의 전수 검사 결과와 같다.

## 새로 발견한 것

- **컬럼 이름 없이 벡터를 읽는 문장은 TST-3의 검사로도 잡히지 않는다.** `SELECT * FROM scene_embeddings`나 `scene_embeddings.*`는 `embedding`이라는 글자가 없다. 리포트가 대안으로 든 "결과 컬럼의 타입을 보는" 방법은 하지 않았다. SQLAlchemy의 ORM 질의는 `*`를 쓰지 않으므로 리포트의 범위 밖으로 두었다.
- **`recorded_statements`가 기록 전에 한 번 접속해 두는 것이 무엇을 막는지 재현하지 못했다.** 옮기면서 그 접속을 지워 봤지만 `tests/support/test_statements.py`의 기록 결과가 같았다. 그래서 첫 접속의 문장을 단언하는 테스트는 넣지 않았고, 도우미의 동작과 docstring은 옮기기 전 그대로다.

<!-- disposition: fixed=6 rejected=0 needs-human=0 -->
