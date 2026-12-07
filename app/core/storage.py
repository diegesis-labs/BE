"""음원 저장소(ObjectStorage 포트)를 앱에 넣고 꺼내는 곳(docs/ARCHITECTURE.md 8절, ADR-066).

음원 저장소는 바깥 세계와 닿는 어댑터이므로 app/main.py의 create_app()이 넣는다. 이 모듈이 지키는
것은 다음과 같다.

- 어댑터와 기능 폴더를 import하지 않는다(ADR-029). 무엇을 넣을지는 create_app()이 정한다. 테스트는
  set_object_storage_factory에 가짜를 만드는 함수를 넣거나 app.dependency_overrides로 바꾼다.
- set_object_storage_factory는 설정을 읽지 않는다. create_app()은 DATABASE_URL 없이도 불려야 하기
  때문이다(tests/test_main.py). 설정은 처음 요청을 받았을 때 읽는다.
- 음원 저장소는 앱마다 처음 불릴 때 한 번만 만들어 그 앱에 담아 두고, 요청 사이에 함께 쓴다. 음원
  저장소의 클라이언트는 만드는 데 시간이 걸리고 요청 사이에 함께 써도 되는 객체이기 때문이다. 다른
  앱이 만든 것을 쓰지 않는다.
"""

import threading
from collections.abc import Callable

from fastapi import FastAPI, Request

from app.core.config import Settings, get_settings
from app.core.ports import ObjectStorage

ObjectStorageFactory = Callable[[Settings], ObjectStorage]
_OBJECT_STORAGE_FACTORY = "object_storage_factory"
_OBJECT_STORAGE = "object_storage"
# FastAPI는 동기 의존성을 스레드에서 돌리므로, 처음 요청 여럿이 get_object_storage를 동시에 부를
# 수 있다. 그래도 한 번만 만들도록, 담아 둔 것을 보고 만드는 일을 이 잠금 안에서 한다. 만드는 일은
# 앱마다 한 번뿐이므로 모든 앱이 잠금 하나를 함께 써도 된다.
_LOCK = threading.Lock()


def set_object_storage_factory(app: FastAPI, factory: ObjectStorageFactory) -> None:
    """그 앱이 쓸 음원 저장소를 설정으로 만드는 함수를 넣어 둔다. create_app()이 부른다.

    음원 저장소 자체가 아니라 만드는 함수를 넣는 이유는, create_app()이 설정을 읽지 않아야 하기
    때문이다. 함수를 바꿔 넣으면 앞의 함수로 만들어 담아 둔 저장소는 버리고, 다음에 불릴 때 새
    함수로 만든다.
    """
    with _LOCK:
        setattr(app.state, _OBJECT_STORAGE_FACTORY, factory)
        setattr(app.state, _OBJECT_STORAGE, None)


def get_object_storage(request: Request) -> ObjectStorage:
    """요청을 받은 앱의 음원 저장소. FastAPI 의존성이다.

    그 앱에서 처음 불릴 때 넣어 둔 함수에 설정을 넘겨 한 번 만들어 앱에 담아 두고, 다음부터는 같은
    객체를 돌려준다. 조립되지 않은 앱이면 바로 실패한다. 조용히 다른 것을 쓰면 어느 저장소를
    보았는지 알 수 없기 때문이다.
    """
    state = request.app.state
    storage: ObjectStorage | None = getattr(state, _OBJECT_STORAGE, None)
    if storage is not None:
        return storage
    with _LOCK:
        storage = getattr(state, _OBJECT_STORAGE, None)
        if storage is None:
            factory: ObjectStorageFactory | None = getattr(state, _OBJECT_STORAGE_FACTORY, None)
            if factory is None:
                raise RuntimeError(
                    "음원 저장소를 만들 것이 없다. "
                    "create_app()처럼 set_object_storage_factory를 불러라."
                )
            storage = factory(get_settings())
            setattr(state, _OBJECT_STORAGE, storage)
        return storage
