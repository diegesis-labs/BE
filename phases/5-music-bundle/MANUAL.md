# Epic 5 — 사람이 확인하는 점검표

> **에이전트에게 시키지 마라.** 여기 있는 것은 사람이 직접 보고 체크한다.
> 근거는 `docs/backlog/epic-5/testcase.md`의 `manual` 항목(TC-5.6.14)이다.
> 전부 체크되기 전까지 `execute.py`는 종료 코드 5로 끝난다 — 정상이다.
>
> 모든 step과 리뷰가 끝나 `scripts/harness-run.sh 5-music-bundle`이 종료 코드 5로 끝난 뒤에 한다. 이 worktree에서 compose로 띄운 서버에 예시 음악 묶음을 올리고, Postman으로 이 Epic의 네 경로에 정상 요청과 예외 요청을 보내며, 받은 서명된 주소로 실제 R2에 요청한다. 운영에서 확인하는 TC-5.6.15와 TC-5.6.16은 여기에 없으며 PR을 `main`에 합친 뒤에 확인한다. 프론트엔드 화면에서의 재생(TC-5.6.17)도 여기에 없다.

## 점검을 준비하는 순서

이 worktree의 최상위 폴더에서 아래 순서대로 한다. Google 로그인은 쓰지 않으며, 로그인 상태는 4번에서 데이터베이스에 직접 만든다.

**1. R2의 값과 버킷.** 이 점검은 자동 테스트와 달리 실제 R2에 요청한다. 아래가 준비되어 있어야 한다(`docs/INFRA.md` 3.3절).


| 준비할 것                                                                                                   | 확인하는 방법                                                                   |
| ------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------- |
| 이 worktree의 `.env.local`에 `R2_ACCOUNT_ID`, `R2_BUCKET`, `R2_ACCESS_KEY_ID`, `R2_SECRET_ACCESS_KEY`가 있다. | 값은 백엔드용 읽기 전용 토큰의 것이다. `.env.local`이 메인 체크아웃에만 있으면 2번의 명령에 그 파일의 경로를 넘긴다. |
| 버킷에 `audio/sample_moonlight_sonata.mp3`가 있다.                                                            | Cloudflare 콘솔의 버킷 화면에서 본다.                                                |
| 버킷에 `audio/no_such_audio.mp3`가 **없다**.                                                                  | 위와 같다. U1이 이 이름을 쓴다.                                                      |
| 버킷의 CORS 규칙이 `http://localhost:5173`을 허용한다.                                                             | 콘솔의 버킷 설정에서 본다. S1이 확인한다.                                                 |


이 값들을 이 파일, 컬렉션, 커밋, PR에 적지 않는다. 계정 ID도 적지 않는다(이 레포는 공개다).

**2. 서버.** Docker Desktop을 켜 두고 데이터베이스, 마이그레이션, 서버를 띄운다. `.env.local`을 넘겨야 R2의 값이 서버에 들어간다. 다른 worktree의 서버가 8080이나 5432 포트를 쓰고 있으면 그 서버를 내리거나, README의 "포트가 이미 쓰이고 있을 때"처럼 포트를 바꿔 띄운다. 포트를 바꾸면 컬렉션의 `base_url`도 바꾼다.

```bash
docker compose --env-file .env.local up --build -d --wait
```

`.env.local`의 `FRONTEND_URL`은 `http://localhost:5173`이어야 한다(기본값과 같다). 다르면 아래 표의 `Origin`을 그 값으로 바꿔 읽는다.

아래 표의 기대는 곡이 하나도 없는 데이터베이스에서 시작한 값이다. 이 worktree에서 전에 서버를 띄워 음악을 올린 적이 있으면, 띄우기 전에 아래 명령으로 이 worktree의 데이터를 지운다. 되돌릴 수 없지만 이 worktree의 데이터베이스만 지운다. R2의 음원은 지워지지 않는다.

```bash
docker compose down -v
```

**3. 예시 묶음 셋.** 예시 음악 묶음을 만들고(README의 예시 음악 묶음 절), 그것에서 음원 파일 이름만 저장소에 없는 이름으로 바꾼 묶음과 `license`만 라이선스 목록에 없는 값으로 바꾼 묶음을 하나씩 더 만든다. `samples/`는 git에 올리지 않는다.

