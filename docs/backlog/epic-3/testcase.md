---
title: Epic 3 테스트 케이스
description: Epic 3의 Story가 지켜야 하는 것을 확인하는 테스트 케이스의 목록이다.
---

# Epic 3 테스트 케이스

상태를 바꾸는 요청을 보내는 테스트는 `Origin: {FRONTEND_URL}` 헤더를 붙입니다(Epic 1의 testcase.md와 같습니다).

테스트에 쓰는 묶음은 모두 테스트 안에서 만듭니다. 견본 3편의 본문 파일과 네트워크에 기대지 않습니다. 케이스에서 "정상 묶음"은 아래의 책 묶음이며, 각 케이스는 적힌 곳만 바꾸고 나머지는 정상 묶음과 같게 둡니다.

- `manifest.json`: `bundle_type`은 `book`, `schema_version_no`는 `1`, `created_at`은 `2026-11-24T09:30:00Z`입니다. `book`은 `id`가 `sample-novel`, `title`이 `견본 소설`, `author`가 `견본 작가`, `language`가 `ko`이고, `chapters`는 (`chapter_no` 1, `제1장`, `first_sentence_idx` 0)과 (`chapter_no` 2, `제2장`, `first_sentence_idx` 6)입니다. `embedding_models`는 `muq-mulan`(512) 하나이고, `files`는 `sentences.jsonl`, `scenes.jsonl`, `scene_embeddings.muq-mulan.parquet`를 가리킵니다.
- `sentences.jsonl`: `idx`가 0부터 9까지인 문장 10개이며, n번째 줄이 `idx` n-1입니다. `is_paragraph_start`는 `idx` 0, 3, 6, 8에서만 `true`입니다.
- `scenes.jsonl`: 첫 줄은 `s1`(문장 0~2), 둘째 줄은 `s2`(문장 4~5), 셋째 줄은 `s3`(문장 6~9)입니다. 캡션은 영어 문장이고, 평가 라벨은 없으며, `mentioned_tracks`는 모두 `[]`입니다. 문장 3은 어느 장면에도 속하지 않습니다.
- `scene_embeddings.muq-mulan.parquet`: 세 장면의 벡터가 하나씩 있고, 모두 길이가 1인 32비트 실수 512개입니다.
- 등록된 임베딩 모델은 마이그레이션이 넣은 `muq-mulan`(512)과 `test-random`(512)입니다. 순수 로직의 케이스는 등록된 모델의 목록을 인자로 넘기므로, 차원이 작은 모델을 써도 됩니다.
- 받는 책 묶음의 규격 버전 번호는 따로 적지 않으면 `1`입니다.

"오류 하나"는 오류 목록에 그 `file`과 `line_no`의 항목이 정확히 하나 있고 다른 항목이 없다는 뜻입니다. 한 곳이 어긋났을 때 그것 때문에 따라 나오는 오류를 만들지 않아야 이 기준을 지킬 수 있습니다(E3 문서의 S3.3). `reason`은 글자 그대로 견주지 않고, 표에 적힌 필드 이름이나 값이 들어 있는지만 봅니다.

## S3.1 책 영역과 임베딩 모델의 저장

| TC | Story | 방식 | 케이스 | 합격 기준 | 대응 |
| --- | --- | --- | --- | --- | --- |
| TC-3.1.1 | S3.1 | integration | 마이그레이션한 데이터베이스를 본 뒤, 이 Epic의 마이그레이션을 한 단계 되돌리고 다시 올립니다. | 올린 상태에는 여섯 테이블이 있고, `embedding_models`에는 (`muq-mulan`, 512)와 (`test-random`, 512)의 두 행만 있습니다. 되돌리면 여섯 테이블이 없고 Epic 1의 세 테이블과 `vector` 확장은 남습니다. **모델 두 개를 넣지 않거나 되돌릴 수 없는 마이그레이션이면 실패해야 합니다.** | ARCHITECTURE.md 6절, ADR-043 |
| TC-3.1.2 | S3.1 | integration | `books`에 `id`를 바꿔 가며 행을 넣습니다. 넣을 값은 `unsu-joeun-nal`, `a1`, 영소문자 64자이고, 거부할 값은 `Sample`, `a_b`, `a--b`, `-a`, `a-`, 빈 문자열, 영소문자 65자입니다. | 넣을 값은 들어가고, 거부할 값은 모두 제약 위반으로 거부합니다. **`id`의 형식이나 길이의 제약을 빼고 구현하면 실패해야 합니다.** | ARCHITECTURE.md 6절, ADR-045 |
| TC-3.1.3 | S3.1 | integration | 한 책에 `version_no`가 같은 버전을 둘 넣습니다. 그리고 한 책에 `is_current`가 `true`인 버전을 둘 넣습니다. 마지막으로 한 책에 `is_current`가 `false`인 버전 둘과 `true`인 버전 하나를 넣고, 다른 책에도 `true`인 버전을 하나 넣습니다. | 앞의 두 경우는 유니크 제약 위반으로 거부하고, 마지막 경우는 모두 들어갑니다. **부분 유니크 인덱스를 빼거나 `is_current` 전체에 유니크를 걸면 실패해야 합니다.** | ARCHITECTURE.md 6절, ADR-047 |
| TC-3.1.4 | S3.1 | integration | 한 버전에 `external_id`가 같은 장면을 둘 넣습니다. 그리고 서로 다른 두 버전에 `external_id`가 같은 장면을 하나씩 넣습니다. | 앞의 경우는 유니크 제약 위반으로 거부하고, 뒤의 경우는 들어갑니다. **`external_id`에 버전을 빼고 유니크를 걸면 실패해야 합니다.** | ARCHITECTURE.md 6절, ADR-045 |
| TC-3.1.5 | S3.1 | integration | `embedding_models`에 이미 있는 이름(`muq-mulan`)을 한 번 더 넣고, `dim`이 `0`인 모델과 `16001`인 모델을 넣습니다. 그리고 `dim`이 `1`인 모델과 `16000`인 모델을 넣습니다. | 앞의 세 경우는 제약 위반으로 거부하고, 뒤의 두 경우는 들어갑니다. **pgvector가 담지 못하는 차원의 모델이 등록되면 실패해야 합니다.** | ARCHITECTURE.md 6절, ADR-047, ADR-050 |
| TC-3.1.6 | S3.1 | integration | 책 두 권을 저장한 뒤 `DELETE FROM books WHERE id = ...`로 한 권을 지웁니다. | 지운 책의 `book_versions`, `chapters`, `scenes`, `scene_embeddings` 행이 하나도 없고, 다른 책의 행은 그대로이며, `embedding_models`의 행도 그대로입니다. **`ON DELETE CASCADE`를 하나라도 빼면 실패해야 합니다.** | ARCHITECTURE.md 6절, ADR-047, D-58 |
| TC-3.1.7 | S3.1 | integration | 그 모델의 벡터를 가진 책이 있는 상태에서 `embedding_models`의 그 행을 지웁니다. 그다음 책을 지우고 다시 지웁니다. | 처음에는 외래 키 위반으로 거부하고 벡터는 그대로이며, 책을 지운 뒤에는 지워집니다. **모델로 가는 외래 키에 `ON DELETE CASCADE`를 걸면 실패해야 합니다.** | ARCHITECTURE.md 6절, ADR-047 |
| TC-3.1.8 | S3.1 | integration | 검증을 마친 정상 묶음의 책을 repository로 저장합니다. 평가 라벨을 담은 장면 하나와 `mentioned_tracks`를 담은 장면 하나를 더해서 저장합니다. | 돌려준 버전 번호가 `1`입니다. `books`에 행이 하나, `book_versions`에 `version_no` 1이고 `is_current`가 `true`인 행이 하나 있습니다. `chapters`는 두 행이며 `first_sentence_idx`와 `last_sentence_idx`가 (0, 5)와 (6, 9)이고, `content`가 넘긴 본문과 같습니다. `scenes`의 `external_id`, 범위, 캡션이 넘긴 값과 같고, 평가 라벨이 없는 장면의 네 컬럼은 `NULL`이며, 언급된 곡이 없는 장면의 `mentioned_tracks`는 빈 목록입니다. `scene_embeddings`는 장면마다 한 행이고 벡터의 값이 넘긴 값과 32비트 실수의 오차 안에서 같습니다. | ARCHITECTURE.md 6절, ADR-012 |
| TC-3.1.9 | S3.1 | integration | 같은 `id`의 책을, 제목과 장면을 바꿔 한 번 더 저장합니다. | 돌려준 버전 번호가 `2`입니다. 버전 1은 `is_current`가 `false`이고 그 챕터, 장면, 벡터의 행이 그대로 있습니다. 버전 2는 `is_current`가 `true`입니다. `books`의 행은 하나이고 제목이 새 값이며, `created_at`은 그대로이고 `updated_at`은 더 늦습니다. **이전 버전을 지우거나 덮어쓰면, 또는 `is_current`를 내리지 않으면 실패해야 합니다.** | AI_CONTRACT.md 6절, ADR-013, ADR-047 |
| TC-3.1.10 | S3.1 | integration | 두 데이터베이스 세션으로 같은 `id`의 책을 저장합니다. 첫 데이터베이스 세션이 저장을 부르고 커밋하지 않은 상태에서 둘째 데이터베이스 세션이 저장을 부르고, 그다음 첫 데이터베이스 세션을 커밋하고 둘째 데이터베이스 세션을 커밋합니다. | 둘째 데이터베이스 세션의 저장은 첫 데이터베이스 세션이 커밋하기 전에는 끝나지 않습니다. 두 저장이 모두 성공하고 버전 번호는 `1`과 `2`이며, `is_current`가 `true`인 버전은 하나입니다. **`books`의 행을 잠그지 않고 가장 큰 `version_no`를 읽으면 실패해야 합니다.** | API.md 4.9절의 동작 순서, ADR-047 |
| TC-3.1.11 | S3.1 | integration | 책을 저장한 데이터베이스 세션을 커밋하지 않고 되돌립니다. | 여섯 테이블 가운데 `embedding_models`를 뺀 다섯 테이블에 행이 없습니다. **repository가 스스로 커밋하면 실패해야 합니다.** | ADR-019 |
| TC-3.1.12 | S3.1 | integration | repository로 등록된 모델을 읽고, SQL로 (`extra-model`, 4)를 넣은 뒤 같은 repository로 다시 읽습니다. 그다음 그 모델과 `muq-mulan`의 벡터를 함께 가진 책을 저장합니다. | 처음에는 두 모델이, 다음에는 세 모델이 이름과 차원과 함께 나옵니다. 저장이 성공하고, `scene_embeddings`에 4차원 벡터와 512차원 벡터가 함께 있습니다. **모델의 목록을 메모리에 담아 두거나 벡터 컬럼의 차원을 고정하면 실패해야 합니다.** | ARCHITECTURE.md 6절, ADR-043 |

