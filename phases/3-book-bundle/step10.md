# Step 10: readme-ops

## 읽어야 할 파일

먼저 아래 파일들을 읽고 이 step의 근거와 설계 의도를 파악하라:

- `docs/backlog/epic-3/E3-book-bundle.md` — "못 박을 것 (Epic 전역)", S3.7(T3.7.1, T3.7.2와 "못 박을 것"), "끝나는 조건"의 "PR을 연 뒤와 `main`에 합친 뒤에 확인하는 것"
- `docs/backlog/epic-3/testcase.md` — TC-3.7.1, TC-3.7.2, TC-3.6.6, TC-3.6.7(뒤의 둘은 사람이 합친 뒤에 하는 확인이며, README가 그 방법을 안내한다)
- `docs/API.md` 4.9절 — 요청의 형식(`multipart/form-data`의 `file`)과 응답
- `docs/DECISIONS.md` — **D-58**(예시 묶음을 운영에도 올리고, 실사용 테스트 전에 SQL로 지운다)
- `docs/ADR.md` — **ADR-043**(임베딩 모델을 SQL로 다룬다), **ADR-047**(지우기)
- `README.md` 전체 — 지금의 절 구성과 글투. 특히 "허용 목록에 사람 넣고 빼기"와 "운영의 허용 목록"
- `tests/infra/test_readme_allowlist.py` — README의 절을 제목으로 찾아 `sql` 블록을 읽어 실행하는 방식(`section_lines`, `code_blocks`, `run_blocks`)
- `app/core/models.py`, `app/books/models.py` — 테이블과 컬럼의 이름
- `app/books/repository.py` — 테스트에서 책을 저장하는 데 쓴다
- `scripts/make_sample_bundles.py` — 스크립트를 돌리는 명령과 인자, 입력이 없을 때 알리는 절 이름
- `tests/support/bundles.py` — 저장할 책을 만드는 도우미

이전 step에서 만들어진 코드를 꼼꼼히 읽고, 설계 의도를 이해한 뒤 작업하라.

## 작업

README에 사람이 그대로 따라 하는 절 셋을 쓰고, 그 가운데 SQL이 든 두 절이 실제 스키마에서 동작하는지 확인하는 테스트를 만든다.

### 1. README의 절

절의 제목은 아래 그대로 쓴다. 테스트와 스크립트가 이 제목으로 절을 찾는다. 제목은 README 전체에서 한 번씩만 나와야 한다. 절을 둘 위치와 제목의 수준(`###`)은 지금의 README 구성에 맞춘다("허용 목록에 사람 넣고 빼기"의 이웃이 자연스럽다). README의 글투(짧은 문장, 따라 할 명령 위주)를 따른다.

**"임베딩 모델 넣고 빼기"**

- 백엔드는 `embedding_models`에 있는 모델의 벡터만 받으며, 모델을 넣고 빼는 일은 SQL로 한다는 것을 한두 문장으로 적는다. 바꾼 내용은 서버를 다시 띄우지 않아도 다음 적재부터 적용된다.
- `sql` 블록에 모델 하나를 넣는 문장, 빼는 문장, 목록을 보는 문장을 적는다. 예로 드는 모델은 `muq-mulan`과 `test-random`이 아닌 이름으로 한다(예: `example-model`, 차원 `768`). 이유: 테스트가 이 블록을 그대로 실행하며, 처음부터 있는 두 모델은 끝까지 그대로여야 한다.
- 이름은 묶음의 `manifest.json`에 적는 글자와 대소문자까지 같아야 한다는 것, 그 모델의 벡터를 가진 책이나 곡이 남아 있으면 빼는 문장이 실패한다는 것을 적는다.

**"예시 책 지우기"**

- 예시 책 세 권(`unsu-joeun-nal`, `bombom`, `memilkkot`)을 지우고, 이어서 `test-random` 모델을 지우는 `sql` 블록을 적는다. 실사용 테스트 전에 실행한다는 것을 적는다(D-58).
- **책을 지우는 문장은 `books`의 행만 지운다.** 딸린 버전, 챕터, 장면, 벡터는 `ON DELETE CASCADE`로 지워진다. 딸린 테이블을 하나씩 지우는 문장을 적지 마라.
- **`test-random`을 지우는 문장은 책을 지우는 문장 뒤에 둔다.** 벡터가 남아 있는 모델은 지워지지 않는다.
- 두 문장을 한 트랜잭션(`BEGIN` … `COMMIT`)으로 묶는다.

