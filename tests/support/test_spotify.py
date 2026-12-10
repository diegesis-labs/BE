"""Spotify 연결의 가짜(tests/support/spotify.py)가 지키는 약속의 테스트.

Spotify 연결의 service와 경로의 테스트(S6.8)는 세 가짜가 남긴 기록으로 "코드 교환 → 등록 확인 →
암호화 → 저장의 순서로 불렀다", "연결이 없으면 Spotify를 부르지 않았다"를 판정하고, 가짜가 답한
값으로 "Spotify가 준 권한을 저장했다", "새 refresh token을 저장했다"를 판정한다. 가짜가 포트의
약속(app/core/ports.py의 SpotifyProvider, TokenCipher, SpotifyConnectionStore)과 다르게 답하거나
기록을 빠뜨리면, 그 테스트들이 틀린 구현을 통과시킨다.

값은 docs/backlog/epic-6/testcase.md 머리의 "정상 상태"의 Spotify 항목과 같다.
"""

import asyncio
from dataclasses import fields
from urllib.parse import parse_qs, urlsplit
from uuid import UUID

import pytest

from app.core.ports import (
    SpotifyAccessToken,
    SpotifyConnection,
    SpotifyError,
    SpotifyGrantRevokedError,
    SpotifyNotConfiguredError,
    SpotifyTokens,
    TokenDecryptError,
)
from tests.support.spotify import (
    SPOTIFY_ACCESS_TOKEN,
    SPOTIFY_CODE,
    SPOTIFY_EXPIRES_IN_SECONDS,
    SPOTIFY_GRANTED_SCOPE,
    SPOTIFY_REFRESH_TOKEN,
    SPOTIFY_REFRESHED_ACCESS_TOKEN,
    FakeSpotifyConnectionStore,
    FakeSpotifyProvider,
    FakeTokenCipher,
    SpotifyFakes,
    fake_spotify_authorization_url,
    spotify_fakes,
)

READER = UUID("00000000-0000-4000-8000-0000000000a1")
OTHER = UUID("00000000-0000-4000-8000-0000000000a2")
NEWCOMER = UUID("00000000-0000-4000-8000-0000000000a3")

# 백엔드가 Spotify에 요청하는 네 권한(ADR-073). 가짜가 주는 권한은 일부러 이것과 다르다.
REQUESTED_SCOPE = "streaming user-read-email user-read-private user-modify-playback-state"

READER_CONNECTION = SpotifyConnection(refresh_token_encrypted="enc(old)", scope="scope-old")
OTHER_CONNECTION = SpotifyConnection(refresh_token_encrypted="enc-9", scope="scope-9")


def configuration_error() -> SpotifyNotConfiguredError:
    return SpotifyNotConfiguredError("SPOTIFY_CLIENT_ID가 비어 있다")


# --- 정상 상태의 값 -------------------------------------------------------------------


def test_constants_are_the_normal_state_of_the_testcase() -> None:
    assert SPOTIFY_CODE == "code-1"
    assert SPOTIFY_ACCESS_TOKEN == "access-1"
    assert SPOTIFY_REFRESH_TOKEN == "refresh-1"
    assert SPOTIFY_GRANTED_SCOPE == "streaming user-read-email"
    assert SPOTIFY_REFRESHED_ACCESS_TOKEN == "access-2"
    assert SPOTIFY_EXPIRES_IN_SECONDS == 1800
    # 요청한 권한이 아니라 Spotify가 준 권한을 저장하는지 가르려면 둘이 달라야 한다.
    assert SPOTIFY_GRANTED_SCOPE != REQUESTED_SCOPE


@pytest.mark.parametrize("state", ["state-1", "a b&c=d", ""])
def test_fake_authorization_url_carries_the_state_on_a_fake_host(state: str) -> None:
    url = fake_spotify_authorization_url(state=state)
    parts = urlsplit(url)

    assert parts.scheme == "https"
    assert parts.hostname is not None
    # 실제 Spotify의 주소가 아니다. 테스트가 그 주소로 요청할 일이 없게 한다.
    assert "spotify.com" not in parts.hostname
    assert parse_qs(parts.query, keep_blank_values=True) == {"state": [state]}


