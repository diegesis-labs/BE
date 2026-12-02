---
title: Epic 4 테스트 케이스
description: Epic 4의 Story가 지켜야 하는 것을 확인하는 테스트 케이스의 목록이다.
---

# Epic 4 테스트 케이스

테스트에 쓰는 책은 모두 테스트 안에서 만들어 `BooksRepository`의 저장 기능(Epic 3)으로 넣습니다. 견본 3편의 본문 파일과 네트워크에 기대지 않습니다. 케이스에서 "정상 책"은 아래의 책이며, 각 케이스는 적힌 곳만 바꾸고 나머지는 정상 책과 같게 둡니다.

- 책: `id`가 `sample-novel`, `title`이 `견본 소설`, `author`가 `견본 작가`, `language`가 `ko`입니다.
- 챕터: (`chapter_no` 1, `제1장`, 문장 0~5), (2, `제2장`, 문장 6~9), (3, `제3장`, 문장 10~11)입니다. 문단은 1챕터가 문장 0~2와 3~5, 2챕터가 문장 6~7과 8~9, 3챕터가 문장 10~11 하나입니다. 문장은 모두 12개입니다.
- 장면: `s1`(문장 0~2), `s2`(문장 4~7), `s3`(문장 8~9)입니다. `s2`는 1챕터와 2챕터의 경계를 넘습니다. 문장 3과 3챕터의 문장(10, 11)은 어느 장면에도 속하지 않습니다.
  - `s1`은 평가 라벨을 모두 담습니다. `valence`는 `0.25`, `arousal`은 `-0.5`, `tags`는 `["calm", "nostalgic"]`, `gems`는 `["nostalgia"]`이고, `mentioned_tracks`는 `[]`입니다.
  - `s2`는 평가 라벨이 없고, `mentioned_tracks`가 (`Norwegian Wood (This Bird Has Flown)`, `The Beatles`)와 (`Michelle`, 아티스트 없음)입니다.
  - `s3`은 평가 라벨도 언급된 곡도 없습니다.
  - 캡션은 장면마다 다른 영어 문장입니다.
- 벡터: 세 장면 모두 `muq-mulan`(512)과 `test-random`(512)의 벡터가 하나씩 있습니다. 벡터를 넣는 순서는 `test-random`이 먼저입니다.

이 책으로 기대하는 수는 다음과 같습니다. 버전의 `chapter_count`는 `3`, `sentence_count`는 `12`, `scene_count`는 `3`입니다. 챕터별 `scene_count`는 1챕터가 `2`(`s1`, `s2`), 2챕터가 `2`(`s2`, `s3`), 3챕터가 `0`이며, 더하면 `4`입니다.

"옛 책"은 같은 `id`로 정상 책보다 먼저 저장하는 책입니다. `title`이 `견본 소설 초고`이고 `author`가 없으며, 챕터는 (1, `첫 장`, 문장 0~5)과 (2, `둘째 장`, 문장 6~9) 둘이고, 장면은 `old1`(문장 0~1) 하나이며, 벡터는 `muq-mulan` 하나뿐입니다. 문장의 `text`는 정상 책과 다릅니다. 옛 책을 저장한 뒤 정상 책을 저장하면 옛 책이 버전 1, 정상 책이 버전 2입니다.

"다른 책"은 `id`가 `another-book`이고 `author`가 없으며, 챕터 하나(문장 0~1)와 장면 하나를 가진 책입니다.

관문을 지나야 하는 케이스에서 따로 적지 않으면, 독자용 경로는 허용 목록에 `user`로 있는 사람의 쿠키로, 관리자용 경로는 `admin`으로 있는 사람의 쿠키로 부릅니다. "본문이 정확히 ~이다"는 응답의 JSON이 적힌 필드만 가지고 다른 필드가 없다는 뜻입니다.

## S4.1 공통 준비

| TC | Story | 방식 | 케이스 | 합격 기준 | 대응 |
| --- | --- | --- | --- | --- | --- |
| TC-4.1.1 | S4.1 | unit | `NOT_FOUND`를 던지는 시험용 경로를 부릅니다. 그리고 등록되지 않은 경로를 부릅니다. | 두 응답 모두 `404`이고 본문이 정확히 `code`(`NOT_FOUND`)와 `message`이며, 두 `message`가 같습니다. 시험용 경로의 OpenAPI 문서에 `404 NOT_FOUND`가 있습니다. **`NOT_FOUND`의 문구를 따로 적어 없는 경로의 `404`와 달라지면 실패해야 합니다.** | API.md 2.3절, ADR-052 |
| TC-4.1.2 | S4.1 | unit | 시각의 타입을 가진 응답 형식에 `2026-11-30T02:14:07.999999+00:00`, `2026-11-30T02:14:07+00:00`, `2026-11-30T11:14:07.5+09:00`을 각각 담아 JSON으로 냅니다. | 세 경우 모두 `"2026-11-30T02:14:07Z"`입니다. **소수 초를 남기거나, 반올림해서 `08`초가 되거나, `+00:00`으로 끝나거나, 다른 시간대를 UTC로 바꾸지 않으면 실패해야 합니다.** | API.md 2.1절, ADR-055 |
| TC-4.1.3 | S4.1 | unit | 같은 응답 형식에 시간대가 없는 시각을 담습니다. 그리고 그 응답 형식의 OpenAPI 스키마를 봅니다. | 시간대가 없는 시각은 오류로 거부합니다. 스키마에서 그 필드는 `date-time` 형식의 문자열입니다. **시간대가 없는 시각을 UTC인 것처럼 내면 실패해야 합니다.** | ADR-055 |
| TC-4.1.4 | S4.1 | unit | 시험용 앱에 여섯 경로를 붙이고 OpenAPI 문서를 봅니다. (가) 문자열 경로 매개변수 하나만 받는 경로, (나) 매개변수가 없는 경로, (다) 문자열 경로 매개변수와 S4.1의 정수 타입 경로 매개변수를 받는 경로, (라) 문자열 경로 매개변수와 쿼리 매개변수를 받는 경로, (마) 길이 제약이 있는 문자열 경로 매개변수를 받는 경로, (바) 문자열 경로 매개변수와 요청 본문을 받는 경로입니다. `create_app()`의 문서도 봅니다. | (가)와 (나)의 문서에 `400`과 `422`가 없습니다. (다), (라), (마), (바)의 문서에 `400 VALIDATION_ERROR`가 있고 `422`가 없습니다. 문서에 FastAPI의 기본 검증 실패 스키마가 없습니다. `create_app()`의 `POST /api/admin/bundles` 문서에는 `400`이 그대로 있습니다. **경로 매개변수만 있으면 타입을 보지 않고 `400`을 빼거나, 모든 경로에서 빼거나, 경로의 이름을 적어 두고 빼면 실패해야 합니다.** | ADR-052, ADR-057 |
| TC-4.1.5 | S4.1 | unit | S4.1의 정수 타입으로 경로 매개변수 `number_no`를 받아 그 값을 돌려주는 시험용 경로를 부릅니다. 값은 `12`, `0`, `-3`, `99999999999999999999`, 그리고 `+1`, `1.0`, `1_0`, `1e2`, `abc`, `%201`(앞에 공백), `1%20`(뒤에 공백), `%EF%BC%91`(전각 숫자 1), `--1`, `-`입니다. 그 경로의 OpenAPI 문서도 봅니다. | 앞의 넷은 `200`이고 돌려준 값이 `12`, `0`, `-3`, `99999999999999999999`입니다. 나머지는 모두 `400`이고 `code`가 `VALIDATION_ERROR`이며 `detail`에 `field`가 `number_no`인 항목이 있습니다. 문서에서 그 매개변수는 정수입니다. **FastAPI의 기본 해석대로 `+1`, `1.0`, `1_0`, 공백이 붙은 값을 받거나, 음수나 큰 수를 `400`으로 거부하면 실패해야 합니다.** | ADR-054, ADR-058 |