```bash
uv run python scripts/make_sample_music_bundle.py

uv run python - <<'PY'
import zipfile

src = "samples/sample-music.zip"
# (만들 파일, tracks.jsonl에서 바꿀 글자, 바꿔 넣을 글자)
variants = [
    ("samples/sample-music-missing-audio.zip", b"sample_moonlight_sonata.mp3", b"no_such_audio.mp3"),
    ("samples/sample-music-bad-license.zip", b'"license":"CC-PDM-1.0"', b'"license":"Public Domain"'),
]
for dst, old, new in variants:
    with zipfile.ZipFile(src) as zin, zipfile.ZipFile(dst, "w", zipfile.ZIP_DEFLATED) as zout:
        for item in zin.infolist():
            data = zin.read(item)
            if item.filename == "tracks.jsonl":
                assert old in data, old
                data = data.replace(old, new)
            zout.writestr(item.filename, data)
    print("만들었다:", dst)
PY
```

**4. 점검용 로그인 상태.** 아래 명령으로 세 사람의 로그인 상태를 만든다. 다시 실행해도 된다. 이 쿠키 값은 이 worktree의 로컬 데이터베이스에서만 통한다. 운영의 데이터베이스에서는 실행하지 않는다.


| 사람          | 이메일                           | 허용 목록의 역할 | 쿠키 값                    |
| ----------- | ----------------------------- | --------- | ----------------------- |
| 관리자         | `manual-admin@example.com`    | `admin`   | `manual-admin-token`    |
| 일반 사용자      | `manual-reader@example.com`   | `user`    | `manual-reader-token`   |
| 허용 목록 밖의 사람 | `manual-outsider@example.com` | 없음        | `manual-outsider-token` |


```bash
docker compose exec -T db psql -U diegesis -d diegesis -v ON_ERROR_STOP=1 <<'SQL'
-- 허용 목록. 허용 목록 밖의 사람은 넣지 않는다.
INSERT INTO allowed_emails (email, role)
VALUES ('manual-admin@example.com', 'admin'),
       ('manual-reader@example.com', 'user')
ON CONFLICT (email) DO NOTHING;

INSERT INTO users (email, google_sub)
VALUES ('manual-admin@example.com', 'manual-admin'),
       ('manual-reader@example.com', 'manual-reader'),
       ('manual-outsider@example.com', 'manual-outsider')
ON CONFLICT (email) DO NOTHING;

-- 로그인 상태에는 쿠키 값의 SHA-256(16진수 소문자)을 저장한다(app/core/security.py의 hash_token).
-- 허용 목록에 넣은 문장과 다른 트랜잭션이어야 관문을 통과한다(API.md 2.2절).
INSERT INTO login_sessions (token_hash, user_id, expires_at)
SELECT encode(sha256(convert_to(t.token, 'UTF8')), 'hex'), u.id, now() + interval '1 day'
FROM (VALUES ('manual-admin@example.com', 'manual-admin-token'),
             ('manual-reader@example.com', 'manual-reader-token'),
             ('manual-outsider@example.com', 'manual-outsider-token')) AS t (email, token)
JOIN users u ON u.email = t.email
ON CONFLICT (token_hash) DO UPDATE SET expires_at = EXCLUDED.expires_at;
SQL
```

출력의 마지막 줄이 `INSERT 0 3`이면 된다. 로그인 상태는 하루 뒤에 만료된다. 만료되면 이 명령을 다시 실행한다.

**5. Postman.** 데스크톱 앱에서 한다. `Origin`과 `Range` 헤더를 직접 붙여야 하기 때문이다. 이 폴더의 `manual.postman_collection.json`을 가져온다(Import).

컬렉션에는 아래 표의 요청(U, T, E, G, S)이 표의 번호대로 폴더별로 들어 있다. 요청마다 표의 "쿠키"와 `Origin`에 맞는 헤더가 이미 붙어 있고, 요청의 이름 끝은 기대하는 상태 코드다. 응답을 판정하는 스크립트는 넣지 않았으므로, 응답은 사람이 표의 "기대"와 대조한다. T7에만 스크립트가 있으며, 받은 `audio_url`을 변수에 담기만 한다. 이 컬렉션은 이 점검표의 표에서 만든 것이므로, 표를 고치면 컬렉션도 함께 고친다.