def test_fake_authorization_url_differs_by_state() -> None:
    assert fake_spotify_authorization_url(state="a") != fake_spotify_authorization_url(state="b")


# --- FakeSpotifyProvider --------------------------------------------------------------


async def test_provider_answers_the_normal_state_and_records_every_call() -> None:
    provider = FakeSpotifyProvider()

    assert provider.ensure_configured() is None
    url = provider.authorization_url(state="state-1")
    tokens = await provider.exchange_code("code-1")
    registered = await provider.is_registered("access-1")
    access = await provider.refresh_access_token("refresh-1")

    assert url == fake_spotify_authorization_url(state="state-1")
    assert tokens == SpotifyTokens(
        access_token="access-1", refresh_token="refresh-1", scope="streaming user-read-email"
    )
    assert registered is True
    assert access == SpotifyAccessToken(
        access_token="access-2", expires_in_seconds=1800, refresh_token=None
    )
    assert provider.calls == [
        ("ensure_configured",),
        ("authorization_url", "state-1"),
        ("exchange_code", "code-1"),
        ("is_registered", "access-1"),
        ("refresh_access_token", "refresh-1"),
    ]


def test_provider_defaults_are_the_normal_state() -> None:
    provider = FakeSpotifyProvider()

    assert provider.configuration_error is None
    assert provider.tokens_by_code == {
        "code-1": SpotifyTokens("access-1", "refresh-1", "streaming user-read-email")
    }
    assert provider.exchange_error is None
    assert provider.registered is True
    assert provider.registration_error is None
    assert provider.access_by_refresh_token == {
        "refresh-1": SpotifyAccessToken("access-2", 1800, None)
    }
    assert provider.refresh_error is None
    assert provider.before_refresh is None
    assert provider.calls == []


async def test_unknown_code_is_a_general_failure_and_is_recorded() -> None:
    provider = FakeSpotifyProvider()

    with pytest.raises(SpotifyError) as raised:
        await provider.exchange_code("code-2")

    # 코드 교환은 "그 연결을 더는 받지 않는다"를 던지지 않는다(포트의 약속).
    assert type(raised.value) is SpotifyError
    assert "code-2" not in str(raised.value)
    assert provider.calls == [("exchange_code", "code-2")]


async def test_tokens_by_code_can_be_changed_between_calls() -> None:
    provider = FakeSpotifyProvider()
    other = SpotifyTokens("access-9", "refresh-9", "streaming")
    provider.tokens_by_code["code-9"] = other

    assert await provider.exchange_code("code-9") == other
    assert await provider.exchange_code("code-1") == SpotifyTokens(
        "access-1", "refresh-1", "streaming user-read-email"
    )


@pytest.mark.parametrize(
    "error",
    [SpotifyError("교환이 400으로 실패"), RuntimeError("포트 밖의 실패")],
    ids=["port-error", "other-error"],
)
async def test_exchange_error_is_raised_after_recording(error: Exception) -> None:
    provider = FakeSpotifyProvider()
    provider.exchange_error = error

    with pytest.raises(type(error)) as raised:
        await provider.exchange_code("code-1")

    assert raised.value is error
    assert provider.calls == [("exchange_code", "code-1")]


async def test_registered_answers_what_the_test_set_between_calls() -> None:
    provider = FakeSpotifyProvider()

    first = await provider.is_registered("access-1")
    provider.registered = False
    second = await provider.is_registered("access-1")
    provider.registered = True
    third = await provider.is_registered("access-x")

    assert (first, second, third) == (True, False, True)
    assert provider.calls == [
        ("is_registered", "access-1"),
        ("is_registered", "access-1"),
        ("is_registered", "access-x"),
    ]


async def test_registration_error_is_raised_after_recording() -> None:
    provider = FakeSpotifyProvider()
    error = SpotifyError("등록 확인이 500으로 실패")
    provider.registration_error = error

    with pytest.raises(SpotifyError) as raised:
        await provider.is_registered("access-1")

    assert raised.value is error
    assert provider.calls == [("is_registered", "access-1")]


