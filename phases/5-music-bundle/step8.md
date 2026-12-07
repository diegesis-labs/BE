# Step 8: music-validation-segments

## 읽어야 할 파일

먼저 아래 파일들을 읽고 이 step의 근거와 설계 의도를 파악하라:

- `docs/backlog/epic-5/E5-music-bundle.md` — "못 박을 것 (Epic 전역)", S5.3 전체
- `docs/backlog/epic-5/testcase.md` — 문서 머리, TC-5.3.3, TC-5.3.4, TC-5.3.8 ~ TC-5.3.12, TC-5.3.14, TC-5.3.16(구간의 문자열), TC-5.3.17, 하위 표 "`segments.jsonl`의 경우", "벡터 파일의 경우", 그리고 "이 Epic에서 판정하지 않는 것"
- `docs/AI_CONTRACT.md` 2절(평가 라벨과 벡터의 규칙), 3.3절, 3.4절, 5절, 6절
- `docs/API.md` 4.9절 — `ignored_fields`, `normalized_embeddings`의 뜻
- `docs/ADR.md` — **ADR-041**, **ADR-044**, **ADR-045**, **ADR-050**, **ADR-060**, **ADR-061**, **ADR-065**
- `app/admin/music_validation.py`, `tests/admin/test_music_validation.py` — step 7이 만든 곡 검사와 그 테스트
- `app/admin/validation_common.py` — 평가 라벨, 벡터 파일 검사, 무시한 필드를 모으는 공통 도구
- `app/admin/validation.py` — 책 묶음 검증이 장면의 벡터와 무시한 필드를 다루는 방식
- `tests/admin/test_validation_vectors.py` — 책 묶음의 벡터 검사를 테스트한 방식
- `tests/support/music_bundles.py`

이전 step에서 만들어진 코드를 꼼꼼히 읽고, 설계 의도를 이해한 뒤 작업하라.

## 작업

음악 묶음 검증의 나머지를 만든다. **구간(`segments.jsonl`), 벡터 파일, 정규화, 무시한 필드**다. 이 step이 끝나면 `validate_music_bundle`이 AI_CONTRACT.md 5절의 음악 묶음 항목 가운데 "음원이 저장소에 있는지"를 뺀 전부를 검사한다.

**이 step은 TDD의 RED를 커밋으로 남긴다.** 순서는 다음과 같다.

1. 테스트를 먼저 쓴다. import가 되도록 시그니처만 있고 몸통이 `raise NotImplementedError`인 구현 파일을 함께 둔다(이미 있는 함수는 그대로 둔다).
2. 테스트를 돌려 **기대한 이유로** 실패하는 것을 눈으로 확인한다(수집 오류가 아니라 단언의 실패나 `NotImplementedError`).
3. 그 상태를 `test(5-music-bundle): RED — 음악 묶음 검증의 구간과 벡터`로 커밋한다. 이 커밋에는 구현이 없어야 한다.
4. 구현해서 초록으로 만든다.

### `app/admin/music_validation.py`

`validate_music_bundle`의 시그니처와 `MusicValidation`의 필드는 step 7 그대로다. 아래를 더한다.

5. **`segments.jsonl`.** 줄마다 필수 필드와 타입(`id`, `track_id`, `start_ms`, `end_ms`), 구간 ID의 길이(UTF-8로 200바이트 이하)와 중복(**묶음 전체에서**. 서로 다른 곡의 구간이라도 같은 ID를 쓸 수 없다), `track_id`가 묶음의 `tracks.jsonl`에 있는 곡인지, 범위(`0 <= start_ms < end_ms <= 그 곡의 duration_ms`, 그리고 `MAX_MS` 이하), 평가 라벨(값이 있을 때만. 공통 모듈의 검사), 저장할 수 없는 글자(`id`, `tags`).
6. **벡터 파일(모델마다).** 값의 수가 그 모델의 차원과 같은지, NaN·무한대·길이 0, 모든 구간에 벡터가 하나씩 있는지, 없는 구간을 가리키지 않는지, 같은 구간의 행이 둘이 아닌지. 공통 모듈의 벡터 파일 검사를 쓴다.
7. **정규화.** 길이가 1에서 `0.001` 넘게 벗어난 벡터를 길이 1로 정규화하고 파일별로 센다(`normalized_embeddings`). 벗어나지 않은 벡터는 받은 값 그대로 둔다.
8. **무시한 필드.** 규격에 없는 필드를 파일별로 모은다(`ignored_fields`). `manifest.json`의 최상위와 `embedding_models`의 항목, `tracks.jsonl`, `segments.jsonl`. 같은 (파일, 필드)는 한 번만 담는다.

