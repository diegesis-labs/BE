"""설정 클래스. 설정값의 이름, 뜻, 기본값은 docs/CONFIGURATION.md에 있다.

나머지 코드는 환경변수를 직접 읽지 않고 get_settings()를 통해서만 설정값을 가져온다.
"""

from functools import cache
from typing import Literal

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from app.core.default_embedding_model import check_default_embedding_model
from app.core.frontend_url import check_frontend_url, uses_https


class Settings(BaseSettings):
    # 읽는 파일은 작업 경로의 `.env.local` 하나다. `python -m app`과 alembic은 프로젝트 최상위에서
    # 실행하므로 프로젝트 최상위의 `.env.local`이 읽힌다. 같은 이름이 있으면 환경변수가 우선한다.
    # 운영의 값이 든 `.env.prod`는 읽지 않으며, 묶음으로도 넣지 않는다. 그 파일이 있는 개발자의
    # 컴퓨터에서 로컬로 띄운 서버나 테스트가 운영의 데이터베이스에 붙으면 안 되기 때문이다(ADR-034).
    # `.env.example`에는 다른 Epic이 쓸 값도 들어 있으므로,
    # 클래스에 없는 값은 거부하지 않고 무시한다.
    model_config = SettingsConfigDict(
        env_file=".env.local", env_file_encoding="utf-8", extra="ignore"
    )

    port: int = 8080
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    # 기본값이 없는 값(database_url, frontend_url, google_client_id, google_client_secret)은
    # 값이 없으면 설정을 읽는 순간 실패해야 한다.
    # DATABASE_URL은 빈 값도 거부한다. 빈 값으로 뜬 서버는 헬스체크만 통과하고 데이터베이스를 쓰는
    # 요청은 모두 500이 되므로, 시작하는 순간 알아야 한다(docs/CONFIGURATION.md 1절, 3.2절).
    database_url: str = Field(min_length=1)

    frontend_url: str
    # Google의 두 값은 빈 문자열을 받아들인다. CI의 compose 스모크는 이 값 없이 서버를 띄우며,
    # 빈 값으로 뜬 서버는 Google 로그인만 실패한다(E1 S1.7).
    google_client_id: str
    # 설정 객체가 로그나 예외 메시지에 찍혀도 비밀값이 드러나지 않게 SecretStr로 둔다.
    google_client_secret: SecretStr
    login_session_ttl_hours: int = Field(default=336, gt=0)
    login_cookie_name: str = "diegesis_session"

    # 묶음 적재(docs/CONFIGURATION.md 3.6절). 크기의 단위는 MB(1024×1024바이트)이며, 바이트로 바꾸는
    # 계산은 값을 쓰는 곳이 한다. 0 이하이면 어떤 묶음도 받지 못하므로 서버가 뜨지 않아야 한다.
    bundle_max_size_mb: int = Field(default=30, ge=1)
    bundle_max_uncompressed_size_mb: int = Field(default=100, ge=1)
    # 받는 묶음의 규격 버전 번호(ADR-049). 책 묶음과 음악 묶음의 번호는 따로 센다.
    book_bundle_schema_version_no: int = Field(default=1, ge=1)
    music_bundle_schema_version_no: int = Field(default=1, ge=1)

    # 음원 저장소(docs/CONFIGURATION.md 3.5절). R2의 네 값은 없거나 비어 있어도 서버가 뜬다. 그때는
    # 음원을 쓰는 기능만 실패하며, 운영에서 값이 빠지는 것은 scripts/prod_env.py가 막는다(ADR-064).
    r2_account_id: str = ""
    r2_bucket: str = ""
    r2_access_key_id: str = ""
    # google_client_secret과 같은 이유로 SecretStr로 둔다.
    r2_secret_access_key: SecretStr = SecretStr("")
    # 서명된 주소의 유효 시간(초). 서명된 주소는 7일(604800초)보다 오래 유효할 수 없다.
    audio_url_ttl_seconds: int = Field(default=3600, ge=1, le=604800)

    # 선곡(docs/CONFIGURATION.md 3.4절). 위치 알림 응답에 담는, 벡터 검색으로 찾은 후보 구간의 최대
    # 수다. 지정 곡 후보는 이 수에 세지 않는다. 0 이하이면 벡터 검색의 후보가 언제나 없으므로 서버가
    # 뜨지 않아야 한다. 상한은 3640이다. 후보의 선곡 기록을 SQL 한 문장으로 저장하는데, asyncpg가
    # 한 문장에 받는 인자는 32,767개까지이고 한 행이 인자 9개를 쓴다.
    recommendation_top_k: int = Field(default=10, ge=1, le=3640)
    # 사용자의 선곡 설정이 생기기 전에 모든 사용자의 위치 알림이 후보를 고르는 임베딩 모델의
    # 이름이다(ADR-072). 그 이름이 embedding_models에 등록되어 있는지는 여기서 확인하지 않는다.
    # 모델은 테이블에 행을 더해 늘리며(docs/ARCHITECTURE.md 7절), 등록되지 않은 이름은 위치 알림이
    # 실패로 알린다.
    default_embedding_model: str = "muq-mulan"

    # Spotify 연결(docs/CONFIGURATION.md 3.7절). R2의 값과 같은 방식으로, 세 값은 없거나 비어 있어도
    # 서버가 뜬다. 그때는 Spotify 연결의 경로만 실패하며, 운영에서 값이 빠지는 것은
    # scripts/prod_env.py가 막는다(ADR-073). 암호화 키가 Fernet의 키인지는 여기서 보지 않는다.
    # 형식이 틀린 키로도 서버는 떠야 하고, 그 키를 가려 부를 때마다 실패하는 구현체를 넣는 것은
    # Spotify 어댑터를 설정에서 만드는 곳이 한다.
    spotify_client_id: str = ""
    # google_client_secret과 같은 이유로 SecretStr로 둔다.
    spotify_client_secret: SecretStr = SecretStr("")
    spotify_token_encryption_key: SecretStr = SecretStr("")

    @field_validator("frontend_url")
    @classmethod
    def check_frontend_url(cls, value: str) -> str:
        """FRONTEND_URL의 모양을 확인한다. 판정은 app/core/frontend_url.py가 한다."""
        return check_frontend_url(value)

    @field_validator("default_embedding_model")
    @classmethod
    def check_default_embedding_model(cls, value: str) -> str:
        """DEFAULT_EMBEDDING_MODEL이 빈 값이거나 공백만 있는 값이면 거부한다.

        판정은 app/core/default_embedding_model.py가 한다.
        """
        return check_default_embedding_model(value)

    @property
    def cookie_secure(self) -> bool:
        """로그인과 관련된 쿠키에 Secure를 붙이는지.

        FRONTEND_URL의 스킴 하나로만 정한다(ADR-027). 다른 값으로 정하지 않는다.
        """
        return uses_https(self.frontend_url)


@cache
def get_settings() -> Settings:
    """설정을 처음 부를 때 읽고, 그 뒤로는 같은 인스턴스를 돌려준다."""
    # `Settings()`라고 쓰면 pyright는 기본값이 없는 값의 인자가 빠졌다고 본다. 그 값들은
    # 인자가 아니라 환경변수와 `.env.local`에서 오므로, 빈 입력을 검증하게 해서 같은 읽기
    # 과정을 거치게 한다. model_validate도 BaseSettings의 __init__을 거쳐 환경변수와
    # `.env.local`을 읽는다.
    return Settings.model_validate({})