async def test_refresh_without_a_new_refresh_token_answers_none_not_the_old_one() -> None:
    provider = FakeSpotifyProvider()

    access = await provider.refresh_access_token("refresh-1")

    assert access.access_token == "access-2"
    assert access.expires_in_seconds == 1800
    assert access.refresh_token is None


async def test_refresh_answers_the_new_refresh_token_when_the_test_gives_one() -> None:
    provider = FakeSpotifyProvider()
    provider.access_by_refresh_token = {
        "refresh-1": SpotifyAccessToken("access-2", 1800, "refresh-2"),
        "refresh-2": SpotifyAccessToken("access-3", 900, None),
    }

    first = await provider.refresh_access_token("refresh-1")
    second = await provider.refresh_access_token("refresh-2")

    assert first == SpotifyAccessToken("access-2", 1800, "refresh-2")
    assert second == SpotifyAccessToken("access-3", 900, None)
    assert provider.calls == [
        ("refresh_access_token", "refresh-1"),
        ("refresh_access_token", "refresh-2"),
    ]


@pytest.mark.parametrize(
    "refresh_token",
    ["refresh-2", "enc(refresh-1)", "", "REFRESH-1", "refresh-1 "],
)
async def test_unknown_refresh_token_is_a_revoked_grant(refresh_token: str) -> None:
    # 암호문을 그대로 넘기는 service가 가짜 앞에서 통과하지 않게 한다.
    provider = FakeSpotifyProvider()

    with pytest.raises(SpotifyGrantRevokedError) as raised:
        await provider.refresh_access_token(refresh_token)

    assert type(raised.value) is SpotifyGrantRevokedError
    if refresh_token:
        assert refresh_token not in str(raised.value)
    assert provider.calls == [("refresh_access_token", refresh_token)]


@pytest.mark.parametrize(
    "error",
    [SpotifyError("토큰 요청이 503으로 실패"), SpotifyGrantRevokedError("invalid_grant")],
    ids=["general", "revoked"],
)
async def test_refresh_error_is_raised_after_recording(error: Exception) -> None:
    provider = FakeSpotifyProvider()
    provider.refresh_error = error

    with pytest.raises(type(error)) as raised:
        await provider.refresh_access_token("refresh-1")

    assert raised.value is error
    assert provider.calls == [("refresh_access_token", "refresh-1")]


async def test_before_refresh_holds_the_answer_until_it_returns() -> None:
    provider = FakeSpotifyProvider()
    entered = asyncio.Event()
    release = asyncio.Event()
    seen: list[str] = []

    async def hold(refresh_token: str) -> None:
        seen.append(refresh_token)
        entered.set()
        await release.wait()

    provider.before_refresh = hold
    task = asyncio.create_task(provider.refresh_access_token("refresh-1"))
    await asyncio.wait_for(entered.wait(), timeout=5)

    # 붙들린 동안에도 호출은 이미 남아 있고, 답은 아직 나오지 않았다.
    assert seen == ["refresh-1"]
    assert provider.calls == [("refresh_access_token", "refresh-1")]
    assert not task.done()

    release.set()
    access = await asyncio.wait_for(task, timeout=5)
    assert access == SpotifyAccessToken("access-2", 1800, None)


async def test_before_refresh_runs_before_the_refresh_error() -> None:
    provider = FakeSpotifyProvider()
    order: list[str] = []

    async def hold(refresh_token: str) -> None:
        order.append(f"before:{refresh_token}")

    provider.before_refresh = hold
    provider.refresh_error = SpotifyError("토큰 요청이 503으로 실패")

    with pytest.raises(SpotifyError):
        await provider.refresh_access_token("refresh-1")

    assert order == ["before:refresh-1"]


