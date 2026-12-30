LIGHT_STYLE = """
QWidget {
    background-color: #f5f5f5;
    color: #1a1a1a;
    font-family: Segoe UI, Arial;
}
QFrame {
    background-color: #f5f5f5;
    border: 1px solid #b0a060;
    border-radius: 6px;
    padding: 4px;
}
QFrame#right_controls_frame {
    background-color: #faf6ee;
    border: 1px solid #b0a060;
    border-radius: 10px;
    padding: 0px;
}
QGroupBox {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1,
        stop:0 #ffffff, stop:1 #f0f0f0);
    border: 1px solid #b0a060;
    border-radius: 8px;
    margin-top: 16px;
    padding: 16px 12px 12px;
    font-weight: bold;
    font-size: 13px;
}
QGroupBox::title {
    subcontrol-origin: margin;
    padding: 2px 8px;
    color: #8a7020;
}
QLineEdit, QSpinBox, QTextEdit {
    background-color: #ffffff;
    border: 1px solid #b0a060;
    border-radius: 4px;
    padding: 6px 8px;
    color: #1a1a1a;
    min-height: 20px;
}
QLineEdit:focus, QSpinBox:focus, QTextEdit:focus {
    border: 1px solid #d4af37;
}
QPushButton {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1,
        stop:0 #f0e8c8, stop:1 #e0d0a0);
    border: 1px solid #b0a060;
    border-radius: 6px;
    padding: 8px 20px;
    color: #3a3000;
    font-weight: bold;
    min-width: 80px;
}
QPushButton:hover {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1,
        stop:0 #e0d0a0, stop:1 #d4af37);
    border: 1px solid #d4af37;
    color: #1a1a1a;
}
 QPushButton:pressed {
     background: #d4af37;
     color: #1a1a1a;
 }
 QPushButton:checked {
     background: qlineargradient(x1:0, y1:0, x2:1, y2:1,
         stop:0 #d4af37, stop:1 #b8860b);
     border: 2px solid #8a6d00;
     color: #1a1a1a;
 }
 QPushButton:disabled {
     background: #d0d0d0;
     color: #888888;
 }
 QPushButton#cat_icon_btn {
     min-width: 34px;
     max-width: 34px;
     padding: 4px;
 }
 QPushButton#view_switch_btn {
     text-align: left;
     padding: 6px 14px;
 }
 QPushButton#view_switch_btn:!checked {
     color: #8a7c5a;
 }
 QPushButton#view_switch_btn:!checked:hover {
     color: #1a1a1a;
 }
 QPushButton#view_switch_btn:checked {
     color: #1a1a1a;
 }
 QPushButton#batch_tab_btn {
     color: #8a7c5a;
 }
 QPushButton#batch_tab_btn:hover {
     color: #1a1a1a;
 }
QCheckBox {
    spacing: 6px;
    color: #1a1a1a;
}
QCheckBox::indicator {
    width: 16px;
    height: 16px;
    border-radius: 3px;
    border: 1px solid #b0a060;
    background: #ffffff;
}
QCheckBox::indicator:checked {
    background: #d4af37;
    border: 1px solid #b0a060;
}
QTableWidget {
    padding: 0px;
    background-color: #ffffff;
    alternate-background-color: #faf6ee;
    border: 1px solid #b0a060;
    border-radius: 6px;
    gridline-color: #e0d8c0;
    color: #2c2c2c;
    font-size: 13px;
    selection-background-color: #d4af37;
    selection-color: #1a1a1a;
}
QTableWidget::item {
    border: none;
}
QTableWidget::item:selected {
    background: #d4af37;
    color: #1a1a1a;
}
QTableWidget::item:hover {
    background: #f5edd8;
}
QHeaderView {
    background-color: #e8dfc0;
    border: none;
    padding: 0px;
}
QHeaderView::section {
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
        stop:0 #f7f0d8, stop:1 #e8dfc0);
    border: 1px solid #c8b878;
    padding: 4px 8px;
    font-weight: bold;
    font-size: 13px;
    color: #5a4a10;
}
QHeaderView::section:vertical {
    padding: 2px 4px;
}
QHeaderView::section:hover {
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
        stop:0 #fff8e0, stop:1 #f0e8c8);
}
QTableCornerButton::section {
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
        stop:0 #f7f0d8, stop:1 #e8dfc0);
    border: 1px solid #c8b878;
}
QLabel {
    color: #8a7020;
    font-weight: bold;
}
QComboBox {
    background: #ffffff;
    border: 1px solid #b0a060;
    border-radius: 4px;
    padding: 6px 8px;
    color: #1a1a1a;
    min-height: 20px;
}
QComboBox:focus {
    border: 1px solid #d4af37;
}
QComboBox::drop-down {
    background: #f0e8c8;
    border: 1px solid #b0a060;
}
QComboBox QAbstractItemView {
    background: #ffffff;
    border: 1px solid #b0a060;
    color: #1a1a1a;
    selection-background-color: #e0d0a0;
}
QSpinBox::up-button, QSpinBox::down-button {
    background: #f0e8c8;
    border: 1px solid #b0a060;
    width: 18px;
}
QSpinBox::up-arrow { width: 0; }
QSpinBox::down-arrow { width: 0; }
QMenu {
    background: #ffffff;
    border: 1px solid #b0a060;
    color: #1a1a1a;
}
QMenu::item:selected {
    background: #e0d0a0;
}
QDialog {
    background-color: #f5f5f5;
}
QProgressBar {
    border: 1px solid #b0a060;
    border-radius: 4px;
    text-align: center;
    color: #1a1a1a;
    background: #ffffff;
}
QProgressBar::chunk {
    background: #d4af37;
    border-radius: 3px;
}
#cpu_label, #ram_label, #net_label {
    font-weight: bold;
    font-size: 13px;
    color: #5a4a10;
}
"""

