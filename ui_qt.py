"""原理机 —— PyQt5 暗色主题界面版本

暗色主题参照 purusa2 风格，字号放大 1.15 倍。
左右分栏布局，异步 QThread 调用 LLM，输出区域内置复制按钮。
"""

import sys
import json
import os
import tempfile
from datetime import datetime

from PyQt5.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
    QGroupBox, QTextEdit, QLineEdit, QLabel, QPushButton, QComboBox,
    QDoubleSpinBox, QTabWidget, QSplitter, QStatusBar, QMessageBox,
    QGridLayout, QFrame, QSizePolicy, QScrollArea,
)
from PyQt5.QtCore import Qt, QThread, pyqtSignal, QTimer
from PyQt5.QtGui import QFont, QClipboard, QPalette, QColor, QPixmap

# ---- 本地导入（所有模块都在同一目录下）----
from core import (
    do_judge, do_patch_and_continue, do_simulation_control,
    do_save_config, do_load_config, do_delete_config,
    do_test_connection, _get_effective_config,
    PhysicsStateMachine, ComputationLog, list_config_names,
)
from simulation_session import SimulationSessionManager
from simulation_observer import timeline_from_simulation_trace
from report_export import (
    build_judgment_audit_entry,
    build_markdown_record,
    package_visualization_assets,
)

from plot_timeline import generate_all_plots, HAS_MPL


# ═══════════════════════════════════════════════════════════════
#  暗色主题 QSS
# ═══════════════════════════════════════════════════════════════

def get_dark_style(scale=1.15):
    """基于 purusa2 暗色主题，字号放大 1.15 倍"""
    s  = int(round(15 * scale))   # 17
    s1 = int(round(14 * scale))   # 16
    s2 = int(round(13 * scale))   # 15
    s3 = int(round(12 * scale))   # 14
    s4 = int(round(11 * scale))   # 13
    s5 = int(round(10 * scale))   # 12

    return f"""
    /* ── 全局 ── */
    QWidget {{
        background-color: #1a1a1a;
        color: #a0a0a0;
        font-family: "Microsoft YaHei", "Segoe UI", "Noto Sans SC", sans-serif;
        font-size: {s2}px;
    }}

    QMainWindow {{
        background-color: #1a1a1a;
    }}

    /* ── GroupBox ── */
    QGroupBox {{
        background-color: #1f1f1f;
        border: 1px solid #2a2a2a;
        border-radius: 4px;
        margin-top: 12px;
        padding: 12px 8px 8px 8px;
        font-size: {s1}px;
        font-weight: bold;
        color: #c0c0c0;
    }}
    QGroupBox::title {{
        subcontrol-origin: margin;
        subcontrol-position: top left;
        padding: 2px 8px;
        color: #d4a843;
    }}

    /* ── QTextEdit ── */
    QTextEdit {{
        background-color: #1f1f1f;
        color: #b0b0b0;
        border: 1px solid #2a2a2a;
        border-radius: 3px;
        padding: 4px 6px;
        font-family: "Consolas", "Microsoft YaHei", monospace;
        font-size: {s3}px;
        selection-background-color: #3d3d2d;
        selection-color: #e0e0e0;
    }}
    QTextEdit:focus {{
        border-color: #4a4a3a;
    }}

    /* ── QLineEdit ── */
    QLineEdit {{
        background-color: #1f1f1f;
        color: #b0b0b0;
        border: 1px solid #2a2a2a;
        border-radius: 3px;
        padding: 4px 8px;
        font-size: {s3}px;
    }}
    QLineEdit:focus {{
        border-color: #4a4a3a;
    }}

    /* ── QComboBox ── */
    QComboBox {{
        background-color: #1f1f1f;
        color: #b0b0b0;
        border: 1px solid #2a2a2a;
        border-radius: 3px;
        padding: 4px 8px;
        font-size: {s3}px;
        min-height: 24px;
    }}
    QComboBox:hover {{
        border-color: #3a3a3a;
    }}
    QComboBox::drop-down {{
        border: none;
        width: 24px;
    }}
    QComboBox QAbstractItemView {{
        background-color: #1f1f1f;
        color: #b0b0b0;
        border: 1px solid #2a2a2a;
        selection-background-color: #3d3d2d;
    }}

    /* ── QDoubleSpinBox ── */
    QDoubleSpinBox {{
        background-color: #1f1f1f;
        color: #b0b0b0;
        border: 1px solid #2a2a2a;
        border-radius: 3px;
        padding: 4px 8px;
        font-size: {s3}px;
    }}

    /* ── QPushButton 基础 ── */
    QPushButton {{
        background-color: #2a2a2a;
        color: #b0b0b0;
        border: 1px solid #3a3a3a;
        border-radius: 4px;
        padding: 6px 16px;
        font-size: {s3}px;
        min-height: 28px;
    }}
    QPushButton:hover {{
        background-color: #333333;
        color: #d0d0d0;
    }}
    QPushButton:pressed {{
        background-color: #222222;
    }}
    QPushButton:disabled {{
        background-color: #222222;
        color: #555555;
        border-color: #2a2a2a;
    }}

    /* ── 土黄色按钮（主要操作）── */
    QPushButton[class="primary"] {{
        background-color: #3d3d2d;
        color: #e0d8b0;
        border: 1px solid #5a5a3a;
        font-weight: bold;
    }}
    QPushButton[class="primary"]:hover {{
        background-color: #4a4a38;
        color: #f0e8c0;
    }}
    QPushButton[class="primary"]:pressed {{
        background-color: #32321f;
    }}
    QPushButton[class="primary"]:disabled {{
        background-color: #2a2a22;
        color: #555544;
        border-color: #3a3a2a;
    }}

    /* ── 蓝灰色按钮（次要操作）── */
    QPushButton[class="secondary"] {{
        background-color: #2d3d4d;
        color: #a0c0d8;
        border: 1px solid #3a5a6a;
    }}
    QPushButton[class="secondary"]:hover {{
        background-color: #364a5a;
        color: #b0d0e8;
    }}
    QPushButton[class="secondary"]:pressed {{
        background-color: #243240;
    }}

    /* ── 复制按钮（小型）── */
    QPushButton[class="copy"] {{
        background-color: transparent;
        color: #707070;
        border: 1px solid #3a3a3a;
        border-radius: 3px;
        padding: 2px 8px;
        font-size: {s5}px;
        min-height: 20px;
        max-height: 22px;
    }}
    QPushButton[class="copy"]:hover {{
        background-color: #2a2a2a;
        color: #b0b0b0;
        border-color: #4a4a3a;
    }}

    /* ── QTabWidget ── */
    QTabWidget::pane {{
        border: 1px solid #2a2a2a;
        background-color: #1a1a1a;
        border-radius: 2px;
    }}
    QTabBar::tab {{
        background-color: #1f1f1f;
        color: #808080;
        border: 1px solid #2a2a2a;
        border-bottom: none;
        padding: 8px 18px;
        font-size: {s3}px;
        margin-right: 2px;
        border-top-left-radius: 4px;
        border-top-right-radius: 4px;
    }}
    QTabBar::tab:selected {{
        background-color: #2a2a2a;
        color: #d4a843;
        border-color: #3a3a3a;
    }}
    QTabBar::tab:hover:!selected {{
        background-color: #252525;
        color: #a0a0a0;
    }}

    /* ── QSplitter ── */
    QSplitter::handle {{
        background-color: #2a2a2a;
        width: 3px;
    }}
    QSplitter::handle:hover {{
        background-color: #4a4a3a;
    }}

    /* ── QStatusBar ── */
    QStatusBar {{
        background-color: #1f1f1f;
        color: #808080;
        border-top: 1px solid #2a2a2a;
        font-size: {s4}px;
        padding: 2px 8px;
    }}

    /* ── QLabel ── */
    QLabel {{
        color: #a0a0a0;
        font-size: {s3}px;
        background: transparent;
    }}

    /* ── Scrollbar ── */
    QScrollBar:vertical {{
        background: #1a1a1a;
        width: 10px;
        border: none;
    }}
    QScrollBar::handle:vertical {{
        background: #3a3a3a;
        min-height: 30px;
        border-radius: 5px;
    }}
    QScrollBar::handle:vertical:hover {{
        background: #4a4a4a;
    }}
    QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
        height: 0;
    }}
    QScrollBar:horizontal {{
        background: #1a1a1a;
        height: 10px;
        border: none;
    }}
    QScrollBar::handle:horizontal {{
        background: #3a3a3a;
        min-width: 30px;
        border-radius: 5px;
    }}
    QScrollBar::handle:horizontal:hover {{
        background: #4a4a4a;
    }}
    QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{
        width: 0;
    }}

    /* ── QMessageBox ── */
    QMessageBox {{
        background-color: #1f1f1f;
    }}
    QMessageBox QLabel {{
        color: #b0b0b0;
        font-size: {s3}px;
    }}
    QMessageBox QPushButton {{
        min-width: 80px;
    }}
    """