## S4.2 독자용 읽기 저장소

| TC | Story | 방식 | 케이스 | 합격 기준 | 대응 |
| --- | --- | --- | --- | --- | --- |
| TC-4.2.1 | S4.2 | integration | 책이 없는 데이터베이스에서 책의 목록을 읽습니다. | 빈 목록입니다. | API.md 4.5절 |
| TC-4.2.2 | S4.2 | integration | 옛 책, 다른 책, 정상 책을 이 순서로 따로 커밋해 저장한 뒤 책의 목록을 읽습니다. | 책은 둘이고 순서가 `sample-novel`, `another-book`입니다. `sample-novel`의 제목은 `견본 소설`, 저자는 `견본 작가`, 챕터 수는 `3`입니다. `another-book`의 저자는 없음이고 챕터 수는 `1`입니다. **마지막으로 적재한 순서나 ID의 순서로 정렬하거나, 옛 버전의 챕터까지 세어 `5`가 되거나, 버전마다 책이 한 번씩 나오면 실패해야 합니다.** | API.md 4.5절, ADR-054 |
| TC-4.2.3 | S4.2 | integration | 한 트랜잭션 안에서 `id`가 `b-book`인 책과 `a-book`인 책을 이 순서로 저장한 뒤 목록을 읽습니다. | 두 책의 `created_at`이 같고, 순서가 `a-book`, `b-book`입니다. **적재한 시각이 같을 때의 순서를 정하지 않으면 실패해야 합니다.** | ADR-054 |
| TC-4.2.4 | S4.2 | integration | 옛 책과 정상 책을 저장한 뒤 `sample-novel`을 읽습니다. 그리고 없는 책 `no-such-book`을 읽습니다. | 앞의 것은 책 정보가 정상 책의 값이고 버전 번호가 `2`이며, 챕터 목록이 번호순으로 (1, `제1장`, 0, 5), (2, `제2장`, 6, 9), (3, `제3장`, 10, 11)입니다. 뒤의 것은 없음입니다. **옛 버전의 챕터(`첫 장`)가 섞이거나 버전 번호가 `1`이면 실패해야 합니다.** | API.md 4.5절, ADR-013 |
| TC-4.2.5 | S4.2 | integration | 옛 책과 정상 책을 저장한 뒤 `sample-novel`의 1챕터와 3챕터를 읽습니다. | 1챕터는 버전 번호가 `2`, 제목이 `제1장`이고, 본문이 문단 둘(`paragraph_idx` 0에 문장 0~2, 1에 문장 3~5)이며 문장의 `text`가 정상 책의 것입니다. 3챕터는 문단 하나에 문장 10~11입니다. 본문은 저장할 때 넘긴 `paragraphs`와 같습니다. **옛 버전의 본문을 돌려주면 실패해야 합니다.** | API.md 4.6절, ADR-012 |
| TC-4.2.6 | S4.2 | integration | 정상 책을 저장한 뒤 챕터 번호 `0`, `-1`, `4`, `2147483648`, `99999999999999999999`로 챕터를 읽습니다. 책 ID `no-such-book`의 1챕터도 읽습니다. | 여섯 경우 모두 예외 없이 없음입니다. **32비트 정수를 넘는 번호에서 데이터베이스의 오류가 올라오면 실패해야 합니다.** | API.md 4.6절, ADR-054 |
| TC-4.2.7 | S4.2 | integration | 정상 책을 저장한 뒤 책 ID가 `Sample Novel`, 빈 문자열, U+0000이 든 문자열, 영소문자 1,000자, `sample-novel'; --`인 책과 그 1챕터를 각각 읽습니다. | 모든 경우 예외 없이 없음이고, 그 뒤에 `sample-novel`을 읽으면 그대로 있습니다. **U+0000에서 데이터베이스의 오류가 올라오면 실패해야 합니다.** | API.md 4.5절, ADR-054 |
| TC-4.2.8 | S4.2 | integration | 챕터가 3개인 책과 40개인 책을 저장하고, 세 기능(목록, 책 한 권, 챕터 하나)이 보내는 SQL 문장의 수를 각각 셉니다. 책 한 권을 읽을 때 보낸 문장도 봅니다. | 세 기능 모두 두 책에서 문장의 수가 같고, 목록은 문장 하나입니다. 책 한 권을 읽는 문장에 `content` 컬럼이 없습니다. 세 기능이 보낸 문장은 모두 `SELECT`입니다. **챕터마다 질의하거나, 책 정보를 읽으면서 본문까지 읽어 오거나, 데이터베이스에 쓰면 실패해야 합니다.** | E4 못 박을 것 |

