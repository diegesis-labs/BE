"""음원 저장소 어댑터의 테스트 (TC-5.2.2 ~ TC-5.2.8).

R2나 다른 네트워크에 요청하지 않는다(ADR-064).

- 서명된 주소를 계산하는 케이스(TC-5.2.2, TC-5.2.3, TC-5.2.7, TC-5.2.8의 일부)는 실제 boto3로
  계산하되, 소켓을 열거나 이름을 찾는 함수를 부르면 실패하는 가짜로 바꾸고, 그 함수가 불렸는지도
  본다.
- 목록 요청과 실패의 케이스(TC-5.2.3의 호출, TC-5.2.4 ~ TC-5.2.6)는 boto3의 클라이언트를 아래의
  FakeS3Client로 바꾼다. 가짜는 받은 호출과 인자를 기록하고, 정해 둔 응답이나 예외를 돌려준다.
- 개발자의 AWS 설정(~/.aws의 파일, AWS_로 시작하는 환경변수)이 결과를 바꾸지 않도록 테스트마다
  지운다.
"""

import logging
import os
import re
import socket
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, cast
from urllib.parse import parse_qs, unquote, urlsplit

import boto3.session
import pytest
from botocore.config import Config
from botocore.exceptions import (
    BotoCoreError,
    ClientError,
    ConnectTimeoutError,
    DataNotFoundError,
    EndpointConnectionError,
    InvalidRegionError,
    ParamValidationError,
    ReadTimeoutError,
    UnknownEndpointError,
)
from botocore.parsers import ResponseParserError
from mypy_boto3_s3 import S3Client

from app.adapters.storage import (
    AUDIO_PREFIX,
    R2ObjectStorage,
    UnconfiguredObjectStorage,
    UnusableObjectStorage,
    object_storage_from_settings,
)
from app.core.config import get_settings
from app.core.ports import ObjectStorageError

ACCOUNT_ID = "0123456789abcdef0123456789abcdef"
HOST = f"{ACCOUNT_ID}.r2.cloudflarestorage.com"
ENDPOINT_URL = f"https://{HOST}"
BUCKET = "diegesis-music"
# 로그와 주소에 남았는지 찾을 때 다른 문자열과 헷갈리지 않도록 고유한 가짜 값을 쓴다.
ACCESS_KEY_ID = "test-r2-access-key-id-7c1d"
SECRET_ACCESS_KEY = "test-r2-secret-access-key-e83b"
FIXED_NOW = datetime(2026, 12, 12, 5, 12, 33, tzinfo=UTC)

R2_VALUES = {
    "R2_ACCOUNT_ID": ACCOUNT_ID,
    "R2_BUCKET": BUCKET,
    "R2_ACCESS_KEY_ID": ACCESS_KEY_ID,
    "R2_SECRET_ACCESS_KEY": SECRET_ACCESS_KEY,
}


@pytest.fixture(autouse=True)
def isolated_aws_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """AWS_로 시작하는 환경변수를 지우고, boto3가 읽는 설정 파일을 없는 경로로 돌린다."""
    for name in list(os.environ):
        if name.upper().startswith("AWS_"):
            monkeypatch.delenv(name)
    monkeypatch.setenv("AWS_CONFIG_FILE", str(tmp_path / "missing-aws-config"))
    monkeypatch.setenv("AWS_SHARED_CREDENTIALS_FILE", str(tmp_path / "missing-aws-credentials"))


