# Step 5: sample-bundle-track-ids

## 읽어야 할 파일

먼저 아래 파일들을 읽고 이 step의 근거와 설계 의도를 파악하라:

- `docs/backlog/epic-6/E6-position.md` — "입력"의 마지막 항목(사람이 준비한 Spotify 트랙 ID), "못 박을 것 (Epic 전역)"("Spotify 트랙 ID를 지어내지 않습니다", 마지막 항목), S6.1의 T6.1.6과 "못 박을 것"의 마지막 항목
- `docs/backlog/epic-6/testcase.md` — 문서의 머리(`ID1`, `ID2`), TC-6.1.10
- `docs/DECISIONS.md` — **D-58**(예시 책 묶음), **D-68**(Spotify 트랙 ID는 사람이 고른다)
- `docs/AI_CONTRACT.md` 4.3절 — `mentioned_tracks` 항목의 필드와 순서, `spotify_track_id`를 적지 않는 곡의 모양(예시의 둘째 줄)
- `docs/ADR.md` — **ADR-068**
- `scripts/make_sample_bundles.py` — 모듈 독스트링 전체("만드는 묶음", "같은 입력에는 같은 바이트", "지키는 것"), `Track`, `MENTIONED_TRACKS`, `_scene_line`
- `tests/infra/test_make_sample_bundles.py` — 파일 머리의 독스트링(기대값을 스크립트의 상수에서 가져오지 않는 이유), `sample_books`, 고정물 `made`, `unzip`, TC-3.6.1부터 TC-3.6.5까지의 테스트
- `scripts/make_sample_music_bundle.py` — 이 스크립트의 함수를 가져다 쓰는 곳(무엇을 바꾸면 예시 음악 묶음이 함께 바뀌는지)
- `app/admin/validation.py` — step 2가 고친 검증(이 필드를 쌍으로 담고 무시한 필드로 알리지 않는다)
- `app/core/ports.py`의 `MentionedTrack`, `StreamingTrackRef`, `tests/support/streaming.py`의 `ID1`, `ID2` — step 1이 만들었다

이전 step에서 만들어진 코드를 꼼꼼히 읽고, 설계 의도를 이해한 뒤 작업하라.

## 작업

예시 책 묶음을 만드는 스크립트가, 자리 채움으로 붙이는 언급된 곡 가운데 두 곡에 **사람이 준 Spotify 트랙 ID**를 넣게 한다. 이 묶음으로 위치 알림의 지정 곡 후보와 실제 Spotify 재생을 확인한다.

### 사람이 준 값

아래 두 값은 사람이 Spotify에서 곡을 직접 확인하고 고른 ID다(D-68). **글자 하나 바꾸지 않고 그대로 쓴다.**

| 언급된 곡의 `title` | `artist` | `spotify_track_id` |
| --- | --- | --- |
| `Gymnopédies: No. 1` | `Erik Satie` | `0hZBK2IS2uKdWVwEWXX1vB` |
| `Clair de lune` | `Claude Debussy` | `6Er8Fz6fuZNi5cvwQjv1ya` |
| `Arirang` | 없음 | 넣지 않는다 |

**이 표의 값이 비어 있거나, 영문 대소문자와 숫자 22자가 아니거나, 스크립트의 곡 제목과 맞지 않으면 값을 지어내거나 고치지 말고 `blocked`로 멈춘다.** Spotify를 검색하거나 다른 문서에서 값을 찾아 채우지도 않는다. 이유: ID는 사람이 고른 것만 쓰며, 지어낸 ID는 다른 곡을 가리킬 수 있다(D-68).

### `scripts/make_sample_bundles.py`에서 고칠 것

