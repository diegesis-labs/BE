"""두 묶음의 검증이 함께 쓰는 공통 모듈(app/admin/validation_common.py)의 테스트.

TC-5.3.3의 일부다(ADR-048, ADR-066). 책 묶음 검증이 공통 모듈을 써도 결과가 그대로인지는
tests/admin/test_validation.py와 tests/admin/test_validation_vectors.py가 고치지 않은 채 본다.
여기서는 다음을 본다.

- 공통 모듈의 의존. app/에서는 app/core/ports.py만 import하고, 순수 함수의 모듈이다.
- 평가 라벨, 벡터의 값과 정규화, 저장할 수 없는 글자의 규칙이 공통 모듈에만 정의되어 있다. 정의가
  있는 파일을 AST로 본다. 책 묶음 검증에 복사본이 남아 있으면 실패한다.
- 옮긴 공개 함수의 대표적인 동작. 함수를 직접 부르며, "장면"과 "구간"처럼 부르는 쪽이 넘기는 낱말이
  reason에 쓰이는지도 본다. 낱말이 "장면"일 때의 reason은 옮기기 전의 책 묶음 검증과 글자까지 같다.
"""

import ast
import math
from pathlib import Path

import pytest

from app.admin import validation, validation_common
from app.admin.validation_common import (
    GEMS_DIMENSIONS,
    MANIFEST_FILE,
    NORM_TOLERANCE,
    UNKNOWN_ITEM_IDS,
    BundleChecker,
    IgnoredField,
    ModelFile,
    NormalizedEmbeddings,
    as_float,
    check_vector,
    kind_or_version_error,
    optional_gems,
    optional_tags,
    optional_unit_interval,
    read_item_ids,
    storable,
)
from app.core.ports import BundleError, EmbeddingModelInfo, JsonLine, ReadBundle, VectorRow
from tests.support.imports import imported_modules

REPO_ROOT = Path(__file__).resolve().parents[2]
COMMON_PATH = REPO_ROOT / "app" / "admin" / "validation_common.py"
VALIDATION_PATH = REPO_ROOT / "app" / "admin" / "validation.py"

REGISTERED = (EmbeddingModelInfo(name="muq-mulan", dim=512), EmbeddingModelInfo("test-random", 512))
VECTORS = "segment_embeddings.muq-mulan.parquet"
SEGMENTS = "segments.jsonl"


def collect() -> tuple[list[str], validation_common.Report]:
    """reason을 모으는 report와 그 목록."""
    reasons: list[str] = []
    return reasons, reasons.append


# --- 의존 ---------------------------------------------------------------------------


def test_common_module_imports_only_ports_from_app() -> None:
    """공통 모듈이 import하는 app/의 모듈은 app/core/ports.py뿐이다(ADR-048).

    책 묶음 검증(app.admin.validation)을 import하면 순환이 되고, 음악 묶음의 검증이 공통 모듈을 거쳐
    책 묶음 검증에 기대게 된다.
    """
    modules = imported_modules(COMMON_PATH)
    app_modules = {name for name in modules if name == "app" or name.startswith("app.")}

    # 전제: 훑는 파일이 맞다. 하나도 읽지 못하면 아래 검사는 언제나 초록이다.
    assert "app.core.ports" in app_modules
    assert {
        name
        for name in app_modules
        if name != "app.core.ports" and not name.startswith("app.core.ports.")
    } == set()


# 공통 모듈이 import하지 않는 것. 데이터베이스, 웹 프레임워크, 벡터 파일의 형식, 음원 저장소, 그리고
# 파일, 네트워크, 시각, 난수에 닿는 표준 라이브러리다(순수 함수, ADR-048).
FORBIDDEN_IMPORTS = frozenset(
    {
        "sqlalchemy",
        "asyncpg",
        "fastapi",
        "starlette",
        "pyarrow",
        "httpx",
        "boto3",
        "botocore",
        "importlib",
        "os",
        "io",
        "pathlib",
        "shutil",
        "socket",
        "time",
        "datetime",
        "random",
        "secrets",
        "uuid",
    }
)


