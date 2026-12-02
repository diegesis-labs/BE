# 4-books-reader 리뷰 처분 — 1차

> `review-1.md`의 결함 10건(critical 0 · major 1 · minor 9)에 대한 처분. 2026-12-02.
> 고친 것 10건, 기각 0건, 사람 판단 필요 0건.

## 고쳤다

| ID | 심각도 | 처분 | 커밋 |
|---|---|---|---|
| BEH-1 | major | REAL 값을 같은 32비트 실수가 되는 가장 짧은 십진 표기로 되돌리는 `_from_real`을 `_as_real`의 짝으로 두고 `inspect_chapter`가 쓴다. 재현 테스트는 `tests/books/test_repository_inspector.py::test_inspect_chapter_returns_labels_as_written_in_the_bundle`(4경우)와 `tests/admin/test_books_router_integration.py::test_scene_labels_are_the_values_written_in_the_bundle_even_when_real_cannot_hold_them` | `d6b4941` `3ae1614` `55cde71` |
| SEC-1 | minor | 두 조회 라우터의 docstring이 약속하는 것을 E4 "못 박을 것"대로 "본문(과 캡션)"으로 좁히고, 접근 로그에 경로의 책 ID가 남는다고 적었다 | `55cde71` |
| ARC-1 | minor | `docs/DEVELOPMENT.md` 4.2절 표에 `app/core/schemas.py` 행을 `app/core/database.py` 행과 같은 형식으로 더했다(경로 번호의 판정은 테스트를 먼저 쓴다) | `55cde71` |
| ARC-2 | minor | `E4-books-reader.md` 94줄의 import 규칙을 ADR-056·TC-4.5.12와 같게 "적재 경로와 조회 경로가 저장소와 의존성 함수를 가져오는 것뿐"으로 고쳤다 | `55cde71` |
| TST-1 | minor | 장면 ID의 사전 순서가 시작 문장의 순서와 반대인 책(`with_reversed_scene_ids`)으로 repository와 경로의 장면 순서를 본다(`test_inspect_chapter_orders_scenes_by_start_sentence_not_by_id`, `test_chapter_scenes_are_in_start_sentence_order_not_id_order`) | `3c124d5` |
| TST-2 | minor | 챕터를 3, 2, 1로 저장한 책을 `get_book`으로 읽어 1, 2, 3인지 본다(`test_get_book_orders_chapters_by_number_whatever_order_they_were_stored_in`) | `3c124d5` |
| TST-3 | minor | 잠금 검사를 네 세기를 모두 잡는 정규식 `locks_rows`로 바꾸고, SQLAlchemy가 만든 네 절로 검출기를 본다(`test_row_lock_detector_finds_every_lock_strength`) | `3c124d5` |
| TST-4 | minor | 벡터 컬럼 정규식을 `scene_embeddings(_\d+)?\.embedding`으로 넓히고, 별칭 문장과 `aliased()`로 실제로 보낸 문장을 검출기 테스트에 더했다 | `3c124d5` |
| TST-5 | minor | 두 챕터 경로의 단위 테스트에 caplog(DEBUG)로 200 응답의 본문 문장과 캡션이 로그에 없는지 보는 테스트를 더했다 | `3c124d5` |
| TST-6 | minor | TC-4.2.8의 모든 문장에 `scenes`·`scene_embeddings`(별칭 포함)가 없는지 단언하고, 검출기 테스트와 실제로 보낸 문장의 검출 테스트를 더했다 | `3c124d5` |

### BEH-1 상세

- 리포트의 해결 제안은 SQL의 `valence::text::float8`이었다. 그 방법은 세션의 `extra_float_digits`에 따라 결과가 달라지므로, 서버 설정과 상관없는 Python 쪽 변환을 골랐다. 유효 숫자를 1자리부터 늘려 `struct.pack("f", …)`가 같은 바이트가 되는 첫 표기를 고르고, 9자리면 언제나 같은 값으로 돌아온다.
- 무작위 32비트 실수 200,000개에서 `_from_real`의 결과가 원래의 32비트 실수와 다른 경우가 0개였다(실행으로 확인한 것).
- 리포트의 "사람이 정할 것"(API.md 4.11에 반올림된 값이 나온다고 적는 길)은 택하지 않았다. API.md 4.11이 "묶음에 적은 값"이라고 정했고 코드를 그 계약에 맞추면 되므로, 계약을 바꿀 이유가 없다.
- 리포트가 "이 리뷰가 판정하지 않은 것"에서 권한 대로 MANUAL A5의 `scene_0002`·`scene_0005` 라벨에 예시 묶음의 값(`scripts/make_sample_bundles.py`의 `LABELS[0]`, `LABELS[1]`)을 적었다. 체크 표시는 건드리지 않았다.

### SEC-1 상세

