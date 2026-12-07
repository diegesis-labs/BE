# 5-music-bundle 리뷰 처분 — 5차

> `review-5.md`의 결함 2건(critical 0 · major 0 · minor 2)에 대한 처분. 2026-12-07.
> 고친 것 2건, 기각 0건, 사람 판단 필요 0건.

## 고쳤다

| ID | 심각도 | 처분 | 커밋 |
|---|---|---|---|
| COR-1 | minor | `_create_client`의 `except (BotoCoreError, ValueError)`를 `except Exception`으로 넓히고 docstring을 맞췄다. 메시지는 그대로 예외의 종류만 담는다. `tests/adapters/test_storage.py::test_broken_aws_config_file_makes_storage_that_always_fails`(깨진 설정 파일 두 가지) | `d7b3930` `81922be` |
| BEH-1 | minor | `manual.postman_collection.json` 1270행 S3의 설명을 "서명(`X-Amz-Signature`)의 첫 글자를 바꾼 주소다"로 고쳤다. 스크립트(432행)와 MANUAL 115·243행은 그대로다 | `5b7ea5d` |

### COR-1 상세

- **재현**: 리포트의 진술대로였다. 레포 밖(`/tmp/claude-review-fix-5mb-r5/repro.py`)에서 레포의 `.venv` Python으로 실제 `R2ObjectStorage`를 만들었다. 계정 ID는 예시 값이고 키는 가짜다. `AWS_CONFIG_FILE`이 `[default]` 아래 `s3 =`인 파일이면 `AttributeError: 'str' object has no attribute 'copy'`, `s3 = foo`이면 `… has no attribute 'get'`이었다. 두 예외의 MRO에 `BotoCoreError`도 `ValueError`도 없다. 설정 파일이 없으면 만들어졌다.
- **재현 테스트**: 가짜 예외를 넣지 않고, boto3가 실제로 읽는 설정 파일을 `tmp_path`에 깨진 내용으로 만든다. `object_storage_from_settings`가 `UnusableObjectStorage`를 돌려주는지, 두 메서드가 `ObjectStorageError`를 던지는지, ERROR 로그 두 줄과 두 예외의 메시지에 `AttributeError`가 있고 `R2_ACCOUNT_ID`와 "비어 있"이 없는지, 계정 ID·액세스 키 ID·비밀값이 로그와 메시지에 없는지 본다. 기존 3·4차 테스트와 같은 꼴이다.
- **RED**: `d7b3930`에서 두 경우 모두 테스트의 `object_storage_from_settings(get_settings())` 줄에서 `app/adapters/storage.py:101`의 `AttributeError`가 새어 빨갰다. import 오류가 아니라 리포트가 말한 그 경로다.
- **`except Exception`으로 한 이유**: 리포트의 해결 제안이다. 4차 TST-2의 처분에서 `ValueError`를 남긴 것과 같은 이유로, 클라이언트를 만드는 일이 어떤 예외로 실패해도 음원을 쓰지 않는 경로가 `500`이 되면 안 된다(ADR-064, `object_storage_from_settings`의 docstring). 같은 꼴의 방어가 `app/adapters/bundle.py:78`에 있다. ruff의 `select`에 `BLE`가 없어 `# noqa`는 달지 않았다.
- **메시지의 값**: 원래 예외의 메시지는 넣지 않으므로, 넓힌 가지에서도 설정값이 메시지와 로그에 들어가지 않는다. 4차 TST-2 테스트(`{exc}`를 넣는 돌연변이를 잡는 테스트)는 그대로 초록이다.

## 기각했다

없음

## 사람 판단 필요

없음

## 커밋

`d7b3930` RED(COR-1) · `81922be` 코드(COR-1) · `5b7ea5d` 문서(BEH-1)

## 검증

`scripts/check.sh --all`을 `5b7ea5d`에서 돌렸다(155초).

| 명령 | 결과 |
|---|---|
| `ruff check` | exit 0 |
| `ruff format --check` | exit 0 — 200파일 |
| `pyright` | exit 0 — 오류 0, 경고 0 |
| `pytest` | exit 0 — 3612개 통과, 건너뜀 0 (처분 전 3610개). 경고 1개(starlette의 httpx DeprecationWarning). testcontainers로 띄운 PostgreSQL+pgvector의 통합 테스트를 포함한다 |

- **돌연변이 반증**: 없음. 코드 결함이라 RED 커밋(`d7b3930`)이 옛 코드에서 빨간 것을 보인다.
- **실행으로 확인한 것**:
  - COR-1, 경로 수준: `.git` 없이 복사한 `/tmp/claude-review-fix-5mb-r5/copy.Y9Ge/`에서 `tests/admin/test_tracks_router.py`에 임시 테스트를 붙였다. `create_app()`에 로그인 상태와 곡 저장소의 가짜만 끼우고 음원 저장소는 실제 `object_storage_from_settings`로 둔 채, 깨진 설정 파일(`s3 =`, `s3 = foo`)에서 `GET /api/admin/tracks`를 두 번 불렀다. 고친 코드는 두 경우 모두 `[200, 200]`, 옛 `storage.py`(`git show HEAD:…`)를 넣으면 `[500, 500]`이었다. 원본 레포에는 이 테스트를 넣지 않았다.
  - BEH-1: 컬렉션 JSON이 파싱된다. 432행의 정규식을 node로 `X-Amz-Signature=a1b2c3`에 걸면 `01b2c3`이 되어, 첫 글자가 바뀐다. 컬렉션의 문구를 읽는 테스트는 없다(`tests`, `scripts`에서 `postman_collection` 0건).

## 새로 발견한 것

- 없음
- 전례: 이번 라운드의 결함은 둘 다 minor라 `.claude/skills/phase-review/references/dimensions.md`에 더하지 않았다.

<!-- disposition: fixed=2 rejected=0 needs-human=0 -->
