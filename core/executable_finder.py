"""
ビルドが完了した後、新しく作られた実行可能ファイルを探すモジュール。

ビルド(コンパイル)しただけでは、生成された実行ファイルは
プロジェクトフォルダの中に置かれるだけで、アプリケーションメニューには
何も登録されない。ユーザーが手で探し回らなくて済むように、ビルド開始
時刻より後に作られた/更新された実行可能ファイルをヒューリスティックに
探す。
"""
import os
import stat

# 探索時に潜らない(無視する)ディレクトリ名。
# CMakeFiles配下にはコンパイラの動作確認用の使い捨てバイナリが大量にできる
# ため、成果物としては扱わない。
IGNORED_DIR_NAMES = {
    ".git", ".svn", ".hg", "node_modules", "__pycache__",
    ".venv", "venv", "CMakeFiles",
}

# ビルド成果物の「本体」とは言えない実行可能ファイル名(除外リスト)
IGNORED_FILE_NAMES = {
    "configure", "autogen.sh", "gradlew", "mvnw", "config.guess",
    "config.sub", "install-sh", "missing", "compile", "depcomp",
    "libtool", "ltmain.sh", "config.status",
}

# 実行ファイルとしては扱わない拡張子・パターン
IGNORED_SUFFIXES = (".a", ".o", ".la", ".lo", ".dylib", ".dll", ".pyc", ".sh")


def _looks_like_library_or_script(name: str) -> bool:
    lower = name.lower()
    if ".so" in lower:  # libfoo.so, libfoo.so.1.2.3 のようなケースも含めて除外
        return True
    return lower.endswith(IGNORED_SUFFIXES)


def _is_executable_file(path: str) -> bool:
    try:
        st = os.stat(path)
    except OSError:
        return False
    if not stat.S_ISREG(st.st_mode):
        return False
    return bool(st.st_mode & (stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH))


def find_new_executables(project_dir: str, since_timestamp: float, max_depth: int = 4):
    """
    project_dir 以下を探索し、実行可能ファイルを探す。

    まず since_timestamp(エポック秒)以降に作られた/更新されたものを優先的に
    探す(今回のビルドで新しく作られたものである可能性が高いため)。
    増分ビルドでソースに変更が無く、何も再コンパイルされなかった場合は
    見つからないので、その場合は時刻を問わず候補を探す(ビルド自体は
    成功しているので、既存の実行ファイルは有効なはずという判断)。

    戻り値: 実行ファイルの絶対パスのリスト(浅い階層順)
    """
    fresh = _scan_executables(project_dir, max_depth, since_timestamp)
    if fresh:
        return fresh
    return _scan_executables(project_dir, max_depth, since_timestamp=None)


def _scan_executables(project_dir: str, max_depth: int, since_timestamp):
    results = []
    project_dir = os.path.abspath(project_dir)

    for root, dirs, files in os.walk(project_dir):
        rel = os.path.relpath(root, project_dir)
        depth = 0 if rel == "." else rel.count(os.sep) + 1
        if depth >= max_depth:
            dirs[:] = []
        dirs[:] = [d for d in dirs if d not in IGNORED_DIR_NAMES]

        for name in files:
            if name in IGNORED_FILE_NAMES or _looks_like_library_or_script(name):
                continue

            path = os.path.join(root, name)
            if not _is_executable_file(path):
                continue

            if since_timestamp is not None:
                try:
                    mtime = os.path.getmtime(path)
                except OSError:
                    continue
                if mtime < since_timestamp:
                    continue

            results.append(path)

    results.sort(key=lambda p: (p.count(os.sep), p))
    return results