DARK_STYLE = """
QWidget {
    background-color: #1a1a1a;
    color: #e0d5c0;
    font-family: Segoe UI, Arial;
}
QFrame {
    background-color: #2a2a2a;
    border: 1px solid #d4af37;
    border-radius: 6px;
    padding: 4px;
}
QFrame#right_controls_frame {
    background-color: #26261c;
    border: 1px solid #8a7020;
    border-radius: 10px;
    padding: 0px;
}
QGroupBox {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1,
        stop:0 #2a2a1a, stop:1 #1a1a1a);
    border: 1px solid #d4af37;
    border-radius: 8px;
    margin-top: 16px;
    padding: 16px 12px 12px;
    font-weight: bold;
    font-size: 13px;
}
QGroupBox::title {
    subcontrol-origin: margin;
    padding: 2px 8px;
    color: #f5d061;
}
QLineEdit, QSpinBox, QTextEdit {
    background-color: #2a2a1a;
    border: 1px solid #d4af37;
    border-radius: 4px;
    padding: 6px 8px;
    color: #e0d5c0;
    min-height: 20px;
}
QLineEdit:focus, QSpinBox:focus, QTextEdit:focus {
    border: 1px solid #f5d061;
}
QPushButton {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1,
        stop:0 #3a3a20, stop:1 #5a4a20);
    border: 1px solid #d4af37;
    border-radius: 6px;
    padding: 8px 20px;
    color: #f5d061;
    font-weight: bold;
    min-width: 80px;
}
QPushButton:hover {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1,
        stop:0 #5a4a20, stop:1 #d4af37);
    border: 1px solid #f5d061;
    color: #1a1a1a;
}
 QPushButton:pressed {
     background: #f5d061;
     color: #1a1a1a;
 }
 QPushButton:checked {
     background: qlineargradient(x1:0, y1:0, x2:1, y2:1,
         stop:0 #b8860b, stop:1 #d4af37);
     border: 2px solid #f5d061;
     color: #1a1a1a;
 }
 QPushButton:disabled {
     background: #555555;
     color: #888888;
 }
 QPushButton#cat_icon_btn {
     min-width: 34px;
     max-width: 34px;
     padding: 4px;
 }
 QPushButton#view_switch_btn {
     text-align: left;
     padding: 6px 14px;
 }
 QPushButton#view_switch_btn:!checked {
     color: #a89a6a;
 }
 QPushButton#view_switch_btn:!checked:hover {
     color: #1a1a1a;
 }
 QPushButton#view_switch_btn:checked {
     color: #1a1a1a;
 }
 QPushButton#batch_tab_btn {
     color: #a89a6a;
 }
 QPushButton#batch_tab_btn:hover {
     color: #1a1a1a;
 }
QCheckBox {
    spacing: 6px;
    color: #e0d5c0;
}
QCheckBox::indicator {
    width: 16px;
    height: 16px;
    border-radius: 3px;
    border: 1px solid #d4af37;
    background: #2a2a1a;
}
QCheckBox::indicator:checked {
    background: #d4af37;
    border: 1px solid #f5d061;
}
QTableWidget {
    padding: 0px;
    background-color: #1a1a12;
    alternate-background-color: #222218;
    border: 1px solid #d4af37;
    border-radius: 6px;
    gridline-color: #3a3520;
    color: #e0d5c0;
    font-size: 13px;
    selection-background-color: #6a5a20;
    selection-color: #fff8e0;
}
QTableWidget::item {
    border: none;
}
QTableWidget::item:selected {
    background: #6a5a20;
    color: #fff8e0;
}
QTableWidget::item:hover {
    background: #2e2a1e;
}
QHeaderView {
    background-color: #2e2a18;
    border: none;
    padding: 0px;
}
QHeaderView::section {
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
        stop:0 #4a4020, stop:1 #2e2a18);
    border: 1px solid #b09030;
    padding: 4px 8px;
    font-weight: bold;
    font-size: 13px;
    color: #f5d061;
}
QHeaderView::section:vertical {
    padding: 2px 4px;
}
QHeaderView::section:hover {
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
        stop:0 #5a5030, stop:1 #3a3520);
}
QTableCornerButton::section {
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
        stop:0 #4a4020, stop:1 #2e2a18);
    border: 1px solid #b09030;
}
QLabel {
    color: #f5d061;
    font-weight: bold;
}
QComboBox {
    background: #2a2a1a;
    border: 1px solid #d4af37;
    border-radius: 4px;
    padding: 6px 8px;
    color: #e0d5c0;
    min-height: 20px;
}
QComboBox:focus {
    border: 1px solid #f5d061;
}
QComboBox::drop-down {
    background: #3a3a20;
    border: 1px solid #d4af37;
}
QComboBox QAbstractItemView {
    background: #1a1a1a;
    border: 1px solid #d4af37;
    color: #e0d5c0;
    selection-background-color: #5a4a20;
}
QSpinBox::up-button, QSpinBox::down-button {
    background: #2a2a1a;
    border: 1px solid #d4af37;
    width: 18px;
}
QSpinBox::up-arrow { width: 0; }
QSpinBox::down-arrow { width: 0; }
QMenu {
    background: #2a2a2a;
    border: 1px solid #d4af37;
    color: #e0d5c0;
}
QMenu::item:selected {
    background: #5a4a20;
}
QDialog {
    background-color: #1a1a1a;
}
QProgressBar {
    border: 1px solid #d4af37;
    border-radius: 4px;
    text-align: center;
    color: #e0d5c0;
    background: #1c1c14;
}
QProgressBar::chunk {
    background: #d4af37;
    border-radius: 3px;
}
#cpu_label, #ram_label, #net_label {
    font-weight: bold;
    font-size: 13px;
    color: #f5d061;
}
"""
