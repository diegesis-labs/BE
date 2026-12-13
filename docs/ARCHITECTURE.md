---
title: ARCHITECTURE(아키텍처)
description: Diegesis 백엔드가 어떤 부품으로 이루어져 있고, 책을 읽는 동안 어떤 순서로 동작하며, 어떤 데이터를 저장하는지를 그림 위주로 설명하는 문서다.
---
# 아키텍처

이 문서는 1차 마일스톤(MVP)의 백엔드 구조를 그림으로 보여 주고, 그림마다 설명을 덧붙입니다. 각 선택을 왜 했는지는 [ADR.md](ADR.md)에, 낯선 용어의 뜻은 [GLOSSARY.md](GLOSSARY.md)에 따로 정리되어 있으므로 이 문서에서는 반복하지 않습니다.

## 1. 설계의 목표

백엔드는 다음 세 가지를 해내야 합니다.

1. 허용된 사용자가 Google 계정으로 들어와 책을 읽으면, 페이지를 넘길 때 그 장면에 어울리는 곡을 골라 줍니다.
2. 어떤 장면에 어떤 곡이 어떤 임베딩 모델로 후보에 올랐는지, 그리고 사용자가 무엇을 듣고 어떻게 반응했는지를 빠짐없이 기록합니다. MVP의 목적이 평가 자료를 모으는 것이기 때문입니다.
3. AI팀이 백엔드 코드를 고치지 않고도 새 책, 새 음원, 새 임베딩 모델을 추가할 수 있게 합니다.

반대로 다음 일은 MVP에서 하지 않습니다. 

1. 서버에서 AI 모델을 실행하지 않고,
2. 일반 사용자의 책 업로드를 받지 않으며,
3. 앱 안에서 설문을 받지 않습니다.

또한 다음 두 가지 결점이 있으면 모든 기능이 동작하더라도 실패로 간주합니다. 

1. 저작권이 있는 본문이 허용 목록 밖의 사람에게 보이는 것.
2. 평가에 쓸 기록이 빠지거나 임베딩 모델이 기록에 남지 않는 것.

## 2. 전체 구성

```mermaid
flowchart LR
  FE["프론트엔드 (React SPA)"]
  subgraph BE["백엔드 (Docker 컨테이너)"]
    API["독자용 API<br/>장면 선택, 선곡, 기록"]
    ADM["관리자 API<br/>묶음 검증과 적재"]
    DB[("PostgreSQL + pgvector")]
    API <--> DB
    ADM --> DB
  end
  OS[("오브젝트 저장소 (비공개)<br/>음원 파일")]
  subgraph AI["AI 레포 (GPU 환경, 오프라인 배치)"]
    B["산출물 묶음 (zip)"]
    M["음원 → 구간 분할 → 임베딩, 평가 라벨"]
    T["소설 → 장면 분할 → 캡션 → 임베딩, 평가 라벨"]
    M --> B
    T --> B
  end
  G["Google 로그인"]
  SP["Spotify<br/>지정 곡의 재생"]
  FE -- "/api 요청, 쿠키" --> API
  API -- "서명된 주소 발급" --> FE
  FE -- "서명된 주소로 음원 요청" --> OS
  API -- "로그인 확인" --> G
  API -- "연결한 사용자의 토큰 발급" --> SP
  FE -- "지정 곡 재생" --> SP
  ADM -- "AI팀이 산출물 묶음을 BE에 업로드" --- B
  OS -- "음원 파일은 AI팀이 직접 업로드" --- M
```

그림은 왼쪽부터 프론트엔드, 가운데에 백엔드와 오브젝트 저장소, 오른쪽에 AI 레포와 Google 로그인, Spotify의 순서로 놓았습니다. 화살표의 머리는 요청이나 파일이 **향하는 쪽**을 가리킵니다. 다만 AI 레포와 이어진 두 선은 이 배치를 유지하기 위해 화살표 머리 없이 그렸으며, 파일이 움직이는 방향은 선에 붙은 설명에 적었습니다.

이 그림에서 가장 중요한 점은 **백엔드가 AI 모델을 실행하지 않는다**는 것입니다. 장면을 나누고, 캡션을 쓰고, 임베딩을 만드는 일은 모두 AI 레포가 GPU가 있는 환경에서 미리 해 둡니다. 그리고 그 결과를 **산출물 묶음**이라는 파일로 내놓으면, 팀원이 관리자 API로 올리고 백엔드는 내용을 검사한 뒤 데이터베이스에 넣습니다. 따라서 AI 레포와 백엔드 사이의 약속은 **산출물 묶음의 파일 규격** 하나뿐이며, 그 규격은 [AI_CONTRACT.md](AI_CONTRACT.md)에 정의되어 있습니다.

한편 사용자가 책을 읽는 동안에는 **백엔드**가 데이터베이스 안에서 **벡터 검색만 수행**합니다. 장면의 벡터와 음악 구간의 벡터가 같은 임베딩 모델로 만들어져 있어서, 둘을 바로 비교할 수 있기 때문입니다. 그래서 일반 데이터와 벡터를 PostgreSQL 한곳에 함께 저장하며, 벡터를 다루는 기능은 **pgvector**라는 PostgreSQL 확장 기능이 제공합니다.

음원 파일은 용량이 크므로 데이터베이스가 아니라 **오브젝트 저장소**에 둡니다. 이때 오브젝트 저장소는 비공개로 두며, **음원 파일은 백엔드가 발급한 서명된 주소로만 받을 수 있습니다.** 서명된 주소(presigned URL)는 정해진 시간 동안만 유효한 임시 주소입니다. 백엔드는 로그인한 사용자에게 후보 곡을 줄 때마다 후보마다 서명된 주소를 새로 발급해서 응답에 담고, **브라우저는 그 주소로 저장소에서 음원을 직접 받아 재생**합니다. 따라서 음원 파일 자체는 백엔드를 거치지 않지만, 로그인하지 않은 사람이나 주소가 만료된 사람은 음원을 받을 수 없습니다. 이 규칙은 음원의 라이선스와 관계없이 항상 적용합니다.

본문에 직접 언급된 곡, 곧 지정 곡은 우리 저장소에 두지 않고 **Spotify로 재생**합니다. 재생은 브라우저가 Spotify에서 직접 하며, 음원은 백엔드를 거치지 않습니다. 백엔드는 지정 곡의 Spotify 트랙 ID를 후보에 담아 내주고, 자기 Spotify 계정을 연결한 사용자에게 재생에 쓸 토큰을 발급합니다. 연결하지 않은 사용자에게는 지정 곡을 재생하지 않으며, 그 장면에서는 장면의 벡터로 고른 곡이 나옵니다([DECISIONS.md](DECISIONS.md)의 D-57, D-67, D-72).

## 3. 책을 읽는 동안의 흐름

```mermaid
sequenceDiagram
  actor U as 독자
  participant FE as 프론트엔드 (리더)
  participant BE as 백엔드 API
  participant DB as PostgreSQL + pgvector
  participant OS as 오브젝트 저장소

  U->>FE: 책을 연다
  FE->>BE: GET /books/{id}/chapters/{no}
  BE-->>FE: 본문 (해당 챕터의 문단별 문장, 문장 인덱스)
  U->>FE: 페이지를 넘긴다
  FE->>BE: PUT /books/{id}/last-position (지금 페이지의 챕터 번호와 첫 문장 인덱스)
  BE->>DB: 읽은 위치 저장
  FE->>BE: POST /books/{id}/position (곡을 받을 페이지에서 보이는 문장 범위, 재생 중인 후보의 선곡 ID)
  BE->>DB: 범위와 겹치는 장면 조회
  BE->>BE: 우선순위에 따라 장면 하나 선택
  alt 겹치는 장면이 없거나, 재생 중인 곡이 방금 고른 장면의 후보
    BE-->>FE: keep (지금 곡 유지)
  else 새 장면이거나 재생 중인 곡이 없음
    BE->>DB: 장면 벡터와 가까운 음악 구간 검색
    DB-->>BE: 가장 가까운 구간 k개
    BE->>DB: 후보에 누른 좋아요와 싫어요 조회
    BE->>BE: 지정 곡 후보를 맨 앞에 두고, 구간마다 서명된 주소 발급
    BE->>DB: 후보마다 선곡 기록 저장
    BE-->>FE: play (후보 목록: 곡 정보, 서명된 음원 주소, 구간의 시작과 끝. 지정 곡은 Spotify 트랙 ID)
    alt 지정 곡 후보가 있음
      FE->>FE: 맨 앞의 지정 곡을 Spotify로 재생
    else 없음
      FE->>FE: 무작위로 후보 하나 선택
      FE->>OS: 서명된 주소로 음원 요청
      OS-->>FE: 음원
    end
  end
  U->>FE: 싫어요, 좋아요, 또는 그 취소
  FE->>BE: POST /recommendations/{id}/events
  BE->>DB: playback_events에 반응 기록 저장, likes나 dislikes에 대상(곡, 구간, 지정 곡)의 행을 넣거나 지움
  FE->>FE: 싫어요면 남은 후보 가운데 다음 것을 재생
```

