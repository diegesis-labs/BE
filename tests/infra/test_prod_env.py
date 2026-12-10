"""`scripts/prod_env.py`의 테스트 (E2 S2.2, TC-2.2.1부터 TC-2.2.5, E5의 TC-5.2.11, 그리고 E6의
TC-6.6.1의 `prod_env.py` 부분).

- TC-2.2.1: `.env.prod`가 틀리면 틀린 키의 이름을 알리고 2로 끝나며, 실행기를 한 번도 부르지 않는다.
  설정 클래스의 확인은 `.env.prod`의 값만 보고, 환경변수와 작업 폴더의 `.env.local`은 보지 않는다.
- TC-2.2.2: 시크릿이 없으면 키마다 만들고, 값은 `versions add`의 표준 입력으로만 넘긴다. 명령의
  인자와 스크립트의 출력에 비밀값이 없다.
- TC-2.2.3: 최신 버전의 값이 같은 시크릿에는 새 버전을 올리지 않고, 다른 시크릿에만 올린다. 모든
  시크릿에 런타임 서비스 계정의 읽기 권한을 준다.
- TC-2.2.4: 서비스와 Job에 똑같은 `--set-secrets` 목록(숫자 버전, `latest`가 아님)을 걸고, 이미지는
  바꾸지 않는다.
- TC-2.2.5: 서비스와 Job이 없으면 `--image`의 이미지와 정해진 설정으로 만든다. `--image`가 없거나
  `sha-<40자리>` 꼴이 아니면 아무것도 바꾸지 않고 0이 아닌 코드로 끝난다.

그리고 조회가 실패했을 때 "없음"으로 읽지 않는 것, 바꾸는 명령이 실패했을 때 알리고 멈추는 것,
다시 돌리면 이어서 끝까지 반영되는 것도 확인한다. 1차 리뷰에서 더한 것: 갱신한 서비스의 새 리비전이
트래픽을 받지 않으면 알리고 1로 끝나는 것(COR-1), 서비스를 인증 없이 부를 수 있는 권한을 언제나 거는
것(COR-3), 있는 서비스와 Job에도 정해진 설정을 다시 거는 것(BEH-1), 비밀번호의 인코딩하지 않은 `/`와
`@`를 거절하는 것(SEC-4). 2차 리뷰에서 더한 것: 새 리비전이 트래픽을 나눠 받거나 서비스의 상태를
읽거나 조회하지 못하면 반영했다고 하지 않는 것(TST-1), 비밀번호에 인코딩하지 않은 `@`와 `/`가 함께
든 주소를 거절하는 것(SEC-1). 1차 리뷰의 사람 판단(BEH-2 A): 서비스가 없는 처음 배포에서는
반영할 이미지로 마이그레이션 Job을 먼저 실행하고, 성공한 뒤에야 서비스를 만드는 것.

- TC-5.2.11: `R2_`로 시작하는 네 값 가운데 하나라도 없거나 비어 있으면 그 키의 이름을 알리고 2로
  끝나며, 실행기를 한 번도 부르지 않는다. 네 값은 설정 클래스에서 필수가 아니지만 운영에는 있어야
  한다(ADR-064).
- TC-6.6.1: `SPOTIFY_`로 시작하는 세 값 가운데 하나라도 없거나 비어 있으면, 또는
  `SPOTIFY_TOKEN_ENCRYPTION_KEY`가 Fernet의 키가 아니면, 그 키의 이름만 알리고 2로 끝나며 실행기를
  한 번도 부르지 않는다. 값은 출력하지 않는다. 세 값은 설정 클래스에서 필수가 아니지만 운영에는
  있어야 하고, 암호화 키는 서버의 Fernet이 받는 키여야 한다(ADR-073). 세 값이 모두 맞으면 끝까지
  반영한다.

실제 gcloud는 부르지 않는다. `FakeGcloud`가 받은 명령의 인자와 표준 입력을 순서대로 기록하고,
들고 있는 상태(시크릿마다 버전의 값, 서비스와 Job이 있는지)대로 응답한다. 바꾸는 명령은 gcloud의
동사로 가린다. 명령의 인자는 `--이름=값` 꼴로 받는다고 보고 읽는다.

`.env.prod`는 `tmp_path`에 만들어 `--env-file`로 넘기고, 작업 폴더는 `tmp_path`의 빈 폴더로 옮긴다.
레포 최상위의 `.env.local`과 `.env.prod`는 읽지 않는다.
"""

import base64
import json
import subprocess
import sys
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest
from cryptography.fernet import Fernet

from scripts import prod_env
from scripts.prod_env import (
    JOB,
    PROJECT,
    REGION,
    RUNTIME_SERVICE_ACCOUNT,
    SECRET_PREFIX,
    SERVICE,
    CommandResult,
    Problem,
    check_values,
    main,
    subprocess_runner,
)
from tests.support.settings import SETTING_ENV_NAMES

DB_PASSWORD = "s3cr3t-db-password"
GOOGLE_SECRET = "s3cr3t-google"
R2_SECRET = "s3cr3t-r2-secret-access-key"
R2_ACCESS_KEY_ID = "test-r2-access-key-id"
SPOTIFY_CLIENT_ID = "0123456789abcdef0123456789abcdef"
SPOTIFY_SECRET = "s3cr3t-spotify-client-secret"
# 암호화 키는 진짜 Fernet의 키여야 검사를 지난다. 이 레포는 공개이므로 키를 글자로 적어 두지 않고,
# 모듈을 읽을 때마다 새로 만든다.
SPOTIFY_ENCRYPTION_KEY = Fernet.generate_key().decode()
SECRET_VALUES = (DB_PASSWORD, GOOGLE_SECRET, R2_SECRET, SPOTIFY_SECRET, SPOTIFY_ENCRYPTION_KEY)
DATABASE_URL = (
    f"postgresql+asyncpg://u:{DB_PASSWORD}@ep-x.ap-southeast-1.aws.neon.tech/neondb?ssl=require"
)
# 운영에 있어야 하는 R2의 네 값(docs/CONFIGURATION.md 4.2절, ADR-064).
# 설정 클래스에서는 필수가 아니다.
R2_VALUES = {
    "R2_ACCOUNT_ID": "0123456789abcdef0123456789abcdef",
    "R2_BUCKET": "diegesis-music",
    "R2_ACCESS_KEY_ID": R2_ACCESS_KEY_ID,
    "R2_SECRET_ACCESS_KEY": R2_SECRET,
}
# 운영에 있어야 하는 Spotify의 세 값(docs/CONFIGURATION.md 4.2절, ADR-073).
# 설정 클래스에서는 필수가 아니다.
SPOTIFY_VALUES = {
    "SPOTIFY_CLIENT_ID": SPOTIFY_CLIENT_ID,
    "SPOTIFY_CLIENT_SECRET": SPOTIFY_SECRET,
    "SPOTIFY_TOKEN_ENCRYPTION_KEY": SPOTIFY_ENCRYPTION_KEY,
}
# testcase.md S2.2의 "올바른 `.env.prod`"에 E5부터 필수인 R2의 네 값과 E6부터 필수인 Spotify의 세
# 값을 더한 것.
VALID = {
    "DATABASE_URL": DATABASE_URL,
    "FRONTEND_URL": "https://localhost:5173",
    "GOOGLE_CLIENT_ID": "id.apps.googleusercontent.com",
    "GOOGLE_CLIENT_SECRET": GOOGLE_SECRET,
    **R2_VALUES,
    **SPOTIFY_VALUES,
}
COMMIT = "0123456789abcdef0123456789abcdef01234567"
# Cloud Run은 Docker Hub의 이미지를 Artifact Registry의 원격 저장소로 받는다(ADR-040).
AR = "asia-southeast1-docker.pkg.dev/diegesis-front/dockerhub"
IMAGE = f"{AR}/x/diegesis-be:sha-{COMMIT}"

MUTATING_VERBS = frozenset(
    {"create", "add", "update", "deploy", "add-iam-policy-binding", "execute", "delete"}
)

# 가짜 실행기가 실패를 흉내 낼 때 돌려주는 값. 표준 출력은 비밀값일 수 있으므로 출력되면 안 된다.
FAILED_STDOUT = "stdout-must-not-be-printed"
FAILED_STDERR = "ERROR: (gcloud) fake failure for the test"


def words(args: Sequence[str]) -> list[str]:
    """`gcloud` 뒤의 인자 가운데 `-`로 시작하지 않는 것(명령의 단어와 위치 인자)."""
    return [arg for arg in args[1:] if not arg.startswith("-")]


