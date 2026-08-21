#!/usr/bin/env python3
"""
ビルドランチャー: ソースコードのフォルダを指定するだけで
ビルド方式を自動検出し、GUIでビルドを実行するツール。

起動方法:
    python3 main.py
"""
import sys

from PySide6.QtWidgets import QApplication

from ui.main_window import MainWindow


def main():
    app = QApplication(sys.argv)
    window = MainWindow()
    window.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
