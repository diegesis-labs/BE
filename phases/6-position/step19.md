# Step 19: readme-position

## 읽어야 할 파일

먼저 아래 파일들을 읽고 이 step의 근거와 설계 의도를 파악하라:

- `docs/backlog/epic-6/E6-position.md` — "못 박을 것 (Epic 전역)"(실제 값을 적지 않는 것, 고칠 수 있는 앞 Epic의 테스트 목록), S6.5 전체(T6.5.1, T6.5.2, "못 박을 것")
- `docs/backlog/epic-6/testcase.md` — 문서의 머리("정상 상태", `ID1`), TC-6.5.1, TC-6.5.2
- `docs/ADR.md` — **ADR-047**(책을 지우면 딸린 행이 함께 지워진다), **ADR-060**(곡도 같다), **ADR-071**("결정"의 외래 키와 "지우는 SQL"), **ADR-072**(등록되지 않은 모델)
- `docs/DECISIONS.md` — **D-58**, **D-65**(예시 책과 예시 곡, `test-random`), **D-62**(곡을 SQL로 빼거나 지운다)
- `docs/API.md` 4.7절 — README가 링크할 위치 알림의 절(제목과 앵커)
- `README.md` — **전체를 읽는다.** 특히 "로컬에서 음원 기능 쓰기", "허용 목록에 사람 넣고 빼기", "곡을 검색에서 빼고 되돌리기", "곡 지우기", "예시 묶음 만들고 올리기", "예시 책과 예시 음악 지우기"
- `tests/infra/test_readme_bundle_sql.py` — **전체를 읽는다.** `check_delete_section`, `save_books`, `book_rows`, `test_delete_check_fails_on_wrong_readme`의 변형 여덟, `test_readme_sample_sql_deletes_from_books_tracks_then_embedding_models_only`, `test_renamed_section_is_not_silently_skipped`
- `tests/infra/test_readme_track_sql.py` — **전체를 읽는다.** `save_tracks`, `track_rows`, `example_track_id`, `check_delete_section`, `test_readme_delete_track_sql_deletes_from_tracks_only`, `test_delete_track_section_tells_how_to_delete_the_audio_file`, `test_local_audio_section_names_the_r2_values_and_passes_them_to_compose`
- `tests/support/readme.py`, `tests/support/test_readme.py` — README의 절을 제목으로 찾아 `sql` 블록을 읽고 실행하는 도구(`read_readme`, `section_lines`, `section_sql`, `code_blocks`, `run_blocks`, `fetch`, `mutate`)
- `app/recommendation/models.py`, `app/recommendation/repository.py` — step 14가 만든 `recommendations`의 열과 외래 키, `RecommendationRepository.save_candidates`
- `app/core/ports.py` — `DesignatedCandidate`, `EmbeddingCandidate`, `StreamingTrackRef`
- `tests/support/recommendation.py` — `BOOK_A`, `M4`, `READER_ID`, `save_normal_books`와 `StoredBooks`, `save_normal_tracks`와 `StoredTracks`, `add_normal_users`
- `tests/support/streaming.py` — `ID1`
- `phases/6-position/MANUAL.md` — "점검을 준비하는 순서". 사람이 README의 어느 절을 보라고 안내받는지 본다. **읽기만 하고 고치지 않는다.**

이전 step에서 만들어진 코드를 꼼꼼히 읽고, 설계 의도를 이해한 뒤 작업하라.

## 작업

README의 운영 SQL을 선곡 기록이 있는 데이터베이스에서도 돌게 고치고, 로컬에서 위치 알림을 쓰는 방법을 쓴다. 그리고 그 SQL이 마이그레이션한 스키마에서 동작하는지 확인하는 테스트를 고치고 더한다. Epic 문서의 T6.5.1과 T6.5.2다. `app/`의 코드와 `docs/`의 문서는 고치지 않는다.

이 step은 RED 커밋을 남기지 않는다. 다만 **테스트를 먼저 쓰고**, README를 고치기 전에 새 테스트가 기대한 이유로 실패하는 것을 본다. 선곡 기록이 있는 상태에서 지금의 SQL은 책을 지우는 문장에서 외래 키 위반으로 실패하고, 새 절을 읽는 테스트는 그 제목의 절이 없다는 `ValueError`로 실패한다.

