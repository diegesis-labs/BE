"""쿠키를 심는 Set-Cookie의 값을 만드는 함수. Google 로그인과 Spotify 연결이 함께 쓴다(E6 S6.8).

쿠키 헤더를 만드는 함수는 app/ 전체에 이것 하나다. 그래서 두 기능의 쿠키는 속성의 순서와 표기가
같다. 속성은 docs/API.md 4.2절과 4.13절의 예시와 같은 표기로 적는다(ADR-027, ADR-030).

이 모듈은 설정을 읽지 않는다. Secure를 붙일지는 부르는 쪽이 settings.cookie_secure로 넘긴다.
"""


def set_cookie_header(name: str, value: str, *, path: str, max_age: int, secure: bool) -> str:
    """쿠키를 심는 Set-Cookie의 값. 속성은 docs/API.md 4.2절의 예시와 같은 표기로 적는다.

    Secure는 FRONTEND_URL의 스킴으로만 정한다(settings.cookie_secure, ADR-027). 쿠키 이름에
    `__Host-` 접두사는 붙이지 않는다(ADR-027이 받아들인 위험).
    """
    attributes = [f"{name}={value}", "HttpOnly", "SameSite=Lax", f"Path={path}"]
    attributes.append(f"Max-Age={max_age}")
    if secure:
        attributes.append("Secure")
    return "; ".join(attributes)
