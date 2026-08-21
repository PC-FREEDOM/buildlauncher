"""
ビルドログを解析し、足りていない依存関係
(ヘッダファイル・コマンド・pkg-config/Mesonの依存モジュール・
共有ライブラリ・CMakeモジュール・Pythonモジュールなど)を推測して、
apt-file を使って対応するDebianパッケージ名を検索するモジュール。

注意: これはログのパターンマッチによる「推測」であり、100%正確では
ありません。最終的にインストールするかどうかはユーザーが確認します。
"""
import re
import shutil
import subprocess

# Rustツールチェイン自体のバージョンが古く、依存クレートの要求を
# 満たせていないケース。これは apt パッケージの過不足ではないので、
# 通常の依存パッケージ解決とは別の診断として扱う。
RUST_TOOLCHAIN_TOO_OLD_PATTERN = re.compile(
    r"error: rustc ([\d.]+) is not supported by the following packages"
)


def detect_rust_toolchain_issue(log_text: str):
    """
    'rustc X.Y.Z is not supported by ...' のような、インストール済みの
    Rustツールチェインのバージョンが依存クレートの要求を満たしていない
    ケースを検出する。

    戻り値: 検出した現在の rustc バージョン文字列、または None
    """
    match = RUST_TOOLCHAIN_TOO_OLD_PATTERN.search(log_text)
    if match:
        return match.group(1)
    return None


# (種類, 正規表現, 説明) のリスト。
# 正規表現のグループ1が「足りないもの」の名前になるようにする。
PATTERNS = [
    ("header",
     re.compile(r'fatal error:\s*([^\s:]+\.h(?:h|pp|xx)?):\s*No such file or directory'),
     "ヘッダファイル"),
    ("command_bash",
     re.compile(r'bash:\s*(?:line \d+:\s*)?(\S+):\s*command not found'),
     "コマンド"),
    ("command_sh",
     re.compile(r'/bin/sh:\s*\d+:\s*(\S+):\s*not found'),
     "コマンド"),
    ("pkgconfig",
     re.compile(r"Package ['\"]?([\w+.\-]+)['\"]?[^\n]*was not found in the pkg-config search path"),
     "pkg-configモジュール"),
    ("pkgconfig2",
     re.compile(r"No package ['\"]([\w+.\-]+)['\"] found"),
     "pkg-configモジュール"),
    ("pkgconfig3",
     re.compile(r"Package ['\"]?([\w+.\-]+)['\"]?, required by ['\"][^'\"]*['\"], not found"),
     "pkg-configモジュール"),
    ("meson_dep",
     re.compile(r'Dependency "([\w+.\-]+)" not found'),
     "依存関係 (Meson)"),
    ("meson_program",
     re.compile(r"Program '([\w.\-]+)' not found or not executable"),
     "コマンド (Meson)"),
    ("library",
     re.compile(r'cannot find -l([\w+.\-]+)'),
     "共有ライブラリ"),
    ("shared_object",
     re.compile(r'([\w.\-]+\.so(?:\.[\d.]+)?):\s*cannot open shared object file'),
     "共有ライブラリ"),
    ("cmake_module",
     re.compile(r'Could NOT find (\w+)'),
     "CMakeモジュール"),
    ("cmake_config",
     re.compile(r'Could not find a package configuration file provided by "(\w+)"'),
     "CMake設定ファイル"),
    ("python_module",
     re.compile(r"ModuleNotFoundError: No module named ['\"]([\w.]+)['\"]"),
     "Pythonモジュール"),
    ("autoconf_macro",
     re.compile(r'possibly undefined macro:\s*(\w+)'),
     "Autoconfマクロ"),
]

# よく使われる autotools マクロ -> それを定義している .m4 ファイルの対応表。
# apt-file はファイルの中身までは検索できないため、主要なものは手動で
# 対応付けておく(このリストに無いマクロは検索してもヒットしないことが多い)。
KNOWN_AUTOCONF_MACRO_FILES = {
    "AC_PROG_INTLTOOL": "aclocal/intltool.m4",
    "IT_PROG_INTLTOOL": "aclocal/intltool.m4",
    "AM_GNU_GETTEXT": "aclocal/gettext.m4",
    "AM_GNU_GETTEXT_VERSION": "aclocal/gettext.m4",
    "AM_ICONV": "aclocal/gettext.m4",
    "GLIB_GNU_GETTEXT": "aclocal/glib-gettext.m4",
    "PKG_CHECK_MODULES": "aclocal/pkg.m4",
    "PKG_PROG_PKG_CONFIG": "aclocal/pkg.m4",
    "LT_INIT": "aclocal/libtool.m4",
    "AC_PROG_LIBTOOL": "aclocal/libtool.m4",
    "AM_PROG_LIBTOOL": "aclocal/libtool.m4",
    "GTK_DOC_CHECK": "aclocal/gtk-doc.m4",
    "AM_PATH_GLIB_2_0": "aclocal/glib-2.0.m4",
    "AX_CHECK_COMPILE_FLAG": "aclocal/ax_check_compile_flag.m4",
}


def extract_missing_items(log_text: str):
    """
    ビルドログのテキストから、足りていなさそうな依存関係の候補を抽出する。

    戻り値: [{"kind", "name", "description", "search_terms": [str, ...]}, ...]
    (name の重複は除去する)
    """
    found = {}
    for kind, pattern, description in PATTERNS:
        for match in pattern.finditer(log_text):
            name = match.group(1)
            key = (kind, name)
            if key in found:
                continue
            found[key] = {
                "kind": kind,
                "name": name,
                "description": description,
                "search_terms": _build_search_terms(kind, name),
            }
    return list(found.values())


