"""운영의 값을 `.env.prod`에서 읽어 확인하고, Secret Manager에 올려 Cloud Run에 거는 스크립트.

운영의 값은 레포 최상위의 `.env.prod`가 원본이다. 이 스크립트가 키마다 Secret Manager의 시크릿
`diegesis-be-<키>`에 값을 올리고, Cloud Run의 서비스 `diegesis-be`와 마이그레이션 Job
`diegesis-be-migrate`에 버전을 고정한 참조로 건다. 서비스와 Job의 설정(서비스 계정, 포트, 인스턴스
수, 시크릿의 참조)을 정하는 곳은 이 스크립트 하나다(docs/ADR.md의 ADR-034,
docs/backlog/epic-2/E2-deploy.md의 S2.2).

## 실행 방법

레포 최상위에서 `python -m`으로 실행한다.

    uv run python -m scripts.prod_env                      # 레포 최상위의 .env.prod를 반영한다
    uv run python -m scripts.prod_env --env-file PATH      # 다른 파일을 반영한다
    uv run python -m scripts.prod_env --image IMAGE        # 만들 때의 이미지(꼴은 IMAGE_FORM)

`python scripts/prod_env.py`로 실행하지 않는다. 이 스크립트는 설정 클래스(`app.core.config`)와
`.env` 파일을 읽는 함수(`scripts.login_check`)를 import하는데, 파일의 경로로 실행하면 import 경로의
맨 앞이 `scripts/` 폴더가 되어 레포 최상위의 `app`과 `scripts`를 찾지 못한다. `python -m`은 작업
폴더인 레포 최상위를 import 경로에 넣는다.

`--image`는 서비스나 Job을 만들 때 쓰인다. 서비스가 없으면 있는 Job도 이 이미지로 바꿔
마이그레이션을 실행한 뒤 서비스를 만든다(하는 일 5). 서비스가 있으면 서비스와 Job의 이미지를
바꾸지 않는다.
그때 이미지를 바꾸는 것은 `main`의 CI다.

사람이 자기 컴퓨터에서 gcloud에 로그인한 뒤 실행한다. CI와 무인 세션(harness)은 실행하지 않는다.
운영의 리소스를 바꾸기 때문이다.

## 하는 일

1. `.env.prod`를 확인한다. 필수 키와 빈 값, Cloud Run이 정하는 이름, 설정 클래스에 없는 이름,
   `DATABASE_URL`과 `FRONTEND_URL`의 꼴, `SPOTIFY_TOKEN_ENCRYPTION_KEY`가 Fernet의 키인지, 그리고
   설정 클래스가 그 값들을 받는지를 본다. 필수 키는 설정 클래스에서 기본값이 없는 키
   (`REQUIRED_KEYS`)와, 설정 클래스에서는 필수가 아니지만 운영에는 있어야 하는 키
   (`PROD_REQUIRED_KEYS`, R2의 네 값과 Spotify의 세 값)다. 암호화 키는 서버가 쓰는 것과 같은
   `cryptography`의 `Fernet`이 키로 받는지로 가른다. 설정 클래스는 `.env.prod`의 값만 보며,
   환경변수와 작업 폴더의 `.env.local`은 보지 않는다.
2. `--image`가 `sha-<커밋>` 태그인지 확인한다. 1과 2에서는 gcloud를 부르지 않는다.
3. 서비스, Job, 시크릿이 있는지와 시크릿마다 최신 버전의 번호와 값을 조회한다. "없음"은 성공한
   조회의 빈 결과로만 판단한다. 인증이 만료되어 실패한 조회를 "없음"으로 읽으면 이미 있는 것을
   다시 만들려 들기 때문이다.
4. 키마다 시크릿을 만들고(없으면), 값이 바뀌었으면 새 버전을 올리고, 런타임 서비스 계정에 읽기
   권한을 준다.
5. 서비스와 Job에 같은 `--set-secrets` 목록을 건다. 마이그레이션도 설정 클래스로 값을 읽으므로
   필수 값이 빠지면 실패하기 때문이다(compose.yaml의 `migrate`). 없으면 정해진 설정으로 만들고,
   있으면 정해진 설정을 다시 건다. 설정을 정하는 곳이 이 스크립트 하나이므로, 상수를 고치고 다시
   돌리면 운영에 반영된다. 서비스가 없으면(처음 배포) Job을 `--image`의 이미지로 만들거나 바꾸고,
   마이그레이션을 실행해 성공한 뒤에야 서비스를 만든다. 서비스를 먼저 띄우면 마이그레이션 전이나
   마이그레이션이 실패한 뒤에 새 코드가 빈 스키마 위에서 돌기 때문이다(E2의 못 박을 것 5). 서비스가
   있으면 마이그레이션은 실행하지 않는다. 그것은 CI의 반영 스크립트가 한다.
6. 서비스를 인증 없이 부를 수 있는 권한(`allUsers`의 `roles/run.invoker`)을 건다. `gcloud run deploy
   --allow-unauthenticated`는 이 권한을 걸지 못해도 경고만 내고 0으로 끝나며, `services update`는
   그 옵션을 받지 않는다. 그래서 만들 때와 갱신할 때 모두 따로 건다.
7. 갱신한 서비스의 준비된 최신 리비전이 트래픽을 모두 받는지 확인한다. 사람이 반영을 되돌리려고
   이전 리비전으로 트래픽을 옮겨 두었으면, 새 값을 건 리비전은 트래픽을 받지 않는다. 그때는 트래픽을
   옮기지 않고, 트래픽을 최신 리비전으로 돌리는 명령을 알린 뒤 1로 끝난다.

같은 명령을 다시 돌리면 끊긴 곳부터 이어서 끝까지 반영된다. 이미 있는 것은 만들지 않고, 값이 같은
시크릿에는 새 버전을 올리지 않는다.

## 종료 코드

- 0: 반영했다.
- 1: gcloud 명령이 실패했다. 실패한 명령의 인자와 표준 오류를 보여 준다. 처음 배포의
  마이그레이션이 실패했으면 서비스는 만들지 않았다. 또는 시크릿과 Job까지 반영했지만 서비스의 새
  리비전이 트래픽을 모두 받지 않는다(하는 일 7).
- 2: `.env.prod`나 명령의 인자가 틀렸거나, 서비스나 Job이 없는데 `--image`가 없다. 아무것도 바꾸지
  않았다.

## 지키는 것

- 비밀값(`.env.prod`의 값)은 gcloud의 표준 입력으로만 넘긴다. 명령의 인자, 임시 파일, 출력, 예외의
  메시지에 담지 않는다. 명령의 인자는 프로세스 목록과 셸의 기록에 남는다. 시크릿의 값을 조회한
  명령의 표준 출력은 비교에만 쓰고, 실패한 명령을 알릴 때에도 표준 출력은 보여 주지 않는다.
- 설정 클래스의 검증 오류는 그대로 출력하지 않는다. pydantic의 오류에는 입력값이 들어갈 수 있다.
- gcloud를 부르는 곳은 실행기(`Runner`) 하나다. 테스트는 가짜 실행기로 부르는 명령을 확인한다.
- 모든 gcloud 명령에 `--project`를, Cloud Run 명령에는 `--region`도 붙인다. 사람의 gcloud 기본
  설정에 기대지 않는다.
- 시크릿은 숫자 버전으로 참조하며 `latest`를 참조하지 않는다.
"""

