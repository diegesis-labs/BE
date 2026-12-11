"""`scripts/spotify_check.py`의 설정 검사와 `main`의 테스트 (TC-6.9.2, ADR-074, E6 S6.9).

Spotify는 돌아올 주소의 호스트로 `localhost`를 받지 않는다(ADR-074). 그래서 스크립트는
`FRONTEND_URL`을 `scripts/login_check.py`의 `resolve_settings`로 정한 뒤, 그 값이
`http://127.0.0.1:포트`의 꼴이 아니면 대역 서버를 띄우기 전에 멈추고 고치는 방법을 알린다.

`main`의 테스트는 설정을 임시 폴더의 `.env.local`에서 읽게 하고 세 값의 환경변수를 지운다
(tests/infra/test_login_check_main.py와 같은 방법). 개발자의 `.env.local`과 환경변수가 결과를 바꾸지
않게 하기 위해서다. 대역 서버를 만드는 자리, 포트를 확인하는 자리, Ctrl+C를 기다리는 자리는
monkeypatch로 가짜로 바꾼다. 테스트는 고정 포트(5173, 8080)에 아무것도 띄우지 않는다.
"""

import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

import pytest

from scripts import login_check, spotify_check
from scripts.login_check import COMPOSE_UP, CheckSettings
from scripts.spotify_check import main, spotify_check_settings

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPT = REPO_ROOT / "scripts" / "spotify_check.py"

SPOTIFY_FRONTEND_URL = "http://127.0.0.1:5173"
FRONTEND_NAMES = ("FRONTEND_URL", "API_PORT", "DB_PORT")
# `.env.local`에 넣어 두는 Spotify의 값. 스크립트는 이 값을 읽어 쓰거나 출력하지 않는다.
SPOTIFY_SECRET_VALUE = "SPOTIFYSECRETw9e4Rt6"


def assert_tells_how_to_fix(message: str) -> None:
    """`127.0.0.1`로 바꾸는 방법: `.env.local`의 값, 서버를 다시 띄우는 명령, 브라우저의 주소."""
    assert SPOTIFY_FRONTEND_URL in message
    assert ".env.local" in message
    assert COMPOSE_UP in message


class TestSettings:
    """TC-6.9.2. `FRONTEND_URL`이 `http://127.0.0.1:포트`의 꼴이 아니면 `ValueError`다."""

    @pytest.mark.parametrize(
        "frontend_url",
        [
            "http://localhost:5173",
            "https://127.0.0.1:5173",
            "http://127.0.0.1",
            "http://LOCALHOST:5173",
        ],
    )
    def test_frontend_url_other_than_loopback_ip_is_refused(self, frontend_url: str) -> None:
        with pytest.raises(ValueError) as caught:
            spotify_check_settings({"FRONTEND_URL": frontend_url}, {})

        assert_tells_how_to_fix(str(caught.value))

    def test_missing_frontend_url_falls_back_to_localhost_and_is_refused(self) -> None:
        # 값이 없으면 compose의 기본값(http://localhost:5173)이 되고, 그 값은 막는다.
        with pytest.raises(ValueError) as caught:
            spotify_check_settings({}, {})

        assert_tells_how_to_fix(str(caught.value))

    def test_loopback_ip_passes(self) -> None:
        settings = spotify_check_settings({"FRONTEND_URL": SPOTIFY_FRONTEND_URL}, {})

        assert settings == CheckSettings.local(
            frontend_url=SPOTIFY_FRONTEND_URL, api_port=8080, db_port=5432
        )
        assert settings.frontend_url == SPOTIFY_FRONTEND_URL
        assert (settings.frontend_host, settings.frontend_port) == ("127.0.0.1", 5173)

    def test_values_are_read_like_the_login_check(self) -> None:
        # 환경변수가 있으면 그것을, 없으면 .env.local을 쓴다(resolve_settings).
        dotenv = {"FRONTEND_URL": "http://127.0.0.1:5199", "API_PORT": "18080"}

        from_dotenv = spotify_check_settings({}, dotenv)
        from_environ = spotify_check_settings({"FRONTEND_URL": "http://127.0.0.1:5288"}, dotenv)

        assert from_dotenv == login_check.resolve_settings({}, dotenv)
        assert (from_dotenv.frontend_url, from_dotenv.backend_url) == (
            "http://127.0.0.1:5199",
            "http://localhost:18080",
        )
        assert from_environ.frontend_url == "http://127.0.0.1:5288"

    def test_dotenv_localhost_is_refused_even_with_other_values(self) -> None:
        with pytest.raises(ValueError) as caught:
            spotify_check_settings(
                {}, {"FRONTEND_URL": "http://localhost:5173", "API_PORT": "18080"}
            )

        assert_tells_how_to_fix(str(caught.value))

    def test_bad_port_is_refused(self) -> None:
        with pytest.raises(ValueError):
            spotify_check_settings({"FRONTEND_URL": SPOTIFY_FRONTEND_URL, "API_PORT": "x"}, {})

    def test_dotenv_is_the_one_the_login_check_reads(self) -> None:
        # 이 스크립트가 든 체크아웃(worktree)의 최상위 폴더의 .env.local이다.
        assert spotify_check.DOTENV_PATH == login_check.DOTENV_PATH
        assert spotify_check.DOTENV_PATH == REPO_ROOT / ".env.local"


