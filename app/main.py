"""서버의 시작점. 앱을 만들고 라우터와 어댑터를 조립한다.

이 모듈을 import하거나 create_app()을 부르는 것만으로는 설정을 읽지 않는다.
단위 테스트는 DATABASE_URL 없이 돌기 때문이다. 설정은 서버를 실행하는 진입점(app/__main__.py)이,
또는 설정이 필요한 코드가 처음 쓸 때 읽는다.
"""

from fastapi import FastAPI

from app.adapters.bundle import ZipBundleReader
from app.adapters.google import GoogleIdentityProvider
from app.adapters.spotify import spotify_provider_from_settings, token_cipher_from_settings
from app.adapters.storage import object_storage_from_settings
from app.admin.books_router import router as admin_books_router
from app.admin.router import router as admin_router
from app.admin.router import set_bundle_reader_factory
from app.admin.tracks_router import router as admin_tracks_router
from app.auth.repository import AuthRepository
from app.auth.router import router as auth_router
from app.auth.router import set_identity_provider_factory
from app.books.router import router as books_router
from app.core.database import database_lifespan
from app.core.errors import document_app_errors, register_error_handlers
from app.core.gate import set_login_lookup_factory
from app.core.json_body import document_json_bodies
from app.core.origin import ORIGIN_MISMATCH, OriginCheckMiddleware, checks_origin
from app.core.spotify import set_spotify_provider_factory, set_token_cipher_factory
from app.core.storage import set_object_storage_factory
from app.health.router import router as health_router
from app.playback.router import router as playback_router
from app.recommendation.router import router as recommendation_router
from app.spotify.router import router as spotify_router