## S3.2 묶음 읽기

| TC | Story | 방식 | 케이스 | 합격 기준 | 대응 |
| --- | --- | --- | --- | --- | --- |
| TC-3.2.1 | S3.2 | unit | 정상 묶음의 zip을 어댑터로 읽습니다. | 오류가 없습니다. `manifest.json`의 값, `sentences.jsonl`의 10줄(줄 번호 1부터 10), `scenes.jsonl`의 3줄, 벡터 파일의 세 행(`id`와 실수 512개)이 묶음에 넣은 값과 같습니다. | AI_CONTRACT.md 4절 |
| TC-3.2.2 | S3.2 | unit | 빈 바이트, 임의의 바이트, 중간에서 잘린 zip을 각각 읽습니다. | 세 경우 모두 예외가 나오지 않고, `file`이 빈 문자열인 오류 하나가 나옵니다. **zip 라이브러리의 예외가 그대로 나가면 실패해야 합니다.** | API.md 4.9절, AI_CONTRACT.md 5절 |
| TC-3.2.3 | S3.2 | unit | 푼 크기의 상한을 1MB로 둡니다. 0으로 채운 파일이 든 zip을 만들되, 푼 크기의 합이 정확히 1,048,576바이트인 것과 1,048,577바이트인 것을 각각 읽습니다. zip 안의 파일을 여는 함수는 불린 횟수를 세는 가짜로 감쌉니다. | 앞의 것은 크기의 오류가 없습니다. 뒤의 것은 `file`이 빈 문자열인 오류 하나가 나오고, 파일을 여는 함수가 한 번도 불리지 않습니다. **압축된 크기로 판정하거나, 파일을 푼 뒤에 크기를 재거나, 1MB를 1,000,000바이트로 세면 실패해야 합니다.** | AI_CONTRACT.md 2절과 5절, CONFIGURATION.md 3.6절, ADR-045 |
| TC-3.2.4 | S3.2 | unit | `manifest.json`이 없는 zip, `manifest.json`이 JSON이 아닌 zip, `manifest.json`이 최상위가 아니라 폴더 안에 있는 zip을 각각 읽습니다. | 세 경우 모두 `file`이 `manifest.json`이고 `line_no`가 없는 오류 하나가 나옵니다. | AI_CONTRACT.md 2절과 5절 |
| TC-3.2.5 | S3.2 | unit | 정상 묶음에서 `scenes.jsonl`을 뺀 zip을 읽습니다. | `file`이 `scenes.jsonl`인 오류 하나가 나오고, `sentences.jsonl`과 벡터 파일은 읽은 값이 있습니다. **한 파일이 없다고 나머지를 읽지 않으면 실패해야 합니다.** | AI_CONTRACT.md 5절, ADR-044 |
| TC-3.2.6 | S3.2 | unit | `sentences.jsonl`의 3번째 줄을 JSON이 아닌 글자로 바꾸고, 5번째 줄 자리에 빈 줄을 하나 끼웁니다. 그리고 UTF-8로 읽을 수 없는 바이트가 든 `scenes.jsonl`을 따로 읽습니다. | 앞의 경우는 `sentences.jsonl`의 `line_no` 3인 오류 하나가 나오고, 빈 줄은 오류가 아니며, 빈 줄 뒤의 줄들은 빈 줄을 센 줄 번호로 읽힙니다. 뒤의 경우는 `file`이 `scenes.jsonl`인 오류가 나옵니다. **줄 번호를 0부터 세거나, 빈 줄을 세지 않거나, 깨진 줄에서 읽기를 멈추면 실패해야 합니다.** | API.md 4.9절 |
| TC-3.2.7 | S3.2 | unit | `embedding` 열이 32비트 실수의 목록인 벡터 파일과 64비트 실수의 목록인 벡터 파일을 각각 읽습니다. 그리고 Parquet가 아닌 바이트로 된 벡터 파일, `embedding` 열이 없는 벡터 파일, `id` 열이 없는 벡터 파일을 각각 읽습니다. | 앞의 두 경우는 오류가 없고 값이 같습니다. 뒤의 세 경우는 `file`이 그 벡터 파일이고 `line_no`가 없는 오류 하나가 나옵니다. **64비트 실수의 열을 거부하면 실패해야 합니다.** | AI_CONTRACT.md 4.4절, ADR-045, ADR-046 |
| TC-3.2.8 | S3.2 | unit | 정상 묶음에 이름이 `../evil.txt`인 파일과 `/tmp/evil.txt`인 파일을 더한 zip을, 빈 임시 폴더를 작업 폴더로 두고 읽습니다. `zipfile`의 `extract`와 `extractall`은 부르면 실패하는 가짜로 바꿉니다. | 오류 없이 읽히고, 임시 폴더와 그 부모 폴더에 새 파일이 없으며, 가짜가 불리지 않습니다. **묶음을 디스크에 풀면 실패해야 합니다.** | E3 못 박을 것 |
| TC-3.2.9 | S3.2 | unit | `manifest.json`의 `files`가 객체가 아니라 목록인 zip, `files.sentences`가 숫자인 zip, `manifest.json`이 객체가 아니라 목록인 zip을 각각 읽습니다. | 세 경우 모두 예외가 나오지 않고, 읽은 `manifest.json`의 값이 그대로 나옵니다. 모양이 틀렸다는 오류는 어댑터가 아니라 검증이 냅니다(TC-3.3.2). | ADR-048 |
| TC-3.2.10 | S3.2 | unit | `BUNDLE_MAX_UNCOMPRESSED_SIZE_MB` 없이, 그리고 `200`, `0`, `-1`로 각각 설정 클래스를 만듭니다. | 없으면 `100`이고 `200`은 받으며, `0`과 `-1`은 설정을 만들 때 검증 오류가 납니다. | CONFIGURATION.md 3.6절 |
| TC-3.2.11 | S3.2 | unit | `app/` 아래의 모든 Python 파일과 `pyproject.toml`의 의존성 목록을 읽습니다. | `pyarrow`를 import하는 파일은 `app/adapters/bundle.py`뿐이고, 의존성에 `pandas`와 `numpy`가 없습니다. **`service`나 검증 로직이 pyarrow를 import하면 실패해야 합니다.** | ADR-046 |
| TC-3.2.12 | S3.2 | unit | 정상 묶음에서 `scenes.jsonl`만 bzip2, LZMA, Zstandard로 각각 다시 압축한 zip을 읽습니다. 그리고 압축하지 않은 것과 deflate로 압축한 것을 읽습니다. zip 안의 파일을 여는 함수는 불린 이름을 기록하는 가짜로 감쌉니다. | 앞의 세 경우는 `file`이 `scenes.jsonl`이고 `line_no`가 없는 오류 하나이며, `scenes.jsonl`을 열지 않고, 나머지 파일은 읽은 값이 있습니다. 뒤의 두 경우는 오류가 없습니다. **압축을 풀기 시작한 뒤에 크기로 자르면 실패해야 합니다.** | AI_CONTRACT.md 2절과 5절, ADR-050 |
| TC-3.2.13 | S3.2 | unit | `manifest.json`의 `files.scenes`를 `data/scenes.jsonl`로 바꾸고, zip에도 그 이름으로 `scenes.jsonl`의 내용을 넣어 읽습니다. | `file`이 `data/scenes.jsonl`이고 `line_no`가 없는 오류 하나이며, `reason`이 파일을 최상위에 두라고 알립니다. 그 파일은 읽은 값이 없고, 나머지 파일은 읽은 값이 있습니다. **폴더 안의 파일을 읽어 적재하면 실패해야 합니다.** | AI_CONTRACT.md 2절과 5절, ADR-050 |