오류가 없으면 곡마다 `segments`를 채운다. 구간은 그 곡을 가리키는 줄의 순서대로이고, `embeddings`는 모델 이름에서 (정규화를 마친) 벡터로 간다. 구간이 없는 곡의 `segments`는 빈 튜플이다.

못 박을 것:

- step 7의 못 박을 것(순수 함수, import, 받는 번호, 오류를 모두 모음, `bool`)이 그대로 적용된다.
- **검사하는 것은 `0 <= start_ms < end_ms <= duration_ms`뿐이다.** 구간의 길이(하한, 상한), 구간끼리의 겹침, 곡 전체를 덮는지, 파일 안의 줄의 순서는 규칙이 아니다(ADR-061).
- **구간이 없는 곡은 오류가 아니다.** 구간이 하나도 없는 묶음도 오류가 아니며, 그때 벡터 파일에는 행이 없어야 한다(ADR-060).
- **선택 필드는 적지 않은 것과 `null`이 같다.** 평가 라벨 네 필드를 모두 `null`로 적은 구간과 적지 않은 구간의 결과가 같다. 라벨은 값이 있을 때에만 검사하고, 넷 가운데 일부만 있어도 된다(ADR-041).
- **따라 나오는 오류를 만들지 않는다.**
  - 곡의 줄에 다른 오류가 있어도 `id`를 읽을 수 있으면, 그 곡을 가리키는 구간에 "없는 곡을 가리킨다"는 오류를 내지 않는다. 형식이 틀린 ID(`Track A`)도 읽을 수 있는 ID다. `id`가 중복된 곡의 구간도 같다.
  - 곡의 `duration_ms`를 읽을 수 없으면(없음, 타입이나 범위가 틀림) 그 곡의 구간에 "곡의 길이를 넘는다"는 오류를 내지 않는다.
  - 구간의 줄에 다른 오류가 있어도 `id`를 읽을 수 있으면, 그 구간의 벡터에 "없는 구간을 가리킨다"는 오류를 내지 않는다. 그 구간에 "벡터가 없다"는 오류는 벡터가 정말 없을 때에만 낸다.
  - `id`를 읽을 수 없는 구간의 줄(없음, 타입이 틀림)이 있거나 어댑터가 읽지 못한 줄이 있으면, 구간 ID의 집합이 완전하지 않으므로 "없는 구간을 가리킨다"는 검사를 건너뛴다. 책 묶음 검증의 장면과 같은 규칙이다.
  - `id`가 중복된 구간은 뒤의 줄에 오류 하나를 낸다.
  - `start_ms`나 `end_ms`를 읽을 수 없는 줄에는 범위의 오류를 덧붙이지 않는다.
  - 어댑터가 읽지 못한 `tracks.jsonl`이면 구간의 `track_id`와 범위를 검사하지 않는다. 어댑터가 읽지 못한 `segments.jsonl`이면 벡터가 가리키는 구간을 검사하지 않는다.
- **벡터 파일의 오류**는 `file`이 그 벡터 파일이고 `line_no`가 없으며, `reason`에 문제가 된 구간의 ID가 들어 있다.
- **무시한 필드는 오류가 아니다.** 규격에 없는 필드의 값은 결과의 곡과 구간 어디에도 담기지 않는다. 책 묶음의 필드(`book`)가 음악 묶음의 `manifest.json`에 있으면 무시한 필드다.
- **Parquet 파일의 다른 열, `manifest.json`에 적히지 않은 파일**은 오류도 아니고 무시한 필드도 아니다(어댑터가 읽지 않는다).