@dataclass
class Fakes:
    """가짜 함수가 돌려줄 것과 불린 기록."""

    port_busy: bool = False
    port_calls: list[tuple[str, int]] = field(default_factory=list)
    made: list[CheckSettings] = field(default_factory=list)
    events: list[str] = field(default_factory=list)


class FakeStandIn:
    def __init__(self, fakes: Fakes) -> None:
        self._fakes = fakes

    def start(self) -> None:
        self._fakes.events.append("start")

    def stop(self) -> None:
        self._fakes.events.append("stop")


def write_dotenv(path: Path, frontend_url: str) -> None:
    path.write_text(
        f"FRONTEND_URL={frontend_url}\nAPI_PORT=18080\nDB_PORT=15432\n"
        f"SPOTIFY_CLIENT_SECRET={SPOTIFY_SECRET_VALUE}\n"
        f"SPOTIFY_TOKEN_ENCRYPTION_KEY={SPOTIFY_SECRET_VALUE}\n",
        encoding="utf-8",
    )


@pytest.fixture
def dotenv(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """`main`이 읽는 `.env.local`. 세 값의 환경변수는 지워서 이 파일의 값이 쓰이게 한다."""
    path = tmp_path / ".env.local"
    monkeypatch.setattr(spotify_check, "DOTENV_PATH", path)
    for name in (*FRONTEND_NAMES, "SPOTIFY_CLIENT_SECRET", "SPOTIFY_TOKEN_ENCRYPTION_KEY"):
        monkeypatch.delenv(name, raising=False)
    return path


@pytest.fixture
def fakes(monkeypatch: pytest.MonkeyPatch, dotenv: Path) -> Fakes:
    fakes = Fakes()

    def fake_port_in_use(host: str, port: int) -> bool:
        fakes.port_calls.append((host, port))
        return fakes.port_busy

    def fake_make_stand_in(settings: CheckSettings, **kwargs: object) -> FakeStandIn:
        assert kwargs == {}, "main은 FRONTEND_URL의 포트에 띄운다"
        fakes.made.append(settings)
        return FakeStandIn(fakes)

    def fake_wait() -> None:
        fakes.events.append("wait")
        raise KeyboardInterrupt

    def refuse_frontend_stand_in(**kwargs: object) -> None:
        raise AssertionError("main이 make_stand_in을 거치지 않고 대역 서버를 만들었다")

    monkeypatch.setattr(spotify_check, "port_in_use", fake_port_in_use)
    monkeypatch.setattr(spotify_check, "make_stand_in", fake_make_stand_in)
    monkeypatch.setattr(spotify_check, "wait_for_interrupt", fake_wait)
    monkeypatch.setattr(spotify_check, "FrontendStandIn", refuse_frontend_stand_in)
    return fakes


def refuse_stand_in(monkeypatch: pytest.MonkeyPatch) -> None:
    """대역 서버를 만드는 자리를 불리면 실패하는 가짜로 바꾼다."""

    def refuse(*args: object, **kwargs: object) -> None:
        raise AssertionError("대역 서버를 만들었다")

    monkeypatch.setattr(spotify_check, "make_stand_in", refuse)
    monkeypatch.setattr(spotify_check, "FrontendStandIn", refuse)


class TestMain:
    """`main`은 설정이 맞지 않거나 포트가 쓰이고 있으면 대역 서버를 띄우지 않고 3으로 끝난다."""

    @pytest.mark.parametrize("frontend_url", ["http://localhost:5173", "https://127.0.0.1:5173"])
    def test_frontend_url_other_than_loopback_ip_stops_before_the_stand_in(
        self,
        frontend_url: str,
        fakes: Fakes,
        dotenv: Path,
        monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        write_dotenv(dotenv, frontend_url)
        refuse_stand_in(monkeypatch)

        code = main([])

        out, err = capsys.readouterr()
        assert code == 3
        assert_tells_how_to_fix(err)
        assert "127.0.0.1" in err
        assert fakes.port_calls == []
        assert fakes.events == []
        assert SPOTIFY_SECRET_VALUE not in out + err

    def test_missing_dotenv_stops_with_localhost(
        self,
        fakes: Fakes,
        monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        refuse_stand_in(monkeypatch)

        code = main([])

        assert code == 3
        assert_tells_how_to_fix(capsys.readouterr().err)

    def test_busy_port_stops_before_the_stand_in(
        self,
        fakes: Fakes,
        dotenv: Path,
        monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        write_dotenv(dotenv, "http://127.0.0.1:5199")
        fakes.port_busy = True
        refuse_stand_in(monkeypatch)

        code = main([])

        out, err = capsys.readouterr()
        assert code == 3
        assert fakes.port_calls == [("127.0.0.1", 5199)]
        assert "5199" in err
        assert "개발 서버" in err
        assert SPOTIFY_SECRET_VALUE not in out + err

    def test_stand_in_runs_until_ctrl_c(
        self, fakes: Fakes, dotenv: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        write_dotenv(dotenv, "http://127.0.0.1:5199")

        code = main([])

        out, err = capsys.readouterr()
        assert code == 0
        assert fakes.port_calls == [("127.0.0.1", 5199)]
        assert [settings.frontend_url for settings in fakes.made] == ["http://127.0.0.1:5199"]
        assert fakes.made[0].backend_url == "http://localhost:18080"
        # 띄우고, Ctrl+C를 기다리고, 내린다.
        assert fakes.events == ["start", "wait", "stop"]
        assert "http://127.0.0.1:5199/" in out
        assert "localhost" in out  # localhost로 열지 않는다는 안내
        assert "Ctrl+C" in out
        assert SPOTIFY_SECRET_VALUE not in out + err

    def test_unknown_argument_is_refused(self, fakes: Fakes) -> None:
        with pytest.raises(SystemExit) as caught:
            main(["--prod"])

        assert caught.value.code == 2
        assert fakes.events == []


class TestRunnable:
    """`uv run python scripts/spotify_check.py`와 `python -m scripts.spotify_check`로 실행된다."""

    @pytest.mark.parametrize(
        "command",
        [[str(SCRIPT), "--help"], ["-m", "scripts.spotify_check", "--help"]],
    )
    def test_help_runs(self, command: list[str]) -> None:
        result = subprocess.run(
            [sys.executable, *command],
            cwd=REPO_ROOT,
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )

        assert result.returncode == 0, result.stderr
        assert "spotify_check" in result.stdout or "usage" in result.stdout