| 변수                   | 값                                                 |
| -------------------- | ------------------------------------------------- |
| `base_url`           | `http://localhost:8080`                           |
| `admin`              | `manual-admin-token`                              |
| `reader`             | `manual-reader-token`                             |
| `outsider`           | `manual-outsider-token`                           |
| `audio_url`          | 비어 있다. T7을 보내면 채워진다.                              |
| `audio_url_tampered` | 비어 있다. T7을 보내면 채워진다. `audio_url`에서 서명(`X-Amz-Signature`)의 첫 글자를 바꾼 값이다. |


업로드는 `samples/` 아래의 zip을 상대 경로로 보낸다. Postman 설정(Settings → General)의 Working directory를 이 worktree의 최상위 폴더로 바꾸면 그대로 보낼 수 있다. 바꾸지 않으려면 업로드 요청의 Body에서 `file`의 파일을 직접 고른다.

시작하기 전에 Postman의 Cookies 창에서 `localhost`에 저장된 쿠키가 없는지 확인하고, 있으면 지운다. Postman이 저장된 쿠키를 요청에 붙이면 쿠키가 없어야 하는 요청이 쿠키를 갖고 가기 때문이다.

## 표를 읽는 법

"요청" 칸의 경로 앞에 `{{base_url}}`을 붙인다. "쿠키" 칸은 `Cookie` 헤더에 넣을 값이다. 변수 이름이면 `diegesis_session={{변수}}`를 넣고, `unknown-token`은 `diegesis_session=unknown-token`을 글자 그대로 넣으며, "없음"이면 `Cookie` 헤더를 넣지 않는다.

"기대" 칸의 오류는 상태 코드와 본문의 `code`를 보고, `400`은 `detail`의 첫 항목의 `field`도 본다. 오류의 `message`와 `reason`의 문구는 보지 않으며, `reason`에 적힌 값이 들어 있는지만 본다(testcase.md의 "이 Epic에서 판정하지 않는 것"). "필드는 ~뿐이다"는 응답의 JSON에 적힌 필드만 있고 다른 필드가 없다는 뜻이다.

예시 묶음의 구간의 수와 위치는 스크립트가 정한다. 그래서 표는 숫자 대신 서로 같아야 하는 값끼리 맞는지를 본다.

## 음악 묶음의 적재 (TC-5.6.14)

아래 요청을 표의 순서대로 보낸다. **순서가 중요하다.** U1은 곡이 아직 없을 때 보내야 "음원이 저장소에 없다"는 오류가 나온다. U2와 U3은 1초 넘게 띄워 보낸다. 응답의 시각은 초 단위이므로, 같은 초에 올리면 T1에서 두 시각의 앞뒤를 볼 수 없다.


| 항목      | 값                                                                         |
| ------- | ------------------------------------------------------------------------- |
| 요청      | `POST {{base_url}}/api/admin/bundles`                                     |
| Headers | `Cookie`: `diegesis_session={{admin}}`, `Origin`: `http://localhost:5173` |
| Body    | form-data. 키는 `file`이고 종류는 File이며, 값으로 아래 표의 파일을 고른다.                     |