def flag(args: Sequence[str], name: str) -> str | None:
    """`--이름=값`의 값. 없으면 None이고, 두 번 이상 있으면 테스트를 실패시킨다."""
    prefix = f"--{name}="
    values = [arg.removeprefix(prefix) for arg in args if arg.startswith(prefix)]
    assert len(values) <= 1, f"--{name}이 두 번 이상 있다: {args}"
    return values[0] if values else None


def is_mutating(args: Sequence[str]) -> bool:
    return any(word in MUTATING_VERBS for word in words(args))


def secret_name(key: str) -> str:
    return SECRET_PREFIX + key


@dataclass
class Call:
    args: tuple[str, ...]
    stdin: str | None


def _ok(stdout: str = "") -> CommandResult:
    return CommandResult(returncode=0, stdout=stdout, stderr="")


def _error(stderr: str) -> CommandResult:
    return CommandResult(returncode=1, stdout="", stderr=stderr)


@dataclass
class FakeGcloud:
    """받은 명령을 기록하고, 들고 있는 상태대로 응답하는 가짜 gcloud.

    `secrets`는 시크릿의 이름에서 버전마다의 값(버전 1부터 차례로)으로 가는 사전이다.
    `disabled`는 비활성(DISABLED)인 버전의 (시크릿의 이름, 번호)다. gcloud처럼 `versions list`는
    `--filter=state=ENABLED`가 있을 때만 그 버전을 빼고, `versions access`는 그 버전을 읽지 못한다.
    서비스는 만들거나 갱신할 때마다 새 리비전이 생기며, `revision`이 준비된 최신 리비전의 번호다.
    트래픽은 최신 리비전으로 가고, `pinned_revision`이 있으면 그 리비전으로 간다(사람이 이전
    리비전으로 트래픽을 옮겨 둔 경우). `split_revision`이 있으면 최신 리비전과 그 리비전이 반씩
    받는다. `services describe`는 `--format=json`에 서비스의 상태를 gcloud처럼 JSON으로 답한다.
    `no_ready_revision`이면 그 상태에 준비된 최신 리비전이 없고, `describe_stdout`이 있으면 상태
    대신 그 출력을 그대로 답한다.
    Job은 만들거나 `--image`로 갱신할 때 `job_image`가 바뀌고, `jobs execute`는 그때의 이미지를
    `executed_images`에 차례로 남긴다.
    `fail_when`이 참을 돌려주는 명령은 상태를 바꾸지 않고 실패한다.
    """

    secrets: dict[str, list[str]] = field(default_factory=dict)
    disabled: set[tuple[str, int]] = field(default_factory=set)
    service_exists: bool = False
    job_exists: bool = False
    revision: int = 1
    pinned_revision: str | None = None
    split_revision: str | None = None
    no_ready_revision: bool = False
    describe_stdout: str | None = None
    job_image: str | None = None
    executed_images: list[str | None] = field(default_factory=list)
    fail_when: Callable[[tuple[str, ...]], bool] | None = None
    calls: list[Call] = field(default_factory=list)

    def __call__(self, args: Sequence[str], *, stdin: str | None = None) -> CommandResult:
        recorded = tuple(args)
        self.calls.append(Call(recorded, stdin))
        assert recorded[0] == "gcloud", f"gcloud가 아닌 명령: {recorded}"
        if self.fail_when is not None and self.fail_when(recorded):
            return CommandResult(returncode=1, stdout=FAILED_STDOUT, stderr=FAILED_STDERR)
        return self._respond(recorded, stdin)

    def _respond(self, args: tuple[str, ...], stdin: str | None) -> CommandResult:
        match words(args):
            case ["run", "services", "list"]:
                return _ok(f"{SERVICE}\n" if self.service_exists else "")
            case ["run", "jobs", "list"]:
                return _ok(f"{JOB}\n" if self.job_exists else "")
            case ["secrets", "list"]:
                return _ok("".join(f"{name}\n" for name in self.secrets))
            case ["secrets", "versions", "list", name]:
                numbers = list(range(len(self.secrets[name]), 0, -1))
                filters = [arg for arg in args if arg.startswith("--filter=")]
                if filters == ["--filter=state=ENABLED"]:
                    numbers = [number for number in numbers if (name, number) not in self.disabled]
                elif filters:
                    raise AssertionError(f"가짜 gcloud가 모르는 필터: {filters}")
                return _ok("".join(f"{number}\n" for number in numbers))
            case ["secrets", "versions", "access", version]:
                name = flag(args, "secret")
                assert name is not None
                if (name, int(version)) in self.disabled:
                    return _error(f"ERROR: version {version} of {name} is in DISABLED state")
                return _ok(self.secrets[name][int(version) - 1])
            case ["secrets", "create", name]:
                if name in self.secrets:
                    return _error(f"ERROR: secret {name} already exists")
                self.secrets[name] = []
                return _ok()
            case ["secrets", "versions", "add", name]:
                if name not in self.secrets:
                    return _error(f"ERROR: secret {name} not found")
                self.secrets[name].append(stdin if stdin is not None else "")
                return _ok(f"{len(self.secrets[name])}\n")
            case ["secrets", "add-iam-policy-binding", name]:
                if name not in self.secrets:
                    return _error(f"ERROR: secret {name} not found")
                return _ok("bindings: []\n")
            case ["run", "services", "update", _]:
                if not self.service_exists:
                    return _error("ERROR: service not found")
                self.revision += 1
                return _ok()
            case ["run", "services", "describe", _]:
                if not self.service_exists:
                    return _error("ERROR: service not found")
                return _ok(self._describe(args))
            case ["run", "services", "add-iam-policy-binding", _]:
                return _ok("bindings: []\n") if self.service_exists else _error("ERROR: not found")
            case ["run", "jobs", "update", _]:
                if not self.job_exists:
                    return _error("ERROR: job not found")
                if (image := flag(args, "image")) is not None:
                    self.job_image = image
                return _ok()
            case ["run", "jobs", "execute", _]:
                if not self.job_exists:
                    return _error("ERROR: job not found")
                self.executed_images.append(self.job_image)
                return _ok()
            case ["run", "deploy", _]:
                self.service_exists = True
                self.revision = 1
                return _ok()
            case ["run", "jobs", "create", _]:
                if self.job_exists:
                    return _error("ERROR: job already exists")
                self.job_exists = True
                self.job_image = flag(args, "image")
                return _ok()
            case _:
                raise AssertionError(f"가짜 gcloud가 모르는 명령: {args}")

    def ready_revision(self) -> str:
        return f"{SERVICE}-{self.revision:05d}"

    def _describe(self, args: tuple[str, ...]) -> str:
        assert flag(args, "format") == "json", args
        if self.describe_stdout is not None:
            return self.describe_stdout
        latest = {"revisionName": self.ready_revision(), "latestRevision": True}
        traffic: list[dict[str, object]]
        if self.pinned_revision:
            traffic = [{"revisionName": self.pinned_revision, "percent": 100}]
        elif self.split_revision:
            traffic = [
                {**latest, "percent": 50},
                {"revisionName": self.split_revision, "percent": 50},
            ]
        else:
            traffic = [{**latest, "percent": 100}]
        status: dict[str, object] = {
            "latestCreatedRevisionName": self.ready_revision(),
            "latestReadyRevisionName": self.ready_revision(),
            "traffic": traffic,
            "url": "https://diegesis-be-abc123-as.a.run.app",
        }
        if self.no_ready_revision:
            del status["latestReadyRevisionName"]
        return json.dumps({"metadata": {"name": SERVICE}, "status": status}, indent=2) + "\n"

    def calls_of(self, *prefix: str) -> list[Call]:
        """명령의 단어가 `prefix`로 시작하는 호출."""
        return [call for call in self.calls if words(call.args)[: len(prefix)] == list(prefix)]

    def mutating(self) -> list[Call]:
        return [call for call in self.calls if is_mutating(call.args)]


def failing_on(*prefix: str) -> Callable[[tuple[str, ...]], bool]:
    return lambda args: words(args)[: len(prefix)] == list(prefix)


def existing_secrets(values: dict[str, str]) -> dict[str, list[str]]:
    """`values`의 값이 최신 버전(버전 1)으로 들어 있는 시크릿들."""
    return {secret_name(key): [value] for key, value in values.items()}


