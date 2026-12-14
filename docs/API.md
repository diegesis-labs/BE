---
title: API(프론트엔드 연동 규약)
description: 프론트엔드가 백엔드를 호출할 때 지켜야 하는 공통 규칙과 엔드포인트별 요청·응답 형식을 예시와 함께 정의하는 문서다.
---

# API

이 문서는 프론트엔드와 백엔드가 주고받는 요청과 응답의 약속을 정의합니다. 왜 이런 방식을 골랐는지는 [ADR-005](ADR.md#adr-005-프론트엔드와의-api-연동-방식)와 [ADR-006](ADR.md#adr-006-로그인과-접근-제한)에, 로그인과 허용 목록의 세부는 [ADR-024](ADR.md#adr-024-허용-목록의-관리와-확인), [ADR-025](ADR.md#adr-025-google-로그인-흐름의-세부), [ADR-027](ADR.md#adr-027-로그인-흐름과-로그인-상태의-보안-보강)에, 요청들이 어떤 순서로 오가는지는 [ARCHITECTURE.md](ARCHITECTURE.md#3-책을-읽는-동안의-흐름)에, 낯선 용어의 뜻은 [GLOSSARY.md](GLOSSARY.md)에 있습니다.

이 문서의 엔드포인트는 구현 전에 작성한 초안입니다. 서버가 구현된 뒤에는 서버가 자동으로 만들어 내는 OpenAPI 문서(`/api/openapi.json`)가 세부 형식의 기준이 되며, 이 문서는 전체 흐름과 규칙을 설명하는 역할을 맡습니다.

## 1. 프론트엔드가 남겨 둔 합의 항목에 대한 답

프론트엔드 레포의 `docs/architecture.md`에는 백엔드와 합의해야 할 항목 다섯 가지가 남아 있습니다. 각 항목에 대한 백엔드의 답은 다음과 같습니다.

| 프론트엔드의 질문 | 백엔드의 답 |
| --- | --- |
| API 기본 경로와 로컬 포트 | 모든 경로에 `/api` 접두사를 붙이고, 로컬 개발 서버는 `8080` 포트를 씁니다. 프론트엔드의 현재 설정과 같으므로 고칠 것이 없습니다. |
| 인증 방식 | 쿠키 방식을 씁니다. 백엔드가 Google 로그인을 처리한 다음, 스크립트가 읽을 수 없는 쿠키를 브라우저에 심습니다. 프론트엔드는 지금처럼 `credentials: 'include'`로 요청하면 됩니다. |
| 에러 응답 형식 | `{ "code", "message", "detail" }` 형식을 씁니다. 자세한 내용은 아래 2.3절에 있습니다. |
| API 스펙 공유 방식 | 서버가 `/api/openapi.json`으로 OpenAPI 문서를 제공합니다. 프론트엔드는 이 문서에서 TypeScript 타입을 자동으로 생성할 수 있으며, 같은 내용을 브라우저에서 `/api/docs`로 볼 수 있습니다. |
| 헬스체크 엔드포인트 | `GET /api/health`이며, `{ "status": "ok" }`를 응답합니다. |

## 2. 공통 규칙

### 2.1 요청과 응답의 형식

- 요청과 응답의 본문은 JSON이며, 필드 이름은 `snake_case`로 씁니다.
- 시각은 UTC 기준의 ISO 8601 문자열로 표현합니다. 예를 들면 `"2026-12-01T12:05:00Z"`와 같습니다. 응답의 시각은 초 단위까지 담고 `Z`로 끝나며, 초보다 작은 값은 버립니다([ADR-055](ADR.md#adr-055-응답에-담는-시각의-정밀도)).
- 길이와 위치는 밀리초 단위의 정수로 표현하며, 필드 이름 끝에 `_ms`를 붙입니다.
- 번호에는 필드 이름 끝에 `_no`를, 인덱스에는 `_idx`를 붙입니다. 예를 들어 `chapter_no`는 1부터 세고, `first_sentence_idx`는 0부터 셉니다. 다만 목록의 항목이 자기 자신의 인덱스를 담을 때에는 `idx`라고만 씁니다. 번호와 인덱스의 뜻은 [GLOSSARY.md](GLOSSARY.md#표기와-관련된-용어)에, 이렇게 정한 이유는 [ADR-017](ADR.md#adr-017-번호와-인덱스의-구분)에 있습니다.

### 2.2 로그인 상태

로그인에 성공하면 백엔드가 쿠키를 심고, 그 뒤의 모든 요청은 쿠키로 사용자를 식별합니다. 그래서 프론트엔드는 토큰을 저장하거나 요청 헤더에 붙일 필요가 없습니다.

쿠키 방식이 안정적으로 동작하려면 배포 환경에서 주소가 완전히 같아야 하며, 프론트엔드는 언제나 상대 경로 /api/...로 호출해야 합니다. 이 조건에 대한 설명은 [INFRA.md](INFRA.md)에 있습니다.

3절의 표에서 권한이 "로그인한 사용자"나 "관리자"인 경로를 보호된 경로라고 부릅니다. 보호된 경로의 요청은 매번 아래 순서로 관문을 거칩니다. 백엔드는 허용 목록을 기억해 두지 않고 요청마다 데이터베이스에서 확인하므로, 허용 목록에서 빠진 사람은 이미 로그인한 상태여도 다음 요청부터 막힙니다([ADR-024](ADR.md#adr-024-허용-목록의-관리와-확인)). 그리고 그 사람을 허용 목록에 다시 넣어도 옛 로그인 상태는 통과하지 못하므로, 다시 로그인해야 합니다([ADR-027](ADR.md#adr-027-로그인-흐름과-로그인-상태의-보안-보강)).

```mermaid
sequenceDiagram
  participant FE as 프론트엔드
  participant BE as 백엔드 (관문)
  participant DB as PostgreSQL
  actor OP as 운영자 (백엔드 담당자)

  FE->>BE: 보호된 경로를 요청 (Cookie: diegesis_session)
  alt 쿠키가 없음
    BE-->>FE: 401 NOT_AUTHENTICATED
  else 쿠키가 있음
    BE->>DB: 쿠키 값의 해시로 만료되지 않은 로그인 상태를 조회
    alt 로그인 상태가 없거나 만료됨
      BE-->>FE: 401 NOT_AUTHENTICATED
    else 로그인 상태가 있음
      BE->>DB: 그 사용자의 이메일로 허용 목록을 조회
      alt 허용 목록에 없음
        BE-->>FE: 403 NOT_ALLOWED
      else 허용 목록에 들어간 시각보다 먼저 만든 로그인 상태
        BE-->>FE: 401 NOT_AUTHENTICATED
      else 관리자 경로인데 역할이 user
        BE-->>FE: 403 ADMIN_ONLY
      else 통과
        BE-->>FE: 그 경로의 응답
      end
    end
  end
  OP->>DB: SQL로 허용 목록이나 역할을 바꿈
  Note over BE,DB: 서버를 다시 띄우지 않아도 다음 요청부터 바뀐 목록이 적용됩니다.
```

관문이 거절할 때의 응답과 프론트엔드가 할 일은 다음과 같습니다. 응답의 본문은 2.3절의 형식을 따릅니다.

| 응답 | 언제 받는가 | 프론트엔드가 할 일 |
| --- | --- | --- |
| `401 NOT_AUTHENTICATED` | 쿠키가 없거나, 백엔드가 모르는 값이거나, 로그인 상태가 만료됐을 때. 그리고 허용 목록에서 빠졌다가 다시 들어간 사람이 그 전에 만든 로그인 상태로 요청했을 때 | 로그인 화면(`/login`)으로 보냅니다. |
| `403 NOT_ALLOWED` | 로그인 상태는 있지만 그 이메일이 허용 목록에 없을 때. 로그인한 뒤에 허용 목록에서 빠진 경우입니다. | 허용 목록 밖 안내 화면(`/login?error=NOT_ALLOWED`)으로 보냅니다. |
| `403 ADMIN_ONLY` | 역할이 `user`인 사람이 관리자 경로를 호출했을 때 | 관리자 화면을 보여 주지 않습니다. 역할은 `GET /api/me`(4.3절)로 미리 알 수 있습니다. |

허용 목록은 관리 API 없이 데이터베이스에 SQL로 넣고 빼며, 그 SQL은 [README](../README.md#허용-목록에-사람-넣고-빼기)에 있습니다.

### 2.3 에러 응답

요청이 실패하면 백엔드는 알맞은 HTTP 상태 코드와 함께 아래 형식의 본문을 응답합니다.

| 필드 | 설명 |
| --- | --- |
| `code` | 프로그램이 분기하는 데 쓰는 식별자입니다. 대문자와 밑줄로 씁니다. |
| `message` | 사람이 읽을 수 있는 설명입니다. 화면에 그대로 보여 주어도 됩니다. |
| `detail` | 추가 정보가 있을 때에만 들어갑니다. 예를 들어 어느 필드가 잘못됐는지를 담습니다. |

```json
{
  "code": "VALIDATION_ERROR",
  "message": "요청 형식이 올바르지 않습니다.",
  "detail": [{ "field": "first_sentence_idx", "reason": "0 이상의 정수여야 합니다." }]
}
```

검증 오류(`VALIDATION_ERROR`)의 `detail`은 `{ "field", "reason" }`의 목록이며, 두 값은 언제나 문자열입니다. `field`는 잘못된 필드의 이름이고, 안쪽의 필드는 점으로 잇습니다. 예를 들어 `item.price`와 같으며, 목록 안의 항목은 `extras.0.price`처럼 그 항목의 인덱스를 넣습니다. 본문이 JSON으로 읽히지 않거나 본문 전체의 모양이 틀려서 특정 필드를 가리킬 수 없으면 `field`는 빈 문자열 `""`입니다.

```json
{
  "code": "VALIDATION_ERROR",
  "message": "요청 형식이 올바르지 않습니다.",
  "detail": [{ "field": "", "reason": "JSON decode error" }]
}
```

자주 쓰이는 에러 코드는 다음과 같습니다.

| HTTP 상태 | `code` | 언제 발생하는가 |
| --- | --- | --- |
| 400 | `VALIDATION_ERROR` | 요청의 형식이나 값이 잘못됐을 때 |
| 401 | `NOT_AUTHENTICATED` | 로그인하지 않았거나 로그인 상태가 만료됐을 때 (2.2절) |
| 403 | `NOT_ALLOWED` | 허용 목록에 없는 계정일 때 (2.2절) |
| 403 | `ADMIN_ONLY` | 관리자만 쓸 수 있는 경로를 일반 사용자가 호출했을 때 (2.2절) |
| 403 | `ORIGIN_MISMATCH` | 상태를 바꾸는 요청이 프론트엔드가 아닌 출처에서 왔을 때 (2.4절) |
| 404 | `NOT_FOUND` | 요청한 책, 챕터, 선곡 기록 등이 없을 때 |
| 404 | `SPOTIFY_NOT_CONNECTED` | Spotify를 연결하지 않은 사용자가 Spotify의 토큰을 요청했을 때 (4.13절) |
| 405 | `METHOD_NOT_ALLOWED` | 경로는 있지만 그 메서드로는 호출할 수 없을 때 |
| 422 | `BUNDLE_INVALID` | 올린 산출물 묶음이 규격에 어긋날 때 (4.9절) |
| 500 | `INTERNAL_ERROR` | 서버 내부에서 예상하지 못한 문제가 생겼을 때 |

위 표에 없는 상태 코드로 응답할 때에는 그 HTTP 상태의 영문 이름을 대문자와 밑줄로 쓴 값을 `code`로 씁니다. 예를 들어 409이면 `CONFLICT`입니다.

OpenAPI 문서(`/api/openapi.json`, `/api/docs`)에는 엔드포인트마다 그 엔드포인트가 낼 수 있는 오류가 상태 코드별로 모두 실려 있습니다([ADR-052](ADR.md#adr-052-openapi-문서에-경로가-내는-오류-응답을-모두-싣는다)).

- `code`마다 스키마가 하나이고, 그 스키마의 `code`는 값 하나로 고정되어 있습니다. 같은 상태 코드에 `code`가 여럿이면 `anyOf`로 묶여 있습니다.
- `500 INTERNAL_ERROR`는 모든 엔드포인트에, `403 ORIGIN_MISMATCH`는 `GET`, `HEAD`, `OPTIONS`가 아닌 모든 엔드포인트에 실립니다.
- 없는 경로의 `404`와 경로에 없는 메서드의 `405`는 어느 엔드포인트의 응답도 아니므로 실리지 않습니다.

### 2.4 상태를 바꾸는 요청의 출처 확인

백엔드는 `GET`, `HEAD`, `OPTIONS`를 뺀 모든 요청에서, 그 요청이 프론트엔드의 화면에서 왔는지 확인합니다. 다른 사이트의 화면이 사용자의 쿠키를 실어 상태를 바꾸는 요청을 보내는 것(CSRF)을 막기 위해서입니다([ADR-027](ADR.md#adr-027-로그인-흐름과-로그인-상태의-보안-보강)). 확인하는 순서는 다음과 같습니다.

1. `Origin` 헤더가 있으면, 그 출처(스킴, 호스트, 포트)가 설정값 `FRONTEND_URL`과 같아야 합니다. `Origin`이 `null`이면 거절합니다.
2. `Origin` 헤더가 없으면, `Referer` 헤더의 출처가 `FRONTEND_URL`과 같아야 합니다.
3. 두 헤더가 모두 없으면 거절합니다.

거절할 때에는 `403 ORIGIN_MISMATCH`를 2.3절의 형식으로 응답합니다. 이 확인은 관문(2.2절)보다 먼저, 공개 경로를 포함한 모든 경로에 걸립니다. 그래서 다른 사이트에서 온 로그아웃 요청도 거절됩니다. 이 확인을 끄는 설정은 없습니다.

프론트엔드가 할 일은 없습니다. 브라우저는 `GET`과 `HEAD`가 아닌 요청에 `Origin`을 자동으로 붙이고, 프론트엔드의 개발 서버와 호스팅은 `/api` 요청을 넘길 때 `Origin`을 바꾸지 않기 때문입니다. 다만 백엔드의 주소로 직접 연 API 문서(`http://localhost:8080/api/docs`)에서 상태를 바꾸는 요청을 보내면, 출처가 달라서 거절됩니다. 이때에는 프론트엔드의 주소로 연 API 문서(`http://localhost:5173/api/docs`)를 씁니다. 명령줄에서 호출할 때에는 `Origin` 헤더를 직접 붙입니다.

```http
POST /api/auth/logout
Origin: http://localhost:5173
Cookie: diegesis_session=EViRNy6gNGLqNHYCTW4x_31HEbe5gZOm1Uf02Q0SiQM
```

이 확인이 상태를 바꾸는 요청을 지키므로, 상태를 바꾸는 경로는 `GET`으로 만들지 않습니다. 예외는 Google 로그인의 두 경로(4.2절)와 Spotify가 연결의 결과를 돌려주는 경로(4.13절)입니다. Google 로그인의 두 경로는 `state`, `nonce`, PKCE로, Spotify의 경로는 `state`로 보호합니다.

## 3. 엔드포인트 목록

| 메서드와 경로 | 용도 | 권한 |
| --- | --- | --- |
| [`GET /api/health`](#41-헬스체크) | 서버가 살아 있는지 확인합니다. | 누구나 |
| [`GET /api/auth/google/login`](#42-로그인과-로그아웃) | Google 로그인 화면으로 이동시킵니다. | 누구나 |
| [`GET /api/auth/google/callback`](#42-로그인과-로그아웃) | Google이 로그인 결과를 돌려주는 주소입니다. | Google만 호출 |
| [`POST /api/auth/logout`](#42-로그인과-로그아웃) | 로그아웃합니다. | 누구나 |
| [`GET /api/me`](#43-내-정보) | 내 정보를 조회합니다. | 로그인한 사용자 |
| [`GET /api/me/settings`](#44-선곡-설정) | 내 선곡 설정(임베딩 모델)과 고를 수 있는 모델의 목록을 조회합니다. | 로그인한 사용자 |
| [`PUT /api/me/settings`](#44-선곡-설정) | 내 선곡 설정(임베딩 모델)을 바꿉니다. | 로그인한 사용자 |
| [`GET /api/books`](#45-책-목록과-책-정보) | 책 목록을 조회합니다. | 로그인한 사용자 |
| [`GET /api/books/{book_id}`](#45-책-목록과-책-정보) | 책 한 권의 정보와 챕터 목록을 조회합니다. | 로그인한 사용자 |
| [`GET /api/books/{book_id}/chapters/{chapter_no}`](#46-챕터-본문) | 챕터의 본문을 조회합니다. | 로그인한 사용자 |
| [`POST /api/books/{book_id}/position`](#47-위치-알림) | 화면에 보이는 문장의 범위를 알리고, 곡을 어떻게 할지 응답받습니다. | 로그인한 사용자 |
| [`PUT /api/books/{book_id}/last-position`](#47-위치-알림) | 이 책에서 읽은 위치를 저장합니다. | 로그인한 사용자 |
| [`POST /api/recommendations/{id}/events`](#48-반응-기록) | 재생, 좋아요, 싫어요 같은 반응을 기록합니다. | 로그인한 사용자 |
| [`POST /api/admin/bundles`](#49-관리자-산출물-묶음-적재) | 산출물 묶음을 올립니다. | 관리자 |
| [`GET /api/admin/exports/recommendations`](#410-관리자-평가-자료-내보내기) | 선곡 기록을 CSV로 내려받습니다. | 관리자 |
| [`GET /api/admin/exports/playback-events`](#410-관리자-평가-자료-내보내기) | 반응 기록을 CSV로 내려받습니다. | 관리자 |
| [`GET /api/admin/books`](#411-관리자-적재된-책-조회) | 적재된 책의 목록을 조회합니다. | 관리자 |
| [`GET /api/admin/books/{book_id}`](#411-관리자-적재된-책-조회) | 책 한 권의 정보와 버전 목록을 조회합니다. | 관리자 |
| [`GET /api/admin/books/{book_id}/versions/{version_no}`](#411-관리자-적재된-책-조회) | 버전 하나에 저장된 챕터 목록과 개수를 조회합니다. | 관리자 |
| [`GET /api/admin/books/{book_id}/versions/{version_no}/chapters/{chapter_no}`](#411-관리자-적재된-책-조회) | 버전 하나의 챕터 본문과 그 챕터에 걸친 장면을 조회합니다. | 관리자 |
| [`GET /api/admin/tracks`](#412-관리자-적재된-음악-조회) | 적재된 곡의 목록을 조회합니다. | 관리자 |
| [`GET /api/admin/tracks/{track_id}`](#412-관리자-적재된-음악-조회) | 곡 하나의 정보, 버전 목록, 서명된 음원 주소를 조회합니다. | 관리자 |
| [`GET /api/admin/tracks/{track_id}/versions/{version_no}`](#412-관리자-적재된-음악-조회) | 버전 하나에 저장된 구간을 조회합니다. | 관리자 |
| [`POST /api/spotify/connect`](#413-spotify-연결) | Spotify 연결을 시작하고, 브라우저를 보낼 Spotify의 동의 화면 주소를 받습니다. | 로그인한 사용자 |
| [`GET /api/spotify/callback`](#413-spotify-연결) | Spotify가 연결의 결과를 돌려주는 주소입니다. | Spotify가 돌려보낸 로그인한 사용자 |
| [`POST /api/spotify/token`](#413-spotify-연결) | Spotify로 곡을 재생할 때 쓰는 access token을 받습니다. | 로그인한 사용자 |
| [`DELETE /api/spotify/connection`](#413-spotify-연결) | Spotify 연결을 끊습니다. | 로그인한 사용자 |

권한이 "관리자"인 경로는 프론트엔드의 관리자 화면이 호출합니다. 관리자 화면도 다른 화면과 같은 쿠키로 로그인 상태를 보내며, 백엔드는 허용 목록에서 역할이 `admin`인 사람의 요청만 처리합니다. 허용 목록을 조회하거나 바꾸는 API는 없습니다([ADR-024](ADR.md#adr-024-허용-목록의-관리와-확인)).

## 4. 엔드포인트별 형식과 예시

이 절은 모든 엔드포인트를 같은 틀로 적습니다. 엔드포인트 하나가 가장 바깥의 항목이고, 그 아래에 **Request Header**, **Request Body**, **Response Body**를 들여 써서 차례로 적습니다. 응답에 눈여겨볼 헤더가 있는 엔드포인트에는 **Response Header**를, 덧붙일 설명이 있는 엔드포인트에는 **설명**을 추가로 적습니다. 그리고 백엔드가 요청을 받아서 응답하기까지의 순서를 시퀀스 다이어그램으로 그린 **동작 순서**를 적습니다. 동작 순서는 그 엔드포인트를 만드는 Epic의 계약을 정할 때 더합니다. 동작 순서는 이 문서에만 그리며, Epic 문서는 이 그림을 가리키기만 합니다([DECISIONS.md](DECISIONS.md)의 D-56).

예시를 읽을 때에는 다음 네 가지를 알아 두면 됩니다.

- `Cookie` 헤더의 `diegesis_session`은 로그인 상태를 담은 쿠키이며, 예시에 적힌 값은 형태를 보여 주기 위한 것입니다. 이 헤더는 프론트엔드가 `credentials: 'include'`로 요청하면 브라우저가 자동으로 붙이므로, 프론트엔드 코드가 직접 다루지 않습니다.
- `Content-Type: application/json` 헤더는 요청에 JSON 본문이 있을 때에만 붙입니다.
- `GET`과 `HEAD`가 아닌 요청에는 브라우저가 `Origin` 헤더를 자동으로 붙이며, 백엔드는 이 값을 확인합니다(2.4절). 예시에서는 로그아웃에만 적고 나머지에서는 생략합니다.
- 요청이 실패했을 때의 응답은 모든 엔드포인트가 2.3절의 형식을 따르므로, 이 절에서는 성공했을 때의 응답만 적습니다. 엔드포인트마다 어떤 상태와 `code`로 실패할 수 있는지는 OpenAPI 문서에 있습니다(2.3절).

### 4.1 헬스체크

- **`GET /api/health`**: 서버가 살아 있는지 확인합니다.
  - **Request Header**: 필요한 헤더가 없습니다. 로그인하지 않아도 호출할 수 있습니다.
  - **Request Body**: 없습니다.
  - **Response Body** (`200 OK`)

    ```json
    { "status": "ok" }
    ```

### 4.2 로그인과 로그아웃

로그인은 화면 이동으로 이루어지며, 프론트엔드가 JSON을 주고받지 않습니다. 순서는 다음과 같습니다.

1. 프론트엔드가 브라우저를 `/api/auth/google/login`으로 이동시킵니다.
2. 백엔드가 브라우저를 Google 로그인 화면으로 보냅니다. 이때 Google에 요청하는 정보는 이름, 이메일, 프로필(`openid`, `email`, `profile`)뿐입니다.
3. 사용자가 로그인하면 Google이 브라우저를 `{FRONTEND_URL}/api/auth/google/callback`으로 돌려보냅니다. 이 주소는 프론트엔드의 주소이며, 프론트엔드의 개발 서버나 호스팅이 `/api` 요청을 백엔드로 넘겨줍니다. `FRONTEND_URL`은 백엔드의 설정값입니다([CONFIGURATION.md 3.1절](CONFIGURATION.md#31-서버)).
4. 백엔드는 로그인 결과를 확인하고, 브라우저를 아래 표의 프론트엔드 주소 가운데 하나로 보냅니다. 쿠키는 로그인에 성공했을 때에만 심습니다.

| 프론트엔드의 주소 | 언제 보내지는가 | 프론트엔드가 보여 줄 것 |
| --- | --- | --- |
| `/` | 허용 목록에 있는 계정으로 로그인했을 때 | 첫 화면 |
| `/login?error=NOT_ALLOWED` | Google 로그인은 됐지만 그 이메일이 허용 목록에 없을 때 | 테스트 참가자만 쓸 수 있다는 안내 |
| `/login?error=LOGIN_FAILED` | 로그인이 끝나지 못했을 때. 사용자가 Google 동의 화면에서 취소했거나, 로그인을 시작한 브라우저와 결과를 받은 브라우저가 다르거나, Google이 이메일을 확인하지 않은 계정이거나, 이 이메일로 전에 로그인한 Google 계정과 다른 계정이거나, Google과 통신하다 실패한 경우입니다. | 다시 로그인해 달라는 안내 |

로그인 뒤에 돌아가는 곳은 언제나 첫 화면입니다. 실패의 자세한 원인은 주소에 담지 않고 백엔드의 로그에만 남깁니다([ADR-025](ADR.md#adr-025-google-로그인-흐름의-세부)).

각 엔드포인트의 형식은 다음과 같습니다.

- **`GET /api/auth/google/login`**: 브라우저를 Google 로그인 화면으로 이동시킵니다.
  - **Request Header**: 필요한 헤더가 없습니다. 프론트엔드는 이 주소를 `fetch`로 호출하지 않고, 브라우저의 주소를 이 주소로 바꿉니다.
  - **Request Body**: 없습니다.
  - **Response Header** (`302 Found`): 세 가지 값을 쿠키에 담아 두고 브라우저를 Google로 보냅니다. `state`는 로그인을 시작한 브라우저와 결과를 받은 브라우저가 같은지 확인하는 값이고, `nonce`는 Google이 돌려줄 ID 토큰을 이 로그인에 묶는 값이며, `code_verifier`는 Google이 돌려줄 `code`를 이 브라우저에 묶는 값(PKCE)입니다. 인가 주소에는 `state`, `nonce`, 그리고 `code_verifier`로 만든 `code_challenge`를 붙입니다.

    ```http
    Location: https://accounts.google.com/o/oauth2/v2/auth?client_id=...&redirect_uri=http%3A%2F%2Flocalhost%3A5173%2Fapi%2Fauth%2Fgoogle%2Fcallback&response_type=code&scope=openid%20email%20profile&state={state}&nonce={nonce}&code_challenge={code_challenge}&code_challenge_method=S256
    Set-Cookie: diegesis_oauth_state={state}.{nonce}.{code_verifier}; HttpOnly; SameSite=Lax; Path=/api/auth/google; Max-Age=600
    ```

  - **Response Body**: 없습니다.
  - **설명**
    - `state`, `nonce`, `code_verifier`는 서로 다른 값이며, 셋 모두 `secrets.token_urlsafe(32)`로 만든 43자의 base64url 문자열입니다. base64url 문자에는 `.`이 없으므로, 쿠키에서는 세 값을 `.`으로 이어 붙입니다.
    - `code_challenge`는 `code_verifier`의 SHA-256을 패딩 없는 base64url로 바꾼 값입니다. `code_challenge_method`는 언제나 `S256`이며, `plain`은 쓰지 않습니다.
  - **동작 순서**

    ```mermaid
    sequenceDiagram
      actor U as 사용자
      participant B as 브라우저 (프론트엔드)
      participant BE as 백엔드
      participant G as Google

      U->>B: 로그인 버튼을 누른다
      B->>BE: GET /api/auth/google/login (화면 이동)
      BE->>BE: 임의의 state, nonce, code_verifier를 만든다
      BE-->>B: 302 Location: Google 로그인 화면 (state, nonce, code_challenge)<br/>Set-Cookie: diegesis_oauth_state (state.nonce.code_verifier)
      B->>G: Google 로그인 화면을 연다
    ```

- **`GET /api/auth/google/callback`**: Google이 로그인 결과를 돌려주는 주소입니다. 프론트엔드가 직접 호출하지 않습니다.
  - **Request Header**: 로그인을 시작할 때 심은 `diegesis_oauth_state` 쿠키를 브라우저가 붙입니다. 전에 로그인한 적이 있는 브라우저라면 `diegesis_session` 쿠키도 함께 붙습니다. 로그인 결과는 Google이 주소 뒤에 붙여 주는 `code`와 `state` 쿼리로 전달됩니다.

    ```http
    GET /api/auth/google/callback?code=4/0AeaYSH...&state={state}
    Cookie: diegesis_oauth_state={state}.{nonce}.{code_verifier}
    ```

    사용자가 Google 동의 화면에서 취소하면 `code` 대신 `error` 쿼리가 옵니다.

    ```http
    GET /api/auth/google/callback?error=access_denied&state={state}
    ```

  - **Request Body**: 없습니다.
  - **Response Header** (`302 Found`): 어느 경우든 `diegesis_oauth_state` 쿠키를 지웁니다. 허용 목록에 있는 계정이라면 로그인 상태의 쿠키를 심고 프론트엔드의 첫 화면으로 보냅니다.

    ```http
    Location: http://localhost:5173/
    Set-Cookie: diegesis_session=EViRNy6gNGLqNHYCTW4x_31HEbe5gZOm1Uf02Q0SiQM; HttpOnly; SameSite=Lax; Path=/; Max-Age=1209600
    Set-Cookie: diegesis_oauth_state=; Max-Age=0; Path=/api/auth/google
    ```

    허용 목록에 없는 계정이라면 로그인 상태의 쿠키를 심지 않고 아래 주소로 보냅니다. 로그인이 실패했을 때에는 `error=LOGIN_FAILED`로 보냅니다.

    ```http
    Location: http://localhost:5173/login?error=NOT_ALLOWED
    Set-Cookie: diegesis_oauth_state=; Max-Age=0; Path=/api/auth/google
    ```

  - **Response Body**: 없습니다.
  - **설명**
    - `Max-Age`는 로그인 상태가 유지되는 시간이며, 설정값 `LOGIN_SESSION_TTL_HOURS`로 정합니다([CONFIGURATION.md 3.3절](CONFIGURATION.md#33-로그인)). 위 예시는 기본값인 14일입니다.
    - `FRONTEND_URL`이 `https`로 시작하면 두 쿠키에 `Secure`가 더 붙습니다. 로컬의 `FRONTEND_URL`은 `http://localhost:5173`이므로 붙지 않습니다([CONFIGURATION.md 3.1절](CONFIGURATION.md#31-서버)).
    - 로그인 상태의 쿠키 값은 `secrets.token_urlsafe(32)`로 만든 43자의 base64url 문자열이며, 데이터베이스에는 그 SHA-256만 저장합니다.
    - 만료 시각은 로그인한 시각에 `LOGIN_SESSION_TTL_HOURS`를 더한 시각이며, 로그인 상태를 써도 늘어나지 않습니다([ARCHITECTURE.md 6절](ARCHITECTURE.md#6-데이터-모델)).
    - `state`와 `nonce`는 `hmac.compare_digest`로 비교하며, 어느 한쪽이 비어 있으면 맞지 않는 것으로 봅니다.
    - Google에서 받은 ID 토큰은 다음을 모두 확인합니다. `iss`는 `https://accounts.google.com`이나 `accounts.google.com`이고, `aud`는 `GOOGLE_CLIENT_ID`이며, `azp`가 있으면 그것도 `GOOGLE_CLIENT_ID`입니다. `exp`는 지금보다 뒤이고, `nonce`는 쿠키의 `nonce`와 같으며, `sub`와 `email`은 비어 있지 않습니다. ID 토큰은 Google의 토큰 엔드포인트가 돌려준 응답에서만 받으므로 서명은 확인하지 않습니다([ADR-027](ADR.md#adr-027-로그인-흐름과-로그인-상태의-보안-보강)).
    - 사용자는 이메일과 Google 계정의 식별자(`sub`)의 쌍으로 식별합니다. 처음 로그인할 때 이 쌍을 `users`에 저장하며, 그 뒤에 이메일만 같거나 `sub`만 같은 행이 있으면 로그인을 거부합니다.
  - **동작 순서**

    ```mermaid
    sequenceDiagram
      participant B as 브라우저 (프론트엔드)
      participant BE as 백엔드
      participant G as Google
      participant DB as PostgreSQL

      G-->>B: 302 Location: {FRONTEND_URL}/api/auth/google/callback
      B->>BE: GET /api/auth/google/callback?code&state<br/>(Cookie: diegesis_oauth_state, 있으면 diegesis_session)
      alt error 쿼리가 있음, 또는 state 쿠키가 세 부분이 아니거나, state가 비었거나 쿼리의 state와 다름
        BE-->>B: 302 /login?error=LOGIN_FAILED
      else state가 맞음
        BE->>G: code를 토큰으로 교환 (클라이언트 비밀값, code_verifier 포함)
        G-->>BE: ID 토큰 (sub, 이메일, email_verified, 이름, nonce)
        alt 교환에 실패, ID 토큰의 클레임(iss, aud, azp, exp, nonce, sub, email)이 맞지 않음, 또는 email_verified가 false
          BE-->>B: 302 /login?error=LOGIN_FAILED
        else 신원이 확인됨
          BE->>DB: 소문자로 바꾼 이메일로 허용 목록을 조회
          alt 허용 목록에 없음
            BE-->>B: 302 /login?error=NOT_ALLOWED (users에 등록하지 않음)
          else 허용 목록에 있음
            BE->>DB: 이메일이나 google_sub가 같은 users 행을 조회
            alt 이메일만 같거나 google_sub만 같은 행이 있음
              BE-->>B: 302 /login?error=LOGIN_FAILED (users와 login_sessions를 바꾸지 않고 로그에 남김)
            else 둘 다 같은 행이 있거나, 둘 다 같은 행이 없음
              Note over BE,DB: 아래의 쓰기는 한 트랜잭션입니다.
              BE->>DB: users에 등록하거나 이름을 갱신 (같은 이메일이나 google_sub의 행이 이미 있으면 만들지 않음)
              opt 등록하려는데 겹친 요청이 같은 이메일이나 google_sub의 행을 먼저 만들었음
                BE->>DB: 이메일이나 google_sub가 같은 users 행을 다시 조회
                Note over BE,DB: 둘 다 같은 행이면 그 사용자로 이어서 로그인합니다.<br/>한쪽만 같으면 아무것도 쓰지 않고 302 /login?error=LOGIN_FAILED로 끝냅니다.
              end
              BE->>DB: 요청의 diegesis_session이 가리키는 행과 그 사용자의 만료된 행을 지움
              BE->>BE: 임의의 쿠키 값을 만든다
              BE->>DB: login_sessions에 쿠키 값의 해시와 만료 시각(지금 + TTL)을 저장
              BE-->>B: 302 / (Set-Cookie: diegesis_session)
            end
          end
        end
      end
      Note over B,BE: 302 응답은 모두 diegesis_oauth_state 쿠키를 지웁니다.
      Note over B,DB: 데이터베이스에 닿지 못하거나 쓰기를 커밋하지 못하면 500 INTERNAL_ERROR입니다.<br/>이때에는 쿠키를 심지도 지우지도 않습니다(ADR-030).
    ```

- **`POST /api/auth/logout`**: 로그아웃합니다.
  - **Request Header**: `Origin`은 브라우저가 붙입니다(2.4절).

    ```http
    Origin: http://localhost:5173
    Cookie: diegesis_session=EViRNy6gNGLqNHYCTW4x_31HEbe5gZOm1Uf02Q0SiQM
    ```

  - **Request Body**: 없습니다.
  - **Response Header** (`204 No Content`): 브라우저에 남아 있는 쿠키를 심을 때와 같은 이름, 경로, 속성으로 지웁니다. `FRONTEND_URL`이 `https`이면 `Secure`도 붙습니다(ADR-027).

    ```http
    Set-Cookie: diegesis_session=; HttpOnly; SameSite=Lax; Path=/; Max-Age=0
    ```

  - **Response Body**: 없습니다.
  - **설명**: 이 경로는 관문(2.2절)을 거치지 않지만, 출처 확인(2.4절)은 거칩니다. 출처가 맞으면 쿠키가 없거나 이미 무효인 상태로 호출해도, 허용 목록에서 빠진 사람이 호출해도 `204`를 응답합니다. 그래서 프론트엔드는 로그인 상태를 확인하지 않고 로그아웃을 호출해도 됩니다. 로그아웃은 요청에 붙은 쿠키의 로그인 상태만 지우며, 같은 사람이 다른 기기에서 만든 로그인 상태는 그대로 둡니다.
  - **동작 순서**

    ```mermaid
    sequenceDiagram
      participant FE as 프론트엔드
      participant BE as 백엔드
      participant DB as PostgreSQL

      FE->>BE: POST /api/auth/logout (Origin, Cookie: diegesis_session)
      alt 출처가 FRONTEND_URL과 다름 (2.4절)
        BE-->>FE: 403 ORIGIN_MISMATCH (행을 지우지 않음)
      else 출처가 맞음
        opt 쿠키가 있음
          BE->>DB: 쿠키 값의 해시로 login_sessions의 행을 지움 (없으면 그대로 둠)
        end
        BE-->>FE: 204 (diegesis_session 쿠키를 지우는 Set-Cookie)
      end
    ```

### 4.3 내 정보

- **`GET /api/me`**: 로그인한 사용자 자신의 정보를 조회합니다.
  - **Request Header**

    ```http
    Cookie: diegesis_session=EViRNy6gNGLqNHYCTW4x_31HEbe5gZOm1Uf02Q0SiQM
    ```

  - **Request Body**: 없습니다.
  - **Response Body** (`200 OK`)

    ```json
    {
      "id": "0b9f6c1e-2c8a-4f5e-9a51-3d0c7b1e2f44",
      "email": "reader@example.com",
      "display_name": "독자",
      "role": "user"
    }
    ```

  - **설명**
    - `role`은 `user` 또는 `admin`이며, 허용 목록에 적힌 역할입니다. SQL로 역할을 바꾸면 다음 요청부터 바뀐 값이 나옵니다.
    - `display_name`은 Google 계정의 이름이며, 로그인할 때마다 갱신합니다.
    - 프론트엔드는 이 경로로 로그인했는지(`401`이면 로그인 전)와 관리자 화면을 보여 줄지(`role`)를 판단할 수 있습니다.
  - **동작 순서**

    ```mermaid
    sequenceDiagram
      participant FE as 프론트엔드
      participant BE as 백엔드
      participant DB as PostgreSQL

      FE->>BE: GET /api/me (Cookie: diegesis_session)
      Note over BE,DB: 2.2절의 관문을 거칩니다. 통과하지 못하면 401이나 403을 응답합니다.
      BE->>DB: 로그인 상태의 사용자와 허용 목록의 역할을 조회
      BE-->>FE: 200 (id, email, display_name, role)
    ```

### 4.4 선곡 설정

- **`GET /api/me/settings`**: 내 선곡 설정을 조회합니다.
  - **Request Header**

    ```http
    Cookie: diegesis_session=EViRNy6gNGLqNHYCTW4x_31HEbe5gZOm1Uf02Q0SiQM
    ```

  - **Request Body**: 없습니다.
  - **Response Body** (`200 OK`)

    ```json
    {
      "embedding_model": "muq-mulan",
      "available_embedding_models": ["muq-mulan", "laion-clap-music"]
    }
    ```

  - **설명**
    - `embedding_model`은 선곡에 쓰는 임베딩 모델의 이름입니다. 사용자가 설정을 바꾸기 전에는 기본값이 들어 있습니다.
    - `available_embedding_models`는 고를 수 있는 임베딩 모델의 이름 목록이며, 백엔드에 등록된 모델이 모두 들어 있습니다. 모델은 백엔드 담당자가 데이터베이스에 직접 등록합니다([ADR-043](ADR.md#adr-043-임베딩-모델의-허용-목록)).
    - 선곡 방식은 장면에 맞춘 선곡 한 가지뿐이므로, 사용자가 바꿀 수 있는 것은 임베딩 모델뿐입니다([ADR-021](ADR.md#adr-021-선곡-방식의-추상화를-없애고-설정에는-임베딩-모델만-둔다)).

- **`PUT /api/me/settings`**: 내 선곡 설정을 바꿉니다.
  - **Request Header**

    ```http
    Cookie: diegesis_session=EViRNy6gNGLqNHYCTW4x_31HEbe5gZOm1Uf02Q0SiQM
    Content-Type: application/json
    ```

  - **Request Body**

    ```json
    { "embedding_model": "laion-clap-music" }
    ```

  - **Response Body** (`200 OK`): 바뀐 뒤의 설정을 조회할 때와 같은 형식으로 응답합니다.

    ```json
    {
      "embedding_model": "laion-clap-music",
      "available_embedding_models": ["muq-mulan", "laion-clap-music"]
    }
    ```

  - **설명**: `embedding_model`이 등록되지 않은 모델의 이름이면 `400 VALIDATION_ERROR`를 응답합니다.

### 4.5 책 목록과 책 정보

- **`GET /api/books`**: 책 목록을 조회합니다.
  - **Request Header**

    ```http
    Cookie: diegesis_session=EViRNy6gNGLqNHYCTW4x_31HEbe5gZOm1Uf02Q0SiQM
    ```

  - **Request Body**: 없습니다.
  - **Response Body** (`200 OK`)

    ```json
    {
      "books": [
        {
          "id": "sample-novel",
          "title": "견본 소설",
          "author": "견본 작가",
          "language": "ko",
          "chapter_count": 3
        }
      ]
    }
    ```

  - **설명**
    - 책은 처음 적재한 순서대로 나옵니다. 같은 책을 다시 적재해도 순서는 바뀌지 않습니다. 목록을 나누어 받는 방법(페이지네이션)은 없으며, 적재된 책이 없으면 `books`는 빈 목록입니다.
    - `chapter_count`는 최신 버전의 챕터 수입니다.
    - `author`는 묶음에 저자를 적지 않았으면 `null`입니다([AI_CONTRACT.md 4.1절](AI_CONTRACT.md#41-manifestjson)).
    - 이렇게 정한 이유는 [ADR-054](ADR.md#adr-054-책-조회-api의-세부)에 있습니다.
  - **동작 순서**

    ```mermaid
    sequenceDiagram
      participant FE as 프론트엔드
      participant BE as 백엔드
      participant DB as PostgreSQL

      FE->>BE: GET /api/books (Cookie: diegesis_session)
      Note over BE,DB: 2.2절의 관문을 거칩니다. 통과하지 못하면 401이나 403을 응답합니다.
      BE->>DB: 책과 최신 버전의 챕터 수를 처음 적재한 순서로 조회
      BE-->>FE: 200 (books)
    ```

- **`GET /api/books/{book_id}`**: 책 한 권의 정보와 챕터 목록을 조회합니다.
  - **Request Header**

    ```http
    Cookie: diegesis_session=EViRNy6gNGLqNHYCTW4x_31HEbe5gZOm1Uf02Q0SiQM
    ```

  - **Request Body**: 없습니다.
  - **Response Body** (`200 OK`)

    ```json
    {
      "id": "sample-novel",
      "title": "견본 소설",
      "author": "견본 작가",
      "language": "ko",
      "version_no": 2,
      "chapters": [
        { "chapter_no": 1, "title": "제1장", "first_sentence_idx": 0, "last_sentence_idx": 511 },
        { "chapter_no": 2, "title": "제2장", "first_sentence_idx": 512, "last_sentence_idx": 1040 }
      ],
      "last_position": { "chapter_no": 1, "first_sentence_idx": 412 }
    }
    ```

  - **Response Body** (`404 Not Found`): `book_id`의 책이 없으면 2.3절의 `NOT_FOUND`를 응답합니다.
  - **설명**
    - 응답은 언제나 최신 버전의 내용입니다. `version_no`는 그 버전의 번호이며, 같은 책이 다시 적재되면 커집니다. 프론트엔드는 챕터 본문(4.6절) 응답의 `version_no`가 이 값과 다르면 책이 다시 적재된 것으로 보고 책 정보를 다시 받습니다.
    - `author`는 묶음에 저자를 적지 않았으면 `null`입니다([AI_CONTRACT.md 4.1절](AI_CONTRACT.md#41-manifestjson)).
    - `last_position`은 사용자가 이 책을 마지막으로 읽은 위치입니다. 프론트엔드가 `PUT /api/books/{book_id}/last-position`(4.7절)으로 저장한 `chapter_no`와 `first_sentence_idx`이며, 저장한 적이 없는 책이라면 `null`입니다. 프론트엔드는 이 챕터를 열고 이 문장이 보이는 페이지부터 보여 줍니다.
    - 읽은 위치는 책의 버전과 함께 저장하지 않습니다. 그래서 읽은 위치를 저장한 뒤에 책이 다시 적재되어도, 최신 버전에 그 번호의 챕터가 있고 `first_sentence_idx`가 그 챕터의 문장 범위 안에 있으면 저장된 값을 그대로 응답합니다. 다시 적재하면서 문장을 나눈 방식이 달라졌다면, 같은 인덱스가 가리키는 문장은 전과 다를 수 있습니다.
    - 최신 버전에 그 번호의 챕터가 없거나 `first_sentence_idx`가 그 챕터의 문장 범위 밖이면 `last_position`은 `null`입니다.
    - `book_id`의 형식은 따로 검사하지 않습니다. 책 ID의 형식에 맞지 않는 값도 그런 책이 없는 것이므로 `404`입니다.
    - 이렇게 정한 이유는 [ADR-054](ADR.md#adr-054-책-조회-api의-세부)에 있습니다.
  - **동작 순서**

    ```mermaid
    sequenceDiagram
      participant FE as 프론트엔드
      participant BE as 백엔드
      participant DB as PostgreSQL

      FE->>BE: GET /api/books/{book_id} (Cookie: diegesis_session)
      Note over BE,DB: 2.2절의 관문을 거칩니다. 통과하지 못하면 401이나 403을 응답합니다.
      BE->>DB: 책과 최신 버전, 그 버전의 챕터 목록을 조회
      alt 책이 없음
        BE-->>FE: 404 NOT_FOUND
      else 책이 있음
        BE->>DB: 이 사용자가 이 책에서 읽은 위치를 조회
        BE->>BE: 읽은 위치가 최신 버전의 챕터 범위 안에 있는지 확인
        BE-->>FE: 200 (책 정보, version_no, chapters, last_position)
      end
    ```

### 4.6 챕터 본문

- **`GET /api/books/{book_id}/chapters/{chapter_no}`**: 챕터의 본문을 조회합니다.
  - **Request Header**

    ```http
    Cookie: diegesis_session=EViRNy6gNGLqNHYCTW4x_31HEbe5gZOm1Uf02Q0SiQM
    ```

  - **Request Body**: 없습니다.
  - **Response Body** (`200 OK`)

    ```json
    {
      "book_id": "sample-novel",
      "version_no": 2,
      "chapter_no": 1,
      "title": "제1장",
      "paragraphs": [
        {
          "paragraph_idx": 0,
          "sentences": [
            { "idx": 0, "text": "기차가 역을 빠져나가자 창밖으로 낮은 지붕들이 천천히 흘러갔다." },
            { "idx": 1, "text": "나는 이마를 유리창에 기댄 채 한동안 아무 생각도 하지 않았다." }
          ]
        },
        {
          "paragraph_idx": 1,
          "sentences": [
            { "idx": 2, "text": "옆자리의 라디오에서 오래된 노래가 작게 흘러나오기 시작했다." }
          ]
        }
      ]
    }
    ```

  - **Response Body** (`404 Not Found`): `book_id`의 책이 없거나, 그 책의 최신 버전에 `chapter_no`의 챕터가 없으면 2.3절의 `NOT_FOUND`를 응답합니다. `chapter_no`가 `0` 이하이거나 마지막 챕터의 번호보다 큰 경우가 여기에 해당합니다.
  - **Response Body** (`400 Bad Request`): `chapter_no`가 정수가 아니면 2.3절의 `VALIDATION_ERROR`를 응답합니다.
  - **설명**
    - 응답은 언제나 최신 버전의 본문이며, `version_no`는 그 버전의 번호입니다(4.5절).
    - 본문은 문단의 목록이고, 각 문단은 문장의 목록입니다. 문단의 `paragraph_idx`는 챕터 안에서 0부터 세고, 문장마다 붙은 `idx`는 문장 인덱스입니다.
    - 프론트엔드는 이 구조를 바탕으로 직접 페이지를 나누며, 한 페이지에 보이는 첫 문장과 마지막 문장의 `idx`를 기억해 두었다가 4.7절의 위치 알림 요청에 씁니다.
    - 장면의 경계는 이 응답에 들어 있지 않습니다. 어느 장면의 곡을 틀지는 백엔드가 판단하기 때문입니다.
  - **동작 순서**

    ```mermaid
    sequenceDiagram
      participant FE as 프론트엔드
      participant BE as 백엔드
      participant DB as PostgreSQL

      FE->>BE: GET /api/books/{book_id}/chapters/{chapter_no} (Cookie: diegesis_session)
      Note over BE,DB: 2.2절의 관문을 거칩니다. 통과하지 못하면 401이나 403을 응답합니다.
      alt chapter_no가 정수가 아님
        BE-->>FE: 400 VALIDATION_ERROR
      else 정수임
        BE->>DB: 책의 최신 버전에서 그 번호의 챕터를 조회
        alt 책이나 챕터가 없음
          BE-->>FE: 404 NOT_FOUND
        else 있음
          BE-->>FE: 200 (book_id, version_no, chapter_no, title, paragraphs)
        end
      end
    ```

### 4.7 위치 알림

이 절의 두 경로는 리더에서 화면이 바뀔 때 프론트엔드가 호출합니다. 위치 알림은 곡을 어떻게 할지를 응답하고, 읽은 위치의 저장은 책을 다시 열 때 이어서 읽을 자리를 남깁니다. 두 경로는 서로 영향을 주지 않습니다.

- **`POST /api/books/{book_id}/position`**: 화면에 보이는 문장의 범위를 알리고, 곡을 어떻게 할지 응답받습니다. 곡이 필요한 화면의 범위로 호출하며, 지금 화면뿐 아니라 다음 화면의 범위로 미리 호출해도 됩니다. 이 경로는 읽은 위치를 저장하지 않습니다.
  - **Request Header**

    ```http
    Cookie: diegesis_session=EViRNy6gNGLqNHYCTW4x_31HEbe5gZOm1Uf02Q0SiQM
    Content-Type: application/json
    ```

  - **Request Body**

    ```json
    {
      "chapter_no": 1,
      "first_sentence_idx": 412,
      "last_sentence_idx": 431,
      "current_recommendation_id": "8a2f4b1c-3d5e-4f6a-9b7c-0d1e2f3a4b5c"
    }
    ```

    | 요청 필드 | 설명 |
    | --- | --- |
    | `chapter_no` | 알리는 화면이 속한 챕터의 번호입니다. |
    | `first_sentence_idx` | 그 화면에 보이는 첫 문장의 문장 인덱스입니다. |
    | `last_sentence_idx` | 그 화면에 보이는 마지막 문장의 문장 인덱스입니다. |
    | `current_recommendation_id` | 지금 재생 중인 후보의 `recommendation_id`입니다. 재생 중인 곡이 없다면 `null`을 보냅니다. 구간이 끝나서 멈췄거나, 후보를 모두 싫어요로 넘겨서 틀 곡이 없는 경우도 여기에 해당합니다. 다만 끝까지 재생한 지정 곡은 재생 중인 것으로 보고 그 후보의 값을 계속 보냅니다(재생 규칙 2번). |

  - **Response Body** (`200 OK`): 응답의 `action`은 아래 두 가지 가운데 하나이며, 프론트엔드는 이 값에 따라 동작합니다.

    | `action` | 뜻 | 프론트엔드가 할 일 |
    | --- | --- | --- |
    | `play` | 이 장면의 후보 목록입니다. | 지금 재생 중인 곡을 멈추고, 아래의 재생 규칙에 따라 후보 가운데 하나를 재생합니다. 멈추지 않는 경우가 재생 규칙 2번에 하나 있습니다. |
    | `keep` | 지금 재생 중인 곡이 이 장면의 곡이거나, 화면에 보이는 범위에 장면이 없습니다. | 지금 재생 중인 곡을 그대로 둡니다. 재생 중인 곡이 없으면 아무것도 틀지 않습니다. |

    새 후보 목록을 받을 때(`play`)의 응답은 다음과 같습니다. 첫 후보는 지정 곡이고, 뒤의 두 후보는 장면의 벡터로 고른 구간입니다.

    ```json
    {
      "action": "play",
      "candidates": [
        {
          "recommendation_id": "2f6c1d7e-9a4b-4c3d-8e5f-6a7b8c9d0e1f",
          "selection_reason": "designated",
          "track": {
            "id": null,
            "title": "Norwegian Wood (This Bird Has Flown)",
            "artist": "The Beatles",
            "spotify_track_id": "0aB1cD2eF3gH4iJ5kL6mN7",
            "audio_url": null,
            "audio_url_expires_at": null,
            "duration_ms": null,
            "segment": null,
            "license": null,
            "attribution": null,
            "liked": false,
            "disliked": false
          }
        },
        {
          "recommendation_id": "c41e7a90-6b2d-4f0a-b1c3-9e8d7f6a5b40",
          "selection_reason": "embedding",
          "track": {
            "id": "track_0001100",
            "title": "Quiet Streets",
            "artist": "Example Artist",
            "spotify_track_id": null,
            "audio_url": "https://0123456789abcdef0123456789abcdef.r2.cloudflarestorage.com/diegesis-music/audio/track_0001100.mp3?X-Amz-Algorithm=AWS4-HMAC-SHA256&X-Amz-Date=20261201T120000Z&X-Amz-Expires=3600&X-Amz-Signature=3f9a1c",
            "audio_url_expires_at": "2026-12-01T13:00:00Z",
            "duration_ms": 184000,
            "segment": { "start_ms": 42500, "end_ms": 96000 },
            "license": "CC-BY-NC-SA-3.0",
            "attribution": "Quiet Streets by Example Artist, CC BY-NC-SA 3.0",
            "liked": false,
            "disliked": false
          }
        },
        {
          "recommendation_id": "7b2d9e41-0c5a-4d8f-a6b3-2e1f0d9c8b7a",
          "selection_reason": "embedding",
          "track": {
            "id": "track_0001734",
            "title": "Grey Afternoon",
            "artist": "Another Artist",
            "spotify_track_id": null,
            "audio_url": "https://0123456789abcdef0123456789abcdef.r2.cloudflarestorage.com/diegesis-music/audio/track_0001734.mp3?X-Amz-Algorithm=AWS4-HMAC-SHA256&X-Amz-Date=20261201T120000Z&X-Amz-Expires=3600&X-Amz-Signature=8c2e4d",
            "audio_url_expires_at": "2026-12-01T13:00:00Z",
            "duration_ms": 212000,
            "segment": { "start_ms": 90000, "end_ms": 120000 },
            "license": "CC-BY-4.0",
            "attribution": "Grey Afternoon by Another Artist, CC BY 4.0",
            "liked": true,
            "disliked": false
          }
        }
      ]
    }
    ```

    후보는 뽑힌 이유(`selection_reason`)와 관계없이 같은 모양이며, `track`의 필드 가운데 그 후보에 해당하지 않는 것은 `null`입니다([ADR-069](ADR.md#adr-069-지정-곡-후보의-형식과-순서)).

    | `track`의 필드 | `embedding`인 후보 | `designated`인 후보 |
    | --- | --- | --- |
    | `id` | 우리 음악 목록의 곡 ID입니다. | `null` |
    | `title` | 곡의 제목입니다. | 책 묶음에 적힌 곡의 제목입니다. |
    | `artist` | 곡의 아티스트입니다. | 책 묶음에 적힌 아티스트입니다. 묶음에 없으면 `null`입니다. |
    | `spotify_track_id` | `null` | 그 곡의 Spotify 트랙 ID입니다. 영문 대소문자와 숫자로 된 22자입니다. |
    | `audio_url`, `audio_url_expires_at` | 서명된 음원 주소와 그 주소가 만료되는 시각입니다. | `null` |
    | `duration_ms` | 곡의 길이입니다. | `null` |
    | `segment` | 구간이 시작하는 위치와 끝나는 위치입니다. | `null` |
    | `license`, `attribution` | 라이선스의 SPDX 식별자와 저작자 표기입니다. | `null` |
    | `liked` | 사용자가 그 곡에 좋아요를 누른 상태인지입니다. | 사용자가 그 Spotify 곡에 좋아요를 누른 상태인지입니다. |
    | `disliked` | 사용자가 그 구간에 싫어요를 누른 상태인지입니다. 어느 장면에서 눌렀는지는 보지 않습니다. | 사용자가 그 Spotify 곡에 싫어요를 누른 상태인지입니다. 어느 장면에서 눌렀는지는 보지 않습니다. |

    위 예시의 `spotify_track_id`는 형태를 보여 주기 위한 값이며 실제 곡의 ID가 아닙니다.

    장면이 그대로이거나 화면에 장면이 없을 때(`keep`)의 응답은 다음과 같습니다.

    ```json
    { "action": "keep" }
    ```

  - **Response Body** (`404 Not Found`): `book_id`의 책이 없거나, 그 책의 최신 버전에 `chapter_no`의 챕터가 없으면 2.3절의 `NOT_FOUND`를 응답합니다. 챕터를 찾는 규칙은 4.6절과 같습니다.
  - **Response Body** (`400 Bad Request`): 아래의 경우에 2.3절의 `VALIDATION_ERROR`를 응답합니다.
    - 본문이 JSON이 아니거나, 필드가 빠졌거나, `chapter_no`와 두 문장 인덱스가 정수가 아닌 경우입니다.
    - `current_recommendation_id`가 `null`도 아니고 UUID의 형식도 아닌 경우입니다.
    - `first_sentence_idx`나 `last_sentence_idx`가 `chapter_no` 챕터의 범위, 곧 4.5절 응답에 있는 그 챕터의 `first_sentence_idx`부터 `last_sentence_idx`까지를 벗어난 경우입니다.
    - `first_sentence_idx`가 `last_sentence_idx`보다 큰 경우입니다.
    - 문장 인덱스가 범위를 벗어났거나 순서가 뒤바뀐 경우에는, 2.3절의 `detail`에 `chapter_no` 챕터의 범위를 벗어난 필드마다 항목을 하나씩 `first_sentence_idx`, `last_sentence_idx`의 순서로 담습니다. 두 값이 모두 그 챕터의 범위 안인데 `first_sentence_idx`가 `last_sentence_idx`보다 크면, `field`가 `last_sentence_idx`인 항목 하나를 담습니다.

  - **프론트엔드의 재생 규칙**: 후보 가운데 무엇을 틀지는 프론트엔드가 아래 규칙으로 정합니다([ADR-020](ADR.md#adr-020-위치-알림은-후보-k개를-돌려주고-프론트엔드가-재생할-곡을-고른다), [ADR-069](ADR.md#adr-069-지정-곡-후보의-형식과-순서)).
    1. `selection_reason`이 `designated`인 후보가 있으면 그 후보를 먼저 재생합니다. `designated`인 후보가 여럿이면 목록의 순서가 우선순위입니다. 맨 앞의 것을 재생하고, 그 곡을 재생할 수 없을 때에만 다음 `designated`인 후보로 넘어갑니다. `designated`인 후보가 없거나 모두 재생할 수 없으면 `embedding`인 후보 가운데 하나를 무작위로 골라 재생합니다.
    2. `designated`인 후보는 `track.spotify_track_id`의 곡을 Spotify로 재생합니다. 곡의 처음부터 한 번 재생하고, 끝나면 멈춥니다. 곡이 끝났다고 해서 다음 후보를 이어서 틀지 않습니다. 이 후보는 Spotify를 연결한 사용자에게만 재생할 수 있습니다. Spotify를 연결하지 않은 사용자와 곡 전체를 재생할 수 없는 계정에서는 재생할 수 없는 후보로 보고 1번에 따라 다음 후보로 넘어갑니다([DECISIONS.md](DECISIONS.md)의 D-70, D-72). 재생하는 방법은 4.13절의 "프론트엔드가 지정 곡을 재생하는 방법"에 있습니다. 지정 곡에는 아래 두 가지가 더 적용됩니다([DECISIONS.md](DECISIONS.md)의 D-73).
       - 끝까지 재생한 뒤에도, 다음 `play`를 받을 때까지 그 후보의 `recommendation_id`를 `current_recommendation_id`로 계속 보냅니다. 그래서 같은 장면을 읽는 동안에는 `keep`을 받아 그 곡이 다시 나오지 않고 다른 곡도 나오지 않습니다. 다른 장면에 이르면 `play`를 받습니다.
       - 이 후보가 아직 재생되고 있을 때 `play`를 받았는데, 1번에 따라 재생할 후보가 같은 곡이면(`designated`이고 `track.spotify_track_id`가 같으면) 멈추지 않고 그대로 이어 재생합니다. 그 뒤의 위치 알림과 반응 기록에는 새로 받은 후보의 `recommendation_id`를 보내며, 이어 재생을 시작할 때 새 후보의 `started`를 보냅니다(4.8절).
    3. `embedding`인 후보는 구간이 시작하는 위치(`segment.start_ms`)에서 재생을 시작하고, 구간이 끝나는 위치(`segment.end_ms`)에서 멈춥니다. 구간이 끝났다고 해서 다음 후보를 이어서 틀지 않습니다.
    4. Spotify의 곡과 우리 음원을 동시에 틀지 않으며, 한쪽에서 다른 쪽으로 넘어갈 때 크로스페이드로 잇지 않습니다. 앞의 곡을 멈춘 뒤에 다음 곡을 시작합니다. 그리고 `designated`인 후보를 재생하는 동안에는 Spotify가 출처임을 표시하고, 그 곡의 Spotify 주소(`https://open.spotify.com/track/{spotify_track_id}`)로 가는 링크를 보여 줍니다([DECISIONS.md](DECISIONS.md)의 D-69). 이는 모두 [Spotify의 개발 정책](https://developer.spotify.com/policy)에 의한 것입니다. 
    5. 사용자가 재생 중인 후보에 싫어요를 누르면 그 후보의 반응 기록으로 `disliked`를 보내고(4.8절), 음악을 멈추지 않고 다음 후보를 재생합니다([DECISIONS.md](DECISIONS.md)의 D-46, D-74, D-75).
       - `designated`인 후보에 싫어요를 눌렀다면 그 후보를 재생할 수 없는 후보로 보고 1번에 따라 넘어갑니다. 곧 목록에서 다음 `designated`인 후보를 재생하고, 남은 것이 없으면 `embedding`인 후보 가운데 하나를 무작위로 골라 재생합니다.
       - `embedding`인 후보에 싫어요를 눌렀다면 아직 틀지 않은 `embedding`인 후보 가운데 하나를 무작위로 골라 재생합니다.
    6. 후보를 모두 싫어요로 넘겼다면, 다음 위치 알림을 보낼 때까지 곡을 틀지 않습니다.
    7. `candidates`가 빈 목록이면 6번과 같이 다룹니다.
    8. `liked`는 응답을 만든 순간의 상태입니다. 사용자가 좋아요를 누르거나 취소하면 반응 기록으로 `liked`나 `unliked`를 보내고(4.8절), 프론트엔드가 들고 있는 후보 가운데 같은 곡의 표시를 직접 바꿉니다. 같은 곡이란 `embedding`인 후보는 `track.id`가 같은 후보이고, `designated`인 후보는 `track.spotify_track_id`가 같은 후보입니다.

  - **설명**
    - 백엔드는 화면에 보이는 범위와 겹치는 장면 가운데 하나를 고릅니다. 고르는 우선순위는 [ARCHITECTURE.md 3절](ARCHITECTURE.md#3-책을-읽는-동안의-흐름)에 있습니다. 장면은 모든 문장을 덮지 않으므로 겹치는 장면이 하나도 없을 수 있으며, 그때에는 `keep`을 응답합니다.
    - 백엔드는 `current_recommendation_id`로 지금 재생 중인 곡이 어느 장면의 후보인지를 찾습니다. 그 장면이 이번에 고른 장면과 같다면 `keep`을 응답합니다. 반면에 `current_recommendation_id`가 `null`이면 장면이 같더라도 새 후보 목록을 `play`로 응답합니다. 프론트엔드는 재생 중인 곡이 없을 때 `null`을 보내며, 재생중인 음악 구간이 끝나서 멈춘 뒤와 후보를 모두 싫어요로 넘긴 뒤가 그런 때입니다. 그래서 독자가 같은 장면을 계속 읽고 있어도, 음악 구간이 끝난 뒤에 페이지를 넘기면 새 후보 목록을 받아 다시 곡이 나옵니다. 반면에 끝까지 재생한 지정 곡은 그 후보의 값을 계속 보내므로(재생 규칙 2번), 같은 장면에서는 `keep`을 받습니다. `current_recommendation_id`가 백엔드에 없는 선곡 기록이거나 다른 사용자의 기록이면 `null`을 보낸 것과 같이 다룹니다.
    - 프론트엔드는 쪽을 넘기자마자 곡을 틀 수 있도록, 다음 화면의 범위로 미리 호출해 응답을 받아 둘 수 있습니다. 다만 응답은 요청한 순간에 재생 중인 곡이 있었는지(`current_recommendation_id`)에 따라 달라지므로, 곡이 재생되는 동안 받아 둔 `keep`은 그 곡이 끝난 뒤에는 맞지 않습니다. 그래서 구간이 끝나거나 후보를 모두 싫어요로 넘겨서 재생 중인 곡이 없어지면, 받아 둔 응답을 버리고 `current_recommendation_id`를 `null`로 두어 다음 화면의 범위로 다시 호출합니다. 미리 받고서 넘어가지 않은 화면의 후보도 선곡 기록에 남으며, 후보 가운데 실제로 재생된 것은 4.10절의 방법으로 압니다.
    - `selection_reason`은 그 후보가 뽑힌 이유이며 `designated`와 `embedding` 두 값이 있습니다.
      - `designated`는 고른 장면의 본문에 직접 언급된 바로 그 곡, 곧 지정 곡입니다. 책 묶음에서 그 장면의 언급된 곡 가운데 Spotify 트랙 ID가 적힌 곡마다 후보가 하나이며, 묶음에 적힌 순서대로 목록의 맨 앞에 둡니다. Spotify 트랙 ID가 적히지 않은 곡은 후보가 되지 않습니다([AI_CONTRACT.md 4.3절](AI_CONTRACT.md#43-scenesjsonl)).      
      - `embedding`은 장면의 벡터와 가까워서 뽑힌 우리 음악 목록의 구간이고, `designated`인 후보의 뒤에 장면의 임베딩 벡터와 유사도가 높은 순서로 둡니다. 최대 k개이며, k는 설정값입니다([CONFIGURATION.md](CONFIGURATION.md#34-선곡)). `designated`인 후보는 이 수에 세지 않으므로, 후보는 `designated`, `embedding`을 모두 합쳐 k개보다 많을 수 있습니다.
      - 두 가지 후보가 모두 없으면 `candidates`는 빈 목록입니다.
    - 백엔드는 사용자가 Spotify를 연결했는지와 관계없이 `designated`인 후보를 똑같이 내줍니다. 그 곡을 어떤 방법으로 재생할지는 프론트엔드가 정합니다.
    - `embedding`인 후보는 그 사용자의 선곡 설정(4.4절)에 있는 임베딩 모델로 고릅니다. 선곡 설정이 구현되기 전에는 모든 사용자에게 설정값 `DEFAULT_EMBEDDING_MODEL`의 모델을 씁니다([CONFIGURATION.md](CONFIGURATION.md#34-선곡)). 고른 장면에 그 모델의 벡터가 없으면 `embedding`인 후보는 없습니다.
    - 좋아요와 싫어요는 후보를 고르는 데 쓰지 않습니다. 그래서 그 사용자가 싫어요한 구간과 Spotify 곡도 후보로 나오며, 그때 `disliked`가 `true`입니다([DECISIONS.md](DECISIONS.md)의 D-75). 같은 장면의 후보를 모두 싫어요로 넘긴 뒤 같은 장면에서 다시 `play`를 받으면, 같은 후보가 다시 올 수 있습니다. `liked`와 `disliked`는 응답을 만든 순간의 상태이며, 4.8절의 반응 기록으로 정해집니다.
    - `segment`는 그 후보의 구간 위치입니다. 프론트엔드는 곡의 맨 앞이 아니라 이 구간이 시작하는 위치(`start_ms`)부터 재생합니다.
    - 후보의 `recommendation_id`는 다음 위치 알림의 `current_recommendation_id`와 4.8절의 반응 기록에 씁니다.
    - `embedding`인 후보의 `license`와 `attribution`은 비어 있지 않습니다. `license`는 라이선스의 SPDX 식별자이며, 올 수 있는 값은 [AI_CONTRACT.md 3.2절](AI_CONTRACT.md#32-tracksjsonl)의 라이선스 목록입니다. 프론트엔드는 재생 중인 곡의 정보와 함께 `attribution`을 보여 줍니다.
    - `audio_url`은 서명된 주소입니다. 서명된 주소는 정해진 시간 동안만 유효한 임시 주소이며, 음원 파일은 이 주소로만 받을 수 있습니다. 그러므로 프론트엔드는 다음 세 가지를 지켜야 합니다.
      - `audio_url`을 저장해 두었다가 나중에 다시 쓰지 않습니다. 이 주소는 `audio_url_expires_at`에 적힌 시각이 지나면 쓸 수 없게 됩니다.
      - 주소를 고치거나 조립하지 않고 받은 그대로 씁니다. 주소의 일부를 바꾸면 서명이 맞지 않아서 요청이 거부됩니다. 위 예시는 형태를 보여 주기 위해 쿼리의 일부와 서명을 줄여 적은 것입니다.
      - 사용자가 곡을 오래 일시정지해 두었다가 다시 재생하는 경우처럼 주소가 만료된 뒤에 음원을 다시 받아야 한다면, `current_recommendation_id`를 `null`로 두고 위치 알림을 다시 보내서 새 후보 목록을 받습니다.
    - 운영 환경의 `audio_url`은 `https://<계정 ID>.r2.cloudflarestorage.com/<버킷 이름>/audio/<음원 파일의 이름>?<서명 쿼리>`의 형태입니다. 호스트는 Cloudflare 계정마다 하나로 정해져 있고 버킷 이름은 경로에 들어갑니다([ADR-062](ADR.md#adr-062-음원-저장소의-키와-올리는-방법-서명하는-도구)). 그래서 프론트엔드의 콘텐츠 보안 정책(CSP)은 `media-src`에 `https://*.r2.cloudflarestorage.com`을 허용해야 하며, 음원을 `fetch`로 직접 받아 다루면 `connect-src`에도 허용해야 합니다. 로컬에서 띄운 백엔드도 같은 버킷을 읽으므로, 로컬의 `audio_url`도 같은 형태입니다([ADR-064](ADR.md#adr-064-로컬에서도-r2의-음원-버킷을-읽는다)).
    - 음원 저장소는 프론트엔드에서 보내는 음원 요청을 CORS로 허용합니다. 허용하는 출처, 메서드, 헤더는 [INFRA.md 3.3절](INFRA.md#33-음원-저장소cloudflare-r2)의 CORS 규칙에 있습니다. 그래서 오디오 요소로 그대로 재생할 수 있고, 오디오 요소에 `crossOrigin="anonymous"`를 주어 Web Audio로 연결할 수도 있습니다. 우리 음원끼리는 크로스페이드로 이을 수 있지만, Spotify의 곡과는 잇지 않습니다(재생 규칙 4번).
    - 이렇게 정한 이유는 [ADR-072](ADR.md#adr-072-위치-알림의-판단-세부)에 있습니다.
  - **동작 순서**

    ```mermaid
    sequenceDiagram
      participant FE as 프론트엔드
      participant BE as 백엔드
      participant DB as PostgreSQL

      FE->>BE: POST /api/books/{book_id}/position (Cookie: diegesis_session)
      Note over BE,DB: 출처 확인(2.4절)과 관문(2.2절)을 거칩니다. 통과하지 못하면 403이나 401을 응답합니다.
      alt 본문의 형식이 틀림
        BE-->>FE: 400 VALIDATION_ERROR
      else 형식이 맞음
        BE->>DB: 책의 최신 버전과 그 챕터의 문장 범위를 조회
        alt 책이나 챕터가 없음
          BE-->>FE: 404 NOT_FOUND
        else 문장 인덱스가 챕터의 범위 밖이거나 순서가 뒤바뀜
          BE-->>FE: 400 VALIDATION_ERROR
        else 통과
          BE->>DB: 보이는 범위와 겹치는 최신 버전의 장면을 조회
          alt 겹치는 장면이 없음
            BE-->>FE: 200 (keep)
          else 장면이 있음
            BE->>BE: 우선순위에 따라 장면 하나를 선택
            opt current_recommendation_id가 있음
              BE->>DB: 이 사용자의 그 선곡 기록이 가리키는 장면을 조회
            end
            alt 그 장면이 방금 고른 장면과 같음
              BE-->>FE: 200 (keep)
            else 다른 장면이거나, 기록이 없거나, null임
              BE->>DB: 임베딩 모델과 장면의 벡터를 조회
              BE->>DB: 장면의 벡터와 가까운 구간 k개와 곡의 정보를 조회
              BE->>DB: 이 사용자가 후보의 곡과 Spotify 곡에 누른 좋아요, 후보의 구간과 Spotify 곡에 누른 싫어요를 조회
              BE->>BE: 지정 곡 후보를 맨 앞에 두고, 구간마다 서명된 음원 주소를 발급
              BE->>DB: 후보마다 선곡 기록을 저장하고 커밋
              Note over BE,DB: 한 후보 목록의 선곡 기록은 트랜잭션 하나로 저장합니다.<br/>저장하지 못하면 한 줄도 남지 않습니다.
              BE-->>FE: 200 (play, candidates)
            end
          end
        end
      end
    ```

- **`PUT /api/books/{book_id}/last-position`**: 이 책에서 읽은 위치를 저장합니다. 화면에 보이는 범위가 바뀔 때마다 지금 화면의 값으로 호출합니다.
  - **Request Header**

    ```http
    Cookie: diegesis_session=EViRNy6gNGLqNHYCTW4x_31HEbe5gZOm1Uf02Q0SiQM
    Content-Type: application/json
    ```

  - **Request Body**

    ```json
    { "chapter_no": 1, "first_sentence_idx": 412 }
    ```

    | 요청 필드 | 설명 |
    | --- | --- |
    | `chapter_no` | 지금 보고 있는 챕터의 번호입니다. |
    | `first_sentence_idx` | 지금 화면에 보이는 첫 문장의 문장 인덱스입니다. |

  - **Response Body**: `204 No Content`이며 본문이 없습니다.
  - **Response Body** (`404 Not Found`): `book_id`의 책이 없거나, 그 책의 최신 버전에 `chapter_no`의 챕터가 없으면 2.3절의 `NOT_FOUND`를 응답합니다. 챕터를 찾는 규칙은 4.6절과 같습니다.
  - **Response Body** (`400 Bad Request`): 아래의 경우에 2.3절의 `VALIDATION_ERROR`를 응답합니다.
    - 본문이 JSON이 아니거나, 필드가 빠졌거나, 두 값이 정수가 아닌 경우입니다.
    - `first_sentence_idx`가 `chapter_no` 챕터의 범위, 곧 4.5절 응답에 있는 그 챕터의 `first_sentence_idx`부터 `last_sentence_idx`까지를 벗어난 경우입니다.
    - `first_sentence_idx`가 `chapter_no` 챕터의 범위를 벗어난 경우에는, 2.3절의 `detail`에 `field`가 `first_sentence_idx`인 항목 하나를 담습니다.
  - **설명**
    - 저장한 값이 4.5절의 `last_position`입니다. 사용자와 책의 쌍마다 하나이며, 호출할 때마다 새 값으로 바뀝니다. 검증을 통과하지 못한 요청(`400`, `404`)은 저장된 값을 바꾸지 않습니다.
    - 위치 알림과는 서로 영향을 주지 않습니다. 위치 알림이 실패해도 읽은 위치는 저장되고, 다음 화면의 범위로 위치 알림을 미리 보내도 읽은 위치는 바뀌지 않습니다. 그래서 프론트엔드는 두 요청의 순서를 맞추지 않아도 됩니다.
    - 저장된 위치가 책 정보의 응답에 어떻게 나오는지, 책이 다시 적재되면 어떻게 되는지는 4.5절에 있습니다.
    - 이렇게 정한 이유는 [ADR-072](ADR.md#adr-072-위치-알림의-판단-세부)에 있습니다.
  - **동작 순서**

    ```mermaid
    sequenceDiagram
      participant FE as 프론트엔드
      participant BE as 백엔드
      participant DB as PostgreSQL

      FE->>BE: PUT /api/books/{book_id}/last-position (Cookie: diegesis_session)
      Note over BE,DB: 출처 확인(2.4절)과 관문(2.2절)을 거칩니다. 통과하지 못하면 403이나 401을 응답합니다.
      alt 본문의 형식이 틀림
        BE-->>FE: 400 VALIDATION_ERROR
      else 형식이 맞음
        BE->>DB: 책의 최신 버전과 그 챕터의 문장 범위를 조회
        alt 책이나 챕터가 없음
          BE-->>FE: 404 NOT_FOUND
        else 문장 인덱스가 챕터의 범위 밖
          BE-->>FE: 400 VALIDATION_ERROR
        else 통과
          BE->>DB: 이 사용자와 책의 읽은 위치를 넣거나 바꿈
          BE-->>FE: 204
        end
      end
    ```

### 4.8 반응 기록

- **`POST /api/recommendations/{id}/events`**: 재생, 좋아요, 싫어요 같은 반응을 기록합니다. 경로의 `id`는 반응이 가리키는 후보의 `recommendation_id`입니다(4.7절). `embedding`인 후보와 `designated`인 후보에 모두 보냅니다.
  - **Request Header**

    ```http
    Cookie: diegesis_session=EViRNy6gNGLqNHYCTW4x_31HEbe5gZOm1Uf02Q0SiQM
    Content-Type: application/json
    ```

  - **Request Body**

    ```json
    { "type": "disliked", "position_ms": 58200 }
    ```

    | 요청 필드 | 설명 |
    | --- | --- |
    | `type` | 반응의 종류입니다. 아래 표의 여섯 가지 가운데 하나를 보냅니다. |
    | `position_ms` | 그 순간의 재생 위치입니다. 0 이상 2147483647 이하의 정수이며, 구간 안에서의 위치가 아니라 **곡 전체에서의 위치**입니다. `embedding`인 후보는 `segment.start_ms`, `segment.end_ms`와 같은 기준이므로, 구간을 처음부터 재생하기 시작한 순간의 값은 `segment.start_ms`입니다. `designated`인 후보는 Spotify의 곡에서의 위치이며, Web Playback SDK가 알려 주는 재생 상태의 `position`을 그대로 보냅니다. |

    | `type` | 언제 보내는가 |
    | --- | --- |
    | `started` | 후보가 실제로 재생되기 시작했을 때 보냅니다. 여러 후보 가운데 실제로 재생된 것은 이 이벤트로 알 수 있습니다. 재생 중이던 지정 곡을 새로 받은 후보로 끊지 않고 이어 재생할 때(4.7절의 재생 규칙 2번)에도, 새 후보의 `recommendation_id`로 그때의 위치를 담아 보냅니다. |
    | `completed` | `embedding`인 후보는 구간이 끝나는 위치(`segment.end_ms`)까지 재생됐을 때, `designated`인 후보는 곡이 끝까지 재생됐을 때 보냅니다. |
    | `liked` | 사용자가 좋아요를 눌렀을 때 보냅니다. |
    | `unliked` | 사용자가 좋아요를 취소했을 때 보냅니다. |
    | `disliked` | 사용자가 싫어요를 눌렀을 때 보냅니다. 프론트엔드는 음악을 멈추지 않고 다른 후보를 틉니다(4.7절의 재생 규칙 5번). |
    | `undisliked` | 사용자가 싫어요를 취소했을 때 보냅니다. 재생에는 영향을 주지 않으며, 언제 어떻게 취소하게 할지와 취소한 뒤에 무엇을 틀지는 프론트엔드가 정합니다. |

    반응 하나는 세 테이블에 아래와 같이 반영됩니다. `playback_events`는 반응을 한 건씩 남기는 기록이고, `likes`와 `dislikes`는 사용자가 지금 무엇을 좋아요하고 싫어요한 상태인지를 담습니다([ARCHITECTURE.md 6절](ARCHITECTURE.md#6-데이터-모델)). 표의 "대상"은 경로의 선곡 기록이 가리키는 것입니다.

    | `type` | `playback_events` | `likes` | `dislikes` |
    | --- | --- | --- | --- |
    | `started`, `completed` | 행 하나를 더합니다. | 바꾸지 않습니다. | 바꾸지 않습니다. |
    | `liked` | 행 하나를 더합니다. | 대상의 행을 넣습니다. 이미 있으면 그대로 둡니다. | 바꾸지 않습니다. |
    | `unliked` | 행 하나를 더합니다. | 대상의 행을 지웁니다. 없으면 아무것도 하지 않습니다. | 바꾸지 않습니다. |
    | `disliked` | 행 하나를 더합니다. | 바꾸지 않습니다. | 대상의 행을 넣습니다. 이미 있으면 그대로 둡니다. |
    | `undisliked` | 행 하나를 더합니다. | 바꾸지 않습니다. | 대상의 행을 지웁니다. 없으면 아무것도 하지 않습니다. |

    대상은 후보의 `selection_reason`에 따라 다릅니다. 같은 대상이면 어느 책, 어느 장면의 선곡 기록으로 보내도 `likes`와 `dislikes`의 같은 행입니다. 그리고 그 상태는 이 요청 뒤의 위치 알림부터 후보의 `track.liked`와 `track.disliked`에 나타납니다.

    | 테이블 | `embedding`인 후보 | `designated`인 후보 |
    | --- | --- | --- |
    | `likes` | 그 **곡**(`track.id`)입니다. 그 곡의 어느 구간이 후보로 나와도 `liked`가 `true`입니다. | 그 **Spotify 곡**(`track.spotify_track_id`)입니다. 어느 장면에서 그 곡이 지정 곡 후보로 나와도 `liked`가 `true`입니다. |
    | `dislikes` | 그 **구간**입니다. 그 구간이 후보로 나오면 `disliked`가 `true`이고, 같은 곡의 다른 구간은 `false`입니다. | 그 **Spotify 곡**입니다. 어느 장면에서 그 곡이 지정 곡 후보로 나와도 `disliked`가 `true`입니다. |

  - **Response Body**: `204 No Content`이며 본문이 없습니다.
  - **Response Body** (`404 Not Found`): `id`의 선곡 기록이 없거나 다른 사용자의 기록이면 2.3절의 `NOT_FOUND`를 응답합니다. 두 경우를 구분하지 않습니다.
  - **Response Body** (`400 Bad Request`): 아래의 경우에 2.3절의 `VALIDATION_ERROR`를 응답합니다.
    - 경로의 `id`가 UUID의 형식이 아닌 경우입니다. `detail`의 `field`는 `id`입니다.
    - 본문이 JSON이 아니거나, 필드가 빠졌거나, `type`이 위의 여섯 가지가 아니거나, `position_ms`가 0 이상 2147483647 이하의 정수가 아닌 경우입니다.
    - 경로의 `id`와 본문이 함께 틀리면 `detail`에는 본문의 항목만 담기고 `id`의 항목은 담기지 않습니다.
  - **설명**
    - 일시정지와 다시 재생은 반응으로 보지 않으므로 보내지 않습니다([DECISIONS.md](DECISIONS.md)의 D-46).
    - 검증을 통과한 요청은 모두 `playback_events`에 행 하나로 남으며, 이 행은 지우거나 고치지 않습니다. 같은 반응을 두 번 보내면 행도 둘이고, `liked` 뒤에 `unliked`를 보내면 `liked` 행과 `unliked` 행이 모두 남습니다. 반응이 어느 장면, 어느 구간에서 났는지는 이 행의 `recommendation_id`로 압니다.
    - `likes`와 `dislikes`는 같은 요청을 여러 번 받아도 한 번 받은 것과 같습니다. 이미 좋아요한 곡에 `liked`를 보내도, 좋아요하지 않은 곡에 `unliked`를 보내도, 이미 싫어요한 것에 `disliked`를 보내도, 싫어요하지 않은 것에 `undisliked`를 보내도 `204`를 응답합니다.
    - 반응의 순서는 검사하지 않습니다. `started` 없이 `completed`가 와도, 예전에 받은 후보 목록의 후보에 반응을 보내도 기록합니다.
    - 좋아요와 싫어요는 서로 영향을 주지 않습니다. 좋아요한 곡의 한 구간에 싫어요를 눌러도 `likes`의 그 곡의 행은 그대로이며, 좋아요한 지정 곡에 싫어요를 눌러도 마찬가지입니다.
    - 싫어요는 기록만 하며, 후보를 고르는 데 쓰지 않습니다. 싫어요한 구간과 지정 곡도 다시 후보로 나오며, 그때 `track.disliked`가 `true`입니다(4.7절, [DECISIONS.md](DECISIONS.md)의 D-75).
    - 우리 곡의 싫어요는 그 후보가 가리키는 구간에 답니다. 곡이 다시 적재되어 새 버전의 구간이 생기면, 새 구간은 싫어요한 구간이 아닙니다([ADR-022](ADR.md#adr-022-싫어요는-구간-단위로-기록한다)).
    - `playback_events`의 행과 `likes`나 `dislikes`의 변경은 함께 저장되거나 함께 저장되지 않습니다.
    - 반응 기록은 4.10절의 `playback-events` CSV로 내보냅니다.
    - 이렇게 정한 이유는 [ADR-077](ADR.md#adr-077-반응-기록의-계약과-테이블), [ADR-078](ADR.md#adr-078-반응-기록의-코드-배치와-세부)과 [DECISIONS.md](DECISIONS.md)의 D-74, D-75에 있습니다.
  - **동작 순서**

    ```mermaid
    sequenceDiagram
      participant FE as 프론트엔드
      participant BE as 백엔드
      participant DB as PostgreSQL

      FE->>BE: POST /api/recommendations/{id}/events (Cookie: diegesis_session)
      Note over BE,DB: 출처 확인(2.4절)과 관문(2.2절)을 거칩니다. 통과하지 못하면 403이나 401을 응답합니다.
      alt id가 UUID가 아니거나 본문의 형식이 틀림
        BE-->>FE: 400 VALIDATION_ERROR
      else 형식이 맞음
        BE->>DB: 이 사용자의 그 선곡 기록을 조회
        alt 기록이 없거나 다른 사용자의 기록
          BE-->>FE: 404 NOT_FOUND
        else 기록이 있음
          BE->>DB: playback_events에 행 하나를 더함
          opt type이 liked나 unliked
            BE->>DB: likes에서 선곡 기록이 가리키는 곡이나 Spotify 곡의 행을 넣거나 지움 (이미 그 상태면 그대로)
          end
          opt type이 disliked나 undisliked
            BE->>DB: dislikes에서 선곡 기록이 가리키는 구간이나 Spotify 곡의 행을 넣거나 지움 (이미 그 상태면 그대로)
          end
          BE->>DB: 커밋
          Note over BE,DB: playback_events의 행과 likes, dislikes의 변경은 트랜잭션 하나로 저장합니다.
          BE-->>FE: 204
        end
      end
    ```

### 4.9 관리자: 산출물 묶음 적재

묶음에는 책 묶음과 음악 묶음 두 종류가 있습니다. 두 묶음은 같은 경로로 올리며, 요청과 오류의 형식은 같고 성공 응답과 동작 순서만 다릅니다.

- **`POST /api/admin/bundles`**: 산출물 묶음을 올립니다.
  - **Request Header**

    ```http
    Cookie: diegesis_session=EViRNy6gNGLqNHYCTW4x_31HEbe5gZOm1Uf02Q0SiQM
    Content-Type: multipart/form-data; boundary=----bundle-boundary
    ```

  - **Request Body**: zip 파일 하나를 `file` 필드에 담습니다.

    ```http
    ------bundle-boundary
    Content-Disposition: form-data; name="file"; filename="sample-novel.zip"
    Content-Type: application/zip

    (zip 파일의 내용)
    ------bundle-boundary--
    ```

  - **Response Body** (`200 OK`, 책 묶음): 적재가 끝난 뒤에 응답합니다.

    ```json
    {
      "bundle_type": "book",
      "book": { "id": "sample-novel", "version_no": 2 },
      "ignored_fields": [
        { "file": "scenes.jsonl", "field": "literary_tags" },
        { "file": "scenes.jsonl", "field": "mentioned_tracks.composer" }
      ],
      "normalized_embeddings": [
        { "file": "scene_embeddings.muq-mulan.parquet", "count": 12 }
      ]
    }
    ```

    | 응답 필드 | 설명 |
    | --- | --- |
    | `bundle_type` | 적재한 묶음의 종류입니다. |
    | `book` | 적재한 책의 ID와, 이번 적재로 만들어진 버전의 번호입니다. 처음 올린 책은 `version_no`가 `1`이고, 같은 `id`의 책을 다시 올릴 때마다 1씩 커집니다. |
    | `ignored_fields` | 묶음에 들어 있었지만 규격에 없어서 백엔드가 읽지 않은 필드의 목록입니다. `field`는 그 필드의 이름이고, 안쪽의 필드는 `book.subtitle`처럼 점으로 잇습니다. 목록 안의 항목에 든 필드는 `mentioned_tracks.composer`처럼 항목의 인덱스 없이 적으며, 이 점이 `VALIDATION_ERROR`의 `field`(2.3절)와 다릅니다. 한 파일의 같은 필드는 여러 줄이나 여러 항목에 있어도 한 번만 담습니다. 없으면 빈 목록입니다. |
    | `normalized_embeddings` | 벡터의 길이가 1이 아니어서 백엔드가 정규화한 뒤 저장한 벡터가 있는 파일의 목록입니다. `file`은 벡터 파일의 이름이고, `count`는 그 파일에서 정규화한 벡터의 수입니다. 정규화한 벡터가 없는 파일은 담지 않으며, 하나도 없으면 빈 목록입니다. |

  - **Response Body** (`200 OK`, 음악 묶음): 적재가 끝난 뒤에 응답합니다.

    ```json
    {
      "bundle_type": "music",
      "music": {
        "track_count": 2,
        "new_track_count": 1,
        "segment_count": 23,
        "tracks": [
          { "id": "track_0001100", "version_no": 2 },
          { "id": "track_0001734", "version_no": 1 }
        ]
      },
      "ignored_fields": [
        { "file": "tracks.jsonl", "field": "album" }
      ],
      "normalized_embeddings": [
        { "file": "segment_embeddings.muq-mulan.parquet", "count": 23 }
      ]
    }
    ```

    | 응답 필드 | 설명 |
    | --- | --- |
    | `bundle_type` | 적재한 묶음의 종류입니다. 응답은 이 값이 `book`이면 `book`을, `music`이면 `music`을 담으며, 두 필드를 함께 담지 않습니다. |
    | `music` | 이번 적재의 요약입니다. `track_count`는 묶음에 들어 있어서 새 버전이 만들어진 곡의 수이고, `new_track_count`는 그 가운데 처음 적재한 곡의 수입니다. `segment_count`는 이번에 저장한 구간의 수입니다. |
    | `music.tracks` | 이번에 적재한 곡의 목록입니다. `id`는 곡 ID이고, `version_no`는 이번 적재로 만들어진 버전의 번호입니다. 처음 적재한 곡은 `version_no`가 `1`입니다. 목록은 곡 ID의 오름차순이며 길이는 `track_count`와 같습니다. 관리자 화면은 이 두 값으로 4.12절의 곡과 버전을 조회하는 화면에 링크합니다. |
    | `ignored_fields`, `normalized_embeddings` | 책 묶음의 응답과 같습니다. |

  - **Response Body** (`422 Unprocessable Entity`): 묶음이 규격에 어긋나면 아무것도 적재하지 않고 오류 목록을 응답합니다.

    ```json
    {
      "code": "BUNDLE_INVALID",
      "message": "묶음이 규격에 맞지 않습니다.",
      "detail": [
        { "file": "scenes.jsonl", "line_no": 7, "reason": "end_sentence_idx(455)가 마지막 문장 인덱스(440)보다 큽니다." },
        { "file": "scenes.jsonl", "line_no": 9, "reason": "gems에 쓸 수 없는 값(fear)이 있습니다." },
        { "file": "manifest.json", "reason": "등록되지 않은 임베딩 모델(MuQ-MuLan)입니다." }
      ]
    }
    ```

    올린 파일을 zip으로 읽을 수 없을 때에도 같은 코드로 응답하며, 이때는 가리킬 파일이 없으므로 `file`이 빈 문자열입니다.

    ```json
    {
      "code": "BUNDLE_INVALID",
      "message": "묶음이 규격에 맞지 않습니다.",
      "detail": [{ "file": "", "reason": "zip 파일로 읽을 수 없습니다." }]
    }
    ```

  - **Response Body** (`400 Bad Request`): 요청에 `file` 필드가 없으면 2.3절의 `VALIDATION_ERROR`를 응답합니다.
  - **Response Body** (`413 Content Too Large`): 올린 파일이 설정값 `BUNDLE_MAX_SIZE_MB`([CONFIGURATION.md](CONFIGURATION.md#36-묶음-적재))보다 크면 응답합니다. 이 값의 1MB는 1024×1024바이트입니다.

    ```json
    { "code": "CONTENT_TOO_LARGE", "message": "묶음이 너무 큽니다." }
    ```

    요청 본문이 배포 환경이 받는 크기(32MiB)를 넘으면, 요청이 백엔드에 닿기 전에 프론트엔드의 호스팅이나 Cloud Run이 `413`을 응답합니다. 이 응답은 2.3절의 형식이 아니어서 `code`가 없을 수 있습니다. 그래서 프론트엔드는 `413`을 `code`가 아니라 HTTP 상태로 구분하고, 올리기 전에 파일의 크기를 확인합니다.

  - **설명**
    - 에러의 형식은 2.3절과 같고, `BUNDLE_INVALID`의 `detail`은 `{ "file", "line_no", "reason" }`의 목록입니다. `file`은 문제가 있는 파일의 이름이며, 특정 파일을 가리킬 수 없으면 빈 문자열 `""`입니다. `line_no`는 그 파일에서 문제가 있는 줄의 번호이며 1부터 셉니다. `manifest.json`이나 Parquet 파일처럼 줄을 가리킬 수 없는 오류에는 `line_no`가 없습니다.
    - 묶음 자체의 문제는 모두 `BUNDLE_INVALID`로 응답하고 `reason`으로 구분합니다. zip으로 읽을 수 없을 때, 묶음을 푼 크기가 설정값 `BUNDLE_MAX_UNCOMPRESSED_SIZE_MB`([CONFIGURATION.md](CONFIGURATION.md#36-묶음-적재))보다 클 때, `manifest.json`이 없을 때, 받을 수 없는 `bundle_type`이나 `schema_version_no`일 때, 등록되지 않은 임베딩 모델일 때가 모두 여기에 해당합니다. 받는 `schema_version_no`는 책 묶음이면 설정값 `BOOK_BUNDLE_SCHEMA_VERSION_NO`이고, 음악 묶음이면 `MUSIC_BUNDLE_SCHEMA_VERSION_NO`입니다.
    - 규격에 없는 필드는 오류가 아닙니다. 백엔드는 그 필드를 무시하고 적재한 뒤, 성공 응답의 `ignored_fields`로 알립니다. 관리자 화면은 이 목록을 보여 주어, 필드 이름을 잘못 적은 것을 알아챌 수 있게 합니다.
    - 벡터의 길이가 1이 아니어도 오류가 아닙니다. 백엔드는 그 벡터를 정규화해서 저장하고, 성공 응답의 `normalized_embeddings`로 알립니다. 다만 값에 NaN이나 무한대가 있는 벡터와 길이가 0인 벡터는 `BUNDLE_INVALID`로 거부합니다([ADR-045](ADR.md#adr-045-책-묶음-검증의-보강)).
    - 같은 책을 다시 올리면 기존 내용을 지우지 않고 새 버전으로 쌓으며, 독자에게는 가장 최신 버전만 보입니다([ADR-013](ADR.md#adr-013-다시-올린-산출물의-보존-방식)).
    - 음악 묶음은 묶음에 든 곡마다 새 버전을 쌓으며, 검색에는 곡마다 최신 버전의 구간만 쓰입니다. 묶음에 없는 곡은 그대로 둡니다([ADR-060](ADR.md#adr-060-음악은-곡마다-버전으로-쌓는다)). 그래서 크기의 상한을 넘는 음악 묶음은 곡을 기준으로 여러 묶음에 나눠 따로 올립니다([AI_CONTRACT.md 3.6절](AI_CONTRACT.md#36-큰-묶음을-나눠-올리기)).
    - 음악 묶음에 적힌 음원 파일이 오브젝트 저장소에 없으면 `BUNDLE_INVALID`로 거부합니다. 이미 적재된 곡의 음원 파일 이름을 바꿔 올렸을 때와, 두 곡이 같은 음원 파일을 가리킬 때에도 마찬가지입니다. 이 오류들의 `file`은 `tracks.jsonl`이고 `line_no`는 그 곡의 줄입니다. 그래서 음원을 저장소에 먼저 올린 뒤에 묶음을 올려야 합니다([AI_CONTRACT.md 3.5절](AI_CONTRACT.md#35-음원-파일)).
    - 음원 파일이 저장소에 있는지는 묶음에 다른 오류가 없을 때에만 확인합니다. 그래서 규격의 오류가 있는 묶음의 오류 목록에는 음원이 없다는 오류가 들어 있지 않으며, 규격을 고쳐 다시 올렸을 때 나올 수 있습니다([ADR-065](ADR.md#adr-065-음악-묶음-적재의-거부-조건-보강과-음원을-확인하는-때와-방법)).
    - 백엔드는 검증과 적재를 모두 마친 뒤에 응답하므로, 적재 작업의 상태를 따로 조회하는 엔드포인트는 없습니다([ADR-019](ADR.md#adr-019-정확-검색과-동기-적재)). `ignored_fields`와 `normalized_embeddings`는 저장하지 않으므로 이 응답에서만 볼 수 있습니다. 적재된 내용이 어떻게 저장됐는지는 책이면 4.11절, 음악이면 4.12절의 경로로 확인합니다.
    - 묶음의 규격과 검증 항목은 [AI_CONTRACT.md](AI_CONTRACT.md)에 정의되어 있습니다. 응답과 오류를 이렇게 정한 이유는 [ADR-044](ADR.md#adr-044-묶음-적재의-응답과-오류-규격에-없는-필드의-처리)에 있습니다.

  - **동작 순서 (책 묶음)**: 백엔드 안의 참여자는 [ARCHITECTURE.md 8절](ARCHITECTURE.md#8-코드-구조)의 층입니다. 검증에서 `422`로 끝나는 경우에는 데이터베이스에 아무것도 쓰지 않습니다.

    ```mermaid
    sequenceDiagram
      actor A as 관리자
      participant FE as 프론트엔드 (관리자 화면)
      participant R as router (관문 포함)
      participant S as service
      participant B as 묶음 읽기 (BundleReader)
      participant P as repository
      participant DB as PostgreSQL

      A->>FE: zip 파일 선택
      FE->>R: POST /api/admin/bundles (file)
      Note over R: 출처 확인(2.4절)을 통과한 요청만 여기에 닿습니다.

      R->>DB: 로그인 상태와 허용 목록 조회
      DB-->>R: 사용자와 역할
      alt 로그인 상태가 없음
        R-->>FE: 401 NOT_AUTHENTICATED
      else 허용 목록에 없음
        R-->>FE: 403 NOT_ALLOWED
      else 관리자가 아님
        R-->>FE: 403 ADMIN_ONLY
      else file 필드가 없음
        R-->>FE: 400 VALIDATION_ERROR
      else 파일이 BUNDLE_MAX_SIZE_MB보다 큼
        R-->>FE: 413 CONTENT_TOO_LARGE
      else 요청을 받음
        R->>S: 묶음 적재 (파일)

        S->>B: 묶음 읽기
        B->>B: zip 목차 읽기, 푼 크기의 합 확인
        B->>B: manifest.json 읽기
        B->>B: sentences.jsonl, scenes.jsonl, 벡터 파일 읽기
        B-->>S: manifest.json, 문장, 장면, 장면 벡터, 읽지 못한 곳의 오류
        Note over S,B: zip으로 읽을 수 없거나, 푼 크기가 상한을 넘거나,<br/>manifest.json이 없으면 여기에서 422 BUNDLE_INVALID로 끝납니다.

        S->>P: 등록된 임베딩 모델 조회
        P->>DB: SELECT embedding_models
        DB-->>P: 모델의 이름과 차원
        P-->>S: 모델의 이름과 차원

        Note over S: bundle_type이나 schema_version_no를 받을 수 없으면<br/>나머지를 검사하지 않고 422 BUNDLE_INVALID로 끝납니다.
        S->>S: 묶음 전체 검증 (AI_CONTRACT.md 5절)
        S->>S: 규격에 없는 필드 모으기
        S->>S: 길이가 1이 아닌 벡터를 정규화하고 수 세기

        alt 오류가 하나라도 있음
          S-->>R: 오류 목록
          R-->>FE: 422 BUNDLE_INVALID (오류 목록)
        else 오류가 없음
          S->>S: 문장을 챕터와 문단으로 묶기
          S->>P: 책 저장 (책, 챕터, 장면, 장면 벡터)
          P->>DB: BEGIN
          P->>DB: books에 넣거나 제목, 저자, 언어를 갱신 (그 책의 행을 잠금)
          P->>DB: 그 책의 가장 큰 version_no 조회
          DB-->>P: 가장 큰 version_no (처음이면 없음)
          P->>DB: 이전 버전의 is_current를 false로 변경
          P->>DB: book_versions에 새 버전 저장 (version_no + 1, is_current = true)
          P->>DB: chapters, scenes, scene_embeddings 저장
          P->>DB: COMMIT
          DB-->>P: 저장 완료
          P-->>S: 새 버전의 version_no
          S-->>R: 책의 ID, version_no, 무시한 필드, 정규화한 벡터의 수
          R-->>FE: 200 (bundle_type, book, ignored_fields, normalized_embeddings)
        end
      end
      FE-->>A: 결과 또는 오류 목록 표시
    ```

    - 같은 책의 묶음이 동시에 둘 올라오면, 나중에 온 요청은 `books`의 행 잠금에서 앞의 요청이 끝나기를 기다린 뒤 그다음 `version_no`를 받습니다([ADR-047](ADR.md#adr-047-책-영역-테이블의-제약과-동시-적재)).
    - 저장하는 도중에 문제가 생기면 트랜잭션 전체를 되돌리고 `500 INTERNAL_ERROR`를 응답합니다. 이때에도 데이터베이스에는 아무것도 남지 않습니다.

  - **동작 순서 (음악 묶음)**: 관문을 지나 `service`가 묶음을 받기까지는 책 묶음과 같으므로, 그 뒤만 그립니다.

    ```mermaid
    sequenceDiagram
      participant FE as 프론트엔드 (관리자 화면)
      participant R as router (관문 포함)
      participant S as service
      participant B as 묶음 읽기 (BundleReader)
      participant P as repository
      participant O as 음원 저장소 (ObjectStorage)
      participant DB as PostgreSQL

      R->>S: 묶음 적재 (파일)

      S->>B: 묶음 읽기
      B->>B: zip 목차 읽기, 푼 크기의 합 확인
      B->>B: manifest.json 읽기
      B->>B: tracks.jsonl, segments.jsonl, 벡터 파일 읽기
      B-->>S: manifest.json, 곡, 구간, 구간 벡터, 읽지 못한 곳의 오류

      S->>P: 등록된 임베딩 모델과, 묶음의 곡 ID나 음원 키를 가진 이미 적재된 곡의 조회
      P->>DB: SELECT embedding_models, tracks
      DB-->>P: 모델의 이름과 차원, 곡의 ID와 음원 키
      P-->>S: 모델의 이름과 차원, 곡의 ID와 음원 키

      Note over S: bundle_type이나 schema_version_no를 받을 수 없으면<br/>나머지를 검사하지 않고 422 BUNDLE_INVALID로 끝납니다.
      S->>S: 묶음 전체 검증 (AI_CONTRACT.md 5절)
      S->>S: 규격에 없는 필드 모으기
      S->>S: 길이가 1이 아닌 벡터를 정규화하고 수 세기

      alt 오류가 하나라도 있음
        S-->>R: 오류 목록
        R-->>FE: 422 BUNDLE_INVALID (오류 목록)
      else 오류가 없음
        S->>O: 묶음에 적힌 음원 파일이 있는지 확인
        O-->>S: 저장소에 없는 음원 파일
        alt 저장소에 없는 음원 파일이 있음
          S-->>R: 오류 목록 (음원이 없는 곡)
          R-->>FE: 422 BUNDLE_INVALID (오류 목록)
        else 모두 있음
          S->>P: 음악 저장 (곡, 구간, 구간 벡터)
          P->>DB: BEGIN
          P->>DB: tracks에 넣거나 곡 정보를 갱신 (곡 ID의 순서로 그 곡들의 행을 잠금)
          P->>DB: 곡마다 가장 큰 version_no 조회
          DB-->>P: 곡마다 가장 큰 version_no (처음이면 없음)
          P->>DB: 이전 버전의 is_current를 false로 변경
          P->>DB: track_versions에 곡마다 새 버전 저장 (version_no + 1, is_current = true)
          P->>DB: track_segments, segment_embeddings 저장
          P->>DB: COMMIT
          DB-->>P: 저장 완료
          P-->>S: 곡마다의 version_no, 처음 적재한 곡의 수, 구간의 수
          S-->>R: 적재의 요약, 무시한 필드, 정규화한 벡터의 수
          R-->>FE: 200 (bundle_type, music, ignored_fields, normalized_embeddings)
        end
      end
    ```

    - 음원 파일이 있는지는 읽기와 검증에서 오류가 하나도 없을 때에만, 묶음에 든 모든 곡에 대해 확인합니다. 저장소에 닿지 못해 확인할 수 없으면 아무것도 적재하지 않고 `500 INTERNAL_ERROR`를 응답합니다.
    - 같은 곡이 든 묶음이 동시에 둘 올라오면, 나중에 온 요청은 `tracks`의 행 잠금에서 앞의 요청이 끝나기를 기다린 뒤 그다음 `version_no`를 받습니다. 행은 언제나 곡 ID의 순서로 잠그므로 두 요청이 서로를 기다리며 멈추지 않습니다([ADR-060](ADR.md#adr-060-음악은-곡마다-버전으로-쌓는다)). 다만 아직 적재된 적이 없는 같은 곡을 서로 다른 음원 파일로 담은 묶음 둘이 동시에 올라오면, 나중에 온 요청은 `500 INTERNAL_ERROR`이고 그 묶음은 아무것도 적재되지 않습니다([ADR-065](ADR.md#adr-065-음악-묶음-적재의-거부-조건-보강과-음원을-확인하는-때와-방법)).
    - 묶음 하나의 곡은 모두 한 트랜잭션으로 저장합니다. 저장하는 도중에 문제가 생기면 그 묶음의 곡은 하나도 저장되지 않습니다.

### 4.10 관리자: 평가 자료 내보내기

두 엔드포인트는 모두 CSV 파일을 응답하며, `from`과 `to` 쿼리로 기간을 지정할 수 있습니다. 앱 밖에서 받는 설문과는 사용자의 이메일로 연결하므로, 설문에서도 같은 Google 이메일을 받아야 합니다.

- **`GET /api/admin/exports/recommendations`**: 선곡 기록을 CSV로 내려받습니다.
  - **Request Header**

    ```http
    GET /api/admin/exports/recommendations?from=2026-12-01&to=2026-12-08
    Cookie: diegesis_session=EViRNy6gNGLqNHYCTW4x_31HEbe5gZOm1Uf02Q0SiQM
    ```

  - **Request Body**: 없습니다.
  - **Response Header** (`200 OK`)

    ```http
    Content-Type: text/csv; charset=utf-8
    Content-Disposition: attachment; filename="recommendations.csv"
    ```

  - **Response Body**

    ```csv
    recommendation_id,candidate_list_id,rank_idx,created_at,user_email,book_id,book_version,scene_id,selection_reason,embedding_model,track_id,segment_id,segment_start_ms,similarity,spotify_track_id,scene_valence,scene_arousal,scene_tags,scene_gems,segment_valence,segment_arousal,segment_tags,segment_gems
    c41e7a90-...,5d3f1a2b-...,0,2026-12-01T12:01:10Z,reader@example.com,sample-novel,1,scene_0007,embedding,muq-mulan,trk_0042,trk_0042_s00,0,0.412,,-0.6,-0.35,sad|melancholic,sadness,-0.55,-0.4,sad|melancholic,sadness|nostalgia
    ```

  - **설명**: 한 줄이 후보 하나입니다. 위치 알림 응답 하나에 담긴 후보들은 같은 `candidate_list_id`를 가지며, `rank_idx`는 그 목록 안에서의 순서입니다(0부터 셉니다). 후보 가운데 실제로 재생된 것은 반응 기록 CSV의 `started`를 `recommendation_id`로 이어서 알 수 있습니다. `similarity`는 장면의 벡터와 구간의 벡터의 코사인 유사도입니다. `selection_reason`이 `designated`인 줄은 우리 음악 목록의 구간이 아니므로 `track_id`, `segment_id`, `segment_start_ms`, `similarity`와 구간의 평가 라벨 칸이 비어 있고, `spotify_track_id`에 그 곡의 Spotify 트랙 ID가 있습니다. `embedding`인 줄은 `spotify_track_id`가 비어 있습니다. 뒤의 여덟 열은 그 장면과 후보 구간의 평가 라벨입니다([AI_CONTRACT.md 2절](AI_CONTRACT.md#라벨에-대한-규칙)). 평가 라벨은 선택이므로, 묶음에 담기지 않은 라벨의 칸은 비어 있습니다. `tags`와 `gems`처럼 값이 여러 개인 열은 한 칸 안에서 `|`로 잇습니다. 이 열들로 장면과 구간의 V-A 거리, 태그와 GEMS 차원의 일치 여부를 계산할 수 있습니다.

- **`GET /api/admin/exports/playback-events`**: 반응 기록을 CSV로 내려받습니다.
  - **Request Header**

    ```http
    GET /api/admin/exports/playback-events?from=2026-12-01&to=2026-12-08
    Cookie: diegesis_session=EViRNy6gNGLqNHYCTW4x_31HEbe5gZOm1Uf02Q0SiQM
    ```

  - **Request Body**: 없습니다.
  - **Response Header** (`200 OK`)

    ```http
    Content-Type: text/csv; charset=utf-8
    Content-Disposition: attachment; filename="playback-events.csv"
    ```

  - **Response Body**

    ```csv
    event_id,created_at,recommendation_id,user_email,type,position_ms
    9a8b7c6d-...,2026-12-01T12:01:52Z,c41e7a90-...,reader@example.com,disliked,42000
    ```

### 4.11 관리자: 적재된 책 조회

관리자가 올린 책 묶음이 데이터베이스에 어떻게 저장됐는지를 확인하는 경로입니다. 네 경로 모두 저장된 값을 그대로 보여 주며, 독자에게는 보이지 않는 옛 버전과 장면까지 볼 수 있습니다. 이렇게 정한 이유는 [ADR-053](ADR.md#adr-053-관리자가-적재된-책을-조회하는-api)에 있습니다.

네 경로에 함께 적용되는 규칙은 다음과 같습니다.

- 관리자만 호출할 수 있습니다. 관문을 통과하지 못하면 2.2절의 `401`이나 `403`을 응답합니다.
- `book_id`의 책, `version_no`의 버전, `chapter_no`의 챕터가 없으면 `404 NOT_FOUND`를 응답합니다. `version_no`나 `chapter_no`가 정수가 아니면 `400 VALIDATION_ERROR`를 응답합니다. 규칙은 4.5절, 4.6절과 같습니다.
- 책의 제목, 저자, 언어는 버전마다 따로 저장하지 않고 마지막으로 적재한 값으로 덮어씁니다([ADR-047](ADR.md#adr-047-책-영역-테이블의-제약과-동시-적재)). 그래서 옛 버전을 조회해도 책 정보는 최신 값입니다.
- 책의 `author`는 묶음에 저자를 적지 않았으면 `null`입니다([AI_CONTRACT.md 4.1절](AI_CONTRACT.md#41-manifestjson)).
- 적재 응답의 `ignored_fields`와 `normalized_embeddings`, 묶음을 올린 사람, `manifest.json`의 `created_at`은 저장하지 않으므로 이 경로들로 볼 수 없습니다. 벡터는 정규화한 뒤의 값으로 저장하며, 값 자체는 응답에 담지 않습니다.

- **`GET /api/admin/books`**: 적재된 책의 목록을 조회합니다.
  - **Request Header**

    ```http
    Cookie: diegesis_session=EViRNy6gNGLqNHYCTW4x_31HEbe5gZOm1Uf02Q0SiQM
    ```

  - **Request Body**: 없습니다.
  - **Response Body** (`200 OK`)

    ```json
    {
      "books": [
        {
          "id": "sample-novel",
          "title": "견본 소설",
          "author": "견본 작가",
          "language": "ko",
          "current_version_no": 2,
          "version_count": 2,
          "created_at": "2026-11-30T02:14:07Z",
          "updated_at": "2026-12-01T05:12:33Z"
        }
      ]
    }
    ```

  - **설명**
    - 책은 4.5절의 책 목록과 같은 순서, 곧 처음 적재한 순서로 나옵니다.
    - `current_version_no`는 독자에게 보이는 최신 버전의 번호이고, `version_count`는 저장된 버전의 수입니다.
    - `created_at`은 이 책을 처음 적재한 시각이고, `updated_at`은 마지막으로 적재한 시각입니다.

- **`GET /api/admin/books/{book_id}`**: 책 한 권의 정보와 버전 목록을 조회합니다.
  - **Request Header**

    ```http
    Cookie: diegesis_session=EViRNy6gNGLqNHYCTW4x_31HEbe5gZOm1Uf02Q0SiQM
    ```

  - **Request Body**: 없습니다.
  - **Response Body** (`200 OK`)

    ```json
    {
      "id": "sample-novel",
      "title": "견본 소설",
      "author": "견본 작가",
      "language": "ko",
      "created_at": "2026-11-30T02:14:07Z",
      "updated_at": "2026-12-01T05:12:33Z",
      "versions": [
        { "version_no": 2, "is_current": true, "created_at": "2026-12-01T05:12:33Z" },
        { "version_no": 1, "is_current": false, "created_at": "2026-11-30T02:14:07Z" }
      ]
    }
    ```

  - **설명**: `versions`는 번호가 큰 버전부터 나옵니다. `is_current`가 `true`인 버전이 독자에게 보이는 버전이며, 한 책에 하나뿐입니다. `created_at`은 그 버전을 적재한 시각입니다.

- **`GET /api/admin/books/{book_id}/versions/{version_no}`**: 버전 하나에 저장된 챕터 목록과 개수를 조회합니다.
  - **Request Header**

    ```http
    Cookie: diegesis_session=EViRNy6gNGLqNHYCTW4x_31HEbe5gZOm1Uf02Q0SiQM
    ```

  - **Request Body**: 없습니다.
  - **Response Body** (`200 OK`)

    ```json
    {
      "book_id": "sample-novel",
      "version_no": 2,
      "is_current": true,
      "created_at": "2026-12-01T05:12:33Z",
      "chapter_count": 2,
      "sentence_count": 1041,
      "scene_count": 96,
      "chapters": [
        { "chapter_no": 1, "title": "제1장", "first_sentence_idx": 0, "last_sentence_idx": 511, "scene_count": 50 },
        { "chapter_no": 2, "title": "제2장", "first_sentence_idx": 512, "last_sentence_idx": 1040, "scene_count": 47 }
      ],
      "embedding_models": [
        { "name": "muq-mulan", "dim": 512, "scene_count": 96 }
      ]
    }
    ```

    | 응답 필드 | 설명 |
    | --- | --- |
    | `chapter_count`, `sentence_count`, `scene_count` | 이 버전에 저장된 챕터, 문장, 장면의 수입니다. |
    | `chapters` | 챕터의 목록이며, 모양은 4.5절의 `chapters`에 `scene_count`를 더한 것입니다. 챕터의 `scene_count`는 그 챕터의 문장 범위와 한 문장이라도 겹치는 장면의 수이며, 그 챕터를 조회했을 때의 `scenes`의 길이와 같습니다. `0`이면 그 챕터에 걸친 장면이 없습니다. 챕터의 경계를 넘는 장면은 걸친 챕터마다 세므로, 챕터들의 `scene_count`를 더한 값은 버전의 `scene_count`보다 클 수 있습니다. |
    | `embedding_models` | 이 버전의 장면 벡터가 저장된 임베딩 모델의 목록입니다. `scene_count`는 그 모델의 벡터가 저장된 장면의 수입니다. 묶음은 모든 장면의 벡터를 모델마다 담아야 하므로([AI_CONTRACT.md](AI_CONTRACT.md) 5절), 이 값은 위의 `scene_count`와 같아야 합니다. 목록은 모델 이름의 오름차순입니다. |

- **`GET /api/admin/books/{book_id}/versions/{version_no}/chapters/{chapter_no}`**: 버전 하나의 챕터 본문과 그 챕터에 걸친 장면을 조회합니다.
  - **Request Header**

    ```http
    Cookie: diegesis_session=EViRNy6gNGLqNHYCTW4x_31HEbe5gZOm1Uf02Q0SiQM
    ```

  - **Request Body**: 없습니다.
  - **Response Body** (`200 OK`)

    ```json
    {
      "book_id": "sample-novel",
      "version_no": 2,
      "chapter_no": 1,
      "title": "제1장",
      "first_sentence_idx": 0,
      "last_sentence_idx": 511,
      "paragraphs": [
        {
          "paragraph_idx": 0,
          "sentences": [
            { "idx": 0, "text": "기차가 역을 빠져나가자 창밖으로 낮은 지붕들이 천천히 흘러갔다." },
            { "idx": 1, "text": "나는 이마를 유리창에 기댄 채 한동안 아무 생각도 하지 않았다." }
          ]
        },
        {
          "paragraph_idx": 1,
          "sentences": [
            { "idx": 2, "text": "옆자리의 라디오에서 오래된 노래가 작게 흘러나오기 시작했다." }
          ]
        }
      ],
      "scenes": [
        {
          "id": "sample-novel-s0001",
          "start_sentence_idx": 0,
          "end_sentence_idx": 1,
          "caption": "A slow, wistful piano piece with a gentle sense of motion",
          "valence": null,
          "arousal": null,
          "tags": ["calm", "nostalgic"],
          "gems": null,
          "mentioned_tracks": [],
          "embedding_models": ["muq-mulan"]
        },
        {
          "id": "sample-novel-s0002",
          "start_sentence_idx": 2,
          "end_sentence_idx": 9,
          "caption": "An old, warm radio ballad playing softly in the background",
          "valence": null,
          "arousal": null,
          "tags": null,
          "gems": null,
          "mentioned_tracks": [
            { "title": "Norwegian Wood (This Bird Has Flown)", "artist": "The Beatles", "spotify_track_id": "0aB1cD2eF3gH4iJ5kL6mN7" },
            { "title": "Michelle", "artist": null, "spotify_track_id": null }
          ],
          "embedding_models": ["muq-mulan"]
        }
      ]
    }
    ```

  - **설명**
    - `paragraphs`의 모양은 4.6절과 같습니다.
    - `scenes`에는 이 챕터의 문장 범위(`first_sentence_idx`부터 `last_sentence_idx`까지)와 한 문장이라도 겹치는 장면이 모두 담기며, 시작 문장의 순서대로 나옵니다. 장면의 `start_sentence_idx`와 `end_sentence_idx`는 챕터의 범위에 맞춰 자르지 않고 저장된 값 그대로입니다. 그래서 챕터의 경계를 넘는 장면은 두 챕터의 응답에 모두 나오고, 범위가 챕터의 범위 밖으로 나가 있습니다.
    - 장면은 모든 문장을 덮지 않아도 됩니다. 어느 장면에도 속하지 않는 문장은 따로 표시하지 않으며, 장면의 범위로 알 수 있습니다.
    - 장면의 `id`는 묶음의 `scenes.jsonl`에 적은 `id`입니다. `caption`, 평가 라벨 네 필드, `mentioned_tracks`는 묶음에 적은 값이며, 묶음에 담지 않은 평가 라벨은 `null`입니다([AI_CONTRACT.md](AI_CONTRACT.md) 4.3절). `valence`와 `arousal`은 32비트 실수로 저장하므로, 32비트 실수가 담는 자릿수보다 길게 적은 값은 그 32비트 실수가 되는 가장 짧은 십진 표기로 나옵니다(예: `0.123456789`는 `0.12345679`). `mentioned_tracks`는 묶음에 적힌 순서 그대로 나오며, 항목의 `artist`와 `spotify_track_id`는 묶음에 적지 않았거나 `null`로 적었으면 `null`입니다. 위 예시의 `spotify_track_id`는 형태를 보여 주기 위한 값이며 실제 곡의 ID가 아닙니다.
    - 장면의 `embedding_models`는 그 장면의 벡터가 저장된 임베딩 모델의 이름이며, 이름의 오름차순으로 나옵니다.
  - **동작 순서**: 네 경로의 순서는 같으며, 조회하는 대상만 다릅니다.

    ```mermaid
    sequenceDiagram
      actor A as 관리자
      participant FE as 프론트엔드 (관리자 화면)
      participant BE as 백엔드
      participant DB as PostgreSQL

      A->>FE: 책, 버전, 챕터를 고름
      FE->>BE: GET /api/admin/books/... (Cookie: diegesis_session)
      BE->>DB: 로그인 상태와 허용 목록 조회
      alt 로그인 상태가 없음
        BE-->>FE: 401 NOT_AUTHENTICATED
      else 허용 목록에 없음
        BE-->>FE: 403 NOT_ALLOWED
      else 관리자가 아님
        BE-->>FE: 403 ADMIN_ONLY
      else version_no나 chapter_no가 정수가 아님
        BE-->>FE: 400 VALIDATION_ERROR
      else 요청을 받음
        BE->>DB: 책, 버전, 챕터와 그 챕터에 걸친 장면, 장면의 벡터가 있는 모델을 조회
        alt 책, 버전, 챕터 가운데 없는 것이 있음
          BE-->>FE: 404 NOT_FOUND
        else 모두 있음
          BE-->>FE: 200 (저장된 내용)
          FE-->>A: 본문과 장면을 보여 줌
        end
      end
    ```

### 4.12 관리자: 적재된 음악 조회

관리자가 올린 음악 묶음이 데이터베이스에 어떻게 저장됐는지를 확인하고, 음원을 들어 보는 경로입니다. 세 경로 모두 저장된 값을 그대로 보여 주며, 검색에 쓰이지 않는 옛 버전까지 볼 수 있습니다. 이렇게 정한 이유는 [ADR-063](ADR.md#adr-063-관리자가-적재된-음악을-조회하는-api)에 있습니다.

세 경로에 함께 적용되는 규칙은 다음과 같습니다.

- 관리자만 호출할 수 있습니다. 관문을 통과하지 못하면 2.2절의 `401`이나 `403`을 응답합니다.
- `track_id`의 곡이나 `version_no`의 버전이 없으면 `404 NOT_FOUND`를 응답합니다. `version_no`가 정수가 아니면 `400 VALIDATION_ERROR`를 응답합니다. 규칙은 4.11절과 같습니다.
- 곡의 제목, 아티스트, 길이, 라이선스, 저작자 표기는 버전마다 따로 저장하지 않고 마지막으로 적재한 값으로 덮어씁니다([ADR-060](ADR.md#adr-060-음악은-곡마다-버전으로-쌓는다)). 그래서 옛 버전을 조회해도 곡 정보는 최신 값입니다.
- 벡터는 정규화한 뒤의 값으로 저장하며, 값 자체는 응답에 담지 않습니다. 적재 응답의 `ignored_fields`와 `normalized_embeddings`, 묶음을 올린 사람, `manifest.json`의 `created_at`은 저장하지 않으므로 이 경로들로 볼 수 없습니다.

- **`GET /api/admin/tracks`**: 적재된 곡의 목록을 조회합니다.
  - **Request Header**

    ```http
    Cookie: diegesis_session=EViRNy6gNGLqNHYCTW4x_31HEbe5gZOm1Uf02Q0SiQM
    ```

  - **Request Query**: 곡이 많으므로 목록을 나누어 받고, 순서를 고르거나 곡을 찾을 수 있습니다.

    | 이름 | 설명 | 기본값 |
    | --- | --- | --- |
    | `limit` | 한 번에 받을 곡의 수입니다. 1 이상 200 이하의 정수입니다. | `50` |
    | `offset` | 앞에서 건너뛸 곡의 수입니다. 0 이상의 정수입니다. | `0` |
    | `sort` | 곡이 나오는 순서입니다. `id`와 `recent` 가운데 하나입니다. `id`는 곡 ID의 오름차순이고, `recent`는 마지막으로 적재한 시각(`updated_at`)이 늦은 곡부터이며 시각이 같으면 곡 ID의 오름차순입니다. | `id` |
    | `q` | 찾을 말입니다. 곡 ID가 이 값으로 시작하는 곡과, 제목이나 아티스트에 이 값이 들어 있는 곡만 나옵니다. 영문의 대소문자는 가리지 않습니다. 100자 이하이며, 빈 값은 보내지 않은 것과 같습니다. | (없음) |

  - **Request Body**: 없습니다.
  - **Response Body** (`200 OK`): `GET /api/admin/tracks?limit=2&offset=0`의 응답입니다.

    ```json
    {
      "total_count": 1250,
      "tracks": [
        {
          "id": "track_0001100",
          "title": "Quiet Streets",
          "artist": "Example Artist",
          "duration_ms": 184000,
          "license": "CC-BY-NC-SA-3.0",
          "is_excluded": false,
          "current_version_no": 2,
          "version_count": 2,
          "segment_count": 5,
          "created_at": "2026-12-10T02:14:07Z",
          "updated_at": "2026-12-12T05:12:33Z"
        },
        {
          "id": "track_0001101",
          "title": "Moonlight Sonata, 1st Movement",
          "artist": "Example Pianist",
          "duration_ms": 362000,
          "license": "CC-PDM-1.0",
          "is_excluded": false,
          "current_version_no": 1,
          "version_count": 1,
          "segment_count": 0,
          "created_at": "2026-12-10T02:14:07Z",
          "updated_at": "2026-12-10T02:14:07Z"
        }
      ]
    }
    ```

  - **Response Body** (`400 Bad Request`): `limit`이나 `offset`이 정수가 아니거나 범위를 벗어날 때, `sort`가 위의 두 값이 아닐 때, `q`가 100자를 넘을 때 2.3절의 `VALIDATION_ERROR`를 응답합니다.
  - **설명**
    - `total_count`는 `q`에 맞는 곡 전체의 수이고, `q`가 없으면 적재된 곡 전체의 수입니다. `offset`이 이 값 이상이면 `tracks`는 빈 목록입니다.
    - 방금 올린 묶음의 곡을 보려면 `sort=recent`를 씁니다. 정확히 어느 곡이 그 묶음에 들어 있었는지는 적재 응답의 `music.tracks`(4.9절)에 있습니다.
    - `q`는 글자 그대로 찾습니다. 곡 ID에 들어 있는 `_`나 `%`도 특별한 뜻 없이 그 글자로 찾으며, `q`의 앞뒤 공백은 떼고 찾습니다.
    - `current_version_no`는 검색에 쓰이는 최신 버전의 번호이고, `version_count`는 저장된 버전의 수입니다. `segment_count`는 최신 버전의 구간 수이며, `0`이면 그 곡은 검색에 나오지 않습니다.
    - `is_excluded`가 `true`인 곡은 구간이 있더라도 검색에 나오지 않습니다. 이 값은 백엔드 담당자가 SQL로만 바꿉니다([DECISIONS.md](DECISIONS.md)의 D-62).
    - `created_at`은 이 곡을 처음 적재한 시각이고, `updated_at`은 마지막으로 적재한 시각입니다.

- **`GET /api/admin/tracks/{track_id}`**: 곡 하나의 정보, 버전 목록, 서명된 음원 주소를 조회합니다.
  - **Request Header**

    ```http
    Cookie: diegesis_session=EViRNy6gNGLqNHYCTW4x_31HEbe5gZOm1Uf02Q0SiQM
    ```

  - **Request Body**: 없습니다.
  - **Response Body** (`200 OK`)

    ```json
    {
      "id": "track_0001100",
      "title": "Quiet Streets",
      "artist": "Example Artist",
      "duration_ms": 184000,
      "license": "CC-BY-NC-SA-3.0",
      "attribution": "Quiet Streets by Example Artist, CC BY-NC-SA 3.0",
      "storage_key": "audio/track_0001100.mp3",
      "is_excluded": false,
      "audio_url": "https://0123456789abcdef0123456789abcdef.r2.cloudflarestorage.com/diegesis-music/audio/track_0001100.mp3?X-Amz-Algorithm=AWS4-HMAC-SHA256&X-Amz-Date=20261212T051233Z&X-Amz-Expires=3600&X-Amz-Signature=3f9a1c",
      "audio_url_expires_at": "2026-12-12T06:12:33Z",
      "created_at": "2026-12-10T02:14:07Z",
      "updated_at": "2026-12-12T05:12:33Z",
      "versions": [
        { "version_no": 2, "is_current": true, "created_at": "2026-12-12T05:12:33Z", "segment_count": 5 },
        { "version_no": 1, "is_current": false, "created_at": "2026-12-10T02:14:07Z", "segment_count": 18 }
      ]
    }
    ```

  - **설명**
    - `audio_url`은 이 곡의 음원을 받는 서명된 주소이며, 요청할 때마다 새로 발급합니다. 다루는 규칙은 4.7절의 `audio_url`과 같습니다. 관리자 화면은 이 주소로 음원을 재생하고, 버전의 구간(아래 경로)의 `start_ms`로 옮겨 구간을 들어 봅니다. 음원은 버전과 관계없이 곡마다 하나입니다.
    - `storage_key`는 오브젝트 저장소 안의 키이며, 묶음의 `audio_file` 앞에 `audio/`를 붙인 값입니다.
    - `versions`는 번호가 큰 버전부터 나옵니다. `is_current`가 `true`인 버전이 검색에 쓰이는 버전이며, 한 곡에 하나뿐입니다. `created_at`은 그 버전을 적재한 시각이고, `segment_count`는 그 버전의 구간 수입니다.

- **`GET /api/admin/tracks/{track_id}/versions/{version_no}`**: 버전 하나에 저장된 구간을 조회합니다.
  - **Request Header**

    ```http
    Cookie: diegesis_session=EViRNy6gNGLqNHYCTW4x_31HEbe5gZOm1Uf02Q0SiQM
    ```

  - **Request Body**: 없습니다.
  - **Response Body** (`200 OK`)

    ```json
    {
      "track_id": "track_0001100",
      "version_no": 2,
      "is_current": true,
      "created_at": "2026-12-12T05:12:33Z",
      "segment_count": 2,
      "embedding_models": [
        { "name": "muq-mulan", "dim": 512, "segment_count": 2 }
      ],
      "segments": [
        {
          "id": "track_0001100_s00",
          "start_ms": 0,
          "end_ms": 42500,
          "valence": null,
          "arousal": null,
          "tags": null,
          "gems": null,
          "embedding_models": ["muq-mulan"]
        },
        {
          "id": "track_0001100_s01",
          "start_ms": 42500,
          "end_ms": 96000,
          "valence": null,
          "arousal": null,
          "tags": ["calm", "soft"],
          "gems": ["peacefulness"],
          "embedding_models": ["muq-mulan"]
        }
      ]
    }
    ```

  - **설명**
    - `segments`에는 이 버전의 구간이 모두 담기며, 시작 위치(`start_ms`)의 순서로 나옵니다. 시작 위치가 같으면 `id`의 순서입니다. 구간이 없는 버전은 빈 목록입니다.
    - 구간의 `id`는 묶음의 `segments.jsonl`에 적은 `id`입니다. 평가 라벨 네 필드는 묶음에 적은 값이며, 묶음에 담지 않은 라벨은 `null`입니다([AI_CONTRACT.md](AI_CONTRACT.md) 3.3절). `valence`와 `arousal`의 표기는 4.11절의 장면과 같습니다.
    - 버전의 `embedding_models`는 이 버전의 구간 벡터가 저장된 임베딩 모델의 목록이고, `segment_count`는 그 모델의 벡터가 저장된 구간의 수입니다. 묶음은 모든 구간의 벡터를 모델마다 담아야 하므로, 이 값은 버전의 `segment_count`와 같아야 합니다. 구간의 `embedding_models`는 그 구간의 벡터가 저장된 모델의 이름입니다. 두 목록은 모델 이름의 오름차순입니다.
  - **동작 순서**: 세 경로의 순서는 같으며, 조회하는 대상만 다릅니다. 서명된 주소는 곡 하나를 조회하는 경로만 발급합니다.

    ```mermaid
    sequenceDiagram
      actor A as 관리자
      participant FE as 프론트엔드 (관리자 화면)
      participant BE as 백엔드
      participant DB as PostgreSQL
      participant OS as 음원 저장소

      A->>FE: 곡과 버전을 고름
      FE->>BE: GET /api/admin/tracks/... (Cookie: diegesis_session)
      BE->>DB: 로그인 상태와 허용 목록 조회
      alt 로그인 상태가 없음
        BE-->>FE: 401 NOT_AUTHENTICATED
      else 허용 목록에 없음
        BE-->>FE: 403 NOT_ALLOWED
      else 관리자가 아님
        BE-->>FE: 403 ADMIN_ONLY
      else limit, offset, sort, q, version_no가 형식에 맞지 않음
        BE-->>FE: 400 VALIDATION_ERROR
      else 요청을 받음
        BE->>DB: 곡, 버전, 구간, 구간의 벡터가 있는 모델을 조회
        alt 곡이나 버전이 없음
          BE-->>FE: 404 NOT_FOUND
        else 모두 있음
          BE->>BE: 서명된 음원 주소 발급 (곡 하나를 조회할 때)
          BE-->>FE: 200 (저장된 내용)
          FE-->>A: 곡과 구간을 보여 줌
          A->>FE: 구간을 재생
          FE->>OS: 서명된 주소로 음원 요청
          OS-->>FE: 음원
        end
      end
    ```

### 4.13 Spotify 연결

지정 곡(4.7절)을 들으려는 사용자는 자기 Spotify 계정을 앱에 연결합니다. 연결은 선택이며, 앱의 로그인(4.2절)과는 별개입니다. 연결하지 않은 사용자도 그 밖의 기능을 모두 쓰며, 지정 곡이 있는 장면에서는 지정 곡 대신 장면의 벡터로 고른 후보를 듣습니다([DECISIONS.md](DECISIONS.md)의 D-67, D-72). 이렇게 설계한 이유는 [ADR-073](ADR.md#adr-073-spotify-연결의-흐름과-토큰의-저장)에 있습니다.

연결은 다음 순서로 이루어집니다.

1. 프론트엔드가 `POST /api/spotify/connect`를 호출해 Spotify의 동의 화면 주소(`authorization_url`)를 받고, 브라우저를 그 주소로 이동시킵니다.
2. 사용자가 Spotify에 로그인하고 동의하면 Spotify가 브라우저를 `{FRONTEND_URL}/api/spotify/callback`으로 돌려보냅니다. 프론트엔드의 개발 서버나 호스팅이 이 요청을 백엔드로 넘겨줍니다(4.2절의 3번과 같습니다).
3. 백엔드는 결과를 확인해 연결을 저장하고, 브라우저를 아래 표의 프론트엔드 주소 가운데 하나로 보냅니다.

| 프론트엔드의 주소 | 언제 보내지는가 | 프론트엔드가 보여 줄 것 |
| --- | --- | --- |
| `/?spotify=connected` | 연결을 저장했을 때 | 연결됐다는 안내 |
| `/?spotify=denied` | 사용자가 Spotify의 동의 화면에서 취소했을 때 | 따로 안내하지 않아도 됩니다. |
| `/?spotify=not_registered` | 연결하려는 Spotify 계정이 이 앱에 등록되어 있지 않을 때. 연결은 저장되지 않습니다. | 이 Spotify 계정은 앱에 등록되어 있지 않아서 지정 곡을 들을 수 없다는 안내 |
| `/?spotify=failed` | 연결이 끝나지 못했을 때. 연결을 시작한 브라우저와 결과를 받은 브라우저가 다르거나, 그 사이에 다른 사용자로 로그인했거나, Spotify와 통신하다 실패한 경우입니다. | 다시 연결해 달라는 안내 |

Spotify 쪽의 조건은 다음과 같습니다. 이 조건은 백엔드가 바꿀 수 없습니다.

- 이 앱은 Spotify의 Personal 등급 앱이어서, 앱을 만든 계정과 Spotify 개발자 대시보드에 등록한 다섯 명의 Spotify 계정만 쓸 수 있습니다([INFRA.md 3.10절](INFRA.md#310-spotify-연결-설정)).
- 곡 전체를 재생하려면 그 Spotify 계정이 Premium이어야 합니다.
- 등록된 계정인지는 백엔드가 연결할 때 확인하며, 등록되지 않은 계정의 연결은 저장하지 않습니다. Premium인지는 Spotify가 백엔드에 알려 주지 않으므로, 프론트엔드가 연결 직후에 확인해서 안내합니다(아래의 "프론트엔드가 지정 곡을 재생하는 방법").
- 연결한 뒤에도 Premium이 끝나거나 등록에서 빠질 수 있습니다. 그래서 연결한 사용자도 지정 곡을 재생하지 못할 수 있으며, 그때에는 그 후보를 건너뜁니다(4.7절의 재생 규칙 1번).

각 엔드포인트의 형식은 다음과 같습니다.

- **`POST /api/spotify/connect`**: Spotify 연결을 시작합니다.
  - **Request Header**

    ```http
    Cookie: diegesis_session=EViRNy6gNGLqNHYCTW4x_31HEbe5gZOm1Uf02Q0SiQM
    ```

  - **Request Body**: 없습니다.
  - **Response Header** (`200 OK`): 연결을 시작한 브라우저와 결과를 받는 브라우저가 같은지 확인하는 값(`state`)과 연결을 시작한 사용자의 ID를 쿠키에 담아 둡니다.

    ```http
    Set-Cookie: diegesis_spotify_state={state}.{user_id}; HttpOnly; SameSite=Lax; Path=/api/spotify; Max-Age=600
    Cache-Control: no-store
    ```

  - **Response Body**

    ```json
    {
      "authorization_url": "https://accounts.spotify.com/authorize?client_id=0123456789abcdef0123456789abcdef&response_type=code&redirect_uri=http%3A%2F%2F127.0.0.1%3A5173%2Fapi%2Fspotify%2Fcallback&scope=streaming%20user-read-email%20user-read-private%20user-modify-playback-state&state={state}&show_dialog=true"
    }
    ```

  - **설명**
    - 프론트엔드는 받은 `authorization_url`을 고치지 않고 브라우저의 주소로 넣습니다(`window.location.href`). `fetch`로 호출하지 않습니다.
    - 이미 연결한 사용자가 다시 호출해도 됩니다. 연결을 끝내면 새 연결이 옛 연결을 바꿉니다. 다른 Spotify 계정으로 바꿀 때 씁니다.
    - `state`는 `secrets.token_urlsafe(32)`로 만든 43자의 base64url 문자열입니다. `FRONTEND_URL`이 `https`로 시작하면 쿠키에 `Secure`가 더 붙습니다.
    - 요청하는 권한(`scope`)은 `streaming`, `user-read-email`, `user-read-private`, `user-modify-playback-state`입니다. 앞의 셋은 Spotify의 Web Playback SDK가 요구하는 것이고, 마지막은 재생할 곡을 지정하는 데 필요합니다. 백엔드는 등록된 계정인지 확인하려고 Spotify의 프로필을 한 번 조회하지만, 응답의 내용은 쓰지도 저장하지도 않습니다.
    - `show_dialog=true`를 붙이므로, 전에 동의한 사용자에게도 Spotify가 동의 화면을 다시 보여 줍니다. 어느 Spotify 계정을 연결하는지를 사용자가 확인하게 하려는 것입니다.
    - Spotify는 돌아올 주소에 `localhost`를 받지 않습니다. 그래서 로컬에서 Spotify 연결을 쓸 때에는 프론트엔드를 `http://127.0.0.1:5173`으로 열고, 백엔드의 `FRONTEND_URL`도 그 값으로 둡니다([CONFIGURATION.md 3.7절](CONFIGURATION.md#37-spotify-연결)). 위 예시의 `redirect_uri`가 그 경우입니다.

- **`GET /api/spotify/callback`**: Spotify가 연결의 결과를 돌려주는 주소입니다. 프론트엔드가 직접 호출하지 않습니다.
  - **Request Header**: 연결을 시작할 때 심은 `diegesis_spotify_state` 쿠키와 로그인 상태의 쿠키를 브라우저가 붙입니다. 결과는 Spotify가 주소 뒤에 붙여 주는 `code`와 `state` 쿼리로 전달됩니다.

    ```http
    GET /api/spotify/callback?code=AQDx7...&state={state}
    Cookie: diegesis_spotify_state={state}.{user_id}; diegesis_session=EViRNy6gNGLqNHYCTW4x_31HEbe5gZOm1Uf02Q0SiQM
    ```

    사용자가 동의 화면에서 취소하면 `code` 대신 `error` 쿼리가 옵니다.

    ```http
    GET /api/spotify/callback?error=access_denied&state={state}
    ```

  - **Request Body**: 없습니다.
  - **Response Header** (`302 Found`): 어느 경우든 `diegesis_spotify_state` 쿠키를 지웁니다.

    ```http
    Location: http://127.0.0.1:5173/?spotify=connected
    Set-Cookie: diegesis_spotify_state=; Max-Age=0; Path=/api/spotify
    ```

  - **Response Body**: 없습니다.
  - **설명**
    - 이 경로도 관문(2.2절)을 거칩니다. 로그인 상태의 쿠키는 `SameSite=Lax`이므로, Spotify에서 돌아오는 화면 이동에도 붙습니다. 로그인 상태가 없거나 만료됐으면 `401 NOT_AUTHENTICATED`를 응답합니다.
    - 쿠키의 `state`와 쿼리의 `state`는 `hmac.compare_digest`로 비교하며, 어느 한쪽이 비어 있으면 맞지 않는 것으로 봅니다. 쿠키에 담긴 사용자 ID가 지금 로그인한 사용자와 다르면 연결하지 않습니다.
    - 백엔드는 `code`를 Spotify의 토큰으로 바꾸고, 그 가운데 refresh token만 암호화해서 저장합니다. access token은 저장하지 않습니다([ARCHITECTURE.md 6절](ARCHITECTURE.md#6-데이터-모델)).
    - 백엔드는 토큰을 받은 직후 그 access token으로 Spotify의 `GET https://api.spotify.com/v1/me`를 한 번 호출해, 연결하려는 계정이 이 앱에 등록되어 있는지 확인합니다. Spotify가 `403`을 응답하면 등록되지 않은 계정이므로 연결을 저장하지 않고 `/?spotify=not_registered`로 보냅니다. 그 사용자에게 전에 저장한 연결이 있다면 그대로 둡니다. Spotify가 등록되지 않은 계정에 `403`을 응답한다는 것은 Spotify의 문서에 적힌 것이며, 직접 확인하지는 않았습니다.
    - 그 사용자의 연결이 이미 있으면 새 연결로 바꿉니다.
    - 실패의 자세한 원인은 주소에 담지 않고 백엔드의 로그에만 남깁니다.
  - **동작 순서**

    ```mermaid
    sequenceDiagram
      actor U as 사용자
      participant B as 브라우저 (프론트엔드)
      participant BE as 백엔드
      participant SP as Spotify
      participant DB as PostgreSQL

      U->>B: Spotify 연결 버튼을 누른다
      B->>BE: POST /api/spotify/connect (Cookie: diegesis_session)
      Note over BE,DB: 출처 확인(2.4절)과 관문(2.2절)을 거칩니다.
      BE->>BE: 임의의 state를 만든다
      BE-->>B: 200 (authorization_url)<br/>Set-Cookie: diegesis_spotify_state (state.user_id)
      B->>SP: authorization_url로 이동
      U->>SP: 로그인하고 동의한다
      SP-->>B: 302 Location: {FRONTEND_URL}/api/spotify/callback?code&state
      B->>BE: GET /api/spotify/callback?code&state<br/>(Cookie: diegesis_spotify_state, diegesis_session)
      Note over BE,DB: 관문(2.2절)을 거칩니다. 통과하지 못하면 401이나 403을 응답합니다.
      alt error 쿼리가 access_denied
        BE-->>B: 302 /?spotify=denied
      else 다른 error 쿼리가 있음, 쿠키가 두 부분이 아님, state가 비었거나 다름, 또는 쿠키의 사용자가 지금 사용자와 다름
        BE-->>B: 302 /?spotify=failed
      else state와 사용자가 맞음
        BE->>SP: code를 토큰으로 교환 (Client ID와 secret)
        alt 교환에 실패했거나 refresh token이 없음
          BE-->>B: 302 /?spotify=failed
        else 교환에 성공
          SP-->>BE: access token, refresh token, scope
          BE->>SP: GET /v1/me (방금 받은 access token)
          alt 403 (이 앱에 등록되지 않은 계정)
            BE-->>B: 302 /?spotify=not_registered
          else Spotify에 닿지 못했거나 다른 오류
            BE-->>B: 302 /?spotify=failed
          else 200
            BE->>BE: refresh token을 암호화
            BE->>DB: spotify_connections에 이 사용자의 연결을 넣거나 바꿈
            BE-->>B: 302 /?spotify=connected
          end
        end
      end
      Note over B,BE: 302 응답은 모두 diegesis_spotify_state 쿠키를 지웁니다.
    ```

- **`POST /api/spotify/token`**: Spotify로 곡을 재생할 때 쓰는 access token을 받습니다.
  - **Request Header**

    ```http
    Cookie: diegesis_session=EViRNy6gNGLqNHYCTW4x_31HEbe5gZOm1Uf02Q0SiQM
    ```

  - **Request Body**: 없습니다.
  - **Response Header** (`200 OK`)

    ```http
    Cache-Control: no-store
    ```

  - **Response Body** (`200 OK`)

    ```json
    {
      "access_token": "BQB6e2Xq...",
      "expires_at": "2026-12-08T08:28:07Z"
    }
    ```

  - **Response Body** (`404 Not Found`): 그 사용자가 Spotify를 연결하지 않았으면 2.3절의 형식으로 `SPOTIFY_NOT_CONNECTED`를 응답합니다. 연결은 저장되어 있지만 Spotify가 그 연결을 더는 받지 않는 경우에도 같은 응답이며, 이때 백엔드는 저장된 연결을 지웁니다. 사용자가 Spotify의 계정 화면에서 이 앱의 접근을 끊었거나, 연결한 지 여섯 달이 지나 Spotify가 그 연결을 만료시킨 경우가 여기에 해당합니다.
  - **Response Body** (`502 Bad Gateway`): Spotify에 닿지 못했거나 Spotify가 그 밖의 오류를 응답하면 2.3절의 형식으로 `BAD_GATEWAY`를 응답합니다. 저장된 연결은 그대로 둡니다.
  - **설명**
    - 백엔드는 호출될 때마다 저장된 refresh token으로 Spotify에서 새 access token을 받아 응답합니다. access token은 백엔드에 저장하지 않습니다. 한 시간 뒤에 만료되는 값이어서 저장해도 그동안의 캐시일 뿐이며, 그 역할은 받은 값을 메모리에 두는 프론트엔드가 합니다.
    - access token은 한 시간쯤 유효하며, `expires_at`이 그 만료 시각입니다. 프론트엔드는 받은 값을 메모리에만 두고, `expires_at`이 가까워지거나 Spotify가 토큰을 거절했을 때 다시 호출합니다. `localStorage` 같은 곳에 저장하지 않습니다.
    - access token에는 연결할 때 사용자가 동의한 권한만 들어 있습니다.
    - 프론트엔드는 이 경로의 응답으로 그 사용자가 Spotify를 연결했는지를 압니다. `200`이면 연결한 사용자이고, `404 SPOTIFY_NOT_CONNECTED`이면 연결하지 않은 사용자입니다. 연결했는지만 조회하는 경로는 따로 없습니다. 다시 연결하려면 `POST /api/spotify/connect`부터 시작합니다.
    - 백엔드는 그 사용자의 연결을 잠그고 읽으며, 응답할 때까지 잠금을 쥡니다. 그래서 같은 사용자의 요청이 겹치면 뒤의 요청은 앞의 요청이 끝난 뒤에, 그때 저장되어 있는 연결로 access token을 받습니다. Spotify가 refresh token을 새 값으로 바꿔 주더라도 뒤의 요청이 옛 값을 보내 실패하지 않습니다. 프론트엔드가 따로 할 일은 없습니다.
    - 상태를 바꾸지 않는 것처럼 보이는 이 경로가 `POST`인 것은, 토큰을 내주는 요청이 출처 확인(2.4절)을 거치게 하기 위해서입니다.
  - **동작 순서**

    ```mermaid
    sequenceDiagram
      participant FE as 프론트엔드
      participant BE as 백엔드
      participant DB as PostgreSQL
      participant SP as Spotify

      FE->>BE: POST /api/spotify/token (Cookie: diegesis_session)
      Note over BE,DB: 출처 확인(2.4절)과 관문(2.2절)을 거칩니다.
      BE->>DB: 이 사용자의 연결을 잠그고 조회 (SELECT ... FOR UPDATE)
      alt 연결이 없음
        BE-->>FE: 404 SPOTIFY_NOT_CONNECTED
      else 연결이 있음
        BE->>BE: 저장된 refresh token을 복호화
        BE->>SP: refresh token으로 access token을 요청 (Client ID와 secret)
        alt Spotify가 그 refresh token을 받지 않음 (invalid_grant), 또는 복호화할 수 없음
          BE->>DB: 연결을 지움
          BE-->>FE: 404 SPOTIFY_NOT_CONNECTED
        else Spotify에 닿지 못했거나 다른 오류
          BE-->>FE: 502 BAD_GATEWAY
        else 성공
          SP-->>BE: access token, 유효 시간 (새 refresh token이 함께 올 수 있음)
          opt 새 refresh token이 왔음
            BE->>DB: 연결의 refresh token을 새 값으로 바꿈
          end
          BE-->>FE: 200 (access_token, expires_at)
        end
      end
      Note over BE,DB: 잠금은 응답하면서 트랜잭션이 끝날 때 풀립니다.
    ```

- **`DELETE /api/spotify/connection`**: Spotify 연결을 끊습니다.
  - **Request Header**

    ```http
    Cookie: diegesis_session=EViRNy6gNGLqNHYCTW4x_31HEbe5gZOm1Uf02Q0SiQM
    ```

  - **Request Body**: 없습니다.
  - **Response Body**: `204 No Content`이며 본문이 없습니다.
  - **설명**
    - 백엔드에 저장된 그 사용자의 연결을 지웁니다. 연결이 없는 사용자가 호출해도 `204`입니다.
    - 연결을 끊으면 백엔드에는 그 사용자의 Spotify 정보가 남지 않습니다([DECISIONS.md](DECISIONS.md)의 D-69). 프론트엔드는 메모리에 둔 access token을 버리고 재생 중인 Spotify의 곡을 멈춥니다.
    - Spotify 쪽에 남아 있는 이 앱의 접근 권한은 사용자가 Spotify의 계정 화면(앱 관리)에서 끊을 수 있습니다. 백엔드는 그것을 대신 끊지 못합니다.

**프론트엔드가 지정 곡을 재생하는 방법.** 아래의 재생 방법은 백엔드 담당자가 자기 계정(Premium 베이직 요금제)으로 확인한 것입니다(2026-12-08). 곡 전체를 재생할 수 없는 계정의 동작은 Spotify의 문서에 적힌 것이며, 직접 확인하지는 않았습니다.

- **연결한 사용자:** Spotify의 Web Playback SDK(`https://sdk.scdn.co/spotify-player.js`)로 브라우저 안에 재생 기기를 만듭니다.
  1. `Spotify.Player`를 만들 때 `getOAuthToken` 콜백에서 `POST /api/spotify/token`으로 받은 `access_token`을 넘깁니다. SDK는 토큰이 필요할 때마다 이 콜백을 부릅니다.
  2. `ready` 이벤트로 받은 `device_id`를 기억합니다.
  3. 지정 곡을 재생할 때 Spotify의 Web API를 직접 호출합니다. 응답은 `204`입니다.

     ```http
     PUT https://api.spotify.com/v1/me/player/play?device_id={device_id}
     Authorization: Bearer {access_token}
     Content-Type: application/json

     { "uris": ["spotify:track:{spotify_track_id}"], "position_ms": 0 }
     ```

  4. 곡이 끝났는지는 SDK의 `player_state_changed` 이벤트로 압니다.
  5. 재생이 시작되면 그 후보의 `started`를, 곡이 끝까지 재생되면 `completed`를 반응 기록으로 보냅니다(4.8절). `position_ms`에는 `player_state_changed`로 받은 재생 상태의 `position`을 담습니다.
- **연결 직후의 확인:** `/?spotify=connected`로 돌아오면 곧바로 위의 1번과 2번을 해서 재생 기기를 만듭니다. `ready` 이벤트가 오면 연결됐다고 안내하고, `account_error` 이벤트가 오면 Premium 계정이 아니어서 지정 곡을 재생할 수 없다고 안내합니다. 그 연결은 그대로 두며, 끊을지는 사용자가 정합니다.
- **곡 전체를 재생할 수 없는 계정:** SDK의 `account_error` 이벤트(Premium이 아닌 계정)나 재생 요청의 `403`(연결한 뒤에 앱의 등록에서 빠진 계정)으로 압니다. 이때에는 연결하지 않은 사용자와 같이 다룹니다.
- **연결하지 않은 사용자:** 지정 곡을 재생하지 않습니다. `POST /api/spotify/token`의 `404 SPOTIFY_NOT_CONNECTED`로 연결하지 않았음을 알고, `designated`인 후보를 건너뛰어 `embedding`인 후보를 재생합니다(4.7절의 재생 규칙 1번). Spotify의 Embed(iframe)와 미리듣기는 쓰지 않습니다([DECISIONS.md](DECISIONS.md)의 D-72).
- **콘텐츠 보안 정책(CSP):** 프론트엔드의 CSP는 SDK의 스크립트와 그것이 만드는 iframe(`https://sdk.scdn.co`), 그리고 `https://api.spotify.com`으로 가는 요청을 허용해야 합니다.
- **자동 재생:** 브라우저는 사용자의 조작 없이 시작하는 재생을 막을 수 있습니다. 페이지를 넘기는 조작에 이어서 재생이 시작되는지는 프론트엔드가 브라우저마다 확인합니다(5절).

## 5. 프론트엔드와 더 합의할 것

- 독자가 페이지를 빠르게 연달아 넘길 때 위치 알림 요청을 얼마나 묶어서 보낼지 정해야 합니다.
- 지정 곡의 재생(4.13절의 Web Playback SDK)이 사용자의 조작 없이 시작되는지를 브라우저마다 확인해야 합니다. 시작되지 않는 브라우저에서 지정 곡을 어떻게 다룰지도 함께 정합니다.