| 순서  | 파일                                       | 기대하는 응답                                                                                                                                                                                                                                                                                                                                            |
| --- | ---------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| U1  | `samples/sample-music-missing-audio.zip` | `422` `BUNDLE_INVALID`. `detail`은 항목 하나이고 `file`이 `tracks.jsonl`, `line_no`가 `1`이며, `reason`에 `no_such_audio.mp3`가 있다. 음원이 저장소에 없는 묶음이다.                                                                                                                                                                                                           |
| U2  | `samples/sample-music.zip`               | `200`. 필드는 `bundle_type`, `music`, `ignored_fields`, `normalized_embeddings`뿐이다(`book`이 없다). `bundle_type`은 `music`이다. `music`의 `track_count`는 `1`, `new_track_count`는 `1`, `tracks`는 `[{"id": "sample_moonlight_sonata", "version_no": 1}]`이다. `segment_count`는 여덟 이상이며, 그 값을 아래 "관찰한 값"에 적는다. `ignored_fields`와 `normalized_embeddings`는 `[]`이다. |
| U3  | `samples/sample-music.zip`               | `200`. `tracks`의 `version_no`가 `2`이고 `new_track_count`가 `0`이다. `track_count`와 `segment_count`는 U2와 같다.                                                                                                                                                                                                                                             |
| U4  | `samples/sample-music-missing-audio.zip` | `422` `BUNDLE_INVALID`. `detail`의 항목이 `tracks.jsonl`의 `line_no` `1`을 가리키고, `reason`에 `sample_moonlight_sonata.mp3`가 있다. 이미 적재된 곡의 음원 파일 이름을 바꾼 묶음이다.                                                                                                                                                                                               |
| U5  | `samples/sample-music-bad-license.zip` | `422` `BUNDLE_INVALID`. `detail`은 항목 하나이고 `file`이 `tracks.jsonl`, `line_no`가 `1`이며, `reason`에 `license`와 `Public Domain`이 있다. `license`가 라이선스 목록(AI_CONTRACT.md 3.2절)에 없는 묶음이다. 그 뒤 T1의 `version_count`가 그대로 `2`다. |


- [x] U1~U4의 응답이 표의 "기대하는 응답"과 모두 같다(음악 묶음의 적재, TC-5.6.14).
  - 테스트로 덮을 수 없는 이유: 자동 테스트는 음원 저장소를 가짜로 바꿔 돌린다. compose로 빌드한 서버가 실제 R2의 키 목록을 받아 음원이 있는지 확인하는 것은 R2의 토큰이 있는 사람만 볼 수 있다.
  - 관찰한 값:
    - 체크한 날짜: 2026-12-7
    - U2의 `segment_count`: 10
    - 표와 다른 응답(번호, 실제 상태 코드와 본문. 없으면 "없음"):

- [ ] U5의 응답이 표의 "기대하는 응답"과 같다(라이선스 목록에 없는 `license`, ADR-067).
  - 테스트로 덮을 수 없는 이유: 자동 테스트는 테스트용 데이터베이스와 가짜 음원 저장소로 돈다. compose로 빌드한 서버가 고친 마이그레이션의 제약과 검증으로 이 묶음을 `422`로 거부하고 곡을 바꾸지 않는 것은 사람이 Postman으로 직접 보기로 했다.
  - 관찰한 값:
    - 체크한 날짜:
    - 표와 다른 응답(실제 상태 코드와 본문. 없으면 "없음"):

## 관리자용 세 경로 (TC-5.6.14)

**정상 요청**


