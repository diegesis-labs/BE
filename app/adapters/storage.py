"""ObjectStorage 포트의 Cloudflare R2 구현(ADR-062, ADR-064, ADR-065).

R2는 S3와 호환되는 API를 내주므로 boto3의 S3 클라이언트로 통신한다.

- 서명된 주소는 계산만으로 만들며 네트워크에 요청하지 않는다. 서명하는 연산은 객체를 받는
  get_object 하나뿐이다.
- 주소의 형태는 `https://<계정 ID>.r2.cloudflarestorage.com/<버킷 이름>/<키>?<서명 쿼리>`다. 버킷
  이름을 호스트가 아니라 경로에 넣는 형태(path-style)를 클라이언트 설정에 명시하고, boto3의 기본값에
  맡기지 않는다. 프론트엔드의 콘텐츠 보안 정책이 이 호스트를 허용해 두었기 때문이다(ADR-062).
- 음원이 있는지는 버킷의 `audio/` 아래에 있는 키의 목록을 끝까지 받아 견준다(ADR-065). 저장소에
  보내는 요청은 이 목록 요청뿐이다. 버킷에 쓰거나 버킷에서 지우는 호출은 두지 않는다. 백엔드의
  토큰은 읽기 전용이고, 로컬과 운영이 같은 버킷을 쓰기 때문이다(ADR-064).
- boto3와 botocore가 내는 실패(연결 오류, 시간 초과, 권한 없음, 버킷 없음, 해석할 수 없는 응답)는
  원래 예외를 원인으로 이은 ObjectStorageError로 바꾼다. 빈 목록이나 "모두 없음"으로 바꾸지 않는다
  (ADR-061).
- 액세스 키 ID, 비밀값, 서명된 주소의 쿼리를 로그와 예외 메시지에 넣지 않는다.
- app/ 안에서 boto3와 botocore를 import하는 파일은 이것뿐이다(ADR-062, ADR-066).
- boto3는 타입 정보를 싣고 있지 않으므로 타입 검사는 개발 의존성의 타입 스텁(boto3-stubs[s3])으로
  한다. 스텁의 S3Client는 타입 검사에서만 import한다. 운영 이미지에는 개발 의존성이 없고, 이 모듈의
  타입 표기는 실행할 때 평가되지 않는다.
"""

import logging
import re
from collections.abc import Callable, Mapping, Sequence
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING

import boto3.session
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError
from botocore.parsers import ResponseParserError

from app.core.config import Settings
from app.core.ports import ObjectStorage, ObjectStorageError, SignedUrl

if TYPE_CHECKING:
    from mypy_boto3_s3 import S3Client

logger = logging.getLogger(__name__)

# boto3는 DEBUG에서 서명을 계산하는 과정(액세스 키 ID가 든 Credential, 서명)과 보내는 요청의 헤더를
# 로그에 남긴다. 누가 루트 로거를 DEBUG로 낮추더라도 그것이 나가지 않도록 두 라이브러리의 로거는
# WARNING부터만 남긴다.
for _library in ("boto3", "botocore"):
    logging.getLogger(_library).setLevel(logging.WARNING)

# 음원은 버킷의 이 접두 아래에 폴더 없이 둔다(ADR-062).
AUDIO_PREFIX = "audio/"
# R2는 리전을 auto로 받는다. 서명의 범위(Credential)에 이 값이 들어간다.
REGION = "auto"
# 목록 요청 한 번에 받는 키의 수. S3 API가 한 번에 돌려주는 최대치다.
LIST_PAGE_SIZE = 1000
# 저장소가 답하지 않을 때 적재 요청이 끝없이 기다리지 않도록 연결과 응답에 시간 제한을 둔다.
# 재시도는 처음 요청을 포함해 세 번까지다. 목록 한 쪽이 실패하기까지 가장 오래 걸리는 시간은 대략
# 3 × (5 + 10)초에 재시도 사이의 대기를 더한 값이다.
CONNECT_TIMEOUT_SECONDS = 5
READ_TIMEOUT_SECONDS = 10
TOTAL_MAX_ATTEMPTS = 3
# Cloudflare 계정 ID의 꼴. 16진수 32자다(docs/CONFIGURATION.md 3.5절).
ACCOUNT_ID_PATTERN = re.compile(r"[0-9a-fA-F]{32}")


def endpoint_url(account_id: str) -> str:
    """R2의 접속 주소. 계정마다 하나로 정해진다(INFRA.md 3.3절)."""
    return f"https://{account_id}.r2.cloudflarestorage.com"


