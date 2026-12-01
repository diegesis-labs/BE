# Step 9: sample-bundles

## 읽어야 할 파일

먼저 아래 파일들을 읽고 이 step의 근거와 설계 의도를 파악하라:

- `docs/backlog/epic-3/E3-book-bundle.md` — "못 박을 것 (Epic 전역)", S3.6(T3.6.1과 "못 박을 것")
- `docs/backlog/epic-3/testcase.md` — S3.6의 머리, TC-3.6.1 ~ TC-3.6.5, "이 Epic에서 판정하지 않는 것"
- `docs/AI_CONTRACT.md` 2절(공통 규칙, "라벨에 대한 규칙"), 4절(책 묶음의 파일과 예시)
- `docs/DECISIONS.md` — **D-58**(예시 묶음)
- `docs/ADR.md` — **ADR-043**(`test-random` 모델), **ADR-045**
- `scripts/prod_env.py`, `tests/infra/test_prod_env.py` — `scripts/`의 Python 스크립트를 쓰는 방식(`python -m scripts.<이름>`, `main(argv)`가 종료 코드를 돌려줌)과 `tests/infra/`에서 시험하는 방식
- `tests/infra/test_gitignore.py` — `.gitignore`를 시험하는 방식
- `app/adapters/bundle.py` — `ZipBundleReader`
- `app/admin/validation.py` — `validate_book_bundle`
- `tests/admin/test_router_integration.py` — 관리자의 쿠키로 묶음을 올리는 통합 테스트의 방식
- `.gitignore`

## 작업

텍스트팀의 실제 묶음이 오기 전에 프론트엔드와 이후 Epic이 쓸 책을 만드는 스크립트를 만든다. 견본의 본문 파일을 읽어 책마다 책 묶음 zip 하나를 만든다. 견본의 본문에는 장면이 없으므로, 스크립트가 장면을 기계적으로 나누고 무작위 벡터를 붙인다. 이 묶음의 장면, 캡션, 벡터는 뜻이 없는 자리 채움이다(D-58).

### 1. 스크립트 — `scripts/make_sample_bundles.py`

```
python -m scripts.make_sample_bundles [--input samples/books.json] [--output-dir samples]
```

```python
def main(argv: Sequence[str] | None = None) -> int: ...   # 종료 코드를 돌려준다
```

**입력**(`samples/books.json`)은 책의 목록이다. 프론트엔드 레포의 목이 쓰는 본문 파일과 같은 모양이다.

```json
[
  {
    "id": "unsu-joeun-nal",
    "title": "운수 좋은 날",
    "author": "현진건",
    "language": "ko",
    "chapters": [
      { "title": "1", "paragraphs": [["문장.", "문장."], ["문장."]] }
    ]
  }
]
```

`paragraphs`는 문단의 목록이고, 문단은 문장(문자열)의 목록이다.

**출력**은 책마다 `<출력 폴더>/<책 ID>.zip` 하나다. 안에는 AI_CONTRACT.md 4절의 책 묶음이 들어 있다(`manifest.json`, `sentences.jsonl`, `scenes.jsonl`, `scene_embeddings.test-random.parquet`).

못 박을 것:

- **본문은 입력 그대로다.** 문장의 수, 순서, 글자를 바꾸지 않는다. `idx`는 책 전체에서 0부터 센다. `is_paragraph_start`는 입력의 문단이 시작하는 문장에서만 참이다. 챕터의 `chapter_no`는 1부터, `first_sentence_idx`는 입력의 챕터 경계다.
- **장면은 문단의 경계에 맞춘다.** 모든 장면은 어떤 문단의 첫 문장에서 시작해 어떤 문단의 마지막 문장에서 끝난다. 장면은 챕터의 경계를 넘지 않는다. 장면끼리 겹치지 않는다.
- **장면에 속하지 않는 문장의 구간을 책마다 하나 이상 일부러 둔다.** 이유: 이후 Epic이 "장면이 없는 위치"를 이 책으로 확인할 수 있어야 한다.
- **장면의 종류를 섞는다.** 책마다 `mentioned_tracks`가 비어 있지 않은 장면이 하나 이상, 평가 라벨이 있는 장면이 하나 이상, 둘 다 없는 장면이 하나 이상 있다. 평가 라벨과 `mentioned_tracks`의 값은 AI_CONTRACT.md의 규칙을 지키는 자리 채움이다(예: `valence`와 `arousal`은 `-1`에서 `1` 사이, `gems`는 2절이 허용하는 값).
- **캡션은 자리 채움용 영어 문장이다.** 본문을 캡션에 넣지 않는다.
- **벡터는 `test-random` 모델의 512차원이다.** 길이가 1이 되도록 정규화한 32비트 실수로 담는다. **`muq-mulan`이라는 이름을 쓰지 않는다.** 이유: 가짜 벡터가 실제 음악 벡터와 비교되면 안 된다(D-58). 32비트 실수로 바꾼 뒤에도 길이가 1에서 `0.001` 안에 있어야 백엔드가 "정규화했다"고 알리지 않는다.
- **같은 입력에서는 바이트까지 같은 zip이 나온다.** 난수의 시드는 책의 ID로 정한다(Python의 `hash()`는 실행마다 달라지므로 쓰지 않는다). `manifest.json`의 `created_at`은 고정된 값이고, zip 안의 파일 시각, 파일의 순서, 압축 방식, JSON의 키 순서와 구분자도 고정한다. Parquet를 쓸 때 실행마다 달라지는 값(만든 시각 등)이 들어가지 않게 한다. 이유: 다시 만들 때마다 내용이 달라지면 무엇을 올렸는지 알 수 없다.
- **네트워크를 쓰지 않고, 데이터베이스와 서버에 접속하지 않는다.** 본문 파일을 받는 일과 묶음을 올리는 일은 사람이 한다. 스크립트는 `app/core/config.py`의 설정을 읽지 않는다(`DATABASE_URL`이 없어도 돌아야 한다).
- **만든 묶음은 백엔드의 검증을 오류 없이, 무시한 필드 없이, 정규화한 벡터 없이 통과한다.** 규격에 없는 필드를 넣지 않는다.
- **입력 파일이 없으면** 받는 방법이 적힌 README의 절 이름(`예시 묶음 만들고 올리기`)을 알려 주고 0이 아닌 종료 코드로 끝난다. 출력 폴더에 파일을 만들지 않는다. 입력의 모양이 틀렸을 때에도 무엇이 틀렸는지 알리고 0이 아닌 종료 코드로 끝나며, 일부 책의 zip만 남기지 않는다.
- `manifest.json`의 `schema_version_no`는 `1`이다. 스크립트는 규격 1의 묶음을 만드는 코드이기 때문이다.
- 스크립트는 Parquet를 만들기 위해 pyarrow를 써도 된다. pandas와 numpy는 쓰지 않는다. 난수는 표준 라이브러리의 `random.Random(시드)`으로 만든다.
- 스크립트는 `app/`의 코드를 import하지 않는다. 이유: 스크립트가 검증 로직을 가져다 쓰면, 검증이 틀렸을 때 스크립트도 같이 틀린다. 스크립트는 규격(AI_CONTRACT.md)만 보고 묶음을 만들고, 테스트가 백엔드의 검증에 넣어 본다.

### 2. `.gitignore`

`samples/`를 넣는다. 견본의 본문 파일과 만든 zip은 레포에 올리지 않는다. `tests/infra/test_gitignore.py`에 `samples/books.json`과 `samples/unsu-joeun-nal.zip`이 무시되는지의 단언을 더한다.

### 3. 테스트 — `tests/infra/test_make_sample_bundles.py`

입력은 테스트 안에서 만든다. 책이 둘이고, 책마다 챕터가 둘 이상이며, 챕터마다 문단이 여섯 개 이상인 작은 본문 파일을 `tmp_path`에 쓴다. 실제 견본 3편의 본문 파일(`samples/books.json`)과 네트워크에 기대지 않는다.

- **TC-3.6.1**(`unit`): 스크립트를 돌린 뒤, 만든 zip을 `ZipBundleReader`로 읽고 `test-random`(512)을 등록된 모델로 넘겨 `validate_book_bundle`로 검증한다. 읽기의 오류, 검증의 오류, 무시한 필드, 정규화한 벡터가 모두 없다. 스크립트가 도는 동안 소켓을 여는 함수(`socket.socket`)를 부르면 실패하는 것으로 바꾼다.
- **TC-3.6.2**(`unit`): 같은 입력으로 서로 다른 폴더에 두 번 돌려, 같은 책의 두 zip이 바이트까지 같음을 본다. 서로 다른 책의 벡터는 다르다.
- **TC-3.6.3**(`unit`): 만든 묶음의 내용을 입력과 견준다. testcase.md의 합격 기준에 적힌 항목을 하나도 빼지 않는다.
- **TC-3.6.4**(`unit`): 입력 파일이 없는 경로로 돌린다.
- **TC-3.6.5**(`integration`): 스크립트가 만든 묶음 하나를 관리자의 쿠키로 `POST /api/admin/bundles`에 올리고, 한 번 더 올린다. 이 테스트는 `tests/admin/test_router_integration.py`의 도우미를 가져다 쓰며, 같은 파일에 두거나 그 통합 테스트 파일에 두어도 된다.

