"""
プロジェクトフォルダの中身を調べて、使われているビルドシステムを推測するモジュール。
"""
from pathlib import Path

# (ビルドタイプ, 目印になるファイル名のリスト) の優先順位付きリスト。
# 上にあるものほど優先して判定する(CMake/Meson等のプロジェクトは
# 補助的にMakefileを含むことがあるため、genericなmakeは最後に置く)。
DETECTION_RULES = [
    ("cmake", ["CMakeLists.txt"]),
    ("meson", ["meson.build"]),
    ("cargo", ["Cargo.toml"]),
    ("gradle", ["build.gradle", "build.gradle.kts"]),
    ("maven", ["pom.xml"]),
    ("npm", ["package.json"]),
    ("python", ["pyproject.toml", "setup.py"]),
    ("autotools", ["configure", "configure.ac", "configure.in"]),
    ("make", ["Makefile", "makefile", "GNUmakefile"]),
]

# 探索時に潜らない(無視する)ディレクトリ名。
IGNORED_DIR_NAMES = {
    ".git", ".svn", ".hg", ".idea", ".vscode",
    "node_modules", "__pycache__", "build", "dist",
    ".venv", "venv", "target",
}


def detect_build_system(project_dir: str):
    """
    project_dir 直下を調べてビルドシステムの種類を推測する。

    戻り値:
        (build_type, matched_files)
        build_type: 検出できたビルドシステム名 (例: "cmake")。検出できなければ None。
        matched_files: 判定の根拠になったファイル名のリスト。
    """
    p = Path(project_dir)
    if not p.is_dir():
        return None, []

    try:
        entries = {f.name for f in p.iterdir()}
    except OSError:
        return None, []

    for build_type, marker_files in DETECTION_RULES:
        matched = [name for name in marker_files if name in entries]
        if matched:
            return build_type, matched

    return None, []


def find_build_candidates(start_dir: str, max_depth: int = 3):
    """
    start_dir 自身にはビルドシステムのマーカーが見つからなかった場合に、
    数階層下まで探索してビルド対象になりそうなディレクトリを探す。

    (圧縮ファイルを展開したら、実際のソースコードが1〜2階層下の
    サブフォルダに入っていた、というケースに対応するための関数)

    戻り値: [(directory, build_type, matched_files), ...] (浅い階層順)
    見つかった候補の下はそれ以上潜らない(プロジェクトの入れ子を避けるため)。
    """
    import os

    candidates = []
    start_dir = os.path.abspath(start_dir)

    for root, dirs, _files in os.walk(start_dir):
        rel = os.path.relpath(root, start_dir)
        depth = 0 if rel == "." else rel.count(os.sep) + 1

        dirs[:] = [
            d for d in dirs
            if not d.startswith(".") and d not in IGNORED_DIR_NAMES
        ]

        if depth >= max_depth:
            dirs[:] = []  # これ以上下へは潜らない

        if root == start_dir:
            continue  # 呼び出し側で既にチェック済み

        build_type, matched = detect_build_system(root)
        if build_type:
            candidates.append((root, build_type, matched))
            dirs[:] = []  # この下はこれ以上探索しない

    candidates.sort(key=lambda c: c[0].count(os.sep))
    return candidates
