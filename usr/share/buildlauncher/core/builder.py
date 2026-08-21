"""
検出したビルドシステムの種類に応じて、実行すべきコマンドの手順(レシピ)を組み立てるモジュール。
"""
import os


def get_build_steps(build_type: str, project_dir: str):
    """
    build_type と project_dir から、実行すべきビルド手順のリストを返す。

    戻り値: [{"name": str, "cmd": str, "cwd": str}, ...]
        name: GUI に表示するステップ名
        cmd : 実行するシェルコマンド文字列 (bash -c で実行される)
        cwd : そのコマンドを実行する作業ディレクトリ
    """
    nproc = os.cpu_count() or 4

    steps_map = {
        "cmake": [
            {"name": "CMake 設定", "cmd": "cmake -S . -B build", "cwd": project_dir},
            {"name": "ビルド実行", "cmd": f"cmake --build build -j{nproc}", "cwd": project_dir},
        ],
        "meson": [
            {"name": "Meson 設定", "cmd": "meson setup build", "cwd": project_dir},
            {"name": "ビルド実行 (ninja)", "cmd": f"ninja -C build -j{nproc}", "cwd": project_dir},
        ],
        "autotools": [
            {
                "name": "configure の生成",
                "cmd": "if [ -f configure.ac ] || [ -f configure.in ]; then autoreconf -fi; fi",
                "cwd": project_dir,
            },
            {"name": "configure の実行", "cmd": "./configure", "cwd": project_dir},
            {"name": "ビルド実行 (make)", "cmd": f"make -j{nproc}", "cwd": project_dir},
        ],
        "make": [
            {"name": "ビルド実行 (make)", "cmd": f"make -j{nproc}", "cwd": project_dir},
        ],
        "cargo": [
            {"name": "ビルド実行 (cargo build --release)", "cmd": "cargo build --release", "cwd": project_dir},
        ],
        "npm": [
            {"name": "依存関係インストール (npm install)", "cmd": "npm install", "cwd": project_dir},
            {"name": "ビルド実行 (npm run build)", "cmd": "npm run build --if-present", "cwd": project_dir},
        ],
        "python": [
            {"name": "ビルド/インストール (pip install)", "cmd": "pip install --user .", "cwd": project_dir},
        ],
        "gradle": [
            {"name": "ビルド実行 (gradlew build)", "cmd": "./gradlew build", "cwd": project_dir},
        ],
        "maven": [
            {"name": "ビルド実行 (mvn package)", "cmd": "mvn package", "cwd": project_dir},
        ],
    }

    return steps_map.get(build_type, [])