| 번호  | 요청                                                     | 쿠키      | 기대                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                            |
| --- | ------------------------------------------------------ | ------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| T1  | `/api/admin/tracks`                                    | `admin` | `200`. `total_count`는 `1`이고 `tracks`는 한 곡이다. 항목의 필드는 `id`, `title`, `artist`, `duration_ms`, `license`, `is_excluded`, `current_version_no`, `version_count`, `segment_count`, `created_at`, `updated_at`뿐이다(`attribution`과 `audio_url`이 없다). `id`는 `sample_moonlight_sonata`, `artist`는 `Ludwig van Beethoven`, `duration_ms`는 `335539`, `license`는 `CC-PDM-1.0`, `is_excluded`는 `false`다. `current_version_no`와 `version_count`는 `2`이고, `segment_count`는 U2의 `segment_count`와 같다. 시각은 `2026-12-05T05:12:33Z`처럼 초까지만 있고 `Z`로 끝나며, `updated_at`이 `created_at`보다 늦다.                                                                        |
| T2  | `/api/admin/tracks?sort=recent&limit=1&offset=0`       | `admin` | `200`. `total_count`는 `1`이고 곡이 하나다.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                           |
| T3  | `/api/admin/tracks?q=MOONLIGHT`                        | `admin` | `200`. `total_count`는 `1`이다. 제목에 든 말을 대소문자를 가리지 않고 찾는다.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                       |
| T4  | `/api/admin/tracks?q=sample_moon`                      | `admin` | `200`. `total_count`는 `1`이다. 곡 ID가 이 말로 시작한다.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                 |
| T5  | `/api/admin/tracks?q=zzz`                              | `admin` | `200`. `total_count`는 `0`이고 `tracks`는 `[]`이다.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                 |
| T6  | `/api/admin/tracks?offset=5`                           | `admin` | `200`. `total_count`는 `1`이고 `tracks`는 `[]`이다.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                 |
| T7  | `/api/admin/tracks/sample_moonlight_sonata`            | `admin` | `200`. 필드는 `id`, `title`, `artist`, `duration_ms`, `license`, `attribution`, `storage_key`, `is_excluded`, `audio_url`, `audio_url_expires_at`, `created_at`, `updated_at`, `versions`뿐이다. `storage_key`는 `audio/sample_moonlight_sonata.mp3`다. `attribution`에 `Paul Pitman`과 `Musopen`이 있다. `audio_url`은 `https://`로 시작하고, 호스트가 `.r2.cloudflarestorage.com`으로 끝나며, 경로가 `/diegesis-music/audio/sample_moonlight_sonata.mp3`이고, 쿼리에 `X-Amz-Signature`가 있다. `audio_url_expires_at`은 지금부터 한 시간쯤 뒤다(`AUDIO_URL_TTL_SECONDS`를 바꾸지 않았을 때). `versions`는 (`version_no` 2, `is_current` `true`), (1, `false`)의 순서이고, 두 버전의 `segment_count`가 U2의 값과 같다. |
| T8  | `/api/admin/tracks/sample_moonlight_sonata/versions/2` | `admin` | `200`. 필드는 `track_id`, `version_no`, `is_current`, `created_at`, `segment_count`, `embedding_models`, `segments`뿐이다. `is_current`는 `true`다. `embedding_models`는 `test-random`(`dim` 512) 하나이고 그 `segment_count`가 버전의 `segment_count`와 같다. `segments`의 길이가 `segment_count`와 같고 여덟 개 이상이며, `start_ms`의 오름차순이다. 구간마다 필드는 `id`, `start_ms`, `end_ms`, `valence`, `arousal`, `tags`, `gems`, `embedding_models`뿐이고, `embedding_models`는 `["test-random"]`이다. 평가 라벨 네 필드가 모두 `null`인 구간과 값이 있는 구간이 각각 하나 이상 있다. 응답에 벡터의 값(숫자 512개의 목록)이 없다.                                                                                                         |
| T9  | `/api/admin/tracks/sample_moonlight_sonata/versions/1` | `admin` | `200`. `is_current`는 `false`다. 같은 묶음을 두 번 올렸으므로 구간은 T8과 같다.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                   |


- [x] T1~T9의 응답이 표의 "기대"와 모두 같다(조회 정상 요청, TC-5.6.14).
  - 테스트로 덮을 수 없는 이유: 자동 테스트는 테스트 안에서 만든 곡으로 앱을 프로세스 안에서 부르고, 서명된 주소는 가짜가 만든다. compose로 빌드한 서버가 실제 R2의 값으로 만든 주소의 모양은 사람이 Postman으로 직접 보기로 했다.
  - 관찰한 값:
    - 체크한 날짜: 2026-12-7
    - 표와 다른 응답(번호, 실제 상태 코드와 본문. 없으면 "없음"):

**없는 대상과 잘못된 값**