- 언급된 곡의 자리 채움(`Track`, `MENTIONED_TRACKS`)에 곡 ID를 담을 자리를 더하고, 위 표의 두 곡에 값을 넣는다. `Arirang`은 값이 없다.
- 장면의 줄을 만드는 곳(`_scene_line`)이 값이 있는 곡의 항목에 `spotify_track_id`를 적는다. 키의 순서는 AI_CONTRACT.md 4.3절의 표와 같이 `title`, `artist`, `spotify_track_id`다. **값이 없는 곡의 항목에는 이 키를 적지 않는다**(AI_CONTRACT.md 4.3절 예시의 `{"title": "Michelle", "artist": null}`과 같은 모양). 그래서 `Arirang`의 항목은 지금과 글자 하나 다르지 않다.
- 모듈 독스트링의 "만드는 묶음"에, 직접 언급된 곡 가운데 두 곡에는 사람이 고른 Spotify 트랙 ID가 있고(D-68) 한 곡에는 없다는 것을 적는다.

못 박을 것:

- **바뀌는 것은 두 곡의 항목에 키 하나가 더해지는 것뿐이다.** 장면을 나누는 방법, 장면의 종류가 돌아가는 순서, 캡션, 평가 라벨, 벡터, `manifest.json`, 문장, 곡의 제목과 아티스트와 순서는 바꾸지 않는다. 규격 버전 번호도 `1` 그대로다.
- **언제나 바이트까지 같은 zip이 나온다.** 같은 입력으로 다시 만들면 같은 바이트다. 실행마다 달라지는 것(시각, `hash()`, `random`)을 쓰지 않는다는 모듈 독스트링의 규칙은 그대로다. (이 step의 앞과 뒤의 바이트가 서로 다른 것은 뜻한 변화다.)
- **만든 묶음은 검증을 깨끗하게 통과한다.** 오류, 무시한 필드, 정규화한 벡터가 모두 없다. step 2의 검증이 이 필드를 받으므로 무시한 필드로 나오지 않는다.
- **스크립트는 `app/`을 import하지 않는다.** 등록표(`app/core/streaming.py`)를 가져다 쓰지 않고, 필드 이름과 값을 스크립트에 적는다. 이유: 스크립트는 규격만 보고 만들고, 테스트가 백엔드의 검증에 넣어 본다(모듈 독스트링의 "지키는 것"). 네트워크를 쓰지 않고, 데이터베이스와 서버에 접속하지 않는다는 규칙도 그대로다.
- **예시 음악 묶음은 바뀌지 않는다.** `scripts/make_sample_music_bundle.py`가 가져다 쓰는 함수(`placeholder_vectors`, `manifest_bytes`, `jsonl_bytes`, `parquet_bytes`, `zip_bytes`)와 고정된 시각을 고치지 않는다.

### 만든 zip과 레포

스크립트가 만드는 zip의 기본 위치는 `samples/`이고, `samples/`는 git이 무시한다. 레포에 커밋된 예시 묶음은 없으므로 **다시 만들어 커밋할 파일이 없다.** 새 묶음을 만들어 로컬과 운영의 서버에 다시 올리는 일은 사람이 한다. `samples/`에 파일을 만들거나 서버에 올리지 않는다.

### 테스트 — `tests/infra/test_make_sample_bundles.py`에 더한다

테스트를 먼저 쓴다. 이 파일의 지금 단언 가운데 곡의 제목이나 항목의 키를 고정한 것은 없으므로 **고칠 기존 단언이 없다.** TC-3.6.1부터 TC-3.6.5까지는 고치지 않은 채 통과해야 한다. 파일 머리의 독스트링에 TC-6.1.10을 한 줄 더한다.

**TC-6.1.10** (`unit`): 이 파일의 입력(`sample_books()`)으로 묶음을 만들어 본다.