async def test_configuration_error_is_raised_by_every_function_after_recording() -> None:
    provider = FakeSpotifyProvider()
    error = configuration_error()
    provider.configuration_error = error
    held: list[str] = []

    async def hold(refresh_token: str) -> None:
        held.append(refresh_token)

    provider.before_refresh = hold

    with pytest.raises(SpotifyNotConfiguredError) as ensured:
        provider.ensure_configured()
    with pytest.raises(SpotifyNotConfiguredError) as url:
        provider.authorization_url(state="state-1")
    with pytest.raises(SpotifyNotConfiguredError) as exchanged:
        await provider.exchange_code("code-1")
    with pytest.raises(SpotifyNotConfiguredError) as registered:
        await provider.is_registered("access-1")
    with pytest.raises(SpotifyNotConfiguredError) as refreshed:
        await provider.refresh_access_token("refresh-1")

    assert all(raised.value is error for raised in (ensured, url, exchanged, registered, refreshed))
    assert provider.calls == [
        ("ensure_configured",),
        ("authorization_url", "state-1"),
        ("exchange_code", "code-1"),
        ("is_registered", "access-1"),
        ("refresh_access_token", "refresh-1"),
    ]
    # 설정이 맞지 않으면 Spotify를 부르는 자리까지 가지 않는다.
    assert held == []


async def test_clearing_the_configuration_error_restores_the_answers() -> None:
    provider = FakeSpotifyProvider()
    provider.configuration_error = configuration_error()
    with pytest.raises(SpotifyNotConfiguredError):
        provider.ensure_configured()

    provider.configuration_error = None

    assert provider.ensure_configured() is None
    assert await provider.is_registered("access-1") is True


# --- FakeTokenCipher ------------------------------------------------------------------


def test_cipher_wraps_and_unwraps_and_records_every_call() -> None:
    cipher = FakeTokenCipher()

    encrypted = cipher.encrypt("refresh-1")
    decrypted = cipher.decrypt(encrypted)

    assert encrypted == "enc(refresh-1)"
    assert decrypted == "refresh-1"
    assert cipher.configuration_error is None
    assert cipher.calls == [("encrypt", "refresh-1"), ("decrypt", "enc(refresh-1)")]


@pytest.mark.parametrize("plaintext", ["refresh-1", "", "a)b", "enc(x)", "(", ")"])
def test_cipher_round_trips_any_plaintext(plaintext: str) -> None:
    cipher = FakeTokenCipher()

    assert cipher.encrypt(plaintext) == f"enc({plaintext})"
    assert cipher.decrypt(cipher.encrypt(plaintext)) == plaintext


@pytest.mark.parametrize(
    "ciphertext",
    [
        "refresh-1",
        "",
        "enc(",
        "enc(refresh-1",
        "refresh-1)",
        "ENC(refresh-1)",
        " enc(refresh-1)",
        "enc(refresh-1) ",
        "xenc(refresh-1)",
        "enc[refresh-1]",
    ],
)
def test_cipher_refuses_values_not_of_the_enc_form(ciphertext: str) -> None:
    # 다른 키로 만든 값이나 깨진 값을 흉내 낸다. 받은 값을 그대로 돌려주면 복호화 실패를 다루는
    # service가 가짜 앞에서 통과한다.
    cipher = FakeTokenCipher()

    with pytest.raises(TokenDecryptError) as raised:
        cipher.decrypt(ciphertext)

    assert type(raised.value) is TokenDecryptError
    assert cipher.calls == [("decrypt", ciphertext)]


def test_cipher_configuration_error_is_raised_by_both_functions_after_recording() -> None:
    cipher = FakeTokenCipher()
    error = configuration_error()
    cipher.configuration_error = error

    with pytest.raises(SpotifyNotConfiguredError) as encrypted:
        cipher.encrypt("refresh-1")
    with pytest.raises(SpotifyNotConfiguredError) as decrypted:
        cipher.decrypt("enc(refresh-1)")

    assert encrypted.value is error
    assert decrypted.value is error
    assert cipher.calls == [("encrypt", "refresh-1"), ("decrypt", "enc(refresh-1)")]