def test_common_module_imports_no_framework_storage_clock_or_randomness() -> None:
    modules = imported_modules(COMMON_PATH)

    top_level = {name.split(".")[0] for name in modules}
    assert top_level.isdisjoint(FORBIDDEN_IMPORTS), top_level & FORBIDDEN_IMPORTS


def test_common_module_does_not_open_files_or_import_dynamically() -> None:
    names = {
        node.id
        for node in ast.walk(ast.parse(COMMON_PATH.read_text(encoding="utf-8")))
        if isinstance(node, ast.Name)
    }

    assert names.isdisjoint({"open", "__import__", "eval", "exec"})


def test_book_validation_reexports_the_moved_public_names() -> None:
    """app.admin.validation에서 import하던 공개 이름은 그 경로로 그대로 import되고, 공통 모듈의 것과
    같은 객체다. app/admin/service.py와 기존 테스트가 그 경로로 가져다 쓴다."""
    for name in (
        "IgnoredField",
        "NormalizedEmbeddings",
        "MANIFEST_FILE",
        "GEMS_DIMENSIONS",
        "NORM_TOLERANCE",
        "Report",
    ):
        assert getattr(validation, name) is getattr(validation_common, name), name
    assert validation.BOOK_BUNDLE_TYPE == "book"
    assert callable(validation.validate_book_bundle)


# --- 규칙이 정의된 곳(TC-5.3.3) -------------------------------------------------------

# 평가 라벨, 벡터의 값과 정규화, 저장할 수 없는 글자를 검사하는 함수와 그 규칙의 값. 이름은 앞의
# 밑줄을 뗀 것으로 견준다. 밑줄만 붙여 복사해 두어도 찾기 위해서다.
SHARED_RULE_FUNCTIONS = frozenset(
    {
        "optional_unit_interval",
        "optional_tags",
        "optional_gems",
        "optional_non_empty_list",
        "check_vector",
        "as_float",
        "storable",
    }
)
SHARED_RULE_CONSTANTS = frozenset(
    {"GEMS_DIMENSIONS", "GEMS", "NORM_TOLERANCE", "UNSTORABLE_CHARACTER"}
)


def defined_names(path: Path) -> set[str]:
    """파일이 정의하는 이름. 앞의 밑줄은 뗀다.

    어디에 있든 함수(메서드 포함)와 클래스의 정의, 그리고 모듈의 몸통에서 대입한 이름을 센다.
    클래스의 필드와 함수 안의 지역 변수는 세지 않는다. 두 파일의 레코드가 같은 이름의 필드를 갖는
    것은 규칙을 두 번 적은 것이 아니기 때문이다.
    """
    tree = ast.parse(path.read_text(encoding="utf-8"))
    found: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
            found.add(node.name)
    for statement in tree.body:
        if isinstance(statement, ast.Assign):
            targets = statement.targets
        elif isinstance(statement, ast.AnnAssign):
            targets = [statement.target]
        elif isinstance(statement, ast.TypeAlias):
            targets = [statement.name]
        else:
            continue
        found.update(target.id for target in targets if isinstance(target, ast.Name))
    return {name.lstrip("_") for name in found}


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ("def _storable(value):\n    return value", {"storable"}),
        ("class _Kind:\n    label: str\n    def accepts(self): ...", {"Kind", "accepts"}),
        ("_GEMS = frozenset()\nNORM_TOLERANCE: float = 0.001", {"GEMS", "NORM_TOLERANCE"}),
        ("def f():\n    local = 1\n    def inner(): ...", {"f", "inner"}),
        ("type Report = int", {"Report"}),
    ],
)
def test_defined_names_detector(tmp_path: Path, source: str, expected: set[str]) -> None:
    # 아래 검사가 정의를 놓치면 책 묶음 검증에 복사본이 남아도 초록이 된다.
    path = tmp_path / "module.py"
    path.write_text(source, encoding="utf-8")
    assert defined_names(path) == expected


def test_shared_rules_are_defined_only_in_the_common_module() -> None:
    common = defined_names(COMMON_PATH)
    book = defined_names(VALIDATION_PATH)

    assert SHARED_RULE_FUNCTIONS | SHARED_RULE_CONSTANTS <= common
    assert book.isdisjoint(SHARED_RULE_FUNCTIONS | SHARED_RULE_CONSTANTS), book & (
        SHARED_RULE_FUNCTIONS | SHARED_RULE_CONSTANTS
    )