def client_config() -> Config:
    """클라이언트의 설정. 주소의 형태, 서명의 방식, 시간 제한, 재시도를 모두 명시한다."""
    return Config(
        signature_version="s3v4",
        s3={"addressing_style": "path"},
        connect_timeout=CONNECT_TIMEOUT_SECONDS,
        read_timeout=READ_TIMEOUT_SECONDS,
        retries={"mode": "standard", "total_max_attempts": TOTAL_MAX_ATTEMPTS},
    )


def _utc_now() -> datetime:
    return datetime.now(UTC)


def _create_client(*, account_id: str, access_key_id: str, secret_access_key: str) -> S3Client:
    """R2와 통신하는 boto3의 S3 클라이언트를 만든다. 만드는 일은 네트워크에 요청하지 않는다.

    세션은 클라이언트마다 새로 만든다. boto3의 기본 세션은 모듈의 전역 상태이고 여러 스레드에서
    함께 만들면 안전하지 않기 때문이다. 만든 클라이언트는 여러 스레드에서 함께 써도 된다.

    계정 ID가 16진수 32자가 아니면 boto3에 넘기지 않고 포트의 예외를 던진다. boto3는 경로나 전체
    주소가 든 값을 받아들여 다른 호스트로 서명하고, 포트 번호가 든 값은 서명할 때에야 그 값을
    메시지에 담아 실패하기 때문이다. 그 뒤에 boto3가 던지는 ValueError도 포트의 예외로 바꾼다.
    메시지에는 예외의 종류와 값의 이름만 넣고 값은 넣지 않는다.
    """
    if ACCOUNT_ID_PATTERN.fullmatch(account_id) is None:
        raise ObjectStorageError(
            "음원 저장소의 클라이언트를 만들지 못했다: R2_ACCOUNT_ID가 16진수 32자가 아니다"
        )
    try:
        return boto3.session.Session().client(
            "s3",
            endpoint_url=endpoint_url(account_id),
            region_name=REGION,
            aws_access_key_id=access_key_id,
            aws_secret_access_key=secret_access_key,
            config=client_config(),
        )
    except BotoCoreError as exc:
        # botocore의 예외 가운데 ValueError이기도 한 것(InvalidRegionError 등)도 여기서 받는다.
        raise ObjectStorageError(
            f"음원 저장소의 클라이언트를 만들지 못했다 ({type(exc).__name__})"
        ) from exc
    except ValueError as exc:
        raise ObjectStorageError(
            "음원 저장소의 클라이언트를 만들지 못했다: R2_ACCOUNT_ID를 접속 주소의 호스트로 쓸 수 "
            f"없다 ({type(exc).__name__})"
        ) from exc


def _list_failure(exc: Exception) -> ObjectStorageError:
    """목록 요청의 실패를 포트의 예외로 바꾼다. 메시지에는 예외의 종류와 오류 코드만 넣는다."""
    if isinstance(exc, ClientError):
        error = exc.response.get("Error", {})
        status = exc.response.get("ResponseMetadata", {}).get("HTTPStatusCode")
        detail = f"{error.get('Code')}, HTTP {status}"
    else:
        detail = type(exc).__name__
    return ObjectStorageError(f"음원 저장소에서 키 목록을 받지 못했다 ({detail})")


def _unparsable(reason: str) -> ObjectStorageError:
    return ObjectStorageError(f"음원 저장소의 키 목록 응답을 해석할 수 없다: {reason}")


def _parse_page(response: object) -> tuple[list[str], str | None]:
    """목록 응답 한 쪽에서 키들과 다음 쪽의 이어받기 값(마지막 쪽이면 None)을 꺼낸다.

    빈 쪽에는 Contents가 없다. 그 밖에 모양이 어긋난 응답은 빈 목록이나 마지막 쪽으로 보지 않고
    해석할 수 없는 응답으로 다룬다.
    """
    if not isinstance(response, Mapping):
        raise _unparsable("응답이 객체가 아니다")
    contents = response.get("Contents", [])
    if not isinstance(contents, list):
        raise _unparsable("Contents가 목록이 아니다")
    keys: list[str] = []
    for item in contents:
        key = item.get("Key") if isinstance(item, Mapping) else None
        if not isinstance(key, str):
            raise _unparsable("Contents의 항목에 문자열 Key가 없다")
        keys.append(key)
    truncated = response.get("IsTruncated")
    if not isinstance(truncated, bool):
        raise _unparsable("IsTruncated가 참거짓 값이 아니다")
    if not truncated:
        return keys, None
    token = response.get("NextContinuationToken")
    if not isinstance(token, str) or not token:
        raise _unparsable("다음 쪽이 있다면서 이어받기 값이 없다")
    return keys, token


