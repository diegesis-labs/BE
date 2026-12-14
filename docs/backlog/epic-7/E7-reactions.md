---
title: 반응 기록
description: 재생의 시작과 끝, 좋아요와 싫어요와 그 취소를 기록하고, 좋아요와 싫어요의 상태를 남겨 위치 알림의 후보에 표시하는 Epic의 정의다.
---


# Epic 7: 반응 기록


| 항목        | 값                     |
| --------- | --------------------- |
| GitHub 이슈 | #32                   |
| 마일스톤      | 5주차                   |
| phase     | `phases/7-reactions/` |


## 목표

프론트엔드는 후보를 재생하기 시작했을 때, 끝까지 재생했을 때, 사용자가 좋아요나 싫어요를 누르거나 취소했을 때 그 후보의 선곡 ID로 반응을 보냅니다. 백엔드는 반응을 모두 `playback_events`에 한 건씩 남깁니다. 좋아요와 싫어요는 `likes`와 `dislikes`에 "사용자가 지금 무엇을 좋아요하고 싫어요한 상태인지"로도 남깁니다. 우리 음악 목록의 후보는 좋아요를 곡에, 싫어요를 구간에 달고, 지정 곡 후보는 둘 다 그 Spotify 곡에 답니다([DECISIONS.md](../../DECISIONS.md)의 D-74). 이 Epic이 끝나면 실사용 테스트에서 어떤 후보가 실제로 재생됐고 사용자가 어디에서 어떻게 반응했는지가 평가 자료로 쌓입니다.

위치 알림은 새 후보 목록을 낼 때 두 상태를 읽어 후보의 `track.liked`와 `track.disliked`에 담습니다. 좋아요와 싫어요는 후보를 고르는 데 쓰지 않습니다. 싫어요한 구간과 Spotify 곡도 다시 후보로 나오며, 후보에 싫어요한 상태라는 표시만 붙습니다(D-75, [ADR.md](../../ADR.md)의 ADR-077).

반응 기록은 선곡 기록에서 반응의 대상을 찾고, 위치 알림은 반응 기록의 테이블에서 상태를 읽습니다. 두 기능은 서로의 테이블을 포트로 빌려 씁니다(ADR-078).

## 입력

- Epic 1이 만든 관문(`app/core/gate.py`의 `require_user`와 `CurrentUser`), 출처 확인(`app/core/origin.py`), 공통 에러 형식과 OpenAPI에 오류를 싣는 방법(`app/core/errors.py`의 `NOT_FOUND`, `raises`)이 있습니다.
- Epic 6이 만든 것이 있습니다.
  - JSON 본문을 관문 뒤에 읽는 의존성(`app/core/json_body.py`)과 JSON의 정수만 받는 본문의 정수 타입(`app/core/schemas.py`의 `BodyInt`)
  - 선곡 기록의 모델과 저장소(`app/recommendation/models.py`, `repository.py`의 `RecommendationRepository`, `get_recommendation_repository`)
  - 위치 알림의 `service`, 경로, 응답 형식(`app/recommendation/service.py`의 `PositionService`, `router.py`, `schemas.py`의 `PositionTrack`)
  - 서비스와 곡 ID의 쌍(`app/core/ports.py`의 `StreamingTrackRef`)과 서비스 등록표(`app/core/streaming.py`의 `read_refs`, `fields_from_refs`, `streaming_fields`)
  - 위치 알림의 테스트 도우미(`tests/support/recommendation.py`)와 SQL 문장을 세는 도우미(`tests/support/statements.py`)
  - 위치 알림의 MANUAL 점검에 쓴 Postman 컬렉션(`phases/6-position/manual.postman_collection.json`)