## S4.3 독자용 service와 경로

`unit` 케이스는 `BookReader`를 가짜로 바꿉니다. 가짜는 불린 횟수를 셉니다.

| TC | Story | 방식 | 케이스 | 합격 기준 | 대응 |
| --- | --- | --- | --- | --- | --- |
| TC-4.3.1 | S4.3 | unit | 가짜 저장소가 없음을 돌려줄 때 `service`로 책 한 권과 챕터 하나를 읽습니다. 책을 돌려줄 때에도 읽습니다. | 없음이면 `NOT_FOUND`가 올라오고, 있으면 저장소가 돌려준 값이 그대로 나옵니다. | API.md 4.5절, 4.6절 |
| TC-4.3.2 | S4.3 | integration | 책이 없을 때 `GET /api/books`를 부릅니다. 그다음 옛 책, 다른 책, 정상 책을 이 순서로 저장하고 다시 부릅니다. | 처음에는 `200`이고 본문이 정확히 `{"books": []}`입니다. 다음에는 `books`가 정확히 두 항목이고 순서가 `sample-novel`, `another-book`이며, 항목마다 정확히 `id`, `title`, `author`, `language`, `chapter_count`가 있습니다. `sample-novel`의 `chapter_count`는 `3`이고, `another-book`의 `author`는 `null`입니다. **`author`가 없을 때 필드를 빼거나 빈 문자열로 내면 실패해야 합니다.** | API.md 4.5절, ADR-054 |
| TC-4.3.3 | S4.3 | integration | 옛 책만 저장하고 `GET /api/books/sample-novel`을 부릅니다. 그다음 정상 책을 저장하고 다시 부릅니다. | 처음에는 `version_no`가 `1`, `title`이 `견본 소설 초고`, `author`가 `null`이고 `chapters`가 두 항목입니다. 다음에는 본문이 정확히 `id`, `title`(`견본 소설`), `author`(`견본 작가`), `language`, `version_no`(`2`), `chapters`, `last_position`입니다. `chapters`는 세 항목이고 항목마다 정확히 `chapter_no`, `title`, `first_sentence_idx`, `last_sentence_idx`가 있으며 값이 (1, `제1장`, 0, 5), (2, `제2장`, 6, 9), (3, `제3장`, 10, 11)입니다. `last_position`은 두 번 모두 `null`입니다. **다시 적재한 뒤에도 옛 버전을 응답하거나, `last_position`을 빼거나, 챕터에 장면의 수 같은 다른 필드를 담으면 실패해야 합니다.** | API.md 4.5절, ADR-054 |
| TC-4.3.4 | S4.3 | integration | 옛 책과 정상 책을 저장하고 `GET /api/books/sample-novel/chapters/1`을 부릅니다. | `200`이고 본문이 정확히 `book_id`(`sample-novel`), `version_no`(`2`), `chapter_no`(`1`), `title`(`제1장`), `paragraphs`입니다. `paragraphs`는 두 항목이고 항목마다 정확히 `paragraph_idx`와 `sentences`가 있으며, 문장마다 정확히 `idx`와 `text`가 있습니다. 문장의 `idx`는 0~2와 3~5이고 `text`는 정상 책의 것입니다. 응답의 어디에도 `scenes`, `caption`, `start_sentence_idx`, `mentioned_tracks`라는 키가 없고, 캡션의 문장도 없습니다. **독자에게 장면을 내주거나 옛 버전의 본문을 내주면 실패해야 합니다.** | API.md 4.6절, ADR-005 |
| TC-4.3.5 | S4.3 | integration | 정상 책을 저장하고, 없는 책(`/api/books/no-such-book`, `/api/books/no-such-book/chapters/1`), 형식에 맞지 않는 책 ID(`/api/books/Sample%20Novel`, `/api/books/%00`), 범위 밖의 챕터(`chapters/0`, `chapters/-1`, `chapters/4`, `chapters/99999999999999999999`)를 각각 부릅니다. | 모든 경우 `404`이고 본문이 정확히 `code`(`NOT_FOUND`)와 `message`입니다. **책 ID의 형식을 검사해 `400`으로 응답하거나, `0`이나 음수를 `400`으로 응답하거나, 큰 번호나 U+0000에서 `500`이 나면 실패해야 합니다.** | API.md 4.5절, 4.6절, ADR-054 |
| TC-4.3.6 | S4.3 | unit | `chapters/abc`, `chapters/1.5`, `chapters/1e2`, `chapters/+1`, `chapters/1.0`, `chapters/1_0`으로 각각 부릅니다. 쿠키 없이 `chapters/abc`도 부릅니다. | 쿠키가 있는 여섯 경우 모두 `400`이고 `code`가 `VALIDATION_ERROR`이며, `detail`에 `field`가 `chapter_no`인 항목이 있습니다. 가짜 저장소가 불리지 않습니다. 쿠키가 없는 경우는 `400`이 아니라 `401`입니다. **정수가 아닌 번호를 `404`나 FastAPI의 기본 `422`로 응답하거나, `+1`이나 `1.0`을 1챕터로 받아 `200`을 응답하거나, 관문보다 번호를 먼저 검사하면 실패해야 합니다.** | API.md 2.3절, 4.6절, ADR-054, ADR-058 |
| TC-4.3.7 | S4.3 | unit | 세 경로를 쿠키 없이, 허용 목록에서 빠진 사람의 쿠키로, 역할이 `user`인 사람의 쿠키로, `admin`인 사람의 쿠키로 각각 부릅니다. | 차례로 `401 NOT_AUTHENTICATED`, `403 NOT_ALLOWED`, `200`, `200`입니다. 앞의 두 경우에는 가짜 저장소가 불리지 않습니다. `user`와 `admin`의 응답 본문이 같습니다. **관문을 걸지 않거나, 관문보다 먼저 책을 읽거나, 일반 사용자를 막으면 실패해야 합니다.** | API.md 2.2절 |
| TC-4.3.8 | S4.3 | unit | `/api/openapi.json`을 받습니다. Epic 1의 경로 관문 테스트(TC-1.5.2, TC-1.5.4)를 공개 경로의 목록을 고치지 않은 채 돌립니다. TC-4.3.2부터 TC-4.3.6까지의 실제 응답을 문서의 스키마에 대어 봅니다. | 세 경로가 있고 메서드는 `GET`뿐입니다. 세 경로의 문서에 `401 NOT_AUTHENTICATED`, `403 NOT_ALLOWED`, `500 INTERNAL_ERROR`가 있고 `ADMIN_ONLY`와 `ORIGIN_MISMATCH`는 없습니다. `404 NOT_FOUND`는 책 정보와 챕터 본문에만, `400 VALIDATION_ERROR`는 챕터 본문에만 있습니다(ADR-057). 문서에서 `author`는 문자열이거나 `null`이고, `last_position`은 `chapter_no`와 `first_sentence_idx`(둘 다 정수)를 가진 객체이거나 `null`입니다. 실제 응답이 그 상태의 문서 스키마에 맞습니다. 두 관문 테스트가 그대로 통과합니다. **새 경로를 공개 경로에 넣거나, `last_position`의 타입을 정하지 않은 채(`null`만 또는 아무 값이나) 문서에 실으면 실패해야 합니다.** | API.md 3절, 4.5절, ADR-052, E1 S1.5 |
| TC-4.3.9 | S4.3 | unit | `app/books/service.py`가 import하는 모듈을 읽습니다. | `sqlalchemy`, `app.adapters`, `app.books.repository`, `app.books.models`를 import하지 않습니다. **`service`가 저장소의 구현체나 SQLAlchemy에 직접 기대면 실패해야 합니다.** | ARCHITECTURE.md 8절, ADR-056 |
| TC-4.3.10 | S4.3 | manual | 모든 step이 끝난 뒤, 이 Epic의 worktree에서 compose로 서버를 띄우고 예시 책 세 권을 올립니다(`unsu-joeun-nal`은 두 번). 로그인 상태는 데이터베이스에 SQL로 만듭니다. Postman으로 독자용 세 경로에 정상 요청, 없는 대상, 정수가 아닌 번호를 보내고, 쿠키 없이, 백엔드가 모르는 쿠키 값으로, 허용 목록 밖인 사람의 쿠키로도 부릅니다. 요청의 목록과 기대하는 값은 phase의 MANUAL 점검표에 있습니다. | 정상 요청은 `200`이고 필드가 API.md의 형식과 같습니다. 책 목록이 처음 올린 순서이고, 책 정보의 `version_no`가 `2`, `last_position`이 `null`이며, 챕터 본문의 첫 문장과 마지막 문장의 `idx`가 책 정보의 그 챕터 범위와 같습니다. 없는 대상은 `404 NOT_FOUND`, 정수가 아닌 번호는 `400 VALIDATION_ERROR`(`field`가 `chapter_no`), 쿠키가 없거나 모르는 값이면 `401 NOT_AUTHENTICATED`, 허용 목록 밖이면 `403 NOT_ALLOWED`입니다. | API.md 2.2절, 4.5절, 4.6절, D-58, ADR-058 |