class R2ObjectStorage:
    """Cloudflare R2의 음원 버킷. ObjectStorage(app/core/ports.py)를 구조적으로 만족한다.

    상태는 만들 때 정해지고 바뀌지 않으므로, 여러 스레드에서 함께 불러도 된다.
    """

    def __init__(
        self,
        *,
        account_id: str,
        bucket: str,
        access_key_id: str,
        secret_access_key: str,
        ttl_seconds: int,
        client: S3Client | None = None,
        now: Callable[[], datetime] = _utc_now,
    ) -> None:
        """client는 테스트가 가짜를 넣는 자리다. 없으면 계정과 키로 boto3의 클라이언트를 만든다.

        now는 만료 시각을 계산할 때 쓰는 현재 시각이며, 시간대가 UTC인 값을 돌려줘야 한다.
        """
        self._bucket = bucket
        self._ttl_seconds = ttl_seconds
        self._now = now
        self._client = (
            client
            if client is not None
            else _create_client(
                account_id=account_id,
                access_key_id=access_key_id,
                secret_access_key=secret_access_key,
            )
        )

    def sign_get_url(self, key: str) -> SignedUrl:
        """그 키의 객체를 GET으로 받는 서명된 주소. 유효 시간은 ttl_seconds다.

        만료 시각은 서명하기 전에 읽은 현재 시각에 ttl_seconds를 더한 값이다. 서명 쿼리의 시각은
        boto3가 서명할 때 초 단위로 읽으므로, 응답에 초 단위로 담기는 만료 시각이 주소가 실제로
        만료되는 시각보다 늦지 않다.
        """
        expires_at = self._now() + timedelta(seconds=self._ttl_seconds)
        try:
            url = self._client.generate_presigned_url(
                ClientMethod="get_object",
                Params={"Bucket": self._bucket, "Key": key},
                ExpiresIn=self._ttl_seconds,
            )
        except (BotoCoreError, ClientError) as exc:
            raise ObjectStorageError(
                f"음원의 서명된 주소를 만들지 못했다 ({type(exc).__name__})"
            ) from exc
        if not isinstance(url, str):
            raise ObjectStorageError("음원의 서명된 주소가 문자열이 아니다")
        return SignedUrl(url=url, expires_at=expires_at)

    def find_missing_keys(self, keys: Sequence[str]) -> list[str]:
        """받은 키 가운데 버킷에 없는 키를 받은 순서대로 돌려준다(ADR-065).

        받은 키가 없으면 요청하지 않는다. `audio/`로 시작하지 않는 키는 목록에 있을 수 없으므로 없는
        키다.
        """
        if not keys:
            return []
        present = self._list_audio_keys()
        return [key for key in keys if not key.startswith(AUDIO_PREFIX) or key not in present]

    def _list_page(self, token: str | None) -> object:
        """목록의 한 쪽을 받는다. token이 있으면 앞 쪽이 돌려준 이어받기 값으로 다음 쪽을 받는다."""
        if token is None:
            return self._client.list_objects_v2(
                Bucket=self._bucket, Prefix=AUDIO_PREFIX, MaxKeys=LIST_PAGE_SIZE
            )
        return self._client.list_objects_v2(
            Bucket=self._bucket,
            Prefix=AUDIO_PREFIX,
            MaxKeys=LIST_PAGE_SIZE,
            ContinuationToken=token,
        )

    def _list_audio_keys(self) -> set[str]:
        """버킷의 `audio/` 아래에 있는 키를 마지막 쪽까지 받는다.

        첫 쪽만 보면 음원이 1,000개를 넘을 때 있는 음원을 없다고 답하게 된다. 같은 이어받기 값이
        다시 오면 끝없이 요청하지 않도록 멈춘다.
        """
        present: set[str] = set()
        seen_tokens: set[str] = set()
        token: str | None = None
        while True:
            try:
                response = self._list_page(token)
            except (BotoCoreError, ClientError, ResponseParserError) as exc:
                raise _list_failure(exc) from exc
            keys, token = _parse_page(response)
            # 저장소가 접두 밖의 키를 섞어 돌려주더라도 그것을 있는 음원으로 세지 않는다.
            present.update(key for key in keys if key.startswith(AUDIO_PREFIX))
            if token is None:
                return present
            if token in seen_tokens:
                raise _unparsable("같은 이어받기 값을 다시 받았다")
            seen_tokens.add(token)