| 번호  | 요청                                                       | 쿠키      | 기대                                                 |
| --- | -------------------------------------------------------- | ------- | -------------------------------------------------- |
| E1  | `/api/admin/tracks/no_such_track`                        | `admin` | `404` `NOT_FOUND`                                  |
| E2  | `/api/admin/tracks/Sample%20Track`                       | `admin` | `404` `NOT_FOUND`. 곡 ID의 형식은 검사하지 않으므로 `400`이 아니다. |
| E3  | `/api/admin/tracks/no_such_track/versions/1`             | `admin` | `404` `NOT_FOUND`                                  |
| E4  | `/api/admin/tracks/sample_moonlight_sonata/versions/3`   | `admin` | `404` `NOT_FOUND`                                  |
| E5  | `/api/admin/tracks/sample_moonlight_sonata/versions/0`   | `admin` | `404` `NOT_FOUND`                                  |
| E6  | `/api/admin/tracks/sample_moonlight_sonata/versions/-1`  | `admin` | `404` `NOT_FOUND`                                  |
| E7  | `/api/admin/tracks/sample_moonlight_sonata/versions/abc` | `admin` | `400` `VALIDATION_ERROR`. `field`는 `version_no`다.  |
| E8  | `/api/admin/tracks/sample_moonlight_sonata/versions/+1`  | `admin` | `400` `VALIDATION_ERROR`. `field`는 `version_no`다.  |
| E9  | `/api/admin/tracks/sample_moonlight_sonata/versions/1.0` | `admin` | `400` `VALIDATION_ERROR`. `field`는 `version_no`다.  |
| E10 | `/api/admin/tracks?limit=0`                              | `admin` | `400` `VALIDATION_ERROR`. `field`는 `limit`이다.      |
| E11 | `/api/admin/tracks?limit=201`                            | `admin` | `400` `VALIDATION_ERROR`. `field`는 `limit`이다.      |
| E12 | `/api/admin/tracks?offset=-1`                            | `admin` | `400` `VALIDATION_ERROR`. `field`는 `offset`이다.     |
| E13 | `/api/admin/tracks?sort=name`                            | `admin` | `400` `VALIDATION_ERROR`. `field`는 `sort`다.        |
| E14 | `/api/admin/tracks?q=aaa…a` (`a`가 101개)                  | `admin` | `400` `VALIDATION_ERROR`. `field`는 `q`다.           |


- [x] E1~E14의 응답이 표의 "기대"와 모두 같다(조회 예외 요청, TC-5.6.14).
  - 테스트로 덮을 수 없는 이유: 위와 같다. 실제로 띄운 서버에서 없는 대상과 잘못된 값의 응답을 사람이 직접 본다.
  - 관찰한 값:
    - 체크한 날짜: 2026-12-7
    - 표와 다른 응답(번호, 실제 상태 코드와 본문. 없으면 "없음"):

## 로그인과 권한 (TC-5.6.14)

G8~G10은 묶음을 올리는 요청이다. Body는 위의 업로드와 같고 파일은 `samples/sample-music.zip`이다. 세 요청 모두 거절되므로 곡의 버전이 늘지 않는다. 끝난 뒤 T1을 다시 보내 `version_count`가 그대로 `2`인지 본다.


| 번호  | 요청                                                           | 쿠키              | `Origin`                | 기대                                             |
| --- | ------------------------------------------------------------ | --------------- | ----------------------- | ---------------------------------------------- |
| G1  | `GET /api/admin/tracks`                                      | 없음              | 없음                      | `401` `NOT_AUTHENTICATED`                      |
| G2  | `GET /api/admin/tracks`                                      | `unknown-token` | 없음                      | `401` `NOT_AUTHENTICATED`                      |
| G3  | `GET /api/admin/tracks`                                      | `outsider`      | 없음                      | `403` `NOT_ALLOWED`                            |
| G4  | `GET /api/admin/tracks`                                      | `reader`        | 없음                      | `403` `ADMIN_ONLY`                             |
| G5  | `GET /api/admin/tracks/no_such_track`                        | `reader`        | 없음                      | `403` `ADMIN_ONLY`. 관문이 조회보다 먼저이므로 `404`가 아니다. |
| G6  | `GET /api/admin/tracks/sample_moonlight_sonata/versions/abc` | `reader`        | 없음                      | `403` `ADMIN_ONLY`. 관문이 번호의 검사보다 먼저다.          |
| G7  | `GET /api/admin/tracks?limit=0`                              | `reader`        | 없음                      | `403` `ADMIN_ONLY`. 관문이 쿼리의 검사보다 먼저다.          |
| G8  | `POST /api/admin/bundles`                                    | `reader`        | `http://localhost:5173` | `403` `ADMIN_ONLY`                             |
| G9  | `POST /api/admin/bundles`                                    | `admin`         | `https://evil.example`  | `403` `ORIGIN_MISMATCH`                        |
| G10 | `POST /api/admin/bundles`                                    | 없음              | `http://localhost:5173` | `401` `NOT_AUTHENTICATED`                      |


- [x] G1~G10의 응답이 표의 "기대"와 모두 같고, 끝난 뒤 T1의 `version_count`가 `2`다(로그인과 권한, TC-5.6.14).
  - 테스트로 덮을 수 없는 이유: 자동 테스트는 관문을 앱 안에서 부른다. 실제로 띄운 서버에서 쿠키가 없거나, 모르는 값이거나, 허용 목록 밖이거나, 역할이 `user`이거나, 출처가 다른 요청의 응답을 사람이 Postman으로 직접 보기로 했다.
  - 관찰한 값:
    - 체크한 날짜: 2026-12-7
    - 표와 다른 응답(번호, 실제 상태 코드와 본문. 없으면 "없음"):