def _build_search_terms(kind: str, name: str):
    """種類に応じて apt-file に投げる検索語(候補を複数返す)を組み立てる。"""
    if kind == "header":
        return [name]
    if kind in ("command_bash", "command_sh", "meson_program"):
        base = name.split("/")[-1]
        return [f"bin/{base}"]
    if kind in ("pkgconfig", "pkgconfig2", "pkgconfig3", "meson_dep"):
        return [f"{name}.pc"]
    if kind == "library":
        return [f"lib{name}.so"]
    if kind == "shared_object":
        return [name]
    if kind == "cmake_module":
        # PkgConfig は「.cmakeファイルが無い」のではなく、大抵の場合
        # 「pkg-config コマンド自体が無い」のが原因なので特別扱いする。
        if name.lower() == "pkgconfig":
            return ["bin/pkg-config"]
        return [f"Find{name}.cmake", f"{name}Config.cmake"]
    if kind == "cmake_config":
        return [f"{name}Config.cmake", f"Find{name}.cmake"]
    if kind == "python_module":
        top = name.split(".")[0]
        return [f"dist-packages/{top}", f"site-packages/{top}"]
    if kind == "autoconf_macro":
        filename = KNOWN_AUTOCONF_MACRO_FILES.get(name.upper())
        if filename:
            return [filename]
        return []  # 対応表に無いものは無理に推測しない
    return [name]


def apt_file_is_available() -> bool:
    """apt-file コマンドが使える状態かどうかを調べる。"""
    try:
        subprocess.run(
            ["apt-file", "--version"],
            capture_output=True, timeout=5, check=False,
        )
        return True
    except (FileNotFoundError, subprocess.TimeoutExpired):
        return False


def _is_package_installed(pkg: str) -> bool:
    """dpkgのデータベースを見て、そのパッケージが既にインストール済みか確認する。"""
    try:
        result = subprocess.run(
            ["dpkg-query", "-W", "-f=${Status}", pkg],
            capture_output=True, text=True, timeout=5, check=False,
        )
    except (FileNotFoundError, subprocess.TimeoutExpired):
        return False
    return result.returncode == 0 and "install ok installed" in result.stdout


def search_packages_for_term(term: str, timeout: int = 20):
    """
    `apt-file search --package-only <term>` を実行し、
    ヒットしたパッケージ名のリスト(重複なし、インストール済みは除外)を返す。
    既にインストール済みのパッケージは「これが原因ではない」ため除外する。
    """
    try:
        result = subprocess.run(
            ["apt-file", "search", "--package-only", term],
            capture_output=True, text=True, timeout=timeout, check=False,
        )
    except (FileNotFoundError, subprocess.TimeoutExpired):
        return []

    if result.returncode != 0:
        return []

    packages = []
    seen = set()
    for line in result.stdout.splitlines():
        pkg = line.strip()
        if not pkg or pkg in seen:
            continue
        seen.add(pkg)
        if not _is_package_installed(pkg):
            packages.append(pkg)
    return packages


def resolve_missing_items(log_text: str, failed_cmd: str = None, max_packages_per_item: int = 5):
    """
    ログを解析し、各不足項目について apt-file で候補パッケージを検索する。

    failed_cmd を渡すと、正規表現でのログ解析に加えて「そもそも実行しようと
    したコマンドが PATH 上に存在するか」を直接確認する。これは、bashの
    「command not found」メッセージが日本語などにローカライズされていて
    正規表現にマッチしない場合でも、確実に検出するための保険。

    戻り値: [
        {"kind", "name", "description", "packages": [pkgname, ...]},
        ...
    ]
    packages が空の項目(=パッケージを特定できなかったもの)は除外する。
    """
    items = extract_missing_items(log_text)

    if failed_cmd:
        missing_base = find_missing_base_command(failed_cmd)
        already_found = {it["name"] for it in items if it["kind"] in ("command_bash", "command_sh")}
        if missing_base and missing_base not in already_found:
            items.append({
                "kind": "command_direct",
                "name": missing_base,
                "description": "コマンド",
                "search_terms": [f"bin/{missing_base}"],
            })

    results = []
    for item in items:
        packages = []
        for term in item["search_terms"]:
            for pkg in search_packages_for_term(term):
                if pkg not in packages:
                    packages.append(pkg)
            if packages:
                break  # 最初にヒットした検索語で打ち切る
        if packages:
            results.append({
                "kind": item["kind"],
                "name": item["name"],
                "description": item["description"],
                "packages": packages[:max_packages_per_item],
            })
    return results


def find_missing_base_command(cmd_string: str):
    """
    ビルドステップのコマンド文字列(例: "cargo build --release")の
    先頭コマンドが、そもそも PATH 上に存在するかどうかを直接確認する。

    if/then や && のような複雑なシェル構文を含む場合は対象外として
    None を返す(正規表現ベースの解析に任せる)。

    戻り値: 見つからなかったコマンド名(str)、または None(存在する/判定対象外)
    """
    stripped = cmd_string.strip()
    if not stripped:
        return None

    first_token = stripped.split(maxsplit=1)[0]

    # シンプルな1コマンド(英数字・./-のみ)とみなせる場合のみ対象にする。
    # "if", "test", "cd" 等のシェル組み込みコマンドは PATH 上に無いので除外。
    if not re.fullmatch(r"[\w./\-]+", first_token):
        return None
    if first_token in ("test", "if", "cd", "true", "false", "[", "["):
        return None
    if "/" in first_token:
        # "./configure" のようなパス指定コマンドは対象外。
        # (実行ディレクトリの解決が絡んで誤検知しやすいうえ、通常は
        # 前段のビルドステップで生成される前提のファイルなので、
        # 「存在しない」と決めつけるべきではない)
        return None

    if shutil.which(first_token) is None:
        return first_token
    return None
