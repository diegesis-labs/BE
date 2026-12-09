---
title: INFRA(인프라)
description: 백엔드를 어디에 어떻게 배포할지에 관해 이미 정해진 것, 앞으로 정해야 할 항목, 정할 때 고려해야 할 점을 정리하는 문서다.
---

# 인프라

이 문서는 배포 환경에 관한 내용을 다룹니다. 백엔드는 Docker 컨테이너로 배포하고, `main` 브랜치에 합쳐진 코드를 자동으로 배포합니다([ADR-010](ADR.md#adr-010-배포-방식)). 프론트엔드와 백엔드는 GCP에, 음원은 Cloudflare R2에 두며, 도메인은 Cloudflare에서 삽니다([ADR-023](ADR.md#adr-023-배포-인프라)). 백엔드는 GCP 프로젝트 `diegesis-front`의 Cloud Run 서비스 `diegesis-be`(asia-southeast1)로 돌고, 데이터베이스는 Neon(싱가포르)에 둡니다. 운영의 설정값은 `.env.prod`를 원본으로 Secret Manager에 두고, `main`의 CI가 새 이미지를 운영에 반영합니다([ADR-034](ADR.md#adr-034-배포-구성과-운영-설정값의-관리)).

이 문서는 1절에 정해진 것을, 2절에 배포 환경이 지켜야 하는 조건을 적습니다. 그리고 3절에는 항목마다 정해진 내용이나 아직 정해야 하는 것과 고려할 점을 적습니다. 운영의 값과 허용 목록을 다루는 명령은 [README의 "운영"](../README.md#운영)에 있습니다.

## 1. 지금까지 정해진 것

| 항목 | 내용 |
| --- | --- |
| 배포 단위 | 백엔드는 Docker 컨테이너 하나로 배포합니다. |
| 로컬 개발 환경 | Docker Compose로 API 서버와 PostgreSQL을 함께 띄웁니다. 띄우는 방법은 [README](../README.md)에 있습니다. |
| 로컬의 마이그레이션 | compose의 일회성 서비스 `migrate`가 실행하고, API 서버는 그 서비스가 성공한 뒤에 뜹니다([ADR-015](ADR.md#adr-015-로컬-실행-구성과-헬스체크)). |
| 백엔드를 올린 곳 | GCP 프로젝트 `diegesis-front`의 Cloud Run 서비스 `diegesis-be`이며, 리전은 asia-southeast1(싱가포르)입니다. 자세한 내용은 [3.1절](#31-백엔드를-gcp의-어느-서비스에-올릴-것인가)에 있습니다. |
| 프론트엔드를 올린 곳 | 같은 프로젝트의 Cloud Run 서비스 `diegesis-fe`이며, 리전은 asia-northeast3(서울)입니다. |
| 데이터베이스 | Neon의 무료 등급이며, 리전은 싱가포르(`aws-ap-southeast-1`)이고 PostgreSQL은 로컬과 같은 버전입니다. 연결 풀러를 거치지 않고 직접 연결합니다. 자세한 내용은 [3.2절](#32-postgresql을-어디에-둘-것인가)에 있습니다. |
| 운영의 설정값 | 레포 최상위의 `.env.prod`가 원본이며, `scripts/prod_env.py`가 Secret Manager에 올려 Cloud Run의 서비스와 마이그레이션 Job에 겁니다. 자세한 내용은 [3.6절](#36-비밀값-관리)에 있습니다. |
| 자동 배포 | 코드가 `main` 브랜치에 합쳐지면 CI가 컨테이너 이미지를 만들어 Docker Hub에 올리고, `deploy` job이 마이그레이션 Job을 실행한 뒤 서비스의 이미지를 바꿉니다. 자세한 내용은 [3.7절](#37-자동-배포)에 있습니다. |
| 컨테이너 이미지의 보관 | 만든 이미지는 Docker Hub의 공개 저장소에 저장하며, `linux/amd64` 이미지만 올립니다([ADR-014](ADR.md#adr-014-ci-검사와-컨테이너-이미지)). Cloud Run은 이 이미지를 Artifact Registry의 원격 저장소 `dockerhub`로 받습니다([3.7절](#37-자동-배포)). |
| 같은 도메인 조건을 맞추는 방식 | 프론트엔드의 호스팅이 `/api`로 시작하는 요청을 백엔드로 넘겨줍니다. 자세한 내용은 [2.1절](#21-주소-하나를-함께-쓰는-구성)에 있습니다. |
| 도메인 | Cloudflare에서 삽니다. |
| 음원 저장소 | Cloudflare R2를 씁니다. 저장소는 비공개로 두고, 백엔드가 발급한 서명된 주소로만 음원을 받을 수 있게 합니다. 음원은 음악팀이 직접 올립니다. 자세한 내용은 [3.3절](#33-음원-저장소cloudflare-r2)에 있습니다. |
| 음원의 라이선스 | 라이선스 목록에 있는 라이선스의 음원을 받고, 곡마다 아티스트, 라이선스, 저작자 표기를 기록합니다([DECISIONS.md](DECISIONS.md)의 D-62와 D-66, [ADR-067](ADR.md#adr-067-곡의-라이선스는-spdx-식별자의-라이선스-목록으로-받는다)). |
| 로그인이 동작하는 곳 | 로컬과 운영에서 Google 로그인이 동작해야 합니다. 운영에서는 프론트엔드의 주소에서 로그인하며, 그 주소와 돌아올 주소는 [3.5절](#35-google-로그인-설정)에 있습니다. |
| 프로젝트의 성격 | 포트폴리오용이며 창업 계획은 없습니다. 따라서 비용을 거의 들이지 않는 것이 우선입니다. |

## 2. 반드시 충족해야 하는 조건

배포 환경은 아래 조건을 지켜야 합니다. 이 조건들은 이미 내린 다른 결정에서 따라 나온 것입니다.

| 조건 | 이유 |
| --- | --- |
| 프론트엔드와 백엔드가 같은 도메인 아래에 있어야 합니다. | 로그인 상태를 쿠키로 주고받기 때문입니다([ADR-006](ADR.md#adr-006-로그인과-접근-제한)). 도메인이 서로 다르면 Safari 같은 브라우저가 쿠키를 막을 수 있습니다. |
| PostgreSQL에서 pgvector 확장 기능을 쓸 수 있어야 합니다. | 벡터 검색을 PostgreSQL 안에서 하기 때문입니다([ADR-002](ADR.md#adr-002-데이터베이스와-벡터-검색)). |
| 모든 통신이 HTTPS여야 합니다. | 로그인 쿠키를 안전하게 보내기 위해서이며, Google 로그인도 HTTPS 주소를 요구합니다. |
| 오브젝트 저장소가 비공개 보관과 서명된 주소의 발급을 지원해야 합니다. | 음원 파일은 백엔드가 발급한 서명된 주소로만 받을 수 있어야 하기 때문입니다([ARCHITECTURE.md](ARCHITECTURE.md#2-전체-구성)). 서명된 주소는 정해진 시간 동안만 유효한 임시 주소이며, 브라우저는 이 주소로 저장소에서 음원을 직접 받습니다. Cloudflare R2는 이 조건을 충족합니다. |

### 2.1 주소 하나를 함께 쓰는 구성

같은 도메인 조건은 프론트엔드와 백엔드가 주소 하나를 함께 쓰는 구성으로 맞춥니다. 프론트엔드를 호스팅하는 서비스가 `/api`로 시작하는 요청만 백엔드로 넘겨주도록 설정하는 방식입니다. 이렇게 하면 브라우저가 보기에는 프론트엔드와 백엔드의 주소가 완전히 같습니다. 그래서 백엔드에 CORS 설정이 필요 없고, 프론트엔드가 지금 쓰고 있는 `/api` 경로를 그대로 쓸 수 있습니다.

```mermaid
flowchart LR
  U["브라우저"] -- "https://도메인/" --> H["프론트엔드 호스팅 (GCP)"]
  H -- "화면 파일" --> U
  U -- "https://도메인/api/..." --> H
  H -- "/api 요청만 넘겨줌" --> BE["백엔드 (Cloud Run)"]
  BE --> DB[("Neon<br/>PostgreSQL + pgvector")]
  U -- "서명된 주소로 음원 요청" --> OS[("Cloudflare R2 (비공개)")]
```

이 구성이 동작하려면 프론트엔드의 호스팅이 `/api`로 시작하는 요청을 백엔드의 Cloud Run 서비스로 넘겨야 합니다. 어떻게 넘길지는 프론트엔드가 배포된 백엔드에 연결하는 작업에서 정합니다. 그 작업에서는 호스팅이 요청을 넘길 때 `Origin` 헤더를 그대로 두는지도 확인합니다. 백엔드가 상태를 바꾸는 요청의 `Origin`을 `FRONTEND_URL`과 비교하기 때문입니다([ADR-035](ADR.md#adr-035-운영-로그인-점검)).

## 3. 정해야 할 항목과 고려사항

3.1, 3.2, 3.6, 3.7은 정해졌으며, 그 절에는 정해진 내용과 남은 고려사항을 적습니다. 나머지 절은 아직 정해야 하는 항목입니다.

### 3.1 백엔드를 GCP의 어느 서비스에 올릴 것인가

백엔드는 Cloud Run에 올립니다([ADR-034](ADR.md#adr-034-배포-구성과-운영-설정값의-관리)). 서비스는 GCP 프로젝트 `diegesis-front`의 `diegesis-be`이고, 리전은 데이터베이스와 같은 지역인 asia-southeast1(싱가포르)입니다. 서비스는 Docker Hub의 이미지를 Artifact Registry의 원격 저장소로, 언제나 `sha-<커밋>` 태그로 받습니다(3.7절). 그리고 프론트엔드의 호스팅이 `/api` 요청을 이 서비스로 넘기므로(2.1절), 서비스는 인증 없이 부를 수 있게 둡니다. 서버는 런타임 서비스 계정 `be-run`으로 돌며, 서비스 계정, 포트, 인스턴스 수 같은 서비스의 설정은 `scripts/prod_env.py` 한 곳에서 정합니다.

남은 고려사항은 아래와 같습니다. 구체적인 숫자는 자주 바뀌므로, 확인하는 시점에 GCP의 공식 안내를 직접 봅니다.

- **잠들었다 깨어나는 시간**: 요청이 없으면 서비스의 인스턴스가 0개로 줄어듭니다. 그래서 한동안 요청이 없다가 들어온 첫 요청은 느릴 수 있고, 데이터베이스도 한동안 요청이 없으면 잠듭니다(3.2절). 페이지를 넘길 때의 위치 알림이 느려지지 않는지는 위치 알림을 만드는 Epic에서 잽니다.
- **요청 본문의 크기 제한**: 관리자가 올리는 산출물 묶음은 요청 하나에 담깁니다. 그런데 Cloud Run은 HTTP/1 요청의 본문 크기에 제한(현재 32MiB로 알려져 있음)이 있고, 이 제한은 프론트엔드의 호스팅이 `/api` 요청을 넘기는 구간에도 적용됩니다. 그래서 설정값 `BUNDLE_MAX_SIZE_MB`의 기본값을 이 제한보다 작은 30MB로 둡니다([CONFIGURATION.md](CONFIGURATION.md#36-묶음-적재)). 책 묶음은 이 크기 안에 듭니다. 이보다 큰 묶음을 올리는 방법은 음악 묶음을 적재하는 Epic에서 정합니다([ADR-044](ADR.md#adr-044-묶음-적재의-응답과-오류-규격에-없는-필드의-처리)).
- **요청 시간 제한**: 묶음 적재는 요청 안에서 끝내고 결과를 바로 응답합니다([ADR-019](ADR.md#adr-019-정확-검색과-동기-적재)). 그런데 Cloud Run 서비스와, 프론트엔드의 호스팅이 `/api` 요청을 넘기는 경로에는 각각 요청 시간의 제한이 있을 수 있습니다. 묶음 적재를 만들 때 적재가 그 시간 안에 끝나는지 확인해야 합니다.

### 3.2 PostgreSQL을 어디에 둘 것인가

PostgreSQL은 Neon의 무료 등급에 둡니다([ADR-034](ADR.md#adr-034-배포-구성과-운영-설정값의-관리)). 프로젝트의 리전은 백엔드의 Cloud Run과 같은 지역인 `aws-ap-southeast-1`(싱가포르)이고, PostgreSQL은 로컬과 테스트가 쓰는 버전(`compose.yaml`의 `db` 이미지)과 같으며, pgvector를 쓸 수 있습니다. 백엔드는 연결 풀러를 거치지 않고 직접 연결하며, 그 주소의 꼴은 [CONFIGURATION.md 3.2절](CONFIGURATION.md#32-데이터베이스)에 있습니다.

무료 등급에는 아래 한계가 있습니다. 숫자는 바뀔 수 있으므로 Neon의 공식 안내로 확인합니다.

| 항목 | 한계 |
| --- | --- |
| 저장 용량 | 프로젝트마다 1GB |
| 계산 시간 | 한 달에 100 CU-hours |
| 잠듦 | 5분 동안 요청이 없으면 잠들며, 이 동작은 끌 수 없습니다. 잠든 뒤의 첫 요청은 깨어나는 시간만큼 늦습니다. |
| 되돌릴 수 있는 기간 | 6시간 |

되돌릴 수 있는 기간이 6시간뿐이므로, 평가 기록의 백업은 3.8절에서 따로 정합니다.

운영의 데이터베이스에 SQL을 실행할 때에는 Neon 콘솔의 SQL Editor를 씁니다. 허용 목록을 다루는 SQL도 이곳에서 실행하며, 그 절차는 [README의 "운영의 허용 목록"](../README.md#운영의-허용-목록)에 있습니다.

### 3.3 음원 저장소(Cloudflare R2)

정해진 것은 다음과 같습니다. 이렇게 정한 이유는 [ADR-062](ADR.md#adr-062-음원-저장소의-키와-올리는-방법-서명하는-도구)와 [ADR-064](ADR.md#adr-064-로컬에서도-r2의-음원-버킷을-읽는다)에 있습니다.

| 항목 | 내용 |
| --- | --- |
| 버킷 | 음원을 담는 비공개 버킷 `diegesis-music` 하나를 두며, 이 버킷은 만들어져 있습니다. 백엔드는 버킷의 이름을 설정값 `R2_BUCKET`으로 받습니다([CONFIGURATION.md 3.5절](CONFIGURATION.md#35-음원-저장소)). 공개 주소(`r2.dev`)와 사용자 지정 도메인은 켜지 않습니다. 로컬에서 띄운 백엔드도 이 버킷을 읽으며, 개발용 버킷을 따로 두지 않습니다. |
| 음원의 위치 | 버킷의 `audio/` 아래에 폴더 없이 둡니다. 키는 `audio/<음원 파일의 이름>`이며, 음원 파일의 이름은 묶음의 `audio_file`입니다([AI_CONTRACT.md 3.5절](AI_CONTRACT.md#35-음원-파일)). |
| 용량 | 음원 전체를 10GB 안으로 준비합니다([DECISIONS.md](DECISIONS.md)의 D-64). 무료 범위는 바뀔 수 있으므로, 음원을 올리기 전에 R2의 가격 페이지에서 저장 용량과 요청 수의 무료 범위를 다시 확인합니다. |
| 백엔드의 권한 | 그 버킷의 객체를 읽을 수 있는 R2 API 토큰을 만들어 백엔드의 설정값으로 둡니다. 백엔드는 이 토큰으로 서명된 주소를 만들고, 묶음을 적재할 때 `audio/` 아래의 키 목록을 받아 음원이 있는지 확인합니다([ADR-065](ADR.md#adr-065-음악-묶음-적재의-거부-조건-보강과-음원을-확인하는-때와-방법)). 객체를 쓰거나 지울 수 없는 토큰이므로, 로컬 개발에도 같은 권한의 토큰을 씁니다. |
| 음악팀의 권한 | 그 버킷의 객체를 읽고 쓸 수 있는 R2 API 토큰을 따로 만들어 음악팀에 줍니다. 백엔드의 토큰과 섞어 쓰지 않습니다. |
| 서명된 주소의 형태 | `https://<계정 ID>.r2.cloudflarestorage.com/diegesis-music/audio/<음원 파일의 이름>?<서명 쿼리>`입니다. 버킷 이름이 호스트가 아니라 경로에 들어가는 형태이며, 프론트엔드는 이 호스트를 콘텐츠 보안 정책에 허용합니다([API.md 4.7절](API.md#47-위치-알림)). 계정 ID는 이 문서에 적지 않습니다. |
| 버킷의 CORS 규칙 | 운영의 프론트엔드 주소(`FRONTEND_URL`의 값)와 프론트엔드의 개발 서버(`http://localhost:5173`, 그리고 Spotify 연결을 쓸 때의 `http://127.0.0.1:5173`) 세 출처를 허용하는 규칙 하나를 겁니다. 허용하는 메서드는 `GET`과 `HEAD`이고, 허용하는 요청 헤더는 `Range`이며, 응답에서 드러내는 헤더는 `Content-Range`, `Content-Length`, `Accept-Ranges`입니다. 프론트엔드가 독자 화면에서 Web Audio로 음원을 다룰 수 있게 하려는 것입니다. 운영의 프론트엔드 주소가 바뀌면 이 규칙의 주소도 바꿉니다(3.5절). |

음악팀은 받은 토큰으로 음원을 직접 올립니다. 올리는 도구는 S3와 호환되는 것이면 되며, rclone을 쓰면 다음과 같습니다. `r2`는 받은 토큰으로 만든 rclone의 원격 저장소 이름입니다.

```bash
# ./audio 폴더의 음원을 버킷의 audio/ 아래에 올린다. 이미 올린 파일은 건너뛴다.
rclone copy ./audio r2:<버킷 이름>/audio --ignore-existing
```

음원은 묶음보다 먼저 올립니다. 묶음에 적힌 음원이 저장소에 없으면 묶음의 적재가 실패하기 때문입니다. 그리고 한 번 올린 음원은 같은 이름으로 덮어쓰지 않습니다([AI_CONTRACT.md 3.5절](AI_CONTRACT.md#35-음원-파일)).

음악 묶음을 적재하는 Epic(E5)에서 실제로 확인할 것은 다음과 같습니다.

- 브라우저가 곡의 중간부터 재생할 수 있으려면 저장소가 "파일의 일부분만 요청하기"(HTTP Range 요청)를 서명된 주소에서도 지원해야 합니다. 곡을 조회해 받은 서명된 주소([API.md 4.12절](API.md#412-관리자-적재된-음악-조회))에 `Range` 헤더를 붙여 요청하고, 응답이 `206`이며 `Content-Range`가 있는지 확인합니다.
- 버킷에 위의 CORS 규칙을 걸고, 같은 요청에 `Origin` 헤더로 프론트엔드의 주소를 붙였을 때 응답에 `Access-Control-Allow-Origin` 헤더가 붙는지 확인합니다.
- 위의 두 가지는 백엔드 담당자가 Postman으로 확인합니다. 관리자 화면에서 구간을 재생하는 확인은 프론트엔드의 화면이 준비된 뒤에 합니다.
- R2는 전송량에 요금을 매기지 않지만 요청 수에는 요금을 매깁니다. 테스트 기간의 재생 횟수가 무료 범위 안에 드는지 확인합니다.

### 3.4 도메인과 HTTPS

- Cloudflare에서 산 도메인을 프론트엔드의 호스팅에 연결해야 합니다. DNS 기록은 Cloudflare에서 관리합니다.
- HTTPS 인증서는 프론트엔드의 호스팅이 발급합니다. 이때 Cloudflare의 프록시 기능을 켜면 호스팅의 인증서 발급과 부딪힐 수 있으므로, 프록시를 켤지 확인해야 합니다.

### 3.5 Google 로그인 설정

- 운영의 로그인용 OAuth 클라이언트(웹 애플리케이션)는 GCP 프로젝트 `diegesis-front`에 만든 것을 씁니다.
- 로그인 뒤에 돌아올 주소로 아래 주소를 등록합니다. 백엔드는 설정값 `FRONTEND_URL` 뒤에 `/api/auth/google/callback`을 붙여 돌아올 주소를 만들기 때문입니다([ADR-025](ADR.md#adr-025-google-로그인-흐름의-세부)). 로컬에서는 프론트엔드의 개발 서버가, 운영에서는 프론트엔드의 Cloud Run 서비스 `diegesis-fe`가 이 요청을 백엔드로 넘겨줍니다. 백엔드 담당자가 프론트엔드 없이 로컬에서 로그인을 점검할 때에는 대역 서버가 `http://localhost:5173`에 떠서 이 일을 대신하므로, 주소를 더 등록하지 않습니다([ADR-026](ADR.md#adr-026-로컬에서-실제-google-로그인을-점검하는-방법)).

  | 환경 | 돌아올 주소 |
  | --- | --- |
  | 로컬 | `http://localhost:5173/api/auth/google/callback` |
  | 로컬 (Spotify 연결을 쓸 때, 3.10절) | `http://127.0.0.1:5173/api/auth/google/callback` |
  | 운영 | `https://diegesis-fe-fcfmer236q-du.a.run.app/api/auth/google/callback` |

- 운영의 `FRONTEND_URL`은 프론트엔드의 주소인 `https://diegesis-fe-fcfmer236q-du.a.run.app`입니다. 도메인을 연결하는 것처럼 프론트엔드의 주소가 바뀌면, `.env.prod`의 `FRONTEND_URL`을 새 주소로 바꿔 반영하고(3.6절) 돌아올 주소도 새 주소 뒤에 `/api/auth/google/callback`을 붙인 것으로 등록합니다. 음원 버킷의 CORS 규칙이 허용하는 주소도 새 주소로 바꿉니다(3.3절). Spotify 대시보드에 등록한 돌아올 주소도 새 주소로 바꿉니다(3.10절).
- 백엔드는 Google에 이름, 이메일, 프로필(`openid`, `email`, `profile`)만 요청합니다. 이 범위만 요청하면 사용자에게 테스트 중인 앱이라는 경고 화면이 보이지 않고, 동의가 7일 뒤에 만료되지도 않습니다.
- 같은 이유로 동의 화면의 게시 상태("테스트"나 "프로덕션")는 누가 로그인할 수 있는지에 영향을 주지 않습니다. 이 범위만 요청하면 "테스트" 상태에서도 테스터 목록에 없는 사람이 로그인할 수 있기 때문입니다([Manage App Audience](https://support.google.com/cloud/answer/15549945?hl=en)). 그러므로 Google 콘솔에 테스터를 등록하지 않습니다([DECISIONS.md](DECISIONS.md)의 D-55).
- 서비스를 쓸 수 있는 사람을 정하는 것은 백엔드의 허용 목록뿐입니다. 테스트에 참여하는 사람은 허용 목록에만 넣으며, 넣고 빼는 SQL은 [README](../README.md#허용-목록에-사람-넣고-빼기)에 있습니다. 운영의 데이터베이스에서는 같은 SQL을 Neon 콘솔의 SQL Editor에서 실행하며, 그 절차는 [README의 "운영의 허용 목록"](../README.md#운영의-허용-목록)에 있습니다.

### 3.6 비밀값 관리

- 데이터베이스 비밀번호, Google 로그인의 비밀값, R2의 접속 정보 같은 값은 코드 저장소, 컨테이너 이미지, GitHub의 secrets와 variables, 로그, 명령의 인자에 두지 않습니다. 레포와 Docker Hub 저장소가 공개이고, 명령의 인자는 프로세스 목록과 셸의 기록에 남기 때문입니다([ADR-034](ADR.md#adr-034-배포-구성과-운영-설정값의-관리)).
- **원본**: 운영의 값은 레포 최상위의 `.env.prod`가 원본입니다. 이 파일은 커밋하지 않고 이미지에도 넣지 않으며, 서버의 설정 클래스도 이 파일을 읽지 않습니다. 파일의 형식은 [CONFIGURATION.md 4.2절](CONFIGURATION.md#42-envprod-파일의-예시)에 있습니다.
- **보관하는 곳**: `scripts/prod_env.py`가 키마다 Secret Manager의 시크릿 `diegesis-be-<키>`(예: `diegesis-be-DATABASE_URL`)에 값을 올리고, Cloud Run의 서비스와 마이그레이션 Job에 숫자 버전을 고정한 참조로 겁니다. Cloud Run은 그 값을 서버의 환경변수로 넣습니다. 시크릿의 값을 읽는 권한은 시크릿마다 런타임 서비스 계정 `be-run`에만 주며, 서비스와 Job의 설정에는 참조만 보입니다.
- **바꾸는 법**: `.env.prod`를 고치고 `scripts/prod_env.py`를 실행합니다. 값이 바뀐 키만 새 버전으로 올라가고, 서비스와 Job이 그 버전을 가리키도록 바뀝니다. CI는 운영의 값을 알지 못하며 바꾸지도 않습니다. 명령은 [README의 "운영의 환경변수 값을 바꾸기"](../README.md#운영의-환경변수-값을-바꾸기)에 있습니다.
- R2의 접속 정보([CONFIGURATION.md 3.5절](CONFIGURATION.md#35-음원-저장소))도 다른 운영의 값과 같은 방법으로 보관합니다.
- Spotify 앱의 비밀값과 refresh token의 암호화 키([CONFIGURATION.md 3.7절](CONFIGURATION.md#37-spotify-연결))도 같은 방법으로 보관합니다. 암호화 키는 운영용으로 따로 만든 것을 쓰며, 로컬의 키와 같은 값을 쓰지 않습니다.

### 3.7 자동 배포

자동 배포는 아래와 같이 돕니다. 검사, 이미지의 빌드와 push, 운영으로의 반영은 모두 `.github/workflows/ci.yml`에 있고, 반영하는 순서는 `scripts/cloud-run-deploy.sh`에 있습니다.

```mermaid
flowchart LR
  PR["main을 향한 PR"] --> C1["검사와<br/>compose 스모크"]
  C1 --> B1["이미지 빌드<br/>(올리지 않음)"]
  M["main에 합쳐짐"] --> C2["검사와<br/>compose 스모크"]
  C2 --> B2["linux/amd64<br/>이미지 빌드"]
  B2 --> HUB[("Docker Hub<br/>공개 저장소")]
  HUB --> AR[("Artifact Registry<br/>원격 저장소 dockerhub")]
  AR --> W
  subgraph DEP["deploy job"]
    W["Workload Identity<br/>Federation으로<br/>인증"] --> J["마이그레이션 Job을<br/>sha-커밋 이미지로 실행"]
    J -- "성공" --> S["서비스의 이미지를<br/>sha-커밋으로 바꿈"]
    S --> H["헬스체크와<br/>이미지 확인"]
  end
```

- `main`을 향한 PR에서는 검사(`scripts/check.sh`)와 compose 스모크를 돌리고, 이미지가 빌드되는지까지만 확인합니다. 이미지를 올리지는 않습니다([ADR-014](ADR.md#adr-014-ci-검사와-컨테이너-이미지)).
- 코드가 `main`에 합쳐지면 같은 검사와 스모크를 다시 돌리고, 둘 다 통과한 뒤에만 이미지를 만들어 Docker Hub에 올립니다. 태그는 `latest`와 `sha-<커밋>`의 두 가지입니다.
- 이미지를 올린 뒤에는 `deploy` job이 돕니다. 이 job은 Workload Identity Federation으로 배포용 서비스 계정 `be-deploy`가 되며, 서비스 계정의 키 파일은 만들지 않습니다. 이 인증은 이 레포(`diegesis-labs/BE`)의 `main`에서만 됩니다. 그리고 `scripts/cloud-run-deploy.sh`를 한 번 불러 아래 순서로 반영합니다([ADR-034](ADR.md#adr-034-배포-구성과-운영-설정값의-관리)).
  1. 이 커밋이 아직 `main`의 최신인지 확인합니다. 아니면 아무것도 바꾸지 않고 끝납니다. 그리고 Docker Hub에서 그 태그가 가리키는 linux/amd64 이미지의 digest를 읽습니다. 읽지 못하면 아무것도 바꾸지 않고 끝납니다.
  2. 마이그레이션 Job `diegesis-be-migrate`의 이미지를 바꾸고 실행해서 끝나기를 기다립니다. Job은 `alembic upgrade head`를 실행합니다.
  3. 마이그레이션이 실패하면 서비스를 바꾸지 않고 실패로 끝납니다.
  4. 다시 최신인지, 그리고 마이그레이션 실행이 그 digest의 이미지로 돌았는지 확인한 뒤 서비스의 이미지를 바꿉니다. 그다음 `/api/health`의 응답, 서비스가 쓰는 이미지, 트래픽을 모두 받는 리비전이 그 digest의 이미지로 도는지를 확인합니다.
- Cloud Run은 이미지를 Docker Hub에서 직접 받지 않고, GCP 프로젝트 `diegesis-front`의 asia-southeast1에 둔 Artifact Registry의 원격 저장소 `dockerhub`로 받습니다. 이 저장소는 Docker Hub를 upstream으로 두며, 처음 요청받은 태그를 Docker Hub에서 받아 옵니다. 그래서 반영하는 이미지의 이름은 `asia-southeast1-docker.pkg.dev/diegesis-front/dockerhub/<이름>/<저장소>:sha-<커밋>`입니다([ADR-040](ADR.md#adr-040-cloud-run이-이미지를-받는-곳)).
- CI는 서비스와 Job의 이미지만 바꿉니다. 시크릿의 참조, 서비스 계정, 인스턴스 수 같은 설정은 `scripts/prod_env.py`에서만 바꿉니다(3.6절).
- PR을 합치는 관문은 `main`의 ruleset입니다. PR을 거쳐야만 합칠 수 있고, CI의 검사가 통과해야 합니다(D-38).

반영할 때 지키는 규칙은 다음과 같습니다.

- **`sha-<커밋>` 태그로 반영합니다.** `latest`는 쓰지 않습니다. `main`에 거의 동시에 두 번 합쳐지면 두 CI 실행이 서로를 기다리지 않으므로, `latest`가 더 오래된 커밋의 이미지를 가리킬 수 있기 때문입니다.
- **마이그레이션은 서비스보다 먼저, 서비스와 같은 이미지의 Cloud Run Job으로 실행합니다.** 실패하면 서비스의 이미지를 바꾸지 않습니다. 새 코드가 옛 스키마 위에서 돌면 안 되기 때문입니다. 로컬에서 일회성 서비스 `migrate`로 실행하는 것과 같은 방식입니다([ADR-015](ADR.md#adr-015-로컬-실행-구성과-헬스체크)).
- **실제로 돈 이미지는 digest로 확인합니다.** Cloud Run은 서비스와 Job의 정의에는 넘긴 태그를 그대로 두지만, Job의 실행과 리비전에는 `asia-southeast1-docker.pkg.dev/diegesis-front/dockerhub/<이름>/<저장소>@sha256:…`(linux/amd64 이미지의 digest)를 기록합니다. 그래서 반영 스크립트는 그 기록을 Docker Hub에서 읽은 digest와 대조합니다. Docker Hub는 공개 저장소라 익명으로 읽습니다([ADR-038](ADR.md#adr-038-반영한-이미지를-digest로-확인하는-방법), [ADR-040](ADR.md#adr-040-cloud-run이-이미지를-받는-곳)).
- **데이터베이스까지 확인하는 준비 상태 엔드포인트는 만들지 않습니다.** Cloud Run은 준비 상태 확인을 요구하지 않습니다. 서버가 데이터베이스에 연결되는지는 같은 이미지로 실행한 마이그레이션이 확인하고, 반영한 뒤에는 `/api/health`가 `{"status":"ok"}`를 답하는지를 확인합니다([ADR-015](ADR.md#adr-015-로컬-실행-구성과-헬스체크)).
- **배포용 서비스 계정 `be-deploy`는 백엔드의 서비스와 Job에만 Cloud Run 권한을 가집니다.** `roles/run.developer`를 프로젝트가 아니라 서비스 `diegesis-be`와 Job `diegesis-be-migrate`에 줍니다. `diegesis-front`는 프론트엔드와 함께 쓰는 프로젝트이기 때문입니다. 그 밖에는 두 리소스를 `be-run`으로 돌리는 권한과, 원격 저장소 `dockerhub` 하나에 대한 읽기 권한(`roles/artifactregistry.reader`)만 가집니다. Cloud Run은 이미지를 Artifact Registry의 이미지로 바꾸는 계정이 그 저장소를 읽을 수 있는지 확인하기 때문입니다([ADR-037](ADR.md#adr-037-처음-배포의-순서와-운영-자격-증명의-범위), [ADR-040](ADR.md#adr-040-cloud-run이-이미지를-받는-곳)).
- **처음 배포에서도 마이그레이션이 먼저입니다.** 서비스가 없으면 `scripts/prod_env.py`가 마이그레이션 Job을 실행해 성공한 뒤에 서비스를 만듭니다(ADR-037).
- **이미지는 `linux/amd64` 하나만 올립니다.** Cloud Run이 이 이미지로 돕니다([ADR-014](ADR.md#adr-014-ci-검사와-컨테이너-이미지)).
- **반영하기 직전에 그 커밋이 `main`의 최신인지 확인합니다.** 마이그레이션 전과 서비스를 바꾸기 전에 확인하며, 최신이 아니면 바꾸지 않고 끝납니다. 더 새 커밋의 CI가 반영하기 때문입니다. 이 확인이 반영의 순서를 지키므로 `deploy` job에는 고정된 concurrency 그룹을 두지 않으며, `main`의 push를 취소하지 않는다는 규칙(ADR-014)은 그대로입니다([ADR-034](ADR.md#adr-034-배포-구성과-운영-설정값의-관리)).
- **반영을 되돌리는 일은 자동화하지 않습니다.** 되돌릴 때에는 사람이 Cloud Run의 이전 리비전으로 트래픽을 옮기거나, 고친 코드를 다시 합칩니다. 이전 리비전으로 트래픽을 옮겨 두면 그 뒤의 반영과 `scripts/prod_env.py`가 만든 새 리비전은 트래픽을 받지 않으므로, 두 스크립트는 트래픽을 옮기지 않고 실패로 끝나며 트래픽을 최신 리비전으로 돌리는 명령(`gcloud run services update-traffic diegesis-be --to-latest`)을 알립니다. 되돌린 이유가 해결되면 그 명령으로 트래픽을 돌립니다.

CI가 쓰는 값은 아래와 같이 GitHub에 등록합니다. 이 값들은 코드에 적지 않습니다(ADR-014). 운영의 설정값(`.env.prod`의 값)은 GitHub에 등록하지 않습니다(3.6절).

| 종류 | 이름 | 값 |
| --- | --- | --- |
| secret | `DOCKERHUB_USERNAME` | Docker Hub의 사용자 이름 |
| secret | `DOCKERHUB_TOKEN` | Docker Hub에서 발급한, Read & Write 권한을 가진 액세스 토큰 |
| variable | `DOCKERHUB_IMAGE` | 이미지의 전체 이름. 예를 들면 `<사용자 이름>/diegesis-be`와 같습니다. |
| variable | `GCP_WORKLOAD_IDENTITY_PROVIDER` | Workload Identity Federation 제공자의 전체 이름. `projects/<프로젝트 번호>/locations/global/workloadIdentityPools/github/providers/diegesis-be`의 꼴입니다. |
| variable | `GCP_DEPLOY_SERVICE_ACCOUNT` | 배포용 서비스 계정의 이메일인 `be-deploy@diegesis-front.iam.gserviceaccount.com` |

### 3.8 백업과 로그

- 평가 기록은 MVP의 가장 중요한 결과물이므로, 데이터베이스를 얼마나 자주 백업하고 어디에 보관할지 정해야 합니다.
- 서버의 로그를 어디에서 볼지, 오류가 났을 때 알림을 받을지 정해야 합니다.

### 3.9 GCP 무료 크레딧을 쓸 경우에 따져 볼 점

GCP의 무료 크레딧으로 비용을 감당한다면 아래 내용을 추가로 확인해야 합니다. 무료 범위의 구체적인 숫자는 자주 바뀌므로, 결정하는 시점에 GCP의 공식 안내를 직접 확인해야 합니다.

- 신규 계정에 주는 무료 크레딧의 금액과 사용 기한을 확인해야 합니다.
- 크레딧과 무관하게 계속 무료인 범위가 무엇인지, 그리고 그 범위가 우리가 쓰는 리전(백엔드의 asia-southeast1, 프론트엔드의 asia-northeast3)에서도 적용되는지 확인해야 합니다.
- 계정이나 프로젝트를 옮길 일이 생기면 운영 환경을 다시 세웁니다. 이때 다시 만들어야 하는 것은 Cloud Run의 서비스와 Job, Secret Manager의 값(`.env.prod`에서 다시 반영합니다), Artifact Registry의 원격 저장소 `dockerhub`, 서비스 계정과 Workload Identity Federation, GitHub의 variables, 도메인 연결, Google 로그인 설정입니다. 컨테이너 이미지(Docker Hub), 데이터베이스(Neon), 음원 파일(Cloudflare R2)은 GCP 밖에 있으므로 옮기지 않아도 됩니다.
- 실사용 테스트 기간(2026년 12월 21일부터 27일까지) 도중에 계정을 옮기는 일이 생기지 않도록 크레딧의 기한을 일정과 맞춰야 합니다.

### 3.10 Spotify 연결 설정

지정 곡을 Spotify로 재생하기 위한 설정입니다. 이렇게 정한 이유는 [ADR-073](ADR.md#adr-073-spotify-연결의-흐름과-토큰의-저장)과 [ADR-074](ADR.md#adr-074-로컬에서-spotify-연결을-쓸-때의-프론트엔드-주소)에 있습니다.

- **앱:** Spotify 개발자 대시보드(`https://developer.spotify.com/dashboard`)에 백엔드 담당자의 Spotify 계정으로 만든 앱 하나를 로컬과 운영이 함께 씁니다. 앱이 쓰는 API로 Web API와 Web Playback SDK를 고릅니다. 앱의 Client ID와 비밀값은 백엔드의 설정값으로 둡니다([CONFIGURATION.md 3.7절](CONFIGURATION.md#37-spotify-연결)).
- **Personal 등급:** 이 앱은 Spotify의 Personal 등급에 둡니다. 그 위의 Business 등급은 사업자 확인을 받아야 해서 신청하지 않습니다([DECISIONS.md](DECISIONS.md)의 D-67). Personal 등급에는 아래의 제한이 있습니다.
  - 앱을 만든 계정과, 대시보드의 사용자 관리(User Management)에 이름과 Spotify 계정의 이메일을 등록한 사람만 이 앱으로 Spotify의 API를 쓸 수 있습니다. 다섯 명까지 등록할 수 있고, 앱을 만든 계정은 등록하지 않아도 되며 다섯 명에 세지 않습니다. 등록할 사람은 팀과 정합니다(DECISIONS.md의 "팀과 합의해야 할 것").
  - 등록하는 이메일은 그 사람의 Spotify 계정에 적힌 이메일과 글자 하나까지 같아야 합니다. 다르면 등록했더라도 등록되지 않은 계정으로 다뤄집니다.
  - 등록되지 않은 계정도 Spotify의 동의 화면까지는 지나갑니다. 백엔드는 연결할 때 그것을 확인해 연결을 저장하지 않습니다([API.md 4.13절](API.md#413-spotify-연결)).
  - 곡 전체를 재생하려면 듣는 사람의 Spotify 계정이 Premium이어야 합니다. 베이직 요금제로 재생되는 것은 백엔드 담당자의 계정으로 확인했습니다(2026-12-08).
  - 앱을 만든 계정의 Premium 구독이 끊기면 앱 전체가 멈춥니다. 실사용 테스트가 끝날 때까지 백엔드 담당자의 구독을 유지합니다.
- **돌아올 주소:** 대시보드의 Redirect URIs에 아래 두 주소를 등록합니다. 백엔드는 설정값 `FRONTEND_URL` 뒤에 `/api/spotify/callback`을 붙여 돌아올 주소를 만들며, Spotify는 등록된 주소와 글자 하나까지 같은 주소만 받습니다. Spotify는 `localhost`를 받지 않으므로 로컬의 주소는 `127.0.0.1`입니다.

  | 환경 | 돌아올 주소 |
  | --- | --- |
  | 로컬 | `http://127.0.0.1:5173/api/spotify/callback` |
  | 운영 | `https://diegesis-fe-fcfmer236q-du.a.run.app/api/spotify/callback` |

- **로컬에서 Spotify 연결을 쓸 때:** `FRONTEND_URL`을 `http://127.0.0.1:5173`으로 두고 프론트엔드를 그 주소로 엽니다(CONFIGURATION.md 3.7절). 이 주소에서도 로그인과 음원 재생이 되도록 다음 두 가지를 등록해 둡니다.
  - Google 콘솔의 OAuth 클라이언트에 돌아올 주소 `http://127.0.0.1:5173/api/auth/google/callback`을 더합니다(3.5절).
  - 음원 버킷의 CORS 규칙에 출처 `http://127.0.0.1:5173`을 더합니다(3.3절).
- **운영의 프론트엔드 주소가 바뀌면:** 돌아올 주소를 새 주소 뒤에 `/api/spotify/callback`을 붙인 것으로 다시 등록합니다(3.5절).
- **테스트가 끝난 뒤:** 저장된 Spotify 연결을 SQL로 지웁니다. 지우는 SQL은 [README](../README.md)에 있습니다. 사용자는 그 전에도 화면에서 연결을 스스로 끊을 수 있습니다([DECISIONS.md](DECISIONS.md)의 D-69).

## 4. 결정에 필요한 정보와 그 정보를 가진 사람

| 필요한 정보 | 알려 줄 사람 |
| --- | --- |
| 프론트엔드를 GCP의 어느 서비스에 올릴지, 그리고 그 서비스가 `/api` 요청을 어디로 넘겨줄 수 있는지 | 프론트엔드 담당 |
| 음악 목록의 규모, 음원 파일의 형식, 산출물 묶음의 실제 크기 | AI팀 |
| 쓸 수 있는 예산과 계정, Google 로그인 클라이언트를 만들 계정 | 팀 전체, 팀장 |