## S3.3 책 묶음의 검증

이 절의 케이스는 읽은 묶음과 등록된 모델의 목록을 검증 로직에 직접 넘깁니다. zip과 데이터베이스를 쓰지 않습니다.

| TC | Story | 방식 | 케이스 | 합격 기준 | 대응 |
| --- | --- | --- | --- | --- | --- |
| TC-3.3.1 | S3.3 | unit | 정상 묶음을 검증합니다. | 오류, 무시한 필드, 정규화한 벡터가 모두 없습니다. 결과의 책 정보, 장면 셋의 ID와 범위와 캡션, 장면마다의 벡터가 묶음의 값과 같습니다. | AI_CONTRACT.md 4절과 5절 |
| TC-3.3.2 | S3.3 | unit | 아래 "`manifest.json`의 경우"의 표대로 정상 묶음을 한 곳씩 바꿔 검증합니다. | 표의 기대와 같습니다. 오류는 모두 `file`이 `manifest.json`이고 `line_no`가 없습니다. **필수 필드, 책 ID의 형식, 챕터의 규칙, 모델의 대조 가운데 하나라도 빼고 구현하면 실패해야 합니다.** | AI_CONTRACT.md 4.1절과 5절, ADR-043, ADR-045 |
| TC-3.3.3 | S3.3 | unit | 아래 "`sentences.jsonl`의 경우"의 표대로 바꿔 검증합니다. | 표의 기대와 같습니다. **문장 인덱스가 0부터 빠짐없이 이어지는지를 확인하지 않으면 실패해야 합니다.** | AI_CONTRACT.md 4.2절과 5절 |
| TC-3.3.4 | S3.3 | unit | 아래 "`scenes.jsonl`의 경우"의 표대로 바꿔 검증합니다. | 표의 기대와 같습니다. **장면의 범위나 겹침을 확인하지 않거나, 평가 라벨이 없는 장면을 거부하거나, 값이 있는 라벨을 검사하지 않으면 실패해야 합니다.** | AI_CONTRACT.md 2절, 4.3절, 5절, ADR-041, ADR-042 |
| TC-3.3.5 | S3.3 | unit | 아래 "벡터 파일의 경우"의 표대로 바꿔 검증합니다. | 표의 기대와 같습니다. 오류는 모두 `file`이 그 벡터 파일이고 `line_no`가 없으며, `reason`에 문제가 된 장면의 ID가 들어 있습니다. **NaN이나 무한대를 받아들이거나, 벡터가 없는 장면을 받아들이면 실패해야 합니다.** | AI_CONTRACT.md 2절, 4.4절, 5절, ADR-045 |
| TC-3.3.6 | S3.3 | unit | 정상 묶음에서 다섯 곳을 한꺼번에 바꿉니다. `book.id`를 `Sample`로, `sentences.jsonl`의 4번째 줄의 `text`를 빼고, `scenes.jsonl`의 1번째 줄의 `valence`를 `1.5`로, 3번째 줄의 `end_sentence_idx`를 `10`으로, `s2`의 벡터 값 하나를 NaN으로 바꿉니다. 그리고 문장이 300개인 묶음의 모든 줄에서 `text`를 뺀 것을 따로 검증합니다. | 앞의 경우는 오류가 정확히 다섯 개이고, 각각의 `file`과 `line_no`가 바꾼 곳과 같습니다. 뒤의 경우는 오류가 300개입니다. **첫 오류에서 멈추거나 오류의 수를 자르면 실패해야 합니다.** | ADR-044, E3 못 박을 것 |
| TC-3.3.7 | S3.3 | unit | 정상 묶음에 규격에 없는 필드를 더합니다. `manifest.json`의 최상위에 `note`, `book`에 `subtitle`, 두 챕터 모두에 `page`, `embedding_models`의 항목에 `revision`을 더합니다. `sentences.jsonl`의 세 줄에 `speaker`를 더합니다. `scenes.jsonl`의 두 줄에 `literary_tags`를, 한 줄에 `valance`(오타)를 더하고, 한 장면의 `mentioned_tracks` 항목 둘에 `composer`를 더합니다. | 오류가 없습니다. 무시한 필드는 정확히 여덟 개이며 겹치는 항목이 없습니다. `manifest.json`의 `note`, `book.subtitle`, `book.chapters.page`, `embedding_models.revision`, `sentences.jsonl`의 `speaker`, `scenes.jsonl`의 `literary_tags`, `valance`, `mentioned_tracks.composer`입니다. 결과의 책에는 이 필드들의 값이 어디에도 없습니다. **규격에 없는 필드를 오류로 올리거나, 항목의 인덱스를 붙이거나(`mentioned_tracks.0.composer`), 줄마다 따로 담으면 실패해야 합니다.** | API.md 4.9절, AI_CONTRACT.md 2절, ADR-044 |
| TC-3.3.8 | S3.3 | unit | 4차원 모델 `test-model`을 등록된 모델로 넘기고, 장면 여섯 개의 벡터를 길이가 각각 `1.0`, `1.0009`, `0.9991`, `1.0011`, `0.9989`, `2.0`이 되게 만든 묶음을 검증합니다. | 오류가 없습니다. `normalized_embeddings`는 그 벡터 파일 하나이고 `count`가 `3`입니다. 앞의 세 벡터는 받은 값 그대로이고, 뒤의 세 벡터는 길이가 1과 `0.000001` 안에서 같으며 방향(값들의 비)이 받은 벡터와 같습니다. **경계를 `0.001`이 아닌 값으로 두거나, 정규화한 수를 세지 않거나, 길이가 맞는 벡터까지 다시 나누면 실패해야 합니다.** | AI_CONTRACT.md 2절, API.md 4.9절, ADR-045 |
| TC-3.3.9 | S3.3 | unit | 모델 두 개(`muq-mulan`과 `test-random`)의 벡터 파일을 담은 묶음에서, `test-random` 파일의 벡터 둘만 길이를 `2.0`으로 만들어 검증합니다. 그리고 정상 묶음을 검증합니다. | 앞의 경우 `normalized_embeddings`에는 `test-random` 파일의 항목 하나만 있고 `count`가 `2`입니다. 뒤의 경우는 빈 목록입니다. **정규화한 벡터가 없는 파일을 `count` 0으로 담으면 실패해야 합니다.** | API.md 4.9절 |
| TC-3.3.10 | S3.3 | unit | 정상 묶음을 검증한 결과에서 챕터의 본문을 봅니다. 그리고 `idx` 6인 문장(2챕터의 첫 문장)의 `is_paragraph_start`를 `false`로 바꿔 다시 봅니다. | 1챕터는 문장 0~5이고 문단이 둘(문장 0~2, 3~5)이며, 2챕터는 문장 6~9이고 문단이 둘(문장 6~7, 8~9)입니다. `paragraph_idx`는 챕터마다 0부터 세고, 문장마다 `idx`와 `text`가 있습니다. 본문은 `{"paragraphs": [...]}`인 객체이며, 그 배열은 API.md 4.6절의 `paragraphs`와 같습니다. `is_paragraph_start`를 바꾼 뒤에도 결과가 같습니다. **문단을 책 전체에서 이어 세거나, 챕터의 첫 문장을 앞 챕터의 문단에 붙이면 실패해야 합니다.** | API.md 4.6절, ARCHITECTURE.md 6절, AI_CONTRACT.md 4.2절, ADR-016 |
| TC-3.3.11 | S3.3 | unit | `bundle_type`이 `music`인 묶음, `audio`인 묶음, `schema_version_no`가 `2`인 묶음을 각각 검증합니다. 세 묶음 모두 `sentences.jsonl`에도 어긋난 줄이 있습니다. | 세 경우 모두 `manifest.json`의 오류 하나만 나오고, `sentences.jsonl`의 오류는 나오지 않습니다. **음악 묶음을 책 묶음의 규칙으로 검사해 오류를 쏟아 내면 실패해야 합니다.** | API.md 4.9절, AI_CONTRACT.md 5절 |
| TC-3.3.12 | S3.3 | unit | 같은 묶음을 두 번 검증합니다. 검증하는 동안 파일을 여는 함수, 시각을 읽는 함수, 난수 모듈은 부르면 실패하는 가짜로 바꿉니다. | 두 결과(오류의 목록과 순서, 무시한 필드, 정규화한 수, 책)가 같고, 가짜가 불리지 않습니다. 넘긴 묶음의 값은 검증 뒤에도 바뀌지 않습니다. | E3 S3.3 못 박을 것 |
| TC-3.3.13 | S3.3 | unit | 받는 규격 버전 번호를 `2`로 넘기고, `schema_version_no`가 `2`인 묶음과 `1`인 묶음(정상 묶음)을 각각 검증합니다. | 앞의 것은 오류 없이 통과하고, 뒤의 것은 `manifest.json`의 오류 하나이며 `reason`에 받은 번호 `1`과 받는 번호 `2`가 있습니다. **받는 번호를 코드에 `1`로 적어 두면 실패해야 합니다.** | CONFIGURATION.md 3.6절, ADR-049 |
| TC-3.3.14 | S3.3 | unit | 저장하는 문자열(책의 제목·저자·언어, 챕터의 제목, 문장의 `text`, 장면의 `id`·`caption`·`tags`, `mentioned_tracks`의 `title`·`artist`)에 U+0000이나 짝이 없는 서로게이트를 하나씩 넣어 검증합니다. 그리고 이모지처럼 짝이 맞는 글자를 넣어 검증합니다. | 앞의 경우는 각각 그 필드를 가리키는 오류 하나이며, `reason`에 받은 값 대신 글자의 위치와 코드 포인트가 있습니다. 장면의 `id`인 경우에도 벡터 파일의 오류가 따라 나오지 않습니다. 뒤의 경우는 통과하고 글자가 그대로 담깁니다. **검증을 통과시켜 저장에서 `500`이 되면 실패해야 합니다.** | AI_CONTRACT.md 2절과 5절, ADR-050 |

