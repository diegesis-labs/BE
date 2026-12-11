---
title: CONFIGURATION(설정값 안내서)
description: 백엔드의 동작을 바꾸는 모든 설정값의 이름, 뜻, 기본값, 예시를 정리하는 문서다. 설정값을 추가하거나 바꿀 때 이 문서를 함께 고친다.
---

# 설정값 안내서

이 문서는 코드를 고치지 않고 바꿀 수 있는 설정값을 모두 모아 둔 문서입니다. 설정값에 관한 설명은 이 문서에만 적으며, 다른 문서는 이 문서를 참조합니다. 낯선 용어의 뜻은 [GLOSSARY.md](GLOSSARY.md)에 있습니다.

아래 목록은 구현 전에 작성한 초안입니다. 구현하면서 설정값이 추가되거나 이름이 바뀌면 이 문서와 `.env.example`을 함께 고쳐 주세요.

## 1. 설정값을 다루는 방식

설정값은 환경변수로 전달합니다. 환경변수는 프로그램을 실행할 때 운영체제가 프로그램에 넘겨주는 이름과 값의 쌍입니다. 로컬에서 개발할 때에는 레포 최상위 폴더의 `.env.local` 파일에 적어 두면 설정 클래스가 읽어 들입니다.

운영의 값은 레포 최상위의 `.env.prod`에 둡니다. 설정 클래스는 이 파일을 읽지 않습니다. 그 대신 `scripts/prod_env.py`가 이 파일의 값을 Secret Manager에 올리고 Cloud Run에 걸며, Cloud Run이 그 값을 서버의 환경변수로 넣습니다([ADR-034](ADR.md#adr-034-배포-구성과-운영-설정값의-관리)). 그래서 `.env.prod`가 있는 컴퓨터에서 로컬로 띄운 서버나 테스트는 운영의 값을 쓰지 않습니다. 운영의 값을 보관하고 바꾸는 방법은 [INFRA.md 3.6절](INFRA.md#36-비밀값-관리)에 있습니다.

```mermaid
flowchart LR
  L[".env.local<br/>(로컬 개발)"] --> S["설정 클래스<br/>app/core"]
  P[".env.prod<br/>(운영의 원본)"] -- "scripts/prod_env.py" --> SM[("Secret Manager")]
  SM --> V["환경변수<br/>(Cloud Run)"]
  V --> S
  S --> C["나머지 코드"]
```

구현할 때에는 다음 규칙을 지킵니다.

- 모든 설정값은 `app/core`에 있는 설정 클래스 하나에 모읍니다. 이 클래스는 pydantic-settings로 만들며, 값의 타입과 기본값을 함께 선언합니다.
- 나머지 코드는 환경변수를 직접 읽지 않고, 반드시 이 설정 클래스를 통해서만 값을 가져옵니다. 이렇게 하면 어떤 설정값이 있는지를 한곳에서 볼 수 있고, 값이 잘못됐을 때 서버가 시작하는 순간에 바로 알 수 있습니다.
- 설정 클래스가 읽는 파일은 `.env.local` 하나입니다. `.env`와 `.env.prod`는 읽지 않습니다.
- 환경변수와 `.env.local` 파일에 같은 이름이 있으면 환경변수의 값이 우선합니다.
- 비밀값이 들어 있는 `.env.local`과 `.env.prod`는 코드 저장소에 올리지 않으며, 컨테이너 이미지에도 넣지 않습니다. 그 대신 값이 비어 있는 견본인 `.env.example`을 올립니다.
- 설정 클래스에는 코드가 실제로 읽는 값만 선언합니다. 3절의 목록 가운데 아직 읽는 코드가 없는 값은 그 값을 쓰는 기능을 만들 때 클래스에 추가합니다.
- `.env.example`에는 3절의 값이 모두 들어 있습니다. 따라서 `.env.local`에 설정 클래스에 없는 값이 있더라도 오류로 다루지 않고 무시합니다. 반면에 `.env.prod`에는 설정 클래스에 있는 이름만 둡니다(4.2절).

이 문서는 서버가 읽는 설정값만 다룹니다. `API_PORT`와 `DB_PORT`처럼 `compose.yaml`만 읽는 변수는 서버의 설정값이 아니므로 여기에 적지 않으며, 그 쓰임은 [README](../README.md)의 "로컬에서 서버 띄우기"에 있습니다.

## 2. 처음 시작할 때

견본 파일을 복사한 다음, 비어 있는 값을 채웁니다.

```bash
cp .env.example .env.local
```

docker compose로 서버와 데이터베이스를 함께 띄울 때에는 `docker compose --env-file .env.local up ...`처럼 `--env-file .env.local`을 붙입니다. compose는 이름이 `.env`인 파일만 저절로 읽기 때문입니다. 띄우는 명령은 [README](../README.md#로컬에서-서버-띄우기)에 있습니다.

이때 `.env.local`의 값 가운데 서버에 들어가는 것은 `FRONTEND_URL`, `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`, 3.4절의 두 값(`RECOMMENDATION_TOP_K`, `DEFAULT_EMBEDDING_MODEL`), 3.5절의 다섯 값(`R2_`로 시작하는 네 값과 `AUDIO_URL_TTL_SECONDS`), 3.7절의 세 값(`SPOTIFY_`로 시작하는 값)뿐입니다. compose는 `--env-file`로 받은 파일을 `compose.yaml`에 적힌 `${...}`를 채우는 데에만 읽고, `compose.yaml`은 서버의 설정값 가운데 이 값들만 그렇게 받기 때문입니다. 마이그레이션 컨테이너는 이 가운데 앞의 세 값만 받습니다. `DATABASE_URL` 같은 나머지 값은 `.env.local`에 있더라도 서버에 들어가지 않습니다. 개발자의 `.env.local`에 든 `DATABASE_URL`은 compose 밖에서 실행하는 서버를 위해 `localhost`를 가리키는데, 컨테이너 안에서 `localhost`는 그 컨테이너 자신입니다. 그래서 이 주소가 `compose.yaml`이 넣어 주는 컨테이너 안의 주소(`db` 서비스)를 덮어쓰면 서버가 데이터베이스에 닿지 못합니다.

`.env.local`이 없거나 이 값들이 비어 있어도 서버는 뜹니다. 다만 `.env.local`이 없으면 `--env-file .env.local`을 빼고 띄웁니다. compose가 그 파일을 찾지 못해 실패하기 때문입니다. 이때 `FRONTEND_URL`은 `http://localhost:5173`이 되고, Google의 두 값은 비어 있으므로 Google 로그인만 되지 않습니다. `R2_`로 시작하는 네 값도 비어 있으므로 음원을 쓰는 기능만 실패하고(3.5절), `AUDIO_URL_TTL_SECONDS`는 `3600`이 됩니다. 3.4절의 두 값은 기본값이 됩니다. `SPOTIFY_`로 시작하는 세 값도 비어 있으므로 Spotify 연결만 실패합니다(3.7절). `.env.local`의 나머지 값은 서버를 compose 밖에서 직접 실행할 때 쓰입니다.

## 3. 설정값 목록

"필수"라고 적힌 값은 기본값이 없어서, 그 이름의 변수가 아예 없으면 서버가 시작되지 않습니다. 빈 값을 받는지는 값마다 적습니다.

### 3.1 서버

| 이름 | 뜻 | 기본값 | 예시 |
| --- | --- | --- | --- |
| `PORT` | 서버가 요청을 받는 포트입니다. 프론트엔드의 개발 서버가 `8080`으로 요청을 넘기도록 설정되어 있습니다. 운영에서는 Cloud Run이 이 값을 정해서 넣으므로 `.env.prod`에 넣지 않습니다(4.2절). | `8080` | `8080` |
| `FRONTEND_URL` | 프론트엔드의 주소입니다. 로그인을 마친 사용자를 이 주소로 돌려보냅니다. 그리고 이 값 뒤에 `/api/auth/google/callback`을 붙여 Google이 로그인 결과를 돌려보낼 주소를 만듭니다. 그래서 Google 콘솔에 등록하는 돌아올 주소도 이 값을 따릅니다([INFRA.md 3.5절](INFRA.md#35-google-로그인-설정)). Spotify가 연결의 결과를 돌려보낼 주소도 이 값 뒤에 `/api/spotify/callback`을 붙여 만듭니다(3.7절). 이 값은 쿠키와 요청의 확인에도 쓰입니다. 이 값이 `https`로 시작하면 쿠키에 `Secure`를 붙이고, 상태를 바꾸는 요청은 `Origin`이 이 값과 같아야 받아들입니다([API.md 2.4절](API.md#24-상태를-바꾸는-요청의-출처-확인)). 스킴, 호스트, 포트만 적고 끝에 `/`를 붙이지 않으며, `http`는 호스트가 `localhost`나 `127.0.0.1`일 때만 쓸 수 있습니다. 출처 확인이 브라우저가 보낸 `Origin`과 이 값을 글자 그대로 비교하므로, 브라우저가 `Origin`을 적는 모양대로 스킴과 호스트를 소문자로 적고 기본 포트(`http`의 80, `https`의 443)는 적지 않습니다. 이 조건에 맞지 않으면 서버가 시작되지 않습니다([ADR-027](ADR.md#adr-027-로그인-흐름과-로그인-상태의-보안-보강)). 프론트엔드와 백엔드가 같은 주소를 쓰므로 CORS는 설정하지 않습니다. | 필수 | `http://localhost:5173` |
| `LOG_LEVEL` | 로그를 얼마나 자세히 남길지 정합니다. `DEBUG`, `INFO`, `WARNING`, `ERROR` 가운데 하나입니다. | `INFO` | `DEBUG` |

### 3.2 데이터베이스

| 이름 | 뜻 | 기본값 | 예시 |
| --- | --- | --- | --- |
| `DATABASE_URL` | PostgreSQL에 접속하는 주소입니다. 사용자 이름, 비밀번호, 주소, 데이터베이스 이름이 들어갑니다. 빈 값은 받지 않으며, 빈 값이면 서버가 시작되지 않습니다. 운영의 주소는 아래의 꼴을 따릅니다. | 필수 | `postgresql+asyncpg://diegesis:diegesis@localhost:5432/diegesis` |

운영의 `DATABASE_URL`은 Neon의 직접 연결 주소를 아래의 꼴로 바꿔 씁니다([ADR-034](ADR.md#adr-034-배포-구성과-운영-설정값의-관리)).

```
postgresql+asyncpg://<사용자>:<비밀번호>@<Neon의 직접 연결 호스트>/<데이터베이스>?ssl=require
```

Neon이 주는 연결 문자열(`neon connection-string`의 출력이나 Neon 콘솔의 연결 정보)에서 바꾸는 것은 다음과 같습니다. 사용자, 비밀번호, 호스트, 데이터베이스는 그대로 둡니다.

| Neon이 주는 것 | 바꾼 것 | 이유 |
| --- | --- | --- |
| `postgresql://`로 시작합니다. | `postgresql+asyncpg://`로 시작합니다. | 서버는 SQLAlchemy의 비동기 드라이버인 asyncpg로 접속하기 때문입니다. |
| 질의 문자열이 `?sslmode=require&channel_binding=require`입니다. | 질의 문자열이 `?ssl=require` 하나입니다. | asyncpg는 `sslmode`와 `channel_binding`을 받지 않습니다. 서버, 마이그레이션 Job, 점검 스크립트는 `ssl=require`를 보고, 시스템의 CA로 서버의 인증서와 호스트 이름을 확인하는 TLS로 접속합니다([ADR-036](ADR.md#adr-036-운영-데이터베이스에-접속하는-방법)). |
| 연결 풀러의 주소는 호스트에 `-pooler`가 붙습니다. | `-pooler`가 붙지 않은 직접 연결의 호스트를 씁니다. | 운영은 연결 풀러를 거치지 않고 직접 연결합니다. |

`scripts/prod_env.py`는 `.env.prod`의 `DATABASE_URL`이 이 꼴이 아니면 아무것도 바꾸지 않고 멈춥니다.

### 3.3 로그인

| 이름 | 뜻 | 기본값 | 예시 |
| --- | --- | --- | --- |
| `GOOGLE_CLIENT_ID` | Google 로그인을 위해 Google Cloud 콘솔에서 발급받은 클라이언트 ID입니다. 빈 값도 받으며, 빈 값으로 뜬 서버는 Google 로그인만 되지 않습니다(2절). | 필수 | `1234567890-abc.apps.googleusercontent.com` |
| `GOOGLE_CLIENT_SECRET` | 위 클라이언트 ID와 짝을 이루는 비밀값입니다. 빈 값도 받으며, 빈 값으로 뜬 서버는 Google 로그인만 되지 않습니다(2절). | 필수 | (비밀값이므로 예시를 적지 않습니다) |
| `LOGIN_SESSION_TTL_HOURS` | 로그인 상태가 유지되는 시간입니다. 로그인한 때부터 세며, 로그인 상태를 쓰는 동안에도 늘어나지 않습니다. 이 시간이 지나면 다시 로그인해야 합니다. | `336` (14일) | `720` |
| `LOGIN_COOKIE_NAME` | 로그인 상태를 식별하는 쿠키의 이름입니다. | `diegesis_session` | `diegesis_session` |

허용 목록과 관리자는 설정값이 아니라 데이터베이스의 `allowed_emails` 테이블에 있습니다. 그래서 첫 관리자도 [README](../README.md#허용-목록에-사람-넣고-빼기)의 SQL로 넣습니다([ADR-024](ADR.md#adr-024-허용-목록의-관리와-확인)).

### 3.4 선곡

| 이름 | 뜻 | 기본값 | 예시 |
| --- | --- | --- | --- |
| `RECOMMENDATION_TOP_K` | 위치 알림 응답에 담는, 벡터 검색으로 찾은 후보 구간의 최대 수입니다. 1 이상 1000 이하의 정수입니다. 후보의 선곡 기록([ADR-071](ADR.md#adr-071-읽기-상태와-선곡-기록-테이블의-제약))을 SQL 한 문장으로 저장하므로, 한 문장이 받는 매개변수의 수를 넘지 않도록 상한을 둡니다. 한 곡에서 나온 여러 구간이 후보에 함께 들어갈 수 있습니다. 지정 곡 후보는 이 수에 세지 않습니다([API.md 4.7절](API.md#47-위치-알림)). 값이 클수록 다양한 곡이 나오지만 장면과 덜 어울리는 곡이 재생될 가능성도 커지고, 사용자가 이 수만큼 싫어요를 눌러야 그 페이지의 음악이 멈춥니다. | `10` | `5` |
| `DEFAULT_EMBEDDING_MODEL` | 사용자가 설정을 바꾸기 전에 적용되는 임베딩 모델의 이름입니다. 사용자의 선곡 설정을 만들기 전에는 모든 사용자의 위치 알림이 이 모델로 후보를 고릅니다. 빈 값은 받지 않습니다. | `muq-mulan` | `laion-clap-music` |

`DEFAULT_EMBEDDING_MODEL`은 `embedding_models` 테이블에 등록된 모델의 이름이어야 합니다([ARCHITECTURE.md 7절](ARCHITECTURE.md#7-임베딩-모델을-쉽게-추가하는-구조)). 서버는 시작할 때 이를 확인하지 않으므로 등록되지 않은 이름으로도 뜨지만, 위치 알림이 `500 INTERNAL_ERROR`로 실패합니다([ADR-072](ADR.md#adr-072-위치-알림의-판단-세부)). 또한 후보는 이 모델의 벡터끼리만 비교해서 고릅니다. 그래서 적재된 책과 음악에 이 모델의 벡터가 없으면 벡터 검색으로 찾는 후보가 나오지 않습니다. 예시 묶음은 벡터를 `test-random` 모델로 담고 있으므로([DECISIONS.md](DECISIONS.md)의 D-58, D-65), 예시 묶음만 적재한 환경에서는 이 값을 `test-random`으로 둡니다.

### 3.5 음원 저장소

음원은 Cloudflare R2의 음원 버킷에서 가져옵니다. 어느 환경에서 어느 버킷을 읽는지는 [INFRA.md 3.3절](INFRA.md#33-음원-저장소cloudflare-r2)에 있습니다.

| 이름 | 뜻 | 기본값 | 예시 |
| --- | --- | --- | --- |
| `R2_ACCOUNT_ID` | Cloudflare 계정의 ID입니다. 16진수 32자이며, 접속 주소 전체가 아니라 ID만 넣습니다. R2의 접속 주소(`https://<계정 ID>.r2.cloudflarestorage.com`)를 만드는 데 씁니다. | (빈 값) | `0123456789abcdef0123456789abcdef` |
| `R2_BUCKET` | 음원을 담은 버킷의 이름입니다. | (빈 값) | `diegesis-music` |
| `R2_ACCESS_KEY_ID` | 백엔드가 쓰는 R2 API 토큰의 액세스 키 ID입니다. 그 버킷의 객체를 읽을 수 있는 토큰이어야 합니다([INFRA.md 3.3절](INFRA.md#33-음원-저장소cloudflare-r2)). | (빈 값) | (비밀값이므로 예시를 적지 않습니다) |
| `R2_SECRET_ACCESS_KEY` | 위 액세스 키 ID와 짝을 이루는 비밀값입니다. | (빈 값) | (비밀값이므로 예시를 적지 않습니다) |
| `AUDIO_URL_TTL_SECONDS` | 서명된 음원 주소가 유효한 시간입니다. 초 단위이며 1 이상 604800(7일) 이하의 정수입니다. 서명된 주소의 유효 시간이 7일을 넘을 수 없기 때문입니다. 곡 한 곡을 끝까지 듣는 동안 주소가 만료되지 않도록 가장 긴 곡보다 넉넉하게 잡습니다. | `3600` (1시간) | `1800` |

`R2_`로 시작하는 네 값 가운데 하나라도 비어 있어도 서버는 시작합니다. 다만 음원을 쓰는 기능(음악 묶음의 적재, 서명된 음원 주소의 발급)은 `500 INTERNAL_ERROR`로 실패하고, 어느 값이 비어 있는지를 로그에 남깁니다. `R2_ACCOUNT_ID`가 16진수 32자가 아닐 때에도 비어 있을 때와 같이 동작하며, 로그에는 값이 아니라 그 이름을 남깁니다. 로컬에서 이 기능을 쓰려면 백엔드 담당자에게 읽기 전용 토큰을 받아 `.env.local`에 네 값을 넣습니다. 운영에서는 네 값이 모두 있어야 하며, `scripts/prod_env.py`가 이를 검사합니다(4.2절).

음원의 키는 `audio/<음원 파일의 이름>`입니다([ADR-062](ADR.md#adr-062-음원-저장소의-키와-올리는-방법-서명하는-도구)).

음원 파일은 서명된 주소로만 받을 수 있습니다([ARCHITECTURE.md](ARCHITECTURE.md#2-전체-구성)). 서명된 주소의 형태는 [API.md 4.7절](API.md#47-위치-알림)에 있습니다.

### 3.6 묶음 적재

| 이름 | 뜻 | 기본값 | 예시 |
| --- | --- | --- | --- |
| `BUNDLE_MAX_SIZE_MB` | 관리자 API로 올릴 수 있는 산출물 묶음(zip 파일)의 최대 크기입니다. MB 단위입니다. 배포 환경이 받는 요청 본문의 크기(32MiB)보다 작아야 합니다([ADR-044](ADR.md#adr-044-묶음-적재의-응답과-오류-규격에-없는-필드의-처리)). | `30` | `20` |
| `BUNDLE_MAX_UNCOMPRESSED_SIZE_MB` | 묶음을 푼 크기의 합의 상한입니다. MB 단위입니다. 묶음은 메모리에서 풀어 읽으므로, 서버 인스턴스의 메모리보다 충분히 작아야 합니다([ADR-045](ADR.md#adr-045-책-묶음-검증의-보강)). | `100` | `200` |
| `BOOK_BUNDLE_SCHEMA_VERSION_NO` | 백엔드가 받는 책 묶음의 규격 버전 번호입니다. 책 묶음의 `manifest.json`에 적힌 `schema_version_no`가 이 값과 다르면 적재를 거부합니다([ADR-049](ADR.md#adr-049-받는-규격-버전-번호를-설정값으로-둔다)). | `1` | `2` |
| `MUSIC_BUNDLE_SCHEMA_VERSION_NO` | 백엔드가 받는 음악 묶음의 규격 버전 번호입니다. 책 묶음의 번호와 따로 셉니다. 음악 묶음의 `manifest.json`에 적힌 `schema_version_no`가 이 값과 다르면 적재를 거부합니다([ADR-049](ADR.md#adr-049-받는-규격-버전-번호를-설정값으로-둔다)). | `1` | `2` |

크기를 정하는 두 값의 1MB는 1024×1024바이트입니다. 이 절의 값은 모두 1 이상의 정수여야 하며, 0이나 음수를 넣으면 서버가 시작하지 않습니다. 규격 버전 번호는 묶음을 읽는 코드가 이해하는 규격의 번호이므로, 규격이 바뀌면 코드를 그 규격에 맞게 고친 뒤에 이 값을 올립니다.

### 3.7 Spotify 연결

사용자가 자기 Spotify 계정을 앱에 연결하는 데 쓰는 값입니다([API.md 4.13절](API.md#413-spotify-연결)). Spotify 개발자 대시보드의 앱에서 받는 값과 등록할 것은 [INFRA.md 3.10절](INFRA.md#310-spotify-연결-설정)에 있습니다.

| 이름 | 뜻 | 기본값 | 예시 |
| --- | --- | --- | --- |
| `SPOTIFY_CLIENT_ID` | Spotify 개발자 대시보드의 앱에서 받은 Client ID입니다. 16진수 32자입니다. | (빈 값) | `0123456789abcdef0123456789abcdef` |
| `SPOTIFY_CLIENT_SECRET` | 위 Client ID와 짝을 이루는 비밀값입니다. 백엔드가 인가 코드를 토큰으로 바꿀 때와 access token을 새로 받을 때 씁니다. | (빈 값) | (비밀값이므로 예시를 적지 않습니다) |
| `SPOTIFY_TOKEN_ENCRYPTION_KEY` | 데이터베이스에 저장하는 Spotify의 refresh token을 암호화하는 키입니다. Fernet의 키이며, 32바이트를 base64url로 적은 44자입니다. | (빈 값) | (비밀값이므로 예시를 적지 않습니다) |

세 값은 Spotify 연결에 모두 필요합니다. 다만 하나라도 비어 있어도 서버는 시작하며, Spotify 연결의 경로(`/api/spotify/`로 시작하는 경로)만 `500 INTERNAL_ERROR`로 실패하고 어느 값이 비어 있는지를 로그에 남깁니다. 위치 알림은 이 값들을 쓰지 않으므로 지정 곡 후보는 그대로 나옵니다. `SPOTIFY_TOKEN_ENCRYPTION_KEY`가 Fernet의 키가 아닐 때에도 비어 있을 때와 같이 동작하며, 로그에는 값이 아니라 그 이름을 남깁니다. 운영에서는 세 값이 모두 있어야 하고 `SPOTIFY_TOKEN_ENCRYPTION_KEY`가 Fernet의 키여야 하며, `scripts/prod_env.py`가 이를 검사합니다(4.2절). 음원 저장소의 값(3.5절)과 같은 방식입니다.

암호화 키는 아래 명령으로 만듭니다. 환경마다 다른 키를 쓰며, 운영의 키는 `.env.prod`에만 둡니다.

```bash
uv run python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```

암호화 키를 바꾸면 그 전에 저장한 연결은 복호화할 수 없습니다. 백엔드는 그런 연결을 토큰을 요청받았을 때 지우고 `404 SPOTIFY_NOT_CONNECTED`를 응답하므로, 사용자는 Spotify를 다시 연결합니다.

Spotify는 돌아올 주소의 호스트로 `localhost`를 받지 않고 `127.0.0.1`은 받습니다. 그래서 **로컬에서 Spotify 연결을 쓸 때에만** `FRONTEND_URL`을 `http://127.0.0.1:5173`으로 두고, 브라우저에서도 프론트엔드를 그 주소로 엽니다. 그 밖의 로컬 개발에서는 `http://localhost:5173`을 그대로 씁니다. `FRONTEND_URL`을 바꾸면 Google 로그인의 돌아올 주소와 출처 확인도 그 값을 따르고, 쿠키는 호스트마다 따로이므로 `127.0.0.1`에서 다시 로그인해야 합니다. 함께 등록해 둘 것은 INFRA.md 3.10절에 있으며, 이렇게 정한 이유는 [ADR-074](ADR.md#adr-074-로컬에서-spotify-연결을-쓸-때의-프론트엔드-주소)에 있습니다.

## 4. 환경변수 파일의 예시

### 4.1 `.env.local` 파일의 예시

아래는 로컬에서 개발할 때 쓰는 `.env.local` 파일의 예시입니다.

```dotenv
# 서버
PORT=8080
FRONTEND_URL=http://localhost:5173
LOG_LEVEL=DEBUG

# 데이터베이스
DATABASE_URL=postgresql+asyncpg://diegesis:diegesis@localhost:5432/diegesis

# 로그인
GOOGLE_CLIENT_ID=1234567890-abc.apps.googleusercontent.com
GOOGLE_CLIENT_SECRET=여기에_비밀값을_넣습니다
LOGIN_SESSION_TTL_HOURS=336

# 선곡 (3.4절. 예시 묶음만 적재했으면 DEFAULT_EMBEDDING_MODEL은 test-random)
RECOMMENDATION_TOP_K=10
DEFAULT_EMBEDDING_MODEL=muq-mulan

# 음원 저장소 (3.5절. 비워 두면 음원을 쓰는 기능만 실패합니다)
R2_ACCOUNT_ID=0123456789abcdef0123456789abcdef
R2_BUCKET=diegesis-music
R2_ACCESS_KEY_ID=여기에_액세스_키_ID를_넣습니다
R2_SECRET_ACCESS_KEY=여기에_비밀값을_넣습니다
AUDIO_URL_TTL_SECONDS=3600

# Spotify 연결 (3.7절. 비워 두면 Spotify 연결만 실패합니다. 쓸 때에는 FRONTEND_URL을 http://127.0.0.1:5173 으로 둡니다)
SPOTIFY_CLIENT_ID=0123456789abcdef0123456789abcdef
SPOTIFY_CLIENT_SECRET=여기에_비밀값을_넣습니다
SPOTIFY_TOKEN_ENCRYPTION_KEY=여기에_암호화_키를_넣습니다
```

### 4.2 `.env.prod` 파일의 예시

아래는 운영의 값을 담는 `.env.prod` 파일의 예시입니다. `<…>`는 실제 값으로 바꿉니다. 이 파일의 값은 `scripts/prod_env.py`가 운영에 반영하며, 반영하는 방법은 [README](../README.md#운영의-환경변수-값을-바꾸기)에 있습니다.

```dotenv
# 서버
FRONTEND_URL=<프론트엔드의 주소. INFRA.md 3.5절>
LOG_LEVEL=INFO

# 데이터베이스 (3.2절의 꼴)
DATABASE_URL=postgresql+asyncpg://<사용자>:<비밀번호>@<Neon의 직접 연결 호스트>/<데이터베이스>?ssl=require

# 로그인
GOOGLE_CLIENT_ID=<Google OAuth 클라이언트 ID>
GOOGLE_CLIENT_SECRET=<Google OAuth 클라이언트의 비밀값>
LOGIN_SESSION_TTL_HOURS=336

# 선곡 (3.4절. 실제 묶음을 적재하기 전에는 test-random)
DEFAULT_EMBEDDING_MODEL=muq-mulan

# 음원 저장소 (3.5절)
R2_ACCOUNT_ID=<Cloudflare 계정의 ID>
R2_BUCKET=diegesis-music
R2_ACCESS_KEY_ID=<백엔드용 R2 API 토큰의 액세스 키 ID>
R2_SECRET_ACCESS_KEY=<백엔드용 R2 API 토큰의 비밀값>

# Spotify 연결 (3.7절)
SPOTIFY_CLIENT_ID=<Spotify 앱의 Client ID>
SPOTIFY_CLIENT_SECRET=<Spotify 앱의 비밀값>
SPOTIFY_TOKEN_ENCRYPTION_KEY=<운영용으로 만든 Fernet 키>
```

`.env.prod`는 `.env.local`과 다음이 다릅니다. `scripts/prod_env.py`는 이 가운데 하나라도 어긋나면 운영의 리소스를 하나도 바꾸지 않고 틀린 키와 이유만 보여 준 뒤 멈춥니다.

- 설정 클래스가 읽는 이름만 둡니다. `.env.example`을 그대로 복사하지 않습니다. 설정 클래스에 없는 이름이 있으면 오타로 봅니다.
- `PORT`처럼 Cloud Run이 정하는 이름과, `K_`나 `CLOUD_RUN_`으로 시작하는 이름은 두지 않습니다.
- 필수 값(`DATABASE_URL`, `FRONTEND_URL`, `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`, `R2_ACCOUNT_ID`, `R2_BUCKET`, `R2_ACCESS_KEY_ID`, `R2_SECRET_ACCESS_KEY`, `SPOTIFY_CLIENT_ID`, `SPOTIFY_CLIENT_SECRET`, `SPOTIFY_TOKEN_ENCRYPTION_KEY`)이 모두 있어야 하고, 어느 값도 비어 있으면 안 됩니다.
- `SPOTIFY_TOKEN_ENCRYPTION_KEY`는 Fernet의 키여야 합니다(3.7절).
- `FRONTEND_URL`은 `https`로 시작해야 합니다. 지금의 값은 [INFRA.md 3.5절](INFRA.md#35-google-로그인-설정)에 있습니다.
- `DATABASE_URL`은 3.2절의 꼴이어야 합니다.

## 5. 설정값을 새로 추가할 때

1. `app/core`의 설정 클래스에 이름, 타입, 기본값을 추가합니다.
2. 이 문서의 3절에 이름, 뜻, 기본값, 예시를 추가합니다.
3. `.env.example`에 이름과 견본 값을 추가합니다.
