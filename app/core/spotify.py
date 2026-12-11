"""Spotify 연결의 두 어댑터 포트(SpotifyProvider, TokenCipher)를 앱에 넣고 꺼내는 곳.

docs/ARCHITECTURE.md 8절, ADR-029, ADR-073. 음원 저장소를 넣고 꺼내는 app/core/storage.py와 같은
방식이다. 이 모듈이 지키는 것은 다음과 같다.

- 어댑터와 기능 폴더(app/spotify/ 포함)를 import하지 않는다(ADR-029). 무엇을 넣을지는
  create_app()이 정한다. 테스트는 set_…_factory에 가짜를 만드는 함수를 넣거나
  app.dependency_overrides로 바꾼다.
- 두 set_…_factory는 설정을 읽지 않는다. create_app()은 DATABASE_URL 없이도 불려야 하기 때문이다
  (tests/test_main.py). 설정은 처음 요청을 받았을 때 읽는다.
- 두 포트의 구현체는 앱마다 처음 불릴 때 한 번만 만들어 그 앱에 담아 두고, 요청 사이에 함께 쓴다.
  다른 앱이 만든 것을 쓰지 않는다.
- 두 포트는 따로 넣고 따로 담아 둔다. 한쪽의 함수만 넣은 앱에서 다른 쪽을 꺼내면 실패한다.
- Spotify 연결의 저장소(SpotifyConnectionStore)는 여기에서 넣고 꺼내지 않는다. 저장소는 기능
  폴더의 의존성 함수가 요청의 데이터베이스 세션으로 만든다(ADR-033).
"""

import threading
from collections.abc import Callable
from typing import Any

from fastapi import FastAPI, Request

from app.core.config import Settings, get_settings
from app.core.ports import SpotifyProvider, TokenCipher

SpotifyProviderFactory = Callable[[Settings], SpotifyProvider]
TokenCipherFactory = Callable[[Settings], TokenCipher]

# 앱의 state에 담는 자리의 이름. 두 포트는 만드는 함수의 자리와 만든 객체의 자리를 따로 가진다.
_SPOTIFY_PROVIDER_FACTORY = "spotify_provider_factory"
_SPOTIFY_PROVIDER = "spotify_provider"
_TOKEN_CIPHER_FACTORY = "token_cipher_factory"
_TOKEN_CIPHER = "token_cipher"
# FastAPI는 동기 의존성을 스레드에서 돌리므로, 처음 요청 여럿이 get_…을 동시에 부를 수 있다. 그래도
# 한 번만 만들도록, 담아 둔 것을 보고 만드는 일을 이 잠금 안에서 한다. 만드는 일은 앱과 포트마다
# 한 번뿐이므로 모든 앱과 두 포트가 잠금 하나를 함께 써도 된다.
_LOCK = threading.Lock()


def set_spotify_provider_factory(app: FastAPI, factory: SpotifyProviderFactory) -> None:
    """그 앱이 쓸 SpotifyProvider를 설정으로 만드는 함수를 넣어 둔다. create_app()이 부른다.

    함수를 바꿔 넣으면 앞의 함수로 만들어 담아 둔 객체는 버리고, 다음에 불릴 때 새 함수로 만든다.
    TokenCipher의 자리는 건드리지 않는다.
    """
    _set_factory(app, _SPOTIFY_PROVIDER_FACTORY, _SPOTIFY_PROVIDER, factory)


def get_spotify_provider(request: Request) -> SpotifyProvider:
    """요청을 받은 앱의 SpotifyProvider. FastAPI 의존성이다.

    그 앱에서 처음 불릴 때 넣어 둔 함수에 설정을 넘겨 한 번 만들어 앱에 담아 두고, 다음부터는 같은
    객체를 돌려준다. 넣어 둔 함수가 없으면 바로 실패한다. 조용히 다른 것을 쓰면 어느 구현체를
    보았는지 알 수 없기 때문이다.
    """
    return _made_once(
        request,
        factory_slot=_SPOTIFY_PROVIDER_FACTORY,
        made_slot=_SPOTIFY_PROVIDER,
        port="SpotifyProvider",
        setter="set_spotify_provider_factory",
    )


def set_token_cipher_factory(app: FastAPI, factory: TokenCipherFactory) -> None:
    """그 앱이 쓸 TokenCipher를 설정으로 만드는 함수를 넣어 둔다. create_app()이 부른다.

    함수를 바꿔 넣으면 앞의 함수로 만들어 담아 둔 객체는 버리고, 다음에 불릴 때 새 함수로 만든다.
    SpotifyProvider의 자리는 건드리지 않는다.
    """
    _set_factory(app, _TOKEN_CIPHER_FACTORY, _TOKEN_CIPHER, factory)


def get_token_cipher(request: Request) -> TokenCipher:
    """요청을 받은 앱의 TokenCipher. FastAPI 의존성이다.

    그 앱에서 처음 불릴 때 넣어 둔 함수에 설정을 넘겨 한 번 만들어 앱에 담아 두고, 다음부터는 같은
    객체를 돌려준다. 넣어 둔 함수가 없으면 바로 실패한다.
    """
    return _made_once(
        request,
        factory_slot=_TOKEN_CIPHER_FACTORY,
        made_slot=_TOKEN_CIPHER,
        port="TokenCipher",
        setter="set_token_cipher_factory",
    )


def _set_factory(app: FastAPI, factory_slot: str, made_slot: str, factory: object) -> None:
    """만드는 함수를 그 자리에 넣고, 앞의 함수로 만들어 담아 둔 객체를 버린다."""
    with _LOCK:
        setattr(app.state, factory_slot, factory)
        setattr(app.state, made_slot, None)


def _made_once(
    request: Request, *, factory_slot: str, made_slot: str, port: str, setter: str
) -> Any:
    """요청을 받은 앱의 made_slot에 담아 둔 객체. 없으면 factory_slot의 함수로 한 번 만들어 담는다.

    돌려주는 타입은 부르는 get_…이 정한다. 그 자리에 넣을 수 있는 함수의 타입을 set_…_factory가
    정하기 때문이다. 함수가 없으면 어느 setter를 불러야 하는지 알리는 RuntimeError로 실패한다.
    """
    state = request.app.state
    made = getattr(state, made_slot, None)
    if made is not None:
        return made
    with _LOCK:
        made = getattr(state, made_slot, None)
        if made is None:
            factory = getattr(state, factory_slot, None)
            if factory is None:
                raise RuntimeError(f"{port}를 만들 것이 없다. create_app()처럼 {setter}를 불러라.")
            made = factory(get_settings())
            setattr(state, made_slot, made)
        return made