### `manifest.json`의 경우

TC-3.3.2의 합격 기준입니다. "통과"는 오류가 없다는 뜻입니다. "오류"는 `manifest.json`을 가리키는 오류가 하나 이상 있고, 다른 파일을 가리키는 오류는 없다는 뜻입니다.

| 바꾼 곳 | 기대 |
| --- | --- |
| `book`을 뺌 | 오류 |
| `book.id`를 뺌 / 숫자 `7`로 바꿈 | 오류 |
| `book.id`를 `Sample-Novel`, `sample--novel`, `sample_novel`, `-sample`, 영소문자 65자로 바꿈 | 각각 오류 |
| `book.id`를 `a1`, 영소문자 64자로 바꿈 | 통과 |
| `book.title`을 뺌 / `book.language`를 뺌 / `created_at`을 뺌 | 각각 오류 |
| `book.author`를 뺌 / `null`로 바꿈 | 통과. 결과의 저자가 없습니다. |
| `book.author`를 숫자로 바꿈 | 오류 |
| `chapters`를 뺌 / 빈 목록으로 바꿈 / 객체로 바꿈 | 각각 오류 |
| 둘째 챕터의 `chapter_no`를 `3`으로 바꿈 | 오류 |
| 두 챕터의 `chapter_no`를 `2`, `3`으로 바꿈 | 오류 |
| 첫 챕터의 `first_sentence_idx`를 `1`로 바꿈 | 오류 |
| 둘째 챕터의 `first_sentence_idx`를 `0`으로 바꿈 (첫 챕터와 같음) | 오류 |
| 둘째 챕터의 `first_sentence_idx`를 `10`으로 바꿈 (마지막 문장 인덱스 9를 넘음) | 오류 |
| 둘째 챕터의 `first_sentence_idx`를 `9`로 바꿈 | 통과. 2챕터는 문장 하나입니다. |
| 챕터의 `title`을 뺌 / `chapter_no`를 `true`로 바꿈 | 각각 오류 |
| `embedding_models`를 뺌 / 빈 목록으로 바꿈 | 각각 오류 |
| 모델의 이름을 `MuQ-MuLan`으로 바꿈 / 끝에 공백을 붙임 | 각각 오류. `reason`에 그 이름이 있습니다. |
| 모델의 `dim`을 `256`으로 바꿈 | 오류 |
| 같은 모델을 `embedding_models`에 두 번 적음 | 오류 |
| `files.embeddings`에서 그 모델의 항목을 뺌 | 오류 |
| `files.embeddings`에 `embedding_models`에 없는 모델의 항목을 더함 | 오류 |
| `files`를 뺌 / 목록으로 바꿈 / `files.sentences`를 숫자로 바꿈 | 각각 오류 |
| `schema_version_no`를 문자열 `"1"`로 바꿈 | 오류 |
| `manifest.json`의 값이 객체가 아니라 목록임 | 오류 |