- 이 Epic의 계약을 정한 문서가 `main`에 합쳐져 있습니다. 엔드포인트의 형식과 동작 순서는 [API.md 4.7절](../../API.md#47-위치-알림)과 [4.8절](../../API.md#48-반응-기록)에, 흐름과 테이블과 코드 구조는 [ARCHITECTURE.md](../../ARCHITECTURE.md) 3절, 4절, 6절, 8절에 있습니다. 계약은 프론트엔드 담당자의 리뷰를 받았습니다(PR #31). `position_ms`의 범위는 ADR-078에 있습니다.
- 이 Epic에는 새 설정값이 없습니다.

## 끝나는 조건

이 Epic이 끝나면 아래의 엔드포인트와 테이블이 계약대로 동작합니다. 요청과 응답의 형식, 동작 순서, 스키마는 링크한 곳에만 있으며, 이 문서에는 옮겨 적지 않습니다(D-56).


| 엔드포인트                                 | 하는 일                                                                        | 계약                                           |
| ------------------------------------- | --------------------------------------------------------------------------- | -------------------------------------------- |
| `POST /api/recommendations/{id}/events` | 그 사용자의 선곡 기록에 반응 하나를 기록하고, 좋아요와 싫어요면 그 상태를 바꿉니다.                              | [API.md 4.8절](../../API.md#48-반응-기록)        |
| `POST /api/books/{book_id}/position`  | 새 후보 목록(`play`)의 후보마다 `track.liked`와 `track.disliked`에 그 사용자의 지금 상태를 담습니다. | [API.md 4.7절](../../API.md#47-위치-알림)        |



| 테이블               | 담는 것                                        | 스키마                                                  |
| ----------------- | ------------------------------------------- | ---------------------------------------------------- |
| `playback_events` | 검증을 통과한 반응 한 건마다 한 줄                        | [ARCHITECTURE.md 6절](../../ARCHITECTURE.md#6-데이터-모델) |
| `likes`           | 사용자가 지금 좋아요한 상태인 우리 곡과 지정 곡(쌍)              | [ARCHITECTURE.md 6절](../../ARCHITECTURE.md#6-데이터-모델) |
| `dislikes`        | 사용자가 지금 싫어요한 상태인 우리 구간과 지정 곡(쌍)             | [ARCHITECTURE.md 6절](../../ARCHITECTURE.md#6-데이터-모델) |


이 밖에 이 Epic이 만드는 것은 다음과 같습니다.

- 포트 `ReactionTargetReader`, `ReactionStore`, `ReactionStateReader`와 그 레코드가 있고, 앞의 것은 `RecommendationRepository`가, 뒤의 둘은 `app/playback/repository.py`의 `PlaybackRepository`가 구현합니다(S7.2, ADR-078).
- 위치 알림의 `service`가 `ReactionStateReader`로 후보의 상태를 읽습니다(S7.4).
- README의 "예시 책과 예시 음악 지우기"가 반응 기록과 좋아요, 싫어요가 어떻게 되는지를 알리고, 그 SQL이 반응이 있는 상태에서도 동작합니다(S7.1).

harness phase 안에서 확인하는 것은 다음과 같습니다.

- `phases/7-reactions/`의 모든 step이 완료되고, 리뷰와 처분이 닫힙니다.
- [testcase.md](testcase.md)의 `unit`과 `integration` 케이스가 `scripts/check.sh`에서 모두 통과합니다. 이 케이스들은 R2와 Spotify에 요청하지 않습니다.
- 사람이 phase의 MANUAL 점검표(TC-7.4.10)를 모두 체크합니다. 이 Epic의 worktree에서 띄운 서버에 예시 책과 예시 음악을 올리고, Postman 컬렉션으로 위치 알림과 반응 기록을 보내 후보의 표시와 세 테이블의 행을 확인하는 점검입니다.

PR을 연 뒤와 `main`에 합친 뒤에 확인하는 것은 다음과 같습니다.

1. PR에서 CI의 검사가 모두 통과합니다.
2. PR을 `main`에 합친 커밋의 CI에서 `deploy` job이 성공합니다. 이때 마이그레이션이 운영 데이터베이스에 세 테이블을 만듭니다.
3. 운영의 백엔드에서 위치 알림과 반응 기록을 한 번씩 확인합니다(TC-7.4.11).
4. PR을 `main`에 합치면 이 Epic의 이슈가 닫힙니다.

## 범위 밖


| 하지 않는 것                                                                                     | 맡는 곳                                                         |
| ------------------------------------------------------------------------------------------- | ------------------------------------------------------------ |
| 반응 기록을 CSV로 내보내는 경로(`GET /api/admin/exports/playback-events`)                                | 평가 자료 Epic(E9). 이 Epic은 그 CSV를 만들 수 있는 열을 저장하기만 합니다([API.md 4.10절](../../API.md#410-관리자-평가-자료-내보내기)). |
| 사용자가 임베딩 모델을 고르는 선곡 설정                                                                       | 선곡 설정 Epic(E8)                                               |
| 좋아요와 싫어요를 후보를 고르는 데 쓰는 일(싫어요한 것을 빼거나, 가중치를 두는 일)                                             | 하지 않습니다. 기록을 어떻게 쓸지는 MVP 뒤에 정합니다(D-75, ADR-077의 재검토 조건).      |
| 싫어요 뒤에 다음 후보를 트는 일, 후보를 모두 넘긴 뒤 틀지 않는 일, 좋아요한 뒤 들고 있는 후보의 표시를 바꾸는 일, 취소를 언제 어떻게 하게 할지 | 프론트엔드([API.md 4.7절](../../API.md#47-위치-알림)의 재생 규칙 5번, 6번, 8번, 4.8절)  |
| 일시정지와 다시 재생의 기록                                                                            | 하지 않습니다(D-46).                                               |
| 반응을 지우거나 고치는 API, 사용자의 좋아요와 싫어요 목록을 조회하는 API                                              | 만들지 않습니다.                                                    |
| `playback_events`의 인덱스                                                                     | 만들지 않습니다. 기간으로 뽑는 쿼리가 느리면 E9에서 더합니다(ADR-077의 재검토 조건).          |
| 재생 위치가 곡의 길이 안에 있는지 확인하는 일                                                                  | 하지 않습니다(ADR-077).                                            |
| Apple Music을 비롯한 다른 스트리밍 서비스의 상태                                                            | 만들지 않습니다. 더할 때 고칠 곳은 ADR-075와 ADR-077의 재검토 조건에 있습니다.         |


## 닫은 결정


| 날짜         | 결정                                                                                                                     | 기록된 곳         |
| ---------- | ---------------------------------------------------------------------------------------------------------------------- | ------------- |
| 2026-12-13 | 지정 곡에도 좋아요와 싫어요를 두고, 둘 다 그 Spotify 곡 단위로 적용합니다.                                                                       | D-74          |
| 2026-12-13 | 싫어요는 기록만 하고 후보를 고르는 데 쓰지 않으며, 취소할 수 있습니다. 좋아요는 곡 단위 그대로입니다.                                                            | D-75          |
| 2026-12-13 | 반응은 `playback_events`에, 좋아요와 싫어요의 상태는 장면 열이 없는 `likes`와 `dislikes`에 담습니다. 상태는 멱등하게 바꾸고, 반응의 순서는 검사하지 않습니다. 후보에 `disliked`를 담습니다. | ADR-077       |
| 2026-12-13 | 반응 기록은 `app/playback/`에 두고, 대상 찾기와 상태 읽기는 포트로 서로 빌려 씁니다. `position_ms`는 2147483647까지 받습니다.                                | ADR-078       |


## 못 박을 것 (Epic 전역)

- 새 경로를 관문 없이 열지 않습니다. 관문과 출처 확인은 경로와 본문의 형식을 검사하거나 데이터베이스의 다른 테이블을 읽기 전에 끝납니다. 로그인하지 않은 요청은 경로의 `id`가 UUID가 아니어도, 본문이 JSON이 아니어도 `400`이 아니라 `401`입니다. 그래서 JSON 본문은 경로 함수의 매개변수로 선언하지 않고 `app/core/json_body.py`의 의존성으로 읽습니다(ADR-076). 이유는 이 Epic의 경로가 모두 로그인한 사용자의 것이기 때문입니다([API.md 2.2절](../../API.md#22-로그인-상태)).
- 다른 사용자의 선곡 기록에 반응을 남기지 않습니다. 선곡 기록은 선곡 ID와 로그인한 사용자를 함께 조건으로 찾고, 없는 기록과 다른 사용자의 기록은 똑같이 `404 NOT_FOUND`입니다. 응답으로 둘을 구별할 수 없어야 합니다. 이유는 다른 사용자의 선곡 ID가 있는지를 응답으로 알 수 없게 하기 위해서입니다(ADR-077).
- 응답의 필드를 계약에 없는 이름으로 더하거나, 값이 없는 필드를 빼지 않습니다. 이유는 프론트엔드가 OpenAPI 문서에서 만든 타입으로 응답을 읽기 때문입니다([ADR-052](../../ADR.md#adr-052-openapi-문서에-경로가-내는-오류-응답을-모두-싣는다)).
- 요청 본문의 정수는 JSON의 정수만 받습니다. 문자열 `"1"`, `true`, `1.5`는 `400 VALIDATION_ERROR`입니다. `position_ms`는 0 이상 2147483647 이하이며, 그 밖의 정수도 `500`이 아니라 `400`입니다. 이유는 데이터베이스가 담을 수 없는 값이 서버의 오류로 보이면 안 되기 때문입니다([ADR-054](../../ADR.md#adr-054-책-조회-api의-세부), ADR-078).
- `playback_events`의 행은 넣기만 합니다. `app/` 안에 이 테이블의 행을 고치거나 지우는 문장이 없습니다. 같은 반응이 두 번 오면 두 줄입니다. 이유는 이 테이블이 평가 자료의 원본이기 때문입니다(ADR-077).
- 좋아요와 싫어요의 상태는 멱등하게 바꿉니다. 넣을 때는 이미 있으면 그대로 두는 `INSERT … ON CONFLICT DO NOTHING` 한 문장으로, 지울 때는 `DELETE` 한 문장으로 합니다. 행이 있는지 먼저 읽고 나서 쓰지 않습니다. 이유는 같은 반응이 동시에 두 번 와도 오류 없이 같은 상태가 되어야 하기 때문입니다(ADR-077).
- 반응의 행과 상태의 변경은 함께 저장되거나 함께 저장되지 않습니다. 저장소는 커밋하지 않으며, 트랜잭션의 끝은 요청의 데이터베이스 세션이 정합니다(ADR-072, ADR-078).
- 좋아요와 싫어요를 후보를 고르는 데 쓰지 않습니다. `VectorSearch`의 기능과 그 SQL, 지정 곡 후보를 고르는 `designated_tracks`는 바뀌지 않으며, 두 상태 테이블을 읽지 않습니다. 두 테이블을 읽는 것은 후보의 표시를 채우는 `ReactionStateReader` 하나뿐입니다. 이유는 싫어요를 어떻게 반영할지 아직 정하지 않았기 때문입니다(D-75).
- 반응이나 후보의 수만큼 SQL 문장을 보내지 않습니다. 반응 기록이 관문을 지난 뒤에 보내는 문장은 세 개 이하입니다. 위치 알림이 관문을 지난 뒤에 보내는 문장은 `keep`이면 두 개 이하, `play`이면 일곱 개 이하이며, 이 수는 후보의 수, k, 상태 테이블의 행 수와 상관없습니다. 이유는 위치 알림이 쪽을 넘길 때마다 오는 요청이기 때문입니다(ADR-078).
- 서비스에 따라 달라지는 것을 가운데에 두지 않습니다. `app/` 안에서 `spotify_track_id`라는 이름을 적는 곳은 지금처럼 등록표(`app/core/streaming.py`), `schemas` 파일, `models` 파일뿐입니다. `app/playback/`에서 `spotify`라는 글자가 있는 파일은 `models.py` 하나입니다(`streaming_service`의 `CHECK`). 선곡 기록의 서비스 열은 등록표로 쌍으로 바꾸고, 상태 테이블에는 쌍을 `streaming_service`와 `streaming_track_id`로 담습니다. 이유는 서비스를 더할 때 고칠 곳이 표 한 줄과 선언으로 끝나야 하기 때문입니다(ADR-075).
- 기능 폴더의 `models`, `repository`, `service`는 서로 import하지 않습니다. `app/playback/`의 `service`는 `app/core/`만 import합니다. 다른 폴더의 저장소를 쓰는 곳은 경로 파일뿐이며, 그 폴더의 의존성 함수로 구현체를 넣습니다. `app/playback/`은 `app/spotify/`와 `app/adapters/`를 import하지 않습니다. 이유는 [ARCHITECTURE.md 8절](../../ARCHITECTURE.md#8-코드-구조)의 의존 방향과 ADR-078입니다.
- 테이블의 이름, 컬럼, 타입, 제약은 ARCHITECTURE.md 6절의 그림과 ADR-077을 그대로 따릅니다. 인덱스는 기본 키와 유니크 제약이 만드는 것 말고는 더하지 않습니다.
- 마이그레이션은 되돌릴 수 있어야 하며, 되돌리면 이 Epic의 세 테이블만 없어집니다. 새 모델은 `migrations/env.py`와 `tests/conftest.py`의 모델 목록에 더합니다. 이유는 배포가 마이그레이션을 운영 데이터베이스에 바로 올리기 때문입니다.
- 자동 테스트(`unit`, `integration`)가 R2, Spotify, 그 밖의 네트워크에 요청하지 않습니다([ADR-064](../../ADR.md#adr-064-로컬에서도-r2의-음원-버킷을-읽는다)).
- 로그에 남기는 것은 사용자 ID, 선곡 ID, 반응의 종류, 수입니다. 곡의 제목, 지정 곡의 곡 ID, 서명된 주소, 쿠키의 값은 로그와 예외의 문구에 남기지 않습니다. 이유는 Epic 6과 같습니다.
- 책과 음악의 적재, 독자용 조회, 관리자용 조회, 읽은 위치, Spotify 연결, 위치 알림의 `keep` 판단과 후보의 순서를 바꾸지 않습니다. 앞 Epic의 테스트는 아래 목록을 빼면 고치지 않은 채 통과해야 합니다. 목록에 없는 테스트의 기대값을 고쳐야 한다면 step을 멈추고 사람에게 알립니다. 이유는 앞 Epic의 테스트가 그 Epic의 계약을 지키는 유일한 장치이기 때문입니다.
  - 후보의 `liked`가 `false`라고 단언하거나 `track`과 후보 레코드(`Candidate`)의 필드 목록을 고정한 위치 알림의 테스트(`tests/recommendation/test_router.py`, `test_service_keep.py`, `test_service_play.py`, `test_router_integration.py`). `liked`와 `disliked`의 값과 필드 하나(`disliked`)를 더하는 만큼만 고칩니다.
  - `PositionService`를 만드는 테스트와 도우미(`tests/recommendation/test_service_keep.py`, `test_service_play.py`, `test_router.py`, `test_router_integration.py`, `tests/support/recommendation.py`, `tests/support/test_recommendation.py`). 새 포트의 가짜를 넘기는 만큼과, 생성자의 매개변수와 그 타입을 고정한 단언(`test_service_keep.py`의 `test_constructor_takes_exactly_the_four_ports_and_two_settings`)에 새 포트 하나를 더하는 만큼만 고칩니다.
  - 위치 알림의 SQL 문장 수를 고정한 테스트(TC-6.4.33). `play`의 상한을 여섯에서 일곱으로 바꾸는 만큼만 고칩니다.
  - 포트와 레코드의 모양을 고정한 테스트(`tests/core/test_ports.py`)
  - `RecommendationRepository`의 공개 메서드를 `RecommendationStore`의 것으로 고정한 테스트(`tests/recommendation/test_repository.py`의 `test_repository_has_only_the_three_functions_of_the_port`). 비교하는 대상을 `RecommendationStore`와 `ReactionTargetReader`의 메서드를 합친 것으로 바꾸는 만큼만 고치며, `RecommendationStore`의 세 기능을 고정한 단언은 그대로 둡니다.
  - 앱에 등록된 경로와 상태를 바꾸는 경로의 목록, OpenAPI 문서를 고정한 테스트(`tests/test_main_routes.py`, `tests/test_main_openapi.py`)
  - 한 모듈이 import하는 `app/`의 모듈을 고정한 테스트(예: `tests/recommendation/test_router.py`). 이 Epic이 더한 모듈을 그 목록에 더하는 만큼만 고칩니다.
  - README의 예시 지우기 SQL을 읽는 테스트(`tests/infra/test_readme_bundle_sql.py`). 반응이 있는 상태를 더하는 만큼만 고칩니다.
  - Spotify 설정이 비어도 위치 알림이 그대로인지 보는 테스트(`tests/spotify/test_router.py`의 TC-6.8.16). 위치 알림의 새 의존성(`get_playback_repository`)을 가짜로 덮어쓰는 줄과 그 import만큼만 고칩니다.

## Story

Story의 순서가 실행하는 순서입니다. 이 Epic은 줄이지 않습니다([backlog/README.md](../README.md#1-epic-목록)).

### S7.1 반응 기록과 상태의 테이블


| Task   | 내용                                                                                                                     | 산출물                                                                                                                  |
| ------ | ---------------------------------------------------------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------- |
| T7.1.1 | `playback_events`, `likes`, `dislikes`의 모델을 선언하고, 세 테이블을 만드는 마이그레이션 하나를 만듭니다. `app/playback/.gitkeep`은 지웁니다.                | `app/playback/models.py`, `migrations/versions/`, `migrations/env.py`, `tests/conftest.py`                           |
| T7.1.2 | README의 "예시 책과 예시 음악 지우기"에 반응 기록과 좋아요, 싫어요가 어떻게 되는지를 한두 문장으로 더하고, 그 SQL이 반응이 있는 상태에서 동작하는지 확인하는 테스트를 더합니다. SQL은 고치지 않습니다. | `README.md`, `tests/infra/test_readme_bundle_sql.py`                                                                 |


**대응**: ARCHITECTURE.md 6절(기록 영역의 반응 기록, 좋아요와 싫어요), API.md 4.8절, README, ADR-071, ADR-075, ADR-077, D-58

**못 박을 것**:

- 컬럼은 모두 `NOT NULL`이고, 예외는 `likes`의 `track_id`, `streaming_service`, `streaming_track_id`와 `dislikes`의 `segment_id`, `streaming_service`, `streaming_track_id`뿐입니다. `id`는 데이터베이스가 `gen_random_uuid()`로, `created_at`은 `now()`로 채웁니다. app/에서 임의의 값을 만드는 곳은 `app/core/security.py` 하나이기 때문입니다.
- `playback_events.type`은 여섯 값만 받고(`CHECK`), `position_ms`는 `int`이며 0 이상입니다(`CHECK`). `recommendation_id`의 외래 키는 `ON DELETE CASCADE`입니다.
- `likes`와 `dislikes`의 대상은 정확히 하나입니다. 우리 곡(구간)의 열만 있거나, `streaming_service`와 `streaming_track_id`의 두 열만 있어야 하며, 이를 `CHECK` 하나로 지킵니다. `streaming_service`는 등록표에 있는 서비스의 이름만 받습니다(지금은 `spotify`).
- 유니크 제약은 `likes`에 `(user_id, track_id)`와 `(user_id, streaming_service, streaming_track_id)`, `dislikes`에 `(user_id, segment_id)`와 `(user_id, streaming_service, streaming_track_id)`입니다. `NULLS NOT DISTINCT`를 쓰지 않습니다. 대상의 종류가 다른 줄끼리 부딪치지 않아야 하기 때문입니다.
- 두 상태 테이블의 외래 키(`user_id`, `track_id`, `segment_id`)는 모두 `ON DELETE CASCADE`입니다.
- 외래 키는 테이블의 이름으로 가리키고 다른 기능 폴더의 모델을 import하지 않습니다.
- README의 지우기 SQL은 고치지 않습니다. 선곡 기록을 지우면 그 반응이, 곡과 구간을 지우면 그 좋아요와 싫어요가 함께 지워지므로 지금의 SQL이 그대로 동작해야 합니다. 지정 곡(Spotify 곡)의 좋아요와 싫어요는 책이나 곡을 가리키지 않으므로 남습니다. 테스트는 README에 적힌 SQL을 읽어서 실행하며, SQL을 테스트 코드에 옮겨 적지 않습니다.

### S7.2 반응의 대상과 상태의 저장소


| Task   | 내용                                                                                                                                                                                                                                                                                                                       | 산출물                                                 |
| ------ | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ | --------------------------------------------------- |
| T7.2.1 | 반응의 종류 `ReactionType`, 반응의 대상 `ReactionTarget`(우리 곡의 ID와 구간의 ID, 또는 쌍의 목록), 상태 `ReactionStates`(좋아요한 곡과 쌍, 싫어요한 구간과 쌍)와 세 포트를 선언합니다. `ReactionTargetReader`는 선곡 ID와 사용자로 대상을 돌려주거나 없다고 알리는 기능 하나, `ReactionStore`는 반응 한 건을 더하는 기능과 대상의 좋아요를 넣는 기능, 지우는 기능, 싫어요를 넣는 기능, 지우는 기능의 다섯, `ReactionStateReader`는 사용자와 곡 ID들, 구간 ID들, 쌍들을 받아 그 가운데 상태가 있는 것을 돌려주는 기능 하나를 가집니다. | `app/core/ports.py`, `tests/core/test_ports.py`     |
| T7.2.2 | `RecommendationRepository`에 `ReactionTargetReader`의 기능을 구현합니다.                                                                                                                                                                                                                                                         | `app/recommendation/repository.py`                  |
| T7.2.3 | `PlaybackRepository`와 그 의존성 함수 `get_playback_repository`를 만들어 `ReactionStore`와 `ReactionStateReader`를 구현합니다.                                                                                                                                                                                                       | `app/playback/repository.py`                        |


**대응**: ARCHITECTURE.md 6절과 8절, API.md 4.8절의 표("대상"), ADR-033, ADR-075, ADR-077, ADR-078

**못 박을 것**:

- 대상은 뽑힌 이유로 정해집니다. `embedding`인 기록의 대상은 곡 ID와 구간 ID이고 쌍이 없습니다. `designated`인 기록의 대상은 선곡 기록의 서비스 열을 등록표로 읽은 쌍이고, 곡 ID와 구간 ID가 없습니다.
- 선곡 기록의 서비스 열의 값이 등록표의 형식에 맞지 않으면, 그 열은 쌍이 없는 것으로 읽습니다. 그때 대상은 곡도 구간도 쌍도 없으며, 예외를 올리지 않습니다. 상태를 넣고 지우는 기능은 이런 대상을 받으면 문장을 보내지 않고 아무것도 바꾸지 않습니다. 이유는 반응의 행을 평가 자료로 남기기 위해서입니다(ADR-078).
- 대상은 선곡 ID와 사용자를 함께 조건으로 찾습니다. 없는 선곡 ID와 다른 사용자의 선곡 ID는 구별되지 않고 둘 다 "없음"입니다. 호출 하나에 SQL 한 문장이며 행을 잠그지 않습니다. 그래서 대상을 찾은 뒤 반응을 넣기 전에 선곡 기록이 지워지면 `404`가 아니라 `500`이며, 이것은 알려진 한계입니다(ADR-078).
- 좋아요의 대상은 곡(`track_id`)이나 쌍이고, 싫어요의 대상은 구간(`segment_id`)이나 쌍입니다. 같은 곡의 다른 구간에 누른 좋아요는 같은 행이고, 같은 곡의 다른 구간에 누른 싫어요는 다른 행입니다.
- 상태를 넣고 지우는 기능은 그 사용자의 그 대상의 행만 다룹니다. 다른 사용자의 행과 다른 대상의 행을 건드리지 않습니다. 쌍이 여럿인 대상은 쌍마다 한 행이며, 그래도 호출 하나에 SQL 한 문장입니다.
- 반응을 더하는 기능은 `INSERT` 한 문장이고, 선곡 기록이 있는지 먼저 읽지 않습니다. 대상을 찾은 뒤에 부르기 때문입니다.
- 상태를 읽는 기능은 받은 곡, 구간, 쌍 가운데 그 사용자가 좋아요하고 싫어요한 상태인 것만 돌려줍니다. 네 가지를 SQL 한 문장으로 읽으며, 문장의 수는 받은 값의 수와 상관없습니다.
- 저장소는 커밋하지 않습니다. `PlaybackRepository`는 `recommendations`를 읽지 않고, `RecommendationRepository`는 세 테이블을 읽거나 쓰지 않습니다(ADR-078).
- 앞 Epic이 만든 `RecommendationStore`의 세 기능과 그 동작은 바꾸지 않습니다.

### S7.3 반응 기록의 경로


| Task   | 내용                                                                                                                                                       | 산출물                                                                                                                              |
| ------ | -------------------------------------------------------------------------------------------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------- |
| T7.3.1 | 반응 기록의 `service`를 만듭니다. 선곡 기록에서 대상을 찾고, 없으면 `NOT_FOUND`를 올리며, 있으면 반응을 더하고 반응의 종류에 따라 상태를 바꿉니다.                                                          | `app/playback/service.py`                                                                                                        |
| T7.3.2 | `POST /api/recommendations/{id}/events` 경로와 요청 형식을 만들어 앱에 등록합니다. `app/recommendation/repository.py`와 `app/playback/repository.py`의 의존성 함수로 저장소의 구현체를 넣습니다. | `app/playback/router.py`, `app/playback/schemas.py`, `app/main.py`, `tests/test_main_routes.py`, `tests/test_main_openapi.py` |


**대응**: API.md 2.2절, 2.3절, 2.4절, 4.8절, ARCHITECTURE.md 3절의 8번과 8절, ADR-052, ADR-076, ADR-077, ADR-078, D-46, D-74, D-75

**못 박을 것**:

- 판단의 순서는 API.md 4.8절의 그림과 같습니다. 출처 확인과 관문, 형식(`400`, 경로의 `id`와 본문), 선곡 기록(`404`), 기록과 상태의 순서입니다. 형식이 틀린 요청은 선곡 기록이 없어도 `400`입니다.
- 경로의 `id`는 UUID로 받고, UUID가 아니면 `400`이며 `detail`의 `field`는 `id`입니다. 본문도 함께 틀리면 `detail`에는 본문의 항목만 담기고 `id`의 항목은 담기지 않습니다(API.md 4.8절). 그런 선곡 기록이 없는 것으로 보고 `404`를 내지 않습니다.
- `type`은 여섯 값 가운데 하나인 문자열만 받습니다. 대소문자가 다른 값(`"LIKED"`), 계약에 없는 값(`"paused"`), 빈 문자열, `null`, 문자열이 아닌 값은 `400`입니다. `position_ms`는 반드시 있어야 합니다. 본문의 모르는 필드는 다른 경로처럼 무시합니다.
- 반응의 종류에 따라 바꾸는 상태는 API.md 4.8절의 표와 같습니다. `started`와 `completed`는 상태를 바꾸지 않고, `liked`와 `unliked`는 `likes`만, `disliked`와 `undisliked`는 `dislikes`만 바꿉니다. 좋아요가 싫어요를, 싫어요가 좋아요를 지우지 않습니다.
- 반응의 순서, 반응이 가리키는 후보 목록이 지난 것인지, 같은 반응이 두 번 왔는지 검사하지 않습니다. 모두 기록하고 `204`입니다.
- 상태를 바꾸다 실패하면 `500 INTERNAL_ERROR`이고 반응의 행도 남지 않습니다. `service`는 저장소의 예외를 잡지 않습니다.
- 성공한 응답은 `204`이고 본문이 없습니다. 이 경로의 문서에는 `400`, `401`, `403`(`NOT_ALLOWED`, `ORIGIN_MISMATCH`), `404`, `500`이 있고, 요청 본문의 스키마에 `type`의 여섯 값과 `position_ms`의 범위가 실립니다. 관문은 역할을 보지 않으므로 `admin`도 자기 선곡 기록에 반응을 보낼 수 있습니다.
- `service`는 `ReactionTargetReader`와 `ReactionStore`에만 기대고, 서비스의 이름을 모릅니다. 쌍을 값으로만 넘깁니다.
- 반응 하나를 기록하면 사용자 ID, 선곡 ID, 반응의 종류를 로그에 남깁니다.
- `service`의 규칙(종류마다 부르는 기능과 대상)은 순수한 분기이므로, 테스트를 먼저 쓰고 실패를 확인한 커밋을 남긴 뒤에 구현합니다.

### S7.4 후보의 좋아요와 싫어요 표시


| Task   | 내용                                                                                                                                           | 산출물                                                                                         |
| ------ | -------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------- |
| T7.4.1 | 위치 알림의 `service`가 `ReactionStateReader`를 받아, 새 후보 목록을 만들 때 후보들의 곡, 구간, 쌍의 상태를 한 번 읽고 후보의 `liked`와 `disliked`를 채우게 합니다. 후보의 레코드에 `disliked`를 더합니다. | `app/recommendation/service.py`                                                             |
| T7.4.2 | 응답 형식의 `track`에 `disliked`를 더하고, 경로가 `app/playback/repository.py`의 의존성 함수로 `ReactionStateReader`의 구현체를 넣게 합니다.                                | `app/recommendation/schemas.py`, `app/recommendation/router.py`, `tests/test_main_openapi.py` |


**대응**: API.md 4.7절(`track`의 표, 재생 규칙 8번, 설명, 동작 순서), ARCHITECTURE.md 3절, 4절, 8절, ADR-069, ADR-072, ADR-077, ADR-078, D-74, D-75

**못 박을 것**:

- 표시의 규칙은 API.md 4.7절의 `track` 표와 같습니다. `embedding`인 후보의 `liked`는 그 곡의 좋아요, `disliked`는 그 구간의 싫어요입니다. `designated`인 후보는 둘 다 그 후보의 쌍의 상태이며, 쌍 가운데 하나라도 상태가 있으면 `true`입니다. 우리 곡의 상태와 지정 곡의 상태는 섞이지 않습니다.
- 두 표시는 그 사용자의 상태이며 장면과 관계없습니다. 다른 장면과 다른 책에서 누른 반응도 같은 대상이면 표시됩니다. 다른 사용자의 상태는 표시되지 않습니다.
- 상태는 새 후보 목록 하나에 한 번 읽습니다. 후보마다 읽지 않으며, 후보가 하나도 없거나 `keep`이면 읽지 않습니다. 읽는 때는 벡터 검색 뒤, 선곡 기록의 저장 전입니다. 읽다가 실패하면 예외가 그대로 올라가고 선곡 기록은 한 줄도 남지 않습니다.
- 후보의 목록과 순서는 상태와 관계없이 지금과 같습니다. 싫어요한 구간과 Spotify 곡도 빠지지 않고 같은 자리에 나옵니다. `VectorSearch`가 받는 인자와 지정 곡 후보를 고르는 규칙은 바뀌지 않습니다(D-75).
- 응답의 `track`은 뽑힌 이유와 관계없이 `disliked`를 더한 같은 필드를 가지며, 두 표시는 언제나 `true`나 `false`이고 `null`이 아닙니다.
- `service`는 서비스의 이름을 모릅니다. 후보의 쌍을 그대로 넘기고, 돌려받은 쌍과 값으로만 견줍니다(ADR-075).
- 위치 알림의 로그는 지금과 같습니다. 좋아요와 싫어요의 수를 더하지 않습니다.
