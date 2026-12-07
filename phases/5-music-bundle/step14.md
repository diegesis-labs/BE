# Step 14: sample-music-bundle

## 읽어야 할 파일

먼저 아래 파일들을 읽고 이 step의 근거와 설계 의도를 파악하라:

- `docs/backlog/epic-5/E5-music-bundle.md` — S5.7 전체
- `docs/backlog/epic-5/testcase.md` — TC-5.7.1 ~ TC-5.7.4, "이 Epic에서 판정하지 않는 것"의 예시 묶음 항목
- `docs/DECISIONS.md` — **D-58**(예시 책 묶음), **D-65**(예시 음악 묶음. 곡의 값이 여기에 있다)
- `docs/AI_CONTRACT.md` 2절, 3절 — 음악 묶음의 파일 규격
- `scripts/make_sample_bundles.py`, `tests/infra/test_make_sample_bundles.py` — 예시 책 묶음을 만드는 스크립트와 그 테스트(같은 방식으로 만든다)
- `app/admin/music_validation.py`의 `validate_music_bundle`, `app/adapters/bundle.py`의 `ZipBundleReader`
- `tests/admin/test_router_integration.py`(또는 step 10이 만든 음악 통합 테스트) — 묶음을 적재 경로로 올리는 도우미와 `ObjectStorage`를 가짜로 바꾸는 방법

이전 step에서 만들어진 코드를 꼼꼼히 읽고, 설계 의도를 이해한 뒤 작업하라.

## 작업

곡 하나로 된 예시 음악 묶음을 만드는 스크립트를 만든다. 음악팀의 실제 묶음이 오기 전에 프론트엔드와 위치 알림 Epic(E6)이 쓸 음악이다(D-65).

### `scripts/make_sample_music_bundle.py`

```
uv run python scripts/make_sample_music_bundle.py [--out samples/sample-music.zip]
```

출력의 기본 경로는 `samples/sample-music.zip`이다(`samples/`는 git에 올리지 않는다). zip 안의 파일 이름은 `manifest.json`, `tracks.jsonl`, `segments.jsonl`, `segment_embeddings.test-random.parquet`다.

곡의 값은 스크립트의 상수다(D-65).

| 필드 | 값 |
| --- | --- |
| `id` | `sample_moonlight_sonata` |
| `title` | `Piano Sonata No. 14 "Moonlight", Op. 27 No. 2: I. Adagio sostenuto` |
| `artist` | `Ludwig van Beethoven` |
| `duration_ms` | `335539` |
| `audio_file` | `sample_moonlight_sonata.mp3` |
| `license` | `Public Domain` |
| `attribution` | `Piano Sonata No. 14 "Moonlight", I. Adagio sostenuto by Ludwig van Beethoven, performed by Paul Pitman (Musopen, Public Domain)` |

D-65에 적힌 값과 이 표가 다르면 D-65가 기준이다.

못 박을 것:

- **스크립트는 음원 파일을 읽지 않는다.** 네트워크를 쓰지 않고, 데이터베이스와 서버에 접속하지 않는다. 음원은 사람이 R2의 `audio/sample_moonlight_sonata.mp3`에 올려 두었고, 묶음을 올리는 일도 사람이 한다.
- **구간.** 여덟 개 이상이고 길이가 모두 같지는 않다. 모든 구간이 `0 <= start_ms < end_ms <= 335539` 안에 있다. 곡의 일부(예: 맨 앞이나 맨 뒤의 몇 초, 가운데의 한 토막)를 어느 구간에도 넣지 않은 채 남겨 둔다. 구간의 ID는 `sample_moonlight_sonata_seg_01`처럼 묶음 안에서 겹치지 않게 짓는다. 구간이 음악의 구조와 맞을 필요는 없다(뜻이 없는 자리 채움이다).
- **평가 라벨.** 일부 구간에만 담는다. 라벨이 있는 구간과 없는 구간이 각각 하나 이상 있어야 한다. 값은 규격의 범위 안이다(`valence`와 `arousal`은 -1 이상 1 이하, `gems`는 허용된 값).
- **벡터.** 모델은 `test-random`(512차원) 하나뿐이다. 구간마다 다른 무작위 벡터이며, 길이가 1이 되도록 정규화한 **32비트 실수**다. 32비트로 담은 뒤의 길이가 1에서 `0.001` 넘게 벗어나지 않아야 검증이 "정규화한 벡터"로 세지 않는다. **실제 모델의 이름(`muq-mulan`)을 쓰지 않는다.** 가짜 벡터가 실제 벡터와 비교되면 안 된다(D-58, D-65).
- **언제나 바이트까지 같은 zip이 나온다.** 난수의 시드는 곡의 ID로 정하고(Python의 `hash()`는 실행마다 달라지므로 쓰지 않는다), `manifest.json`의 `created_at`과 zip 안의 파일 시각은 고정된 값을 쓴다. 압축 방식과 파일의 순서도 고정한다. `scripts/make_sample_bundles.py`가 이것을 어떻게 지켰는지 보고 같은 방법을 쓴다. 두 스크립트가 함께 쓸 수 있는 도우미가 있으면 가져다 쓰고 다시 적지 않는다.
- **만든 묶음은 검증을 깨끗하게 통과한다.** `validate_music_bundle`에서 오류, 무시한 필드, 정규화한 벡터가 모두 없어야 한다. 규격에 없는 필드를 담지 않는다.
- 스크립트는 `app/`의 검증 로직을 import해서 스스로 검증하지 않아도 된다. 검증은 테스트가 한다.