## 서명된 주소로 음원 받기 (TC-5.6.14)

T7을 먼저 보내 `audio_url`을 변수에 담는다. 그다음 아래 요청을 보낸다. 세 요청 모두 `GET`이고 `Range: bytes=0-1023` 헤더를 붙이며, 쿠키는 붙이지 않는다. 받는 곳은 백엔드가 아니라 R2다. 주소는 한 시간 뒤에 만료되므로, S1이 `403`이면 T7을 다시 보내고 한다.


| 번호  | 주소                       | `Origin`                | 기대                                                                                                                              |
| --- | ------------------------ | ----------------------- | ------------------------------------------------------------------------------------------------------------------------------- |
| S1  | `{{audio_url}}`          | `http://localhost:5173` | `206`. 응답 헤더의 `Content-Range`가 `bytes 0-1023/`으로 시작하고, `Access-Control-Allow-Origin`이 `http://localhost:5173`이다. 본문은 1,024바이트다. |
| S2  | `{{audio_url}}`          | `https://evil.example`  | `206`. 응답 헤더에 `Access-Control-Allow-Origin`이 없다. 허용하지 않은 출처다.                                                                   |
| S3  | `{{audio_url_tampered}}` | `http://localhost:5173` | `403`. 서명(`X-Amz-Signature`)의 첫 글자를 바꾼 주소다. 음원이 내려오지 않는다.                                                                                        |


Postman이 주소의 쿼리를 다시 인코딩해 S1이 `403`이면, T7의 응답에서 `audio_url`을 복사해 아래 명령으로 대신 확인한다. 출력의 첫 줄(상태)과 `content-range`, `access-control-allow-origin` 헤더를 본다. 복사한 주소를 이 파일이나 다른 곳에 붙여 두지 않는다.

```bash
curl -s -o /dev/null -D - -H 'Range: bytes=0-1023' -H 'Origin: http://localhost:5173' '<T7의 audio_url>'
```

- [x] S1~S3의 응답이 표의 "기대"와 모두 같다(서명된 주소, TC-5.6.14).
  - 테스트로 덮을 수 없는 이유: 서명을 확인하고 Range 요청과 CORS 헤더에 답하는 것은 백엔드가 아니라 실제 R2다. 자동 테스트는 R2에 요청하지 않으며, 버킷의 CORS 규칙은 Cloudflare 콘솔에 있다.
  - 관찰한 값:
    - 체크한 날짜: 2026-12-7
    - S1의 `Content-Range`: bytes 0-1023/10741745
    - S1의 `Access-Control-Allow-Origin`: 없다.
    - S3의 상태 코드: 400.
    - 표와 다른 응답(번호, 실제 상태 코드와 본문. 없으면 "없음"): 403이 아니라 400을 응답한다. 응답 바디:
      ```xml
      <?xml version="1.0" encoding="UTF-8"?>
      <Error>
          <Code>InvalidArgument</Code>
          <Message>Credential access key has length 31, should be 32</Message>
      </Error>
      ```

## 점검을 끝낸 뒤

서버를 내린다. 데이터베이스의 데이터는 남는다. 데이터까지 지우려면 `docker compose down -v`를 쓴다. 이 명령은 이 worktree의 데이터베이스만 지우며, R2의 음원은 그대로다.

```bash
docker compose down
```

표와 다른 응답이 있으면 그 항목을 체크하지 않고, "표와 다른 응답"에 적은 뒤 원인을 고친다. 코드를 고치면 다음 실행에서 리뷰가 다시 뜬다. 관찰한 값에 서명된 주소나 R2의 값을 적지 않는다.

다섯 항목을 모두 체크했으면 `scripts/harness-run.sh 5-music-bundle`을 다시 돌린다. 마지막 리뷰 뒤로 `phases/` 밖의 코드가 바뀌지 않았으면 리뷰를 다시 띄우지 않고 종료 코드 0으로 끝난다.