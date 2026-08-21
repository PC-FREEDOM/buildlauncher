"""
zip / tar 形式の圧縮ファイルを展開し、ビルド対象のプロジェクトフォルダ
として扱えるようにするモジュール。
"""
import os
import tarfile
import zipfile

# 長い拡張子から先に判定する(.tar.gz を .gz と誤判定しないように)
ARCHIVE_EXTENSIONS = (".tar.gz", ".tar.bz2", ".tar.xz", ".tgz", ".tar", ".zip")


def is_supported_archive(path: str) -> bool:
    """拡張子から、対応している圧縮ファイルかどうかを判定する。"""
    lower = path.lower()
    return lower.endswith(ARCHIVE_EXTENSIONS)


def archive_stem(path: str) -> str:
    """拡張子を除いたファイル名(展開先フォルダ名の候補)を返す。"""
    name = os.path.basename(path)
    lower = name.lower()
    for ext in ARCHIVE_EXTENSIONS:
        if lower.endswith(ext):
            return name[: -len(ext)]
    return os.path.splitext(name)[0]


def default_extract_dir(archive_path: str) -> str:
    """圧縮ファイルと同じ場所に、ファイル名(拡張子抜き)のフォルダを作る想定のパス。"""
    parent = os.path.dirname(os.path.abspath(archive_path))
    return os.path.join(parent, archive_stem(archive_path))


def _is_within_directory(directory: str, target: str) -> bool:
    """target が directory の外にはみ出していないかを確認する(zip-slip対策)。"""
    abs_directory = os.path.abspath(directory)
    abs_target = os.path.abspath(target)
    return os.path.commonpath([abs_directory, abs_target]) == abs_directory


def extract_archive(archive_path: str, dest_dir: str) -> None:
    """
    archive_path を dest_dir に展開する。
    dest_dir が既に存在する場合の削除確認などは呼び出し側(UI側)の責任とする。
    """
    os.makedirs(dest_dir, exist_ok=True)
    lower = archive_path.lower()

    if lower.endswith(".zip"):
        with zipfile.ZipFile(archive_path) as zf:
            for member in zf.namelist():
                target_path = os.path.join(dest_dir, member)
                if not _is_within_directory(dest_dir, target_path):
                    raise ValueError(f"安全でないパスが含まれています: {member}")
            zf.extractall(dest_dir)
    elif lower.endswith((".tar.gz", ".tgz", ".tar.bz2", ".tar.xz", ".tar")):
        with tarfile.open(archive_path) as tf:
            for member in tf.getmembers():
                target_path = os.path.join(dest_dir, member.name)
                if not _is_within_directory(dest_dir, target_path):
                    raise ValueError(f"安全でないパスが含まれています: {member.name}")
            tf.extractall(dest_dir)
    else:
        raise ValueError(
            "対応していない圧縮形式です(.zip / .tar.gz / .tar.bz2 / .tar.xz / .tar のみ対応)"
        )


def find_project_root(extracted_dir: str) -> str:
    """
    展開先の中身が「単一のフォルダだけ」の場合(GitHubのZIPダウンロード等で
    よくあるパターン)、そのフォルダを実際のプロジェクトルートとみなして返す。
    それ以外の場合はそのまま extracted_dir を返す。
    """
    try:
        entries = [e for e in os.listdir(extracted_dir) if not e.startswith(".")]
    except OSError:
        return extracted_dir

    if len(entries) == 1:
        candidate = os.path.join(extracted_dir, entries[0])
        if os.path.isdir(candidate):
            return candidate

    return extracted_dir