### 테스트 — `tests/admin/test_music_validation_segments.py` (새 파일)

`unit` 테스트다. step 7의 테스트 파일의 도우미를 가져다 쓴다.

- **TC-5.3.4**(전부): 정상 묶음의 `track_a`의 구간은 `a1`과 `a2`, `track_b`는 `b1`, `track_c`는 없음이고, 범위, 평가 라벨, 벡터가 묶음의 값과 같다.
- **TC-5.3.8, TC-5.3.9**: 하위 표의 **모든 행**을 매개변수로 옮긴다. step 7에서 "`segments.jsonl`을 가리키는 오류는 세지 않습니다"로 넘어간 행은, 이제 `segments.jsonl`과 벡터 파일에 따라 나오는 오류가 **없음**을 함께 단언한다(표의 "나오지 않습니다").
- **TC-5.3.10**: 다섯 곳을 한꺼번에 바꾼 묶음과, 곡 300개의 모든 줄에서 `artist`를 뺀 묶음(오류 300개).
- **TC-5.3.11**: 규격에 없는 필드 다섯 개. 무시한 필드가 정확히 다섯이고 겹치지 않는다.
- **TC-5.3.12**: 4차원 모델 `test-model`과 길이가 `1.0`, `1.0009`, `0.9991`, `1.0011`, `0.9989`, `2.0`인 64비트 벡터 여섯 개.
- **TC-5.3.14**: 같은 묶음(오류가 여럿인 것)을 두 번 검증해 결과가 같음을 보고, 검증하는 동안 `builtins.open`, 소켓, 시각을 읽는 함수, `random` 모듈의 함수를 부르면 실패하는 것으로 바꾼다. 넘긴 초안과 `loaded_tracks`가 바뀌지 않았음을 깊은 복사본과 견줘 본다.
- **TC-5.3.16**(구간의 문자열): 구간의 `id`와 `tags`에 U+0000과 짝이 없는 서로게이트. `id`의 경우 벡터 파일의 오류가 따라 나오지 않는다.
- **TC-5.3.17**: 곡 셋에 구간이 없는 묶음(벡터 파일에 행이 없는 것과 하나 있는 것).
- **TC-5.3.3**(import 부분): `app/admin/music_validation.py`가 `app.admin.validation`을 import하지 않고, `validation.py`와 `music_validation.py`가 모두 `app.admin.validation_common`을 import하며, 세 파일 모두 `sqlalchemy`, `pyarrow`, `app.adapters`, `app.books`, `app.music`을 import하지 않는다. `tests/admin/test_validation.py`와 `test_validation_vectors.py`가 그대로 통과한다.

## Acceptance Criteria

```bash
uv run pytest tests/admin/test_music_validation_segments.py tests/admin/test_music_validation.py tests/admin/test_validation.py tests/admin/test_validation_vectors.py -v
git log --oneline | grep "test(5-music-bundle): RED — 음악 묶음 검증의 구간과 벡터"
scripts/check.sh
```

**반증 조건** — 아래의 틀린 구현으로도 초록이면 그 테스트가 틀린 것이다.

