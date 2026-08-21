"""
apt-file の検索結果として得られた「不足していそうなパッケージ候補」を
一覧表示し、実際にインストールするものをユーザーに選ばせるダイアログ。
"""
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QLabel,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)


class DependencyDialog(QDialog):
    def __init__(self, resolved_items, parent=None):
        """
        resolved_items: dependency_resolver.resolve_missing_items() の戻り値
        """
        super().__init__(parent)
        self.setWindowTitle("不足している依存パッケージの候補")
        self.resize(560, 420)
        self._checkboxes = []

        layout = QVBoxLayout(self)

        intro = QLabel(
            "ビルドログから、足りていない可能性のあるパッケージを推測しました。\n"
            "インストールするものにチェックを入れて「インストールして再ビルド」を\n"
            "押してください。(apt-file の検索結果からの推測のため、実際には\n"
            "不要なものが含まれている場合があります)"
        )
        intro.setWordWrap(True)
        layout.addWidget(intro)

        scroll_area = QScrollArea()
        scroll_area.setWidgetResizable(True)
        content = QWidget()
        content_layout = QVBoxLayout(content)

        for item in resolved_items:
            header = QLabel(f"■ {item['description']}: {item['name']}")
            header.setStyleSheet("font-weight: bold; margin-top: 8px;")
            content_layout.addWidget(header)
            for pkg in item["packages"]:
                cb = QCheckBox(pkg)
                cb.setChecked(True)
                content_layout.addWidget(cb)
                self._checkboxes.append(cb)

        content_layout.addStretch(1)
        scroll_area.setWidget(content)
        layout.addWidget(scroll_area, 1)

        buttons = QDialogButtonBox()
        buttons.addButton("インストールして再ビルド", QDialogButtonBox.ButtonRole.AcceptRole)
        buttons.addButton("キャンセル", QDialogButtonBox.ButtonRole.RejectRole)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def selected_packages(self):
        """チェックが入っているパッケージ名のリスト(昇順)を返す。"""
        return sorted({cb.text() for cb in self._checkboxes if cb.isChecked()})