- **기대값은 스크립트의 상수를 가져오지 않고 테스트에 글자 그대로 적는다**(이 파일의 관례): `Gymnopédies: No. 1`은 `0hZBK2IS2uKdWVwEWXX1vB`, `Clair de lune`은 `6Er8Fz6fuZNi5cvwQjv1ya`다.
- 전제: 만든 묶음마다 `Gymnopédies: No. 1`, `Clair de lune`, `Arirang`의 항목이 하나 이상씩 있다(없으면 아래의 단언이 아무것도 보지 않는다).
- 모든 장면의 모든 언급된 곡에 대해: 제목이 `Gymnopédies: No. 1`인 항목의 `spotify_track_id`는 언제나 첫 값이고, `Clair de lune`인 항목은 언제나 둘째 값이다. `Arirang`인 항목에는 이 키가 없거나 값이 `None`이다. 세 제목 말고 다른 곡은 없다.
- 두 값은 서로 다르고, testcase.md의 `ID1`, `ID2`(`tests/support/streaming.py`)와 다르며, 영문 대소문자와 숫자 22자다(`fullmatch`).
- 만든 zip을 `ZipBundleReader`로 읽어 `test-random`(512)을 등록된 모델로 넘겨 검증하면 오류가 없고 무시한 필드가 없다. 검증을 마친 책에서 두 곡의 `refs`가 각각 `(StreamingTrackRef("spotify", <그 값>),)`이고 `Arirang`의 `refs`는 빈 튜플이다.
- 두 번 만든 zip이 바이트까지 같다는 것은 이 파일의 TC-3.6.2 테스트(서로 다른 프로세스, 다른 해시 시드, 다른 가짜 시각)가 본다. 그 테스트가 고치지 않은 채 통과해야 한다.
- 관리자가 올리면 `ignored_fields`가 빈 목록으로 적재된다는 것은 이 파일의 TC-3.6.5 테스트가 본다. 그 테스트도 고치지 않은 채 통과해야 한다.

## Acceptance Criteria

```bash
uv run pytest tests/infra/test_make_sample_bundles.py tests/infra/test_make_sample_music_bundle.py -v
scripts/check.sh
```

**반증 조건** — 아래의 틀린 구현으로도 초록이면 그 테스트가 틀린 것이다.

- 스크립트가 ID를 넣지 않아도(지금의 스크립트) 초록이면 TC-6.1.10이 틀렸다.
- testcase.md의 예시 값(`ID1`, `ID2`)이나 그 밖의 형식만 맞는 값을 넣어도 초록이면 TC-6.1.10이 틀렸다(받은 두 값과 글자 그대로 견준다).
- 두 곡의 값을 서로 바꿔 넣어도, 두 곡에 같은 값을 넣어도 초록이면 TC-6.1.10이 틀렸다(제목마다 견준다).
- `Arirang`에 ID를 넣어도 초록이면 TC-6.1.10이 틀렸다.
- 테스트가 기대값을 `scripts.make_sample_bundles`의 상수에서 가져오면, 스크립트의 값이 틀려도 초록이다. 기대값은 테스트에 적는다.
- 만든 묶음에 두 곡이 한 번도 나오지 않는 입력으로 확인해 초록이면 틀렸다(전제를 단언한다).
- 검증이 이 필드를 무시한 필드로 알리는데도 초록이면 틀렸다(`ignored_fields`가 비어 있어야 하고, 검증을 마친 곡의 `refs`를 본다).
- ID를 넣으면서 실행마다 달라지는 값이 섞여 두 번 만든 zip이 달라도 초록이면 TC-3.6.2의 테스트가 틀렸다. 그 테스트를 고치지 말고 원인을 스크립트에서 찾는다.

## 검증 절차

1. 위 AC 커맨드를 실행한다.
2. 아키텍처 체크리스트를 확인한다:
   - `docs/ARCHITECTURE.md` 8절의 코드 구조와 의존 방향을 따르는가?
   - `docs/ADR.md`의 기술 스택을 벗어나지 않았는가?
   - `docs/DEVELOPMENT.md`의 "반드시 지킬 규칙"을 위반하지 않았는가?