이 step의 테스트에는 통합 테스트가 있다. testcontainers가 Docker로 PostgreSQL을 띄우므로 **Docker가 꺼져 있어서 실패하면 `blocked`로 적고 멈춘다.**

### `README.md`

기존 절의 문체와 형식을 따른다(존댓말, 번호를 매긴 순서, 다른 문서로 가는 링크의 모양). **이미 있는 절의 이름은 하나도 바꾸지 않는다.** 앞 Epic의 테스트와 `MANUAL.md`가 절을 이름으로 찾는다.

1. **"예시 책과 예시 음악 지우기"의 SQL이 선곡 기록을 먼저 지우게 고친다.**
   - `sql` 블록은 지금처럼 하나이고, `BEGIN;`으로 시작해 `COMMIT;`으로 끝난다.
   - `BEGIN;` 바로 뒤에 `recommendations`를 지우는 문장을 **셋** 둔다. 조건마다 문장 하나다.
     - 예시 책 세 권의 장면을 가리키는 기록. 그 책의 **모든 버전의** 장면이다(`scenes`에서 `book_versions`를 거쳐 책 ID로 가린다). 최신 버전의 장면만 가리지 않는다.
     - 예시 곡(`sample_moonlight_sonata`)을 가리키는 기록(`track_id`).
     - `test-random` 모델을 가리키는 기록(`embedding_model_id`. 모델의 ID는 이름으로 찾는다).
   - **세 조건은 따로 걸린다.** 한 문장에 `AND`로 묶지 않는다. 예시 책의 장면을 다른 모델로 고른 기록도, 다른 책의 장면에서 예시 곡을 고른 기록도, 다른 책과 다른 곡을 `test-random`으로 고른 기록도 지워야 뒤의 문장이 실패하지 않는다. 예시가 아닌 책의 장면에서 예시가 아닌 곡을 다른 모델로 고른 기록은 남는다.
   - 그 뒤의 세 문장(`DELETE FROM books …`, `DELETE FROM tracks …`, `DELETE FROM embedding_models …`)은 **지금의 글자 그대로, 한 줄에 한 문장으로, 이 순서로 붙여 둔다.** 앞 Epic의 변형 테스트(`test_delete_check_fails_on_wrong_readme`)가 이 세 줄의 모양에 기댄다.
   - 열의 이름은 `app/recommendation/models.py`의 것을 쓴다. `users`와 `reading_progress`는 지우지 않는다. 딸린 테이블(`scenes`, `track_segments` 등)을 하나씩 지우는 문장을 더하지 않는다.
   - 블록의 주석에 선곡 기록을 먼저 지우는 이유를 한두 줄로 적는다(선곡 기록이 가리키는 장면, 곡, 모델은 지워지지 않는다. ADR-071). **주석에 `DELETE FROM`이라는 글자를 적지 않는다.** 지우는 테이블의 순서를 보는 테스트가 블록의 글자에서 `DELETE FROM` 뒤의 낱말을 모으기 때문이다.
   - 블록 아래의 설명을 지금의 사실에 맞춘다. 한 문장이 실패하면 아무것도 지워지지 않는다는 것은 그대로 둔다.