## S4.4 관리자용 읽기 저장소

| TC | Story | 방식 | 케이스 | 합격 기준 | 대응 |
| --- | --- | --- | --- | --- | --- |
| TC-4.4.1 | S4.4 | integration | 책이 없을 때 책의 목록을 읽습니다. 그다음 옛 책, 다른 책, 정상 책을 이 순서로 따로 커밋해 저장하고 다시 읽습니다. | 처음에는 빈 목록입니다. 다음에는 순서가 `sample-novel`, `another-book`입니다. `sample-novel`은 최신 버전 번호가 `2`, 버전 수가 `2`이고, 제목과 저자가 정상 책의 값이며, `created_at`과 `updated_at`이 `books`의 값과 같고 `updated_at`이 더 늦습니다. `another-book`은 최신 버전 번호와 버전 수가 `1`이고 저자가 없음입니다. **버전 수를 세지 않거나, 최신 버전 번호 대신 가장 작은 번호를 내면 실패해야 합니다.** | API.md 4.11절, ADR-054 |
| TC-4.4.2 | S4.4 | integration | 옛 책과 정상 책을 저장한 뒤 `sample-novel`과 그 버전의 목록을 읽습니다. 없는 책도 읽습니다. | 책 정보가 정상 책의 값입니다. 버전은 둘이고 순서가 (`version_no` 2, 최신), (`version_no` 1, 최신 아님)이며, 각 버전의 `created_at`이 `book_versions`의 값과 같습니다. 없는 책은 없음입니다. **번호가 작은 것부터 내거나, 최신인 버전이 둘이거나 없으면 실패해야 합니다.** | API.md 4.11절 |
| TC-4.4.3 | S4.4 | integration | 옛 책과 정상 책을 저장한 뒤 버전 2의 요약을 읽습니다. | 최신이고, 챕터 수 `3`, 문장 수 `12`, 장면 수 `3`입니다. 챕터 목록이 번호순으로 (1, `제1장`, 0, 5, 장면 수 `2`), (2, `제2장`, 6, 9, 장면 수 `2`), (3, `제3장`, 10, 11, 장면 수 `0`)입니다. 임베딩 모델이 순서대로 (`muq-mulan`, 512, 장면 수 `3`), (`test-random`, 512, 장면 수 `3`)입니다. **경계를 넘는 장면을 한 챕터에만 세거나(챕터별 수의 합이 `3`), 장면이 없는 챕터를 목록에서 빼거나, 모델을 넣은 순서로 내면 실패해야 합니다.** | API.md 4.11절, ADR-053 |
| TC-4.4.4 | S4.4 | integration | 같은 상태에서 버전 1의 요약을 읽습니다. | 최신이 아니고, 챕터 수 `2`, 문장 수 `10`, 장면 수 `1`입니다. 챕터 목록이 (1, `첫 장`, 0, 5, 장면 수 `1`), (2, `둘째 장`, 6, 9, 장면 수 `0`)입니다. 임베딩 모델은 (`muq-mulan`, 512, 장면 수 `1`) 하나입니다. **옛 버전을 조회했는데 최신 버전의 챕터나 장면이 섞이거나, 그 버전에 벡터가 없는 모델(`test-random`)이 장면 수 `0`으로 나오면 실패해야 합니다.** | API.md 4.11절, ADR-013, ADR-053 |
| TC-4.4.5 | S4.4 | integration | 버전 2의 1챕터와 2챕터를 읽습니다. | 1챕터의 장면은 순서대로 `s1`(0~2), `s2`(4~7)이고, 2챕터의 장면은 `s2`(4~7), `s3`(8~9)입니다. `s2`의 범위는 두 챕터에서 모두 4~7입니다. 본문은 그 챕터의 `paragraphs`이고, 챕터의 번호, 제목, 문장 범위가 함께 나옵니다. **`s2`가 한 챕터에만 나오거나, 범위를 챕터에 맞춰 4~5나 6~7로 자르면 실패해야 합니다.** | API.md 4.11절, ADR-053 |
| TC-4.4.6 | S4.4 | integration | 버전 2의 3챕터를 읽습니다. | 본문은 문단 하나(문장 10~11)이고, 장면은 빈 목록입니다. 없음이 아닙니다. 장면의 수가 TC-4.4.3의 3챕터 장면 수(`0`)와 같습니다. **장면이 없는 챕터를 없는 챕터로 다루면 실패해야 합니다.** | API.md 4.11절 |
| TC-4.4.7 | S4.4 | integration | 버전 2의 1챕터에서 장면의 값을 봅니다. | 장면의 ID가 `s1`, `s2`이고 UUID가 아닙니다. `s1`은 `valence` `0.25`, `arousal` `-0.5`, `tags` (`calm`, `nostalgic`), `gems` (`nostalgia`)이고 언급된 곡이 빈 목록입니다. `s2`는 평가 라벨 네 값이 모두 없음이고, 언급된 곡이 순서대로 (`Norwegian Wood (This Bird Has Flown)`, `The Beatles`), (`Michelle`, 아티스트 없음)입니다. 캡션이 저장한 값과 같습니다. 두 장면 모두 모델 이름이 순서대로 `muq-mulan`, `test-random`입니다. 돌려준 값의 어디에도 벡터의 값이 없습니다. **없는 라벨을 빈 목록이나 `0`으로 바꾸거나, 없는 아티스트를 빈 문자열로 바꾸거나, 데이터베이스의 장면 UUID를 ID로 내면 실패해야 합니다.** | API.md 4.11절, ADR-041, ADR-042, ADR-053 |
| TC-4.4.8 | S4.4 | integration | 장면의 경계를 바꿔 가며 2챕터(문장 6~9)를 읽습니다. 장면 하나의 범위를 5~5, 5~6, 9~10, 10~10, 0~11로 각각 둡니다. 다른 장면은 없습니다. | 2챕터의 장면 수(버전 요약)와 장면 목록(챕터 조회)이 5~5는 `0`개, 5~6은 `1`개, 9~10은 `1`개, 10~10은 `0`개, 0~11은 `1`개입니다. 요약의 수와 조회의 목록 길이가 다섯 경우 모두 같습니다. **양 끝의 문장을 범위에서 빼거나, 장면이 챕터 안에 완전히 들 때에만 세거나, 요약과 조회가 서로 다른 기준을 쓰면 실패해야 합니다.** | API.md 4.11절, ADR-053 |
| TC-4.4.9 | S4.4 | integration | 옛 책과 정상 책, 다른 책을 저장합니다. `sample-novel`의 버전 `3`, `0`, `-1`, `2147483648`, 버전 2의 챕터 `4`와 `0`, 버전 1의 챕터 `3`, `another-book`의 버전 `2`, 없는 책의 버전 `1`, U+0000이 든 책 ID의 버전 `1`을 요약과 챕터 조회로 각각 읽습니다. | 모든 경우 예외 없이 없음입니다. 버전 1의 챕터 `3`이 없음인 것은 3챕터가 버전 2에만 있기 때문입니다. **다른 버전이나 다른 책의 챕터를 돌려주거나, 데이터베이스의 오류가 올라오면 실패해야 합니다.** | API.md 4.11절, ADR-054 |
| TC-4.4.10 | S4.4 | integration | 챕터 3개에 장면 3개인 책과, 챕터 40개에 장면 400개인 책을 저장하고, 네 기능이 보내는 SQL 문장의 수를 각각 셉니다. 보낸 문장도 봅니다. | 네 기능 모두 두 책에서 문장의 수가 같습니다. 보낸 문장은 모두 `SELECT`이고, 어느 문장에도 `scene_embeddings.embedding` 컬럼이 없습니다. **챕터나 장면마다 질의하거나, 벡터의 값을 읽어 오거나, 데이터베이스에 쓰면 실패해야 합니다.** | E4 못 박을 것, ADR-053 |