- 책 ID를 가릴 근거가 문서에 없다. E4 "못 박을 것"은 본문과 캡션만 요구하고, E3은 오히려 "로그에는 책의 ID, 버전 번호 … 를 남긴다"(`docs/backlog/epic-3/E3-book-bundle.md:112`)고 정했다. 그래서 필터를 넓히지 않고 코드의 약속을 좁혔다.
- `phases/4-books-reader/step3.md:82`, `step6.md:92`의 "책 ID를 로그에 남기지 않는다"는 닫힌 step의 금지사항이라 고치지 않았다. 두 step이 만든 코드 자체는 책 ID를 로그에 남기지 않으므로 그 금지사항을 어기지는 않는다.

### ARC-1 상세

- 리포트가 낸 두 길 가운데 문서 행을 택했다. 가드(`scripts/hooks/tdd-guard.sh`)는 무인 처분이 고치지 않는다. `app/core/database.py`도 4.2절에는 "판정은 테스트를 먼저 쓴다"고 적혀 있지만 가드는 통과시키는 같은 처지이므로, 이번 행은 그 전례와 같은 수준이다. 가드로도 막으려면 사람이 `tdd-guard.sh`와 `tdd-guard.test.sh`를 함께 고친다.

## 기각했다

없음

## 사람 판단 필요

없음

## 커밋

`d6b4941` RED(BEH-1) · `3ae1614` 코드(BEH-1) · `3c124d5` 테스트(TST-1 · TST-2 · TST-3 · TST-4 · TST-5 · TST-6) · `55cde71` 문서(BEH-1 · SEC-1 · ARC-1 · ARC-2)

## 검증

`scripts/check.sh --all`, 처분의 마지막 코드 커밋(`55cde71`) 위에서 돌렸다.

| 명령 | 결과 |
|---|---|
| `ruff check` | exit 0 — All checks passed |
| `ruff format --check` | exit 0 — 161 files already formatted |
| `pyright` | exit 0 — 0 errors, 0 warnings, 0 informations |
| `pytest` | exit 0 — 2498개 통과, 건너뜀 0개, 경고 1개 (처분 전 2476개) |

통합 테스트는 testcontainers로 띄운 PostgreSQL과 pgvector에서 돌았다.

- 돌연변이 반증: 리포트가 말한 가짜 구현을 하나씩 넣고 해당 테스트만 돌린 뒤 되돌렸다(파일 해시로 복구 확인). 10개 모두 빨갛고, 잠금·벡터·장면 검사는 의도한 단언(`assert not any(locks_rows/reads_vectors/reads_scenes …)`)에서 실패했다.
  - TST-1: `inspect_chapter`의 정렬을 `external_id.collate("C")`만으로 → 새 테스트 2개 실패
  - TST-2: `get_book`의 `ORDER BY chapter_no` 제거 → 새 테스트 실패
  - TST-3: `get_book`에 `with_for_update(key_share=True)`(FOR NO KEY UPDATE), `get_chapter`에 `with_for_update(read=True, key_share=True)`(FOR KEY SHARE), `inspect_chapter`에 FOR NO KEY UPDATE → TC-4.2.8, TC-4.4.10 실패
  - TST-4: `inspect_chapter`의 장면 질의에 `aliased(SceneEmbeddingModel).embedding`을 세는 부질의를 더함 → TC-4.4.10 실패
  - TST-5: 독자용 경로에 `logger.warning(paragraphs)`, 관리자용 경로에 캡션과 본문의 `logger.debug` → 새 테스트 각각 실패
  - TST-6: 독자용 `get_chapter`에 `scenes.caption` 부질의를 더함 → TC-4.2.8 실패
- 실행으로 확인한 것: BEH-1의 `_from_real`이 무작위 32비트 실수 200,000개를 모두 같은 32비트 값으로 되돌리는 것. SEC-1은 코드 변경이 docstring뿐이라 실행할 것이 없고, 근거는 위 상세의 문서다.

## 새로 발견한 것

- **관리자용 버전 요약의 챕터 순서도 테스트가 걸러 내지 못한다.** `inspect_version`의 `.order_by(ChapterModel.chapter_no)`(`app/books/repository.py:429`)를 지워도 `tests/books`와 `tests/admin`의 625개가 모두 초록이었다. TC-4.4.3·TC-4.5.5의 책이 챕터를 번호순으로 저장하기 때문이며, TST-2와 같은 유형이다. 리포트에 없어 고치지 않았다.
- **32비트 실수가 담지 못하는 자릿수의 라벨.** API.md 4.11은 라벨이 "묶음에 적은 값"이라 하고, `scenes.valence`·`arousal`은 REAL(`docs/ARCHITECTURE.md:260`)이다. BEH-1의 수정으로 유효 숫자 약 7자리 안의 값(`-0.6`, `-0.35` 등)은 적은 그대로 나오지만, `0.123456789`처럼 더 긴 값은 `0.12345679`로 나온다. AI_CONTRACT.md는 라벨의 자릿수를 제한하지 않는다. 계약 문구를 고칠지는 계약 변경이라 프론트엔드 리뷰가 필요하다(DEVELOPMENT.md 6.4절).

<!-- disposition: fixed=10 rejected=0 needs-human=0 -->