- 구간끼리의 겹침이나 구간의 길이를 검사해 거부해도 초록이면 TC-5.3.8이 틀렸다(0~95000과 40000~95000, 0~1, 0~180000이 통과해야 한다).
- `end_ms`가 곡의 길이와 같은 구간(`180000`)을 거부해도, `180001`을 받아도 초록이면 TC-5.3.8이 틀렸다.
- 다른 곡의 구간과 ID가 같은 것을 받아도 초록이면 TC-5.3.8이 틀렸다.
- 평가 라벨이 없는 구간을 거부해도, `gems: ["fear"]`나 `valence: 1.5`나 `tags: []`를 받아도 초록이면 TC-5.3.8이 틀렸다.
- 곡의 ID 형식이 틀렸을 때 그 곡의 구간마다 "없는 곡"의 오류를 내도, `duration_ms`를 읽을 수 없는 곡의 구간에 길이의 오류를 내도 초록이면 틀렸다("오류 하나"를 정확히 센다).
- NaN이나 무한대를 받아도, 벡터가 없는 구간을 받아도, 값이 511개인 벡터를 받아도 초록이면 TC-5.3.9가 틀렸다.
- 길이가 `1.0009`인 벡터까지 정규화해 세거나, `1.0011`인 벡터를 세지 않아도 초록이면 TC-5.3.12가 틀렸다(`count`가 정확히 `3`).
- 정규화가 필요한 벡터를 오류로 거부해도 초록이면 TC-5.3.12가 틀렸다.
- 무시한 필드를 줄마다 따로 담아 다섯보다 많아져도, 오류로 올려도 초록이면 TC-5.3.11이 틀렸다.
- 구간이 없는 곡이나 구간이 없는 묶음을 거부해도 초록이면 TC-5.3.17이 틀렸다.
- 첫 오류에서 멈추거나 오류의 수를 100개로 잘라도 초록이면 TC-5.3.10이 틀렸다.
- 검증이 넘겨받은 초안의 목록을 정렬하거나 고쳐도 초록이면 TC-5.3.14가 틀렸다.
- 하위 표의 행 가운데 테스트로 옮기지 않은 것이 있으면 이 step은 끝난 것이 아니다.

## 검증 절차

1. 위 AC 커맨드를 실행한다. RED 커밋이 로그에 있는지 확인한다.
2. 아키텍처 체크리스트를 확인한다:
   - `docs/ARCHITECTURE.md` 8절의 코드 구조와 의존 방향을 따르는가?
   - `docs/ADR.md`의 기술 스택을 벗어나지 않았는가?
   - `docs/DEVELOPMENT.md`의 "반드시 지킬 규칙"을 위반하지 않았는가?
3. 결과에 따라 `phases/5-music-bundle/index.json`의 해당 step을 업데이트한다:
   - 성공 → `"status": "completed"`, `"summary": "산출물 한 줄 요약"` (`validate_music_bundle`이 돌려주는 값의 모양(곡의 순서, 구간의 순서, `embeddings`), 공통 모듈을 넓혔으면 그 이름을 적는다)
   - 수정 3회 시도 후에도 실패 → `"status": "error"`, `"error_message": "구체적 에러 내용"`
   - 사용자 개입 필요 (API 키, 외부 인증, 수동 설정 등) → `"status": "blocked"`, `"blocked_reason": "구체적 사유"` 후 즉시 중단

## 금지사항

- 음원이 저장소에 있는지를 이 로직에서 확인하지 마라. 이유: service가 검증 오류가 없을 때에만 확인한다(ADR-065).
- 평가 라벨과 벡터의 규칙을 이 파일에 다시 적지 마라. 공통 모듈에 없는 것이 필요하면 공통 모듈을 넓히되, 책 묶음 검증의 동작과 기존 테스트는 그대로여야 한다. 이유: 같은 규칙은 한 곳에만 둔다(ADR-066).
- `app/admin/service.py`와 `router.py`를 고치지 마라. 이유: 다음 step들의 일이다.
- step 7의 테스트를 느슨하게 고치지 마라. 이유: 곡 검사의 합격 기준은 그대로다.
- `reason`의 문구를 글자 그대로 견주는 테스트를 쓰지 마라. 이유: 문구는 판정하지 않는다.
- 실제 Cloudflare 계정 ID, R2 토큰의 값을 코드, 테스트, 주석, `index.json`의 summary에 적지 마라. 예시에는 `0123456789abcdef0123456789abcdef`를 쓴다. 이유: 이 레포는 공개다.
- 테스트에서 R2나 다른 네트워크에 요청하지 마라. 이유: 검사는 토큰이 없는 CI에서 돈다(ADR-064).
- 테스트를 구현에 맞춰 느슨하게 고치지 마라(예: "오류 하나"를 "오류가 하나 이상"으로). 이유: testcase.md의 합격 기준이 기준이다. 합격 기준과 규격이 서로 어긋나 보이면 `blocked`로 적고 멈춘다.
- 기존 테스트를 깨뜨리지 마라
- `MANUAL.md`의 항목을 체크하지 마라. 이유: 그 항목은 사람이 직접 본 것만 체크한다.
