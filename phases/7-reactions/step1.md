# Step 1: readme-reactions

## 읽어야 할 파일

먼저 아래 파일들을 읽고 이 step의 근거와 설계 의도를 파악하라:

- `docs/backlog/epic-7/E7-reactions.md` — "끝나는 조건"의 README 항목, "못 박을 것 (Epic 전역)"의 마지막 항목(고쳐도 되는 앞 Epic 테스트 가운데 `tests/infra/test_readme_bundle_sql.py`), S7.1의 T7.1.2와 "못 박을 것"의 마지막 항목(README의 지우기 SQL은 고치지 않는다)
- `docs/backlog/epic-7/testcase.md` — TC-7.1.5, TC-7.1.6
- `docs/ADR.md` — **ADR-077**(세 테이블의 외래 키와 `CASCADE`), **ADR-071**(선곡 기록이 가리키는 것은 지워지지 않는다)
- `docs/DECISIONS.md` — **D-58**(예시 묶음은 실사용 테스트 전에 지운다)
- `README.md` — "예시 책과 예시 음악 지우기" 절 전체, "곡 지우기" 절
- `app/playback/models.py` — step 0이 만든 세 테이블과 외래 키
- `tests/infra/test_readme_bundle_sql.py` — **전체를 읽는다.** 특히 `save_recommendation`, `save_recorded_state`, `assert_recorded_state`, `check_delete_section_with_recommendations`와 그 테스트, 틀리게 바꾼 README로 같은 확인을 돌리는 테스트(`test_delete_with_recommendations_check_fails_on_wrong_readme`), 절의 이름이 바뀌면 조용히 넘어가지 않는지 보는 테스트(`test_renamed_section_is_not_silently_skipped`)
- `tests/support/readme.py` — `read_readme`, `section_lines`, `section_sql`, `mutate`, `run_blocks`, `fetch`
- `tests/support/recommendation.py` — `READER_ID`, `OTHER_ID`, `save_normal_tracks`, `add_normal_users`
- `tests/support/streaming.py` — `ID1`

이전 step에서 만들어진 코드를 꼼꼼히 읽고, 설계 의도를 이해한 뒤 작업하라.

## 작업

README의 "예시 책과 예시 음악 지우기" 절에, 예시를 지울 때 반응 기록과 좋아요, 싫어요가 어떻게 되는지를 알리는 문장을 더한다. 그리고 그 절의 SQL이 반응과 상태가 있는 데이터베이스에서도 동작하는지 확인하는 테스트를 더한다. **README의 SQL은 고치지 않는다.** step 0의 외래 키가 모두 `ON DELETE CASCADE`이므로 지금의 SQL이 그대로 동작해야 한다.

이 step은 TDD의 RED를 커밋으로 남긴다. 순서는 다음과 같다.

1. 테스트를 먼저 쓴다(TC-7.1.5, TC-7.1.6).
2. 테스트를 돌려 **기대한 이유로** 실패하는 것을 눈으로 확인한다. TC-7.1.6은 README에 반응과 상태를 알리는 글이 없어서 실패해야 한다. TC-7.1.5는 SQL을 고치지 않으므로 처음부터 통과할 수 있다. 통과하면 정상이며, 그 이유(세 테이블의 외래 키가 `CASCADE`라서)를 커밋 메시지의 본문에 적는다.
3. 그 상태를 `test(7-reactions): RED — README 예시 지우기의 반응과 상태`로 커밋한다. 이 커밋에는 README의 변경이 없어야 한다.
4. README를 고쳐 초록으로 만든다.

### `README.md` — "예시 책과 예시 음악 지우기" 절

