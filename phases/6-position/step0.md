# Step 0: api-detail-rule

## 읽어야 할 파일

먼저 아래 파일들을 읽고 이 step의 근거와 설계 의도를 파악하라:

- `docs/backlog/epic-6/E6-position.md` — S6.2의 "못 박을 것"(범위를 벗어난 `first_sentence_idx`의 `detail`), S6.4의 "못 박을 것"(범위의 검사와 `detail`에 담는 항목과 순서)
- `docs/backlog/epic-6/testcase.md` — TC-6.2.4, TC-6.2.7(읽은 위치 저장의 `detail`). 이 step은 테스트를 쓰지 않는다. 문서에 적을 규칙이 뒤의 케이스와 같은 말인지만 확인한다.
- `docs/API.md` 2.3절 — 검증 오류(`VALIDATION_ERROR`)의 `detail`이 `{ "field", "reason" }`의 목록이라는 규칙
- `docs/API.md` 4.7절 전체 — `POST /api/books/{book_id}/position`과 `PUT /api/books/{book_id}/last-position`의 `400 Bad Request` 설명
- `docs/DECISIONS.md` "문서 작성 규칙"(D-16 등) — 문서의 문장을 쓰는 규칙

## 작업

`docs/API.md` 4.7절의 두 경로에, 문장 인덱스가 범위를 벗어났을 때의 `400 VALIDATION_ERROR`가 `detail`에 무엇을 담는지를 적는다. **문서만 고친다. 코드와 테스트는 고치지 않는다.** 뒤의 step이 이 문장을 근거로 구현한다.

지금의 4.7절은 어떤 요청이 `400`인지는 적고 있지만, 범위를 벗어난 요청의 `detail`에 어느 필드가 어떤 순서로 담기는지는 적고 있지 않다. 프론트엔드가 `detail`의 `field`로 분기할 수 있도록 이 규칙을 계약에 적는다.

### 더할 문장

두 경로의 "**Response Body** (`400 Bad Request`)" 항목에 각각 **한 문장씩** 더한다(첫 경로는 규칙이 둘이므로 두 문장까지 써도 된다). 그 항목의 하위 목록(어떤 경우에 `400`인지를 늘어놓은 줄들)의 바로 뒤에, 같은 들여쓰기 단계의 하위 항목으로 놓는다.

1. `POST /api/books/{book_id}/position`의 `400` 설명에 더할 내용:
   - 문장 인덱스가 범위를 벗어났거나 순서가 뒤바뀐 요청의 `detail`에는, 챕터의 범위를 벗어난 필드마다 항목을 하나씩 `first_sentence_idx`, `last_sentence_idx`의 순서로 담는다.
   - 두 값이 모두 챕터의 범위 안인데 `first_sentence_idx`가 `last_sentence_idx`보다 큰 요청에는, `field`가 `last_sentence_idx`인 항목 하나를 담는다.
   - 위의 두 규칙이 모두 빠지지 않아야 한다. "범위를 벗어난 필드"가 둘이면 항목도 둘이라는 것과, 순서만 뒤바뀐 요청의 항목이 `first_sentence_idx`가 아니라 `last_sentence_idx`를 가리킨다는 것이 읽혀야 한다.
2. `PUT /api/books/{book_id}/last-position`의 `400` 설명에 더할 내용:
   - `first_sentence_idx`가 챕터의 범위를 벗어난 요청의 `detail`은 `field`가 `first_sentence_idx`인 항목 하나다.

못 박을 것:

- **2.3절과 어긋나지 않게 쓴다.** `detail`은 `{ "field", "reason" }`의 목록이고 `field`는 잘못된 필드의 이름이다(2.3절). 더하는 문장은 이 모양 위에서 "어느 필드가, 몇 개, 어떤 순서로"만 말한다. `reason`의 문구는 계약에 적지 않는다(문구는 판정하지 않는다). `detail`의 모양을 4.7절에 다시 정의하지 않고, 2.3절을 가리키는 표현("2.3절의 `detail`")을 쓴다.
- **형식이 틀린 본문의 `400`은 건드리지 않는다.** 본문이 JSON이 아니거나, 필드가 빠졌거나, 값이 정수가 아닌 경우의 `detail`은 지금의 2.3절 규칙 그대로다. 더하는 문장은 범위 위반에만 해당한다는 것이 읽히게 쓴다.
- **문서의 문체를 따른다.** `docs/API.md`는 "~합니다"체의 완성된 문장으로 쓴다(D-16). 앞뒤 문장과 같은 낱말을 쓴다(`chapter_no` 챕터의 범위, 문장 인덱스, 항목).
- **최신 결정만 적는다.** "전에는 적혀 있지 않았다", "이번에 더했다" 같은 경위를 적지 않는다(`CLAUDE.md`의 결정을 기록하는 규칙).
- **`docs/ADR.md`와 `docs/DECISIONS.md`는 고치지 않는다.** 이 step이 적는 것은 이미 정해진 동작(Epic 문서 S6.2, S6.4)의 설명을 계약에 보충하는 문장이며, 새 결정이 아니다. 사소한 변경은 기록 문서에 남기지 않는다(`CLAUDE.md`).
- **고치는 곳은 4.7절의 그 두 항목뿐이다.** 4.7절의 다른 문장, 요청과 응답의 예시, 동작 순서의 그림, 2.3절, 3절의 엔드포인트 목록, 다른 문서는 고치지 않는다. Epic 문서와 `testcase.md`도 고치지 않는다.