# ═══════════════════════════════════════════════════════════════
#  带复制按钮的只读 QTextEdit
# ═══════════════════════════════════════════════════════════════

class CopyableTextEdit(QFrame):
    """只读 QTextEdit + 右上角复制按钮

    使用 QFrame 包裹 QTextEdit 和 QPushButton，
    按钮浮于右上角，点击复制全部文本并临时显示"已复制"。
    """

    def __init__(self, parent=None, placeholder: str = ""):
        super().__init__(parent)
        self.setFrameShape(QFrame.StyledPanel)
        self.setStyleSheet("CopyableTextEdit { border: none; background: transparent; }")

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        # 顶部栏：标题区域 + 复制按钮
        top_bar = QWidget()
        top_bar.setStyleSheet("background: transparent;")
        top_bar_layout = QHBoxLayout(top_bar)
        top_bar_layout.setContentsMargins(0, 0, 4, 2)
        top_bar_layout.setSpacing(0)

        # 弹簧把按钮推到右边
        top_bar_layout.addStretch()

        self.copy_btn = QPushButton("复制")
        self.copy_btn.setProperty("class", "copy")
        self.copy_btn.setCursor(Qt.PointingHandCursor)
        self.copy_btn.setFixedWidth(56)
        self.copy_btn.clicked.connect(self._do_copy)
        # 强制刷新 QSS class
        self.copy_btn.style().unpolish(self.copy_btn)
        self.copy_btn.style().polish(self.copy_btn)
        top_bar_layout.addWidget(self.copy_btn)

        layout.addWidget(top_bar)

        # 只读文本框
        self.text_edit = QTextEdit()
        self.text_edit.setReadOnly(True)
        if placeholder:
            self.text_edit.setPlaceholderText(placeholder)
        self.text_edit.setMinimumHeight(60)
        layout.addWidget(self.text_edit)

        # 复原计时器
        self._restore_timer = QTimer(self)
        self._restore_timer.setSingleShot(True)
        self._restore_timer.timeout.connect(self._restore_text)

    def _do_copy(self):
        text = self.text_edit.toPlainText()
        if text:
            QApplication.clipboard().setText(text)
            self.copy_btn.setText("已复制")
            self._restore_timer.start(1200)
        else:
            self.copy_btn.setText("无内容")
            self._restore_timer.start(800)

    def _restore_text(self):
        self.copy_btn.setText("复制")

    def setPlainText(self, text: str):
        self.text_edit.setPlainText(text)

    def toPlainText(self) -> str:
        return self.text_edit.toPlainText()

    def clear(self):
        self.text_edit.clear()


# ═══════════════════════════════════════════════════════════════
#  异步 Worker
# ═══════════════════════════════════════════════════════════════