- 절의 이름과 `sql` 블록은 그대로 둔다.
- "선곡 기록은 예시 책의 장면, 예시 곡, `test-random` 가운데 하나라도 가리키는 것만 지워지고…"로 시작하는 문단 뒤에, 아래의 뜻을 한두 문장으로 더한다. 문장의 표현은 이 레포의 문서 규칙(`docs/DECISIONS.md`의 작성 규칙)을 따른다.
  - 지워지는 선곡 기록에 달린 반응(`playback_events`)도 함께 지워진다.
  - 예시 곡을 지우면 그 곡의 좋아요(`likes`)와 그 곡의 구간에 누른 싫어요(`dislikes`)도 함께 지워진다.
  - 지정 곡(Spotify 곡)의 좋아요와 싫어요는 책이나 곡을 가리키지 않으므로 남는다.
  - 이유는 [ADR-077](docs/ADR.md#adr-077-반응-기록의-계약과-테이블)로 링크한다.
- 이 절 밖의 README를 고치지 않는다. 남은 지정 곡의 좋아요와 싫어요를 지우는 SQL을 새로 더하지 않는다(Epic 문서 S7.1 "못 박을 것").

### 테스트 — `tests/infra/test_readme_bundle_sql.py`에 더할 것

이 파일은 앞 Epic의 테스트 가운데 이 Epic이 고칠 수 있는 것이다. **"반응이 있는 상태를 더하는 만큼만"** 고친다. 있는 함수와 테스트의 단언을 지우거나 약하게 고치지 않는다. 있는 도우미(`save_recorded_state`, `snapshot`, `assert_recorded_state`, `check_delete_section_with_recommendations`)의 동작을 바꾸지 않고, 새 함수를 더해 그것들을 불러 쓴다. 파일 머리의 독스트링에 TC-7.1.5와 TC-7.1.6을 더한다.

README의 SQL은 사람이 운영에서도 그대로 실행한다. 그래서 테스트는 SQL을 자기 안에 옮겨 적지 않고, `section_sql`로 README의 절을 읽어 적힌 그대로 실행한다(`run_blocks`).

- **TC-7.1.5.** 새 함수 `check_delete_section_with_reactions(url, session_factory, markdown)`를 둔다.
  1. `save_recorded_state`로 Epic 6의 상태(예시 책과 곡, 남길 책과 곡, "정상 상태", 선곡 기록 (가)~(라))를 만든다.
  2. 그 위에 반응과 상태를 SQL로 더하고 커밋한다.
     - `playback_events`: (가)에 행 하나, (라)에 행 하나. (가)는 예시 책의 장면을 가리켜 지워지는 기록이고 (라)는 남는 기록이다.
     - `likes`: `reader`의 예시 곡(`SAMPLE_TRACK_ID`) 행, `reader`의 (`spotify`, `ID1`) 행, `reader`의 `track_a` 행
     - `dislikes`: `reader`의 예시 곡 구간 하나의 행(`SAMPLE_SEGMENT`로 찾는다), `reader`의 (`spotify`, `ID1`) 행
     - (`spotify`, `ID1`)은 (가)의 지정 곡과 같은 쌍이다. 예시 책의 지정 곡을 좋아요하고 싫어요한 상태를 뜻한다.
  3. 실행 전의 세 테이블을 읽어 둔다.
  4. README의 절을 실행한다. 오류가 없어야 한다.
  5. 실행 뒤의 세 테이블을 통째로 읽어 견준다.
     - `playback_events`에는 (라)의 행 하나만 남고, 그 행의 모든 열이 그대로다.
     - `likes`에는 (`spotify`, `ID1`)의 행과 `track_a`의 행만 남는다.
     - `dislikes`에는 (`spotify`, `ID1`)의 행만 남는다.
     - 남은 행은 모든 열이 실행 전과 같다.
  - 이 함수를 지금의 README로 부르는 테스트를 하나 둔다(`@pytest.mark.integration`).
  - Epic 6의 단언(책, 곡, 모델, 선곡 기록, 사용자)은 `check_delete_section_with_recommendations`가 이미 본다. 이 함수는 세 테이블만 본다. 다만 같은 데이터베이스에서 두 확인을 함께 돌려야 할 이유는 없다. 각각 `clean_db`에서 돈다.
- **TC-7.1.6.** README의 "예시 책과 예시 음악 지우기" 절의 글을 `section_lines`로 읽는다(`unit`).
  - 절 안에 `playback_events`, `likes`, `dislikes`가 모두 있다.
  - 지정 곡의 좋아요와 싫어요가 남는다는 문장이 있다. 절의 글 안에서 "Spotify"나 "지정 곡"과 "남"이 한 문장에 있는지로 본다. 판정하는 함수를 이 파일에 두고, 그 함수가 틀린 글에서 실패하는지도 본다(예: 남는다는 문장이 없는 글, "지워진다"로 바꾼 글).
  - 절의 이름은 `DELETE_SECTION` 그대로다. 이름이 바뀌면 조용히 넘어가지 않는다는 것은 `test_renamed_section_is_not_silently_skipped`가 이미 본다.
- **틀린 README.** TC-7.1.6의 판정 함수에 README의 그 절에서 반응의 문장을 지운 글(`mutate`로 만든다)을 넘기면 실패한다. 이 테스트를 하나 둔다.

## Acceptance Criteria

```bash
git log --oneline | grep "test(7-reactions): RED — README 예시 지우기의 반응과 상태"
uv run pytest tests/infra/test_readme_bundle_sql.py -v
git diff --exit-code "$(git log --format=%H -1 --grep='RED — README 예시 지우기의 반응과 상태')~1" -- app/ migrations/
scripts/check.sh
```

셋째 줄은 RED 커밋의 부모(이 step을 시작하기 전)와 지금의 작업 트리를 견주어, 이 step이 `app/`과 `migrations/`를 고치지 않았는지 본다.

**반증 조건** — 아래의 틀린 구현으로도 초록이면 그 테스트가 틀린 것이다.

- README의 SQL을 테스트 코드에 옮겨 적어 실행해도 초록이면 TC-7.1.5가 틀렸다. `section_sql`로 README를 읽어야 한다.
- 실행 뒤의 행을 "줄었다"나 "있다"로만 보고, 지정 곡의 좋아요나 (라)의 반응까지 지워져도 초록이면 TC-7.1.5가 틀렸다. 세 테이블을 통째로 견준다.
- 반응과 상태를 하나도 넣지 못했는데(넣는 SQL이 다른 테이블을 가리켜도) 초록이면 TC-7.1.5가 틀렸다. 실행 전의 행 수가 기대한 수(반응 둘, 좋아요 셋, 싫어요 둘)인지 먼저 본다.
- README에 `playback_events`라는 글자만 있고 지정 곡이 남는다는 문장이 없어도 초록이면 TC-7.1.6이 틀렸다.
- 판정 함수가 언제나 참이어도 초록이면 TC-7.1.6의 "틀린 README" 테스트가 틀렸다.

## 검증 절차

1. 위 AC 커맨드를 실행한다. RED 커밋이 로그에 있는지 확인한다.
2. 아키텍처 체크리스트를 확인한다:
   - `docs/ARCHITECTURE.md` 8절의 코드 구조와 의존 방향을 따르는가?
   - `docs/ADR.md`의 기술 스택을 벗어나지 않았는가?
   - `docs/DEVELOPMENT.md`의 "반드시 지킬 규칙"을 위반하지 않았는가?
3. 결과에 따라 `phases/7-reactions/index.json`의 해당 step을 업데이트한다:
   - 성공 → `"status": "completed"`, `"summary": "산출물 한 줄 요약"` (README에 더한 문장, 새 함수와 테스트의 이름, 반응과 상태를 넣은 행, RED 커밋에서 TC-7.1.5가 처음부터 통과했는지를 적는다)
   - 수정 3회 시도 후에도 실패 → `"status": "error"`, `"error_message": "구체적 에러 내용"`
   - 사용자 개입 필요 (API 키, 외부 인증, 수동 설정 등) → `"status": "blocked"`, `"blocked_reason": "구체적 사유"` 후 즉시 중단

## 금지사항

- README의 `sql` 블록을 고치지 마라. 반응이나 상태를 지우는 문장을 더하지 마라. 이유: 세 테이블의 외래 키가 `CASCADE`이므로 지금의 SQL이 그대로 동작해야 한다(Epic 문서 S7.1). SQL이 실패하면 step 0의 외래 키가 틀린 것이므로 `blocked`로 적고 멈춘다.
- 남은 지정 곡의 좋아요와 싫어요를 지우는 SQL이나 절을 README에 더하지 마라. 이유: 그 행이 남는다는 것은 Epic 문서가 정했다. 지울지는 사람이 정한다.
- `app/`과 `migrations/`를 고치지 마라. 이유: 이 step은 README와 그 테스트만 다룬다.
- `tests/infra/test_readme_bundle_sql.py`의 있는 테스트와 도우미의 단언과 동작을 바꾸지 마라. 이유: Epic 문서가 이 파일을 "반응이 있는 상태를 더하는 만큼만" 고치게 했다. 있는 것을 고쳐야 통과한다면 `blocked`로 적고 멈춘다.
- `docs/` 아래의 문서를 고치지 마라. 이유: 계약은 이 phase 전에 확정됐다.
- Spotify 트랙 ID를 지어내지 마라. `ID1`은 `tests/support/streaming.py`에서 가져다 쓴다. 이유: 지어낸 ID가 다른 곡을 가리킬 수 있다(D-68).
- 테스트를 구현에 맞춰 느슨하게 고치지 마라. 이유: testcase.md의 합격 기준이 기준이다.
- 기존 테스트를 깨뜨리지 마라
- `MANUAL.md`의 항목을 체크하지 마라. 이유: 그 항목은 사람이 직접 본 것만 체크한다.