## S4.5 관리자용 service와 경로

`unit` 케이스는 `BookInspector`를 가짜로 바꿉니다. 가짜는 불린 횟수를 셉니다.

| TC | Story | 방식 | 케이스 | 합격 기준 | 대응 |
| --- | --- | --- | --- | --- | --- |
| TC-4.5.1 | S4.5 | unit | 가짜 저장소가 없음을 돌려줄 때 조회 `service`의 세 기능(책 한 권, 버전 요약, 챕터)을 부릅니다. 값을 돌려줄 때에도 부릅니다. | 없음이면 `NOT_FOUND`가 올라오고, 있으면 저장소가 돌려준 값이 그대로 나옵니다. | API.md 4.11절 |
| TC-4.5.2 | S4.5 | unit | 네 경로를 쿠키 없이, 허용 목록에서 빠진 사람의 쿠키로, 역할이 `user`인 사람의 쿠키로 각각 부릅니다. 주소의 책은 가짜 저장소에 없는 책입니다. | 차례로 `401 NOT_AUTHENTICATED`, `403 NOT_ALLOWED`, `403 ADMIN_ONLY`이고, `404`가 아닙니다. 세 경우 모두 가짜 저장소가 불리지 않습니다. **관리자 관문을 걸지 않거나, 사용자 관문만 걸거나, 관문보다 먼저 책을 읽으면 실패해야 합니다.** | API.md 2.2절, 4.11절 |
| TC-4.5.3 | S4.5 | integration | 책이 없을 때 `GET /api/admin/books`를 부릅니다. 그다음 옛 책, 다른 책, 정상 책을 이 순서로 저장하고 다시 부릅니다. | 처음에는 본문이 정확히 `{"books": []}`입니다. 다음에는 두 항목이고 순서가 `sample-novel`, `another-book`이며, 항목마다 정확히 `id`, `title`, `author`, `language`, `current_version_no`, `version_count`, `created_at`, `updated_at`이 있습니다. `sample-novel`은 `current_version_no`와 `version_count`가 `2`이고, `another-book`은 둘 다 `1`이며 `author`가 `null`입니다. 두 시각은 `YYYY-MM-DDTHH:MM:SSZ` 모양이고, 데이터베이스의 값에서 소수 초를 버린 것과 같습니다. **시각에 소수 초가 붙거나 `+00:00`으로 끝나면 실패해야 합니다.** | API.md 2.1절, 4.11절, ADR-055 |
| TC-4.5.4 | S4.5 | integration | 옛 책과 정상 책을 저장하고 `GET /api/admin/books/sample-novel`을 부릅니다. | 본문이 정확히 `id`, `title`(`견본 소설`), `author`(`견본 작가`), `language`, `created_at`, `updated_at`, `versions`입니다. `versions`는 순서대로 (`version_no` 2, `is_current` `true`), (`version_no` 1, `is_current` `false`)이고, 항목마다 정확히 `version_no`, `is_current`, `created_at`이 있습니다. 버전 1의 `created_at`은 책의 `created_at`과 같고, 버전 2의 `created_at`은 책의 `updated_at`과 초 단위로 같습니다. | API.md 4.11절 |
| TC-4.5.5 | S4.5 | integration | 같은 상태에서 `GET /api/admin/books/sample-novel/versions/2`를 부릅니다. | 본문이 정확히 `book_id`, `version_no`(`2`), `is_current`(`true`), `created_at`, `chapter_count`(`3`), `sentence_count`(`12`), `scene_count`(`3`), `chapters`, `embedding_models`입니다. `chapters`의 항목은 정확히 `chapter_no`, `title`, `first_sentence_idx`, `last_sentence_idx`, `scene_count`를 가지며 `scene_count`가 순서대로 `2`, `2`, `0`입니다. `embedding_models`는 순서대로 `{"name": "muq-mulan", "dim": 512, "scene_count": 3}`, `{"name": "test-random", "dim": 512, "scene_count": 3}`입니다. **챕터별 `scene_count`의 합을 버전의 `scene_count`에 맞추려고 경계를 넘는 장면을 한 번만 세면 실패해야 합니다.** | API.md 4.11절, ADR-053 |
| TC-4.5.6 | S4.5 | integration | 같은 상태에서 `GET /api/admin/books/sample-novel/versions/1`과 `.../versions/1/chapters/1`을 부릅니다. | 버전 요약은 `is_current`가 `false`, `chapter_count` `2`, `sentence_count` `10`, `scene_count` `1`이고, `chapters`의 제목이 `첫 장`, `둘째 장`이며, `embedding_models`가 `muq-mulan` 하나입니다. 챕터 조회는 `title`이 `첫 장`이고 문장의 `text`가 옛 책의 것이며, `scenes`가 `old1` 하나이고 그 `embedding_models`가 `["muq-mulan"]`입니다. 그리고 `GET /api/admin/books/sample-novel`의 `title`은 `견본 소설`입니다. **관리자에게도 최신 버전만 보여 주면 실패해야 합니다.** | API.md 4.11절, ADR-013, ADR-047 |
| TC-4.5.7 | S4.5 | integration | 같은 상태에서 `.../versions/2/chapters/1`, `.../chapters/2`, `.../chapters/3`을 부릅니다. | 1챕터의 본문이 정확히 `book_id`, `version_no`, `chapter_no`, `title`, `first_sentence_idx`(`0`), `last_sentence_idx`(`5`), `paragraphs`, `scenes`입니다. `paragraphs`는 `GET /api/books/sample-novel/chapters/1`의 `paragraphs`와 같습니다. `scenes`의 `id`가 1챕터는 `s1`, `s2`, 2챕터는 `s2`, `s3`이고, `s2`의 `start_sentence_idx`와 `end_sentence_idx`는 두 응답에서 모두 `4`와 `7`입니다. 3챕터의 `scenes`는 `[]`입니다. 세 챕터의 `scenes` 길이가 TC-4.5.5의 챕터별 `scene_count`와 같습니다. **장면의 범위를 챕터에 맞춰 자르거나, 장면이 없는 챕터에서 `scenes`를 빼거나 `404`를 응답하면 실패해야 합니다.** | API.md 4.11절, ADR-053 |
| TC-4.5.8 | S4.5 | integration | `.../versions/2/chapters/1`의 `scenes`를 봅니다. | 장면마다 정확히 `id`, `start_sentence_idx`, `end_sentence_idx`, `caption`, `valence`, `arousal`, `tags`, `gems`, `mentioned_tracks`, `embedding_models`가 있습니다. `s1`은 `valence` `0.25`, `arousal` `-0.5`, `tags` `["calm", "nostalgic"]`, `gems` `["nostalgia"]`, `mentioned_tracks` `[]`입니다. `s2`는 평가 라벨 네 필드가 모두 `null`이고, `mentioned_tracks`가 순서대로 `{"title": "Norwegian Wood (This Bird Has Flown)", "artist": "The Beatles"}`, `{"title": "Michelle", "artist": null}`입니다. 두 장면의 `embedding_models`는 `["muq-mulan", "test-random"]`입니다. 응답의 어디에도 길이가 512인 숫자 목록이 없고 `embedding`이라는 키가 없습니다. **`null`인 필드를 응답에서 빼거나, 벡터의 값을 담거나, 모델 이름을 넣은 순서로 내면 실패해야 합니다.** | API.md 4.11절, ADR-053 |
| TC-4.5.9 | S4.5 | integration | 옛 책, 정상 책, 다른 책을 저장하고, 없는 대상을 각각 부릅니다. `/api/admin/books/no-such-book`, `/api/admin/books/%00`, `.../sample-novel/versions/3`, `.../versions/0`, `.../versions/-1`, `.../versions/99999999999999999999`, `.../versions/2/chapters/4`, `.../versions/2/chapters/0`, `.../versions/1/chapters/3`, `.../versions/3/chapters/1`, `/api/admin/books/another-book/versions/2`. | 모든 경우 `404`이고 본문이 정확히 `code`(`NOT_FOUND`)와 `message`입니다. **`0`이나 음수를 `400`으로 응답하거나, 큰 번호에서 `500`이 나거나, 그 버전에 없는 챕터를 다른 버전에서 찾아 주면 실패해야 합니다.** | API.md 4.11절, ADR-054 |
| TC-4.5.10 | S4.5 | unit | `.../versions/abc`, `.../versions/1.5`, `.../versions/+1`, `.../versions/abc/chapters/1`, `.../versions/1/chapters/abc`, `.../versions/1/chapters/1.0`으로 각각 부릅니다. 역할이 `user`인 사람의 쿠키로 `.../versions/abc`도 부릅니다. | 관리자의 여섯 경우 모두 `400`이고 `code`가 `VALIDATION_ERROR`이며, `detail`에 `field`가 틀린 매개변수의 이름(`version_no`나 `chapter_no`)인 항목이 있습니다. 가짜 저장소가 불리지 않습니다. 역할이 `user`인 사람의 경우는 `400`이 아니라 `403 ADMIN_ONLY`입니다. **`+1`이나 `1.0`을 정수로 받거나, 관문보다 번호를 먼저 검사하면 실패해야 합니다.** | API.md 2.3절, 4.11절, ADR-054, ADR-058 |
| TC-4.5.11 | S4.5 | unit | `/api/openapi.json`을 받습니다. Epic 1의 경로 관문 테스트를 공개 경로의 목록을 고치지 않은 채 돌립니다. TC-4.5.3부터 TC-4.5.10까지의 실제 응답을 문서의 스키마에 대어 봅니다. | 네 경로가 있고 메서드는 `GET`뿐입니다. 네 경로의 문서에 `401 NOT_AUTHENTICATED`, `403`의 `NOT_ALLOWED`와 `ADMIN_ONLY`, `500 INTERNAL_ERROR`가 있습니다. `404 NOT_FOUND`는 책 목록을 뺀 세 경로에, `400 VALIDATION_ERROR`는 `version_no`를 받는 두 경로에만 있습니다. 문서에서 시각 필드는 `date-time` 형식의 문자열이고, `author`, 평가 라벨 네 필드, `mentioned_tracks`의 `artist`는 `null`이 될 수 있습니다. 관리자용 챕터 조회의 `paragraphs`와 독자용 챕터 본문의 `paragraphs`가 문서에서 같은 스키마를 가리키고, 문서의 스키마 이름에 모듈 경로가 붙은 것(`app__`로 시작하는 이름)이 없습니다. 실제 응답이 그 상태의 문서 스키마에 맞습니다. 두 관문 테스트가 그대로 통과하고, `POST /api/admin/bundles`의 문서(TC-3.5.14)는 그대로입니다. **새 경로를 공개 경로에 넣거나, `null`이 될 수 있는 필드를 문서에 `null`이 될 수 없다고 실으면 실패해야 합니다.** | API.md 3절, 4.11절, ADR-052, ADR-057, ADR-059, E1 S1.5 |
| TC-4.5.12 | S4.5 | unit | `app/admin/` 아래의 Python 파일이 import하는 모듈을 읽습니다. | `app/admin/books_service.py`는 `sqlalchemy`, `app.adapters`, `app.books`를 import하지 않습니다. `app/admin/` 안에서 `app.books`를 import하는 파일은 `router.py`와 `books_router.py` 둘뿐이고, 둘 다 `app.books.repository`만 import합니다. `app/admin/router.py`, `service.py`, `schemas.py`, `validation.py`에는 조회 경로가 없습니다. 문단과 문장의 형식은 `app.core.schemas`에서 가져옵니다. **조회 `service`가 저장소의 구현체에 직접 기대거나, 응답 형식을 `app/books/schemas.py`에서 가져오거나, 문단의 형식을 `app/admin/`에 다시 선언하면 실패해야 합니다.** | ARCHITECTURE.md 8절, ADR-048, ADR-056 |
| TC-4.5.13 | S4.5 | integration | Epic 3의 정상 묶음(Epic 3 testcase.md의 머리에 적힌 책 묶음)을 묶음 적재 경로(`POST /api/admin/bundles`)로 올린 뒤, 응답의 `book.id`와 `version_no`로 버전 요약과 1챕터를 조회합니다. | 적재가 `200`이고, 버전 요약의 `chapter_count`가 `2`, `sentence_count`가 `10`, `scene_count`가 `3`이며 `embedding_models`의 `scene_count`가 `3`입니다. 1챕터의 `scenes`가 `s1`(0~2), `s2`(4~5)이고, `GET /api/books/sample-novel/chapters/1`의 문장이 묶음의 `sentences.jsonl`과 같습니다. **적재가 저장한 것을 조회가 다르게 읽으면 실패해야 합니다.** | API.md 4.9절, 4.11절, D-60 |
| TC-4.5.14 | S4.5 | manual | PR을 `main`에 합쳐 배포가 끝난 뒤, 운영의 백엔드에서 예시 책(`unsu-joeun-nal`, `bombom`, `memilkkot`)으로 일곱 경로를 부릅니다. 독자용 세 경로는 일반 사용자의 계정으로, 관리자용 네 경로는 관리자 계정으로 부르고, 관리자용 경로 하나를 일반 사용자의 계정으로도 부릅니다. 두 번 올린 책의 버전 1과 2를 모두 조회합니다. | 책 목록에 세 책이 처음 올린 순서로 나옵니다. 책 정보의 `version_no`가 관리자 목록의 `current_version_no`와 같고 `last_position`이 `null`입니다. 버전 요약의 `embedding_models`가 `test-random` 하나이며 그 `scene_count`가 버전의 `scene_count`와 같습니다. 챕터 조회의 `scenes` 길이가 버전 요약의 그 챕터 `scene_count`와 같습니다. 시각이 초 단위입니다. 일반 사용자가 부른 관리자용 경로는 `403 ADMIN_ONLY`입니다. | D-58, D-60, API.md 4.5절, 4.6절, 4.11절 |
| TC-4.5.15 | S4.5 | manual | TC-4.3.10과 같은 서버에서 Postman으로 관리자용 네 경로를 부릅니다. 두 번 올린 책의 버전 1과 2를 모두 조회하고, 없는 대상과 정수가 아닌 번호를 보내며, 쿠키 없이, 허용 목록 밖인 사람의 쿠키로, 역할이 `user`인 사람의 쿠키로도 부릅니다. 요청의 목록과 기대하는 값은 phase의 MANUAL 점검표에 있습니다. | 정상 요청은 `200`이고 필드가 API.md의 형식과 같습니다. 버전 목록이 큰 번호부터 나오고 최신인 버전이 하나이며, 버전 요약의 챕터, 문장, 장면의 수가 올린 묶음과 같고 `embedding_models`가 `test-random` 하나입니다. 챕터 조회의 `scenes` 길이가 버전 요약의 그 챕터 `scene_count`와 같고, 시각이 초 단위이며 `Z`로 끝납니다. 없는 대상은 `404 NOT_FOUND`, 정수가 아닌 번호는 `400 VALIDATION_ERROR`(`field`가 `version_no`나 `chapter_no`), 쿠키가 없으면 `401 NOT_AUTHENTICATED`, 허용 목록 밖이면 `403 NOT_ALLOWED`, 역할이 `user`이면 `403 ADMIN_ONLY`입니다. | API.md 2.2절, 4.11절, D-58, ADR-055, ADR-058 |