def test_no_name_is_defined_in_both_modules() -> None:
    """같은 규칙을 두 파일에 남기지 않는다. 옮긴 것은 validation.py에서 지우고 import해서 쓴다.

    __init__은 두 파일의 클래스가 각자 가지는 것이므로 견주지 않는다.
    """
    shared = defined_names(COMMON_PATH) & defined_names(VALIDATION_PATH)

    assert shared - {"init__"} == set()


def code_strings(path: Path) -> list[str]:
    """파일의 코드에 적힌 문자열 상수. 모듈, 클래스, 함수의 독스트링은 뺀다."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    docstrings: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Module | ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef):
            first = node.body[0] if node.body else None
            if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant):
                docstrings.add(id(first.value))
    return [
        node.value
        for node in ast.walk(tree)
        if isinstance(node, ast.Constant)
        and isinstance(node.value, str)
        and id(node) not in docstrings
    ]


# 저장할 수 없는 글자를 가리키는 정규식의 조각. raw 문자열이면 역슬래시가 그대로 남는다.
UNSTORABLE_PATTERN_PIECES = ("\x00", "\ud800", "\\x00", "\\ud800", "\\u0000")


def test_code_strings_detector(tmp_path: Path) -> None:
    path = tmp_path / "module.py"
    path.write_text(
        '"""모듈의 \\\\ud800."""\nP = r"[\\x00\\ud800-\\udfff]"\n'
        'def f():\n    """함수."""\n    return "peacefulness"\n',
        encoding="utf-8",
    )

    assert code_strings(path) == ["[\\x00\\ud800-\\udfff]", "peacefulness"]


def test_book_validation_has_no_copy_of_the_shared_rules_under_another_name() -> None:
    """이름을 바꿔 복사해 두어도 찾는다. 벡터의 길이를 구하는 math, gems의 값, 저장할 수 없는 글자의
    정규식은 공통 모듈에만 있다."""
    strings = code_strings(VALIDATION_PATH)

    # 전제: 훑는 방법이 맞다. 공통 모듈에서는 찾는다.
    common = code_strings(COMMON_PATH)
    assert "math" in imported_modules(COMMON_PATH)
    assert set(GEMS_DIMENSIONS) <= set(common)
    assert any(piece in text for text in common for piece in UNSTORABLE_PATTERN_PIECES)

    assert "math" not in imported_modules(VALIDATION_PATH)
    assert set(strings).isdisjoint(GEMS_DIMENSIONS)
    assert [
        text for text in strings if any(piece in text for piece in UNSTORABLE_PATTERN_PIECES)
    ] == []


# --- 평가 라벨 ----------------------------------------------------------------------


@pytest.mark.parametrize(("value", "expected"), [(-1, -1.0), (1, 1.0), (0, 0.0), (-0.5, -0.5)])
def test_unit_interval_accepts_values_from_minus_one_to_one(value: float, expected: float) -> None:
    reasons, report = collect()

    result = optional_unit_interval({"valence": value}, "valence", report)

    assert reasons == []
    assert result == expected
    assert type(result) is float


@pytest.mark.parametrize("item", [{}, {"valence": None}])
def test_unit_interval_that_is_missing_or_null_is_none(item: dict[str, object]) -> None:
    reasons, report = collect()

    assert optional_unit_interval(item, "valence", report) is None
    assert reasons == []


@pytest.mark.parametrize(
    ("value", "shown"),
    [
        (1.5, "1.5"),
        (-1.0001, "-1.0001"),
        (True, "true"),
        ("0.5", '"0.5"'),
        (math.nan, "nan"),
        (math.inf, "inf"),
    ],
)
def test_unit_interval_rejects_values_outside_or_of_another_type(value: object, shown: str) -> None:
    reasons, report = collect()

    result = optional_unit_interval({"arousal": value}, "arousal", report)

    assert result is None
    assert len(reasons) == 1
    assert "arousal" in reasons[0]
    assert shown in reasons[0]


def test_gems_accepts_each_of_the_nine_dimensions_in_the_given_order() -> None:
    reasons, report = collect()
    chosen = list(reversed(GEMS_DIMENSIONS))

    result = optional_gems({"gems": chosen}, report)

    assert reasons == []
    assert result == tuple(chosen)
    assert set(GEMS_DIMENSIONS) == {
        "wonder",
        "transcendence",
        "tenderness",
        "nostalgia",
        "peacefulness",
        "power",
        "joyful_activation",
        "tension",
        "sadness",
    }


@pytest.mark.parametrize(
    ("gems", "shown"),
    [
        (["joy"], '"joy"'),
        (["Peacefulness"], '"Peacefulness"'),
        (["peacefulness", 1], "1"),
        (["peacefulness", "peacefulness"], '"peacefulness"'),
        ([], "gems"),
        ("peacefulness", '"peacefulness"'),
    ],
)
def test_gems_rejects_values_outside_the_nine_repeated_values_and_empty_lists(
    gems: object, shown: str
) -> None:
    reasons, report = collect()

    assert optional_gems({"gems": gems}, report) is None
    assert len(reasons) == 1
    assert "gems" in reasons[0]
    assert shown in reasons[0]


def test_gems_reports_values_outside_the_nine_and_repeated_values_separately() -> None:
    reasons, report = collect()

    assert optional_gems({"gems": ["joy", "power", "power"]}, report) is None

    assert len(reasons) == 2
    assert '"joy"' in reasons[0]
    assert '"power"' in reasons[1]


@pytest.mark.parametrize("item", [{}, {"gems": None}, {"tags": None}])
def test_labels_that_are_missing_or_null_are_none(item: dict[str, object]) -> None:
    reasons, report = collect()

    assert optional_gems(item, report) is None
    assert optional_tags(item, report) is None
    assert reasons == []


def test_tags_accepts_strings_and_keeps_them_as_they_are() -> None:
    reasons, report = collect()

    assert optional_tags({"tags": ["calm", "고요한", "🌙"]}, report) == ("calm", "고요한", "🌙")
    assert reasons == []


@pytest.mark.parametrize(
    ("tags", "shown"),
    [([], "tags"), (["calm", 3], "3"), ("calm", '"calm"'), (["calm", "so\x00ft"], "tags.1")],
)
def test_tags_rejects_empty_lists_non_strings_and_unstorable_characters(
    tags: object, shown: str
) -> None:
    reasons, report = collect()

    assert optional_tags({"tags": tags}, report) is None
    assert len(reasons) == 1
    assert shown in reasons[0]


# --- 저장할 수 없는 글자 --------------------------------------------------------------


@pytest.mark.parametrize(
    ("value", "position", "code_point"),
    [("a\x00b", "2번째", "U+0000"), ("\ud800", "1번째", "U+D800"), ("곡\udfff", "2번째", "U+DFFF")],
)
def test_storable_rejects_nul_and_unpaired_surrogates_with_their_position(
    value: str, position: str, code_point: str
) -> None:
    reasons, report = collect()

    assert storable(value, "title", report) is None
    assert len(reasons) == 1
    assert reasons[0].startswith(f"title의 {position} 글자({code_point})")


def test_storable_accepts_emoji_and_hangul_as_they_are() -> None:
    reasons, report = collect()

    assert storable("고요한 밤 🌙", "title", report) == "고요한 밤 🌙"
    assert reasons == []


# --- 벡터 하나의 값과 정규화 ------------------------------------------------------------

DIRECTION = (0.5, 0.5, 0.5, 0.5)  # 길이 1인 4차원 벡터


def scaled(length: float) -> list[float]:
    return [value * length for value in DIRECTION]


@pytest.mark.parametrize("length", [1.0, 1.0009, 0.9991])
def test_vector_within_the_tolerance_is_kept_as_it_was(length: float) -> None:
    reasons, report = collect()
    vector = scaled(length)

    result = check_vector("a1", vector, 4, report, noun="구간")

    assert reasons == []
    assert result is not None
    assert result == (vector, False)
    assert result[0] is not vector  # 받은 목록이 아니라 새 목록이다.


@pytest.mark.parametrize("length", [1.0011, 0.9989, 2.0])
def test_vector_beyond_the_tolerance_is_normalized_in_the_same_direction(length: float) -> None:
    reasons, report = collect()
    vector = scaled(length)

    result = check_vector("a1", vector, 4, report, noun="구간")

    assert reasons == []
    assert result is not None
    values, was_normalized = result
    assert was_normalized
    assert math.hypot(*values) == pytest.approx(1, abs=1e-12)
    assert values == pytest.approx(list(DIRECTION), abs=1e-12)
    assert vector == scaled(length)  # 받은 목록은 바꾸지 않는다.


def test_tolerance_is_one_thousandth() -> None:
    assert NORM_TOLERANCE == 0.001


@pytest.mark.parametrize(
    ("embedding", "dim", "words"),
    [
        ([math.nan, 0.5, 0.5, 0.5], 4, ("NaN",)),
        ([math.inf, 0.5, 0.5, 0.5], 4, ("무한대",)),
        ([10**400, 0.5, 0.5, 0.5], 4, ("무한대",)),
        ([0, 0.0, 0, 0.0], 4, ("길이가 0",)),
        ([0.5, 0.5, 0.5, 0.5], 3, ("4", "3")),
        ([True, 0.5, 0.5, 0.5], 4, ("true",)),
        ("0.5", 4, ('"0.5"',)),
        (None, 4, ("null",)),
    ],
)
def test_vector_with_a_wrong_value_is_one_error_naming_the_item(
    embedding: object, dim: int, words: tuple[str, ...]
) -> None:
    reasons, report = collect()

    assert check_vector("a1", embedding, dim, report, noun="구간") is None
    assert len(reasons) == 1
    assert reasons[0].startswith('구간 "a1"의 벡터')
    for word in words:
        assert word in reasons[0]


def test_vector_length_is_not_compared_without_a_dimension() -> None:
    reasons, report = collect()

    assert check_vector("s1", [0.6, 0.8], None, report, noun="장면") == ([0.6, 0.8], False)
    assert reasons == []


def test_as_float_turns_integers_too_large_for_a_float_into_infinity() -> None:
    assert as_float(3) == 3.0
    assert as_float(10**400) == math.inf
    assert as_float(-(10**400)) == -math.inf


# --- 종류와 규격 버전 번호 ----------------------------------------------------------------

BOOK = {"bundle_type": "book", "bundle_name": "책 묶음"}
MUSIC = {"bundle_type": "music", "bundle_name": "음악 묶음"}


def test_matching_kind_and_version_is_not_an_error() -> None:
    book = {"bundle_type": "book", "schema_version_no": 1}
    music = {"bundle_type": "music", "schema_version_no": 2}

    assert kind_or_version_error(book, **BOOK, accepted=1) is None
    assert kind_or_version_error(music, **MUSIC, accepted=2) is None


# 책 묶음의 reason은 옮기기 전과 글자까지 같다.
@pytest.mark.parametrize(
    ("manifest", "reason"),
    [
        ([], "manifest.json의 값이 객체가 아닙니다(받은 값: 목록)."),
        (None, "manifest.json의 값이 객체가 아닙니다(받은 값: null)."),
        (
            {"schema_version_no": 1},
            "필수 필드 bundle_type이 없습니다. 이 경로는 책 묶음(book)만 받습니다.",
        ),
        (
            {"bundle_type": "music", "schema_version_no": 1},
            '받을 수 없는 bundle_type("music")입니다. 이 경로는 책 묶음(book)만 받습니다.',
        ),
        (
            {"bundle_type": "book"},
            "필수 필드 schema_version_no가 없습니다. 받는 번호는 1입니다.",
        ),
        (
            {"bundle_type": "book", "schema_version_no": "1"},
            'schema_version_no의 타입이 맞지 않습니다(기대: 정수, 받은 값: "1"). '
            "받는 번호는 1입니다.",
        ),
        (
            {"bundle_type": "book", "schema_version_no": True},
            "schema_version_no의 타입이 맞지 않습니다(기대: 정수, 받은 값: true). "
            "받는 번호는 1입니다.",
        ),
        (
            {"bundle_type": "book", "schema_version_no": 2},
            "받을 수 없는 schema_version_no(2)입니다. 받는 번호는 1입니다.",
        ),
    ],
)
def test_kind_or_version_error_of_a_book_bundle(manifest: object, reason: str) -> None:
    assert kind_or_version_error(manifest, **BOOK, accepted=1) == BundleError(
        file=MANIFEST_FILE, reason=reason
    )


@pytest.mark.parametrize(
    ("manifest", "words"),
    [
        ({"bundle_type": "book", "schema_version_no": 1}, ('"book"', "음악 묶음(music)")),
        ({"bundle_type": "audio", "schema_version_no": 1}, ('"audio"', "음악 묶음(music)")),
        ({"schema_version_no": 1}, ("bundle_type", "음악 묶음(music)")),
        ({"bundle_type": "music", "schema_version_no": 1}, ("(1)", "받는 번호는 2")),
        ({"bundle_type": "music"}, ("schema_version_no", "받는 번호는 2")),
    ],
)
def test_kind_or_version_error_of_a_music_bundle(
    manifest: dict[str, object], words: tuple[str, ...]
) -> None:
    error = kind_or_version_error(manifest, **MUSIC, accepted=2)

    assert error is not None
    assert error.file == MANIFEST_FILE
    assert error.line_no is None
    for word in words:
        assert word in error.reason


def test_kind_is_checked_before_the_version() -> None:
    error = kind_or_version_error(
        {"bundle_type": "book", "schema_version_no": 9}, **MUSIC, accepted=2
    )

    assert error is not None
    assert "bundle_type" in error.reason
    assert "schema_version_no" not in error.reason


# --- 묶음을 검사하는 도구(BundleChecker) -------------------------------------------------


def read_bundle(
    *,
    jsonl_files: dict[str, list[JsonLine]] | None = None,
    vector_files: dict[str, list[VectorRow]] | None = None,
    errors: tuple[BundleError, ...] = (),
) -> ReadBundle:
    return ReadBundle(
        manifest_read=True,
        manifest={},
        jsonl_files=jsonl_files or {},
        vector_files=vector_files or {},
        errors=errors,
    )


def checker(bundle: ReadBundle | None = None, *, noun: str = "구간") -> BundleChecker:
    return BundleChecker(bundle or read_bundle(), REGISTERED, noun=noun)


def segment_lines(*ids: object) -> list[JsonLine]:
    return [JsonLine(line_no=number, value={"id": id_}) for number, id_ in enumerate(ids, 1)]


def test_embedding_models_matching_the_registered_ones_are_accepted() -> None:
    check = checker()

    models = check.check_embedding_models(
        {"embedding_models": [{"name": "muq-mulan", "dim": 512}]}, check.reporter(MANIFEST_FILE)
    )

    assert check.errors == []
    assert dict(models.accepted) == {"muq-mulan": 512}
    assert list(models.named) == ["muq-mulan"]
    assert models.unregistered == frozenset()
    assert models.complete


@pytest.mark.parametrize(
    ("items", "words"),
    [
        ([{"name": "MuQ-MuLan", "dim": 512}], ('"MuQ-MuLan"',)),
        ([{"name": "muq-mulan ", "dim": 512}], ('"muq-mulan "',)),
        ([{"name": "muq-mulan", "dim": 256}], ("256", "512")),
        ([{"name": "muq-mulan", "dim": 512}, {"name": "muq-mulan", "dim": 512}], ("두 번",)),
        ([], ("빈 목록", "모든 구간에")),
    ],
)
def test_embedding_models_are_compared_letter_by_letter_with_the_registered_ones(
    items: list[object], words: tuple[str, ...]
) -> None:
    check = checker()

    check.check_embedding_models({"embedding_models": items}, check.reporter(MANIFEST_FILE))

    assert len(check.errors) == 1
    assert check.errors[0].file == MANIFEST_FILE
    assert check.errors[0].line_no is None
    for word in words:
        assert word in check.errors[0].reason


def test_empty_embedding_models_of_a_book_bundle_keeps_the_reason() -> None:
    check = checker(noun="장면")

    check.check_embedding_models({"embedding_models": []}, check.reporter(MANIFEST_FILE))

    assert [error.reason for error in check.errors] == [
        "embedding_models가 빈 목록입니다. "
        "모든 장면에 벡터가 있어야 하므로 모델을 하나 이상 적어야 합니다."
    ]


def test_embedding_files_pair_with_embedding_models() -> None:
    check = checker()
    report = check.reporter(MANIFEST_FILE)
    models = check.check_embedding_models(
        {"embedding_models": [{"name": "muq-mulan", "dim": 512}]}, report
    )

    paired = check.check_embedding_files({"embeddings": {"muq-mulan": VECTORS}}, models, report)
    assert check.errors == []
    assert dict(paired) == {"muq-mulan": ModelFile(file=VECTORS, dim=512)}

    check.check_embedding_files({"embeddings": {"test-random": "x.parquet"}}, models, report)
    reasons = [error.reason for error in check.errors]
    assert len(reasons) == 2
    assert '"muq-mulan"' in reasons[0]
    assert '"test-random"' in reasons[1]


def test_vector_file_reports_unknown_missing_and_repeated_items_with_their_ids() -> None:
    lines = segment_lines("a1", "a2", "b1", "c1")
    rows = [
        VectorRow(id="a1", embedding=scaled(1.0)),
        VectorRow(id="a2", embedding=scaled(2.0)),
        VectorRow(id="zz", embedding=scaled(1.0)),
        VectorRow(id="c1", embedding=scaled(1.0)),
        VectorRow(id="c1", embedding=scaled(1.0)),
    ]
    check = checker(read_bundle(jsonl_files={SEGMENTS: lines}, vector_files={VECTORS: rows}))
    ids = read_item_ids(lines, has_unread_lines=False, max_id_bytes=200)

    result = check.check_vector_file(ModelFile(file=VECTORS, dim=4), rows, ids)

    assert {error.file for error in check.errors} == {VECTORS}
    assert {error.line_no for error in check.errors} == {None}
    assert [error.reason for error in check.errors] == [
        '없는 구간("zz")을 가리키는 행이 있습니다. 구간 파일에 그 id의 구간이 없습니다.',
        '구간 "c1"의 벡터가 2개 있습니다. 구간마다 하나씩 있어야 합니다.',
        '구간 "b1"의 벡터가 없습니다. 모든 구간에 모델마다 벡터가 하나씩 있어야 합니다.',
    ]
    assert set(result.vectors) == {"a1", "a2", "c1"}
    assert result.normalized == 1


def test_vector_file_reasons_of_a_book_bundle_are_kept() -> None:
    lines = [JsonLine(line_no=1, value={"id": "s1"}), JsonLine(line_no=2, value={"id": "s2"})]
    rows = [
        VectorRow(id=3, embedding=scaled(1.0)),
        VectorRow(id="s1", embedding=[math.nan, 0.0, 0.0, 0.0]),
    ]
    check = checker(noun="장면")

    check.check_vector_file(
        ModelFile(file=VECTORS, dim=4),
        rows,
        read_item_ids(lines, has_unread_lines=False, max_id_bytes=200),
    )

    assert [error.reason for error in check.errors] == [
        "id 열에 문자열이 아닌 값(3)이 있습니다. id 열에는 장면의 ID를 적어야 합니다.",
        '장면 "s1"의 벡터에 NaN이나 무한대가 있습니다.',
    ]


def test_vectors_of_every_model_and_the_normalized_count_per_file() -> None:
    lines = segment_lines("a1", "a2")
    rows = [VectorRow(id="a1", embedding=scaled(3.0)), VectorRow(id="a2", embedding=scaled(0.5))]
    check = checker(read_bundle(jsonl_files={SEGMENTS: lines}, vector_files={VECTORS: rows}))
    ids = read_item_ids(lines, has_unread_lines=False, max_id_bytes=200)

    embeddings = check.check_vectors({"muq-mulan": ModelFile(file=VECTORS, dim=4)}, ids)

    assert check.errors == []
    assert embeddings is not None
    assert set(embeddings) == {"muq-mulan"}
    assert set(embeddings["muq-mulan"]) == {"a1", "a2"}
    assert check.normalized_embeddings() == (NormalizedEmbeddings(file=VECTORS, count=2),)


def test_vectors_are_none_when_a_vector_file_was_not_read() -> None:
    error = BundleError(file=VECTORS, reason="읽지 못했습니다.")
    check = checker(read_bundle(errors=(error,)))

    embeddings = check.check_vectors(
        {"muq-mulan": ModelFile(file=VECTORS, dim=4)}, UNKNOWN_ITEM_IDS
    )

    # 어댑터가 이미 그 파일의 오류를 올렸으므로 더하지 않는다.
    assert embeddings is None
    assert check.errors == []


def test_item_ids_too_long_unstorable_and_repeated() -> None:
    long_id = "가" * 67  # UTF-8로 201바이트
    lines = segment_lines("a1", long_id, "a1", "b\x00", 7)

    ids = read_item_ids(lines, has_unread_lines=False, max_id_bytes=200)

    assert list(ids.known) == ["a1"]
    assert ids.too_long == frozenset({long_id})
    assert ids.repeated == frozenset({"a1"})
    assert not ids.complete
    assert (
        read_item_ids(segment_lines("a1"), has_unread_lines=True, max_id_bytes=200).complete
        is False
    )
    assert read_item_ids(segment_lines("a1"), has_unread_lines=False, max_id_bytes=200).complete


def test_item_id_that_is_too_long_or_repeated_is_one_error_on_its_line() -> None:
    check = checker()
    first_line_of: dict[str, int] = {}
    long_id = "가" * 67

    found = [
        check.check_item_id(
            {"id": item_id},
            line_no,
            first_line_of,
            check.reporter(SEGMENTS, line_no),
            max_id_bytes=200,
        )
        for line_no, item_id in enumerate(["a1", long_id, "a1"], 1)
    ]

    assert found == ["a1", None, "a1"]
    assert first_line_of == {"a1": 1, long_id: 2}
    assert [(error.line_no, error.reason) for error in check.errors] == [
        (2, "id가 UTF-8로 201바이트입니다. 구간의 id는 200바이트 이하여야 합니다."),
        (
            3,
            'id("a1")가 1번째 줄의 구간과 중복됩니다. '
            "구간의 id는 묶음 안에서 겹치지 않아야 합니다.",
        ),
    ]


def test_ignored_fields_are_collected_once_per_file_in_the_order_found() -> None:
    check = checker()

    check.note_ignored(SEGMENTS, {"id": "a1", "note": 1, "snippet_count": 2}, frozenset({"id"}), "")
    check.note_ignored(SEGMENTS, {"note": 3}, frozenset({"id"}), "")
    check.note_embedding_models_ignored(
        {"embedding_models": [{"name": "m", "dim": 4, "revision": "r1"}, 3, {"revision": "r2"}]}
    )

    assert check.ignored_fields() == (
        IgnoredField(file=SEGMENTS, field="note"),
        IgnoredField(file=SEGMENTS, field="snippet_count"),
        IgnoredField(file=MANIFEST_FILE, field="embedding_models.revision"),
    )


def test_file_that_the_reader_dropped_without_an_error_is_reported_once() -> None:
    dropped = checker()
    reported = checker(read_bundle(errors=(BundleError(file=SEGMENTS, reason="읽지 못했습니다."),)))

    assert dropped.read_lines(SEGMENTS) is None
    assert dropped.read_vector_rows(VECTORS) is None
    assert reported.read_lines(SEGMENTS) is None

    assert dropped.errors == [
        BundleError(file=SEGMENTS, reason="묶음에서 이 파일을 읽지 못했습니다."),
        BundleError(file=VECTORS, reason="묶음에서 이 파일을 읽지 못했습니다."),
    ]
    assert reported.errors == []


def test_unread_line_numbers_of_a_file_are_listed_once() -> None:
    errors = (
        BundleError(file=SEGMENTS, reason="깨진 줄", line_no=4),
        BundleError(file=SEGMENTS, reason="깨진 줄", line_no=2),
        BundleError(file=SEGMENTS, reason="또", line_no=4),
        BundleError(file=SEGMENTS, reason="파일"),
        BundleError(file="tracks.jsonl", reason="깨진 줄", line_no=1),
    )
    check = checker(read_bundle(jsonl_files={SEGMENTS: []}, errors=errors))

    assert check.unread_line_nos(SEGMENTS) == [4, 2]
    assert check.read_lines(SEGMENTS) == []
    assert check.errors == []