**"예시 묶음 만들고 올리기"**

- 본문 파일을 받는 명령: 프론트엔드 레포의 `src/app/mocks/fixtures/books.json`을 `samples/books.json`으로 받는다. `samples/`는 git에 올리지 않는다.

  ```bash
  mkdir -p samples
  gh api repos/diegesis-labs/FE/contents/src/app/mocks/fixtures/books.json \
    -H 'Accept: application/vnd.github.raw' > samples/books.json
  ```

- 스크립트를 돌리는 명령과, 무엇이 어디에 만들어지는지(`samples/<책 ID>.zip`).
- 올리는 방법 두 가지: 프론트엔드의 관리자 화면에서 올리는 것, 그리고 `curl`로 올리는 것. `curl`의 예시는 `file` 필드에 zip을 담고, 로그인 상태의 쿠키와 `Origin` 헤더를 붙인다(상태를 바꾸는 요청은 출처를 확인한다. API.md 2.4절).
- 성공하면 무엇이 응답으로 오는지 한 줄로 적고(책의 ID와 `version_no`), 같은 묶음을 다시 올리면 `version_no`가 1 커진다는 것을 적는다.
- 운영에 올릴 때에는 걸린 시간을 재서 INFRA.md의 "요청 시간 제한" 항목에 적는다는 것을 한 줄로 안내한다(TC-3.6.7). `curl -w '%{time_total}\n'`처럼 재는 방법을 예시에 넣는다.

못 박을 것:

- **`curl`의 예시에 실제 쿠키 값이나 운영의 주소를 적지 않는다.** 쿠키는 `<diegesis_session 쿠키 값>` 같은 자리 표시로, 주소는 로컬의 주소나 `<백엔드 주소>`로 적는다. 쿠키 값을 얻는 방법(브라우저의 개발자 도구)을 한 줄로 안내한다.
- README에는 최신의 방법만 적는다. 결정의 이유나 경위를 적지 않고, 필요하면 ADR이나 D-번호로 링크한다(CLAUDE.md의 결정 기록 규칙).
- 한 가지 정보는 한 문서에만 적는다. 묶음의 규격, 응답의 형식, 설정값의 뜻을 README에 옮겨 적지 않고 링크한다.

### 2. 테스트 — `tests/infra/test_readme_bundle_sql.py`

`integration` 테스트다. `tests/infra/test_readme_allowlist.py`의 방식을 그대로 따른다. 절을 찾고 블록을 뽑고 실행하는 함수는 그 파일의 것을 가져다 쓰거나, 두 테스트가 함께 쓰도록 `tests/support/`로 옮긴다(옮기면 그 도우미의 테스트도 함께 옮긴다). 같은 코드를 복사해 두 벌로 두지 마라.

- **테스트는 README의 `sql` 블록을 읽어서, 적힌 그대로, 적힌 순서대로 실행한다.** SQL을 테스트 코드에 옮겨 적지 않는다. 이유: 옮겨 적으면 README가 스키마와 어긋나도 테스트가 통과한다.
- 절에 `sql` 블록이 하나도 없으면 실패한다.
- **TC-3.7.1**: "임베딩 모델 넣고 빼기" 절. 넣는 문장을 실행한 뒤 README가 예로 든 모델이 그 이름과 차원으로 있고, 빼는 문장을 실행한 뒤에는 없다. `muq-mulan`과 `test-random`은 끝까지 그대로다. 넣는 문장과 빼는 문장을 따로 실행할 수 있도록 README에서 `sql` 블록을 나누거나, 테스트가 한 블록 안의 문장을 순서대로 실행하며 사이에 상태를 본다. 예로 든 모델의 이름과 차원은 테스트에 적지 않고 README에서 읽는다(넣기 전과 넣은 뒤의 차이로 알아낸다).
- **TC-3.7.2**: "예시 책 지우기" 절. `test-random`의 벡터를 가진 책 `unsu-joeun-nal`, `bombom`, `memilkkot`과 `muq-mulan`의 벡터를 가진 책 `keep-me`를 `BooksRepository`로 저장하고 커밋한 뒤, 절의 블록을 실행한다. 예시 책 세 권과 그 버전, 챕터, 장면, 벡터가 하나도 없고, `keep-me`의 행은 테이블마다 그대로이며, `embedding_models`에서 `test-random`이 없어지고 `muq-mulan`은 남는다.
- "예시 묶음 만들고 올리기" 절에 대해서는 단언할 수 있는 것만 본다. 절이 있고, 스크립트를 돌리는 명령(`scripts.make_sample_bundles`)이 들어 있으며, 스크립트가 입력이 없을 때 알리는 절 이름이 이 절의 제목과 같다. README 전체에 `diegesis_session=` 뒤에 실제 값처럼 보이는 긴 문자열이 없고, 운영의 주소(`run.app`)가 `curl`의 예시에 없다.