### `sentences.jsonl`의 경우

TC-3.3.3의 합격 기준입니다. "n번째 줄의 오류"는 `file`이 `sentences.jsonl`이고 `line_no`가 n인 오류 하나입니다.

| 바꾼 곳 | 기대 |
| --- | --- |
| 4번째 줄의 `idx`를 뺌 / 문자열 `"3"`으로 바꿈 / `true`로 바꿈 | 각각 4번째 줄의 오류. 뒤의 줄들에 "이어지지 않는다"는 오류가 따라 나오지 않습니다. |
| 1번째 줄을 뺌 (`idx`가 1부터 시작) | `sentences.jsonl`의 오류가 하나 이상이고, 그 가운데 1번째 줄을 가리키는 것이 있습니다. |
| 4번째 줄을 뺌 (`idx`가 2 다음에 4) | `sentences.jsonl`의 오류가 하나 이상이고, 그 가운데 4번째 줄을 가리키며 `reason`에 기대한 인덱스 `3`이 있는 것이 있습니다. |
| 4번째 줄의 `idx`를 `2`로 바꿈 (중복) | `sentences.jsonl`의 오류가 하나 이상이고, 그 가운데 4번째 줄을 가리키는 것이 있습니다. |
| 4번째 줄의 `is_paragraph_start`를 뺌 / 문자열 `"true"`로 바꿈 | 각각 4번째 줄의 오류 |
| 4번째 줄의 `text`를 뺌 / 숫자로 바꿈 | 각각 4번째 줄의 오류 |
| 4번째 줄의 값이 객체가 아니라 목록임 | 4번째 줄의 오류 |
| 줄이 하나도 없음 | `sentences.jsonl`의 `line_no` 없는 오류 |

### `scenes.jsonl`의 경우

TC-3.3.4의 합격 기준입니다. "n번째 줄의 오류"는 `file`이 `scenes.jsonl`이고 `line_no`가 n인 오류 하나입니다.

| 바꾼 곳 | 기대 |
| --- | --- |
| 줄이 하나도 없음 | `scenes.jsonl`의 `line_no` 없는 오류 |
| 2번째 줄의 `id`를 `s1`로 바꿈 (중복) | `scenes.jsonl`의 오류는 2번째 줄의 것 하나입니다. 벡터 파일을 가리키는 오류는 세지 않습니다. |
| 2번째 줄의 `id`를 뺌 / 숫자로 바꿈 | 각각 `scenes.jsonl`의 오류는 2번째 줄의 것 하나입니다. 벡터 파일을 가리키는 오류는 세지 않습니다. |
| 1번째 줄의 `id`를 영문자 201자로 / 한글 67자(201바이트)로 바꾸고, 벡터 파일의 `s1`도 같은 ID로 바꿈 | 각각 1번째 줄의 오류 하나뿐이며, `reason`에 200바이트의 상한이 있습니다. |
| 1번째 줄의 `id`를 영문자 200자로 / 한글 66자에 영문자 2자(200바이트)로 바꾸고, 벡터 파일의 `s1`도 같은 ID로 바꿈 | 각각 통과 |
| 2번째 줄의 `end_sentence_idx`를 `3`으로 바꿈 (시작 4보다 작음) | 2번째 줄의 오류 |
| 3번째 줄의 `end_sentence_idx`를 `10`으로 바꿈 | 3번째 줄의 오류. `reason`에 `10`과 마지막 문장 인덱스 `9`가 있습니다. |
| 1번째 줄의 `start_sentence_idx`를 `-1`로 바꿈 | 1번째 줄의 오류 |
| 2번째 줄의 `end_sentence_idx`를 `6`으로 바꿈 (`s3`과 문장 6이 겹침) | 오류 하나이며, 2번째 줄이나 3번째 줄을 가리킵니다. `reason`에 겹친 상대 장면의 ID가 있습니다. |
| 세 줄의 순서를 `s3`, `s1`, `s2`로 바꿈 | 통과. 파일 안의 순서는 규칙이 아닙니다. |
| 장면 하나가 두 챕터에 걸침 (`s2`를 문장 4~6, `s3`을 문장 7~9로) | 통과. 규격은 챕터의 경계를 요구하지 않습니다. |
| 2번째 줄의 `caption`을 뺌 / 숫자로 바꿈 | 각각 2번째 줄의 오류. 그 장면의 벡터가 "없는 장면을 가리킨다"는 오류가 따라 나오지 않습니다. |
| 2번째 줄의 `mentioned_tracks`를 뺌 / `null`로 바꿈 / 객체로 바꿈 | 각각 2번째 줄의 오류 |
| `mentioned_tracks`를 `[{"title": "Michelle"}]`, `[{"title": "Michelle", "artist": null}]`, `[{"title": "Michelle", "artist": "The Beatles"}]`로 바꿈 | 각각 통과. 결과에 받은 순서와 값 그대로 담기고, `artist`가 없으면 `null`입니다. |
| `mentioned_tracks`의 항목에서 `title`을 뺌 / `""`로 바꿈 / `null`로 바꿈 / 숫자로 바꿈 | 각각 2번째 줄의 오류 |
| `mentioned_tracks`의 항목의 `artist`를 숫자로 바꿈 / 항목이 객체가 아니라 문자열임 | 각각 2번째 줄의 오류 |
| 평가 라벨 네 필드를 모두 `null`로 적음 | 통과. 적지 않은 것과 결과가 같습니다. |
| `valence`를 `-1`, `1`, `0`으로 / `arousal`을 `-1`, `1`로 적음 | 각각 통과 |
| `valence`를 `1.5`로 / `arousal`을 `-1.01`로 적음 | 각각 그 줄의 오류 |
| `valence`를 문자열 `"0.3"`으로 / `true`로 적음 | 각각 그 줄의 오류 |
| `tags`만 `["sad"]`로 적고 나머지 라벨은 적지 않음 | 통과 |
| `tags`를 `[]`로 / `[1]`로 / 문자열 `"sad"`로 적음 | 각각 그 줄의 오류 |
| `gems`를 `["sadness", "tension"]`으로 적음 | 통과 |
| `gems`를 `[]`로 / `["fear"]`로 / `["sadness", "sadness"]`로 적음 | 각각 그 줄의 오류. `fear`의 경우 `reason`에 `fear`가 있습니다. |

### 벡터 파일의 경우

TC-3.3.5의 합격 기준입니다. "오류"는 `file`이 `scene_embeddings.muq-mulan.parquet`이고 `line_no`가 없는 오류 하나입니다.

| 바꾼 곳 | 기대 |
| --- | --- |
| `s2`의 벡터를 값 511개로 / 513개로 만듦 | 각각 오류 |
| `s2`의 벡터 값 하나를 NaN으로 / 양의 무한대로 / 음의 무한대로 바꿈 | 각각 오류. 정규화한 수에 세지 않습니다. |
| `s2`의 벡터 값을 모두 `0`으로 바꿈 | 오류 |
| `s2`의 행을 뺌 | 오류 |
| `id`가 `ghost`인 행을 더함 (없는 장면) | 오류 |
| `s2`의 행을 두 번 넣음 | 오류 |
| 벡터의 값에 `true`나 문자열이 섞임 | 오류 |
| 모델 두 개를 담은 묶음에서 둘째 모델의 파일에만 `s3`의 행이 없음 | 둘째 모델의 파일을 가리키는 오류 하나 |