# --- FakeSpotifyConnectionStore -------------------------------------------------------


def two_connections() -> FakeSpotifyConnectionStore:
    return FakeSpotifyConnectionStore({READER: READER_CONNECTION, OTHER: OTHER_CONNECTION})


async def test_store_locks_and_reads_the_connection_of_that_user_only() -> None:
    store = two_connections()

    assert await store.lock_connection(READER) == READER_CONNECTION
    assert await store.lock_connection(OTHER) == OTHER_CONNECTION
    assert await store.lock_connection(NEWCOMER) is None
    assert store.calls == [
        ("lock_connection", READER),
        ("lock_connection", OTHER),
        ("lock_connection", NEWCOMER),
    ]


def test_store_copies_the_connections_it_was_given() -> None:
    given = {READER: READER_CONNECTION}
    store = FakeSpotifyConnectionStore(given)

    store.connections[OTHER] = OTHER_CONNECTION
    given[NEWCOMER] = OTHER_CONNECTION

    assert given == {READER: READER_CONNECTION, NEWCOMER: OTHER_CONNECTION}
    assert store.connections == {READER: READER_CONNECTION, OTHER: OTHER_CONNECTION}


def test_store_defaults_are_empty() -> None:
    store = FakeSpotifyConnectionStore()

    assert store.connections == {}
    assert store.calls == []
    assert store.upsert_error is None


async def test_upsert_inserts_a_new_connection_and_leaves_the_others() -> None:
    store = two_connections()

    await store.upsert_connection(
        NEWCOMER, refresh_token_encrypted="enc(refresh-1)", scope="streaming"
    )

    assert store.connections == {
        READER: READER_CONNECTION,
        OTHER: OTHER_CONNECTION,
        NEWCOMER: SpotifyConnection(refresh_token_encrypted="enc(refresh-1)", scope="streaming"),
    }
    assert store.calls == [("upsert_connection", NEWCOMER, "enc(refresh-1)", "streaming")]


async def test_upsert_replaces_the_whole_connection_and_keeps_one_per_user() -> None:
    store = two_connections()

    await store.upsert_connection(
        READER, refresh_token_encrypted="enc(refresh-1)", scope="streaming user-read-email"
    )
    await store.upsert_connection(READER, refresh_token_encrypted="enc(refresh-2)", scope="s2")

    assert store.connections == {
        READER: SpotifyConnection(refresh_token_encrypted="enc(refresh-2)", scope="s2"),
        OTHER: OTHER_CONNECTION,
    }
    assert store.calls == [
        ("upsert_connection", READER, "enc(refresh-1)", "streaming user-read-email"),
        ("upsert_connection", READER, "enc(refresh-2)", "s2"),
    ]


async def test_upsert_error_is_raised_after_recording_and_changes_nothing() -> None:
    store = two_connections()
    error = RuntimeError("데이터베이스에 닿지 못함")
    store.upsert_error = error

    with pytest.raises(RuntimeError) as raised:
        await store.upsert_connection(READER, refresh_token_encrypted="enc(new)", scope="new")

    assert raised.value is error
    assert store.connections == {READER: READER_CONNECTION, OTHER: OTHER_CONNECTION}
    assert store.calls == [("upsert_connection", READER, "enc(new)", "new")]


async def test_update_refresh_token_changes_only_the_ciphertext_of_that_user() -> None:
    store = two_connections()

    await store.update_refresh_token(READER, "enc(refresh-2)")

    assert store.connections == {
        READER: SpotifyConnection(refresh_token_encrypted="enc(refresh-2)", scope="scope-old"),
        OTHER: OTHER_CONNECTION,
    }
    assert store.calls == [("update_refresh_token", READER, "enc(refresh-2)")]


async def test_update_refresh_token_without_a_connection_changes_nothing() -> None:
    store = two_connections()

    await store.update_refresh_token(NEWCOMER, "enc(refresh-2)")

    assert store.connections == {READER: READER_CONNECTION, OTHER: OTHER_CONNECTION}
    assert store.calls == [("update_refresh_token", NEWCOMER, "enc(refresh-2)")]