## Acceptance Criteria

```bash
uv run pytest tests/infra/test_make_sample_bundles.py tests/infra/test_gitignore.py -v
scripts/check.sh
```

**반증 조건** — 아래의 틀린 구현으로도 초록이면 그 테스트가 틀린 것이다.

- 시드를 고정하지 않아도(`random.random()`, `hash(book_id)`), `created_at`에 지금 시각을 넣어도, zip 안의 파일 시각을 지금으로 두어도 초록이면 TC-3.6.2가 틀렸다. 두 번의 실행은 서로 다른 프로세스 시각에서 돌아야 하므로, 시각을 읽는 함수를 실행마다 다른 값을 주는 것으로 바꿔서 돌린다.
- 모든 책에 같은 시드를 써서 책마다 벡터가 같아도 초록이면 TC-3.6.2가 틀렸다.
- 장면을 문장 수로 잘라 문단의 중간에서 끊어도, 장면이 두 챕터에 걸쳐도 초록이면 TC-3.6.3이 틀렸다. 장면의 시작과 끝을 입력의 문단 경계와 견준다.
- 모든 문장이 어떤 장면에 속해도(빈 구간이 없음), 모든 장면에 평가 라벨이 있어도, `mentioned_tracks`가 모두 비어 있어도 초록이면 TC-3.6.3이 틀렸다.
- 벡터를 `muq-mulan`의 이름으로 담아도 초록이면 TC-3.6.3이 틀렸다.
- 벡터를 정규화하지 않아 백엔드가 `normalized_embeddings`에 세어도 초록이면 TC-3.6.1이 틀렸다.
- 문장의 순서를 바꾸거나 본문을 잘라 담아도 초록이면 TC-3.6.3이 틀렸다.
- 입력 파일이 없을 때 빈 zip을 만들고 0으로 끝나도 초록이면 TC-3.6.4가 틀렸다.

## 검증 절차

1. 위 AC 커맨드를 실행한다.
2. 아키텍처 체크리스트를 확인한다:
   - 스크립트가 `app/`을 import하지 않는가? 네트워크, 데이터베이스, 설정에 닿지 않는가?
   - `docs/ADR.md`의 기술 스택을 벗어나지 않았는가? (pandas, numpy를 쓰지 않았는가)
   - `docs/DEVELOPMENT.md`의 "반드시 지킬 규칙"을 위반하지 않았는가?
3. 결과에 따라 `phases/3-book-bundle/index.json`의 해당 step을 업데이트한다:
   - 성공 → `"status": "completed"`, `"summary": "산출물 한 줄 요약"` (스크립트를 돌리는 명령, 인자와 기본값, 입력이 없을 때 알리는 README의 절 이름을 적는다)
   - 수정 3회 시도 후에도 실패 → `"status": "error"`, `"error_message": "구체적 에러 내용"`
   - 사용자 개입 필요 (API 키, 외부 인증, 수동 설정 등) → `"status": "blocked"`, `"blocked_reason": "구체적 사유"` 후 즉시 중단

## 금지사항

- 견본의 본문 파일(`samples/books.json`)을 네트워크에서 받거나, `gh`로 프론트엔드 레포에 접근하거나, 본문을 레포에 커밋하지 마라. 이유: 본문 파일은 사람이 받아 두며, 레포에 두지 않기로 했다(E3 문서의 "범위 밖"). 테스트는 테스트 안에서 만든 입력으로 돈다.
- `samples/` 폴더나 만든 zip을 커밋하지 마라. 테스트의 출력은 `tmp_path`에만 쓴다.
- 스크립트가 묶음을 서버에 올리게 만들지 마라. 이유: 올리는 일은 사람이 관리자 화면이나 `curl`로 한다.
- 운영의 백엔드에 무엇이든 올리거나 `gcloud`, `neon`으로 운영을 바꾸지 마라. 이유: 운영 확인(TC-3.6.6, TC-3.6.7)은 PR을 합친 뒤에 사람이 한다.
- README를 이 step에서 고치지 마라. 이유: 다음 step의 일이다. 스크립트가 알리는 절 이름(`예시 묶음 만들고 올리기`)은 다음 step이 그 이름으로 절을 만든다.
- `app/`의 코드를 고쳐야 스크립트의 묶음이 통과한다면, 스크립트가 규격을 어긴 것인지부터 본다. 검증을 느슨하게 고치지 마라.
- 기존 테스트를 깨뜨리지 마라