위 그림의 각 단계를 순서대로 설명하면 다음과 같습니다. 요청과 응답의 정확한 형식과 프론트엔드의 재생 규칙은 [API.md](API.md#47-위치-알림)에 있습니다.

1. **본문을 받습니다.** 독자가 책을 열면 프론트엔드는 챕터의 본문을 문단과 문장으로 나뉜 형태로 받습니다. 그리고 문장마다 책 전체에서 통하는 문장 인덱스가 붙어 있습니다.
2. **보이는 범위를 알립니다.** 페이지를 나누는 일은 화면 크기와 글꼴을 아는 프론트엔드가 맡습니다. 그래서 페이지가 바뀔 때마다 프론트엔드는 두 가지를 백엔드에 보냅니다. 하나는 지금 화면의 챕터 번호와 첫 문장 인덱스이며, 백엔드는 이 값을 그 사용자가 이 책에서 **읽은 위치**로 저장해서 책을 다시 열 때 이어서 읽을 수 있게 합니다. 다른 하나는 위치 알림으로, 곡을 받을 화면에 보이는 첫 문장과 마지막 문장의 문장 인덱스를 보냅니다. 이때 지금 재생 중인 곡이 있다면, 그 후보를 받을 때 함께 받았던 **선곡 ID**도 같이 보냅니다. 프론트엔드는 쪽을 넘기자마자 곡을 틀 수 있도록 다음 화면의 범위로 위치 알림을 미리 보낼 수 있습니다. 두 요청은 경로가 다르고 서로 영향을 주지 않으므로, 위치 알림을 미리 보내거나 선곡이 실패해도 읽은 위치는 틀어지지 않습니다([ADR-072](ADR.md#adr-072-위치-알림의-판단-세부)).
3. **장면을 하나 고릅니다.** 백엔드는 그 범위와 겹치는 장면들을 찾습니다. 만약 한 페이지에 장면이 여러 개 걸쳐 있다면 아래의 우선순위로 하나를 고릅니다.
   1. 직접 언급 장면, 곧 본문에 언급된 곡이 하나라도 있는 장면을 가장 먼저 고릅니다. 언급된 곡에 Spotify 트랙 ID가 적혀 있는지는 보지 않습니다.
   2. 직접 언급 장면이 여럿이면 그 가운데에서, 하나도 없으면 겹치는 장면 전체에서, 페이지에서 가장 많은 문장을 차지하는 장면을 고릅니다.
   3. 분량이 같다면 먼저 나오는 장면을 고릅니다.

   장면은 모든 문장을 덮지 않으므로, 페이지와 겹치는 장면이 하나도 없을 수 있습니다. 그때에는 곡을 바꿀 근거가 없으므로 지금 곡을 유지하라는 뜻으로 `keep`을 응답하고, 선곡 기록을 남기지 않습니다.
4. **곡을 바꿀지 판단합니다.** 백엔드는 프론트엔드가 보낸 선곡 ID로 선곡 기록을 찾아서, 지금 재생 중인 곡이 **어느 장면의 후보였는지**를 확인합니다. '선곡'이란 아래 ERD에서 `recommendations` 테이블의 한 행, 곧 후보 하나를 의미합니다. 그 장면이 방금 고른 장면과 같다면 장면이 바뀌지 않은 것이므로, 백엔드는 후보를 새로 고르지 않고 지금 곡을 유지하라는 뜻으로 `keep`을 응답합니다. 이 비교가 없으면 장면 하나가 여러 페이지에 걸쳐 있을 때 페이지를 넘길 때마다 곡이 바뀌게 됩니다. 반면에 선곡 ID가 없다면, 곧 재생 중인 곡이 없다면 장면이 같더라도 새 후보를 고릅니다. 백엔드에 없는 선곡 ID나 다른 사용자의 선곡 ID도 없는 것으로 봅니다. 그리고 판단에 필요한 정보가 요청과 선곡 기록에 모두 들어 있으므로, 백엔드는 "직전에 어떤 장면의 곡을 틀었는지"를 따로 기억해 두지 않습니다.
5. **후보를 고릅니다.** 새 장면이라면 사용자가 설정한 임베딩 모델로 후보 구간 k개를 고르고, 그 장면에 지정 곡이 있으면 맨 앞에 둡니다. 자세한 방법은 바로 아래 4절에서 설명합니다.
6. **기록하고 응답합니다.** 백엔드는 구간마다 서명된 음원 주소를 발급하고, 후보마다 선곡 기록을 저장한 다음, 후보의 목록을 응답합니다. 우리 음악 목록의 구간인 후보에는 곡의 제목과 아티스트, 서명된 음원 주소와 그 만료 시각, 장면과 맞아떨어진 구간의 시작과 끝, 라이선스 표기가 들어 있습니다. 지정 곡인 후보에는 곡의 제목과 아티스트, Spotify 트랙 ID가 들어 있습니다. 서명을 기록보다 먼저 하는 것은 응답하지 못한 후보가 기록에 남지 않게 하기 위해서입니다. 이 단계들의 세부를 이렇게 정한 이유는 [ADR-072](ADR.md#adr-072-위치-알림의-판단-세부)에 있습니다.
7. **프론트엔드가 재생합니다.** 프론트엔드는 지정 곡인 후보가 있으면 맨 앞의 것을, 없으면 후보 가운데 하나를 무작위로 골라 재생합니다. 우리 음악 목록의 구간은 곡의 맨 앞이 아니라 **그 구간이 시작하는 위치부터** 시작해서 구간이 끝나는 위치에서 멈춥니다. 음악을 구간으로 나누어 임베딩하므로, 장면과 맞는다고 판단한 대상이 곡 전체가 아니라 그 구간이기 때문입니다. 지정 곡은 Spotify로 곡의 처음부터 한 번 재생하고, 그 곡을 재생할 수 없을 때에만 다음 후보로 넘어갑니다([DECISIONS.md](DECISIONS.md)의 D-70). 지정 곡이 끝난 뒤에도 같은 장면이 이어지는 동안에는 그 곡을 다시 틀지 않고 다른 곡도 틀지 않습니다(D-73).
8. **반응을 기록합니다.** 프론트엔드는 후보의 재생이 시작됐을 때, 끝까지 재생됐을 때, 좋아요나 싫어요를 누르거나 취소했을 때 각각 반응을 보냅니다. 여러 후보 가운데 실제로 재생된 것은 재생 시작의 기록으로 알 수 있습니다. 좋아요는 곡에 답니다. 우리 음악 목록의 후보는 그 곡에, 지정 곡 후보는 그 Spotify 곡에 답니다. 싫어요는 우리 음악 목록의 후보는 그 구간에, 지정 곡 후보는 그 Spotify 곡에 답니다. 좋아요와 싫어요는 다음 위치 알림부터 후보의 표시(`liked`, `disliked`)에 나타나지만, 후보를 고르는 데에는 쓰지 않습니다. 싫어요를 누르면 프론트엔드는 음악을 멈추지 않고 남은 후보 가운데 다음 것을 틀며, 후보를 모두 싫어요로 넘기면 다음 위치 알림 때까지 곡을 틀지 않습니다. 일시정지는 반응으로 보지 않으므로 기록하지 않습니다. 요청의 형식은 [API.md 4.8절](API.md#48-반응-기록)에, 이렇게 정한 이유는 [ADR-077](ADR.md#adr-077-반응-기록의-계약과-테이블)과 [DECISIONS.md](DECISIONS.md)의 D-74, D-75에 있습니다.

## 4. 후보를 고르는 방법

```mermaid
flowchart TD
  S["새 후보가 필요함"] --> D{"장면에 Spotify 트랙 ID가 적힌<br/>언급된 곡이 있는가"}
  D -- "예" --> DES["그 곡마다 지정 곡 후보를 만들어<br/>묶음에 적힌 순서대로 맨 앞에 둠"]
  D -- "아니오" --> Q
  DES --> Q["벡터 검색<br/>가장 가까운 구간을 채움"]
  Q --> LOG["후보마다 선곡 기록 저장<br/>(모델, 뽑힌 이유, 목록 안의 순서, 유사도)"]
  LOG --> R["play 응답 (후보 목록)"]
  R --> FE["프론트엔드가 재생할 후보를 고름"]
```

후보를 고르는 방식은 하나이며, 사용자가 설정 화면에서 바꿀 수 있는 것은 임베딩 모델뿐입니다. 평가에서 임베딩 모델끼리 비교하기 위해서입니다([DECISIONS.md](DECISIONS.md)의 D-49).

먼저 사용자가 고른 임베딩 모델로 만든 장면의 벡터와 가장 가까운 음악 구간을 데이터베이스에서 찾습니다. 사용자의 선곡 설정을 만들기 전에는 모든 사용자에게 설정값 `DEFAULT_EMBEDDING_MODEL`의 모델을 씁니다([CONFIGURATION.md](CONFIGURATION.md#34-선곡)). 그리고 후보의 단위는 곡이 아니라 구간입니다. 그래서 한 곡에서 나온 여러 구간이 후보에 함께 들어갈 수 있으며, 이를 따로 걸러 내지 않습니다. 장면의 분위기와 맞는 구간이라면 어느 곡에서 나왔든 재생하는 것이 맞기 때문입니다.

백엔드는 후보를 장면과 가까운 순서로 모두 응답하고, 그 가운데 무엇을 틀지는 프론트엔드가 무작위로 정합니다. 그래서 같은 장면을 다시 읽을 때마다 다른 곡이 나올 수 있고, 사용자가 싫어요를 누르면 서버에 다시 묻지 않고 곧바로 다른 후보를 틀 수 있습니다. 이렇게 정한 이유는 [ADR-020](ADR.md#adr-020-위치-알림은-후보-k개를-돌려주고-프론트엔드가-재생할-곡을-고른다)에 있습니다.

아래는 이 검색이 어떤 모양의 쿼리가 되는지를 보여 주는 개념 예시입니다. **실제 구현에서는 표현이 달라질 수 있습니다.**

```sql
-- 개념 예시: 장면과 가장 가까운 구간 k개를 가져온다.
SELECT v.track_id, s.id AS segment_id,
       e.embedding <=> :scene_vector AS distance        -- <=> 는 코사인 거리
FROM segment_embeddings e
JOIN track_segments s ON s.id = e.segment_id
JOIN track_versions v ON v.id = s.track_version_id
JOIN tracks t ON t.id = v.track_id
WHERE e.embedding_model_id = :model_id
  AND v.is_current                                      -- 곡마다 최신 버전의 구간만 본다
  AND NOT t.is_excluded                                 -- 검색에서 뺀 곡은 보지 않는다
ORDER BY distance
LIMIT :k;
```

이 검색은 벡터 인덱스 없이 모든 구간과 정확하게 비교합니다. 그래서 조건에 맞는 구간이 k개 이상이면 언제나 k개를 돌려받습니다. 이렇게 정한 이유는 [ADR-019](ADR.md#adr-019-정확-검색과-동기-적재)에 있습니다. 조건에 맞는 구간이 하나도 없고 지정 곡도 없으면 후보 목록은 비어 있습니다.

검색의 대상은 곡마다 최신 버전의 구간이며, 검색에서 빼기로 표시한 곡(`tracks.is_excluded`)의 구간은 대상에서 빠집니다(6절의 음악 영역).

그리고 이전에 이미 나온 곡을 따로 빼지 않으며, 사용자마다 빼는 것도 없습니다. 그 사용자의 좋아요와 싫어요는 후보를 고르는 데 쓰지 않고, 고른 후보에 표시(`liked`, `disliked`)로만 담습니다. 싫어요한 구간과 Spotify 곡도 다시 후보로 나오며, 싫어요를 어떻게 반영할지는 나중에 정합니다([DECISIONS.md](DECISIONS.md)의 D-75).

**지정 곡**은 직접 언급 장면의 본문에 언급된 바로 그 곡입니다. 책 묶음은 장면마다 언급된 곡의 제목과 아티스트를 담고, 사람이 Spotify에서 그 곡을 확인했다면 Spotify 트랙 ID도 함께 담습니다(`scenes.mentioned_tracks`). 백엔드는 고른 장면의 언급된 곡 가운데 Spotify 트랙 ID가 있는 곡마다 지정 곡 후보를 하나씩 만들어, 묶음에 적힌 순서대로 후보 목록의 맨 앞에 둡니다. 묶음에 적힌 순서가 곧 재생의 우선순위이며, 지정 곡 후보는 k에 세지 않습니다. 지정 곡은 우리 음악 목록이 아니라 Spotify로 재생하므로, 지정 곡 후보에는 구간과 음원 주소가 없습니다. 백엔드는 곡을 찾으려고 Spotify를 검색하지 않으며, Spotify 트랙 ID가 없는 곡은 후보로 만들지 않습니다. 지정 곡이 없거나 재생할 수 없을 때에도 장면의 벡터로 찾은 후보가 뒤에 있으므로, 분위기가 비슷한 곡을 틀 수 있습니다. 그리고 선곡 기록에는 "이 후보가 뽑힌 이유"를 지정 곡과 임베딩 가운데 하나로 남깁니다. 이렇게 정한 이유는 [ADR-042](ADR.md#adr-042-직접-언급된-곡을-받는-방식), [ADR-068](ADR.md#adr-068-책-묶음의-언급된-곡에-spotify-트랙-id를-받는다), [ADR-069](ADR.md#adr-069-지정-곡-후보의-형식과-순서)에 있습니다.

후보의 수 k는 설정값이며 [CONFIGURATION.md](CONFIGURATION.md#34-선곡)에서 바꿀 수 있습니다.

## 5. 산출물 묶음을 적재하는 흐름

```mermaid
sequenceDiagram
  actor A as 팀원 (관리자)
  participant BE as 백엔드 관리자 API
  participant DB as PostgreSQL + pgvector

  A->>BE: POST /admin/bundles (zip 파일)
  BE->>BE: 묶음 읽기와 검증
  alt 검증 실패
    BE-->>A: 오류 목록
  else 검증 성공
    BE->>DB: 하나의 트랜잭션으로 전부 저장
    BE-->>A: 성공
  end
```

적재는 묶음 단위로 전부 성공하거나 전부 실패합니다. 다시 말해 검증에서 하나라도 문제가 발견되면 데이터베이스에는 아무것도 들어가지 않으며, 무엇이 잘못됐는지를 오류 목록으로 응답합니다. 다만 규격에 없는 필드는 문제로 보지 않고 무시하며, 무시한 필드의 이름을 성공 응답에 담아 알립니다([ADR-044](ADR.md#adr-044-묶음-적재의-응답과-오류-규격에-없는-필드의-처리)). 길이가 1이 아닌 벡터도 문제로 보지 않고, 백엔드가 정규화해서 저장한 뒤 그 수를 성공 응답에 담아 알립니다([ADR-045](ADR.md#adr-045-책-묶음-검증의-보강)). 요청과 응답의 형식과 자세한 동작 순서는 [API.md 4.9절](API.md#49-관리자-산출물-묶음-적재)에 있습니다.

묶음은 메모리에서 풀어 읽습니다. 그래서 zip을 풀기 전에 목차에 적힌 크기의 합을 확인하고, 설정값 `BUNDLE_MAX_UNCOMPRESSED_SIZE_MB`([CONFIGURATION.md](CONFIGURATION.md#36-묶음-적재))를 넘는 묶음은 풀지 않고 거부합니다.

백엔드는 검증과 저장을 모두 마친 뒤에 응답합니다. 그래서 적재의 결과는 업로드 요청의 응답에 들어 있으며, 적재 작업을 따로 기록하지 않습니다([ADR-019](ADR.md#adr-019-정확-검색과-동기-적재)). 관리자는 적재된 책이 어떻게 저장됐는지를 버전별로 조회할 수 있습니다([API.md 4.11절](API.md#411-관리자-적재된-책-조회), [ADR-053](ADR.md#adr-053-관리자가-적재된-책을-조회하는-api)).

책 묶음의 문장들은 적재할 때 `manifest.json`에 적힌 챕터의 첫 문장 인덱스에 따라 챕터별로 나누고, 문장마다 붙은 문단 시작 표시에 따라 문단으로 묶어서, 챕터마다 JSON 하나로 저장합니다(6절의 `chapters`).

같은 책을 다시 올리면 기존 내용을 지우지 않고 **새 버전**으로 쌓습니다. 독자에게는 가장 최신 버전만 보이지만, 과거의 선곡 기록은 그 당시 버전의 장면을 계속 가리킵니다. 같은 책의 묶음이 동시에 올라오면 `books`의 행 잠금으로 한 번에 하나씩 저장합니다([ADR-047](ADR.md#adr-047-책-영역-테이블의-제약과-동시-적재)). 이렇게 정한 이유는 [ADR-013](ADR.md#adr-013-다시-올린-산출물의-보존-방식)에 있습니다.

음악 묶음도 같은 방식으로 쌓습니다. 묶음 하나에는 여러 곡이 들어 있으며, AI 레포가 붙인 곡 ID를 기준으로 **묶음에 든 곡마다 새 버전**을 만듭니다. 구간과 구간의 벡터는 버전에 속하고, 검색에는 곡마다 최신 버전의 구간만 쓰입니다. 묶음에 없는 곡은 건드리지 않으므로, 큰 음악 목록은 곡을 기준으로 여러 묶음에 나눠 올릴 수 있습니다. 과거의 선곡 기록은 당시 버전의 구간을 계속 가리킵니다. 같은 곡이 든 묶음이 동시에 올라오면 `tracks`의 행 잠금으로 한 번에 하나씩 저장합니다. 다시 올릴 때의 자세한 규칙은 [AI_CONTRACT.md 6절](AI_CONTRACT.md#6-같은-것을-다시-올릴-때)에, 이렇게 정한 이유는 [ADR-060](ADR.md#adr-060-음악은-곡마다-버전으로-쌓는다)에 있습니다.

음원 파일은 묶음에 들어 있지 않고 AI팀이 오브젝트 저장소에 먼저 올려 둡니다. 그래서 백엔드는 음악 묶음의 검증에서 오류가 없으면 묶음에 적힌 음원 파일이 저장소에 실제로 있는지를 확인하고, 하나라도 없으면 적재하지 않습니다([ADR-061](ADR.md#adr-061-음악-묶음-검증의-확정과-큰-묶음을-올리는-방법), [ADR-065](ADR.md#adr-065-음악-묶음-적재의-거부-조건-보강과-음원을-확인하는-때와-방법)). 관리자는 적재된 음악을 곡과 버전별로 조회하고, 서명된 주소로 음원을 들어 볼 수 있습니다([API.md 4.12절](API.md#412-관리자-적재된-음악-조회), [ADR-063](ADR.md#adr-063-관리자가-적재된-음악을-조회하는-api)).

또한 적재 과정을 "묶음을 읽고 검증하는 단계"와 "저장하는 단계"로 나누어 둡니다. 그러면 2차 마일스톤에서 원본 책을 올리면 서버가 AI 모델을 호출해 분석하는 방식으로 바꾸더라도, 저장하는 단계는 그대로 다시 쓸 수 있습니다.

## 6. 데이터 모델

```mermaid
erDiagram
  allowed_emails {
    text email PK "허용된 Google 이메일. 소문자만 (CHECK)"
    text role "user 또는 admin (CHECK)"
    timestamptz created_at "기본값 now()"
  }
  allowed_emails |o..o| users : "이메일 값으로 대응 (FK 아님)"

  users ||--o{ login_sessions : "로그인한다"
  users ||--|| user_settings : "설정을 가진다"
  users ||--o| spotify_connections : "Spotify를 연결한다"
  users ||--o{ reading_progress : "읽는다"
  users ||--o{ recommendations : "선곡을 받는다"
  users ||--o{ likes : "좋아요한다"
  users ||--o{ dislikes : "싫어요한다"
  users {
    uuid id PK
    text email UK "Google 이메일. 소문자만 (CHECK)"
    text google_sub UK "Google 계정의 식별자(sub)"
    text display_name "Google 계정의 이름. 비어 있을 수 있음 (NULL)"
    timestamptz created_at "기본값 now()"
  }
  login_sessions {
    text token_hash PK "쿠키에 담긴 값의 SHA-256 해시"
    uuid user_id FK "users 행을 지우면 함께 지움 (ON DELETE CASCADE)"
    timestamptz expires_at "만든 시각 + LOGIN_SESSION_TTL_HOURS. 늘리지 않음"
    timestamptz created_at "기본값 now()"
  }
  user_settings {
    uuid user_id PK
    int embedding_model_id FK
  }
  spotify_connections {
    uuid user_id PK "FK. users 행을 지우면 함께 지움 (ON DELETE CASCADE)"
    text refresh_token_encrypted "암호화한 Spotify의 refresh token"
    text scope "사용자가 동의한 권한"
    timestamptz created_at "기본값 now()"
    timestamptz updated_at "마지막으로 연결하거나 토큰을 바꾼 시각"
  }

  books ||--o{ book_versions : "버전을 가진다"
  books ||--o{ reading_progress : "읽힌다"
  book_versions ||--o{ chapters : "포함한다"
  book_versions ||--o{ scenes : "포함한다"
  books {
    text id PK "AI 레포가 붙인 ID. 영소문자, 숫자, 하이픈만 (CHECK)"
    text title
    text author "없을 수 있음 (NULL)"
    text language
    timestamptz created_at "기본값 now()"
    timestamptz updated_at "마지막으로 적재한 시각"
  }
  book_versions {
    uuid id PK
    text book_id FK "books 행을 지우면 함께 지움 (ON DELETE CASCADE)"
    int version_no "1부터 세는 버전 번호. 책 안에서 겹치지 않음 (UNIQUE)"
    boolean is_current "독자에게 보이는 버전인지. 책마다 true는 하나 (부분 UNIQUE)"
    timestamptz created_at "기본값 now()"
  }
  chapters {
    uuid book_version_id PK "FK. 버전을 지우면 함께 지움 (ON DELETE CASCADE)"
    int chapter_no PK "1부터 세는 챕터 번호"
    text title
    int first_sentence_idx "챕터의 첫 문장 인덱스"
    int last_sentence_idx "챕터의 마지막 문장 인덱스"
    jsonb content "문단과 문장으로 묶은 챕터 본문"
  }
  scenes ||--o{ scene_embeddings : "벡터를 가진다"
  scenes ||--o{ recommendations : "선곡의 근거가 된다"
  scenes {
    uuid id PK
    uuid book_version_id FK "버전을 지우면 함께 지움 (ON DELETE CASCADE)"
    text external_id "AI 레포가 붙인 ID. 버전 안에서 겹치지 않음 (UNIQUE)"
    int start_sentence_idx
    int end_sentence_idx
    text caption
    real valence "평가 라벨. 없을 수 있음 (NULL)"
    real arousal "평가 라벨. 없을 수 있음 (NULL)"
    jsonb tags "평가 라벨. 없을 수 있음 (NULL)"
    jsonb gems "평가 라벨. 없을 수 있음 (NULL)"
    jsonb mentioned_tracks "본문에 언급된 곡의 목록 (제목, 아티스트, Spotify 트랙 ID). 없으면 빈 목록"
  }

  tracks ||--o{ track_versions : "버전을 가진다"
  tracks |o--o{ recommendations : "선곡된다"
  tracks |o--o{ likes : "좋아요를 받는다"
  track_versions ||--o{ track_segments : "포함한다"
  track_segments ||--o{ segment_embeddings : "벡터를 가진다"
  track_segments |o--o{ recommendations : "후보가 된다"
  track_segments |o--o{ dislikes : "싫어요를 받는다"
  tracks {
    text id PK "AI 레포가 붙인 ID. 영소문자, 숫자, 밑줄, 하이픈만 (CHECK)"
    text title
    text artist
    int duration_ms "곡의 길이. 0보다 큼 (CHECK)"
    text license "라이선스의 SPDX 식별자. 라이선스 목록의 값만 (CHECK)"
    text attribution "화면에 표시할 저작자 표기"
    text storage_key UK "오브젝트 저장소 안의 키. 예: audio/track_0001100.mp3"
    boolean is_excluded "검색에서 뺀 곡인지. 기본값 false. SQL로만 바꿈"
    timestamptz created_at "기본값 now()"
    timestamptz updated_at "마지막으로 적재한 시각"
  }
  track_versions {
    uuid id PK
    text track_id FK "tracks 행을 지우면 함께 지움 (ON DELETE CASCADE)"
    int version_no "1부터 세는 버전 번호. 곡 안에서 겹치지 않음 (UNIQUE)"
    boolean is_current "검색에 쓰이는 버전인지. 곡마다 true는 하나 (부분 UNIQUE)"
    timestamptz created_at "기본값 now()"
  }
  track_segments {
    uuid id PK
    uuid track_version_id FK "버전을 지우면 함께 지움 (ON DELETE CASCADE)"
    text external_id "AI 레포가 붙인 ID. 버전 안에서 겹치지 않음 (UNIQUE)"
    int start_ms "구간이 시작하는 위치. 0 이상 (CHECK)"
    int end_ms "구간이 끝나는 위치. start_ms보다 큼 (CHECK)"
    real valence "평가 라벨. 없을 수 있음 (NULL)"
    real arousal "평가 라벨. 없을 수 있음 (NULL)"
    jsonb tags "평가 라벨. 없을 수 있음 (NULL)"
    jsonb gems "평가 라벨. 없을 수 있음 (NULL)"
  }

  embedding_models ||--o{ scene_embeddings : "만든다"
  embedding_models ||--o{ segment_embeddings : "만든다"
  embedding_models ||--o{ recommendations : "선곡에 쓰인다"
  embedding_models {
    int id PK "데이터베이스가 붙이는 번호 (IDENTITY)"
    text name UK "예: muq-mulan"
    int dim "차원. 1 이상 16000 이하 (CHECK)"
    timestamptz created_at "기본값 now()"
  }
  scene_embeddings {
    uuid scene_id PK "FK. 장면을 지우면 함께 지움 (ON DELETE CASCADE)"
    int embedding_model_id PK "FK. 벡터가 남아 있는 모델은 지울 수 없음"
    vector embedding "차원을 고정하지 않음. 길이 1로 정규화한 값"
  }
  segment_embeddings {
    uuid segment_id PK "FK. 구간을 지우면 함께 지움 (ON DELETE CASCADE)"
    int embedding_model_id PK "FK. 벡터가 남아 있는 모델은 지울 수 없음"
    vector embedding "차원을 고정하지 않음. 길이 1로 정규화한 값"
  }

  reading_progress {
    uuid user_id PK "FK. users 행을 지우면 함께 지움 (ON DELETE CASCADE)"
    text book_id PK "FK. books 행을 지우면 함께 지움 (ON DELETE CASCADE)"
    int chapter_no "마지막으로 읽은 챕터. 1 이상 (CHECK)"
    int first_sentence_idx "마지막으로 본 페이지의 첫 문장 인덱스. 0 이상 (CHECK)"
    timestamptz updated_at "마지막으로 저장한 시각"
  }
  recommendations ||--o{ playback_events : "반응을 받는다"
  recommendations {
    uuid id PK "선곡 ID. 서버가 만듦"
    uuid user_id FK "기록이 있는 사용자는 지울 수 없음"
    uuid scene_id FK "기록이 있는 장면은 지울 수 없음"
    uuid candidate_list_id "위치 알림 응답 하나에 담긴 후보들이 같이 가지는 값. 서버가 만듦"
    int rank_idx "후보 목록 안에서의 순서. 0 이상 (CHECK). 목록 안에서 겹치지 않음 (UNIQUE)"
    text selection_reason "designated 또는 embedding (CHECK)"
    int embedding_model_id FK "후보 목록을 만들 때 쓴 모델"
    text track_id FK "embedding인 행에만 있음 (NULL). 기록이 있는 곡은 지울 수 없음"
    uuid segment_id FK "embedding인 행에만 있음 (NULL). 기록이 있는 구간은 지울 수 없음"
    float8 similarity "double precision. 장면과 구간의 코사인 유사도. embedding인 행에만 있음 (NULL)"
    text spotify_track_id "지정 곡의 Spotify 트랙 ID. designated인 행에만 있음 (NULL)"
    timestamptz created_at "기본값 now()"
  }
  playback_events {
    uuid id PK "서버가 만듦"
    uuid recommendation_id FK "선곡 기록을 지우면 함께 지움 (ON DELETE CASCADE)"
    text type "started, completed, liked, unliked, disliked, undisliked (CHECK)"
    int position_ms "곡 전체에서의 재생 위치. 0 이상 (CHECK)"
    timestamptz created_at "기본값 now()"
  }
  likes {
    uuid id PK "서버가 만듦"
    uuid user_id FK "users 행을 지우면 함께 지움 (ON DELETE CASCADE)"
    text track_id FK "우리 곡의 좋아요에만 있음 (NULL). 곡을 지우면 함께 지움 (ON DELETE CASCADE)"
    text streaming_service "지정 곡의 좋아요에만 있음 (NULL). 지금은 spotify만 (CHECK)"
    text streaming_track_id "지정 곡의 좋아요에만 있음 (NULL). 그 서비스의 곡 ID"
    timestamptz created_at "기본값 now()"
  }
  dislikes {
    uuid id PK "서버가 만듦"
    uuid user_id FK "users 행을 지우면 함께 지움 (ON DELETE CASCADE)"
    uuid segment_id FK "우리 구간의 싫어요에만 있음 (NULL). 구간을 지우면 함께 지움 (ON DELETE CASCADE)"
    text streaming_service "지정 곡의 싫어요에만 있음 (NULL). 지금은 spotify만 (CHECK)"
    text streaming_track_id "지정 곡의 싫어요에만 있음 (NULL). 그 서비스의 곡 ID"
    timestamptz created_at "기본값 now()"
  }
```

이 그림은 데이터 모델의 유일한 원천이며, Epic 문서는 이 그림을 가리키기만 합니다([DECISIONS.md](DECISIONS.md)의 D-56). 테이블의 세부 타입과 제약은 그 테이블을 만드는 Epic의 계약을 정할 때 이 그림에 확정합니다. 그래서 타입이 PostgreSQL의 타입(`text`, `timestamptz` 등)으로 적힌 테이블은 확정된 것이고, `string`이나 `timestamp`처럼 적힌 테이블은 아직 초안입니다. `PK`가 여러 컬럼에 붙어 있는 테이블은 그 컬럼들의 조합이 한 줄을 가리킨다는 뜻입니다. 그림을 읽을 때 알아 두면 좋은 점은 다음과 같습니다.

- **사용자 영역**
  - **허용 목록:** `allowed_emails`가 출입문 역할을 합니다.
    - Google 로그인에 성공하더라도 이 목록에 이메일이 없으면 `users`에 등록되지 않습니다.
    - `role`이 `admin`인 사람만 관리자 API를 쓸 수 있습니다.
    - 백엔드는 보호된 경로의 요청마다 이 테이블을 확인하므로, 목록에서 빠지거나 역할이 바뀐 사람에게는 다음 요청부터 그 결과가 적용됩니다.
    - 허용 목록은 관리 API 없이 SQL로 넣고 빼며, 그 SQL은 [README](../README.md#허용-목록에-사람-넣고-빼기)에 있습니다([ADR-024](ADR.md#adr-024-허용-목록의-관리와-확인)).
  - **허용 목록과 사용자의 관계:** `allowed_emails`와 `users`는 외래 키로 잇지 않고 이메일 값으로만 대응합니다.
    - 아직 로그인한 적이 없는 사람도 허용 목록에 있을 수 있고, 목록에서 빠진 사람의 `users` 행과 기록은 그대로 남아야 하기 때문입니다.
    - 두 테이블의 이메일은 소문자로만 저장하며, `CHECK (email = lower(email))` 제약이 이를 강제합니다.
  - **사용자의 식별:** `users`는 사람을 이메일과 Google 계정의 식별자(`google_sub`, OpenID Connect의 `sub`)의 쌍으로 식별합니다.
    - Google에서는 한 이메일 주소가 시간이 지나 다른 Google 계정에 붙을 수 있지만, `sub`는 계정마다 다르고 다시 쓰이지 않습니다.
    - 그래서 처음 로그인할 때 두 값을 함께 저장하고, 그 뒤에 이메일만 같거나 `google_sub`만 같은 계정이 로그인하면 거부합니다([ADR-027](ADR.md#adr-027-로그인-흐름과-로그인-상태의-보안-보강)).
    - 허용 목록은 이메일로 확인합니다.
  - **로그인 상태:** `login_sessions`는 로그인 상태를 한 줄씩 담습니다.
    - 쿠키의 값을 그대로 저장하지 않고 SHA-256 해시로 바꿔서 저장합니다.
    - 사용자 한 명의 로그인 상태를 찾거나 지울 수 있도록 `login_sessions(user_id)`에 인덱스를 둡니다.
    - 따로 도는 정리 작업은 두지 않습니다. 만료된 행은 조회할 때 거르고, 그 사용자가 다시 로그인할 때 지웁니다.
    - 로그인 상태를 오래 쓰지 않아도 만료 시각 전에는 끊지 않습니다. 즉 유휴 만료는 두지 않습니다.
    - 로그인 상태의 수명은 아래 표와 같이 관리합니다([ADR-027](ADR.md#adr-027-로그인-흐름과-로그인-상태의-보안-보강)).

    | 때 | 하는 일 |
    | --- | --- |
    | 로그인에 성공했을 때 | 새 행을 만듭니다. `expires_at`은 지금에 `LOGIN_SESSION_TTL_HOURS`를 더한 시각입니다. 같은 트랜잭션에서, 요청에 붙어 온 옛 `diegesis_session`이 가리키는 행과 그 사용자의 만료된 행을 지웁니다. |
    | 보호된 경로를 요청할 때 | `expires_at`이 지금보다 뒤이고, `created_at`이 그 사람의 `allowed_emails.created_at`과 같거나 그보다 늦은 행만 받아들입니다. 행을 바꾸지 않으므로 `expires_at`은 늘어나지 않습니다. |
    | 로그아웃할 때 | 요청에 붙은 쿠키의 행만 지웁니다. 같은 사람이 다른 기기에서 만든 행은 그대로 둡니다. |
    | 허용 목록에서 사람을 뺄 때 | README의 SQL이 같은 트랜잭션에서 그 사람의 행을 모두 지웁니다. 지우지 않았더라도, 그 사람을 다시 넣으면 `allowed_emails.created_at`이 새로 정해지므로 옛 행은 받아들여지지 않습니다. |

  - **비어 있을 수 있는 컬럼:** 이 세 테이블에서 `users.display_name`을 뺀 컬럼은 모두 `NOT NULL`입니다.
  - **Spotify 연결:** `spotify_connections`는 Spotify를 연결한 사용자마다 한 줄을 담습니다. 연결했는지는 이 줄이 있는지로 정하며, 앱에 등록되지 않은 Spotify 계정의 연결은 저장하지 않습니다.
    - 저장하는 것은 Spotify의 refresh token과 사용자가 동의한 권한뿐입니다. access token, Spotify의 프로필과 이메일은 저장하지 않습니다.
    - refresh token은 설정값 `SPOTIFY_TOKEN_ENCRYPTION_KEY`의 키로 암호화한 값만 저장합니다([CONFIGURATION.md 3.7절](CONFIGURATION.md#37-spotify-연결)). 그래서 데이터베이스의 내용만으로는 사용자의 Spotify 계정에 접근할 수 없습니다.
    - 사용자가 다시 연결하면 그 줄을 새 값으로 바꾸고, 연결을 끊으면 지웁니다. Spotify가 더는 받지 않는 연결도 토큰을 요청받았을 때 지웁니다([API.md 4.13절](API.md#413-spotify-연결)).
    - `users`의 행을 지우면 함께 지워집니다. 컬럼은 모두 `NOT NULL`입니다.
    - 이렇게 정한 이유는 [ADR-073](ADR.md#adr-073-spotify-연결의-흐름과-토큰의-저장)에 있습니다.

- **책 영역**
  - **책과 버전:** 책 한 권이 여러 버전을 가질 수 있고, 챕터와 장면은 특정 버전에 속합니다.
    - `books`의 제목, 저자, 언어는 가장 최근에 적재한 묶음의 값이며, 같은 책을 다시 올리면 덮어씁니다.
    - 버전의 번호는 책 안에서 겹치지 않습니다(`UNIQUE (book_id, version_no)`).
    - 독자에게 보이는 버전은 책마다 하나뿐입니다(`is_current`가 `true`인 행에 건 `book_id`의 부분 유니크 인덱스).
  - **챕터의 본문:** 문단과 문장으로 묶은 JSON 하나로 `content`에 저장합니다.
    - 그 모양은 `{"paragraphs": [...]}`인 객체이며, 이 `paragraphs`의 배열은 [API.md 4.6절](API.md#46-챕터-본문) 응답의 `paragraphs`와 같습니다.
    - 따라서 문장 인덱스는 `content` 안에 들어 있고, 문장마다 행을 따로 두지 않습니다.
    - 그 대신 챕터의 첫 문장 인덱스와 마지막 문장 인덱스를 컬럼으로 두어, 위치 알림으로 받은 문장 인덱스가 그 챕터 안에 있는지 확인합니다.
  - **장면:** 시작 문장 인덱스와 끝 문장 인덱스로 범위를 표현합니다.
    - `external_id`는 묶음 안에서 장면과 벡터를 잇는 ID이며 한 버전 안에서만 겹치지 않습니다(`UNIQUE (book_version_id, external_id)`). 그래서 같은 장면이라도 버전이 다르면 `scenes`의 다른 행입니다.
    - 위치 알림이 문장 인덱스로 장면을 찾을 수 있도록 `scenes(book_version_id, start_sentence_idx)`에 인덱스를 둡니다.
  - **평가 라벨:** 장면과 구간에 같은 네 컬럼(`valence`, `arousal`, `tags`, `gems`)으로 붙습니다.
    - 네 컬럼은 모두 비어 있을 수 있습니다. 묶음이 라벨을 담지 않아도 되기 때문입니다.
    - 선곡에는 쓰지 않고, 평가 자료를 내보낼 때 선곡 기록과 함께 내보냅니다.
    - 값의 규칙은 [AI_CONTRACT.md 2절](AI_CONTRACT.md#라벨에-대한-규칙)에, 이렇게 정한 이유는 [ADR-041](ADR.md#adr-041-평가-라벨을-선택으로-받는다)에 있습니다.
  - **직접 언급된 곡:** 장면의 `mentioned_tracks`에 제목과 아티스트의 목록으로 담습니다.
    - 언급된 곡이 없는 장면은 빈 목록입니다.
    - 항목은 `title`, `artist`, `spotify_track_id`를 키로 가지는 객체이며, 목록의 순서는 묶음에 적힌 순서 그대로입니다. `spotify_track_id` 키가 없는 항목은 Spotify 트랙 ID가 없는 곡으로 읽습니다([ADR-068](ADR.md#adr-068-책-묶음의-언급된-곡에-spotify-트랙-id를-받는다)).
    - 장면은 음악 영역의 곡을 가리키지 않으므로, 책 묶음과 음악 묶음은 어느 쪽을 먼저 올려도 됩니다.
  - **지우기:** 책 영역 안의 외래 키는 모두 `ON DELETE CASCADE`입니다.
    - 그래서 `books`의 행 하나를 지우면 그 책의 버전, 챕터, 장면, 장면 벡터가 함께 지워집니다. 그 책의 읽은 위치(`reading_progress`)도 함께 지워집니다.
    - 다만 그 책의 장면을 가리키는 선곡 기록이 있으면 지워지지 않으므로, 선곡 기록을 먼저 지웁니다(기록 영역의 "지우기").
    - 운영 중에 책을 지우는 기능은 없으며, 이 규칙은 예시 묶음의 책을 SQL 한 줄로 지우기 위한 것입니다([DECISIONS.md](DECISIONS.md)의 D-58).
  - **비어 있을 수 있는 컬럼:** 이 영역의 컬럼은 `books.author`와 평가 라벨 네 컬럼을 빼면 모두 `NOT NULL`입니다.
  - 제약을 이렇게 정한 이유는 [ADR-047](ADR.md#adr-047-책-영역-테이블의-제약과-동시-적재)에 있습니다.

- **음악 영역**
  - **곡과 버전:** 곡 하나가 여러 버전을 가질 수 있고, 구간은 특정 버전에 속합니다. 책 영역의 책과 버전과 같은 모양입니다.
    - `tracks`의 제목, 아티스트, 길이, 라이선스, 저작자 표기는 가장 최근에 적재한 묶음의 값이며, 같은 곡을 다시 올리면 덮어씁니다.
    - 버전의 번호는 곡 안에서 겹치지 않습니다(`UNIQUE (track_id, version_no)`).
    - 검색에 쓰이는 버전은 곡마다 하나뿐입니다(`is_current`가 `true`인 행에 건 `track_id`의 부분 유니크 인덱스).
    - 묶음에 든 곡마다 새 버전이 생기며, 구간을 나누는 방식이나 벡터나 평가 라벨 가운데 무엇이 바뀌었든 마찬가지입니다(5절).
  - **곡의 ID와 음원:** 곡의 ID는 AI 레포가 붙인 것을 그대로 쓰며, 영소문자, 숫자, 밑줄, 하이픈으로 된 64자 이하의 값입니다(`CHECK`).
    - `storage_key`는 오브젝트 저장소 안의 키이며, 묶음에 적힌 음원 파일의 이름 앞에 `audio/`를 붙인 값입니다. 두 곡이 같은 음원 파일을 가리킬 수 없습니다(`UNIQUE`).
    - 한 번 적재한 곡의 `storage_key`는 바뀌지 않습니다. 구간의 위치가 그 음원 파일을 기준으로 하기 때문입니다([AI_CONTRACT.md 3.5절](AI_CONTRACT.md#35-음원-파일)).
  - **구간:** 시작 위치와 끝 위치로 범위를 표현합니다.
    - `external_id`는 묶음 안에서 구간과 벡터를 잇는 ID이며 한 버전 안에서만 겹치지 않습니다(`UNIQUE (track_version_id, external_id)`). 그래서 범위가 같은 구간이라도 버전이 다르면 `track_segments`의 다른 행입니다.
    - 구간의 길이에는 하한과 상한을 두지 않습니다. 구간이 하나도 없는 버전도 있을 수 있으며, 그 곡은 검색에 나오지 않습니다.
    - 구간에도 장면과 같은 평가 라벨 네 컬럼이 붙습니다(책 영역의 "평가 라벨").
  - **검색에서 빼기:** `tracks.is_excluded`가 `true`인 곡은 최신 버전의 구간이 있더라도 검색에 나오지 않습니다.
    - 이 값은 묶음 적재로 바뀌지 않으며, 백엔드 담당자가 SQL로만 바꿉니다. 저작권 같은 문제가 생긴 곡을 묶음을 다시 올리지 않고 곧바로 빼기 위한 것입니다([DECISIONS.md](DECISIONS.md)의 D-62).
    - 이 값은 모든 사용자에게서 곡을 빼는 것입니다. 사용자의 싫어요(`dislikes`)는 검색에서 빼는 데 쓰지 않습니다(4절).
  - **지우기:** 음악 영역 안의 외래 키는 모두 `ON DELETE CASCADE`입니다.
    - 그래서 `tracks`의 행 하나를 지우면 그 곡의 버전, 구간, 구간 벡터가 함께 지워집니다. 운영 중에 곡을 지우는 기능은 없으며, 지울 때에는 SQL을 씁니다.
    - 다만 선곡 기록이 가리키는 곡과 구간은 지워지지 않습니다(기록 영역의 "지우기"). 그런 곡은 지우지 않고 검색에서 뺍니다.
  - **비어 있을 수 있는 컬럼:** 이 영역의 컬럼은 평가 라벨 네 컬럼을 빼면 모두 `NOT NULL`입니다.
  - 음악을 이렇게 쌓는 이유는 [ADR-060](ADR.md#adr-060-음악은-곡마다-버전으로-쌓는다)에 있습니다.

- **임베딩 영역**
  - **임베딩 모델의 허용 목록:** `embedding_models`는 백엔드가 받는 임베딩 모델의 허용 목록이며, 묶음은 이 테이블에 있는 모델의 벡터만 담을 수 있습니다(7절).
    - 모델의 이름은 겹치지 않습니다(`UNIQUE (name)`).
    - 차원은 1 이상 16000 이하입니다(`CHECK`). pgvector의 `vector`가 16000차원까지 담기 때문이며, 이렇게 정한 이유는 [ADR-050](ADR.md#adr-050-묶음-적재의-거부-조건-보강과-임베딩-모델-차원의-상한)에 있습니다.
  - **벡터:** 장면의 벡터와 구간의 벡터가 각각 "어떤 모델이 만들었는지"를 함께 저장합니다.
    - 이 구조 덕분에 같은 장면에 대해 MuQ-MuLan의 벡터와 LAION-CLAP의 벡터를 나란히 가질 수 있습니다.
    - 벡터는 길이가 1이 되도록 정규화한 값으로 저장합니다(5절).
    - 벡터에서 모델로 가는 외래 키에는 `ON DELETE CASCADE`를 걸지 않으므로, 벡터가 남아 있는 모델은 지워지지 않습니다.

- **읽기 상태**
  - `reading_progress`가 사용자와 책의 쌍마다 한 줄씩 담습니다.
  - 여기에는 마지막으로 읽은 위치가 들어가며, 읽은 위치를 저장하는 요청([API.md 4.7절](API.md#47-위치-알림))을 받을 때마다 그 요청의 챕터 번호와 첫 문장 인덱스로 갱신합니다.
  - 책의 버전을 가리키지 않습니다. 그래서 책이 다시 적재되어 저장된 위치가 최신 버전의 챕터 범위 밖이 되면, 책 정보의 응답은 읽은 위치가 없는 것으로 내줍니다([API.md 4.5절](API.md#45-책-목록과-책-정보)).
  - 사용자나 책의 행을 지우면 함께 지워집니다. 컬럼은 모두 `NOT NULL`입니다.

- **기록 영역**
  - **선곡 기록:** `recommendations`가 평가의 중심입니다.
    - 한 행이 후보 하나이며, 누구에게, 어느 장면 때문에, 어떤 모델로, 어떤 이유로, 목록의 몇 번째 후보로 이 구간이 올랐는지를 남깁니다.
    - 위치 알림 응답 하나에 담긴 후보들은 같은 `candidate_list_id`로 묶이므로, 나중에 "그때 어떤 후보들이 함께 나왔는지"를 되짚어 볼 수 있습니다. `rank_idx`는 그 목록 안에서의 순서이며 0부터 셉니다. 프론트엔드가 후보 가운데 하나를 무작위로 틀기 때문에, 응답한 순서는 이 값으로만 남습니다.
    - 3절에서 설명한 `keep` 판단도 이 기록의 `scene_id`를 읽어서 합니다.
    - **뽑힌 이유에 따라 채우는 열:** `embedding`인 행은 곡(`track_id`), 구간(`segment_id`), 유사도(`similarity`)가 있고 `spotify_track_id`가 없습니다. `designated`인 행은 `spotify_track_id`만 있고 앞의 세 값이 없습니다. 이 조건을 `CHECK` 제약이 지킵니다. 나머지 열은 모두 `NOT NULL`입니다.
    - **유사도:** `similarity`는 장면의 벡터와 구간의 벡터의 코사인 유사도, 곧 `1 − 코사인 거리`입니다. 1에 가까울수록 가깝습니다.
    - **지우기:** 선곡 기록이 가리키는 외래 키에는 `ON DELETE CASCADE`를 걸지 않습니다. 그래서 선곡 기록이 남아 있는 사용자, 장면, 임베딩 모델, 곡, 구간은 지워지지 않습니다. 예시 묶음의 책과 곡을 지울 때에는 그것을 가리키는 선곡 기록을 먼저 지우며, 그 SQL은 [README](../README.md)에 있습니다.
    - 제약을 이렇게 정한 이유는 [ADR-071](ADR.md#adr-071-읽기-상태와-선곡-기록-테이블의-제약)에 있습니다.
  - **반응 기록:** `playback_events`는 프론트엔드가 보낸 반응([API.md 4.8절](API.md#48-반응-기록))을 한 줄씩 담는 기록입니다.
    - 검증을 통과한 요청마다 한 줄을 더하며, 고치거나 지우지 않습니다. 같은 반응이 두 번 오면 두 줄입니다.
    - 후보 가운데 실제로 재생된 것은 `started`로 압니다.
    - 반응이 가리키는 사용자, 장면, 곡, 구간은 선곡 기록(`recommendation_id`)을 따라가서 압니다. 그래서 반응의 맥락(어느 장면에서, 언제, 곡의 어디쯤에서)은 이 테이블에만 둡니다.
    - 선곡 기록을 지우면 그 기록의 반응도 함께 지워집니다(`ON DELETE CASCADE`). 반응은 선곡 기록에 딸린 것이고, README의 예시 묶음을 지우는 SQL이 선곡 기록을 먼저 지우기 때문입니다.
  - **좋아요와 싫어요:** `likes`와 `dislikes`는 사용자가 지금 무엇을 좋아요하고 싫어요한 상태인지를 담습니다.
    - 반응 기록이 요청을 받을 때마다 남기는 로그라면, 이 두 테이블은 그 결과로 남은 상태입니다. `liked`나 `disliked`가 오면 행을 넣고, `unliked`나 `undisliked`가 오면 그 행을 지웁니다. 위치 알림은 후보의 표시(`liked`, `disliked`)를 채울 때 이 두 테이블만 읽습니다.
    - 두 테이블은 "사용자가 지금 이 대상을 어떻게 여기는가"만 담고, 장면 같은 맥락은 담지 않습니다. 그래서 어느 장면에서 누른 반응이든 같은 대상이면 같은 행이며, 표시도 어느 장면에서나 같습니다.
    - 좋아요는 곡에 답니다. 우리 곡은 `track_id`에, 지정 곡은 서비스와 그 서비스의 곡 ID의 쌍(`streaming_service`, `streaming_track_id`)에 답니다.
    - 싫어요는 우리 곡은 구간(`segment_id`)에, 지정 곡은 쌍에 답니다([ADR-022](ADR.md#adr-022-싫어요는-구간-단위로-기록한다)).
    - 한 줄의 대상은 정확히 하나입니다. 우리 곡(또는 구간)의 열만 있거나, 쌍의 두 열만 있어야 하며, 이 조건을 `CHECK` 제약이 지킵니다.
    - 같은 사용자가 같은 대상을 두 번 담지 않습니다(`UNIQUE (user_id, track_id)` 또는 `(user_id, segment_id)`, 그리고 `UNIQUE (user_id, streaming_service, streaming_track_id)`). 그래서 같은 반응을 여러 번 받아도 상태는 한 번 받은 것과 같습니다.
    - 테이블의 이름은 "싫어요한 것을 어떻게 다룬다"는 정책이 아니라 "싫어요했다"는 사실을 담도록 지었습니다. 정책은 후보를 고르는 쿼리(4절)에만 두며, 지금은 좋아요와 싫어요를 후보를 고르는 데 쓰지 않으므로 그 쿼리는 이 두 테이블을 읽지 않습니다([DECISIONS.md](DECISIONS.md)의 D-75).
    - 외래 키는 모두 `ON DELETE CASCADE`입니다. 이 두 테이블은 선곡 기록 같은 평가의 원본이 아니라 사용자에게 딸린 상태이기 때문입니다(읽기 상태의 `reading_progress`와 같습니다).
    - `streaming_service`의 값과 쌍을 다루는 방법은 [ADR-075](ADR.md#adr-075-스트리밍-서비스를-더할-수-있는-구조)의 등록표를 따릅니다.
    - 이렇게 정한 이유는 [ADR-077](ADR.md#adr-077-반응-기록의-계약과-테이블)에 있습니다.

## 7. 임베딩 모델을 쉽게 추가하는 구조

백엔드는 임베딩 모델을 실행하지 않고 그 모델이 만든 벡터만 저장합니다. 그래서 백엔드에게 임베딩 모델은 코드가 아니라 **등록된 데이터 한 줄**입니다. `embedding_models` 테이블이 백엔드가 받는 모델의 허용 목록이자 유일한 원천입니다. 새 모델을 추가할 때에는 백엔드 담당자가 이 테이블에 모델의 이름과 차원을 SQL로 한 줄 넣고, 그 뒤에 AI팀이 그 모델로 만든 벡터를 담은 산출물 묶음을 올립니다. 묶음의 `manifest.json`에 적힌 모델의 이름과 차원이 이 테이블의 값과 같아야 적재되며, 테이블에 없는 이름이거나 차원이 다르면 적재가 실패합니다. 따라서 백엔드 코드를 고칠 필요가 없고, 팀마다 모델 이름을 다르게 적어서 같은 모델이 둘로 등록되는 일도 없습니다. 허용 목록의 이메일과 같은 방식이며, 이렇게 정한 이유는 [ADR-043](ADR.md#adr-043-임베딩-모델의-허용-목록)에 있습니다.

처음에는 마이그레이션이 `muq-mulan`(512차원)과 `test-random`(512차원)을 넣어 둡니다. `test-random`은 예시 묶음의 무작위 벡터에 붙이는 이름이며, 실사용 테스트 전에 그 벡터와 함께 지웁니다([DECISIONS.md](DECISIONS.md)의 D-58).

모델마다 차원이 다를 수 있으므로, 벡터를 담는 컬럼에는 차원을 고정하지 않습니다.

사용자는 설정 화면에서 등록된 임베딩 모델 가운데 하나를 직접 고르며, 고른 값은 `user_settings`에 저장됩니다. 테이블에 모델을 넣으면 설정 화면의 선택지에도 바로 나타납니다([API.md 4.4절](API.md#44-선곡-설정)). 반면에 후보를 고르는 방식은 4절의 한 가지뿐이므로, 방식을 갈아 끼우는 인터페이스는 두지 않습니다([ADR-021](ADR.md#adr-021-선곡-방식의-추상화를-없애고-설정에는-임베딩-모델만-둔다)).

## 8. 코드 구조

```mermaid
flowchart TD
  subgraph IN["들어오는 쪽"]
    R["router<br/>HTTP 요청을 받아 형식을 검사"]
  end
  subgraph CORE["핵심 로직"]
    SV["service<br/>장면 선택, 선곡, 기록 등의 규칙"]
    P["포트<br/>바깥에 기대하는 기능의 약속"]
    SV --> P
  end
  subgraph OUT["나가는 쪽 (어댑터)"]
    RP["repository<br/>PostgreSQL 읽기와 쓰기"]
    VS["pgvector 벡터 검색<br/>(음악 저장소)"]
    ST["오브젝트 저장소"]
    GI["Google 로그인"]
    SPA["Spotify 계정 서비스"]
    BR["산출물 묶음 읽기"]
  end
  R --> SV
  P -.-> RP
  P -.-> VS
  P -.-> ST
  P -.-> GI
  P -.-> SPA
  P -.-> BR
```

코드는 기능별로 폴더를 나누고, 각 기능 폴더 안에서는 `router`, `service`, `repository`의 순서로만 의존합니다. 그리고 핵심 로직이 바깥 세계와 닿는 지점은 모두 포트로 추상화합니다. 따라서 `service`는 PostgreSQL이나 Google 같은 특정 기술의 이름을 알지 못하며, 실제 구현체는 바깥에서 넣어 줍니다. 이 구조의 장점은 기술을 바꿀 때 어댑터만 새로 만들면 되고, 테스트할 때에는 가짜 어댑터를 끼워 넣을 수 있다는 것입니다.


| 포트                                     | MVP에서 쓰는 어댑터                     | 나중에 바꿀 수 있는 것          |
| -------------------------------------- | -------------------------------- | ---------------------- |
| `VectorSearch` (위치 알림의 `service`가 장면의 벡터와 가까운 구간을 곡의 정보와 함께 찾습니다) | `app/music/repository.py`의 `MusicRepository` (PostgreSQL의 pgvector) | Qdrant 같은 전용 벡터 데이터베이스 |
| `ObjectStorage` (음원 파일의 서명된 주소를 발급하고, 음원 파일이 있는지 확인합니다) | `app/adapters/storage.py`의 Cloudflare R2 어댑터([ADR-064](ADR.md#adr-064-로컬에서도-r2의-음원-버킷을-읽는다)) | S3, GCS            |
| `IdentityProvider`                     | Google                           | 다른 소셜 로그인              |
| `BundleReader`                         | zip 묶음                           | AI 모델 서비스 호출 (2차 마일스톤) |
| `SpotifyProvider` (Spotify의 동의 화면 주소를 만들고, 인가 코드를 토큰으로 바꾸고, 그 계정이 앱에 등록되어 있는지 확인하며, refresh token으로 access token을 받습니다) | `app/adapters/spotify.py`의 Spotify 어댑터 (httpx) | |
| `TokenCipher` (Spotify의 refresh token을 암호화하고 복호화합니다) | `app/adapters/token_cipher.py`의 Fernet 어댑터 (`cryptography`) | 키 관리 서비스(KMS) |
| `LoginLookup` (관문이 로그인 상태를 찾습니다)     | `app/auth/repository.py`의 `AuthRepository` (PostgreSQL) | 로그인 상태 전용 저장소 |
| `AuthStore` (로그인 `service`가 허용 목록, 사용자, 로그인 상태를 읽고 씁니다) | `app/auth/repository.py`의 `AuthRepository` (PostgreSQL) | 로그인 상태 전용 저장소 |
| `BookStore` (묶음 적재 `service`가 등록된 임베딩 모델을 읽고, 검증을 마친 책을 새 버전으로 저장합니다) | `app/books/repository.py`의 `BooksRepository` (PostgreSQL) | |
| `BookReader` (독자용 조회 `service`가 책 목록, 책 정보, 최신 버전의 챕터 본문을 읽습니다) | `app/books/repository.py`의 `BooksRepository` (PostgreSQL) | |
| `BookInspector` (관리자용 조회 `service`가 적재된 책의 버전, 챕터, 장면을 읽습니다) | `app/books/repository.py`의 `BooksRepository` (PostgreSQL) | |
| `MusicStore` (묶음 적재 `service`가 등록된 임베딩 모델과 이미 적재된 곡의 음원 키를 읽고, 검증을 마친 곡들을 새 버전으로 저장합니다) | `app/music/repository.py`의 `MusicRepository` (PostgreSQL) | |
| `TrackInspector` (관리자용 조회 `service`가 적재된 곡의 목록, 버전, 구간을 읽습니다) | `app/music/repository.py`의 `MusicRepository` (PostgreSQL) | |
| `SceneReader` (위치 알림의 `service`가 책의 최신 버전에서 챕터의 문장 범위, 문장 범위와 겹치는 장면, 장면의 벡터를 읽습니다) | `app/books/repository.py`의 `BooksRepository` (PostgreSQL) | |
| `ReadingProgressStore` (독자용 `service`가 읽은 위치를 저장하고 읽습니다) | `app/books/repository.py`의 `BooksRepository` (PostgreSQL) | |
| `SpotifyConnectionStore` (Spotify 연결의 `service`가 사용자의 연결을 잠그고 읽고, 넣거나 바꾸고, 지웁니다) | `app/spotify/repository.py`의 `SpotifyRepository` (PostgreSQL) | |
| `RecommendationStore` (위치 알림의 `service`가 이름으로 임베딩 모델을 찾고, 후보들의 선곡 기록을 저장하며, 선곡 ID로 그 후보의 장면을 찾습니다) | `app/recommendation/repository.py`의 `RecommendationRepository` (PostgreSQL) | |
| `ReactionTargetReader` (반응 기록의 `service`가 선곡 ID와 사용자로 그 선곡 기록이 가리키는 곡과 구간, 또는 지정 곡의 쌍을 찾습니다) | `app/recommendation/repository.py`의 `RecommendationRepository` (PostgreSQL) | |
| `ReactionStore` (반응 기록의 `service`가 반응을 `playback_events`에 더하고, `likes`와 `dislikes`에 대상의 행을 넣거나 지웁니다) | `app/playback/repository.py`의 `PlaybackRepository` (PostgreSQL) | |
| `ReactionStateReader` (위치 알림의 `service`가 후보의 곡, 구간, 쌍 가운데 사용자가 좋아요하고 싫어요한 상태인 것을 읽습니다) | `app/playback/repository.py`의 `PlaybackRepository` (PostgreSQL) | |

포트(Protocol)는 모두 `app/core/ports.py`에 선언합니다. 기능 폴더의 `service`가 저장소에 기대하는 약속도 포트이며, 그 약속이 주고받는 레코드도 같은 파일에 둡니다. 공통 층(`app/core/`)은 기능 폴더와 어댑터를 import하지 않습니다. 관문처럼 공통 층이 기능 폴더의 저장소를 써야 하면 포트로 선언하고, 구현체는 `app/main.py`의 `create_app()`이 넣습니다([ADR-029](ADR.md#adr-029-공통-층과-기능-폴더의-의존-방향)).

구현체를 넣는 곳은 포트의 종류에 따라 다릅니다.

| 포트의 종류 | 구현체를 넣는 곳 | 예 |
| --- | --- | --- |
| 바깥 세계와 닿는 어댑터 | `app/main.py`의 `create_app()`이 서버가 시작될 때 넣습니다. | `IdentityProvider` |
| 공통 층이 쓰는 저장소 포트 | `create_app()`이 요청의 데이터베이스 세션으로 구현체를 만드는 함수를 넣습니다([ADR-029](ADR.md#adr-029-공통-층과-기능-폴더의-의존-방향)). | `LoginLookup` |
| 기능 폴더 안에서만 쓰는 저장소 포트 | 그 기능 폴더의 `router.py`가 FastAPI 의존성으로 요청의 데이터베이스 세션에서 만들어 `service`에 넘깁니다. 의존성 함수는 같은 폴더의 `repository.py`에 둡니다([ADR-033](ADR.md#adr-033-기능-폴더-안에서-쓰는-저장소-포트의-구현체를-넣는-곳)). | `AuthStore` (`get_auth_repository`) |

테스트에서는 `app.dependency_overrides`로 이 구현체들을 가짜로 바꿉니다.

묶음 적재(`app/admin/`)는 다른 기능 폴더의 테이블에 씁니다. 책 묶음의 `service`는 묶음을 읽는 `BundleReader`와 책을 저장하는 `BookStore`에만 기대고, `app/admin/router.py`가 `app/books/repository.py`의 의존성 함수로 저장소의 구현체를 넣습니다. 묶음을 읽는 어댑터는 zip을 열어 파일을 JSON과 Parquet로 읽는 데까지 하고, 규격의 검증은 `app/admin/`의 순수 로직이 합니다. 여러 기능이 함께 가리키는 `embedding_models`의 모델은 `app/core/models.py`에 둡니다([ADR-048](ADR.md#adr-048-묶음-적재의-코드-배치)).

음악 묶음도 같은 경로와 같은 `service`로 받습니다. `service`는 `manifest.json`의 `bundle_type`으로 책과 음악을 가르고, 음악 묶음이면 곡을 저장하는 `MusicStore`와 음원이 있는지 확인하는 `ObjectStorage`를 씁니다. 두 묶음이 함께 쓰는 검사(필수 필드, 평가 라벨, 벡터, 무시한 필드)는 `app/admin/`의 공통 모듈 `validation_common.py` 하나에 있고, 책 묶음의 검증(`validation.py`)과 음악 묶음의 검증(`music_validation.py`)이 그것을 씁니다. 음악 영역의 모델과 저장소는 `app/music/`에 둡니다([ADR-066](ADR.md#adr-066-음악-적재와-조회의-코드-배치)).

책의 조회는 부르는 사람에 따라 두 폴더로 나뉩니다. 독자용 경로와 `service`는 `app/books/`에 두고, 관리자가 적재된 책을 조회하는 경로와 `service`는 `app/admin/`의 `books_router.py`, `books_service.py`, `books_schemas.py`에 둡니다. 두 `service`는 각각 `BookReader`와 `BookInspector`에만 기대고, 두 포트의 구현은 `app/books/repository.py`의 `BooksRepository` 하나가 맡습니다. `app/admin/books_router.py`는 묶음 적재와 같은 방식으로 `app/books/repository.py`의 의존성 함수로 구현체를 넣습니다([ADR-056](ADR.md#adr-056-책-조회의-코드-배치와-읽기-포트)).

관리자가 적재된 음악을 조회하는 경로와 `service`는 `app/admin/`의 `tracks_router.py`, `tracks_service.py`, `tracks_schemas.py`에 둡니다. 이 `service`는 `TrackInspector`와, 서명된 음원 주소를 발급하는 `ObjectStorage`에만 기댑니다(ADR-066).

위치 알림은 세 영역에 닿습니다. 경로와 `service`, 선곡 기록의 모델과 저장소는 `app/recommendation/`에 두고, 화면에 걸친 장면 가운데 하나를 고르는 규칙은 순수 함수로 `app/recommendation/scene_choice.py`에 둡니다. `service`는 장면을 읽는 `SceneReader`, 가까운 구간을 찾는 `VectorSearch`, 선곡 기록을 다루는 `RecommendationStore`, 서명된 음원 주소를 발급하는 `ObjectStorage`, 후보의 좋아요와 싫어요 상태를 읽는 `ReactionStateReader`에만 기댑니다. `SceneReader`는 `app/books/repository.py`가, 벡터 검색은 `app/music/repository.py`가 구현하며, `app/recommendation/router.py`가 네 폴더(`app/books/`, `app/music/`, `app/recommendation/`, `app/playback/`)의 의존성 함수로 구현체를 넣습니다. 벡터 검색을 위한 어댑터는 따로 두지 않습니다. 읽은 위치를 저장하는 경로는 위치 알림과 따로 `app/books/`의 독자용 경로와 `service`에 두며, 이 `service`가 `ReadingProgressStore`로 읽은 위치를 저장하고 읽습니다([ADR-070](ADR.md#adr-070-위치-알림의-코드-배치), [ADR-078](ADR.md#adr-078-반응-기록의-코드-배치와-세부)).

반응 기록의 경로, `service`, `playback_events`와 `likes`와 `dislikes`의 모델과 저장소는 `app/playback/`에 둡니다. 반응 기록의 `service`는 선곡 기록에서 반응의 대상을 찾는 `ReactionTargetReader`와 반응과 상태를 쓰는 `ReactionStore`에만 기댑니다. `ReactionTargetReader`는 `recommendations`를 읽는 유일한 저장소인 `app/recommendation/repository.py`가 구현하고, `app/playback/router.py`가 두 폴더의 의존성 함수로 구현체를 넣습니다. 위치 알림은 후보의 `liked`와 `disliked`를 채울 때 `app/playback/repository.py`가 구현하는 `ReactionStateReader`로 상태를 읽으며, `app/recommendation/router.py`가 그 구현체를 넣습니다. 후보를 고르는 `VectorSearch`와 지정 곡 후보의 조립은 두 상태를 읽지 않습니다([ADR-078](ADR.md#adr-078-반응-기록의-코드-배치와-세부)).

Spotify 연결의 경로, `service`, 모델, 저장소는 `app/spotify/`에 둡니다. `service`는 Spotify와 통신하는 `SpotifyProvider`, refresh token을 암호화하는 `TokenCipher`, 연결을 저장하는 `SpotifyConnectionStore`에만 기댑니다. Spotify와 통신하는 코드는 `app/adapters/spotify.py`에만 두고, `cryptography`를 import하는 곳은 `app/adapters/token_cipher.py`뿐입니다. 저장소는 `TokenCipher`가 만든 암호문만 받으므로, 평문의 토큰이 데이터베이스로 가는 길이 없습니다. Spotify의 설정값이 비어 있으면 부를 때마다 실패하는 구현체를 넣습니다([ADR-073](ADR.md#adr-073-spotify-연결의-흐름과-토큰의-저장)).

스트리밍 서비스에 따라 달라지는 것은 가장자리에만 둡니다. 묶음의 검증, 책의 저장과 읽기, 위치 알림의 `service`는 지정 곡을 서비스의 이름과 곡 ID의 쌍(`app/core/ports.py`의 `StreamingTrackRef`)으로만 다루고, 서비스의 이름이 붙은 필드를 알지 못합니다. 서비스마다의 필드 이름(`spotify_track_id`)과 ID의 형식은 [등록표](GLOSSARY.md#시스템과-관련된-용어) `app/core/streaming.py`에 한 번만 적으며, 묶음을 검증하는 곳, 장면을 저장하고 읽는 곳, 응답과 선곡 기록으로 옮기는 곳이 이 표로 쌍과 필드를 서로 바꿉니다. 인증은 서비스마다 따로 둔 모듈(`app/spotify/`)이 맡고, 서비스들의 인증을 공통 인터페이스로 묶지 않습니다. `app/core/`, `app/books/`, `app/admin/`, `app/recommendation/`은 `app/spotify/`와 `app/adapters/spotify.py`를 import하지 않으며, `app/spotify/`도 `app/recommendation/`을 import하지 않습니다. 그래서 스트리밍 서비스를 더할 때에는 등록표에 한 줄을 더하고 그 서비스의 모듈을 새로 만들며, 위치 알림과 Spotify 연결의 코드는 고치지 않습니다([ADR-075](ADR.md#adr-075-스트리밍-서비스를-더할-수-있는-구조)).


폴더 구조는 다음과 같습니다.

```
BE/
├── app/
│   ├── main.py            # 서버 시작점. 라우터와 어댑터를 조립한다.
│   ├── __main__.py        # python -m app 으로 서버를 실행한다.
│   ├── core/              # 설정, DB 연결, 로그인 상태 확인, 에러 형식, 포트 정의
│   ├── health/            # 헬스체크
│   ├── auth/              # Google 로그인, 로그인 상태, 허용 목록
│   ├── books/             # 책, 챕터 본문, 장면 조회, 읽은 위치
│   ├── music/             # 곡, 구간, 음원 주소, 벡터 검색
│   ├── recommendation/    # 위치 알림, 장면 선택, 선곡 기록
│   ├── playback/          # 반응 기록, 좋아요와 싫어요의 상태
│   ├── spotify/           # Spotify 연결, 재생용 토큰 발급
│   ├── admin/             # 묶음 적재, 적재된 책과 음악 조회, 평가 자료 내보내기
│   └── adapters/          # 포트의 구현체 (storage, google, spotify, token_cipher, bundle)
├── migrations/            # 데이터베이스 구조 변경 이력 (Alembic)
├── tests/                 # app/ 과 같은 구조로 둔다.
├── scripts/               # 운영 반영(prod_env.py, cloud-run-deploy.sh), 로그인 점검(login_check.py), 검사와 harness
├── docs/
├── .github/workflows/     # 검사와 자동 배포 (CI/CD)
├── Dockerfile             # 서버의 컨테이너 이미지
├── compose.yaml           # 로컬에서 데이터베이스, 마이그레이션, 서버를 함께 띄운다.
├── alembic.ini            # Alembic 설정
├── .env.example
└── .gitignore
```

각 기능 폴더 안에는 다음 다섯 파일을 둡니다.


| 파일              | 역할                                  |
| --------------- | ----------------------------------- |
| `router.py`     | HTTP 경로를 정의하고, 요청을 `service`에 넘깁니다. |
| `service.py`    | 그 기능의 규칙을 담습니다. 포트에만 의존합니다.         |
| `repository.py` | 데이터베이스를 읽고 씁니다.                     |
| `models.py`     | 데이터베이스 테이블을 정의합니다.                  |
| `schemas.py`    | 요청과 응답의 형식을 정의합니다.                  |


다만 헬스체크(`health/`)처럼 규칙도 저장할 데이터도 없는 기능 폴더에는 `router.py`와 `schemas.py`만 둡니다.

여러 기능 폴더가 함께 쓰는 요청과 응답의 타입은 `app/core/schemas.py`에 하나만 둡니다. 응답의 시각, 경로의 번호, 챕터 본문의 문단과 문장이 여기에 듭니다([ADR-059](ADR.md#adr-059-여러-기능-폴더가-함께-쓰는-요청과-응답의-타입을-두는-곳)).

정해진 오류는 `app/core/errors.py`의 장치로 내고 OpenAPI 문서에 싣습니다. 오류가 나는 곳에 따라 세 갈래로 적습니다([ADR-052](ADR.md#adr-052-openapi-문서에-경로가-내는-오류-응답을-모두-싣는다)).

- **기능 코드가 직접 내는 오류:** 그 오류를 내는 모듈에 `ErrorKind`로 두고, 그것으로 예외를 던집니다. 그리고 그 오류를 내는 경로 함수나 의존성 함수에 `raises`로 적습니다. `service`가 내는 오류는 그 `service`를 부르는 경로 함수에 적습니다. 오류의 `detail`이 담는 항목의 모양(`DetailItems`)은 `schemas.py`가 아니라 그 `ErrorKind` 옆에 둡니다. 같은 `code`는 앱 전체에서 `ErrorKind` 하나로 정의하고, 여러 곳에서 내면 그 하나를 가져다 씁니다.
- **요청 검증의 실패(`400 VALIDATION_ERROR`):** FastAPI가 검증하는 요청은 따로 적지 않아도 문서에 실립니다. 다만 매개변수가 제약 없는 문자열 경로 매개변수뿐이고 요청 본문이 없는 경로는 검증이 실패할 수 없으므로 싣지 않습니다([ADR-057](ADR.md#adr-057-검증이-실패할-수-없는-경로의-문서에는-400을-싣지-않는다)). 경로 함수가 본문을 직접 읽고 `RequestValidationError`를 던지는 경로는, 그 경로의 `responses`에 `validation_error_openapi_response()`를 `400`으로 싣습니다. 이 오류는 `raises`로 적지 않습니다.
- **앱 전체에 걸리는 오류:** 예외 처리기나 미들웨어처럼 경로 밖에서 내는 오류(`500 INTERNAL_ERROR`, `403 ORIGIN_MISMATCH`)는 앱을 조립할 때 `document_app_errors`로 등록합니다. 일부 메서드에만 걸리면 `applies_to`로 그 메서드를 고릅니다.

OpenAPI 문서는 경로마다 그 경로가 거치는 함수에 적힌 오류와, 그 경로에 걸리는 앱 전체의 오류를 모아 싣습니다.

## 9. 기술스택


| 영역                  | 선택                                    | 선택한 이유가 적힌 곳                                                   |
| ------------------- | ------------------------------------- | -------------------------------------------------------------- |
| 언어와 프레임워크           | Python, FastAPI, Pydantic             | [ADR-001](ADR.md#adr-001-언어와-프레임워크)                            |
| 데이터베이스와 벡터 검색       | PostgreSQL, pgvector                  | [ADR-002](ADR.md#adr-002-데이터베이스와-벡터-검색)                        |
| 데이터베이스 접근과 구조 변경 관리 | SQLAlchemy(비동기), Alembic              | [ADR-009](ADR.md#adr-009-데이터베이스-접근-도구와-개발-도구)                  |
| 통합 테스트용 데이터베이스      | testcontainers                        | [ADR-011](ADR.md#adr-011-통합-테스트용-데이터베이스)                       |
| 묶음의 벡터 파일(Parquet) 읽기 | pyarrow                               | [ADR-046](ADR.md#adr-046-parquet를-읽는-도구)                       |
| 음원 저장소(R2)와의 통신 | boto3                                 | [ADR-062](ADR.md#adr-062-음원-저장소의-키와-올리는-방법-서명하는-도구) |
| 로그인                 | Google OAuth 2.0(httpx로 직접 통신), 서버에 저장하는 로그인 상태와 쿠키 | [ADR-006](ADR.md#adr-006-로그인과-접근-제한), [ADR-028](ADR.md#adr-028-google과-통신하는-방법) |
| Spotify 연결            | Spotify의 인가 코드 흐름(httpx로 직접 통신), `cryptography`의 Fernet으로 암호화한 refresh token | [ADR-073](ADR.md#adr-073-spotify-연결의-흐름과-토큰의-저장) |
| 패키지 관리와 코드 품질       | uv, ruff, pyright, pytest, actionlint | [ADR-009](ADR.md#adr-009-데이터베이스-접근-도구와-개발-도구)                  |
| 배포                  | Docker 컨테이너                           | [ADR-010](ADR.md#adr-010-배포-방식), [INFRA.md](INFRA.md)          |
| 자동 배포와 이미지 보관       | GitHub Actions, Docker Hub            | [ADR-010](ADR.md#adr-010-배포-방식), [INFRA.md](INFRA.md#37-자동-배포) |
| 배포 인프라              | GCP(프론트엔드와 백엔드), Cloudflare R2(음원), Cloudflare(도메인) | [ADR-023](ADR.md#adr-023-배포-인프라), [INFRA.md](INFRA.md) |
| 백엔드 운영 환경           | Cloud Run(asia-southeast1), Neon(싱가포르, 직접 연결), Secret Manager(운영 설정값), Workload Identity Federation(CI의 인증), Artifact Registry의 원격 저장소(Cloud Run이 Docker Hub의 이미지를 받는 곳) | [ADR-034](ADR.md#adr-034-배포-구성과-운영-설정값의-관리), [ADR-040](ADR.md#adr-040-cloud-run이-이미지를-받는-곳), [INFRA.md](INFRA.md) |


각 도구의 버전은 프로젝트를 세팅하는 시점에 최신 안정 버전을 확인해서 고정합니다.

## 10. 구현하면서 정할 것

다음 항목은 이 문서에서 정하지 않고 구현하는 사람에게 맡깁니다.

- 6절의 그림에서 아직 초안인 테이블의 세부 타입과 인덱스. 그 테이블을 만드는 Epic의 계약을 정할 때 6절의 그림에 확정합니다.
- 후보의 수 k의 기본값 (설정값으로 조정할 수 있게 둡니다)