import argparse
import json
import re
import shlex
import subprocess
import sys
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol
from urllib.parse import parse_qs, urlsplit

from cryptography.fernet import Fernet
from pydantic import ValidationError
from pydantic_settings import BaseSettings, PydanticBaseSettingsSource

from app.core.config import Settings
from scripts.login_check import parse_dotenv

# 운영의 리소스 이름. 배포 스크립트(scripts/cloud-run-deploy.sh)도 같은 이름을 쓴다(E2 S2.3).
PROJECT = "diegesis-front"
REGION = "asia-southeast1"
SERVICE = "diegesis-be"
JOB = "diegesis-be-migrate"
# Cloud Run이 이미지를 받는 Artifact Registry의 원격 저장소. 이 저장소가 Docker Hub에서 이미지를
# 받아 온다(ADR-040).
ARTIFACT_REPOSITORY = "dockerhub"
RUNTIME_SERVICE_ACCOUNT = "be-run@diegesis-front.iam.gserviceaccount.com"
SECRET_PREFIX = "diegesis-be-"  # 시크릿의 이름은 SECRET_PREFIX + 키 (예: diegesis-be-DATABASE_URL)
DEFAULT_ENV_FILE = Path(__file__).resolve().parent.parent / ".env.prod"

SECRET_ACCESSOR_ROLE = "roles/secretmanager.secretAccessor"