## Acceptance Criteria

```bash
uv run pytest tests/infra/test_readme_bundle_sql.py tests/infra/test_readme_allowlist.py tests/support -v
scripts/check.sh
```

**반증 조건** — 아래의 틀린 구현으로도 초록이면 그 테스트가 틀린 것이다.

- 테스트가 README를 읽지 않고 자기 안에 적은 SQL을 실행해도 초록이면 틀렸다. README의 테이블 이름을 틀린 것으로 바꾼 임시 문서를 넘겼을 때 실패하는지를 테스트로 확인한다.
- "예시 책 지우기"에서 모델을 지우는 문장을 책을 지우는 문장보다 앞에 적어도 초록이면 TC-3.7.2가 틀렸다(외래 키 위반으로 실패해야 한다).
- 책을 지우는 문장이 `keep-me`까지 지워도(`DELETE FROM books`에 조건이 없음) 초록이면 TC-3.7.2가 틀렸다.
- 예시 책의 벡터나 장면이 남아도 초록이면 TC-3.7.2가 틀렸다. 다섯 테이블을 책별로 센다.
- 모델을 넣는 문장이 `muq-mulan`의 차원을 바꾸거나 `test-random`을 지워도 초록이면 TC-3.7.1이 틀렸다.
- 절의 제목을 바꿔 절을 찾지 못했을 때 아무것도 실행하지 않고 통과하면 틀렸다.

## 검증 절차

1. 위 AC 커맨드를 실행한다. 통합 테스트는 Docker가 필요하다. Docker가 꺼져 있어서 실패하면 `blocked`로 적고 멈춘다.
2. 문서 체크리스트를 확인한다:
   - README의 명령이 실제 스크립트의 인자, 실제 테이블과 컬럼의 이름과 같은가?
   - README에 실제 쿠키 값, 운영의 주소, 비밀값이 없는가?
   - README에 결정의 경위나 다른 문서의 내용을 옮겨 적지 않았는가?
   - `docs/DEVELOPMENT.md`의 "반드시 지킬 규칙"을 위반하지 않았는가?
3. 결과에 따라 `phases/3-book-bundle/index.json`의 해당 step을 업데이트한다:
   - 성공 → `"status": "completed"`, `"summary": "산출물 한 줄 요약"`
   - 수정 3회 시도 후에도 실패 → `"status": "error"`, `"error_message": "구체적 에러 내용"`
   - 사용자 개입 필요 (API 키, 외부 인증, 수동 설정 등) → `"status": "blocked"`, `"blocked_reason": "구체적 사유"` 후 즉시 중단

## 금지사항

- README의 `gh api` 명령이나 `curl` 예시를 실제로 실행하지 마라. 이유: 본문 파일을 받는 일과 묶음을 올리는 일은 사람이 한다. 무인 세션은 `gh`로 다른 레포에 접근하지 않고, 운영에 닿지 않는다.
- 운영의 백엔드에 묶음을 올리거나, 걸린 시간을 재서 `docs/INFRA.md`에 적지 마라. 이유: TC-3.6.6과 TC-3.6.7은 PR을 `main`에 합친 뒤에 사람이 한다.
- `docs/` 아래의 문서를 고치지 마라. 이유: 이 step이 맡은 문서는 README뿐이다. 다른 문서와 어긋나는 것을 발견하면 summary에 적는다.
- README의 기존 절("허용 목록에 사람 넣고 빼기" 등)의 SQL과 제목을 바꾸지 마라. 이유: Epic 1의 테스트가 그 절을 읽어 실행한다.
- 스키마나 마이그레이션을 README에 맞춰 고치지 마라. 이유: 스키마가 기준이다. README를 스키마에 맞춘다.
- 기존 테스트를 깨뜨리지 마라