async def test_delete_removes_only_that_user_and_does_not_fail_without_one() -> None:
    store = two_connections()

    await store.delete_connection(READER)
    await store.delete_connection(READER)
    await store.delete_connection(NEWCOMER)

    assert store.connections == {OTHER: OTHER_CONNECTION}
    assert store.calls == [
        ("delete_connection", READER),
        ("delete_connection", READER),
        ("delete_connection", NEWCOMER),
    ]


# --- spotify_fakes ----------------------------------------------------------------------


def test_spotify_fakes_bundles_the_three_fakes_in_the_normal_state() -> None:
    fakes = spotify_fakes()

    assert isinstance(fakes, SpotifyFakes)
    assert [field.name for field in fields(SpotifyFakes)] == [
        "provider",
        "cipher",
        "store",
        "calls",
    ]
    assert isinstance(fakes.provider, FakeSpotifyProvider)
    assert isinstance(fakes.cipher, FakeTokenCipher)
    assert isinstance(fakes.store, FakeSpotifyConnectionStore)
    assert fakes.store.connections == {}
    assert fakes.calls == []
    # 세 가짜가 같은 목록에 남긴다.
    assert fakes.provider.calls is fakes.calls
    assert fakes.cipher.calls is fakes.calls
    assert fakes.store.calls is fakes.calls


def test_spotify_fakes_puts_the_given_connections_in_the_store() -> None:
    fakes = spotify_fakes({READER: READER_CONNECTION})

    assert fakes.store.connections == {READER: READER_CONNECTION}


def test_each_call_of_spotify_fakes_has_its_own_record() -> None:
    first = spotify_fakes()
    second = spotify_fakes()

    first.cipher.encrypt("x")

    assert first.calls == [("encrypt", "x")]
    assert second.calls == []


async def test_spotify_fakes_records_the_calls_across_fakes_in_order() -> None:
    fakes = spotify_fakes({READER: READER_CONNECTION})

    tokens = await fakes.provider.exchange_code("code-1")
    assert await fakes.provider.is_registered(tokens.access_token)
    encrypted = fakes.cipher.encrypt(tokens.refresh_token)
    await fakes.store.upsert_connection(
        READER, refresh_token_encrypted=encrypted, scope=tokens.scope
    )
    connection = await fakes.store.lock_connection(READER)
    assert connection is not None
    plaintext = fakes.cipher.decrypt(connection.refresh_token_encrypted)
    await fakes.provider.refresh_access_token(plaintext)

    assert fakes.calls == [
        ("exchange_code", "code-1"),
        ("is_registered", "access-1"),
        ("encrypt", "refresh-1"),
        ("upsert_connection", READER, "enc(refresh-1)", "streaming user-read-email"),
        ("lock_connection", READER),
        ("decrypt", "enc(refresh-1)"),
        ("refresh_access_token", "refresh-1"),
    ]
    assert fakes.store.connections == {
        READER: SpotifyConnection(
            refresh_token_encrypted="enc(refresh-1)", scope="streaming user-read-email"
        )
    }


def test_function_names_do_not_overlap_across_the_three_fakes() -> None:
    # 기능의 이름이 겹치면 한 목록에서 어느 가짜가 불렸는지 가를 수 없다.
    def names(fake: type) -> set[str]:
        return {
            name
            for name, value in vars(fake).items()
            if callable(value) and not name.startswith("_")
        }

    provider = names(FakeSpotifyProvider)
    cipher = names(FakeTokenCipher)
    store = names(FakeSpotifyConnectionStore)

    assert provider == {
        "ensure_configured",
        "authorization_url",
        "exchange_code",
        "is_registered",
        "refresh_access_token",
    }
    assert cipher == {"encrypt", "decrypt"}
    assert store == {
        "lock_connection",
        "upsert_connection",
        "update_refresh_token",
        "delete_connection",
    }
    assert provider.isdisjoint(cipher)
    assert provider.isdisjoint(store)
    assert cipher.isdisjoint(store)