# 서비스의 설정(ADR-034). 만들 때와 갱신할 때 모두 건다. 포트는 서버의 기본값
# (docs/CONFIGURATION.md 3.1절)과 같다.
SERVICE_SETTINGS = (
    f"--service-account={RUNTIME_SERVICE_ACCOUNT}",
    "--port=8080",
    "--min-instances=0",
    "--max-instances=3",
    "--cpu=1",
    "--memory=512Mi",
)
# 프론트엔드의 호스팅이 /api 요청을 넘기므로 서비스는 인증 없이 부를 수 있게 둔다(ADR-034). 만들 때
# `--allow-unauthenticated`를 주고, 만든 뒤와 갱신한 뒤에 같은 권한을 따로 건다(모듈 독스트링의 6).
INVOKER_MEMBER = "allUsers"
INVOKER_ROLE = "roles/run.invoker"
# 갱신한 서비스의 상태를 읽을 때의 형식. 준비된 최신 리비전과 트래픽의 목록을 함께 읽는다.
SERVICE_STATE_FORMAT = "--format=json"
# Job의 설정. 만들 때와 갱신할 때 모두 건다. 명령은 compose의 `migrate`와 같다. 마이그레이션이
# 실패하면 다시 시도하지 않고 실패로 끝나야, 배포 스크립트가 서비스를 바꾸지 않는다.
JOB_SETTINGS = (
    f"--service-account={RUNTIME_SERVICE_ACCOUNT}",
    "--command=alembic",
    "--args=upgrade,head",
    "--max-retries=0",
    "--task-timeout=300s",
)

# 설정 클래스의 필드에 대응하는 환경변수의 이름. 이름에서 필드의 이름으로 간다.
SETTING_KEYS = {name.upper(): name for name in Settings.model_fields}
# 기본값이 없는 필드. 설정 클래스에 필수 값을 더하면 여기에도 저절로 들어간다.
REQUIRED_KEYS = tuple(
    name.upper() for name, info in Settings.model_fields.items() if info.is_required()
)
# 설정 클래스에서는 필수가 아니지만 운영에는 있어야 하는 키. 설정 클래스에서 필수가 아니므로
# REQUIRED_KEYS에 저절로 들어가지 않아, 이름을 따로 적는다. R2의 네 값은 없거나 비어 있어도 서버가
# 뜨고 음원을 쓰는 기능만 실패하며(ADR-064), Spotify의 세 값도 없거나 비어 있어도 서버가 뜨고
# Spotify 연결의 경로만 실패한다(ADR-073). 그래서 운영에서 빠지는 것은 여기서 막는다. 빈 값은
# check_values가 설정 클래스의 모든 키에서 거부한다.
PROD_REQUIRED_KEYS = (
    "R2_ACCOUNT_ID",
    "R2_BUCKET",
    "R2_ACCESS_KEY_ID",
    "R2_SECRET_ACCESS_KEY",
    "SPOTIFY_CLIENT_ID",
    "SPOTIFY_CLIENT_SECRET",
    "SPOTIFY_TOKEN_ENCRYPTION_KEY",
)
# Spotify의 refresh token을 암호화하는 키. 설정 클래스는 형식을 보지 않으므로(ADR-073), 운영에
# Fernet의 키가 아닌 값이 들어가지 않게 check_values가 본다.
SPOTIFY_TOKEN_ENCRYPTION_KEY = "SPOTIFY_TOKEN_ENCRYPTION_KEY"
# Cloud Run이 컨테이너에 넣는 이름. 서비스의 환경변수로 둘 수 없다.
RESERVED_NAMES = frozenset({"PORT"})
RESERVED_PREFIXES = ("K_", "CLOUD_RUN_")

DATABASE_URL_SCHEME = "postgresql+asyncpg://"
# Neon이 주는 주소에 붙어 있지만 asyncpg가 받지 않는 인자(ADR-034).
UNSUPPORTED_DATABASE_PARAMS = ("sslmode", "channel_binding")