3. 결과에 따라 `phases/6-position/index.json`의 해당 step을 업데이트한다:
   - 성공 → `"status": "completed"`, `"summary": "산출물 한 줄 요약"` (스크립트가 어느 곡의 항목에 `spotify_track_id`를 적고 어느 곡에는 키를 적지 않는지, 더한 테스트의 이름, 고친 기존 테스트가 없다는 것, 레포에 커밋된 zip이 없어 새 묶음을 만들고 올리는 일이 사람에게 남아 있다는 것을 적는다)
   - 수정 3회 시도 후에도 실패 → `"status": "error"`, `"error_message": "구체적 에러 내용"`
   - 사용자 개입 필요 (API 키, 외부 인증, 수동 설정 등) → `"status": "blocked"`, `"blocked_reason": "구체적 사유"` 후 즉시 중단 (위 표의 값이 없거나 형식에 맞지 않으면 여기에 해당한다)

## 금지사항

- Spotify 트랙 ID를 지어내거나, Spotify를 검색해 찾거나, 위 표의 값을 고치지 마라. 이유: ID는 사람이 곡을 확인하고 고른 값만 쓴다. 지어낸 ID는 다른 곡을 가리킬 수 있다(D-68).
- `Arirang`에 ID를 넣지 마라. 다른 언급된 곡을 더하거나 곡의 제목, 아티스트, 순서를 바꾸지 마라. 이유: 사람이 준 값은 두 곡의 것뿐이고, ID가 없는 언급된 곡도 예시 묶음에 하나 있어야 "ID가 없는 곡은 지정 곡 후보가 되지 않는다"를 이 묶음으로 볼 수 있다.
- 스크립트에서 `app/`의 코드(등록표, 검증)를 import하지 마라. 이유: 스크립트가 검증 로직을 가져다 쓰면 검증이 틀렸을 때 스크립트도 같이 틀린다.
- 스크립트에서 네트워크, 데이터베이스, 서버에 접속하지 마라. 묶음을 서버에 올리지 마라. 이유: 올리는 일은 사람이 관리자 쿠키로 한다.
- 만든 zip을 레포에 넣지 마라. `samples/`에 파일을 만들지 마라. `.gitignore`를 고치지 마라. 이유: 예시 묶음은 사람이 `samples/`에 만들며 git에 올리지 않는다.
- `scripts/make_sample_music_bundle.py`와, 그 스크립트가 가져다 쓰는 함수를 고치지 마라. 이유: 예시 음악 묶음의 바이트는 바뀌지 않아야 한다.
- README와 `docs/`의 문서를 고치지 마라. 이유: 예시 묶음을 만들고 올리는 방법은 바뀌지 않았고, 로컬에서 위치 알림과 Spotify 연결을 쓰는 방법은 뒤의 Story가 README에 적는다.
- `app/`의 코드를 고치지 마라. 이유: 검증, 저장, 조회는 앞의 step이 끝냈다. 만든 묶음이 검증을 통과하지 못하면 원인을 스크립트에서 찾고, 검증 쪽의 문제로 보이면 `blocked`로 멈춘다.
- 이 파일의 TC-3.6.1부터 TC-3.6.5까지의 기대값을 고치지 마라. 이유: 예시 묶음이 검증을 깨끗하게 통과하고 언제나 같은 바이트로 나온다는 Epic 3의 약속은 그대로다. 고쳐야 통과한다면 `blocked`로 멈춘다.
- 테스트에서 Spotify나 다른 네트워크에 요청하지 마라. 이유: 검사는 자격 증명이 없는 CI에서 돈다. 이 파일의 TC-3.6.1 테스트가 소켓을 열면 실패한다.
- 테스트를 구현에 맞춰 느슨하게 고치지 마라(예: 받은 값과 글자 그대로 견주던 것을 "형식에 맞다"로). 이유: testcase.md의 합격 기준이 기준이다. 합격 기준과 규격이 서로 어긋나 보이면 `blocked`로 적고 멈춘다.
- 기존 테스트를 깨뜨리지 마라
- `MANUAL.md`의 항목을 체크하지 마라. 이유: 그 항목은 사람이 직접 본 것만 체크한다.
