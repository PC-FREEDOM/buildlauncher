"""
ビルドランチャーのメインウィンドウ。

- ソースコードのフォルダを選ぶ
- ビルド方式(CMake/Meson/Autotools/Make/Cargo/npm/Python/Gradle/Maven)を自動検出
- 「ビルド開始」でビルドコマンドを順番に実行し、ログをリアルタイム表示する
"""
import os
import shutil
import time

from PySide6.QtCore import QProcess
from PySide6.QtGui import QFont, QTextCursor
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QComboBox,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from core.archive_extractor import (
    default_extract_dir,
    extract_archive,
    find_project_root,
    is_supported_archive,
)
from core.builder import get_build_steps
from core.detector import detect_build_system, find_build_candidates
from core.executable_finder import find_new_executables
from core.dependency_resolver import (
    apt_file_is_available,
    detect_rust_toolchain_issue,
    resolve_missing_items,
)
from ui.dependency_dialog import DependencyDialog

# コンボボックスに表示する選択肢 (内部キー: 表示ラベル)
BUILD_TYPE_LABELS = {
    "auto": "自動検出",
    "cmake": "CMake",
    "meson": "Meson",
    "autotools": "Autotools (configure)",
    "make": "Make",
    "cargo": "Cargo (Rust)",
    "npm": "npm (Node.js)",
    "python": "Python (pip/setup.py)",
    "gradle": "Gradle",
    "maven": "Maven",
}


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("ビルドランチャー")
        self.resize(900, 650)

        self.project_dir = ""
        self.detected_type = None
        self.build_steps = []
        self.current_step_index = -1
        self.process = None
        self.install_process = None
        self._build_start_time = 0.0
        self.found_executables = []

        self._build_ui()

    # ------------------------------------------------------------------
    # UI 構築
    # ------------------------------------------------------------------
    def _build_ui(self):
        central = QWidget()
        self.setCentralWidget(central)
        layout = QVBoxLayout(central)

        # --- パス選択行 ---
        path_row = QHBoxLayout()
        path_row.addWidget(QLabel("ソースコードの場所:"))
        self.path_edit = QLineEdit()
        self.path_edit.setPlaceholderText(
            "ビルドしたいプロジェクトのフォルダを指定してください"
        )
        self.path_edit.textChanged.connect(self._on_path_changed)
        path_row.addWidget(self.path_edit, 1)
        browse_btn = QPushButton("フォルダを選択...")
        browse_btn.clicked.connect(self._browse_folder)
        path_row.addWidget(browse_btn)
        archive_btn = QPushButton("圧縮ファイルを開く...")
        archive_btn.clicked.connect(self._open_archive)
        path_row.addWidget(archive_btn)
        layout.addLayout(path_row)

        # --- 検出結果 & ビルド方式選択 ---
        detect_row = QHBoxLayout()
        self.detect_label = QLabel("フォルダを選ぶと自動でビルド方式を検出します")
        detect_row.addWidget(self.detect_label, 1)
        detect_row.addWidget(QLabel("ビルド方式:"))
        self.type_combo = QComboBox()
        for key, label in BUILD_TYPE_LABELS.items():
            self.type_combo.addItem(label, userData=key)
        detect_row.addWidget(self.type_combo)
        layout.addLayout(detect_row)

        self.auto_build_checkbox = QCheckBox("検出できたら自動的にビルドを開始する")
        self.auto_build_checkbox.setChecked(True)
        layout.addWidget(self.auto_build_checkbox)

        # --- 操作ボタン行 ---
        btn_row = QHBoxLayout()
        self.build_btn = QPushButton("ビルド開始")
        self.build_btn.clicked.connect(lambda: self._start_build())
        btn_row.addWidget(self.build_btn)

        self.stop_btn = QPushButton("停止")
        self.stop_btn.setEnabled(False)
        self.stop_btn.clicked.connect(self._stop_build)
        btn_row.addWidget(self.stop_btn)

        self.run_btn = QPushButton("実行")
        self.run_btn.setEnabled(False)
        self.run_btn.clicked.connect(self._run_executable)
        btn_row.addWidget(self.run_btn)

        clear_btn = QPushButton("ログをクリア")
        clear_btn.clicked.connect(lambda: self.log_view.clear())
        btn_row.addWidget(clear_btn)

        save_btn = QPushButton("ログを保存")
        save_btn.clicked.connect(self._save_log)
        btn_row.addWidget(save_btn)

        btn_row.addStretch(1)
        self.status_label = QLabel("待機中")
        btn_row.addWidget(self.status_label)
        layout.addLayout(btn_row)

        # --- ログ表示 ---
        self.log_view = QTextEdit()
        self.log_view.setReadOnly(True)
        mono_font = QFont("Monospace")
        mono_font.setStyleHint(QFont.StyleHint.TypeWriter)
        self.log_view.setFont(mono_font)
        self.log_view.setStyleSheet(
            "QTextEdit { background-color: #1e1e1e; color: #dcdcdc; }"
        )
        layout.addWidget(self.log_view, 1)

    # ------------------------------------------------------------------
    # フォルダ選択・自動検出
    # ------------------------------------------------------------------
    def _browse_folder(self):
        folder = QFileDialog.getExistingDirectory(self, "ソースコードのフォルダを選択")
        if folder:
            self.path_edit.setText(folder)

    def _open_archive(self):
        archive_path, _ = QFileDialog.getOpenFileName(
            self,
            "圧縮ファイルを選択",
            "",
            "圧縮ファイル (*.zip *.tar.gz *.tgz *.tar.bz2 *.tar.xz *.tar);;すべてのファイル (*)",
        )
        if not archive_path:
            return

        if not is_supported_archive(archive_path):
            QMessageBox.warning(
                self,
                "エラー",
                "対応していない圧縮形式です。\n"
                "(.zip / .tar.gz / .tar.bz2 / .tar.xz / .tar のみ対応しています)",
            )
            return

        dest_dir = default_extract_dir(archive_path)
        need_extract = True

        if os.path.exists(dest_dir):
            reply = QMessageBox.question(
                self,
                "確認",
                f"展開先のフォルダが既にあります:\n{dest_dir}\n\n"
                "「Yes」: 削除してから展開し直す\n"
                "「No」: 既存のフォルダをそのまま使う(再展開しない)",
                QMessageBox.StandardButton.Yes
                | QMessageBox.StandardButton.No
                | QMessageBox.StandardButton.Cancel,
                QMessageBox.StandardButton.Cancel,
            )
            if reply == QMessageBox.StandardButton.Cancel:
                return
            if reply == QMessageBox.StandardButton.No:
                need_extract = False
            else:
                try:
                    shutil.rmtree(dest_dir)
                except OSError as e:
                    QMessageBox.critical(
                        self, "エラー", f"既存フォルダの削除に失敗しました:\n{e}"
                    )
                    return

        if need_extract:
            try:
                extract_archive(archive_path, dest_dir)
            except Exception as e:
                QMessageBox.critical(self, "エラー", f"展開に失敗しました:\n{e}")
                return

        project_root = find_project_root(dest_dir)
        self.path_edit.setText(project_root)
        self._append_log(
            f"\n=== 「{os.path.basename(archive_path)}」を展開しました: {project_root} ===\n"
        )

    def _on_path_changed(self, text):
        self.project_dir = text.strip()
        if not self.project_dir or not os.path.isdir(self.project_dir):
            self.detected_type = None
            self.detect_label.setText("フォルダを選ぶと自動でビルド方式を検出します")
            return

        build_type, matched_files = detect_build_system(self.project_dir)

        if not build_type:
            # 直下に無ければ、数階層下まで探してみる
            candidates = find_build_candidates(self.project_dir)
            if len(candidates) == 1:
                root, _bt, _mf = candidates[0]
                self.path_edit.setText(root)  # 再帰的に textChanged が発火する
                return
            if len(candidates) > 1:
                chosen = self._ask_which_project(candidates)
                if chosen:
                    self.path_edit.setText(chosen)
                else:
                    self.detected_type = None
                    self.detect_label.setText(
                        "複数のプロジェクト候補が見つかりました。"
                        "フォルダを選び直してください"
                    )
                return

        self.detected_type = build_type
        if build_type:
            label = BUILD_TYPE_LABELS.get(build_type, build_type)
            files = ", ".join(matched_files)
            self.detect_label.setText(f"検出結果: {label}({files} を発見)")
            index = self.type_combo.findData(build_type)
            if index >= 0:
                self.type_combo.setCurrentIndex(index)

            if self.auto_build_checkbox.isChecked() and not self._is_building():
                self._start_build()
        else:
            self.detect_label.setText(
                "ビルド方式を自動検出できませんでした。手動で選択してください"
            )
            self.type_combo.setCurrentIndex(0)  # 「自動検出」のまま

    def _ask_which_project(self, candidates):
        """複数のビルド候補が見つかった場合、選択肢を出してユーザーに選ばせる。"""
        base = self.project_dir
        items = []
        paths = []
        for root, build_type, _matched in candidates:
            rel = os.path.relpath(root, base)
            label = BUILD_TYPE_LABELS.get(build_type, build_type)
            items.append(f"{rel}  ({label})")
            paths.append(root)

        item, ok = QInputDialog.getItem(
            self,
            "プロジェクトを選択",
            "複数のビルド対象候補が見つかりました。どれを使いますか?",
            items,
            0,
            False,
        )
        if ok and item:
            return paths[items.index(item)]
        return None

    def _is_building(self):
        return (
            self.process is not None
            and self.process.state() != QProcess.ProcessState.NotRunning
        )

    # ------------------------------------------------------------------
    # ビルド実行
    # ------------------------------------------------------------------
    def _start_build(self, clear_log: bool = True):
        if not self.project_dir or not os.path.isdir(self.project_dir):
            QMessageBox.warning(self, "エラー", "有効なソースコードのフォルダを選択してください。")
            return

        selected_type = self.type_combo.currentData()
        build_type = self.detected_type if selected_type == "auto" else selected_type

        if not build_type:
            QMessageBox.warning(
                self,
                "エラー",
                "ビルド方式を検出できませんでした。「ビルド方式」から手動で選択してください。",
            )
            return

        self.build_steps = get_build_steps(build_type, self.project_dir)
        if not self.build_steps:
            QMessageBox.warning(self, "エラー", "このビルド方式の手順を組み立てられませんでした。")
            return

        if clear_log:
            self.log_view.clear()
        self._append_log(
            f"\n=== ビルド開始: {BUILD_TYPE_LABELS.get(build_type, build_type)} ===\n"
        )
        self.current_step_index = -1
        self.build_btn.setEnabled(False)
        self.stop_btn.setEnabled(True)
        self.run_btn.setEnabled(False)
        self.found_executables = []
        self._build_start_time = time.time() - 1  # 時計の解像度を考慮して少し余裕を持たせる
        self.status_label.setText("ビルド中...")
        self._run_next_step()

    def _run_next_step(self):
        self.current_step_index += 1
        if self.current_step_index >= len(self.build_steps):
            self._append_log("\n=== ビルド成功 ===\n")
            self.status_label.setText("成功")
            self._on_build_succeeded()
            self._finish_build()
            return

        step = self.build_steps[self.current_step_index]
        self._append_log(f"\n--- {step['name']} ---\n$ {step['cmd']}\n")

        self.process = QProcess(self)
        self.process.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
        self.process.setWorkingDirectory(step["cwd"])
        self.process.readyReadStandardOutput.connect(self._on_process_output)
        self.process.finished.connect(self._on_step_finished)
        self.process.errorOccurred.connect(self._on_process_error)
        self.process.start("bash", ["-c", step["cmd"]])

    def _on_process_error(self, error):
        if self.process is None:
            return  # 既に finished 側で処理済み
        self._append_log(f"\n=== コマンドの起動に失敗しました (エラー種別: {error}) ===\n")
        self.status_label.setText("失敗")
        self._finish_build()

    def _on_process_output(self):
        if self.process:
            data = self.process.readAllStandardOutput().data().decode("utf-8", errors="replace")
            self._append_log(data)

    def _on_step_finished(self, exit_code, exit_status):
        if exit_code != 0:
            step = self.build_steps[self.current_step_index]
            self._handle_build_failure(step, exit_code)
            return
        self._run_next_step()

    # ------------------------------------------------------------------
    # 依存パッケージの自動解決 (フェーズ2)
    # ------------------------------------------------------------------
    def _handle_build_failure(self, step, exit_code):
        self._append_log(
            f"\n=== ビルド失敗: 「{step['name']}」で終了コード {exit_code} ===\n"
        )

        log_text = self.log_view.toPlainText()

        rust_version = detect_rust_toolchain_issue(log_text)
        if rust_version:
            self._append_log(
                f"\n(このプロジェクトが必要とするバージョンに対して、"
                f"インストールされている rustc({rust_version})が古いようです。\n"
                " これはAPTパッケージの過不足ではなく、Rustツールチェイン"
                "自体のバージョンの問題です。DebianのAPTで配布されている"
                "rustcは、新しいクレートの要求に追いつかないことがあります。\n"
                " 公式のrustupツールで最新のRustを個別にインストールする"
                "ことをおすすめします: https://www.rust-lang.org/ja/tools/install\n"
            )
            self.status_label.setText("失敗 (Rustのバージョンが古い)")
            self._finish_build()
            return

        if not apt_file_is_available():
            self._append_log(
                "\n(apt-file が見つからないため、依存パッケージの自動検索はスキップしました。\n"
                " 次のコマンドを一度実行しておくと、次回のビルド失敗時から自動検索が使えます:\n"
                "   sudo apt install apt-file && sudo apt-file update\n"
            )
            self.status_label.setText("失敗")
            self._finish_build()
            return

        self.status_label.setText("失敗 - 依存パッケージを検索中...")
        QApplication.processEvents()

        resolved = resolve_missing_items(log_text, failed_cmd=step.get("cmd"))

        self.status_label.setText("失敗")
        self._finish_build()

        if not resolved:
            self._append_log(
                "\n(足りていないパッケージを自動検出できませんでした。ログを確認してください)\n"
            )
            return

        dialog = DependencyDialog(resolved, self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            packages = dialog.selected_packages()
            if packages:
                self._install_packages_and_retry(packages)

    def _install_packages_and_retry(self, packages):
        self._append_log(
            f"\n=== 依存パッケージをインストールします: {', '.join(packages)} ===\n"
            "(認証ダイアログが表示されたらパスワードを入力してください)\n"
        )
        self.status_label.setText("パッケージインストール中...")
        self.build_btn.setEnabled(False)

        self.install_process = QProcess(self)
        self.install_process.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
        self.install_process.readyReadStandardOutput.connect(self._on_install_output)
        self.install_process.finished.connect(self._on_install_finished)
        self.install_process.errorOccurred.connect(self._on_install_error)
        cmd = ["pkexec", "apt-get", "install", "-y"] + packages
        self.install_process.start(cmd[0], cmd[1:])

    def _on_install_error(self, error):
        if self.install_process is None:
            return  # 既に finished 側で処理済み
        self._append_log(
            f"\n=== インストールコマンドの起動に失敗しました (エラー種別: {error})。\n"
            " pkexec が見つからない可能性があります。"
            " `sudo apt install policykit-1` を試してください ===\n"
        )
        self.status_label.setText("失敗")
        self.build_btn.setEnabled(True)
        self.install_process = None

    def _on_install_output(self):
        if self.install_process:
            data = self.install_process.readAllStandardOutput().data().decode(
                "utf-8", errors="replace"
            )
            self._append_log(data)

    def _on_install_finished(self, exit_code, exit_status):
        self.install_process = None
        if exit_code != 0:
            self._append_log(
                f"\n=== パッケージのインストールに失敗、またはキャンセルされました"
                f"(終了コード {exit_code}) ===\n"
            )
            self.status_label.setText("失敗")
            self.build_btn.setEnabled(True)
            return
        self._append_log("\n=== インストール成功。ビルドを再試行します ===\n")
        self._start_build(clear_log=False)

    def _stop_build(self):
        if self.process and self.process.state() != QProcess.ProcessState.NotRunning:
            self.process.kill()
            self._append_log("\n=== ユーザーによりビルドを停止しました ===\n")
        self.status_label.setText("停止")
        self._finish_build()

    def _finish_build(self):
        self.build_btn.setEnabled(True)
        self.stop_btn.setEnabled(False)
        self.process = None

    def _on_build_succeeded(self):
        """ビルド成功時に、新しく作られた実行可能ファイルを探して「実行」ボタンを有効化する。"""
        self.found_executables = find_new_executables(
            self.project_dir, self._build_start_time
        )
        if self.found_executables:
            self.run_btn.setEnabled(True)
            names = "\n".join(
                f"  - {os.path.relpath(p, self.project_dir)}" for p in self.found_executables
            )
            self._append_log(f"\n実行可能ファイルが見つかりました:\n{names}\n")
        else:
            self.run_btn.setEnabled(False)

    def _run_executable(self):
        if not self.found_executables:
            return

        if len(self.found_executables) == 1:
            target = self.found_executables[0]
        else:
            items = [os.path.relpath(p, self.project_dir) for p in self.found_executables]
            item, ok = QInputDialog.getItem(
                self,
                "実行するファイルを選択",
                "複数の実行可能ファイルが見つかりました。どれを実行しますか?",
                items,
                0,
                False,
            )
            if not (ok and item):
                return
            target = self.found_executables[items.index(item)]

        started = QProcess.startDetached(target, [], os.path.dirname(target))
        if not started:
            QMessageBox.warning(
                self, "エラー", f"実行に失敗しました:\n{target}"
            )
        else:
            self._append_log(f"\n=== 実行しました: {target} ===\n")

    # ------------------------------------------------------------------
    # ログ操作
    # ------------------------------------------------------------------
    def _append_log(self, text):
        self.log_view.moveCursor(QTextCursor.MoveOperation.End)
        self.log_view.insertPlainText(text)
        self.log_view.moveCursor(QTextCursor.MoveOperation.End)

    def _save_log(self):
        path, _ = QFileDialog.getSaveFileName(
            self, "ログを保存", "build_log.txt", "テキストファイル (*.txt)"
        )
        if path:
            with open(path, "w", encoding="utf-8") as f:
                f.write(self.log_view.toPlainText())

    def closeEvent(self, event):
        if self.process and self.process.state() != QProcess.ProcessState.NotRunning:
            self.process.kill()
        if self.install_process and self.install_process.state() != QProcess.ProcessState.NotRunning:
            self.install_process.kill()
        event.accept()