class JudgeWorker(QThread):
    """判定流程异步 Worker"""
    finished = pyqtSignal(dict)   # 结果字典
    error = pyqtSignal(str)       # 错误信息

    def __init__(self, question, supplement, config_name,
                 base_url, api_key, model, temperature,
                 state_machine, comp_log, simulation_manager):
        super().__init__()
        self.question = question
        self.supplement = supplement
        self.config_name = config_name
        self.base_url = base_url
        self.api_key = api_key
        self.model = model
        self.temperature = temperature
        self.state_machine = state_machine
        self.comp_log = comp_log
        self.simulation_manager = simulation_manager

    def run(self):
        import time
        t0 = time.time()
        try:
            print(f"[JudgeWorker] 开始判定...")
            result = do_judge(
                self.question, self.supplement,
                self.config_name,
                self.base_url, self.api_key, self.model, self.temperature,
                self.state_machine, self.comp_log,
                self.simulation_manager,
            )
            print(f"[JudgeWorker] 判定完成，耗时 {time.time()-t0:.1f}s")
            self.finished.emit(result)
        except Exception as e:
            print(f"[JudgeWorker] 异常: {e}")
            import traceback; traceback.print_exc()
            self.error.emit(str(e))


class PatchWorker(QThread):
    """补充判定流程异步 Worker"""
    finished = pyqtSignal(dict)
    error = pyqtSignal(str)

    def __init__(self, question, supplement, prev_data_str,
                 state_machine, comp_log, config_name,
                 base_url, api_key, model, temperature, simulation_manager):
        super().__init__()
        self.question = question
        self.supplement = supplement
        self.prev_data_str = prev_data_str
        self.state_machine = state_machine
        self.comp_log = comp_log
        self.config_name = config_name
        self.base_url = base_url
        self.api_key = api_key
        self.model = model
        self.temperature = temperature
        self.simulation_manager = simulation_manager

    def run(self):
        import time
        t0 = time.time()
        try:
            print(f"[PatchWorker] 开始补充判定...")
            result = do_patch_and_continue(
                self.question, self.supplement, self.prev_data_str,
                self.state_machine, self.comp_log,
                self.config_name,
                self.base_url, self.api_key, self.model, self.temperature,
                self.simulation_manager,
            )
            print(f"[PatchWorker] 补充判定完成，耗时 {time.time()-t0:.1f}s")
            self.finished.emit(result)
        except Exception as e:
            print(f"[PatchWorker] 异常: {e}")
            import traceback; traceback.print_exc()
            self.error.emit(str(e))


# ═══════════════════════════════════════════════════════════════
#  主窗口
# ═══════════════════════════════════════════════════════════════