@pytest.fixture(autouse=True)
def isolated(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """작업 폴더를 빈 폴더로 옮기고, 설정 클래스가 읽는 이름의 환경변수를 지운다."""
    work = tmp_path / "work"
    work.mkdir()
    monkeypatch.chdir(work)
    for name in SETTING_ENV_NAMES:
        monkeypatch.delenv(name, raising=False)
    return work


def write_env(tmp_path: Path, values: dict[str, str]) -> Path:
    folder = tmp_path / "prod"
    folder.mkdir(exist_ok=True)
    path = folder / ".env.prod"
    path.write_text("".join(f"{key}={value}\n" for key, value in values.items()), "utf-8")
    return path


def run(env_file: Path, fake: FakeGcloud, *extra: str) -> int:
    return main(["--env-file", str(env_file), *extra], runner=fake)


def output_of(capsys: pytest.CaptureFixture[str]) -> str:
    captured = capsys.readouterr()
    return captured.out + captured.err


def secret_refs(call: Call) -> dict[str, str]:
    """`--set-secrets=K=이름:버전,...`를 키에서 참조로 가는 사전으로 읽는다."""
    value = flag(call.args, "set-secrets")
    assert value is not None, f"--set-secrets가 없다: {call.args}"
    pairs = [item.split("=", 1) for item in value.split(",")]
    refs = {key: ref for key, ref in pairs}
    assert len(refs) == len(pairs), f"같은 키가 두 번 있다: {value}"
    return refs


def only(calls: list[Call]) -> Call:
    assert len(calls) == 1, f"한 번 불려야 한다: {[call.args for call in calls]}"
    return calls[0]


# --- TC-2.2.1: 파일 확인 -----------------------------------------------------------------


def _without(key: str) -> Callable[[dict[str, str]], dict[str, str]]:
    return lambda values: {name: value for name, value in values.items() if name != key}


def _with(key: str, value: str) -> Callable[[dict[str, str]], dict[str, str]]:
    return lambda values: {**values, key: value}


INVALID_FILES = [
    pytest.param(_without("DATABASE_URL"), "DATABASE_URL", id="DATABASE_URL이 없다"),
    pytest.param(_without("FRONTEND_URL"), "FRONTEND_URL", id="FRONTEND_URL이 없다"),
    pytest.param(_without("GOOGLE_CLIENT_ID"), "GOOGLE_CLIENT_ID", id="GOOGLE_CLIENT_ID가 없다"),
    pytest.param(
        _without("GOOGLE_CLIENT_SECRET"), "GOOGLE_CLIENT_SECRET", id="GOOGLE_CLIENT_SECRET이 없다"
    ),
    pytest.param(_with("GOOGLE_CLIENT_ID", ""), "GOOGLE_CLIENT_ID", id="필수 키의 값이 비었다"),
    pytest.param(_with("DATABASE_URL", ""), "DATABASE_URL", id="DATABASE_URL의 값이 비었다"),
    pytest.param(_with("LOG_LEVEL", ""), "LOG_LEVEL", id="필수가 아닌 키의 값이 비었다"),
    pytest.param(_with("PORT", "8080"), "PORT", id="PORT는 Cloud Run이 정한다"),
    pytest.param(_with("K_SERVICE", "diegesis-be"), "K_SERVICE", id="K_로 시작하는 이름"),
    pytest.param(
        _with("CLOUD_RUN_JOB", "diegesis-be-migrate"), "CLOUD_RUN_JOB", id="CLOUD_RUN_으로 시작"
    ),
    pytest.param(
        _with("GOOGLE_CLIENT_SECRT", "typo"), "GOOGLE_CLIENT_SECRT", id="설정 클래스에 없는 키"
    ),
    pytest.param(
        _with("DATABASE_URL", DATABASE_URL.replace("postgresql+asyncpg://", "postgresql://")),
        "DATABASE_URL",
        id="asyncpg가 아닌 스킴",
    ),
    pytest.param(
        _with("DATABASE_URL", DATABASE_URL + "&sslmode=require"), "DATABASE_URL", id="sslmode"
    ),
    pytest.param(
        _with("DATABASE_URL", DATABASE_URL + "&channel_binding=require"),
        "DATABASE_URL",
        id="channel_binding",
    ),
    pytest.param(
        _with("DATABASE_URL", DATABASE_URL.removesuffix("?ssl=require")),
        "DATABASE_URL",
        id="ssl이 없다",
    ),
    pytest.param(
        _with("DATABASE_URL", DATABASE_URL.replace("ssl=require", "ssl=prefer")),
        "DATABASE_URL",
        id="ssl이 require가 아니다",
    ),
    pytest.param(
        _with("DATABASE_URL", DATABASE_URL.replace("@ep-x.", "@ep-x-pooler.")),
        "DATABASE_URL",
        id="연결 풀러의 호스트",
    ),
    pytest.param(
        _with("DATABASE_URL", DATABASE_URL.replace(DB_PASSWORD, "s3cr3t/db-password")),
        "DATABASE_URL",
        id="비밀번호에 인코딩하지 않은 /",
    ),
    pytest.param(
        _with("DATABASE_URL", DATABASE_URL.replace(DB_PASSWORD, "s3cr3t@db-password")),
        "DATABASE_URL",
        id="비밀번호에 인코딩하지 않은 @",
    ),
    pytest.param(
        # 호스트 부분은 /에서 끝나므로 그 안의 @는 하나다. 그러면 비밀번호의 조각(db)을 호스트로
        # 읽는다(2차 리뷰 SEC-1).
        _with("DATABASE_URL", DATABASE_URL.replace(DB_PASSWORD, "s3cr3t@db/password")),
        "DATABASE_URL",
        id="비밀번호에 인코딩하지 않은 @와 /",
    ),
    pytest.param(
        _with("FRONTEND_URL", "http://localhost:5173"), "FRONTEND_URL", id="http의 FRONTEND_URL"
    ),
    pytest.param(
        _with("FRONTEND_URL", "https://localhost:5173/"),
        "FRONTEND_URL",
        id="설정 클래스가 받지 않는 FRONTEND_URL",
    ),
    pytest.param(
        _with("LOGIN_SESSION_TTL_HOURS", "not-a-number-s3cr3t-ttl"),
        "LOGIN_SESSION_TTL_HOURS",
        id="설정 클래스가 받지 않는 정수",
    ),
]


@pytest.mark.parametrize(("change", "bad_key"), INVALID_FILES)
def test_틀린_env_prod는_키의_이름을_알리고_아무것도_부르지_않는다(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    change: Callable[[dict[str, str]], dict[str, str]],
    bad_key: str,
) -> None:
    env_file = write_env(tmp_path, change(VALID))
    fake = FakeGcloud(service_exists=True, job_exists=True)

    assert run(env_file, fake, "--image", IMAGE) == 2

    output = output_of(capsys)
    assert bad_key in output
    assert fake.calls == []
    # 값은 출력하지 않는다. pydantic의 오류 메시지에는 입력값이 들어갈 수 있다.
    for secret in (*SECRET_VALUES, "s3cr3t-ttl", "db-password"):
        assert secret not in output


def test_퍼센트_인코딩한_비밀번호의_주소는_받는다(tmp_path: Path) -> None:
    values = {**VALID, "DATABASE_URL": DATABASE_URL.replace(DB_PASSWORD, "s3cr3t%2Fdb%40password")}
    env_file = write_env(tmp_path, values)
    fake = FakeGcloud(secrets=existing_secrets(values), service_exists=True, job_exists=True)

    assert run(env_file, fake) == 0


def test_틀린_것이_여럿이면_모두_알린다(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    values = {**_without("GOOGLE_CLIENT_ID")(VALID), "FRONTEND_URL": "http://localhost:5173"}
    env_file = write_env(tmp_path, {**values, "K_REVISION": "x"})
    fake = FakeGcloud(service_exists=True, job_exists=True)

    assert run(env_file, fake) == 2

    output = output_of(capsys)
    for key in ("GOOGLE_CLIENT_ID", "FRONTEND_URL", "K_REVISION"):
        assert key in output
    assert fake.calls == []


@pytest.mark.parametrize("source", ["환경변수", "작업 폴더의 .env.local"])
def test_파일에_없는_GOOGLE_CLIENT_SECRET을_다른_곳이_채워도_받지_않는다(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    isolated: Path,
    source: str,
) -> None:
    if source == "환경변수":
        monkeypatch.setenv("GOOGLE_CLIENT_SECRET", GOOGLE_SECRET)
    else:
        (isolated / ".env.local").write_text(f"GOOGLE_CLIENT_SECRET={GOOGLE_SECRET}\n", "utf-8")
    env_file = write_env(tmp_path, _without("GOOGLE_CLIENT_SECRET")(VALID))
    fake = FakeGcloud(service_exists=True, job_exists=True)

    assert run(env_file, fake) == 2

    output = output_of(capsys)
    assert "GOOGLE_CLIENT_SECRET" in output
    assert GOOGLE_SECRET not in output
    assert fake.calls == []


def test_환경변수와_작업_폴더의_env_local은_확인의_결과를_바꾸지_않는다(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, isolated: Path
) -> None:
    # 설정 클래스가 이 값들을 읽으면 올바른 `.env.prod`를 거절하게 된다.
    monkeypatch.setenv("LOGIN_SESSION_TTL_HOURS", "0")
    monkeypatch.setenv("FRONTEND_URL", "https://localhost:5173/")
    (isolated / ".env.local").write_text("LOG_LEVEL=bogus\nDATABASE_URL=\n", "utf-8")
    env_file = write_env(tmp_path, VALID)
    fake = FakeGcloud(secrets=existing_secrets(VALID), service_exists=True, job_exists=True)

    assert run(env_file, fake) == 0


def test_env_prod가_없으면_아무것도_부르지_않는다(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    fake = FakeGcloud(service_exists=True, job_exists=True)

    assert run(tmp_path / "missing" / ".env.prod", fake) == 2

    assert ".env.prod" in output_of(capsys)
    assert fake.calls == []


# --- TC-5.2.11: R2의 네 값 (docs/CONFIGURATION.md 4.2절, ADR-064) ---------------------------


def reported_keys(stderr: str) -> list[str]:
    """틀린 것을 알리는 줄(`  키: 이유`)에서 키의 이름만 차례로 꺼낸다."""
    return [line.split(":", 1)[0].strip() for line in stderr.splitlines() if line.startswith("  ")]


R2_INVALID_FILES = [pytest.param(_without(key), key, id=f"{key}이 없다") for key in R2_VALUES] + [
    pytest.param(_with(key, ""), key, id=f"{key}의 값이 비었다") for key in R2_VALUES
]


@pytest.mark.parametrize(("change", "bad_key"), R2_INVALID_FILES)
def test_R2의_값이_없거나_비었으면_그_키만_알리고_운영을_바꾸지_않는다(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    change: Callable[[dict[str, str]], dict[str, str]],
    bad_key: str,
) -> None:
    env_file = write_env(tmp_path, change(VALID))
    fake = FakeGcloud(secrets=existing_secrets(VALID), service_exists=True, job_exists=True)

    assert run(env_file, fake) == 2

    captured = capsys.readouterr()
    # 틀린 키 하나만 알린다. 맞는 R2의 키나 다른 키를 함께 알리지 않는다.
    assert reported_keys(captured.err) == [bad_key]
    # 운영을 바꾸는 명령을 받지 않았고, 조회하는 명령도 받지 않았다. 확인은 gcloud보다 먼저 한다.
    assert fake.mutating() == []
    assert fake.calls == []
    # 값은 출력하지 않고 이름만 출력한다.
    output = captured.out + captured.err
    for value in (*SECRET_VALUES, R2_ACCESS_KEY_ID, R2_VALUES["R2_ACCOUNT_ID"]):
        assert value not in output


@pytest.mark.parametrize("source", ["환경변수", "작업 폴더의 .env.local"])
def test_파일에_없는_R2_SECRET_ACCESS_KEY를_다른_곳이_채워도_받지_않는다(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    isolated: Path,
    source: str,
) -> None:
    if source == "환경변수":
        monkeypatch.setenv("R2_SECRET_ACCESS_KEY", R2_SECRET)
    else:
        (isolated / ".env.local").write_text(f"R2_SECRET_ACCESS_KEY={R2_SECRET}\n", "utf-8")
    env_file = write_env(tmp_path, _without("R2_SECRET_ACCESS_KEY")(VALID))
    fake = FakeGcloud(service_exists=True, job_exists=True)

    assert run(env_file, fake) == 2

    captured = capsys.readouterr()
    assert reported_keys(captured.err) == ["R2_SECRET_ACCESS_KEY"]
    assert R2_SECRET not in captured.out + captured.err
    assert fake.calls == []


def test_R2의_네_값이_모두_있으면_검사를_통과하고_서비스와_Job에_건다(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    env_file = write_env(tmp_path, VALID)
    fake = FakeGcloud(service_exists=True, job_exists=True)

    assert run(env_file, fake) == 0

    for key, value in R2_VALUES.items():
        add = only(fake.calls_of("secrets", "versions", "add", secret_name(key)))
        assert add.stdin == value
    for call in (
        only(fake.calls_of("run", "services", "update")),
        only(fake.calls_of("run", "jobs", "update")),
    ):
        refs = secret_refs(call)
        for key in R2_VALUES:
            assert refs[key] == f"{secret_name(key)}:1"
    output = output_of(capsys)
    for value in (R2_SECRET, R2_ACCESS_KEY_ID, R2_VALUES["R2_ACCOUNT_ID"]):
        assert value not in output
        assert not [arg for call in fake.calls for arg in call.args if value in arg]


# --- TC-6.6.1: Spotify의 세 값 (docs/CONFIGURATION.md 3.7절, 4.2절, ADR-073) --------------

ENCRYPTION_KEY = "SPOTIFY_TOKEN_ENCRYPTION_KEY"

SPOTIFY_INVALID_FILES = [
    pytest.param(_without(key), key, id=f"{key}이 없다") for key in SPOTIFY_VALUES
] + [pytest.param(_with(key, ""), key, id=f"{key}의 값이 비었다") for key in SPOTIFY_VALUES]


@pytest.mark.parametrize(("change", "bad_key"), SPOTIFY_INVALID_FILES)
def test_Spotify의_값이_없거나_비었으면_그_키만_알리고_운영을_바꾸지_않는다(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    change: Callable[[dict[str, str]], dict[str, str]],
    bad_key: str,
) -> None:
    env_file = write_env(tmp_path, change(VALID))
    fake = FakeGcloud(secrets=existing_secrets(VALID), service_exists=True, job_exists=True)

    assert run(env_file, fake) == 2

    captured = capsys.readouterr()
    # 틀린 키 하나만, 한 번만 알린다. 맞는 Spotify의 키나 다른 키를 함께 알리지 않고, 빈 암호화
    # 키를 "값이 비어 있다"와 "Fernet의 키가 아니다"로 두 번 알리지 않는다.
    assert reported_keys(captured.err) == [bad_key]
    # 운영을 바꾸는 명령도, 조회하는 명령도 받지 않았다. 확인은 gcloud보다 먼저 한다.
    assert fake.calls == []
    # 값은 출력하지 않고 이름만 출력한다.
    output = captured.out + captured.err
    for value in (*SECRET_VALUES, SPOTIFY_CLIENT_ID):
        assert value not in output


def test_빈_암호화_키는_값이_비었다는_문제_하나로만_알린다() -> None:
    assert check_values({**VALID, ENCRYPTION_KEY: ""}) == [
        Problem(ENCRYPTION_KEY, "값이 비어 있다")
    ]
    assert check_values(_without(ENCRYPTION_KEY)(VALID)) == [
        Problem(ENCRYPTION_KEY, "필수 키가 없다")
    ]


# Fernet의 키가 아닌 값. 길이나 글자만 보는 검사로는 걸러지지 않는 값을 함께 둔다.
NOT_FERNET_KEYS = [
    pytest.param("not-a-fernet-key", id="not-a-fernet-key"),
    pytest.param(base64.urlsafe_b64encode(bytes(range(16))).decode(), id="16바이트의 base64url"),
    pytest.param("!" * 44, id="길이만 맞는 값"),
    pytest.param("가나다라" * 11, id="ASCII가 아닌 글자"),
    pytest.param(base64.b64encode(b"\xfb\xff" * 16).decode(), id="표준 base64의 32바이트"),
]


def fernet_error_message(value: str) -> str:
    """`Fernet`이 그 값을 키로 받지 않을 때 올리는 예외의 문구."""
    with pytest.raises(ValueError) as excinfo:
        Fernet(value)
    return str(excinfo.value)


@pytest.mark.parametrize("value", NOT_FERNET_KEYS)
def test_Fernet의_키가_아닌_암호화_키는_그_키만_알리고_운영을_바꾸지_않는다(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], value: str
) -> None:
    env_file = write_env(tmp_path, {**VALID, ENCRYPTION_KEY: value})
    fake = FakeGcloud(secrets=existing_secrets(VALID), service_exists=True, job_exists=True)

    assert run(env_file, fake) == 2

    captured = capsys.readouterr()
    assert reported_keys(captured.err) == [ENCRYPTION_KEY]
    assert fake.calls == []
    # 넘긴 값은 짧아 다른 글자와 우연히 겹칠 수 있으므로 값 전체로 견준다. Fernet의 예외 문구도
    # 옮기지 않는다.
    output = captured.out + captured.err
    for secret in (value, *SECRET_VALUES, SPOTIFY_CLIENT_ID, fernet_error_message(value)):
        assert secret not in output


def test_check_values는_Fernet의_키가_아닌_암호화_키에_값이_없는_문제_하나를_낸다() -> None:
    assert check_values(VALID) == []

    problems = check_values({**VALID, ENCRYPTION_KEY: "not-a-fernet-key"})

    assert [problem.key for problem in problems] == [ENCRYPTION_KEY]
    [problem] = problems
    assert "not-a-fernet-key" not in problem.reason
    assert fernet_error_message("not-a-fernet-key") not in problem.reason


@pytest.mark.parametrize("source", ["환경변수", "작업 폴더의 .env.local"])
def test_파일에_없는_SPOTIFY_CLIENT_SECRET을_다른_곳이_채워도_받지_않는다(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    isolated: Path,
    source: str,
) -> None:
    if source == "환경변수":
        monkeypatch.setenv("SPOTIFY_CLIENT_SECRET", SPOTIFY_SECRET)
    else:
        (isolated / ".env.local").write_text(f"SPOTIFY_CLIENT_SECRET={SPOTIFY_SECRET}\n", "utf-8")
    env_file = write_env(tmp_path, _without("SPOTIFY_CLIENT_SECRET")(VALID))
    fake = FakeGcloud(service_exists=True, job_exists=True)

    assert run(env_file, fake) == 2

    captured = capsys.readouterr()
    assert reported_keys(captured.err) == ["SPOTIFY_CLIENT_SECRET"]
    assert SPOTIFY_SECRET not in captured.out + captured.err
    assert fake.calls == []


def test_Spotify의_세_값이_모두_있으면_검사를_통과하고_서비스와_Job에_건다(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    env_file = write_env(tmp_path, VALID)
    fake = FakeGcloud(service_exists=True, job_exists=True)

    assert run(env_file, fake) == 0

    for key, value in SPOTIFY_VALUES.items():
        add = only(fake.calls_of("secrets", "versions", "add", secret_name(key)))
        assert add.stdin == value
    # 값을 넘기는 곳은 `versions add`의 표준 입력뿐이다.
    for call in fake.calls:
        if words(call.args)[:3] != ["secrets", "versions", "add"]:
            assert call.stdin is None, call.args
    for call in (
        only(fake.calls_of("run", "services", "update")),
        only(fake.calls_of("run", "jobs", "update")),
    ):
        refs = secret_refs(call)
        for key in SPOTIFY_VALUES:
            assert refs[key] == f"{secret_name(key)}:1"
    output = output_of(capsys)
    for value in SPOTIFY_VALUES.values():
        assert value not in output
        assert not [arg for call in fake.calls for arg in call.args if value in arg]


# --- TC-2.2.2: 비밀값은 표준 입력으로만 ---------------------------------------------------


def test_시크릿이_없으면_키마다_만들고_값은_표준_입력으로만_넘긴다(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    env_file = write_env(tmp_path, VALID)
    fake = FakeGcloud(service_exists=True, job_exists=True)

    assert run(env_file, fake) == 0

    for key, value in VALID.items():
        name = secret_name(key)
        create = only(fake.calls_of("secrets", "create", name))
        assert flag(create.args, "replication-policy") == "automatic"
        add = only(fake.calls_of("secrets", "versions", "add", name))
        assert flag(add.args, "data-file") == "-"
        assert add.stdin == value
        assert fake.calls.index(create) < fake.calls.index(add)
    assert fake.secrets == {secret_name(key): [value] for key, value in VALID.items()}

    # 값을 넘기는 곳은 `versions add`의 표준 입력뿐이다.
    for call in fake.calls:
        if words(call.args)[:3] != ["secrets", "versions", "add"]:
            assert call.stdin is None, call.args
        assert flag(call.args, "data-file") in (None, "-")
    output = output_of(capsys)
    for secret in SECRET_VALUES:
        assert not [arg for call in fake.calls for arg in call.args if secret in arg]
        assert secret not in output


# --- TC-2.2.3: 바뀐 값만 새 버전 ----------------------------------------------------------


def test_값이_다른_시크릿에만_새_버전을_올리고_모두에_읽기_권한을_준다(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    env_file = write_env(tmp_path, VALID)
    secrets = existing_secrets(VALID)
    secrets[secret_name("DATABASE_URL")] = ["postgresql+asyncpg://old", DATABASE_URL]
    secrets[secret_name("GOOGLE_CLIENT_SECRET")] = ["old-google-value"]
    fake = FakeGcloud(secrets=secrets, service_exists=True, job_exists=True)

    assert run(env_file, fake) == 0

    adds = fake.calls_of("secrets", "versions", "add")
    assert [words(call.args)[3] for call in adds] == [secret_name("GOOGLE_CLIENT_SECRET")]
    assert adds[0].stdin == GOOGLE_SECRET
    assert fake.calls_of("secrets", "create") == []
    for key in VALID:
        binding = only(fake.calls_of("secrets", "add-iam-policy-binding", secret_name(key)))
        assert flag(binding.args, "member") == f"serviceAccount:{RUNTIME_SERVICE_ACCOUNT}"
        assert flag(binding.args, "role") == "roles/secretmanager.secretAccessor"

    refs = secret_refs(only(fake.calls_of("run", "services", "update")))
    assert refs["DATABASE_URL"] == f"{secret_name('DATABASE_URL')}:2"
    assert refs["GOOGLE_CLIENT_SECRET"] == f"{secret_name('GOOGLE_CLIENT_SECRET')}:2"

    lines = output_of(capsys).splitlines()
    assert any("GOOGLE_CLIENT_SECRET" in line and "새 버전 2" in line for line in lines)
    assert any("DATABASE_URL" in line and "그대로 버전 2" in line for line in lines)


def test_끝의_개행만_다른_값도_다른_값으로_보고_새_버전을_올린다(tmp_path: Path) -> None:
    # 값을 다듬어(strip) 비교하면 끝에 개행이 붙은 옛 값을 그대로 써서, 서버가 그 개행까지 받는다.
    env_file = write_env(tmp_path, VALID)
    secrets = existing_secrets(VALID)
    secrets[secret_name("GOOGLE_CLIENT_ID")] = [VALID["GOOGLE_CLIENT_ID"] + "\n"]
    fake = FakeGcloud(secrets=secrets, service_exists=True, job_exists=True)

    assert run(env_file, fake) == 0

    add = only(fake.calls_of("secrets", "versions", "add"))
    assert words(add.args)[3] == secret_name("GOOGLE_CLIENT_ID")
    assert add.stdin == VALID["GOOGLE_CLIENT_ID"]
    refs = secret_refs(only(fake.calls_of("run", "services", "update")))
    assert refs["GOOGLE_CLIENT_ID"] == f"{secret_name('GOOGLE_CLIENT_ID')}:2"


def test_비활성인_최신_버전은_보지_않고_활성인_최신_버전을_건다(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # 비활성인 버전을 참조로 걸면 Cloud Run이 값을 읽지 못한다.
    env_file = write_env(tmp_path, VALID)
    secrets = existing_secrets(VALID)
    secrets[secret_name("DATABASE_URL")] = [DATABASE_URL, DATABASE_URL]
    fake = FakeGcloud(
        secrets=secrets,
        disabled={(secret_name("DATABASE_URL"), 2)},
        service_exists=True,
        job_exists=True,
    )

    assert run(env_file, fake) == 0

    assert fake.calls_of("secrets", "versions", "add") == []
    refs = secret_refs(only(fake.calls_of("run", "services", "update")))
    assert refs["DATABASE_URL"] == f"{secret_name('DATABASE_URL')}:1"
    lines = output_of(capsys).splitlines()
    assert any("DATABASE_URL" in line and "그대로 버전 1" in line for line in lines)


def test_시크릿은_있는데_버전이_없으면_새로_만들지_않고_버전을_올린다(tmp_path: Path) -> None:
    env_file = write_env(tmp_path, VALID)
    fake = FakeGcloud(
        secrets={secret_name(key): [] for key in VALID}, service_exists=True, job_exists=True
    )

    assert run(env_file, fake) == 0

    assert fake.calls_of("secrets", "create") == []
    assert fake.secrets == existing_secrets(VALID)
    refs = secret_refs(only(fake.calls_of("run", "services", "update")))
    assert refs == {key: f"{secret_name(key)}:1" for key in VALID}


# --- TC-2.2.4: 서비스와 Job에 같은 참조 ---------------------------------------------------


def test_서비스와_Job에_같은_숫자_버전의_참조를_걸고_이미지는_바꾸지_않는다(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    values = {**VALID, "LOG_LEVEL": "INFO"}
    env_file = write_env(tmp_path, values)
    secrets = existing_secrets(VALID)
    secrets[secret_name("FRONTEND_URL")] = ["https://old.example", VALID["FRONTEND_URL"]]
    secrets[secret_name("GOOGLE_CLIENT_ID")] = ["a", "b", VALID["GOOGLE_CLIENT_ID"]]
    secrets[secret_name("GOOGLE_CLIENT_SECRET")] = ["old-google-value"]
    fake = FakeGcloud(secrets=secrets, service_exists=True, job_exists=True)

    assert run(env_file, fake) == 0

    service = only(fake.calls_of("run", "services", "update", SERVICE))
    job = only(fake.calls_of("run", "jobs", "update", JOB))
    assert flag(service.args, "set-secrets") == flag(job.args, "set-secrets")
    expected = {
        "DATABASE_URL": 1,
        "FRONTEND_URL": 2,
        "GOOGLE_CLIENT_ID": 3,
        "GOOGLE_CLIENT_SECRET": 2,
        # R2의 네 값과 Spotify의 세 값은 최신 버전(1)의 값이 같으므로 새 버전을 올리지 않는다.
        **dict.fromkeys(R2_VALUES, 1),
        **dict.fromkeys(SPOTIFY_VALUES, 1),
        "LOG_LEVEL": 1,
    }
    assert secret_refs(service) == {
        key: f"{secret_name(key)}:{number}" for key, number in expected.items()
    }
    for call in fake.calls:
        assert not [arg for arg in call.args if "latest" in arg], call.args
    assert flag(service.args, "image") is None
    assert flag(job.args, "image") is None
    assert fake.calls_of("run", "deploy") == []
    assert fake.calls_of("run", "jobs", "create") == []
    assert fake.calls_of("run", "jobs", "execute") == []

    lines = output_of(capsys).splitlines()
    assert any("서비스" in line and SERVICE in line and "갱신" in line for line in lines)
    assert any("Job" in line and JOB in line and "갱신" in line for line in lines)


def test_둘_다_있으면_image를_받아도_이미지를_바꾸지_않고_알린다(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    env_file = write_env(tmp_path, VALID)
    fake = FakeGcloud(secrets=existing_secrets(VALID), service_exists=True, job_exists=True)

    assert run(env_file, fake, "--image", IMAGE) == 0

    assert not [call for call in fake.calls if flag(call.args, "image") is not None]
    assert fake.calls_of("run", "deploy") == []
    assert fake.calls_of("run", "jobs", "create") == []
    assert "--image" in output_of(capsys)


def test_모든_명령에_프로젝트를_Cloud_Run_명령에는_리전을_붙인다(tmp_path: Path) -> None:
    env_file = write_env(tmp_path, VALID)
    secrets = existing_secrets(VALID)
    secrets[secret_name("GOOGLE_CLIENT_SECRET")] = ["old-google-value"]
    fake = FakeGcloud(secrets=secrets, service_exists=True, job_exists=True)

    assert run(env_file, fake) == 0

    assert fake.calls
    for call in fake.calls:
        assert flag(call.args, "project") == PROJECT, call.args
        if words(call.args)[0] == "run":
            assert flag(call.args, "region") == REGION, call.args


# --- TC-2.2.5: 서비스와 Job을 만들 때 -----------------------------------------------------


def _job_command(call: Call) -> list[str]:
    command = flag(call.args, "command")
    arguments = flag(call.args, "args")
    assert command is not None, call.args
    return command.split(",") + (arguments.split(",") if arguments else [])


def test_서비스와_Job이_없으면_image와_정해진_설정으로_만든다(tmp_path: Path) -> None:
    env_file = write_env(tmp_path, VALID)
    fake = FakeGcloud()

    assert run(env_file, fake, "--image", IMAGE) == 0

    deploy = only(fake.calls_of("run", "deploy", SERVICE)).args
    assert flag(deploy, "image") == IMAGE
    assert flag(deploy, "region") == REGION
    assert flag(deploy, "project") == PROJECT
    assert flag(deploy, "service-account") == RUNTIME_SERVICE_ACCOUNT
    assert flag(deploy, "port") == "8080"
    assert "--allow-unauthenticated" in deploy
    assert flag(deploy, "min-instances") == "0"
    assert flag(deploy, "max-instances") == "3"
    assert flag(deploy, "cpu") == "1"
    assert flag(deploy, "memory") == "512Mi"

    create = only(fake.calls_of("run", "jobs", "create", JOB))
    assert flag(create.args, "image") == IMAGE
    assert flag(create.args, "region") == REGION
    assert flag(create.args, "project") == PROJECT
    assert flag(create.args, "service-account") == RUNTIME_SERVICE_ACCOUNT
    assert _job_command(create) == ["alembic", "upgrade", "head"]
    assert flag(create.args, "max-retries") == "0"
    assert flag(create.args, "task-timeout") == "300s"

    expected = {key: f"{secret_name(key)}:1" for key in VALID}
    assert secret_refs(Call(deploy, None)) == expected
    assert secret_refs(create) == expected
    # 없던 것을 갱신하지 않는다.
    assert fake.calls_of("run", "services", "update") == []
    assert fake.calls_of("run", "jobs", "update") == []


def _first_deploy_order(fake: FakeGcloud) -> tuple[int, int]:
    """처음 배포에서 마이그레이션의 실행과 서비스를 만든 명령의 순번."""
    execute = only(fake.calls_of("run", "jobs", "execute", JOB))
    assert "--wait" in execute.args, execute.args
    return fake.calls.index(execute), fake.calls.index(only(fake.calls_of("run", "deploy")))


def test_처음_배포에서는_반영할_이미지로_마이그레이션을_마친_뒤에_서비스를_만든다(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # 서비스를 먼저 띄우면 마이그레이션 전이나 마이그레이션이 실패한 뒤에 새 코드가 빈 스키마 위에서
    # 돈다(E2의 못 박을 것 5, 1차 리뷰 BEH-2). Job을 만들기만 하고 실행하지 않거나, 서비스를 만든
    # 뒤에 실행하면 이 테스트가 빨개진다.
    env_file = write_env(tmp_path, VALID)
    fake = FakeGcloud()

    assert run(env_file, fake, "--image", IMAGE) == 0

    assert fake.executed_images == [IMAGE]
    executed, deployed = _first_deploy_order(fake)
    assert executed < deployed
    assert "마이그레이션" in output_of(capsys)


def test_Job만_있고_서비스가_없으면_Job을_반영할_이미지로_바꿔_마이그레이션한_뒤_서비스를_만든다(
    tmp_path: Path,
) -> None:
    # 있는 Job의 이미지는 반영할 이미지보다 옛것일 수 있다. 그 이미지로 마이그레이션하면 새 코드가
    # 기대하는 스키마가 아니다.
    env_file = write_env(tmp_path, VALID)
    old_image = f"{AR}/x/diegesis-be:sha-{'f' * 40}"
    fake = FakeGcloud(job_exists=True, job_image=old_image)

    assert run(env_file, fake, "--image", IMAGE) == 0

    job = only(fake.calls_of("run", "jobs", "update", JOB))
    assert flag(job.args, "image") == IMAGE
    assert fake.executed_images == [IMAGE]
    executed, deployed = _first_deploy_order(fake)
    assert fake.calls.index(job) < executed < deployed
    assert fake.calls_of("run", "jobs", "create") == []


def test_처음_배포의_마이그레이션이_실패하면_서비스를_만들지_않고_1로_끝난다(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    env_file = write_env(tmp_path, VALID)
    fake = FakeGcloud(fail_when=failing_on("run", "jobs", "execute"))

    assert run(env_file, fake, "--image", IMAGE) == 1

    assert not fake.service_exists
    assert fake.calls_of("run", "deploy") == []
    assert fake.calls_of("run", "services", "add-iam-policy-binding") == []
    captured = capsys.readouterr()
    assert "execute" in captured.err
    assert FAILED_STDERR in captured.err
    assert "서비스" in captured.err and "만들지 않았다" in captured.err
    assert "반영했다" not in captured.out


def test_서비스가_있으면_마이그레이션을_실행하지_않는다(tmp_path: Path) -> None:
    # 있는 서비스의 이미지를 바꾸는 것은 main의 CI이고, 마이그레이션도 CI의 반영 스크립트가 돌린다.
    env_file = write_env(tmp_path, VALID)
    fake = FakeGcloud(secrets=existing_secrets(VALID), service_exists=True)

    assert run(env_file, fake, "--image", IMAGE) == 0

    assert fake.calls_of("run", "jobs", "execute") == []
    assert only(fake.calls_of("run", "jobs", "create", JOB))


@pytest.mark.parametrize(
    ("service_exists", "job_exists", "missing"),
    [
        pytest.param(False, False, (SERVICE, JOB), id="둘 다 없다"),
        pytest.param(True, False, (JOB,), id="Job이 없다"),
        pytest.param(False, True, (SERVICE,), id="서비스가 없다"),
    ],
)
def test_없는데_image가_없으면_아무것도_바꾸지_않는다(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    service_exists: bool,
    job_exists: bool,
    missing: tuple[str, ...],
) -> None:
    env_file = write_env(tmp_path, VALID)
    fake = FakeGcloud(service_exists=service_exists, job_exists=job_exists)

    assert run(env_file, fake) == 2

    assert fake.mutating() == []
    output = output_of(capsys)
    assert "--image" in output
    for name in missing:
        assert name in output


@pytest.mark.parametrize(
    "image",
    [
        pytest.param(f"{AR}/x/diegesis-be:latest", id="latest"),
        pytest.param(f"{AR}/x/diegesis-be:sha-{COMMIT.upper()}", id="대문자"),
        pytest.param(f"{AR}/x/diegesis-be:sha-{COMMIT[:-1]}", id="39자리"),
        pytest.param(f"{AR}/x/diegesis-be:{COMMIT}", id="sha- 없음"),
        pytest.param(f"docker.io/x/diegesis-be:sha-{COMMIT}", id="Docker Hub를 직접 가리킴"),
        pytest.param(f"ghcr.io/x/diegesis-be:sha-{COMMIT}", id="다른 레지스트리"),
        pytest.param(
            f"asia-southeast1-docker.pkg.dev/diegesis-front/other/x/diegesis-be:sha-{COMMIT}",
            id="다른 Artifact Registry 저장소",
        ),
        pytest.param(
            f"asia-southeast1-dockerxpkgxdev/diegesis-front/dockerhub/x/diegesis-be:sha-{COMMIT}",
            id="호스트의 점 자리에 다른 글자",
        ),
        pytest.param(f"x/diegesis-be:sha-{COMMIT}", id="레지스트리 없음"),
        pytest.param(f"{AR}/x/y/diegesis-be:sha-{COMMIT}", id="경로가 깊음"),
        pytest.param(f"{AR}/x/diegesis-be:sha-{COMMIT}\n", id="줄바꿈"),
    ],
)
def test_sha_태그가_아닌_image는_아무것도_부르지_않는다(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], image: str
) -> None:
    env_file = write_env(tmp_path, VALID)
    fake = FakeGcloud()

    assert run(env_file, fake, "--image", image) == 2

    assert fake.calls == []
    assert "--image" in output_of(capsys)


# --- 1차 리뷰: 트래픽, 인증 없이 부를 권한, 다시 거는 설정 --------------------------------------


def test_트래픽이_이전_리비전에_고정되어_있으면_새_값이_서빙되지_않는다고_알리고_1로_끝난다(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # 사람이 반영을 되돌리려고 이전 리비전으로 트래픽을 옮겨 두면, 갱신이 만든 새 리비전은 트래픽을
    # 받지 않는다. 그런데도 "갱신"이라고 하면 새 값으로 돈다고 믿게 된다(1차 리뷰 COR-1).
    env_file = write_env(tmp_path, VALID)
    secrets = existing_secrets(VALID)
    secrets[secret_name("GOOGLE_CLIENT_SECRET")] = ["old-google-value"]
    old = f"{SERVICE}-00001"
    fake = FakeGcloud(
        secrets=secrets, service_exists=True, job_exists=True, revision=1, pinned_revision=old
    )

    assert run(env_file, fake) == 1

    captured = capsys.readouterr()
    update = only(fake.calls_of("run", "services", "update", SERVICE))
    describe = only(fake.calls_of("run", "services", "describe", SERVICE))
    assert fake.calls.index(update) < fake.calls.index(describe)
    assert old in captured.err
    assert fake.ready_revision() in captured.err
    assert f"update-traffic {SERVICE} --to-latest" in captured.err
    assert "반영했다" not in captured.out
    # 시크릿과 Job은 끝까지 반영해서, 트래픽만 돌리면 새 값으로 돈다. 트래픽은 사람이 돌린다.
    assert only(fake.calls_of("secrets", "versions", "add")).stdin == GOOGLE_SECRET
    only(fake.calls_of("run", "jobs", "update", JOB))
    assert fake.calls_of("run", "services", "update-traffic") == []


# 갱신한 서비스의 새 리비전이 트래픽을 모두 받는지 알 수 없거나, 모두 받지 않는 상태(2차 리뷰
# TST-1). 셸 쪽(`cloud-run-deploy.test.sh`)의 TRAFFIC_PERCENT=50, TRAFFIC_PERCENT="",
# TRAFFIC_REVISION=""에 해당한다.
TRAFFIC_NOT_CONFIRMED = [
    pytest.param(
        {"split_revision": f"{SERVICE}-00001"},
        f"{SERVICE}-00001 50%",
        id="이전 리비전과 반씩 받는다",
    ),
    pytest.param({"no_ready_revision": True}, "읽지 못함", id="준비된 최신 리비전이 없다"),
    pytest.param(
        {"describe_stdout": "{not json\n"}, "읽지 못했다", id="상태를 JSON으로 읽지 못한다"
    ),
    pytest.param({"describe_stdout": "[]\n"}, "읽지 못했다", id="상태가 객체가 아니다"),
]


@pytest.mark.parametrize(("state", "reported"), TRAFFIC_NOT_CONFIRMED)
def test_새_리비전이_트래픽을_모두_받는지_확인하지_못하면_반영했다고_하지_않고_1로_끝난다(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], state: dict[str, Any], reported: str
) -> None:
    env_file = write_env(tmp_path, VALID)
    fake = FakeGcloud(
        secrets=existing_secrets(VALID), service_exists=True, job_exists=True, **state
    )

    assert run(env_file, fake) == 1

    captured = capsys.readouterr()
    assert reported in captured.err
    assert f"update-traffic {SERVICE} --to-latest" in captured.err
    assert "반영했다." not in captured.out
    assert fake.calls_of("run", "services", "update-traffic") == []


def test_서비스의_상태를_조회하지_못하면_반영했다고_하지_않고_1로_끝난다(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # 바꾸는 명령이 이미 돈 뒤의 조회라 QUERY_FAILURES(바꾸는 명령이 없음을 본다)에 넣지 않는다.
    env_file = write_env(tmp_path, VALID)
    fake = FakeGcloud(
        secrets=existing_secrets(VALID),
        service_exists=True,
        job_exists=True,
        fail_when=failing_on("run", "services", "describe"),
    )

    assert run(env_file, fake) == 1

    captured = capsys.readouterr()
    only(fake.calls_of("run", "services", "update", SERVICE))
    assert "describe" in captured.err
    assert FAILED_STDERR in captured.err
    assert FAILED_STDOUT not in captured.out + captured.err
    assert "반영했다" not in captured.out


def test_갱신한_서비스의_새_리비전이_트래픽을_받으면_그대로_끝난다(tmp_path: Path) -> None:
    env_file = write_env(tmp_path, VALID)
    fake = FakeGcloud(secrets=existing_secrets(VALID), service_exists=True, job_exists=True)

    assert run(env_file, fake) == 0

    describe = only(fake.calls_of("run", "services", "describe", SERVICE))
    assert flag(describe.args, "region") == REGION


@pytest.mark.parametrize("exists", [True, False], ids=["있는 서비스", "새로 만든 서비스"])
def test_서비스를_인증_없이_부를_수_있는_권한을_언제나_건다(tmp_path: Path, exists: bool) -> None:
    # `deploy --allow-unauthenticated`는 권한을 걸지 못해도 경고만 내고 0으로 끝난다. 그리고 다시
    # 돌리면 갱신의 길로 가므로, 권한을 따로 걸지 않으면 아무도 고치지 않는다(1차 리뷰 COR-3).
    env_file = write_env(tmp_path, VALID)
    fake = FakeGcloud(
        secrets=existing_secrets(VALID) if exists else {},
        service_exists=exists,
        job_exists=exists,
    )

    assert run(env_file, fake, "--image", IMAGE) == 0

    binding = only(fake.calls_of("run", "services", "add-iam-policy-binding", SERVICE))
    assert flag(binding.args, "member") == "allUsers"
    assert flag(binding.args, "role") == "roles/run.invoker"
    changed = fake.calls_of(*(("run", "services", "update") if exists else ("run", "deploy")))
    assert fake.calls.index(only(changed)) < fake.calls.index(binding)


def test_인증_없이_부를_권한을_걸지_못하면_알리고_1로_끝난다(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    env_file = write_env(tmp_path, VALID)
    fake = FakeGcloud(fail_when=failing_on("run", "services", "add-iam-policy-binding"))

    assert run(env_file, fake, "--image", IMAGE) == 1

    captured = capsys.readouterr()
    assert "add-iam-policy-binding" in captured.err
    assert FAILED_STDERR in captured.err
    assert "반영했다" not in captured.out


SERVICE_SETTING_FLAGS = (
    "service-account",
    "port",
    "min-instances",
    "max-instances",
    "cpu",
    "memory",
)


def test_있는_서비스와_Job에도_만들_때와_같은_설정을_다시_건다(tmp_path: Path) -> None:
    # 설정은 이 스크립트 한 곳에서 정한다(ADR-034). 상수를 고치고 다시 돌리면 운영에 반영돼야 한다.
    env_file = write_env(tmp_path, VALID)
    created = FakeGcloud()
    assert run(env_file, created, "--image", IMAGE) == 0
    updated = FakeGcloud(secrets=existing_secrets(VALID), service_exists=True, job_exists=True)
    assert run(env_file, updated) == 0

    deploy = only(created.calls_of("run", "deploy", SERVICE)).args
    service = only(updated.calls_of("run", "services", "update", SERVICE)).args
    for name in SERVICE_SETTING_FLAGS:
        assert flag(deploy, name) is not None, name
        assert flag(service, name) == flag(deploy, name), name
    assert flag(service, "image") is None

    create = only(created.calls_of("run", "jobs", "create", JOB))
    job = only(updated.calls_of("run", "jobs", "update", JOB))
    assert _job_command(job) == _job_command(create) == ["alembic", "upgrade", "head"]
    for name in ("service-account", "max-retries", "task-timeout"):
        assert flag(create.args, name) is not None, name
        assert flag(job.args, name) == flag(create.args, name), name
    assert flag(job.args, "image") is None


# --- 조회와 바꾸는 명령의 실패 --------------------------------------------------------------


# 시크릿이 없으면 버전과 값을 조회하지 않으므로, 그 두 조회의 실패는 시크릿이 있을 때만 일어난다.
QUERY_FAILURES = [
    pytest.param(("run", "services", "list"), True, id="서비스 조회, 있음"),
    pytest.param(("run", "services", "list"), False, id="서비스 조회, 없음"),
    pytest.param(("run", "jobs", "list"), True, id="Job 조회, 있음"),
    pytest.param(("run", "jobs", "list"), False, id="Job 조회, 없음"),
    pytest.param(("secrets", "list"), True, id="시크릿 조회, 있음"),
    pytest.param(("secrets", "list"), False, id="시크릿 조회, 없음"),
    pytest.param(("secrets", "versions", "list"), True, id="버전 조회"),
    pytest.param(("secrets", "versions", "access"), True, id="값 조회"),
]


@pytest.mark.parametrize(("failing", "exists"), QUERY_FAILURES)
def test_조회가_실패하면_없음으로_읽지_않고_1로_끝난다(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], failing: tuple[str, ...], exists: bool
) -> None:
    # `--image`를 주므로, 실패한 조회를 "없음"으로 읽으면 서비스나 Job이나 시크릿을 만들려 든다.
    env_file = write_env(tmp_path, VALID)
    fake = FakeGcloud(
        secrets=existing_secrets(VALID) if exists else {},
        service_exists=exists,
        job_exists=exists,
        fail_when=failing_on(*failing),
    )

    assert run(env_file, fake, "--image", IMAGE) == 1

    captured = capsys.readouterr()
    assert fake.mutating() == []
    for word in failing:
        assert word in captured.err
    assert FAILED_STDERR in captured.err
    assert FAILED_STDOUT not in captured.out + captured.err


def test_바꾸는_명령이_실패하면_인자와_표준_오류를_알리고_멈춘다(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    env_file = write_env(tmp_path, VALID)
    fake = FakeGcloud(
        service_exists=True, job_exists=True, fail_when=failing_on("secrets", "versions", "add")
    )

    assert run(env_file, fake) == 1

    captured = capsys.readouterr()
    assert "versions" in captured.err
    assert "add" in captured.err
    assert FAILED_STDERR in captured.err
    assert FAILED_STDOUT not in captured.out + captured.err
    for secret in SECRET_VALUES:
        assert secret not in captured.out + captured.err
    assert fake.calls_of("run", "services", "update") == []
    assert fake.calls_of("run", "jobs", "update") == []


def test_실패한_뒤_다시_돌리면_이어서_끝까지_반영한다(tmp_path: Path) -> None:
    env_file = write_env(tmp_path, VALID)
    fake = FakeGcloud(fail_when=failing_on("run", "jobs", "execute"))

    assert run(env_file, fake, "--image", IMAGE) == 1
    assert fake.job_exists
    assert not fake.service_exists

    fake.fail_when = None
    fake.calls.clear()
    assert run(env_file, fake, "--image", IMAGE) == 0

    assert fake.service_exists
    assert fake.calls_of("secrets", "create") == []
    assert fake.calls_of("secrets", "versions", "add") == []
    assert fake.calls_of("run", "jobs", "create") == []
    job = only(fake.calls_of("run", "jobs", "update", JOB))
    deploy = only(fake.calls_of("run", "deploy", SERVICE))
    assert flag(job.args, "set-secrets") == flag(deploy.args, "set-secrets")
    assert fake.executed_images == [IMAGE]


# --- 실행기와 실행 방법 -------------------------------------------------------------------


def test_subprocess_runner는_표준_입력을_넘기고_결과를_돌려준다() -> None:
    script = (
        "import sys; data = sys.stdin.read(); "
        "sys.stdout.write(data.upper()); sys.stderr.write('err'); sys.exit(3)"
    )

    result = subprocess_runner([sys.executable, "-c", script], stdin="abc")

    assert result == CommandResult(returncode=3, stdout="ABC", stderr="err")


def test_subprocess_runner는_없는_명령을_실패한_결과로_돌려준다() -> None:
    result = subprocess_runner(["diegesis-no-such-command-for-the-test"])

    assert result.returncode != 0
    assert result.stderr


def test_python_m으로_실행해_도움말을_낸다() -> None:
    root = Path(__file__).resolve().parents[2]

    completed = subprocess.run(
        [sys.executable, "-m", "scripts.prod_env", "--help"],
        cwd=root,
        capture_output=True,
        text=True,
        check=False,
    )

    assert completed.returncode == 0, completed.stderr
    assert "--env-file" in completed.stdout
    assert "--image" in completed.stdout


def test_image의_도움말과_독스트링은_처음_배포에서_있는_Job의_이미지도_바꾼다고_알린다(
    capsys: pytest.CaptureFixture[str],
) -> None:
    # 서비스가 없으면 있는 Job의 이미지도 --image로 바꿔 마이그레이션한다(ADR-037). "있는 것의
    # 이미지는 바꾸지 않는다"나 "만들어야 할 때만 쓰인다"고 알리면, 사람은 처음 배포를 다시 돌릴 때
    # Job의 이미지가 그대로라고 믿는다(3차 리뷰 BEH-2).
    with pytest.raises(SystemExit):
        prod_env.parse_args(["--help"])
    help_text = " ".join(capsys.readouterr().out.split())
    docstring = " ".join((prod_env.__doc__ or "").split())

    for text in (help_text, docstring):
        assert "서비스가 없으면 있는 Job도 이 이미지로 바꿔" in text
        assert "서비스가 있으면" in text
    assert "있는 것의 이미지는 바꾸지 않는다" not in help_text
    assert "만들어야 할 때만" not in docstring