IMAGE_HOST = f"{REGION}-docker.pkg.dev/{PROJECT}/{ARTIFACT_REPOSITORY}"
IMAGE_PATTERN = re.compile(
    re.escape(f"{IMAGE_HOST}/")
    + r"[a-z0-9]+(?:[._-][a-z0-9]+)*/[a-z0-9]+(?:[._-][a-z0-9]+)*:sha-[0-9a-f]{40}"
)
IMAGE_FORM = f"{IMAGE_HOST}/<이름>/<저장소>:sha-<40자리 소문자 16진수>"

# `versions add`가 새 버전의 번호를 표준 출력에 내지 않았을 때 표준 오류에서 찾는다.
CREATED_VERSION_PATTERN = re.compile(r"Created version \[(\d+)\]")


@dataclass(frozen=True)
class CommandResult:
    returncode: int
    stdout: str
    stderr: str


class Runner(Protocol):
    def __call__(self, args: Sequence[str], *, stdin: str | None = None) -> CommandResult: ...


def subprocess_runner(args: Sequence[str], *, stdin: str | None = None) -> CommandResult:
    """명령을 실행한다. `stdin`이 있으면 표준 입력으로 넘기고, 없으면 빈 표준 입력을 준다."""
    try:
        completed = subprocess.run(
            list(args),
            input=stdin,
            stdin=None if stdin is not None else subprocess.DEVNULL,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
    except FileNotFoundError:
        return CommandResult(returncode=127, stdout="", stderr=f"명령을 찾을 수 없다: {args[0]}")
    return CommandResult(completed.returncode, completed.stdout, completed.stderr)


# --- 파일 확인 ------------------------------------------------------------------------------


@dataclass(frozen=True)
class Problem:
    """`.env.prod`에서 틀린 것. 값은 담지 않고 키의 이름과 이유만 담는다."""

    key: str
    reason: str


class _FileValuesSettings(Settings):
    """init 인자로 받은 값만 읽는 설정 클래스.

    설정 클래스는 환경변수와 작업 폴더의 `.env.local`도 읽는다. 그러면 `.env.prod`에 빠진 값을
    그것들이 채우거나 맞는 값을 그것들이 틀리게 만들어, 확인의 결과가 이 컴퓨터의 상태에 따라
    달라진다. 그래서 값을 읽는 곳을 init 인자 하나로 좁힌다. 검증은 설정 클래스의 것을 그대로 쓴다.
    """

    @classmethod
    def settings_customise_sources(
        cls,
        settings_cls: type[BaseSettings],
        init_settings: PydanticBaseSettingsSource,
        env_settings: PydanticBaseSettingsSource,
        dotenv_settings: PydanticBaseSettingsSource,
        file_secret_settings: PydanticBaseSettingsSource,
    ) -> tuple[PydanticBaseSettingsSource, ...]:
        return (init_settings,)


def is_reserved(key: str) -> bool:
    return key in RESERVED_NAMES or key.startswith(RESERVED_PREFIXES)


def database_url_reasons(url: str) -> list[str]:
    """운영의 `DATABASE_URL`이 ADR-034의 꼴이 아닌 이유들. 이유에 값을 담지 않는다."""
    reasons: list[str] = []
    if not url.startswith(DATABASE_URL_SCHEME):
        reasons.append(f"{DATABASE_URL_SCHEME}로 시작해야 한다")
    try:
        parts = urlsplit(url)
        host = parts.hostname
    except ValueError:
        return [*reasons, "주소로 읽을 수 없다"]
    # 사용자 이름과 비밀번호 뒤의 @는 한 번이어야 한다. 비밀번호에 인코딩하지 않은 /, ?, #가 있으면
    # 그 앞에서 주소의 호스트 부분이 끝나 @가 없어지고, @가 있으면 둘이 된다. 그러면 asyncpg와
    # SQLAlchemy가 비밀번호의 조각을 포트나 호스트로 읽는다. @와 /가 함께 있으면 호스트 부분은 /에서
    # 끝나 그 안의 @는 하나이므로, 주소 전체의 @도 센다(2차 리뷰 SEC-1).
    if url.count("@") != 1 or parts.netloc.count("@") != 1:
        reasons.append(
            "사용자 이름과 비밀번호, 호스트를 나누지 못했다(@가 한 번이어야 한다). "
            "비밀번호의 /, @, ?, #는 퍼센트 인코딩한다"
        )
    query = parse_qs(parts.query, keep_blank_values=True)
    if query.get("ssl") != ["require"]:
        reasons.append("질의 문자열에 ssl=require가 있어야 한다")
    for name in UNSUPPORTED_DATABASE_PARAMS:
        if name in query:
            reasons.append(f"질의 문자열에 {name}을 두지 않는다. asyncpg가 받지 않는 인자다")
    if not host:
        reasons.append("호스트가 없다")
    elif "-pooler" in host:
        reasons.append("연결 풀러(-pooler)의 주소가 아니라 직접 연결의 주소를 쓴다")
    return reasons


def is_fernet_key(value: str) -> bool:
    """`value`를 `cryptography`의 `Fernet`이 키로 받는지.

    길이나 정규식으로 직접 가리지 않는다. 서버가 키를 받는지도 같은 `Fernet`이 정하므로, 직접
    가리면 이 스크립트를 통과한 키를 서버가 받지 않는 일이 생긴다. 만든 객체는 버리며, 예외의
    문구는 옮기지 않는다.
    """
    try:
        Fernet(value)
    except ValueError:
        return False
    return True


def settings_problems(values: Mapping[str, str]) -> list[Problem]:
    """설정 클래스가 `values`(`.env.prod`의 값)를 받는지. 받지 않는 키와 오류의 종류만 돌려준다."""
    fields = {
        SETTING_KEYS[key]: value
        for key, value in values.items()
        if key in SETTING_KEYS and not is_reserved(key)
    }
    try:
        _FileValuesSettings.model_validate(fields)
    except ValidationError as error:
        problems: list[Problem] = []
        for detail in error.errors(include_input=False, include_url=False):
            location = detail["loc"]
            key = str(location[0]).upper() if location else "설정"
            reason = f"설정 클래스가 받지 않는 값이다(오류의 종류: {detail['type']})"
            problems.append(Problem(key, reason))
        return problems
    return []


def check_values(values: Mapping[str, str]) -> list[Problem]:
    """`.env.prod`의 값에서 틀린 것을 모두 찾는다. gcloud를 부르지 않는다."""
    problems = [
        Problem(key, "필수 키가 없다")
        for key in (*REQUIRED_KEYS, *PROD_REQUIRED_KEYS)
        if key not in values
    ]
    for key, value in values.items():
        if is_reserved(key):
            problems.append(Problem(key, "Cloud Run이 정하는 이름이라 둘 수 없다"))
        elif key not in SETTING_KEYS:
            problems.append(Problem(key, "설정 클래스에 없는 이름이다. 오타인지 확인한다"))
        elif not value:
            problems.append(Problem(key, "값이 비어 있다"))
    if database_url := values.get("DATABASE_URL"):
        problems += [Problem("DATABASE_URL", r) for r in database_url_reasons(database_url)]
    if (frontend_url := values.get("FRONTEND_URL")) and not frontend_url.startswith("https://"):
        problems.append(Problem("FRONTEND_URL", "https://로 시작해야 한다"))
    # 없거나 빈 키는 위에서 알렸으므로 형식을 보지 않는다. 이유에는 값도, 값의 길이도 담지 않는다.
    encryption_key = values.get(SPOTIFY_TOKEN_ENCRYPTION_KEY)
    if encryption_key and not is_fernet_key(encryption_key):
        problems.append(
            Problem(
                SPOTIFY_TOKEN_ENCRYPTION_KEY,
                "Fernet의 키가 아니다. docs/CONFIGURATION.md 3.7절의 명령으로 만든 키를 넣는다",
            )
        )
    # 위에서 이미 틀린 키는 설정 클래스의 확인에서 다시 알리지 않는다.
    found = {problem.key for problem in problems}
    problems += [problem for problem in settings_problems(values) if problem.key not in found]
    return problems


# --- gcloud ---------------------------------------------------------------------------------


class CommandError(Exception):
    """gcloud 명령이 실패했다. 명령의 인자와 표준 오류만 담고, 표준 출력은 담지 않는다."""

    def __init__(self, args: Sequence[str], stderr: str) -> None:
        self.command = shlex.join(args)
        self.stderr = stderr
        super().__init__(self.command)


def _gcloud(*args: str) -> list[str]:
    return ["gcloud", *args, f"--project={PROJECT}", "--quiet"]


def _gcloud_run(*args: str) -> list[str]:
    return _gcloud("run", *args, f"--region={REGION}")


def _call(runner: Runner, args: Sequence[str], *, stdin: str | None = None) -> CommandResult:
    result = runner(args, stdin=stdin)
    if result.returncode != 0:
        raise CommandError(args, result.stderr)
    return result


def _listed(runner: Runner, args: Sequence[str]) -> set[str]:
    """한 줄에 하나씩 나오는 이름의 목록을 조회한다. 실패하면 CommandError를 낸다."""
    return {line.strip() for line in _call(runner, args).stdout.splitlines() if line.strip()}


def _run_resource_exists(runner: Runner, kind: str, name: str) -> bool:
    filters = (f"--filter=metadata.name={name}", "--format=value(metadata.name)")
    return name in _listed(runner, _gcloud_run(kind, "list", *filters))


@dataclass(frozen=True)
class SecretState:
    exists: bool
    # 사용할 수 있는 버전 가운데 가장 최신의 번호. 버전이 없으면 None이다.
    latest: int | None
    # 그 버전의 값이 `.env.prod`의 값과 같은지. 조회한 값 자체는 들고 있지 않는다.
    matches: bool


def _secret_states(runner: Runner, values: Mapping[str, str]) -> dict[str, SecretState]:
    listed = _listed(
        runner,
        _gcloud(
            "secrets", "list", f"--filter=name~{SECRET_PREFIX}", "--format=value(name.basename())"
        ),
    )
    existing = {name for name in listed if name.startswith(SECRET_PREFIX)}
    states: dict[str, SecretState] = {}
    for key, value in values.items():
        name = SECRET_PREFIX + key
        if name not in existing:
            states[key] = SecretState(exists=False, latest=None, matches=False)
            continue
        versions = _listed(
            runner,
            _gcloud(
                "secrets",
                "versions",
                "list",
                name,
                "--filter=state=ENABLED",
                "--format=value(name.basename())",
            ),
        )
        latest = max((int(version) for version in versions if version.isdigit()), default=None)
        if latest is None:
            states[key] = SecretState(exists=True, latest=None, matches=False)
            continue
        accessed = _call(
            runner, _gcloud("secrets", "versions", "access", str(latest), f"--secret={name}")
        )
        states[key] = SecretState(exists=True, latest=latest, matches=accessed.stdout == value)
    return states


def _add_version(runner: Runner, name: str, value: str) -> int:
    """값을 표준 입력으로 넘겨 새 버전을 올리고, 그 번호를 돌려준다."""
    args = _gcloud(
        "secrets", "versions", "add", name, "--data-file=-", "--format=value(name.basename())"
    )
    result = _call(runner, args, stdin=value)
    number = result.stdout.strip()
    if number.isdigit():
        return int(number)
    if created := CREATED_VERSION_PATTERN.search(result.stderr):
        return int(created.group(1))
    raise CommandError(args, "새 버전의 번호를 gcloud의 출력에서 찾지 못했다")


def _traffic_problem(runner: Runner) -> str | None:
    """서비스의 준비된 최신 리비전이 트래픽을 모두 받지 않으면 그 사정. 모두 받으면 None.

    조회한 상태에는 시크릿의 값이 없다. 서비스의 설정에는 시크릿의 참조만 들어 있다.
    """
    result = _call(runner, _gcloud_run("services", "describe", SERVICE, SERVICE_STATE_FORMAT))
    try:
        status = json.loads(result.stdout).get("status", {})
        ready = status.get("latestReadyRevisionName")
        traffic = [
            (str(target.get("revisionName")), int(target.get("percent", 0)))
            for target in status.get("traffic", [])
        ]
    except ValueError, AttributeError, TypeError:
        return "서비스의 상태(준비된 최신 리비전과 트래픽)를 읽지 못했다"
    if ready and sum(percent for name, percent in traffic if name == ready) == 100:
        return None
    serving = ", ".join(f"{name} {percent}%" for name, percent in traffic if percent) or "없음"
    return f"새 리비전({ready or '읽지 못함'})이 트래픽을 모두 받지 않는다(지금: {serving})"


def _allow_unauthenticated(runner: Runner) -> None:
    """서비스를 인증 없이 부를 수 있는 권한을 건다(모듈 독스트링의 6)."""
    member = f"--member={INVOKER_MEMBER}"
    role = f"--role={INVOKER_ROLE}"
    _call(runner, _gcloud_run("services", "add-iam-policy-binding", SERVICE, member, role))


def _require_image(image: str | None) -> str:
    # 서비스나 Job이 없으면 시크릿을 바꾸기 전에 --image를 요구했으므로, 여기서는 언제나 있다.
    if image is None:
        raise RuntimeError("서비스나 Job을 만들려면 --image가 있어야 한다")
    return image


def sync(values: Mapping[str, str], image: str | None, runner: Runner) -> int:
    """확인을 마친 값을 Secret Manager와 Cloud Run에 반영한다. gcloud가 실패하면 CommandError."""
    has_service = _run_resource_exists(runner, "services", SERVICE)
    has_job = _run_resource_exists(runner, "jobs", JOB)
    missing = [
        label
        for label, exists in ((f"서비스 {SERVICE}", has_service), (f"Job {JOB}", has_job))
        if not exists
    ]
    if missing and image is None:
        print(
            f"{', '.join(missing)}이(가) 없다. 만들려면 --image {IMAGE_FORM}로 이미지를 준다. "
            "아무것도 바꾸지 않았다.",
            file=sys.stderr,
        )
        return 2

    states = _secret_states(runner, values)
    versions: dict[str, int] = {}
    actions: dict[str, str] = {}
    for key, value in values.items():
        name = SECRET_PREFIX + key
        state = states[key]
        if not state.exists:
            _call(runner, _gcloud("secrets", "create", name, "--replication-policy=automatic"))
        if state.latest is not None and state.matches:
            versions[key] = state.latest
            actions[key] = f"그대로 버전 {state.latest}"
        else:
            versions[key] = _add_version(runner, name, value)
            actions[key] = f"새 버전 {versions[key]}"
        member = f"--member=serviceAccount:{RUNTIME_SERVICE_ACCOUNT}"
        role = f"--role={SECRET_ACCESSOR_ROLE}"
        _call(runner, _gcloud("secrets", "add-iam-policy-binding", name, member, role))

    set_secrets = "--set-secrets=" + ",".join(
        f"{key}={SECRET_PREFIX}{key}:{version}" for key, version in versions.items()
    )
    if has_service:
        _call(runner, _gcloud_run("services", "update", SERVICE, *SERVICE_SETTINGS, set_secrets))
        service_action = "갱신"
        _allow_unauthenticated(runner)
        traffic_problem = _traffic_problem(runner)
        if has_job:
            _call(runner, _gcloud_run("jobs", "update", JOB, *JOB_SETTINGS, set_secrets))
            job_action = "갱신"
        else:
            image_arg = f"--image={_require_image(image)}"
            _call(runner, _gcloud_run("jobs", "create", JOB, image_arg, *JOB_SETTINGS, set_secrets))
            job_action = "만듦 (실행하지 않았다)"
    else:
        # 처음 배포. 반영할 이미지로 마이그레이션을 먼저 마치고, 성공한 뒤에야 서비스를 만든다.
        # 서비스를 먼저 띄우면 새 코드가 빈 스키마 위에서 돈다(모듈 독스트링의 5, ADR-034).
        image_arg = f"--image={_require_image(image)}"
        if has_job:
            # 있는 Job의 이미지는 반영할 이미지보다 옛것일 수 있으므로 이미지도 바꾼다.
            job_args = ("jobs", "update", JOB, image_arg, *JOB_SETTINGS, set_secrets)
            job_action = "갱신, 마이그레이션을 실행했다"
        else:
            job_args = ("jobs", "create", JOB, image_arg, *JOB_SETTINGS, set_secrets)
            job_action = "만듦, 마이그레이션을 실행했다"
        _call(runner, _gcloud_run(*job_args))
        try:
            _call(runner, _gcloud_run("jobs", "execute", JOB, "--wait"))
        except CommandError:
            print(
                f"마이그레이션(Job {JOB}의 실행)이 실패해서 서비스 {SERVICE}를 만들지 않았다. "
                "마이그레이션을 고친 뒤 같은 명령을 다시 돌리면, 마이그레이션부터 다시 한다.",
                file=sys.stderr,
            )
            raise
        _call(
            runner,
            _gcloud_run(
                "deploy",
                SERVICE,
                image_arg,
                *SERVICE_SETTINGS,
                "--allow-unauthenticated",
                set_secrets,
            ),
        )
        service_action = "만듦"
        _allow_unauthenticated(runner)
        traffic_problem = None

    if traffic_problem is not None:
        print(
            f"시크릿과 Job은 반영했지만, 서비스 {SERVICE}의 {traffic_problem}. 이전 리비전으로 "
            "트래픽을 옮겨 둔 상태이면 서비스는 새 값으로 돌지 않는다. 되돌린 이유가 해결됐으면 "
            f"`gcloud run services update-traffic {SERVICE} --to-latest --project={PROJECT} "
            f"--region={REGION}`으로 트래픽을 최신 리비전으로 돌린다. 이 스크립트는 트래픽을 "
            "옮기지 않는다.",
            file=sys.stderr,
        )
        return 1

    print("반영했다.")
    print("시크릿:")
    for key, action in actions.items():
        print(f"  {key}: {action} ({SECRET_PREFIX}{key})")
    print(f"서비스 {SERVICE}: {service_action}")
    print(f"Job {JOB}: {job_action}")
    if image is not None and not missing:
        print(
            "서비스와 Job이 모두 있어서 --image로 받은 이미지는 쓰지 않았다. "
            "이미지를 바꾸는 것은 main의 CI다."
        )
    return 0


# --- 진입점 ---------------------------------------------------------------------------------


@dataclass(frozen=True)
class Args:
    env_file: Path
    image: str | None


def parse_args(argv: Sequence[str] | None) -> Args:
    parser = argparse.ArgumentParser(
        prog="python -m scripts.prod_env",
        description=(
            ".env.prod를 확인하고 Secret Manager에 올린 뒤, "
            "Cloud Run의 서비스와 마이그레이션 Job에 버전을 고정한 참조로 건다."
        ),
    )
    parser.add_argument(
        "--env-file",
        type=Path,
        default=DEFAULT_ENV_FILE,
        help="반영할 파일. 기본값은 레포 최상위의 .env.prod다.",
    )
    parser.add_argument(
        "--image",
        help=(
            f"서비스나 Job을 만들 때 쓰는 이미지({IMAGE_FORM}). 서비스가 없으면 있는 Job도 이 "
            "이미지로 바꿔 마이그레이션하고, 서비스가 있으면 이미지를 바꾸지 않는다."
        ),
    )
    namespace = parser.parse_args(argv)
    return Args(env_file=namespace.env_file, image=namespace.image)


def main(argv: Sequence[str] | None = None, *, runner: Runner = subprocess_runner) -> int:
    args = parse_args(argv)

    try:
        text = args.env_file.read_text(encoding="utf-8")
    except OSError, UnicodeDecodeError:
        print(f"{args.env_file}를 읽지 못했다. 아무것도 바꾸지 않았다.", file=sys.stderr)
        return 2
    values = parse_dotenv(text)
    if problems := check_values(values):
        print(f"{args.env_file}에 틀린 것이 있어 아무것도 바꾸지 않았다.", file=sys.stderr)
        for problem in problems:
            print(f"  {problem.key}: {problem.reason}", file=sys.stderr)
        return 2

    if args.image is not None and not IMAGE_PATTERN.fullmatch(args.image):
        print(
            f"--image는 {IMAGE_FORM} 꼴이어야 한다. latest는 받지 않는다. 아무것도 바꾸지 않았다.",
            file=sys.stderr,
        )
        return 2

    try:
        return sync(values, args.image, runner)
    except CommandError as error:
        print(
            "gcloud 명령이 실패해서 멈췄다. 같은 명령을 다시 돌리면 이어서 반영한다.",
            file=sys.stderr,
        )
        print(f"명령: {error.command}", file=sys.stderr)
        print(f"표준 오류:\n{error.stderr}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