def create_app() -> FastAPI:
    # 모든 경로에 /api 접두사를 붙인다(docs/API.md 1절).
    # 문서도 그 아래에 두고, 기본 경로(/openapi.json, /docs, /redoc)는 열지 않는다.
    # 문서 화면의 OAuth2 로그인이 돌아오는 경로(/docs/oauth2-redirect)도 쓰지 않으므로 닫는다.
    app = FastAPI(
        title="Diegesis BE",
        openapi_url="/api/openapi.json",
        docs_url="/api/docs",
        redoc_url=None,
        swagger_ui_oauth2_redirect_url=None,
        # 앱이 내려갈 때 그 앱의 데이터베이스 엔진을 닫는다. 시작할 때에는 설정을 읽지 않는다.
        lifespan=database_lifespan,
    )
    # 모든 에러 응답을 {code, message, detail} 형식으로 바꾼다(docs/API.md 2.3절).
    register_error_handlers(app)
    # JSON 본문은 경로 함수의 매개변수가 아니라 json_body 의존성으로 관문 뒤에 읽으므로(ADR-076),
    # FastAPI가 그 형식의 스키마를 OpenAPI 문서에 싣지 않는다. 그 스키마를 components에 싣게 한다.
    # 프론트엔드가 이 문서에서 타입을 만들기 때문이다(docs/API.md 1절).
    document_json_bodies(app)
    # 상태를 바꾸는 모든 요청의 출처를 확인한다(docs/API.md 2.4절, ADR-027). 경로마다 걸지 않고
    # 앱 전체에 한 번 건다. 등록되지 않은 경로, 공개 경로, 이후에 더할 경로까지 빠짐없이 걸리게 하기
    # 위해서다. 설정은 요청을 받았을 때 읽는다.
    app.add_middleware(OriginCheckMiddleware)
    # 그 미들웨어가 거절하는 403을 출처를 확인하는 메서드의 모든 경로의 OpenAPI 문서에 싣는다
    # (ADR-052).
    document_app_errors(app, ORIGIN_MISMATCH, applies_to=checks_origin)
    app.include_router(health_router)
    app.include_router(auth_router)
    # 로그인 경로의 신원 제공자는 Google 어댑터다. 어댑터를 아는 곳은 이 파일뿐이다
    # (docs/ARCHITECTURE.md 8절). 어댑터 자체가 아니라 설정으로 어댑터를 만드는 함수를 넣어 두므로,
    # 여기서는 설정을 읽지 않는다. 어댑터는 로그인 경로가 요청을 받았을 때 만든다.
    set_identity_provider_factory(app, GoogleIdentityProvider.from_settings)
    # 관문(app/core/gate.py)이 로그인 상태를 찾는 곳은 auth의 repository다. core는 기능 폴더를
    # import하지 않으므로 이 파일이 잇는다(ADR-029). 요청마다 그 요청의 세션으로 만든다.
    set_login_lookup_factory(app, AuthRepository)
    # 독자용 책 조회 경로(로그인한 사용자). 책을 읽는 repository는 이 파일이 아니라 경로가
    # app/books/의 의존성 함수로 받는다(ADR-033, ADR-056).
    app.include_router(books_router)
    # 위치 알림 경로(로그인한 사용자). 세 포트의 구현체는 이 파일이 아니라 경로가 세 폴더의
    # 의존성 함수로 받고(ADR-033, ADR-070), 음원 저장소는 아래에서 앱에 넣는 함수로 공통 층의
    # 의존성이 만든다(ADR-066). 그 함수는 요청을 받았을 때 쓰이므로 등록 순서와 관계없다.
    app.include_router(recommendation_router)
    # 반응 기록 경로(로그인한 사용자). 대상 찾기와 반응과 상태, 두 포트의 구현체는 이 파일이 아니라
    # 경로가 두 폴더(app/recommendation/, app/playback/)의 의존성 함수로 받는다(ADR-033, ADR-078).
    app.include_router(playback_router)
    # 묶음 적재 경로(관리자만). 묶음을 읽는 것은 zip 어댑터이며, 신원 제공자와 같이 설정으로
    # 어댑터를 만드는 함수를 넣어 두고 요청을 받았을 때 만든다. 책을 저장하는 repository는 이 파일이
    # 아니라 적재 경로가 app/books/의 의존성 함수로 받는다(ADR-033, ADR-048).
    app.include_router(admin_router)
    set_bundle_reader_factory(app, ZipBundleReader.from_settings)
    # 관리자용 적재된 책 조회 경로(관리자만). 묶음 적재와 따로 등록한다. 책을 읽는 repository는 이
    # 파일이 아니라 경로가 app/books/의 의존성 함수로 받으므로 더 잇는 어댑터가 없다(ADR-033,
    # ADR-056).
    app.include_router(admin_books_router)
    # 음원 저장소는 Cloudflare R2 어댑터다. 신원 제공자와 같이 설정으로 어댑터를 만드는 함수를 넣어
    # 두고, 음원을 쓰는 경로가 처음 요청을 받았을 때 만든다. R2의 설정값이 비어 있어도 만드는 일은
    # 실패하지 않고, 음원을 쓰는 기능만 실패한다(ADR-064, ADR-066).
    set_object_storage_factory(app, object_storage_from_settings)
    # Spotify 연결의 두 어댑터 포트. Spotify와 통신하는 것은 Spotify 어댑터이고, refresh token을
    # 암호화하는 것은 Fernet 어댑터다. 음원 저장소와 같이 설정으로 구현체를 만드는 함수를 넣어 두고,
    # Spotify 연결의 경로가 처음 요청을 받았을 때 만든다. 두 함수는 세 값(SPOTIFY_로 시작하는 값)을
    # 함께 보고, 하나라도 비어 있거나 암호화 키가 Fernet의 키가 아니면 부를 때마다 실패하는 구현체를
    # 만든다. 그래서 그 값이 없어도 서버는 뜨고 Spotify 연결의 경로만 실패한다(ADR-073).
    set_spotify_provider_factory(app, spotify_provider_from_settings)
    set_token_cipher_factory(app, token_cipher_from_settings)
    # Spotify 연결의 경로(로그인한 사용자). 두 포트의 구현체는 위에서 넣은 함수로 공통 층의 의존성이
    # 만들고, 연결을 저장하는 repository는 이 파일이 아니라 경로가 app/spotify/의 의존성 함수로
    # 받는다(ADR-033, ADR-075).
    app.include_router(spotify_router)
    # 관리자용 적재된 음악 조회 경로(관리자만). 묶음 적재, 책 조회와 따로 등록한다. 곡을 읽는
    # repository는 이 파일이 아니라 경로가 app/music/의 의존성 함수로 받고, 음원 저장소는 위에서
    # 넣은 함수로 공통 층의 의존성이 만든다(ADR-033, ADR-066).
    app.include_router(admin_tracks_router)
    return app


app = create_app()