TC-4.3.10과 TC-4.5.15는 `unit`, `integration` 케이스와 같은 규칙을 봅니다. 다만 자동 테스트는 테스트 안에서 만든 책으로 앱을 프로세스 안에서 부르므로, compose로 빌드한 서버에 예시 묶음을 올린 뒤의 HTTP 응답은 보지 않습니다. 이 둘은 사람이 Postman으로 확인하며, phase의 MANUAL 점검표(`phases/4-books-reader/MANUAL.md`)로 옮깁니다.

TC-4.5.14는 이 Epic의 코드가 배포된 뒤에만 확인할 수 있으므로, MANUAL 점검표로 옮기지 않고 PR을 `main`에 합친 뒤에 확인합니다(E4 문서의 "끝나는 조건").

## 이 Epic에서 판정하지 않는 것

- `last_position`에 값이 채워지는지는 E6에서 판정합니다. 이 Epic에서 `last_position`이 언제나 `null`인 것은 결함이 아닙니다(API.md 4.5절).
- 독자용 응답에 장면이 없는 것, 독자가 옛 버전을 볼 수 없는 것은 결함이 아닙니다(ADR-005, ADR-013).
- 적재 응답의 `ignored_fields`와 `normalized_embeddings`, 묶음을 올린 사람, 벡터의 값을 조회할 수 없는 것은 결함이 아닙니다(ADR-053).
- 책 목록을 나누어 받거나 검색하거나 정렬을 고르는 방법이 없는 것은 결함이 아닙니다(ADR-054).
- 옛 버전을 조회했을 때 책의 제목, 저자, 언어가 그 버전을 올릴 때의 값이 아니라 최신 값인 것은 결함이 아닙니다(ADR-047).
- 임베딩 모델별 `scene_count`가 버전의 `scene_count`와 다른 책은 적재의 검증이 막으므로 만들어지지 않습니다. 그런 책을 조회했을 때 무엇을 응답하는지는 판정하지 않으며, 조회는 저장된 대로 셉니다.
- SQL로 현재 버전을 없애거나 챕터가 없는 버전을 만든 책처럼, 적재 경로로는 만들 수 없는 상태의 책을 조회했을 때의 응답은 판정하지 않습니다.
- 경로의 번호에서 앞에 `0`이 붙은 표기(`01`)와 `-0`을 받는지는 판정하지 않습니다. 숫자와 맨 앞의 `-`로만 된 표기이므로 정수로 받습니다(ADR-058).
- `404`와 `400`의 `message`와 `detail`의 `reason`의 문구는 판정하지 않습니다. 판정하는 것은 상태 코드, `code`, `detail`의 `field`입니다.
- 장편 규모의 책을 조회하는 데 걸리는 시간은 이 Epic에서 재지 않습니다. 텍스트팀의 실제 묶음을 받았을 때 확인합니다. 이 Epic이 판정하는 것은 질의의 수가 책의 크기에 따라 늘지 않는다는 것입니다(TC-4.2.8, TC-4.4.10).
- 응답의 캐시(`Cache-Control`, `ETag`)는 판정하지 않습니다. 계약에 없습니다.
- 책 목록, 리더, 관리자 화면이 응답을 어떻게 보여 주는지는 프론트엔드의 일입니다(FE #56).
- 캡션과 장면의 범위가 본문에 어울리는지는 텍스트팀의 일이며, 예시 책의 장면과 캡션은 뜻이 없는 자리 채움입니다(D-58).