2. **"곡 지우기" 절에 안내를 더한다.**
   - 선곡 기록(`recommendations`)이 가리키는 곡은 지워지지 않는다는 것(지우는 문장이 외래 키 위반으로 실패한다), 그런 곡은 지우지 않고 [곡을 검색에서 빼고 되돌리기](#곡을-검색에서-빼고-되돌리기)로 다룬다는 것을 적는다. 이유는 옮겨 적지 않고 ADR-071로 링크한다.
   - **이 절의 `sql` 블록은 고치지 않는다.** 지우는 것은 지금처럼 `tracks`의 행뿐이다. 이 절에 선곡 기록을 지우는 문장을 더하지 않는다. `sql` 블록을 더하지도 않는다(`example_track_id`가 이 절의 SQL에 작은따옴표로 적힌 값이 하나이기를 기대한다).
3. **"로컬에서 위치 알림 쓰기"** (새 절, 이름은 이 글자 그대로, 제목의 단계는 `###`).
   - 자리는 "로컬에서 서버 띄우기" 아래의 **"로컬에서 음원 기능 쓰기" 바로 뒤**이고 "허용 목록에 사람 넣고 빼기"보다 앞이다. 뒤의 step이 Spotify 연결의 절을 이 절 뒤에 둔다.
   - 이 절이 무엇을 위한 것인지 한 문장과 [API.md 4.7절](docs/API.md#47-위치-알림)로 가는 링크. 요청과 응답의 모양, 판단의 순서는 옮겨 적지 않는다.
   - 번호를 매긴 순서로 아래를 담는다.
     1. `.env.local`에 R2의 값을 넣는다. 방법은 옮겨 적지 않고 [로컬에서 음원 기능 쓰기](#로컬에서-음원-기능-쓰기)로 링크한다.
     2. `.env.local`에 `DEFAULT_EMBEDDING_MODEL=test-random`을 넣는다. 예시 묶음만 적재한 환경에서 이 값을 쓰는 이유와, 이 값이 등록되지 않은 모델이거나 적재된 책과 음악에 그 모델의 벡터가 없을 때의 동작은 옮겨 적지 않고 [CONFIGURATION.md 3.4절](docs/CONFIGURATION.md#34-선곡)로 링크한다.
     3. `--env-file .env.local`을 붙여 다시 띄운다. 명령은 `bash` 코드 블록에 "로컬에서 음원 기능 쓰기"의 것과 같은 모양으로 적는다.
     4. 예시 책 묶음과 예시 음악 묶음을 만들어 올린다. 방법은 [예시 묶음 만들고 올리기](#예시-묶음-만들고-올리기)로 링크한다. 책과 음악을 **둘 다** 올려야 벡터 검색으로 찾는 후보가 나온다는 것을 한 줄 적는다.
   - 실사용 테스트 전에 예시를 지우는 방법은 [예시 책과 예시 음악 지우기](#예시-책과-예시-음악-지우기)로 링크한다.

못 박을 것:

- **README에 실제 값을 적지 않는다.** Cloudflare 계정 ID, 토큰의 값, 실제 쿠키 값, 운영의 주소, 사람의 이메일, Spotify 트랙 ID를 적지 않는다.
- **README는 사용법을 적는 문서다.** 한 정보는 한 문서에만 적는다. 설정값의 뜻과 기본값은 `docs/CONFIGURATION.md` 3.4절에, 위치 알림의 계약은 API.md 4.7절에, 외래 키를 그렇게 둔 이유는 ADR-071에 있다. README는 그것을 옮겨 적지 않고 링크한다. 이전 설계나 변경 경위("전에는 책만 지웠다")를 적지 않는다.
- **SQL은 README에만 있다.** 테스트 코드에 옮겨 적지 않는다(E6 S6.5 "못 박을 것").
- README의 다른 절에서 새 절로 가는 링크를 더하는 것은 된다. 위에 적지 않은 절의 내용은 고쳐 쓰지 않는다.

### 테스트 — `tests/infra/test_readme_bundle_sql.py`

**있는 확인 함수 `check_delete_section`과 그 변형 테스트는 고치지 않는다.** 선곡 기록이 하나도 없는 상태에서도 README의 SQL이 오류와 경고 없이 돌아야 하며, 그 테스트들이 그것을 본다. 고친 README로 그 테스트들이 그대로 초록인지 확인한다. 아래의 것을 **더한다.**

**선곡 기록을 넣는 도우미.**

```python
async def save_recommendation(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    user_id: UUID,
    scene_id: UUID,
    embedding_model_id: int,
    candidate: CandidateToStore,
) -> UUID: ...
```

- 실제 저장소(`RecommendationRepository.save_candidates`)로 후보 하나의 기록을 넣고 커밋한 뒤, 저장소가 돌려준 선곡 ID를 돌려준다. SQL로 직접 넣지 않는다. 선곡 ID는 데이터베이스가 만들며(step 14), 테스트가 ID를 정해 넘기지 않는다. 뒤의 step의 README 테스트가 이 함수를 import해 쓴다.

**TC-6.5.1 — 선곡 기록이 있는 상태에서 예시를 지운다.** 확인을 함수 하나(`check_delete_section_with_recommendations(url, session_factory, markdown)`)로 두고, README 그대로와 일부러 틀리게 바꾼 문서에 함께 쓴다(`check_delete_section`과 `test_delete_check_fails_on_wrong_readme`의 구성이다).

- 상태를 만드는 순서.
  - 이 파일의 `save_books`(예시 책 세 권과 `keep-me`)와 `save_tracks`(예시 곡과 `keep_me`)를 그대로 쓴다. 예시 책 한 권과 예시 곡은 버전이 둘이다.
  - "정상 상태"를 `tests/support/recommendation.py`의 `save_normal_books`, `save_normal_tracks`, `add_normal_users`로 더한다. **"정상 상태"를 이 파일에서 다시 만들지 않는다.** 책 ID는 `BOOK_A`를 쓴다(testcase.md의 `book_a`는 책을 부르는 이름이고 `books.id`는 밑줄을 받지 않는다). 모델 `m4`의 ID는 `StoredBooks.model_ids`에서, `book_a`의 장면의 ID는 `StoredBooks.scene_ids`에서, `track_a`의 구간의 ID는 `StoredTracks.segment_ids`에서 꺼낸다. `test-random`의 ID, 예시 책의 장면의 ID, 예시 곡의 구간의 ID는 SQL로 읽는다.
  - 선곡 기록 넷을 `save_recommendation`으로 넣는다. 사용자는 `add_normal_users`가 넣은 `reader`(`READER_ID`)다. 사용자를 이 파일에서 SQL로 다시 만들지 않는다.
    - (가) 예시 책의 장면에서 `m4`로 받은 지정 곡 기록. 장면은 **두 번 올린 예시 책의 옛 버전의 장면**을 쓴다. 후보는 `DesignatedCandidate((StreamingTrackRef("spotify", ID1),))`다.
    - (나) `book_a`의 장면 `s1`에서 예시 곡의 구간을 `m4`로 받은 임베딩 기록.
    - (다) `s1`에서 `track_a`의 구간 `a1`을 `test-random`으로 받은 임베딩 기록.
    - (라) `s1`에서 `track_a`의 구간 `a1`을 `m4`로 받은 임베딩 기록.
  - 그래서 (가)는 장면의 조건으로만, (나)는 곡의 조건으로만, (다)는 모델의 조건으로만 지워진다. 이 전제를 테스트에 적어 둔다.
  - 전제를 먼저 단언한다. `recommendations`에 행이 넷이고, 예시 책과 예시 곡과 `book_a`와 `track_a`의 행이 각 테이블에 있다. 그래야 "하나도 없다"와 "그대로다"가 빈 검사로 통과하지 않는다.
- 절의 `sql` 블록을 `section_sql`로 **읽어서** `run_blocks`로 적힌 그대로 실행한다. 오류와 경고 없이 끝난다.
- 실행한 뒤.
  - 예시 책 세 권의 행이 다섯 테이블(`BOOK_ROWS`)에 하나도 없고, 예시 곡의 행이 네 테이블(`TRACK_ROWS`)에 옛 버전까지 하나도 없으며, `embedding_models`에 `test-random`이 없다.
  - `recommendations`의 행은 (라) 하나이고, 그 행의 모든 열이 실행하기 전과 같다.
  - `book_a`와 `book_b`, `keep-me`의 행, `track_a`와 `track_b`, `keep_me`의 행이 실행하기 전과 같다(`book_rows`, `track_rows`). `m4`, `other4`, `muq-mulan`은 번호, 차원, 만든 시각까지 그대로다. `users`의 행도 그대로다.
- **README를 일부러 틀리게 바꾼 문서로 같은 확인을 돌려 실패하는지 본다**(`mutate`). 변형의 정규식은 README에 쓴 문장에 맞춰 적는다. `mutate`는 바뀐 곳이 없으면 실패하므로, README가 바뀌어 변형이 헛돌면 드러난다. 적어도 아래의 경우를 둔다.
  - 장면의 조건으로 기록을 지우는 문장을 뺀다 → `asyncpg.ForeignKeyViolationError`(책을 지우는 문장이 실패한다).
  - 곡의 조건으로 지우는 문장을 뺀다 → `asyncpg.ForeignKeyViolationError`(곡을 지우는 문장이 실패한다).
  - 모델의 조건으로 지우는 문장을 뺀다 → `asyncpg.ForeignKeyViolationError`(모델을 지우는 문장이 실패한다).
  - 장면의 조건을 최신 버전의 장면만 가리게 바꾼다 → `asyncpg.ForeignKeyViolationError`((가)가 옛 버전의 장면을 가리킨다). README의 문장이 이 변형을 정규식으로 적기 어려운 모양이면, 이 경우는 빼고 그 이유를 `summary`에 적는다.
  - 기록을 지우는 세 문장을 책을 지우는 문장 뒤로 옮긴다 → `asyncpg.ForeignKeyViolationError`.
  - 세 문장을 조건 없는 문장 하나로 바꾼다 → `AssertionError`((라)까지 지워진다).
- 실패한 변형 뒤에는 아무것도 지워지지 않았다. 외래 키 위반으로 끝난 경우 가운데 하나에서, 예시 책과 예시 곡과 선곡 기록 넷이 실행하기 전 그대로인지 본다.

**TC-6.5.2 — 실패하면 아무것도 지워지지 않는다.**

- TC-6.5.1의 상태에 더해 `book_a`의 장면 하나가 `test-random`의 벡터(512차원)를 갖게 둔다. `scene_embeddings`에 SQL로 한 줄을 넣거나, 장면의 `embeddings`에 `test-random`의 벡터를 더한 책을 `save_normal_books(session_factory, books=…)`에 넘긴다.
- README 그대로의 SQL을 실행하면 `asyncpg.ForeignKeyViolationError`로 실패한다(모델을 지우는 문장이다).
- 실패한 뒤 예시 책 세 권의 행, 예시 곡의 행, `test-random`, 선곡 기록 넷이 **실행하기 전과 통째로 같다.** 앞의 문장이 지운 것이 남아 있지 않다.
- **`BEGIN`과 `COMMIT`은 글자로 본다.** 지우는 절의 `sql` 블록이 하나이고, 주석을 뺀 첫 문장이 `BEGIN`, 마지막 문장이 `COMMIT`인지를 따로 단언한다(`unit`). `run_blocks`는 블록 하나를 한 번에 보내고 PostgreSQL은 그것을 한 트랜잭션으로 실행하므로, 두 줄을 빼도 위의 실행 결과는 같다. 그러나 사람은 SQL Editor에서 실행하며, 거기에서는 두 줄이 없으면 앞의 삭제가 남는다.

**TC-6.5.2 — 선곡 기록이 가리키는 곡은 지워지지 않는다.** 이 케이스도 이 파일에 둔다(`test_readme_track_sql.py`는 이 파일을 import하지 못한다. 이 파일이 그 파일을 import한다).

- 상태는 "정상 상태"(`save_normal_books`, `save_normal_tracks`)와 사용자(`add_normal_users`), 그리고 `s1`에서 `track_a`의 구간 `a1`을 `m4`로 받은 기록 하나다.
- README의 "곡 지우기" 절의 `sql` 블록을 읽고, 그 절이 예로 든 곡 ID(`test_readme_track_sql.py`의 `example_track_id`)를 `track_a`로 **바꾼 블록**을 실행한다. 바꾸는 것은 곡 ID의 글자뿐이다.
- 기록이 있는 동안에는 `asyncpg.ForeignKeyViolationError`로 실패하고, `track_a`의 행이 네 테이블에 그대로다.
- 테스트가 그 기록을 SQL로 지운 뒤 같은 블록을 다시 실행하면 오류가 없고, `track_a`의 행이 네 테이블에 하나도 없으며 `track_b`의 행은 그대로다.
- 확인을 함수로 두고 틀린 문서에도 돌린다. "곡 지우기"의 SQL이 선곡 기록을 먼저 지우게 바뀐 문서에서는(곡이 조용히 지워진다) 확인이 `AssertionError`로 실패한다. 확인 함수 안에서 `pytest.raises`를 쓰면 예외가 나지 않았을 때 올라오는 것이 `AssertionError`가 아니므로, 첫 실행이 실패했는지를 직접 잡아 단언한다.

**지우는 테이블과 순서.**

- `test_readme_sample_sql_deletes_from_books_tracks_then_embedding_models_only`의 기대하는 목록을 `["recommendations", "recommendations", "recommendations", "books", "tracks", "embedding_models"]`로 고치고, 테스트의 이름과 독스트링을 지금의 사실에 맞춘다(선곡 기록을 먼저, 그다음에 책과 곡, 마지막에 모델). 이 파일에서 기대값을 고치는 곳은 여기 하나다.

**새 절.** 상수 `LOCAL_POSITION_SECTION = "로컬에서 위치 알림 쓰기"`를 두고 아래를 본다(`unit`).

- 그 제목의 절이 README에 하나 있다. README의 제목들을 차례로 읽었을 때 "로컬에서 음원 기능 쓰기" **바로 다음의** 같은 단계의 제목이 이 절이다. "허용 목록에 사람 넣고 빼기"의 바로 앞인지는 단언하지 않는다(뒤의 step이 그 사이에 절을 더한다).
- 절의 글에 `` `DEFAULT_EMBEDDING_MODEL` ``, `test-random`, `.env.local`이 있다.
- 절의 `bash` 블록에 `docker compose`로 시작하는 명령이 있고, 그 명령마다 `--env-file` 바로 뒤가 `.env.local`이다(`test_local_audio_section_names_the_r2_values_and_passes_them_to_compose`가 본 방식이다).
- 절에 `(docs/API.md#47-위치-알림)`, `(docs/CONFIGURATION.md#34-선곡)`, `(#로컬에서-음원-기능-쓰기)`, `(#예시-묶음-만들고-올리기)`, `(#예시-책과-예시-음악-지우기)`의 링크가 있다. 링크가 가리키는 제목이 그 문서에 실제로 있는지도 본다(API.md와 CONFIGURATION.md에서 그 제목의 줄을 찾는다).
- 제목을 바꾼 문서에서는 `section_lines`가 `ValueError`로 실패한다. `test_renamed_section_is_not_silently_skipped`는 `sql` 블록이 있는 절을 `section_sql`로 보는 테스트이므로, 그 매개변수에 이 절을 더하지 않고 같은 방식의 테스트를 따로 둔다.

README 전체를 보는 있는 테스트(`test_readme_has_no_real_looking_cookie_and_no_production_url_in_curl`, `test_readme_has_no_hex_value_shaped_like_an_account_id_or_token`)는 고치지 않은 채 초록이어야 한다.

### 테스트 — `tests/infra/test_readme_track_sql.py`

- "곡 지우기" 절의 글에 `선곡 기록`이라는 말과 `(#곡을-검색에서-빼고-되돌리기)`의 링크가 있는지 보는 테스트를 **더한다**(`unit`. `test_delete_track_section_tells_how_to_delete_the_audio_file`의 방식이다).
- 있는 테스트와 단언은 고치지 않는다. `test_readme_delete_track_sql_deletes_from_tracks_only`(지우는 테이블이 `tracks` 하나다)와 `check_delete_section`의 변형 테스트가 고치지 않은 채 초록이어야 한다.

### 고치는 기존 테스트

Epic 문서의 목록에 있는 것만, 위에 적은 만큼만 고친다. `tests/infra/test_readme_bundle_sql.py`의 기대하는 목록 한 곳(과 그 테스트의 이름, 독스트링, 파일의 머리말)이다. 이 밖의 앞 Epic의 테스트를 고쳐야 통과한다면 `blocked`로 적고 멈춘다.

## Acceptance Criteria

```bash
uv run pytest tests/infra/test_readme_bundle_sql.py tests/infra/test_readme_track_sql.py tests/infra/test_readme_allowlist.py tests/support/test_readme.py -v
git diff --exit-code HEAD -- app/ docs/ migrations/ tests/support/readme.py phases/6-position/MANUAL.md
scripts/check.sh
```

둘째 줄은 step을 커밋하기 전의 작업 트리에서, 이 step이 고치면 안 되는 파일이 바뀌지 않았는지 본다.

**반증 조건** — 아래의 틀린 구현으로도 초록이면 그 테스트가 틀린 것이다.

- 테스트가 SQL을 코드에 옮겨 적어 실행해도 초록이면 틀렸다(README의 그 절에서 문장을 지우면 테스트가 빨개져야 한다).
- 선곡 기록을 지우지 않는 지금의 SQL로도 초록이면 TC-6.5.1이 틀렸다(선곡 기록이 있는 상태에서 실행하지 않은 것이다).
- 장면, 곡, 모델 가운데 하나의 조건으로만 기록을 지워 뒤의 문장이 외래 키 위반으로 실패하는데도 초록이면 TC-6.5.1이 틀렸다. (가), (나), (다)가 저마다 한 조건으로만 지워지는 기록이어야 이것이 드러난다.
- 세 조건을 `AND`로 묶어 아무 기록도 지우지 못해도 초록이면 TC-6.5.1이 틀렸다.
- 예시 책의 최신 버전의 장면을 가리키는 기록만 지워도 초록이면 TC-6.5.1이 틀렸다((가)는 옛 버전의 장면을 가리킨다).
- 기록을 조건 없이 모두 지워 (라)까지 없어져도 초록이면 TC-6.5.1이 틀렸다.
- `book_a`, `track_a`, `m4`나 `keep-me`, `keep_me`까지 지워도 초록이면 TC-6.5.1이 틀렸다.
- 모델을 지우는 문장이 실패했는데 앞에서 지운 선곡 기록이나 책이 남지 않아도(되돌려지지 않아도) 초록이면 TC-6.5.2가 틀렸다. `BEGIN`과 `COMMIT`을 뺀 README로도 초록이면 글자로 보는 테스트가 틀렸다.
- "곡 지우기"의 SQL이 선곡 기록을 먼저 지워 곡이 조용히 지워져도 초록이면 TC-6.5.2가 틀렸다.
- "곡 지우기"의 블록을 읽지 않고 테스트가 적은 `DELETE FROM tracks …`를 실행해도 초록이면 TC-6.5.2가 틀렸다.
- "곡 지우기" 절에서 선곡 기록의 안내를 지워도 초록이면 TC-6.5.2가 틀렸다.
- 새 절의 제목을 바꾸거나 "허용 목록에 사람 넣고 빼기" 뒤로 옮겨도 초록이면 새 절의 테스트가 틀렸다. `DEFAULT_EMBEDDING_MODEL`이나 `--env-file .env.local`을 지워도 초록이면 틀렸다.
- 있는 `check_delete_section`이나 그 변형의 기대값을 고쳐서 초록으로 만들었다면 이 step은 끝난 것이 아니다.

## 검증 절차

1. 위 AC 커맨드를 실행한다.
2. 아키텍처 체크리스트를 확인한다:
   - `docs/ARCHITECTURE.md` 8절의 코드 구조와 의존 방향을 따르는가?
   - `docs/ADR.md`의 기술 스택을 벗어나지 않았는가?
   - `docs/DEVELOPMENT.md`의 "반드시 지킬 규칙"을 위반하지 않았는가?
3. 결과에 따라 `phases/6-position/index.json`의 해당 step을 업데이트한다:
   - 성공 → `"status": "completed"`, `"summary": "산출물 한 줄 요약"` (README에 더한 절의 이름 "로컬에서 위치 알림 쓰기"와 그 자리, 지우는 SQL의 문장의 순서, "곡 지우기"에 더한 안내, `tests/infra/test_readme_bundle_sql.py`에 더한 `save_recommendation`과 확인 함수와 상수의 이름, 고친 기존 테스트의 이름, 두지 못한 변형이 있으면 그 이유를 적는다)
   - 수정 3회 시도 후에도 실패 → `"status": "error"`, `"error_message": "구체적 에러 내용"`
   - 사용자 개입 필요 (API 키, 외부 인증, 수동 설정 등) → `"status": "blocked"`, `"blocked_reason": "구체적 사유"` 후 즉시 중단

## 금지사항

- 이미 있는 절의 이름을 바꾸지 마라. 이유: 앞 Epic의 테스트와 `MANUAL.md`가 절을 이름으로 찾는다(E6 S6.5 "못 박을 것").
- 새 절의 이름을 "로컬에서 위치 알림 쓰기"와 다르게 짓거나 다른 자리에 두지 마라. 이유: 뒤의 step이 Spotify 연결의 절을 이 절 뒤에 둔다.
- "곡 지우기"의 SQL에 선곡 기록을 지우는 문장을 더하지 마라. 이유: 선곡 기록이 가리키는 실제 곡은 지우지 않고 검색에서 빼기로 다룬다(ADR-071, D-62). 선곡 기록은 평가의 원본이다.
- `recommendations`의 외래 키에 `ON DELETE CASCADE`를 거는 마이그레이션을 만들거나 `app/recommendation/models.py`를 고쳐 SQL을 줄이지 마라. 이유: 기록이 가리키는 것이 조용히 지워지지 않게 한 결정이다(ADR-071).
- 선곡 기록을 지우는 API나 스크립트를 만들지 마라. 이유: 이 Epic의 범위 밖이며, 예시를 지우는 일은 README의 SQL로 한다.
- 예시를 지우는 SQL에서 `users`나 `reading_progress`를 지우지 마라. 이유: 지우는 대상은 예시 책, 예시 곡, `test-random`과 그것을 가리키는 선곡 기록뿐이다.
- 책과 곡에 딸린 테이블을 하나씩 지우는 문장을 더하지 마라. 이유: `ON DELETE CASCADE`로 함께 지워진다(ADR-047, ADR-060).
- README의 SQL을 테스트 코드에 옮겨 적지 마라. 이유: 사람이 실행하는 SQL과 테스트가 확인하는 SQL이 같아야 한다.
- README에 실제 계정 ID, 토큰, 쿠키 값, 운영의 주소, 사람의 이메일을 적지 마라. Spotify 트랙 ID를 지어내 적지 마라. 테스트의 값은 `tests/support/streaming.py`의 `ID1`만 쓴다. 이유: 이 레포는 공개이고, 지어낸 ID가 다른 곡을 가리킬 수 있다(D-68).
- README에 설정값의 뜻, 위치 알림의 요청과 응답, 결정의 이유를 옮겨 적지 마라. 이전 설계나 변경 경위를 적지 마라. 이유: 한 정보는 한 문서에만 적으며, README는 최신의 사용법만 담는다.
- `app/`의 코드, `migrations/`, `docs/` 아래의 문서를 고치지 마라. 이유: 이 step은 README와 그 테스트만 다룬다. 스키마가 README의 SQL과 맞지 않으면 README를 고친다. 문서와 구현이 어긋나 보이면 `blocked`로 멈춘다.
- `tests/support/recommendation.py`의 "정상 상태"와 사용자를 이 step의 테스트 파일에서 다시 만들지 마라. 선곡 ID를 테스트가 정해 넣지 마라. 이유: 같은 값을 두 곳에 적으면 한쪽만 바뀌고, 선곡 ID는 데이터베이스가 만든다(step 14).
- `phases/6-position/MANUAL.md`와 `manual.postman_collection.json`을 고치지 마라. 이유: 사람이 쓰는 점검표다.
- 테스트에서 R2, Spotify, 그 밖의 네트워크에 요청하지 마라. 이유: 검사는 자격 증명이 없는 CI에서 돈다(ADR-064).
- 테스트를 구현에 맞춰 느슨하게 고치지 마라(예: "실행하기 전과 통째로 같다"를 "행의 수가 같다"로). 이유: testcase.md의 합격 기준이 기준이다. 합격 기준과 규격이 서로 어긋나 보이면 `blocked`로 적고 멈춘다.
- 기존 테스트를 깨뜨리지 마라
- `MANUAL.md`의 항목을 체크하지 마라. 이유: 그 항목은 사람이 직접 본 것만 체크한다.