@pytest.fixture
def socket_attempts(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """소켓을 열거나 이름을 찾는 함수를 부르면 그 이름을 남기고 실패하게 한다.

    남긴 이름의 목록을 돌려준다.
    """
    attempts: list[str] = []

    def refuse(name: str) -> Any:
        def refused(*args: object, **kwargs: object) -> None:
            attempts.append(name)
            raise AssertionError(f"네트워크에 닿으려 했다: {name}")

        return refused

    monkeypatch.setattr(socket.socket, "connect", refuse("socket.connect"))
    monkeypatch.setattr(socket.socket, "connect_ex", refuse("socket.connect_ex"))
    monkeypatch.setattr(socket, "create_connection", refuse("socket.create_connection"))
    monkeypatch.setattr(socket, "getaddrinfo", refuse("socket.getaddrinfo"))
    return attempts


class FakeS3Client:
    """어댑터가 쓰는 S3 클라이언트의 가짜. 네트워크에 닿지 않는다.

    어댑터가 부르는 두 메서드(generate_presigned_url, list_objects_v2)만 있다. 어댑터가 다른
    메서드를 부르면 AttributeError로 실패한다.

    - pages: list_objects_v2가 불릴 때마다 차례로 하나씩 돌려줄 응답. 예외이면 그것을 던진다. 준비한
      것보다 많이 불리면 AssertionError로 실패한다.
    - sign_error: 있으면 generate_presigned_url이 호출을 기록한 뒤 그 예외를 던진다.
    - calls: 받은 호출과 인자를 부른 순서대로 남긴다. ("generate_presigned_url", ClientMethod,
      Params, ExpiresIn)와 ("list_objects_v2", 키워드 인자)의 모양이다.
    - list_kwargs: list_objects_v2가 받은 키워드 인자만 부른 순서대로 남긴다.
    """

    def __init__(
        self,
        pages: Sequence[Mapping[str, object] | Exception] = (),
        *,
        sign_error: Exception | None = None,
    ) -> None:
        self.pages = list(pages)
        self.sign_error = sign_error
        self.calls: list[tuple[object, ...]] = []
        self.list_kwargs: list[dict[str, object]] = []

    def generate_presigned_url(
        self, ClientMethod: str, Params: Mapping[str, object], ExpiresIn: int
    ) -> str:
        self.calls.append(("generate_presigned_url", ClientMethod, dict(Params), ExpiresIn))
        if self.sign_error is not None:
            raise self.sign_error
        return (
            f"https://signed.example.invalid/{Params['Key']}?X-Amz-Signature=fake-{len(self.calls)}"
        )

    def list_objects_v2(self, **kwargs: object) -> Mapping[str, object]:
        self.calls.append(("list_objects_v2", dict(kwargs)))
        self.list_kwargs.append(dict(kwargs))
        count = len(self.list_kwargs)
        assert count <= len(self.pages), f"준비한 응답 {len(self.pages)}개보다 많이 요청했다"
        page = self.pages[count - 1]
        if isinstance(page, Exception):
            raise page
        return page


def page(keys: Sequence[str], *, token: str | None = None) -> dict[str, object]:
    """목록 요청의 응답 한 쪽. token이 있으면 다음 쪽이 있다는 뜻이다."""
    response: dict[str, object] = {
        "Contents": [{"Key": key, "Size": 1024} for key in keys],
        "IsTruncated": token is not None,
        "KeyCount": len(keys),
    }
    if token is not None:
        response["NextContinuationToken"] = token
    return response


def make_storage(*, ttl_seconds: int = 3600, client: FakeS3Client | None = None) -> R2ObjectStorage:
    return R2ObjectStorage(
        account_id=ACCOUNT_ID,
        bucket=BUCKET,
        access_key_id=ACCESS_KEY_ID,
        secret_access_key=SECRET_ACCESS_KEY,
        ttl_seconds=ttl_seconds,
        # 가짜는 타입 스텁의 S3Client를 상속하지 않으므로 그 타입으로 바꿔서 넘긴다.
        client=None if client is None else cast(S3Client, client),
        now=lambda: FIXED_NOW,
    )


def query_of(url: str) -> dict[str, list[str]]:
    return parse_qs(urlsplit(url).query, strict_parsing=True)


# --- TC-5.2.2: 서명된 주소의 형태와 만료 ------------------------------------------------


@pytest.mark.parametrize("ttl_seconds", [3600, 1800])
def test_signed_url_is_path_style_on_account_host_with_expiry(
    ttl_seconds: int, socket_attempts: list[str]
) -> None:
    """TC-5.2.2: 버킷 이름은 호스트가 아니라 경로에 들어가고, 유효 시간은 설정값을 따른다."""
    signed = make_storage(ttl_seconds=ttl_seconds).sign_get_url("audio/track_a.mp3")

    parts = urlsplit(signed.url)
    assert parts.scheme == "https"
    # 버킷 이름이 호스트에 들어간 주소(diegesis-music.<계정 ID>.r2…)이면 여기서 걸린다.
    assert parts.netloc == HOST
    assert parts.path == "/diegesis-music/audio/track_a.mp3"
    query = query_of(signed.url)
    assert query["X-Amz-Algorithm"] == ["AWS4-HMAC-SHA256"]
    assert query["X-Amz-Expires"] == [str(ttl_seconds)]
    assert re.fullmatch(r"[0-9a-f]{64}", query["X-Amz-Signature"][0])
    credential = query["X-Amz-Credential"][0].split("/")
    assert credential[0] == ACCESS_KEY_ID
    assert credential[2:] == ["auto", "s3", "aws4_request"]
    assert SECRET_ACCESS_KEY not in signed.url
    assert SECRET_ACCESS_KEY not in unquote(signed.url)
    assert signed.expires_at == FIXED_NOW + timedelta(seconds=ttl_seconds)
    assert signed.expires_at.utcoffset() == timedelta(0)
    assert socket_attempts == []


# --- TC-5.2.3: 서명은 계산만 하고, GET으로 받는 주소만 만든다 ---------------------------


def test_signing_several_keys_never_touches_the_network(socket_attempts: list[str]) -> None:
    """TC-5.2.3: 실제 boto3로 여러 키를 서명해도 소켓을 열거나 이름을 찾지 않는다."""
    storage = make_storage()
    keys = ["audio/track_a.mp3", "audio/track_b.mp3", "audio/t1.mp3"]

    urls = [storage.sign_get_url(key).url for key in keys]

    assert [urlsplit(url).path for url in urls] == [f"/{BUCKET}/{key}" for key in keys]
    assert len(set(urls)) == len(keys)
    assert socket_attempts == []


def test_socket_guard_catches_a_real_request(socket_attempts: list[str]) -> None:
    """전제: 실제 boto3의 클라이언트가 저장소에 요청하면 위의 가짜가 그것을 잡는다.

    이 전제가 없으면, 서명하면서 저장소에 요청하는 틀린 구현(head_object 등)도 위 테스트를 통과한다.
    """
    storage = make_storage()

    with pytest.raises((ObjectStorageError, AssertionError)):
        storage.find_missing_keys(["audio/track_a.mp3"])

    assert socket_attempts != []


def test_signing_asks_the_client_only_for_get_object_urls() -> None:
    """TC-5.2.3: 클라이언트가 받는 호출은 GET으로 객체를 받는 주소의 서명뿐이다."""
    client = FakeS3Client()
    storage = make_storage(ttl_seconds=900, client=client)

    first = storage.sign_get_url("audio/track_a.mp3")
    second = storage.sign_get_url("audio/track_b.mp3")

    assert client.calls == [
        (
            "generate_presigned_url",
            "get_object",
            {"Bucket": BUCKET, "Key": "audio/track_a.mp3"},
            900,
        ),
        (
            "generate_presigned_url",
            "get_object",
            {"Bucket": BUCKET, "Key": "audio/track_b.mp3"},
            900,
        ),
    ]
    assert first.url == "https://signed.example.invalid/audio/track_a.mp3?X-Amz-Signature=fake-1"
    assert second.url == "https://signed.example.invalid/audio/track_b.mp3?X-Amz-Signature=fake-2"
    assert first.expires_at == FIXED_NOW + timedelta(seconds=900)


def test_signing_failure_becomes_port_error() -> None:
    error = ParamValidationError(report="Invalid bucket name")
    storage = make_storage(client=FakeS3Client(sign_error=error))

    with pytest.raises(ObjectStorageError) as info:
        storage.sign_get_url("audio/track_a.mp3")

    assert info.value.__cause__ is error


# --- TC-5.2.4: 목록을 끝까지 받는다 -----------------------------------------------------

ALL_KEYS = [f"audio/k{index:04d}.mp3" for index in range(2300)]


def three_pages() -> list[Mapping[str, object] | Exception]:
    return [
        page(ALL_KEYS[:1000], token="token-1"),
        page(ALL_KEYS[1000:2000], token="token-2"),
        page(ALL_KEYS[2000:]),
    ]


def test_missing_keys_are_found_across_every_page() -> None:
    """TC-5.2.4: 2,300개를 세 쪽으로 받아, 셋째 쪽에만 있는 키도 있다고 답한다."""
    client = FakeS3Client(three_pages())
    storage = make_storage(client=client)

    missing = storage.find_missing_keys(
        ["audio/k0005.mp3", "audio/missing-1.mp3", "audio/k2150.mp3", "audio/missing-2.mp3"]
    )

    assert missing == ["audio/missing-1.mp3", "audio/missing-2.mp3"]
    assert client.list_kwargs == [
        {"Bucket": BUCKET, "Prefix": "audio/", "MaxKeys": 1000},
        {"Bucket": BUCKET, "Prefix": "audio/", "MaxKeys": 1000, "ContinuationToken": "token-1"},
        {"Bucket": BUCKET, "Prefix": "audio/", "MaxKeys": 1000, "ContinuationToken": "token-2"},
    ]
    assert [call[0] for call in client.calls] == ["list_objects_v2"] * 3


def test_no_keys_means_no_request() -> None:
    client = FakeS3Client()

    assert make_storage(client=client).find_missing_keys([]) == []
    assert client.calls == []


def test_empty_bucket_listing_reports_every_key_missing_in_given_order() -> None:
    """빈 목록에는 Contents가 없다. 오류가 아니라 모든 키가 없는 것이며, 받은 순서대로 돌려준다."""
    client = FakeS3Client([{"IsTruncated": False, "KeyCount": 0}])

    missing = make_storage(client=client).find_missing_keys(
        ["audio/z.mp3", "audio/a.mp3", "audio/m.mp3"]
    )

    assert missing == ["audio/z.mp3", "audio/a.mp3", "audio/m.mp3"]


def test_audio_prefix_is_audio_folder() -> None:
    assert AUDIO_PREFIX == "audio/"


# --- TC-5.2.5: audio/로 시작하지 않는 키 ------------------------------------------------


def test_keys_outside_audio_prefix_are_missing() -> None:
    """TC-5.2.5: 목록에 audio/track_a.mp3가 있어도 track_a.mp3와 other/track_a.mp3는 없다."""
    client = FakeS3Client([page(["audio/track_a.mp3"])])

    missing = make_storage(client=client).find_missing_keys(
        ["track_a.mp3", "other/track_a.mp3", "audio/track_a.mp3"]
    )

    assert missing == ["track_a.mp3", "other/track_a.mp3"]


def test_listed_keys_outside_audio_prefix_do_not_count() -> None:
    """저장소가 접두 밖의 키를 섞어 돌려줘도, audio/ 밖의 키를 있다고 답하지 않는다."""
    client = FakeS3Client([page(["audio/track_a.mp3", "other/track_a.mp3", "track_a.mp3"])])

    missing = make_storage(client=client).find_missing_keys(["other/track_a.mp3", "track_a.mp3"])

    assert missing == ["other/track_a.mp3", "track_a.mp3"]


# --- TC-5.2.6: 저장소에 닿지 못하면 포트의 예외 -----------------------------------------


def client_error(code: str, message: str, status: int) -> ClientError:
    """botocore가 목록 요청의 오류 응답으로 만드는 ClientError."""
    return ClientError(
        {
            "Error": {"Code": code, "Message": message},
            "ResponseMetadata": {
                "RequestId": "",
                "HostId": "",
                "HTTPStatusCode": status,
                "HTTPHeaders": {},
                "RetryAttempts": 0,
            },
        },
        "ListObjectsV2",
    )


def storage_errors() -> list[Exception]:
    errors: list[Exception] = [
        EndpointConnectionError(endpoint_url=ENDPOINT_URL),
        ConnectTimeoutError(endpoint_url=ENDPOINT_URL),
        ReadTimeoutError(endpoint_url=ENDPOINT_URL),
        client_error("AccessDenied", "Access Denied", 403),
        client_error("NoSuchBucket", "The specified bucket does not exist.", 404),
        ResponseParserError("Unable to parse response"),
    ]
    return errors


@pytest.mark.parametrize("failing_page", [0, 1], ids=["first-page", "second-page"])
@pytest.mark.parametrize(
    "error_index",
    range(len(storage_errors())),
    ids=["connection", "connect-timeout", "read-timeout", "403", "404", "unparsable"],
)
def test_storage_failure_becomes_port_error(failing_page: int, error_index: int) -> None:
    """TC-5.2.6: 연결 오류, 시간 초과, 권한 없음, 버킷 없음은 모두 포트의 예외다. 둘째 쪽도 같다."""
    error = storage_errors()[error_index]
    # 실패하는 쪽 앞에는 다음 쪽이 있다고 답하는 정상 쪽을 둔다.
    pages: list[Mapping[str, object] | Exception] = [
        page(ALL_KEYS[:1000], token="token-1"),
        error,
    ][1 - failing_page :]
    client = FakeS3Client(pages)

    with pytest.raises(ObjectStorageError) as info:
        make_storage(client=client).find_missing_keys(["audio/k0001.mp3", "audio/none.mp3"])

    assert info.value.__cause__ is error
    assert not isinstance(info.value, (BotoCoreError, ClientError))
    assert ACCESS_KEY_ID not in str(info.value)
    assert SECRET_ACCESS_KEY not in str(info.value)
    assert len(client.list_kwargs) == failing_page + 1


@pytest.mark.parametrize(
    "response",
    [
        {"Contents": "audio/a.mp3", "IsTruncated": False},
        {"Contents": ["audio/a.mp3"], "IsTruncated": False},
        {"Contents": [{"Size": 1}], "IsTruncated": False},
        {"Contents": [{"Key": 7}], "IsTruncated": False},
        {"Contents": []},
        {"Contents": [], "IsTruncated": "false"},
        {"Contents": [], "IsTruncated": True},
        {"Contents": [], "IsTruncated": True, "NextContinuationToken": ""},
        {"Contents": [], "IsTruncated": True, "NextContinuationToken": 3},
    ],
)
def test_unparsable_listing_becomes_port_error(response: Mapping[str, object]) -> None:
    """해석할 수 없는 응답을 빈 목록이나 마지막 쪽으로 보지 않는다."""
    client = FakeS3Client([response])

    with pytest.raises(ObjectStorageError):
        make_storage(client=client).find_missing_keys(["audio/a.mp3"])


def test_repeated_continuation_token_stops_with_port_error() -> None:
    """같은 이어받기 값이 다시 오면 끝없이 요청하지 않고 멈춘다."""
    client = FakeS3Client(
        [page(["audio/a.mp3"], token="again"), page(["audio/b.mp3"], token="again")]
    )

    with pytest.raises(ObjectStorageError):
        make_storage(client=client).find_missing_keys(["audio/a.mp3"])

    assert len(client.list_kwargs) == 2


# --- TC-5.2.7: 클라이언트를 만들 때 넘기는 값 -------------------------------------------


@dataclass(frozen=True)
class CreatedClient:
    args: tuple[object, ...]
    kwargs: dict[str, Any]
    client: Any


@pytest.fixture
def created_clients(monkeypatch: pytest.MonkeyPatch) -> list[CreatedClient]:
    """boto3가 클라이언트를 만들 때 받은 인자와 만든 클라이언트를 남긴다. 만드는 일은 그대로 한다.

    boto3.client(...)도 기본 세션의 Session.client를 거치므로 어느 쪽으로 만들어도 남는다.
    """
    created: list[CreatedClient] = []
    original = boto3.session.Session.client

    def recording_client(self: boto3.session.Session, *args: Any, **kwargs: Any) -> Any:
        client = original(self, *args, **kwargs)
        created.append(CreatedClient(args=args, kwargs=kwargs, client=client))
        return client

    monkeypatch.setattr(boto3.session.Session, "client", recording_client)
    return created


def test_client_is_made_with_explicit_endpoint_path_style_and_timeouts(
    created_clients: list[CreatedClient], socket_attempts: list[str]
) -> None:
    """TC-5.2.7: 접속 주소, 버킷 이름을 경로에 넣는 형태, 시간 제한과 재시도를 명시해서 만든다."""
    make_storage()

    assert len(created_clients) == 1
    created = created_clients[0]
    service_name = created.args[0] if created.args else created.kwargs["service_name"]
    assert service_name == "s3"
    assert created.kwargs["endpoint_url"] == ENDPOINT_URL
    assert created.kwargs["region_name"] == "auto"
    assert created.kwargs["aws_access_key_id"] == ACCESS_KEY_ID
    assert created.kwargs["aws_secret_access_key"] == SECRET_ACCESS_KEY
    config = created.kwargs["config"]
    assert isinstance(config, Config)
    options = vars(config)
    # 라이브러리의 기본값에 맡기지 않고 path-style을 명시한다(ADR-062).
    assert options["s3"] == {"addressing_style": "path"}
    assert options["signature_version"] == "s3v4"
    for name in ("connect_timeout", "read_timeout"):
        timeout = options[name]
        assert isinstance(timeout, int | float), name
        assert 0 < timeout <= 30, name
    retries = options["retries"]
    attempts = retries.get("total_max_attempts", retries.get("max_attempts"))
    assert isinstance(attempts, int)
    assert 1 <= attempts <= 5
    # 만든 클라이언트에도 그 값이 실려 있다.
    meta = created.client.meta
    assert meta.endpoint_url == ENDPOINT_URL
    assert meta.region_name == "auto"
    assert meta.config.s3 == {"addressing_style": "path"}
    assert meta.config.connect_timeout == options["connect_timeout"]
    assert meta.config.read_timeout == options["read_timeout"]
    assert socket_attempts == []


def test_given_client_is_used_instead_of_making_one(
    created_clients: list[CreatedClient],
) -> None:
    make_storage(client=FakeS3Client())

    assert created_clients == []


# --- TC-5.2.8: 설정이 비어 있을 때 --------------------------------------------------------


@pytest.mark.parametrize(
    "missing",
    [
        ("R2_ACCOUNT_ID",),
        ("R2_BUCKET",),
        ("R2_ACCESS_KEY_ID",),
        ("R2_SECRET_ACCESS_KEY",),
        ("R2_ACCOUNT_ID", "R2_BUCKET", "R2_ACCESS_KEY_ID", "R2_SECRET_ACCESS_KEY"),
    ],
    ids=["account-id", "bucket", "access-key-id", "secret", "all-four"],
)
def test_empty_setting_makes_storage_that_always_fails(
    missing: tuple[str, ...],
    app_env: None,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """TC-5.2.8: 만들 때는 실패하지 않고, 두 기능 모두 포트의 예외를 던지며 빈 값의 이름을 남긴다.

    하나씩 비운 경우는 빈 값을 넣고, 넷을 모두 비운 경우는 값을 아예 넣지 않는다(app_env가 지운다).
    """
    if len(missing) < len(R2_VALUES):
        for name, value in R2_VALUES.items():
            monkeypatch.setenv(name, "" if name in missing else value)
    caplog.set_level(logging.DEBUG)

    storage = object_storage_from_settings(get_settings())

    assert isinstance(storage, UnconfiguredObjectStorage)
    with pytest.raises(ObjectStorageError) as signing:
        storage.sign_get_url("audio/track_a.mp3")
    with pytest.raises(ObjectStorageError) as listing:
        storage.find_missing_keys(["audio/track_a.mp3"])

    assert set(re.findall(r"R2_[A-Z_]+", caplog.text)) == set(missing)
    for error in (signing.value, listing.value):
        assert all(name in str(error) for name in missing)
    present_values = [value for name, value in R2_VALUES.items() if name not in missing]
    for value in present_values:
        assert value not in caplog.text
        assert value not in str(signing.value)
        assert value not in str(listing.value)


# --- 1차 리뷰 COR-3: 값은 있지만 클라이언트를 만들 수 없을 때 ------------------------------


# 계정 ID의 꼴(16진수 32자)이 아닌 값. 앞의 넷은 boto3가 클라이언트를 만들다 거부하는 값이고,
# 뒤의 것들은 boto3가 받아들여 다른 호스트로 서명하거나 서명할 때에야 실패하는 값이다.
MALFORMED_ACCOUNT_IDS = {
    "space-inside": "bad id",
    "leading-space": f" {ACCOUNT_ID}",
    "trailing-newline": f"{ACCOUNT_ID}\n",
    "too-long": "a" * 300,
    "port": "a:80",
    "path": "a/b",
    "full-endpoint": f"https://{ACCOUNT_ID}.r2.cloudflarestorage.com",
    "host-with-dots": f"{ACCOUNT_ID}.r2.cloudflarestorage.com",
    "one-short": ACCOUNT_ID[:-1],
    "one-long": ACCOUNT_ID + "0",
    "not-hex": "g" * 32,
    "query": f"{ACCOUNT_ID[:-2]}?x",
}


@pytest.mark.parametrize("account_id", MALFORMED_ACCOUNT_IDS.values(), ids=MALFORMED_ACCOUNT_IDS)
def test_malformed_account_id_is_refused_before_a_client_is_made(
    account_id: str, monkeypatch: pytest.MonkeyPatch, socket_attempts: list[str]
) -> None:
    """3차 리뷰 BEH-1. 계정 ID가 16진수 32자가 아니면 어댑터를 만들 때 포트의 예외가 난다.

    boto3에 넘기기 전에 가린다. boto3는 `a/b`나 전체 주소를 받아들여 다른 호스트로 서명하고,
    `a:80`은 서명할 때에야 그 값을 메시지에 담은 예외로 실패하기 때문이다. 예외에는 값의 이름만
    있고 값은 없다.
    """
    made: list[object] = []
    real_session = boto3.session.Session

    def recording_session(*args: object, **kwargs: object) -> object:
        made.append(args)
        return real_session()

    monkeypatch.setattr(boto3.session, "Session", recording_session)

    with pytest.raises(ObjectStorageError) as refused:
        R2ObjectStorage(
            account_id=account_id,
            bucket=BUCKET,
            access_key_id=ACCESS_KEY_ID,
            secret_access_key=SECRET_ACCESS_KEY,
            ttl_seconds=3600,
        )

    assert made == []
    assert socket_attempts == []
    assert "R2_ACCOUNT_ID" in str(refused.value)
    assert account_id.strip() not in str(refused.value)
    for secret in (ACCESS_KEY_ID, SECRET_ACCESS_KEY):
        assert secret not in str(refused.value)


@pytest.mark.parametrize("account_id", [ACCOUNT_ID, ACCOUNT_ID.upper(), "f" * 32, "0" * 32])
def test_account_id_of_32_hex_digits_makes_a_storage(account_id: str) -> None:
    """3차 리뷰 BEH-1의 가드. 꼴이 맞는 계정 ID는 대소문자와 상관없이 거부하지 않는다."""
    storage = R2ObjectStorage(
        account_id=account_id,
        bucket=BUCKET,
        access_key_id=ACCESS_KEY_ID,
        secret_access_key=SECRET_ACCESS_KEY,
        ttl_seconds=3600,
    )

    signed = storage.sign_get_url("audio/track_a.mp3")

    assert urlsplit(signed.url).hostname == f"{account_id.lower()}.r2.cloudflarestorage.com"


@pytest.mark.parametrize("account_id", MALFORMED_ACCOUNT_IDS.values(), ids=MALFORMED_ACCOUNT_IDS)
def test_account_id_unusable_as_a_host_makes_storage_that_always_fails(
    account_id: str,
    app_env: None,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    socket_attempts: list[str],
) -> None:
    """1차 리뷰 COR-3, 3차 리뷰 BEH-1. 네 값이 모두 있어도 계정 ID가 16진수 32자가 아니면
    클라이언트를 만들지 않는다. 그래도 만드는 일은 실패하지 않고, 두 기능이 부를 때마다 포트의
    예외를 던진다. 음원을 쓰지 않는 경로가 이 설정 때문에 500이 되면 안 되기
    때문이다(ADR-064, E5 S5.2).
    """
    for name, value in R2_VALUES.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setenv("R2_ACCOUNT_ID", account_id)
    get_settings.cache_clear()
    caplog.set_level(logging.DEBUG)

    storage = object_storage_from_settings(get_settings())

    with pytest.raises(ObjectStorageError) as signing:
        storage.sign_get_url("audio/track_a.mp3")
    with pytest.raises(ObjectStorageError) as listing:
        storage.find_missing_keys(["audio/track_a.mp3"])

    assert socket_attempts == []
    # 왜 쓸 수 없는지를 부를 때마다 오류로 남긴다. 토큰의 값은 어디에도 없다.
    errors = [
        record
        for record in caplog.records
        if record.name == "app.adapters.storage" and record.levelno >= logging.ERROR
    ]
    assert len(errors) == 2, caplog.text
    # 2차 리뷰 TST-2·BEH-3. 이유는 문제가 된 값의 이름이다. 값이 비었다고 적지 않으며, 계정 ID의
    # 값은 남기지 않는다.
    for message in [record.getMessage() for record in errors] + [
        str(signing.value),
        str(listing.value),
    ]:
        assert "R2_ACCOUNT_ID" in message
        assert "비어 있" not in message
        assert account_id.strip() not in message
    assert account_id.strip() not in caplog.text
    for secret in (ACCESS_KEY_ID, SECRET_ACCESS_KEY):
        assert secret not in caplog.text
        assert secret not in str(signing.value)
        assert secret not in str(listing.value)


@pytest.mark.parametrize(
    "failure",
    [
        InvalidRegionError(region_name="auto"),
        UnknownEndpointError(service_name="s3", region_name="auto"),
        DataNotFoundError(data_path="endpoints"),
    ],
    ids=lambda failure: type(failure).__name__,
)
def test_botocore_failure_unrelated_to_the_account_id_does_not_name_it(
    failure: BotoCoreError,
    app_env: None,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """3차 리뷰 TST-3. 클라이언트를 만들다 botocore의 예외가 나면 이유에 그 예외의 종류만 넣는다.

    앞의 둘은 BotoCoreError이면서 ValueError이기도 하다. 계정 ID의 꼴을 검사한 뒤에 나는 실패이므로
    R2_ACCOUNT_ID라고 적지 않는다(순수한 ValueError는 아래의 4차 리뷰 TST-2 테스트가 본다). 마지막은
    ValueError가 아닌 BotoCoreError이며, 이것도 새지 않고 쓸 수 없는 저장소가 된다.
    """
    for name, value in R2_VALUES.items():
        monkeypatch.setenv(name, value)

    def failing_client(self: boto3.session.Session, *args: Any, **kwargs: Any) -> Any:
        raise failure

    monkeypatch.setattr(boto3.session.Session, "client", failing_client)
    caplog.set_level(logging.DEBUG)

    storage = object_storage_from_settings(get_settings())

    assert isinstance(storage, UnusableObjectStorage)
    with pytest.raises(ObjectStorageError) as signing:
        storage.sign_get_url("audio/track_a.mp3")
    with pytest.raises(ObjectStorageError) as listing:
        storage.find_missing_keys(["audio/track_a.mp3"])

    errors = [
        record.getMessage()
        for record in caplog.records
        if record.name == "app.adapters.storage" and record.levelno >= logging.ERROR
    ]
    assert len(errors) == 2, caplog.text
    for message in [*errors, str(signing.value), str(listing.value)]:
        assert type(failure).__name__ in message
        assert "R2_ACCOUNT_ID" not in message
        assert "비어 있" not in message
        assert ACCOUNT_ID not in message


def test_value_error_after_the_account_id_check_does_not_name_it(
    app_env: None,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """4차 리뷰 TST-2. 꼴이 맞는 계정 ID로 클라이언트를 만들다 boto3가 BotoCoreError가 아닌
    ValueError를 던져도 새지 않고 쓸 수 없는 저장소가 되며, 이유에는 그 예외의 종류만 넣는다.

    계정 ID가 16진수 32자인지는 클라이언트를 만들기 전에 이미 검사했다. 그러니 이 ValueError의
    원인을 R2_ACCOUNT_ID라고 적으면 틀린 이유가 된다. 예외의 메시지에 든 값(접속 주소, 토큰)도
    남기지 않는다.
    """
    for name, value in R2_VALUES.items():
        monkeypatch.setenv(name, value)
    failure = ValueError(
        f"Invalid endpoint: https://{ACCOUNT_ID}.r2.cloudflarestorage.com "
        f"{ACCESS_KEY_ID} {SECRET_ACCESS_KEY}"
    )

    def failing_client(self: boto3.session.Session, *args: Any, **kwargs: Any) -> Any:
        raise failure

    monkeypatch.setattr(boto3.session.Session, "client", failing_client)
    caplog.set_level(logging.DEBUG)

    storage = object_storage_from_settings(get_settings())

    assert isinstance(storage, UnusableObjectStorage)
    with pytest.raises(ObjectStorageError) as signing:
        storage.sign_get_url("audio/track_a.mp3")
    with pytest.raises(ObjectStorageError) as listing:
        storage.find_missing_keys(["audio/track_a.mp3"])

    errors = [
        record.getMessage()
        for record in caplog.records
        if record.name == "app.adapters.storage" and record.levelno >= logging.ERROR
    ]
    assert len(errors) == 2, caplog.text
    for message in [*errors, str(signing.value), str(listing.value)]:
        assert "ValueError" in message
        assert "R2_ACCOUNT_ID" not in message
        assert "비어 있" not in message
    for value in (ACCOUNT_ID, ACCESS_KEY_ID, SECRET_ACCESS_KEY):
        assert value not in caplog.text
        assert value not in str(signing.value)
        assert value not in str(listing.value)


@pytest.mark.parametrize(
    "s3_line", ["s3 =", "s3 = foo"], ids=["empty-s3-value", "s3-value-not-a-section"]
)
def test_broken_aws_config_file_makes_storage_that_always_fails(
    s3_line: str,
    app_env: None,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """5차 리뷰 COR-1. 호스트의 AWS 설정 파일이 깨져 있으면 boto3는 클라이언트를 만들다
    BotoCoreError도 ValueError도 아닌 AttributeError를 던진다. 그래도 새지 않고 쓸 수 없는 저장소가
    된다. 음원을 쓰지 않는 경로(책 묶음의 적재, 곡 목록)도 이 의존성을 먼저 풀기 때문이다(ADR-064).

    가짜 예외를 넣지 않고, boto3가 실제로 읽는 설정 파일을 깨진 내용으로 만든다. 이유에는 그
    예외의 종류만 넣는다.
    """
    for name, value in R2_VALUES.items():
        monkeypatch.setenv(name, value)
    config_file = tmp_path / "broken-aws-config"
    config_file.write_text(f"[default]\n{s3_line}\n", encoding="utf-8")
    monkeypatch.setenv("AWS_CONFIG_FILE", str(config_file))
    caplog.set_level(logging.DEBUG)

    storage = object_storage_from_settings(get_settings())

    assert isinstance(storage, UnusableObjectStorage)
    with pytest.raises(ObjectStorageError) as signing:
        storage.sign_get_url("audio/track_a.mp3")
    with pytest.raises(ObjectStorageError) as listing:
        storage.find_missing_keys(["audio/track_a.mp3"])

    errors = [
        record.getMessage()
        for record in caplog.records
        if record.name == "app.adapters.storage" and record.levelno >= logging.ERROR
    ]
    assert len(errors) == 2, caplog.text
    for message in [*errors, str(signing.value), str(listing.value)]:
        assert "AttributeError" in message
        assert "R2_ACCOUNT_ID" not in message
        assert "비어 있" not in message
    for value in (ACCOUNT_ID, ACCESS_KEY_ID, SECRET_ACCESS_KEY):
        assert value not in caplog.text
        assert value not in str(signing.value)
        assert value not in str(listing.value)


def test_unconfigured_storage_never_returns_an_address() -> None:
    storage = UnconfiguredObjectStorage(["R2_BUCKET"])

    with pytest.raises(ObjectStorageError):
        storage.sign_get_url("audio/track_a.mp3")
    with pytest.raises(ObjectStorageError):
        storage.find_missing_keys([])


def test_all_four_settings_make_r2_storage_with_configured_ttl(
    app_env: None, monkeypatch: pytest.MonkeyPatch, socket_attempts: list[str]
) -> None:
    """네 값이 모두 있으면 R2 어댑터이며, 계정, 버킷, 키, 유효 시간을 설정에서 받는다."""
    for name, value in R2_VALUES.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setenv("AUDIO_URL_TTL_SECONDS", "1800")

    storage = object_storage_from_settings(get_settings())
    before = datetime.now(UTC)
    signed = storage.sign_get_url("audio/track_a.mp3")
    after = datetime.now(UTC)

    assert isinstance(storage, R2ObjectStorage)
    parts = urlsplit(signed.url)
    assert parts.netloc == HOST
    assert parts.path == "/diegesis-music/audio/track_a.mp3"
    query = query_of(signed.url)
    assert query["X-Amz-Expires"] == ["1800"]
    assert query["X-Amz-Credential"][0].split("/")[0] == ACCESS_KEY_ID
    assert before + timedelta(seconds=1800) <= signed.expires_at <= after + timedelta(seconds=1800)
    assert signed.expires_at.utcoffset() == timedelta(0)
    assert socket_attempts == []


# --- 로그에 토큰과 서명이 남지 않는다 -----------------------------------------------------


def test_adapter_logs_neither_credentials_nor_signature(
    caplog: pytest.LogCaptureFixture, socket_attempts: list[str]
) -> None:
    """모든 로거를 DEBUG로 받아도 액세스 키 ID, 비밀값, 서명된 주소의 쿼리가 로그에 없다.

    boto3는 DEBUG에서 서명의 계산 과정(액세스 키 ID가 든 Credential과 서명)을 남긴다.
    """
    caplog.set_level(logging.DEBUG)
    signed = make_storage().sign_get_url("audio/track_a.mp3")
    failing = FakeS3Client([EndpointConnectionError(endpoint_url=ENDPOINT_URL)])
    with pytest.raises(ObjectStorageError):
        make_storage(client=failing).find_missing_keys(["audio/track_a.mp3"])

    signature = query_of(signed.url)["X-Amz-Signature"][0]
    assert ACCESS_KEY_ID not in caplog.text
    assert SECRET_ACCESS_KEY not in caplog.text
    assert signature not in caplog.text
    assert urlsplit(signed.url).query not in caplog.text