class MainWindow(QMainWindow):

    def __init__(self):
        super().__init__()
        self.setWindowTitle("原理机 — 混合判定智能体 (PyQt5)")
        self.resize(1200, 800)

        # ---- 持久状态 ----
        self.state_machine = PhysicsStateMachine()
        self.comp_log = ComputationLog()
        self.simulation_manager = SimulationSessionManager()
        self.prev_data_str = ""
        self._current_worker = None
        self._simulation_action_history = []
        self._prefer_simulation_timeline = False
        self._current_plot_assets = []
        self._animation_records = []
        self._visualization_history = []
        self._judgment_history = []

        # ---- 构建界面 ----
        central = QWidget()
        self.setCentralWidget(central)
        main_layout = QHBoxLayout(central)
        main_layout.setContentsMargins(6, 6, 6, 6)
        main_layout.setSpacing(4)

        # 左右分栏
        splitter = QSplitter(Qt.Horizontal)

        # ────── 左侧面板 ──────
        left_widget = QWidget()
        left_layout = QVBoxLayout(left_widget)
        left_layout.setContentsMargins(0, 0, 0, 0)
        left_layout.setSpacing(6)

        # 输入区
        input_group = QGroupBox("问题输入")
        input_layout = QVBoxLayout(input_group)
        input_layout.setSpacing(6)

        self.question_edit = QTextEdit()
        self.question_edit.setPlaceholderText(
            "输入物理问题，如：箱子200斤地面摩擦系数0.3，小明体重40公斤，他能推动箱子吗？"
        )
        self.question_edit.setMaximumHeight(120)
        input_layout.addWidget(self.question_edit)

        self.supplement_edit = QTextEdit()
        self.supplement_edit.setPlaceholderText(
            "补充参数（可选）：摩擦系数0.3  或  applied_force: 200"
        )
        self.supplement_edit.setMaximumHeight(64)
        input_layout.addWidget(self.supplement_edit)

        # 按钮行
        btn_row = QHBoxLayout()
        btn_row.setSpacing(8)

        self.btn_judge = QPushButton("判定")
        self.btn_judge.setProperty("class", "primary")
        self.btn_judge.setCursor(Qt.PointingHandCursor)
        self.btn_judge.setMinimumHeight(36)
        self.btn_judge.clicked.connect(self.on_judge)

        self.btn_patch = QPushButton("补充判定")
        self.btn_patch.setProperty("class", "primary")
        self.btn_patch.setCursor(Qt.PointingHandCursor)
        self.btn_patch.setMinimumHeight(36)
        self.btn_patch.clicked.connect(self.on_patch)

        self.btn_clear_state = QPushButton("清除状态")
        self.btn_clear_state.setProperty("class", "secondary")
        self.btn_clear_state.setCursor(Qt.PointingHandCursor)
        self.btn_clear_state.setMinimumHeight(36)
        self.btn_clear_state.clicked.connect(self.on_clear_state)

        self.btn_export = QPushButton("导出MD")
        self.btn_export.setProperty("class", "secondary")
        self.btn_export.setCursor(Qt.PointingHandCursor)
        self.btn_export.setMinimumHeight(36)
        self.btn_export.clicked.connect(self.on_export_md)

        btn_row.addWidget(self.btn_judge)
        btn_row.addWidget(self.btn_patch)
        btn_row.addWidget(self.btn_clear_state)
        btn_row.addWidget(self.btn_export)
        input_layout.addLayout(btn_row)

        left_layout.addWidget(input_group)

        # 配置区
        config_group = QGroupBox("模型配置")
        config_layout = QGridLayout(config_group)
        config_layout.setSpacing(6)

        # 配置名称 / 已保存配置
        config_layout.addWidget(QLabel("配置名称:"), 0, 0)
        self.cfg_name_edit = QLineEdit()
        self.cfg_name_edit.setPlaceholderText("给配置起个名字")
        config_layout.addWidget(self.cfg_name_edit, 0, 1)

        config_layout.addWidget(QLabel("已保存配置:"), 1, 0)
        self.config_combo = QComboBox()
        self.config_combo.setEditable(False)
        self._refresh_config_list()
        config_layout.addWidget(self.config_combo, 1, 1)

        # API 地址
        config_layout.addWidget(QLabel("API 地址:"), 2, 0)
        self.cfg_url_edit = QLineEdit()
        self.cfg_url_edit.setPlaceholderText("https://api.openai.com/v1")
        config_layout.addWidget(self.cfg_url_edit, 2, 1)

        # API Key
        config_layout.addWidget(QLabel("API Key:"), 3, 0)
        self.cfg_key_edit = QLineEdit()
        self.cfg_key_edit.setPlaceholderText("sk-...")
        self.cfg_key_edit.setEchoMode(QLineEdit.Password)
        config_layout.addWidget(self.cfg_key_edit, 3, 1)

        # 模型名称
        config_layout.addWidget(QLabel("模型名称:"), 4, 0)
        self.cfg_model_edit = QLineEdit()
        self.cfg_model_edit.setPlaceholderText("gpt-4o-mini / deepseek-chat / ...")
        config_layout.addWidget(self.cfg_model_edit, 4, 1)

        # 温度
        config_layout.addWidget(QLabel("温度:"), 5, 0)
        self.cfg_temp_spin = QDoubleSpinBox()
        self.cfg_temp_spin.setRange(0.0, 2.0)
        self.cfg_temp_spin.setSingleStep(0.1)
        self.cfg_temp_spin.setValue(0.3)
        self.cfg_temp_spin.setDecimals(1)
        config_layout.addWidget(self.cfg_temp_spin, 5, 1)

        # 配置按钮行
        cfg_btn_row = QHBoxLayout()
        cfg_btn_row.setSpacing(6)

        self.btn_save_config = QPushButton("保存配置")
        self.btn_save_config.setProperty("class", "secondary")
        self.btn_save_config.setCursor(Qt.PointingHandCursor)
        self.btn_save_config.clicked.connect(self.on_save_config)

        self.btn_load_config = QPushButton("加载配置")
        self.btn_load_config.setProperty("class", "secondary")
        self.btn_load_config.setCursor(Qt.PointingHandCursor)
        self.btn_load_config.clicked.connect(self.on_load_config)

        self.btn_delete_config = QPushButton("删除配置")
        self.btn_delete_config.setProperty("class", "secondary")
        self.btn_delete_config.setCursor(Qt.PointingHandCursor)
        self.btn_delete_config.clicked.connect(self.on_delete_config)

        self.btn_test_conn = QPushButton("测试连接")
        self.btn_test_conn.setProperty("class", "secondary")
        self.btn_test_conn.setCursor(Qt.PointingHandCursor)
        self.btn_test_conn.clicked.connect(self.on_test_connection)

        cfg_btn_row.addWidget(self.btn_save_config)
        cfg_btn_row.addWidget(self.btn_load_config)
        cfg_btn_row.addWidget(self.btn_delete_config)
        cfg_btn_row.addWidget(self.btn_test_conn)
        config_layout.addLayout(cfg_btn_row, 6, 0, 1, 2)

        left_layout.addWidget(config_group)
        left_layout.addStretch()

        # ────── 右侧面板 ──────
        right_widget = QWidget()
        right_layout = QVBoxLayout(right_widget)
        right_layout.setContentsMargins(0, 0, 0, 0)
        right_layout.setSpacing(0)

        self.tab_widget = QTabWidget()

        # 翻译层
        self.translation_output = CopyableTextEdit(placeholder="等待判定...")
        self.tab_widget.addTab(self.translation_output, "翻译层")

        # 计算层
        self.calc_output = CopyableTextEdit(placeholder="等待计算...")
        self.tab_widget.addTab(self.calc_output, "计算层")

        # 渲染层
        self.render_output = CopyableTextEdit(placeholder="等待渲染...")
        self.tab_widget.addTab(self.render_output, "渲染层")

        # 状态机
        self.state_output = CopyableTextEdit(placeholder="状态机空")
        self.state_output.setPlainText("【状态机】空（无历史计算结果）\n\n【计算日志】空")
        self.tab_widget.addTab(self.state_output, "状态机")

        # 持续模拟控制（所有动作均为程序层；只有“提交状态”会写真实状态机）
        simulation_tab = QWidget()
        simulation_layout = QVBoxLayout(simulation_tab)
        simulation_layout.setContentsMargins(8, 8, 8, 8)
        simulation_layout.setSpacing(6)
        self.simulation_output = CopyableTextEdit(placeholder="尚无持续模拟会话")
        self.simulation_output.setPlainText(self.simulation_manager.format_display())
        simulation_layout.addWidget(self.simulation_output)

        sim_controls = QHBoxLayout()
        self.sim_dt_spin = QDoubleSpinBox()
        self.sim_dt_spin.setRange(0.000001, 1000.0)
        self.sim_dt_spin.setDecimals(6)
        self.sim_dt_spin.setValue(0.01)
        self.sim_dt_spin.setPrefix("单步 dt=")
        self.sim_dt_spin.setToolTip(
            "仅影响“步进”按钮的下一步；“下一事件/运行完成”使用会话建立时的固定 dt。"
        )
        sim_controls.addWidget(self.sim_dt_spin)
        for label, action in [
            ("步进", "step"), ("下一事件", "run_event"),
            ("运行完成", "run_complete"), ("暂停", "pause"),
            ("继续", "resume"), ("提交状态", "commit"),
            ("丢弃", "discard"),
        ]:
            button = QPushButton(label)
            button.setProperty("class", "secondary" if action != "commit" else "primary")
            button.clicked.connect(
                lambda checked=False, selected=action: self.on_simulation_action(selected)
            )
            sim_controls.addWidget(button)
        simulation_layout.addLayout(sim_controls)
        self.tab_widget.addTab(simulation_tab, "持续模拟")

        # 时间轴
        timeline_tab = QWidget()
        timeline_layout = QVBoxLayout(timeline_tab)
        timeline_layout.setContentsMargins(8, 8, 8, 8)
        timeline_layout.setSpacing(6)

        self._timeline_label = QLabel("计算完成后，时间轴图表自动显示在此处")
        self._timeline_label.setAlignment(Qt.AlignCenter)
        self._timeline_label.setStyleSheet("color: #808080; font-size: 14px;")
        timeline_layout.addWidget(self._timeline_label)

        # 可滚动区域包裹图表
        timeline_scroll = QScrollArea()
        timeline_scroll.setWidgetResizable(True)
        timeline_scroll.setStyleSheet("QScrollArea { border: none; background: transparent; }")

        self._timeline_images_widget = QWidget()
        self._timeline_images_layout = QVBoxLayout(self._timeline_images_widget)
        self._timeline_images_layout.setContentsMargins(0, 0, 0, 0)
        self._timeline_images_layout.setSpacing(8)

        # 预创建 5 个 QLabel 用于显示图表
        self._plot_labels = []
        for _ in range(5):
            lbl = QLabel()
            lbl.setAlignment(Qt.AlignCenter)
            lbl.setMinimumHeight(200)
            lbl.setVisible(False)
            self._timeline_images_layout.addWidget(lbl)
            self._plot_labels.append(lbl)

        self._timeline_images_layout.addStretch()
        timeline_scroll.setWidget(self._timeline_images_widget)
        timeline_layout.addWidget(timeline_scroll)

        # 保存图表按钮
        self._btn_save_plots = QPushButton("保存图表")
        self._btn_save_plots.setProperty("class", "secondary")
        self._btn_save_plots.setCursor(Qt.PointingHandCursor)
        self._btn_save_plots.setEnabled(False)
        self._btn_save_plots.clicked.connect(self._on_save_plots)
        timeline_layout.addWidget(self._btn_save_plots)

        self._btn_3d_anim = QPushButton("3D动画")
        self._btn_3d_anim.setProperty("class", "secondary")
        self._btn_3d_anim.setCursor(Qt.PointingHandCursor)
        self._btn_3d_anim.setEnabled(False)
        self._btn_3d_anim.clicked.connect(self._on_3d_animation)
        timeline_layout.addWidget(self._btn_3d_anim)

        self.tab_widget.addTab(timeline_tab, "时间轴")

        # 临时目录用于存放图表 PNG
        self._timeline_tmpdir = None
        # 当前已保存的图表路径列表（供保存按钮使用）
        self._timeline_plot_paths = []
        self._timeline_anim_path = None

        right_layout.addWidget(self.tab_widget)

        # ────── 分栏 ──────
        splitter.addWidget(left_widget)
        splitter.addWidget(right_widget)
        splitter.setStretchFactor(0, 40)   # 左 40%
        splitter.setStretchFactor(1, 60)   # 右 60%
        splitter.setSizes([480, 720])

        main_layout.addWidget(splitter)

        # ---- 状态栏 ----
        self.status_bar = QStatusBar()
        self.setStatusBar(self.status_bar)
        self.status_bar.showMessage("等待输入")

        # ---- 刷新按钮 QSS ----
        self._polish_buttons(central)

        # ---- 自动加载第一个已保存配置 ----
        if self.config_combo.count() > 0:
            self.config_combo.setCurrentIndex(0)
            self.on_load_config()

    def closeEvent(self, event):
        """窗口关闭时清理临时文件"""
        self._cleanup_timeline_tmp()
        super().closeEvent(event)

    # ──────────────────────────────────────────────
    #  辅助：刷新按钮样式
    # ──────────────────────────────────────────────
    def _polish_buttons(self, widget):
        """遍历所有按钮，确保 property-based QSS 生效"""
        for btn in widget.findChildren(QPushButton):
            btn.style().unpolish(btn)
            btn.style().polish(btn)

    def _refresh_config_list(self):
        self.config_combo.clear()
        names = list_config_names()
        self.config_combo.addItems(names)

    def _set_buttons_enabled(self, enabled: bool):
        self.btn_judge.setEnabled(enabled)
        self.btn_patch.setEnabled(enabled)

    def _collect_config(self):
        """收集当前配置信息"""
        return {
            "config_name": self.config_combo.currentText() if self.config_combo.currentText() else "",
            "base_url": self.cfg_url_edit.text().strip(),
            "api_key": self.cfg_key_edit.text().strip(),
            "model": self.cfg_model_edit.text().strip(),
            "temperature": self.cfg_temp_spin.value(),
        }

    # ──────────────────────────────────────────────
    #  判定
    # ──────────────────────────────────────────────
    def on_judge(self):
        question = self.question_edit.toPlainText().strip()
        if not question:
            self.status_bar.showMessage("请输入问题")
            return
        # Never discard text already entered in the supplement field.  Treat
        # either button as a one-click continuation when a supplement exists.
        if self.supplement_edit.toPlainText().strip():
            self.on_patch()
            return
        self._simulation_action_history = []
        self._current_plot_assets = []
        self._animation_records = []
        self._visualization_history = []
        self._judgment_history = []

        cfg = self._collect_config()
        if not cfg["base_url"] or not cfg["model"]:
            self.status_bar.showMessage("请先配置模型（填写 API 地址和模型名称）")
            return

        self._set_buttons_enabled(False)
        self.status_bar.showMessage("计算中...")

        self._current_worker = JudgeWorker(
            question=question,
            supplement="",
            config_name=cfg["config_name"],
            base_url=cfg["base_url"],
            api_key=cfg["api_key"],
            model=cfg["model"],
            temperature=cfg["temperature"],
            state_machine=self.state_machine,
            comp_log=self.comp_log,
            simulation_manager=self.simulation_manager,
        )
        self._current_worker.finished.connect(self._on_judge_finished)
        self._current_worker.error.connect(self._on_worker_error)
        self._current_worker.start()

    def on_patch(self):
        question = self.question_edit.toPlainText().strip()
        supplement = self.supplement_edit.toPlainText().strip()
        if not question and not supplement:
            self.status_bar.showMessage("请输入问题或补充参数")
            return

        cfg = self._collect_config()
        if not cfg["base_url"] or not cfg["model"]:
            self.status_bar.showMessage("请先配置模型（填写 API 地址和模型名称）")
            return

        self._set_buttons_enabled(False)
        self.status_bar.showMessage("补充判定中...")

        self._current_worker = PatchWorker(
            question=question,
            supplement=supplement,
            prev_data_str=self.prev_data_str,
            state_machine=self.state_machine,
            comp_log=self.comp_log,
            config_name=cfg["config_name"],
            base_url=cfg["base_url"],
            api_key=cfg["api_key"],
            model=cfg["model"],
            temperature=cfg["temperature"],
            simulation_manager=self.simulation_manager,
        )
        self._current_worker.finished.connect(self._on_judge_finished)
        self._current_worker.error.connect(self._on_worker_error)
        self._current_worker.start()

    def _on_judge_finished(self, result: dict):
        self._set_buttons_enabled(True)
        is_patch = isinstance(self._current_worker, PatchWorker)
        self._current_worker = None

        self._judgment_history.append(build_judgment_audit_entry(
            kind="补充判定" if is_patch else "首次判定",
            supplement=(
                self.supplement_edit.toPlainText().strip() if is_patch else ""
            ),
            translation=result.get("translation", ""),
            calculation=result.get("calculation", ""),
            rendering=result.get("final", ""),
        ))

        # 更新输出区域
        self.translation_output.setPlainText(result.get("translation", ""))
        self.calc_output.setPlainText(result.get("calculation", ""))
        self.render_output.setPlainText(result.get("final", ""))

        # 更新 prev_data
        self.prev_data_str = result.get("prev_data", "")
        try:
            current_data = json.loads(self.prev_data_str) if self.prev_data_str else {}
        except (json.JSONDecodeError, TypeError):
            current_data = {}
        self._prefer_simulation_timeline = current_data.get("intent") == "simulate"
        self._last_scene_objects = (
            current_data.get("scene_objects")
            if isinstance(current_data.get("scene_objects"), dict)
            else None
        )

        # 更新状态机 / 计算日志（do_judge 内部已就地修改了传入的实例）
        sm_display = self.state_machine.format_display()
        log_display = self.comp_log.format_display()
        self.state_output.setPlainText(sm_display + "\n\n" + log_display)
        self.simulation_output.setPlainText(
            result.get("simulation_display") or self.simulation_manager.format_display()
        )

        # 更新时间轴图表
        self._update_timeline_plots()

        # 自动切换到渲染层标签页
        self.tab_widget.setCurrentIndex(2)
        self.status_bar.showMessage("计算完成")

    def on_simulation_action(self, action):
        value = self.sim_dt_spin.value() if action == "step" else None
        result = do_simulation_control(
            action, self.simulation_manager, self.state_machine, self.comp_log,
            value=value,
        )
        self.simulation_output.setPlainText(
            result.get("simulation_display") or self.simulation_manager.format_display()
        )
        self.state_output.setPlainText(
            self.state_machine.format_display() + "\n\n" + self.comp_log.format_display()
        )
        calculation = result.get("calculation", "").strip()
        if calculation:
            existing = self.calc_output.toPlainText().strip()
            self.calc_output.setPlainText(
                (existing + "\n\n" + calculation).strip()
            )
        self.render_output.setPlainText(result.get("final", ""))
        timestamp = datetime.now().strftime("%H:%M:%S")
        value_text = f", value={value}" if value is not None else ""
        self._simulation_action_history.append(
            f"### {timestamp} · {action}{value_text}\n\n"
            f"{result.get('final', '')}\n\n"
            f"```text\n{result.get('simulation_display') or self.simulation_manager.format_display()}\n```"
        )
        self._prefer_simulation_timeline = action != "discard"
        self._update_timeline_plots()
        self.status_bar.showMessage(result.get("final", "模拟操作完成"))

    # ──────────────────────────────────────────────
    #  时间轴图表
    # ──────────────────────────────────────────────
    def _update_timeline_plots(self):
        """计算完成后，检查 timeline 并生成图表显示在时间轴标签页"""
        # 清空已有图表
        self._timeline_plot_paths = []
        self._current_plot_assets = []
        for lbl in self._plot_labels:
            lbl.clear()
            lbl.setVisible(False)

        timeline = self._active_visualization_timeline()
        if timeline is None or not HAS_MPL:
            if not HAS_MPL:
                self._timeline_label.setText("matplotlib 未安装，无法绘制图表")
            else:
                self._timeline_label.setText("计算完成后，时间轴图表自动显示在此处")
            self._btn_save_plots.setEnabled(False)
            self._btn_3d_anim.setEnabled(False)
            return

        try:
            plots = generate_all_plots(timeline)
        except Exception as e:
            self._timeline_label.setText(f"图表生成失败: {e}")
            self._btn_save_plots.setEnabled(False)
            self._btn_3d_anim.setEnabled(False)
            return

        if not plots:
            self._timeline_label.setText("无可绘制的图表")
            self._btn_save_plots.setEnabled(False)
            self._btn_3d_anim.setEnabled(False)
            return

        source_name = (
            "当前持续模拟分支轨迹"
            if self._prefer_simulation_timeline
            else "普通判定解析时间轴"
        )
        self._timeline_label.setText(f"{source_name}：已生成 {len(plots)} 个图表")

        # 创建临时目录
        if self._timeline_tmpdir:
            import shutil
            try:
                shutil.rmtree(self._timeline_tmpdir, ignore_errors=True)
            except Exception:
                pass
        self._timeline_tmpdir = tempfile.mkdtemp(prefix="yuanli_timeline_")

        # 保存图表到临时目录并显示
        try:
            import matplotlib.pyplot as plt
            paths = []
            for i, (name, fig) in enumerate(plots.items()):
                if i >= 5:
                    plt.close(fig)
                    break
                fpath = os.path.join(self._timeline_tmpdir, f"{name}.png")
                fig.savefig(fpath, facecolor=fig.get_facecolor(), bbox_inches='tight')
                plt.close(fig)
                paths.append(fpath)

                # 在 QLabel 中显示
                lbl = self._plot_labels[i]
                pixmap = QPixmap(fpath)
                if not pixmap.isNull():
                    # 缩放到固定宽度，防止图片叠压
                    target_w = 720
                    scaled = pixmap.scaledToWidth(target_w, Qt.SmoothTransformation)
                    lbl.setPixmap(scaled)
                    lbl.setFixedHeight(scaled.height())
                    lbl.setVisible(True)

            self._timeline_plot_paths = paths
            generated_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            self._current_plot_assets = [
                {
                    "name": name,
                    "path": path,
                    "source": source_name,
                    "total_time": timeline.total_time,
                    "generated_at": generated_at,
                }
                for name, path in zip(list(plots)[:len(paths)], paths)
            ]
            self._visualization_history.append(
                f"- {generated_at}：从“{source_name}”生成 "
                f"{', '.join(item['name'] for item in self._current_plot_assets)}"
                f"（总时长 {timeline.total_time} s）"
            )
            self._btn_save_plots.setEnabled(len(paths) > 0)
            self._btn_3d_anim.setEnabled(True)
        except Exception as e:
            self._timeline_label.setText(f"图表显示失败: {e}")
            self._btn_save_plots.setEnabled(False)
            self._btn_3d_anim.setEnabled(False)

    def _active_visualization_timeline(self):
        """Select the analytic result timeline or the active simulation branch trace."""
        if self._prefer_simulation_timeline:
            engine = self.simulation_manager.active_engine
            return timeline_from_simulation_trace(engine.trace) if engine is not None else None
        return self.state_machine.timeline

    def _on_save_plots(self):
        """保存图表到 yuanli-qt 目录"""
        if not self._timeline_plot_paths:
            self.status_bar.showMessage("没有可保存的图表")
            return

        output_dir = os.path.dirname(os.path.abspath(__file__))
        ts_prefix = datetime.now().strftime("%Y%m%d_%H%M%S_")
        saved_count = 0

        for src_path in self._timeline_plot_paths:
            fname = ts_prefix + os.path.basename(src_path)
            dst_path = os.path.join(output_dir, fname)
            try:
                import shutil
                shutil.copy2(src_path, dst_path)
                saved_count += 1
            except Exception:
                pass

        self.status_bar.showMessage(f"已保存 {saved_count} 个图表到 {output_dir}")

    def _on_3d_animation(self):
        """生成3D动画并打开"""
        from plot_timeline import generate_3d_animation
        timeline = self._active_visualization_timeline()
        if timeline is None:
            return
        
        self._btn_3d_anim.setText("生成中...")
        self._btn_3d_anim.setEnabled(False)
        QApplication.processEvents()
        
        try:
            scene_objects = getattr(self, '_last_scene_objects', None)
            anim_path = generate_3d_animation(timeline, scene_objects=scene_objects)
            if anim_path and os.path.exists(anim_path):
                self._timeline_anim_path = anim_path
                generated_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                source_name = (
                    "当前持续模拟分支轨迹"
                    if self._prefer_simulation_timeline
                    else "普通判定解析时间轴"
                )
                self._animation_records.append({
                    "path": anim_path,
                    "source": source_name,
                    "total_time": timeline.total_time,
                    "generated_at": generated_at,
                })
                self._visualization_history.append(
                    f"- {generated_at}：从“{source_name}”生成 3D 动画 "
                    f"（{os.path.getsize(anim_path)} bytes；导出时复制到 `_assets`）"
                )
                os.startfile(anim_path)
                self._btn_3d_anim.setText("3D动画 ✓")
            else:
                self._visualization_history.append(
                    f"- {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}：3D 动画生成失败"
                )
                self._btn_3d_anim.setText("3D动画 ✗")
                QMessageBox.warning(self, "3D动画", "动画生成失败，可能缺少numpy或matplotlib依赖")
        except Exception as e:
            self._visualization_history.append(
                f"- {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}："
                f"3D 动画生成出错：{type(e).__name__}: {e}"
            )
            self._btn_3d_anim.setText("3D动画 ✗")
            QMessageBox.warning(self, "3D动画", f"动画生成出错: {e}")
        
        QTimer.singleShot(3000, lambda: self._btn_3d_anim.setText("3D动画"))
        QTimer.singleShot(3000, lambda: self._btn_3d_anim.setEnabled(True))

    def _cleanup_timeline_tmp(self):
        """清理临时目录"""
        if self._timeline_tmpdir:
            import shutil
            try:
                shutil.rmtree(self._timeline_tmpdir, ignore_errors=True)
            except Exception:
                pass
            self._timeline_tmpdir = None

    def _on_worker_error(self, err_msg: str):
        self._set_buttons_enabled(True)
        self._current_worker = None
        self.status_bar.showMessage(f"错误: {err_msg}")
        QMessageBox.critical(self, "计算错误", f"判定过程出错：\n{err_msg}")

    # ──────────────────────────────────────────────
    #  清除状态
    # ──────────────────────────────────────────────
    def on_clear_state(self):
        self.state_machine.clear()
        self.comp_log.clear()
        self.prev_data_str = ""
        self.simulation_manager.discard()
        self._simulation_action_history = []
        self._prefer_simulation_timeline = False
        self._current_plot_assets = []
        self._animation_records = []
        self._visualization_history = []
        self._judgment_history = []
        self.simulation_output.setPlainText(self.simulation_manager.format_display())
        self.state_output.setPlainText("【状态机】空（无历史计算结果）\n\n【计算日志】空")
        self.translation_output.clear()
        self.calc_output.clear()
        self.render_output.clear()
        # 清理时间轴图表
        self._timeline_plot_paths = []
        for lbl in self._plot_labels:
            lbl.clear()
            lbl.setVisible(False)
        self._timeline_label.setText("计算完成后，时间轴图表自动显示在此处")
        self._btn_save_plots.setEnabled(False)
        self._timeline_anim_path = None
        self._btn_3d_anim.setEnabled(False)
        self._cleanup_timeline_tmp()
        self.status_bar.showMessage("状态已清除")

    # ──────────────────────────────────────────────
    #  导出全量MD
    # ──────────────────────────────────────────────
    def on_export_md(self):
        """将当前问题+全部输出层导出为Markdown文件"""
        question = self.question_edit.toPlainText().strip()
        supplement = self.supplement_edit.toPlainText().strip()
        translation = self.translation_output.toPlainText()
        calculation = self.calc_output.toPlainText()
        rendering = self.render_output.toPlainText()
        sm_display = self.state_machine.format_display()
        log_display = self.comp_log.format_display()
        simulation_display = self.simulation_output.toPlainText()

        if not question and not translation and not calculation:
            self.status_bar.showMessage("没有可导出的内容")
            return

        now = datetime.now()
        filename = now.strftime("%Y%m%d_%H%M%S") + ".md"
        filepath = os.path.join(os.path.dirname(os.path.abspath(__file__)), filename)

        try:
            simulation_session = (
                self.simulation_manager.export_session()
                if self.simulation_manager.has_session else None
            )
            visualization = package_visualization_assets(
                filepath,
                plot_assets=self._current_plot_assets,
                animation_records=self._animation_records,
                visualization_history=self._visualization_history,
                simulation_session=simulation_session,
            )
            content = build_markdown_record(
                question=question,
                supplement=supplement,
                translation=translation,
                calculation=calculation,
                rendering=rendering,
                state=sm_display,
                computation_log=log_display,
                simulation=simulation_display,
                simulation_history=self._simulation_action_history,
                judgment_history=self._judgment_history[:-1],
                visualization=visualization["markdown"],
                exported_at=now,
            )
            with open(filepath, "w", encoding="utf-8") as f:
                f.write(content)
            asset_note = (
                f"，可视化资产 {len(visualization['files'])} 个"
                if visualization["files"] else ""
            )
            self.status_bar.showMessage(f"已导出: {filename}{asset_note}")
        except Exception as e:
            QMessageBox.critical(self, "导出失败", f"写入文件出错：\n{e}")

    # ──────────────────────────────────────────────
    #  配置操作
    # ──────────────────────────────────────────────
    def on_save_config(self):
        name = self.cfg_name_edit.text().strip()
        if not name:
            self.status_bar.showMessage("请输入配置名称")
            return
        cfg = self._collect_config()
        do_save_config(
            name, cfg["base_url"], cfg["api_key"],
            cfg["model"], cfg["temperature"],
        )
        self._refresh_config_list()
        # 选中刚保存的
        idx = self.config_combo.findText(name)
        if idx >= 0:
            self.config_combo.setCurrentIndex(idx)
        self.status_bar.showMessage(f"配置 '{name}' 已保存")

    def on_load_config(self):
        name = self.config_combo.currentText()
        if not name:
            self.status_bar.showMessage("请先选择一个配置")
            return
        result = do_load_config(name)
        # do_load_config 返回 5 个值：base_url, api_key, model, temperature, message
        if len(result) == 5:
            base_url, api_key, model, temperature, message = result
            self.cfg_url_edit.setText(base_url)
            self.cfg_key_edit.setText(api_key)
            self.cfg_model_edit.setText(model)
            self.cfg_temp_spin.setValue(temperature)
            self.status_bar.showMessage(message)
        else:
            self.status_bar.showMessage("加载配置失败")

    def on_delete_config(self):
        name = self.config_combo.currentText()
        if not name:
            self.status_bar.showMessage("请先选择要删除的配置")
            return
        do_delete_config(name)
        self._refresh_config_list()
        self.status_bar.showMessage(f"配置 '{name}' 已删除")

    def on_test_connection(self):
        cfg = self._collect_config()
        if not cfg["base_url"] or not cfg["model"]:
            self.status_bar.showMessage("请先填写 API 地址和模型名称")
            return
        self.btn_test_conn.setEnabled(False)
        self.status_bar.showMessage("测试连接中...")

        # 用简单的线程避免阻塞
        class _TestWorker(QThread):
            done = pyqtSignal(str)

            def __init__(self, base_url, api_key, model):
                super().__init__()
                self.base_url = base_url
                self.api_key = api_key
                self.model = model

            def run(self):
                msg = do_test_connection(self.base_url, self.api_key, self.model)
                self.done.emit(msg)

        self._test_worker = _TestWorker(cfg["base_url"], cfg["api_key"], cfg["model"])
        self._test_worker.done.connect(self._on_test_done)
        self._test_worker.start()

    def _on_test_done(self, msg):
        self.btn_test_conn.setEnabled(True)
        if "成功" in msg:
            self.status_bar.showMessage("连接成功")
            QMessageBox.information(self, "测试连接", msg)
        else:
            self.status_bar.showMessage("连接失败")
            QMessageBox.warning(self, "测试连接", msg)