## S3.4 적재 service

이 절의 `unit` 케이스는 가짜 `BundleReader`와 가짜 저장소를 끼웁니다.

| TC | Story | 방식 | 케이스 | 합격 기준 | 대응 |
| --- | --- | --- | --- | --- | --- |
| TC-3.4.1 | S3.4 | unit | 가짜 reader가 정상 묶음을 돌려주고, 가짜 저장소가 버전 번호 `3`을 돌려줍니다. | 결과의 묶음 종류가 `book`, 책의 ID가 `sample-novel`, 버전 번호가 `3`이고, 무시한 필드와 정규화한 벡터의 목록이 비어 있습니다. 저장소의 저장 기능은 한 번 불리며, 받은 책이 검증의 결과와 같습니다. | API.md 4.9절 |
| TC-3.4.2 | S3.4 | unit | 가짜 reader가 `valence`가 `1.5`인 장면이 든 묶음을 돌려줍니다. | `BUNDLE_INVALID`(422)의 오류가 나오고 `detail`에 그 줄의 항목이 있습니다. 저장소의 저장 기능은 한 번도 불리지 않습니다. **오류가 있는데 저장하면 실패해야 합니다.** | API.md 4.9절, ADR-019 |
| TC-3.4.3 | S3.4 | unit | 가짜 reader가 `scenes.jsonl`의 3번째 줄을 읽지 못했다는 오류와 함께, 1번째 줄의 `valence`가 `1.5`인 나머지 묶음을 돌려줍니다. | `detail`에 3번째 줄의 읽기 오류와 1번째 줄의 검증 오류가 모두 있습니다. **읽기의 오류가 있을 때 검증을 건너뛰면 실패해야 합니다.** | ADR-044, E3 못 박을 것 |
| TC-3.4.4 | S3.4 | unit | 가짜 reader가 `manifest.json`을 읽지 못했다는 오류만 돌려줍니다. 그리고 zip으로 읽을 수 없다는 오류만 돌려주는 경우도 봅니다. | 두 경우 모두 `BUNDLE_INVALID`이고 `detail`이 reader가 준 오류 하나이며, 예외로 끝나지 않습니다. | API.md 4.9절 |
| TC-3.4.5 | S3.4 | unit | 가짜 저장소의 저장 기능이 예외를 던집니다. | 그 예외가 그대로 나옵니다. `BUNDLE_INVALID`가 아닙니다. **저장의 실패를 묶음의 문제로 바꿔 응답하면 실패해야 합니다.** | API.md 4.9절 |
| TC-3.4.6 | S3.4 | unit | 가짜 저장소가 처음에는 `muq-mulan`만, 두 번째 호출부터는 `new-model`(4)도 돌려줍니다. `new-model`의 벡터를 담은 묶음을 같은 service로 두 번 적재합니다. | 처음에는 등록되지 않은 모델이라는 `BUNDLE_INVALID`이고, 두 번째에는 성공합니다. **모델의 목록을 service나 프로세스에 담아 두면 실패해야 합니다.** | ADR-043 |
| TC-3.4.7 | S3.4 | unit | 가짜 reader가 자신이 불린 스레드를 기록합니다. 이벤트 루프 안에서 적재를 부릅니다. | reader가 불린 스레드가 이벤트 루프의 스레드와 다릅니다. **묶음을 이벤트 루프에서 읽으면 실패해야 합니다.** | E3 S3.4 못 박을 것 |
| TC-3.4.8 | S3.4 | unit | 성공한 적재와 거부한 적재를 거치는 동안의 로그를 모읍니다. | 성공한 경우 로그에 책의 ID와 버전 번호가 있고, 거부한 경우 오류의 수가 있습니다. 두 경우 모두 로그에 문장의 본문과 캡션이 없습니다. | E3 못 박을 것 |

## S3.5 적재 경로