### 확인할 것

- 더한 두 문장이 Epic 문서 S6.4의 "못 박을 것"(범위의 검사)과 S6.2의 "못 박을 것"(`detail`의 `field`는 `first_sentence_idx`)과 같은 말인지 문장을 나란히 놓고 견준다. 계약과 Epic 문서가 서로 다른 말을 하게 되면 안 된다. 어긋나게만 쓸 수 있다면(예: 2.3절이 다른 규칙을 정하고 있다) 문서를 고치지 말고 `blocked`로 멈춘다.
- 마크다운의 목록 들여쓰기가 앞뒤 항목과 같은지 본다. 4.7절은 경로마다 여러 단계의 목록으로 되어 있어, 들여쓰기가 한 칸 어긋나면 문장이 다른 항목 아래에 붙는다.
- `git diff --stat`으로 바뀐 파일이 `docs/API.md` 하나(와 이 phase의 `index.json`)뿐인지 본다.

## Acceptance Criteria

```bash
git diff --stat -- docs/ app/ tests/ scripts/   # docs/API.md 한 파일만 바뀌었는지 눈으로 확인한다
scripts/check.sh                                # ruff, pyright, 전체 테스트. 문서를 읽는 테스트가 있으면 그대로 통과해야 한다
```

**반증 조건** — 없음. 이 step은 로직을 만들지 않고 문서의 문장만 더한다. 이 문장이 정한 동작은 읽은 위치의 `service`와 경로, 위치 알림의 `service`와 경로를 만드는 뒤의 step이 테스트로 단언한다.

## 검증 절차

1. 위 AC 커맨드를 실행한다.
2. 아키텍처 체크리스트를 확인한다:
   - `docs/ARCHITECTURE.md` 8절의 코드 구조와 의존 방향을 따르는가? (코드를 고치지 않았는가?)
   - `docs/ADR.md`의 기술 스택을 벗어나지 않았는가?
   - `docs/DEVELOPMENT.md`의 "반드시 지킬 규칙"을 위반하지 않았는가?
   - `CLAUDE.md`의 "결정을 기록하는 규칙"을 지켰는가? (`docs/API.md`에 최신 내용만 적었고, 기록 문서를 고치지 않았는가?)
3. 결과에 따라 `phases/6-position/index.json`의 해당 step을 업데이트한다:
   - 성공 → `"status": "completed"`, `"summary": "산출물 한 줄 요약"` (`docs/API.md` 4.7절의 어느 항목에 무슨 규칙을 더했는지를 적는다: `POST …/position`은 범위를 벗어난 필드마다 `first_sentence_idx`, `last_sentence_idx`의 순서로 하나씩이고 순서만 뒤바뀌면 `last_sentence_idx` 하나, `PUT …/last-position`은 `first_sentence_idx` 하나)
   - 수정 3회 시도 후에도 실패 → `"status": "error"`, `"error_message": "구체적 에러 내용"`
   - 사용자 개입 필요 (API 키, 외부 인증, 수동 설정 등) → `"status": "blocked"`, `"blocked_reason": "구체적 사유"` 후 즉시 중단

## 금지사항

- `app/`, `tests/`, `scripts/`, `migrations/`의 파일을 고치지 마라. 이유: 이 step은 문서를 고치는 step이고, 구현은 이 문장을 근거로 뒤의 step이 한다. 문서가 구현을 따라가면 안 된다.
- `docs/ADR.md`와 `docs/DECISIONS.md`를 고치지 마라. 이유: 이미 정해진 동작을 설명하는 문장의 보충이지 결정이 아니다. 사소한 변경은 기록 문서에 남기지 않는다(`CLAUDE.md`).
- `docs/API.md`에서 4.7절의 두 `400` 설명 말고 다른 곳을 고치지 마라. 눈에 띄는 오타나 어색한 문장이 있어도 고치지 마라. 이유: 계약은 프론트엔드 담당자의 리뷰를 받은 문서이고, 이 step이 맡은 것은 문장 둘이다.
- `detail`의 `reason`에 들어갈 문구를 계약에 적지 마라. 이유: 문구는 구현이 정하고 테스트가 판정하지 않는다. 계약에 적으면 문구를 고칠 때마다 계약이 바뀐다.
- 문서에 "이전에는", "이번 Epic에서 추가" 같은 변경 경위를 적지 마라. 이유: `docs/API.md`는 가장 최신의 결정만 담는 문서다(`CLAUDE.md`).
- 기존 테스트를 깨뜨리지 마라
- `MANUAL.md`의 항목을 체크하지 마라. 이유: 그 항목은 사람이 직접 본 것만 체크한다.