# ═══════════════════════════════════════════════════════════════
#  入口
# ═══════════════════════════════════════════════════════════════

def main():
    app = QApplication(sys.argv)
    app.setStyle("Fusion")

    # 暗色调色板（兜底，确保未覆盖的控件也是暗色）
    palette = QPalette()
    palette.setColor(QPalette.Window, QColor(26, 26, 26))
    palette.setColor(QPalette.WindowText, QColor(160, 160, 160))
    palette.setColor(QPalette.Base, QColor(31, 31, 31))
    palette.setColor(QPalette.AlternateBase, QColor(42, 42, 42))
    palette.setColor(QPalette.ToolTipBase, QColor(31, 31, 31))
    palette.setColor(QPalette.ToolTipText, QColor(160, 160, 160))
    palette.setColor(QPalette.Text, QColor(176, 176, 176))
    palette.setColor(QPalette.Button, QColor(42, 42, 42))
    palette.setColor(QPalette.ButtonText, QColor(176, 176, 176))
    palette.setColor(QPalette.BrightText, QColor(255, 50, 50))
    palette.setColor(QPalette.Link, QColor(212, 168, 67))
    palette.setColor(QPalette.Highlight, QColor(61, 61, 45))
    palette.setColor(QPalette.HighlightedText, QColor(224, 216, 176))
    palette.setColor(QPalette.Disabled, QPalette.Text, QColor(85, 85, 85))
    palette.setColor(QPalette.Disabled, QPalette.ButtonText, QColor(85, 85, 85))
    app.setPalette(palette)

    # QSS
    app.setStyleSheet(get_dark_style())

    window = MainWindow()
    window.show()
    sys.exit(app.exec_())


if __name__ == "__main__":
    main()