| TC | Story | 방식 | 케이스 | 합격 기준 | 대응 |
| --- | --- | --- | --- | --- | --- |
| TC-3.5.1 | S3.5 | integration | 허용 목록에 `admin`으로 있는 사람이 정상 묶음을 올립니다. | `200`이며 본문이 정확히 `bundle_type`(`book`), `book`(`id`가 `sample-novel`, `version_no`가 `1`), `ignored_fields`(`[]`), `normalized_embeddings`(`[]`)입니다. 데이터베이스에 책 하나, 현재 버전 하나, 챕터 둘, 장면 셋, 벡터 셋이 있습니다. **빈 목록인 필드를 응답에서 빼면 실패해야 합니다.** | API.md 4.9절 |
| TC-3.5.2 | S3.5 | integration | 같은 묶음의 제목과 장면을 바꿔 한 번 더 올립니다. | `200`이며 `version_no`가 `2`입니다. 데이터베이스에 버전이 둘이고 현재 버전은 하나이며, 버전 1의 장면과 벡터가 남아 있습니다. | API.md 4.9절, AI_CONTRACT.md 6절 |
| TC-3.5.3 | S3.5 | integration | `book.id`가 `Sample`이고 `scenes.jsonl`의 1번째 줄의 `gems`가 `["fear"]`인 묶음을 올립니다. | `422`이며 본문의 `code`가 `BUNDLE_INVALID`, `message`가 `묶음이 규격에 맞지 않습니다.`이고, `detail`이 항목 둘입니다. `manifest.json`의 항목에는 `line_no` 키가 없고, `scenes.jsonl`의 항목은 `line_no`가 `1`입니다. `embedding_models`를 뺀 다섯 테이블에 행이 없습니다. **오류가 있는데 일부를 저장하거나, `line_no`를 `null`로 담으면 실패해야 합니다.** | API.md 2.3절과 4.9절, ADR-019 |
| TC-3.5.4 | S3.5 | integration | 쿠키 없이, 허용 목록에서 빠진 사람의 쿠키로, 역할이 `user`인 사람의 쿠키로 각각 정상 묶음을 올립니다. 그리고 관리자의 쿠키에 `Origin: https://evil.example`을 붙여 올립니다. `BundleReader`는 불린 횟수를 세는 가짜로 바꿉니다. | 차례로 `401 NOT_AUTHENTICATED`, `403 NOT_ALLOWED`, `403 ADMIN_ONLY`, `403 ORIGIN_MISMATCH`입니다. 네 경우 모두 reader가 불리지 않고, 데이터베이스에 책이 없습니다. **관리자 관문을 걸지 않거나, 권한을 확인하기 전에 묶음을 읽으면 실패해야 합니다.** | API.md 2.2절, 2.4절, 4.9절 |
| TC-3.5.5 | S3.5 | unit | 관리자가 `file`이 아닌 이름(`bundle`)의 필드에 파일을 담아 올립니다. 그리고 multipart가 아닌 JSON 본문으로 올립니다. | 두 경우 모두 `400`이며 본문이 `code`가 `VALIDATION_ERROR`인 2.3절의 형식입니다. | API.md 2.3절과 4.9절 |
| TC-3.5.6 | S3.5 | unit | `BUNDLE_MAX_SIZE_MB`를 `1`로 둡니다. 관리자가 1,048,577바이트의 파일을 올리고, 같은 파일을 `Content-Length` 없이(chunked) 올리고, 정확히 1,048,576바이트의 임의의 바이트를 올립니다. `BundleReader`는 불린 횟수를 세는 가짜입니다. | 앞의 두 경우는 `413`이며 본문이 `code`가 `CONTENT_TOO_LARGE`, `message`가 `묶음이 너무 큽니다.`이고 reader가 불리지 않습니다. 마지막 경우는 `413`이 아니고 reader가 한 번 불립니다. **`Content-Length`만 믿거나, 상한과 같은 크기를 거부하거나, 1MB를 1,000,000바이트로 세면 실패해야 합니다.** | API.md 4.9절, CONFIGURATION.md 3.6절 |
| TC-3.5.7 | S3.5 | integration | 관리자가 zip이 아닌 텍스트 파일을 올립니다. 그리고 `bundle_type`이 `music`인 묶음을 올립니다. | 두 경우 모두 `422 BUNDLE_INVALID`입니다. 앞의 `detail`은 `file`이 빈 문자열인 항목 하나이고, 뒤의 `detail`은 `file`이 `manifest.json`인 항목 하나입니다. **zip이 아닌 파일을 `400`으로 응답하거나 음악 묶음을 적재하려 들면 실패해야 합니다.** | API.md 4.9절 |
| TC-3.5.8 | S3.5 | integration | 책을 저장하는 포트의 구현체를, 실제 repository로 저장한 뒤 예외를 던지는 것으로 바꾸고 정상 묶음을 올립니다. | `500`이며 본문이 `code`가 `INTERNAL_ERROR`인 2.3절의 형식이고, 예외의 내용이 본문에 없습니다. `embedding_models`를 뺀 다섯 테이블에 행이 없습니다. **저장 중에 실패했을 때 일부가 남으면 실패해야 합니다.** | API.md 2.3절과 4.9절, ADR-019 |
| TC-3.5.9 | S3.5 | integration | 길이가 `2.0`인 벡터 하나와, 규격에 없는 필드 `literary_tags`가 든 묶음을 올립니다. | `200`이며 `ignored_fields`가 `[{"file": "scenes.jsonl", "field": "literary_tags"}]`, `normalized_embeddings`가 `[{"file": "scene_embeddings.muq-mulan.parquet", "count": 1}]`입니다. 데이터베이스에 저장된 그 벡터의 길이가 1과 `0.0001` 안에서 같습니다. **정규화하지 않고 저장하면 실패해야 합니다.** | API.md 4.9절, ADR-044, ADR-045 |
| TC-3.5.10 | S3.5 | integration | 앱을 다시 만들지 않은 채 SQL로 (`new-model`, 4)를 넣고, 그 모델의 벡터를 담은 묶음을 올립니다. 그다음 그 책을 지우고 SQL로 모델을 뺀 뒤 같은 묶음을 다시 올립니다. | 처음에는 `200`이고, 다음에는 `422`이며 `detail`에 `manifest.json`의 항목이 있고 그 `reason`에 `new-model`이 있습니다. **모델의 목록을 서버가 시작할 때 한 번만 읽으면 실패해야 합니다.** | ADR-043 |
| TC-3.5.11 | S3.5 | unit | `/api/openapi.json`을 받습니다. 그리고 Epic 1의 경로 관문 테스트(TC-1.5.2, TC-1.5.4)를 공개 경로의 목록을 고치지 않은 채 돌립니다. | `POST /api/admin/bundles`가 있고 그 경로에 다른 메서드는 없습니다. 두 테스트가 그대로 통과합니다. **적재 경로를 공개 경로에 넣으면 실패해야 합니다.** | API.md 3절, E1 S1.5 |
| TC-3.5.12 | S3.5 | unit | `BUNDLE_MAX_SIZE_MB` 없이, 그리고 `20`, `0`, `-1`로 각각 설정 클래스를 만듭니다. `BOOK_BUNDLE_SCHEMA_VERSION_NO`도 없이, 그리고 `2`, `0`으로 각각 만듭니다. | 크기는 없으면 `30`이고 `20`은 받으며, `0`과 `-1`은 설정을 만들 때 검증 오류가 납니다. 버전 번호는 없으면 `1`이고 `2`는 받으며, `0`은 검증 오류가 납니다. | CONFIGURATION.md 3.6절, ADR-049 |
| TC-3.5.13 | S3.5 | integration | `BOOK_BUNDLE_SCHEMA_VERSION_NO`를 `2`로 둔 앱에 관리자가 정상 묶음(`schema_version_no` 1)을 올리고, `schema_version_no`만 `2`로 바꾼 묶음을 올립니다. | 앞의 것은 `422 BUNDLE_INVALID`이고 `detail`이 `manifest.json`의 항목 하나이며, 뒤의 것은 `200`입니다. **경로가 설정값을 검증에 넘기지 않으면 실패해야 합니다.** | API.md 4.9절, ADR-049 |
| TC-3.5.14 | S3.5 | unit | `/api/openapi.json`을 받아 앱의 모든 경로를 봅니다. 그리고 관리자 관문을 건 시험용 경로를 하나 더 등록한 앱의 문서를 받습니다. 적재 경로에는 쿠키 없이, 역할이 `user`인 사람의 쿠키로, 상한보다 큰 파일로, 규격에 어긋난 묶음으로 각각 올려 실제 응답을 받습니다. | 모든 경로에 `500 INTERNAL_ERROR`가 있고, `GET`이 아닌 경로에는 `403 ORIGIN_MISMATCH`가 있습니다. `GET /api/me`에는 `401 NOT_AUTHENTICATED`와 `403 NOT_ALLOWED`가, 적재 경로와 시험용 경로에는 그 둘과 `403 ADMIN_ONLY`가 있고, 적재 경로에는 `413 CONTENT_TOO_LARGE`와 `422 BUNDLE_INVALID`도 있습니다. `422`의 `detail` 항목은 `file`과 `reason`이 필수이고 `line_no`는 선택입니다. 실제 응답의 본문은 그 상태의 문서 스키마에 맞습니다. FastAPI의 기본 `422` 스키마(`HTTPValidationError`)는 문서에 없습니다. **관문을 건 경로를 더했는데 그 경로의 문서에 `401`이나 `403`이 빠지면 실패해야 합니다.** | API.md 2.3절, ADR-052 |

## S3.6 예시 묶음

이 절의 `unit` 케이스는 테스트 안에서 만든 작은 본문 파일을 입력으로 씁니다. 책이 둘이고, 책마다 챕터가 둘 이상이며, 챕터마다 문단이 여섯 개 이상입니다.