### 테스트 — `tests/infra/test_make_sample_music_bundle.py` (새 파일)

테스트를 먼저 쓴다. TC-5.7.1부터 TC-5.7.4까지를 옮긴다.

- TC-5.7.1: 스크립트로 임시 폴더에 묶음을 만들고, 그 zip을 `ZipBundleReader`로 읽어 `test-random`(512)을 등록된 모델로 넘겨 검증한다. 스크립트가 도는 동안 소켓을 여는 함수를 부르면 실패하게 바꾼다.
- TC-5.7.2: 서로 다른 폴더에 두 번 만들어 바이트를 견준다.
- TC-5.7.3: 곡의 값, 구간의 수와 범위, 덮이지 않은 부분이 있음, 라벨이 있는 구간과 없는 구간, 모델, 벡터가 구간마다 다름을 본다.
- TC-5.7.4: `integration`. 가짜 `ObjectStorage`에 `audio/sample_moonlight_sonata.mp3`를 두고 적재 경로에 두 번 올린다(버전 1, 2). 그 키를 뺀 뒤에는 `422`다.

## Acceptance Criteria

```bash
uv run pytest tests/infra/test_make_sample_music_bundle.py -v
uv run python scripts/make_sample_music_bundle.py --out "$(mktemp -d)/sample-music.zip"
scripts/check.sh
```

**반증 조건** — 아래의 틀린 구현으로도 초록이면 그 테스트가 틀린 것이다.

- 시드를 고정하지 않거나 `created_at`에 현재 시각을 넣어도 초록이면 TC-5.7.2가 틀렸다(바이트를 견준다).
- 벡터를 64비트로 담거나 정규화하지 않아 검증이 "정규화한 벡터"를 세어도 초록이면 TC-5.7.1이 틀렸다(`normalized_embeddings`가 비어 있어야 한다).
- 모델의 이름이 `muq-mulan`이어도 초록이면 TC-5.7.3이 틀렸다.
- 구간이 곡 전체를 빈틈없이 덮어도, 모든 구간의 길이가 같아도, 모든 구간에 라벨이 있어도 초록이면 TC-5.7.3이 틀렸다.
- 모든 구간의 벡터가 같아도 초록이면 TC-5.7.3이 틀렸다.
- 음원이 저장소에 없는데 적재되어도 초록이면 TC-5.7.4가 틀렸다.

## 검증 절차

1. 위 AC 커맨드를 실행한다.
2. 아키텍처 체크리스트를 확인한다:
   - `docs/ARCHITECTURE.md` 8절의 코드 구조와 의존 방향을 따르는가?
   - `docs/ADR.md`의 기술 스택을 벗어나지 않았는가?
   - `docs/DEVELOPMENT.md`의 "반드시 지킬 규칙"을 위반하지 않았는가?
3. 결과에 따라 `phases/5-music-bundle/index.json`의 해당 step을 업데이트한다:
   - 성공 → `"status": "completed"`, `"summary": "산출물 한 줄 요약"` (스크립트의 인자, 구간의 수와 나누는 방법, 라벨이 있는 구간, 시드를 정한 방법, zip 안의 파일 이름을 적는다)
   - 수정 3회 시도 후에도 실패 → `"status": "error"`, `"error_message": "구체적 에러 내용"`
   - 사용자 개입 필요 (API 키, 외부 인증, 수동 설정 등) → `"status": "blocked"`, `"blocked_reason": "구체적 사유"` 후 즉시 중단

## 금지사항

- 음원 파일이나 만든 zip을 레포에 넣지 마라. 이유: 음원은 R2에 있고, zip은 사람이 `samples/`에 만든다(E5 문서의 "범위 밖").
- 스크립트에서 R2에 접속하거나 음원을 올리지 마라. 이유: 백엔드는 버킷에 쓰지 않는다(ADR-062).
- 스크립트에서 서버에 묶음을 올리지 마라. 이유: 올리는 일은 사람이 관리자 쿠키로 한다.
- 예시 책 묶음을 만드는 스크립트(`scripts/make_sample_bundles.py`)가 내는 바이트를 바꾸지 마라. 이유: Epic 3의 테스트가 그 결과에 기대고 있다.
- README를 고치지 마라. 이유: 다음 step의 일이다.
- 실제 Cloudflare 계정 ID, R2 토큰의 값을 코드, 테스트, 주석, `index.json`의 summary에 적지 마라. 예시에는 `0123456789abcdef0123456789abcdef`를 쓴다. 이유: 이 레포는 공개다.
- 테스트에서 R2나 다른 네트워크에 요청하지 마라. 이유: 검사는 토큰이 없는 CI에서 돈다(ADR-064).
- 테스트를 구현에 맞춰 느슨하게 고치지 마라(예: "오류 하나"를 "오류가 하나 이상"으로). 이유: testcase.md의 합격 기준이 기준이다. 합격 기준과 규격이 서로 어긋나 보이면 `blocked`로 적고 멈춘다.
- 기존 테스트를 깨뜨리지 마라
- `MANUAL.md`의 항목을 체크하지 마라. 이유: 그 항목은 사람이 직접 본 것만 체크한다.