class UnconfiguredObjectStorage:
    """R2의 설정값이 비어 있어 쓸 수 없는 음원 저장소. ObjectStorage를 구조적으로 만족한다.

    두 기능 모두 부를 때마다 비어 있는 설정값의 이름을 로그에 남기고 ObjectStorageError를 던진다.
    값은 남기지 않는다. 서버는 이 상태로도 뜨며, 음원을 쓰지 않는 경로는 그대로 동작한다(ADR-064).
    """

    def __init__(self, missing: Sequence[str]) -> None:
        """missing은 비어 있는 설정값의 이름(R2_ACCOUNT_ID 같은 환경변수 이름)이다."""
        self._missing = tuple(missing)

    def sign_get_url(self, key: str) -> SignedUrl:
        raise self._unconfigured()

    def find_missing_keys(self, keys: Sequence[str]) -> list[str]:
        raise self._unconfigured()

    def _unconfigured(self) -> ObjectStorageError:
        names = ", ".join(self._missing)
        logger.error("음원 저장소의 설정값이 비어 있어 음원을 쓸 수 없다: %s", names)
        return ObjectStorageError(f"음원 저장소의 설정값이 비어 있다: {names}")


class UnusableObjectStorage:
    """R2의 설정값으로 클라이언트를 만들지 못해 쓸 수 없는 음원 저장소. ObjectStorage를 구조적으로
    만족한다.

    네 값이 모두 있지만 형식이 맞지 않을 때(예: 호스트로 쓸 수 없는 계정 ID)다. 두 기능 모두 부를
    때마다 만들지 못한 이유(예외의 종류와, 계정 ID 때문이면 R2_ACCOUNT_ID라는 이름)를 로그에 남기고
    ObjectStorageError를 던진다. 설정값은 남기지 않는다. 값이 비어 있을 때
    (UnconfiguredObjectStorage)와 같이, 서버는 이 상태로도 뜨며 음원을 쓰지 않는 경로는 그대로
    동작한다(ADR-064).
    """

    def __init__(self, reason: str) -> None:
        """reason은 클라이언트를 만들지 못한 ObjectStorageError의 메시지다. 설정값은 들어 있지
        않다."""
        self._reason = reason

    def sign_get_url(self, key: str) -> SignedUrl:
        raise self._unusable()

    def find_missing_keys(self, keys: Sequence[str]) -> list[str]:
        raise self._unusable()

    def _unusable(self) -> ObjectStorageError:
        logger.error("R2의 설정값으로 음원 저장소를 쓸 수 없다: %s", self._reason)
        return ObjectStorageError(f"R2의 설정값으로 음원 저장소를 쓸 수 없다: {self._reason}")


def object_storage_from_settings(settings: Settings) -> ObjectStorage:
    """설정으로 음원 저장소를 만든다. create_app()이 set_object_storage_factory로 넣는다.

    R2의 네 값이 모두 있으면 R2ObjectStorage를, 하나라도 비어 있으면 UnconfiguredObjectStorage를,
    네 값으로 클라이언트를 만들지 못하면 UnusableObjectStorage를 돌려준다. 설정이 어떻든 만드는
    일은 실패하지 않는다. 음원을 쓰지 않는 경로(책 묶음의 적재, 곡 목록)도 이 의존성을 먼저 풀기
    때문이다(ADR-064).
    """
    values = {
        "R2_ACCOUNT_ID": settings.r2_account_id,
        "R2_BUCKET": settings.r2_bucket,
        "R2_ACCESS_KEY_ID": settings.r2_access_key_id,
        "R2_SECRET_ACCESS_KEY": settings.r2_secret_access_key.get_secret_value(),
    }
    missing = [name for name, value in values.items() if not value]
    if missing:
        return UnconfiguredObjectStorage(missing)
    try:
        return R2ObjectStorage(
            account_id=settings.r2_account_id,
            bucket=settings.r2_bucket,
            access_key_id=settings.r2_access_key_id,
            secret_access_key=settings.r2_secret_access_key.get_secret_value(),
            ttl_seconds=settings.audio_url_ttl_seconds,
        )
    except ObjectStorageError as exc:
        return UnusableObjectStorage(str(exc))