| TC | Story | 방식 | 케이스 | 합격 기준 | 대응 |
| --- | --- | --- | --- | --- | --- |
| TC-3.6.1 | S3.6 | unit | 스크립트로 묶음을 만들고, 만든 zip을 어댑터로 읽어 `test-random`(512)을 등록된 모델로 넘겨 검증합니다. 스크립트가 도는 동안 소켓을 여는 함수는 부르면 실패하는 가짜로 바꿉니다. | 출력 폴더에 `<책 ID>.zip`이 책마다 하나씩 있습니다. 모든 묶음이 오류, 무시한 필드, 정규화한 벡터 없이 통과하고, 가짜가 불리지 않습니다. **규격에 어긋난 묶음을 만들거나 네트워크를 쓰면 실패해야 합니다.** | D-58, AI_CONTRACT.md 4절 |
| TC-3.6.2 | S3.6 | unit | 같은 입력으로 스크립트를 서로 다른 폴더에 두 번 돌립니다. | 같은 책의 두 zip이 바이트까지 같습니다. 서로 다른 책의 벡터는 다릅니다. **시드를 고정하지 않거나, 만든 시각이 묶음에 들어가면 실패해야 합니다.** | D-58, E3 S3.6 못 박을 것 |
| TC-3.6.3 | S3.6 | unit | 만든 묶음의 내용을 입력과 견줍니다. | 문장의 수와 순서와 본문이 입력과 같고, `is_paragraph_start`가 입력의 문단이 시작하는 문장에서만 `true`이며, 챕터의 `first_sentence_idx`가 입력의 챕터 경계와 같습니다. 모든 장면이 문단의 첫 문장에서 시작해 문단의 마지막 문장에서 끝나고, 두 챕터에 걸친 장면이 없습니다. 책마다 어느 장면에도 속하지 않는 문장이 하나 이상, `mentioned_tracks`가 비어 있지 않은 장면이 하나 이상, 평가 라벨이 있는 장면이 하나 이상, 둘 다 없는 장면이 하나 이상 있습니다. `manifest.json`의 모델은 `test-random`(512) 하나뿐입니다. **장면이 문단의 중간에서 끊기거나, `muq-mulan`의 이름으로 벡터를 담으면 실패해야 합니다.** | D-58, E3 S3.6 못 박을 것 |
| TC-3.6.4 | S3.6 | unit | 입력 파일이 없는 경로로 스크립트를 돌립니다. | 0이 아닌 종료 코드로 끝나고, 출력에 본문 파일을 받는 방법이 적힌 README의 절 이름이 있으며, 출력 폴더에 파일이 생기지 않습니다. | E3 S3.6 못 박을 것 |
| TC-3.6.5 | S3.6 | integration | 스크립트가 만든 묶음 하나를 관리자의 쿠키로 `POST /api/admin/bundles`에 올리고, 한 번 더 올립니다. | 처음에는 `200`이며 `version_no`가 `1`이고 `ignored_fields`와 `normalized_embeddings`가 빈 목록입니다. 다음에는 `version_no`가 `2`입니다. | API.md 4.9절, D-58 |
| TC-3.6.6 | S3.6 | manual | PR을 `main`에 합쳐 배포가 끝난 뒤, 프론트엔드 레포의 견본 본문으로 만든 예시 묶음 3편(`unsu-joeun-nal`, `bombom`, `memilkkot`)을 운영의 백엔드에 관리자 계정으로 올립니다. 그 가운데 한 편을 한 번 더 올립니다. | 세 편 모두 `200`이며 `version_no`가 `1`이고 `ignored_fields`와 `normalized_embeddings`가 빈 목록입니다. 다시 올린 한 편은 `version_no`가 `2`입니다. 운영 데이터베이스의 `books`에 세 책이 있습니다. | D-58, API.md 4.9절 |
| TC-3.6.7 | S3.6 | measure | TC-3.6.6에서 묶음마다 요청을 보낸 때부터 응답을 받은 때까지의 시간을 잽니다. | 세 편의 시간과 묶음의 크기(zip의 바이트 수, 문장의 수, 장면의 수)를 INFRA.md의 "요청 시간 제한" 항목에 적습니다. 가장 오래 걸린 시간이 Cloud Run 서비스의 요청 시간 제한보다 짧습니다. | INFRA.md, ADR-019 |

TC-3.6.6과 TC-3.6.7은 이 Epic의 코드가 배포된 뒤에만 확인할 수 있으므로, phase의 MANUAL 점검표로 옮기지 않고 PR을 `main`에 합친 뒤에 확인합니다(E3 문서의 "끝나는 조건").

## S3.7 운영 SQL과 문서

| TC | Story | 방식 | 케이스 | 합격 기준 | 대응 |
| --- | --- | --- | --- | --- | --- |
| TC-3.7.1 | S3.7 | integration | 마이그레이션한 데이터베이스에서, README의 "임베딩 모델 넣고 빼기" 절에 있는 `sql` 블록을 읽어 적힌 순서대로 실행합니다. 넣는 블록을 실행한 뒤와 빼는 블록을 실행한 뒤에 `embedding_models`를 봅니다. | 오류 없이 끝납니다. 넣은 뒤에는 README가 예로 든 모델이 그 이름과 차원으로 있고, 뺀 뒤에는 없습니다. `muq-mulan`과 `test-random`은 끝까지 그대로입니다. **테이블이나 컬럼의 이름을 바꾸고 README를 고치지 않으면 실패해야 합니다.** | README, ADR-043 |
| TC-3.7.2 | S3.7 | integration | `test-random`의 벡터를 가진 책 `unsu-joeun-nal`, `bombom`, `memilkkot`과 `muq-mulan`의 벡터를 가진 책 `keep-me`를 저장합니다. 그다음 README의 "예시 책 지우기" 절에 있는 `sql` 블록을 읽어 적힌 순서대로 실행합니다. | 오류 없이 끝납니다. 예시 책 세 권과 그 버전, 챕터, 장면, 벡터가 하나도 없고, `keep-me`의 행은 그대로입니다. `embedding_models`에서 `test-random`이 없어지고 `muq-mulan`은 남습니다. **예시 책을 지우기 전에 모델을 지우게 적거나, 딸린 테이블을 하나씩 지우게 적어 스키마와 어긋나면 실패해야 합니다.** | README, ADR-047, D-58 |

## 이 Epic에서 판정하지 않는 것

- 음악 묶음의 적재는 E5에서 판정합니다. 이 Epic에서 음악 묶음이 `BUNDLE_INVALID`로 거부되는 것은 결함이 아닙니다(API.md 4.9절).
- 적재된 책이 책 목록과 챕터 본문의 응답으로 나오는지는 E4에서 판정합니다. 이 Epic은 데이터베이스에 저장된 내용만 봅니다.
- `mentioned_tracks`의 곡이 실제로 있는 곡인지, 표기가 원제와 공식 이름인지는 판정하지 않습니다. 백엔드는 받은 문자열을 그대로 저장합니다(ADR-042).
- 캡션과 `tags`가 영어인지, 캡션이 장면에 어울리는지, 장면이 잘 나뉘었는지는 텍스트팀의 일이며 백엔드는 검사하지 않습니다.
- 예시 묶음의 장면과 캡션과 벡터는 뜻이 없는 자리 채움입니다. 이 묶음으로 고른 곡이 장면에 어울리지 않는 것은 결함이 아닙니다(D-58).
- 오류의 `reason`의 문구는 판정하지 않습니다. 판정하는 것은 `file`, `line_no`, 그리고 `reason`에 문제가 된 필드의 이름이나 값이 들어 있는지입니다.
- 오류 목록과 무시한 필드 목록 안의 순서는 판정하지 않습니다. 다만 같은 묶음에는 언제나 같은 순서로 나와야 합니다(TC-3.3.12).
- Parquet 파일에 `id`와 `embedding` 말고 다른 열이 있는 것은 오류가 아니며, 무시한 필드로 알리지도 않습니다. 무시한 필드는 JSON 객체의 필드에만 해당합니다(AI_CONTRACT.md 2절).
- `manifest.json`에 적히지 않은 파일이 묶음에 더 들어 있는 것은 오류가 아니며, 백엔드는 그 파일을 읽지 않습니다.
- 책의 제목이나 캡션이 빈 문자열인 것은 판정하지 않습니다. 규격이 비어 있지 않아야 한다고 정한 것은 `mentioned_tracks`의 `title`뿐입니다(AI_CONTRACT.md 5절).
- 장편 규모의 묶음을 적재하는 데 걸리는 시간과 메모리는 이 Epic에서 재지 않습니다. 텍스트팀의 실제 묶음을 받았을 때 확인합니다.
- 프론트엔드의 호스팅이 `/api` 요청을 넘기는 경로의 요청 시간 제한과, 묶음을 올리는 화면은 프론트엔드의 일입니다(FE #49).
- 올린 책이나 옛 버전을 지우는 API, 임베딩 모델을 다루는 API, `dry_run`이 없는 것은 결함이 아닙니다(E3 문서의 "범위 밖").
