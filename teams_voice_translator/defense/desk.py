"""2.0 workspace. One set of engine-bound widgets is shared across views."""
from __future__ import annotations

import html
import time
from PySide6.QtCore import Qt, QSize, QTimer
from PySide6.QtGui import QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import (
    QWidget, QFrame, QDialog, QVBoxLayout, QHBoxLayout, QTabWidget, QPushButton,
    QButtonGroup, QLabel, QSplitter, QTextBrowser, QSizePolicy, QProgressBar,
    QComboBox, QStackedWidget, QScrollArea,
)
from .theme import colors, apply_theme, style, LIGHT
from .review import Review
from .desk_icons import ICONS
from .archive import MARK, needs_check


def icon(widget, key, size=17, color=None):
    widget._icon_info = key, size, color
    pen = color or colors()["accent"]
    svg = QSvgRenderer(ICONS[key].replace("currentColor", pen).encode())
    pixmap = QPixmap(size*2, size*2)
    pixmap.fill(Qt.transparent)
    painter = QPainter(pixmap)
    svg.render(painter)
    painter.end()
    pixmap.setDevicePixelRatio(2.0)
    if isinstance(widget, QLabel):
        widget.setPixmap(pixmap)
    else:
        widget.setIcon(QIcon(pixmap))
        widget.setIconSize(QSize(size, size))


def label(row, text, name="dim"):
    item = QLabel(text)
    item.setObjectName(name)
    row.addWidget(item)
    return item


def button(row, text, slot, name="", symbol=None):
    b = QPushButton(text)
    b.setObjectName(name)
    b.clicked.connect(slot)
    if symbol:
        icon(b, symbol)
    row.addWidget(b)
    return b


def card(name="surface", margin=15):
    frame = QFrame()
    frame.setObjectName(name)
    layout = QVBoxLayout(frame)
    layout.setContentsMargins(margin, margin, margin, margin)
    layout.setSpacing(10)
    return frame, layout


def sheet(parent, title, width=820):
    dialog = QDialog(parent)
    dialog.setWindowTitle(title)
    dialog.resize(width, 300)
    dialog.setSizeGripEnabled(True)
    box = QVBoxLayout(dialog)
    box.setContentsMargins(20, 18, 20, 18)
    box.setSpacing(14)
    label(box, title, "title")
    return dialog, box


def present(dialog):
    dialog.show()
    dialog.raise_()
    dialog.activateWindow()


def qa_controls(panel, header, model, question):
    panel.options, box = sheet(panel, "助答设置")
    prefs = QHBoxLayout()
    for control in (panel.bank_check, panel.strictness_combo, panel.thinking_check, panel.popup_check,
                    panel.font_down_button, panel.font_up_button):
        header.removeWidget(control)
        prefs.addWidget(control)
    box.addLayout(prefs)
    model.removeWidget(panel.bank_button)
    question.removeWidget(panel.submit_question_button)
    box.addLayout(model)
    box.addLayout(question)
    label(box, "整题理解直接分析评委原文。请结合论文核对生成的答案。")
    button(box, "完成", panel.options.hide, "primaryButton")
    header.insertWidget(2, panel.submit_question_button)
    header.addWidget(panel.bank_button)
    panel.options_button = button(header, "助答设置", lambda: present(panel.options), "flat", "SlidersHorizontal")


class Conversation(QFrame):
    def __init__(self, host):
        super().__init__()
        self.setObjectName("speaker")
        self.host = host
        self.turns = {}
        self.pending = {}
        self.drafts = {}
        self.mode = 0
        box = QVBoxLayout(self)
        box.setContentsMargins(18, 13, 18, 12)
        head = QHBoxLayout()
        box.addLayout(head)
        icon(label(head, ""), "MessagesSquare", 21)
        label(head, "实时对话", "title")
        head.addStretch()
        self.languages = QComboBox()
        self.languages.addItems(["双语", "中文", "English"])
        self.languages.currentIndexChanged.connect(self.render)
        head.addWidget(self.languages)
        head.addWidget(host.focus_check)
        self.browser = QTextBrowser()
        self.browser.setObjectName("feed")
        self.browser.setOpenLinks(False)
        box.addWidget(self.browser, 1)
        bottom = QHBoxLayout()
        box.addLayout(bottom)
        self.route = label(bottom, "尚未监听")
        self.route.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        bottom.setStretch(0, 1)
        button(bottom, "音频检查", host.open_review, "flat", "Headphones")
        bottom.addWidget(host.overlay_check)
        self.delay = QTimer(self)
        self.delay.setSingleShot(True)
        self.delay.timeout.connect(self.render)
        self.render()
        self.follow = True
        bar = self.browser.verticalScrollBar()
        bar.valueChanged.connect(lambda v: setattr(self, "follow", v >= bar.maximum()-8))
        bar.rangeChanged.connect(lambda lo, hi: bar.setValue(hi) if self.follow else None)

    def update_route(self):
        name = self.host.committee_device_label.text() or "请在设置中选择评委回环设备"
        self.route.setToolTip(name)
        self.route.setText(self.route.fontMetrics().elidedText(name, Qt.ElideMiddle, max(100, self.route.width())))

    def draft(self, role, text):
        self.drafts[role] = text.strip()
        if not self.delay.isActive():
            self.delay.start(90)

    def push(self, key, who, source, translation=""):
        if key not in self.turns:
            self.drafts.pop(who, None)
        self.turns[key] = (who, source, translation, self.turns.get(key, (None,)*4)[3] or time.strftime("%H:%M:%S"))
        if len(self.turns) > 100:
            self.turns.pop(min(self.turns))
        self.render()

    def render(self, *_):
        c = colors()
        bar = self.browser.verticalScrollBar()
        old, follow = bar.value(), bar.value() >= bar.maximum()-8
        size = 23 if self.host.focus_check.isChecked() else 18
        self.update_route()
        rows = []
        lang = self.languages.currentIndex()
        latest = max((k for k, v in self.turns.items() if v[0] == "评委"), default=None)
        for key in sorted(self.turns):
            who, src, dst, at = self.turns[key]
            en, zh = (src, dst) if who == "评委" else (dst, src)
            current = key == latest
            color = c["ok"] if who == "评委" else c["accent"]
            badge = "　最近提问" if current else ""
            parts = [f'<p style="margin:16px 0 4px;color:{color};font-size:14px"><b>{who}</b>　{at}{badge}</p>']
            for text, show, px, fg in ((en, lang != 1, size-1 if lang == 0 else size+1, c["sub"] if lang == 0 else c["ink"]),
                                      (zh, lang != 2, size+2 if current else size, c["ink"])):
                if show and text:
                    weight = 600 if current and (text == zh or lang==2) else 400
                    parts.append(f'<p style="margin:4px 0;line-height:135%;color:{fg};font-size:{px}px;font-weight:{weight}">{html.escape(text)}</p>')
            if current:
                rows.append(f'<table width="100%" cellspacing="0" cellpadding="12" bgcolor="{c["soft"]}"><tr><td>{"".join(parts)}</td></tr></table>')
            else:
                rows.append("".join(parts))
        for who, text in self.drafts.items():
            if text:
                rows.append(f'<p style="color:{c["accent"]};font-size:{size}px">{who} · {html.escape(text)}</p>')
        if not rows:
            rows.append(f'<p style="font-size:24px;color:{c["ink"]};margin-top:42px"><b>准备好开始了吗？</b></p>'
                        f'<p style="font-size:16px;line-height:155%;color:{c["sub"]}">开始答辩后，评委的英文原话和中文翻译会显示在这里。<br>你可以用原声回答，也可以说中文，让软件翻译后发声。</p>'
                        f'<table width="100%" cellpadding="16" bgcolor="{c["soft"]}"><tr><td style="color:{c["accent"]};font-size:15px"><b>会前建议</b>　试录 10 秒，分别回听评委和麦克风。</td></tr></table>')
        self.browser.setHtml("".join(rows))
        self.follow = follow
        bar.setValue(bar.maximum() if follow else old)


def setup(host, root, layout, tools, live, script, recent, input_box):
    root.setObjectName("desk")
    layout.setContentsMargins(19, 12, 19, 4)
    layout.setSpacing(10)
    header = QHBoxLayout()
    header.setSpacing(9)
    layout.addLayout(header)
    logo = label(header, "")
    logo.setFixedSize(37, 37)
    logo.setAlignment(Qt.AlignCenter)
    logo.setStyleSheet("background:#6154e9;border-radius:11px")
    icon(logo, "AudioLines", 24, "#ffffff")
    label(header, "留子答辩器", "brand")
    header.addSpacing(14)
    host.nav = QButtonGroup(host)
    for i, (name, symbol) in enumerate((("实时答辩","Radio"), ("讲稿朗读","Presentation"), ("会后复盘","History"))):
        b = button(header, name, lambda checked, k=i: host.stage_tabs.setCurrentIndex(k), "nav", symbol)
        b.setCheckable(True)
        host.nav.addButton(b, i)
    host.nav.button(0).setChecked(True)
    header.addStretch()
    host.state_pill.setFixedWidth(96)
    header.addWidget(host.state_pill)
    host.tool_button = button(header, "会前准备", lambda: present(tools), "", "Library")
    host.theme_button = button(header, "", lambda: toggle_theme(host), "flat")
    host.settings_button.setText("设置")
    icon(host.settings_button, "Settings")
    header.addWidget(host.settings_button)
    header.addWidget(host.start_button)
    host.start_button.setMinimumWidth(100)

    health = QHBoxLayout()
    health.setContentsMargins(4, 0, 4, 0)
    layout.addLayout(health)
    health.addWidget(host.auto_record_check)
    host.recording_status_label.setWordWrap(False)
    host.recording_status_label.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
    health.addWidget(host.recording_status_label, 1)
    host.meters = []
    for name in ("评委", "麦克风"):
        label(health, name)
        meter = QProgressBar()
        meter.setTextVisible(False)
        meter.setFixedSize(74, 7)
        health.addWidget(meter)
        host.meters.append(meter)
    button(health, "录音检查", host.open_review, "flat", "ShieldCheck")
    button(health, "重连录音", host.engine.restart_recording, "flat")
    health.addWidget(host.check_button)

    host.stage_tabs.tabBar().hide()
    host.review = Review(host)
    scroll = QScrollArea()
    scroll.setWidgetResizable(True)
    host.stage_tabs.removeTab(1)
    scroll.setWidget(script)
    host.stage_tabs.addTab(scroll, "讲稿朗读台")
    host.stage_tabs.addTab(host.review, "会后复盘")
    host.stage_tabs.addTab(host.timeline_panel, "本场记录")
    host.stage_tabs.addTab(host.phrase_panel, "全部用语")
    host.stage_tabs.addTab(live, "分栏字幕")
    layout.addWidget(host.stage_tabs, 1)
    host.chat = Conversation(host)
    host.split.insertWidget(0, host.chat)
    host.split.setHandleWidth(14)
    host.split.setChildrenCollapsible(False)
    host.split.setSizes([620, 660])
    host.focus_check.toggled.connect(lambda enabled: (host.qa_panel.setVisible(not enabled), host.chat.render()))

    host.phrase_strip = QWidget()
    quick = QHBoxLayout(host.phrase_strip)
    quick.setContentsMargins(0, 0, 0, 0)
    quick.setSpacing(7)
    icon(label(quick, ""), "MessageSquareQuote")
    label(quick, "快捷用语")
    host.shortcuts = []
    for n in range(5):
        b = button(quick, "", lambda _, k=n: speak_shortcut(host, k))
        b.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        quick.setStretchFactor(b, 1)
        host.shortcuts.append(b)
    button(quick, "全部用语", lambda: host.stage_tabs.setCurrentIndex(4), "flat")
    quick.addWidget(host.background_toggle)
    button(quick, "调节", lambda: present(host.bed), "flat", "ListMusic")
    layout.addWidget(host.phrase_strip)
    host.recent = recent
    for b in host.recent_buttons:
        b.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
    recent.hide()
    layout.addWidget(recent)
    host.dock, box = card("dock", 11)
    controls = QHBoxLayout()
    box.addLayout(controls)
    for b, sym in ((host.direct_button,"Mic"), (host.translate_button, "Languages")):
        icon(b, sym)
        b.setMinimumSize(115, 36)
        controls.addWidget(b)
    controls.addWidget(host.continuous_check)
    controls.addWidget(host.live_monitor_button)
    controls.addStretch()
    host.recent_switch = button(controls, "最近 5 句", lambda checked: host.recent.setVisible(checked), "flat")
    host.recent_switch.setCheckable(True)
    button(controls, "分栏字幕", lambda: host.stage_tabs.setCurrentIndex(5), "flat")
    button(controls, "本场记录", lambda: host.stage_tabs.setCurrentIndex(3), "flat", "Clock3")
    controls.addWidget(host.input_pause_button)
    controls.addWidget(host.stop_button)
    box.addWidget(input_box)
    layout.addWidget(host.dock)
    host.statusBar().addPermanentWidget(host.latency_label)
    host.latency_label.setMaximumWidth(440)
    host.statusBar().showMessage("会前准备  ·  导入论文、选择情景和音色、查看消费记录")
    host.background_combo.setMinimumWidth(320)
    host.stage_tabs.currentChanged.connect(lambda index: switched(host, index))
    host.audio_timer = QTimer(host)
    host.audio_timer.timeout.connect(lambda: update_meters(host))
    host.audio_timer.start(180)
    host.shortcut_key = None
    refresh_shortcuts(host)
    theme_icon(host)
    QTimer.singleShot(300, host, lambda: check_prior(host))


def check_prior(host):
    try:
        base = host.review.base
        latest = sorted(base.glob("答辩_*/"+MARK), reverse=True)
        if any(needs_check(mark.parent) for mark in latest):
            host.statusBar().showMessage("发现未正常结束的录音，请到「会后复盘」检查并恢复副本。")
            host.nav.button(2).setText("复盘 · 待检查")
    except OSError:
        pass


def speak_shortcut(host, k):
    if k < len(host.shortcut_items):
        host.phrase_panel.speak(host.shortcut_items[k])


def refresh_shortcuts(host):
    panel = host.phrase_panel
    phrases = {p.id:p for p in panel.phrases}
    chosen = getattr(panel, "_desk_suggestions", [])
    ids = list(dict.fromkeys(chosen + ["c1","t2","c2","t5","t6"] + list(phrases)))
    host.shortcut_items = [phrases[i] for i in ids if i in phrases][:5]
    for k, b in enumerate(host.shortcuts):
        b.setVisible(k < len(host.shortcut_items))
        if k < len(host.shortcut_items):
            p = host.shortcut_items[k]
            text = p.label()
            b.setText(b.fontMetrics().elidedText(text, Qt.ElideRight, max(60, b.width()-27)))
            b.setToolTip(p.label()+"\n"+p.en)
            b.setObjectName("selected" if p.id in chosen else "")
            b.style().unpolish(b)
            b.style().polish(b)


def update_meters(host):
    now = time.monotonic()
    rec = host.engine.recorder
    tracks = (rec.system_sink, rec.microphone) if rec else (None, host.engine.mic_recorder)
    for bar, track in zip(host.meters, tracks):
        level = track.level if track and isinstance(track.last_write_at, (int, float)) and now-track.last_write_at < .6 else 0
        bar.setValue(min(100, int((level/12000)**.4 * 100)))
    key = (id(host.phrase_panel.phrases), tuple(getattr(host.phrase_panel, "_desk_suggestions", [])), host.width())
    if key != host.shortcut_key:
        host.shortcut_key = key
        refresh_shortcuts(host)
    host.chat.update_route()


def switched(host, index):
    host.nav.button(index if index < 3 else 0).setChecked(True)
    host.nav.button(0).setText("实时答辩" if index < 3 else "返回答辩")
    if index == 2:
        host.review.refresh()
    else:
        host.review.stop()
    if index == 1:
        script_view(host.script_panel)
    host.dock.setVisible(index != 2)
    host.phrase_strip.setVisible(index != 2)
    adapt(host)


def theme_icon(host):
    day = colors() is LIGHT
    icon(host.theme_button, "Moon" if day else "Sun", 19)
    host.theme_button.setToolTip("切换深色" if day else "切换浅色")
    host.theme_button.setAccessibleName(host.theme_button.toolTip())


def toggle_theme(host):
    choice = "dark" if colors() is LIGHT else "light"
    host.settings.set("desk_theme", choice)
    apply_theme(choice)
    for child in host.findChildren(QWidget):
        if hasattr(child, "_icon_info"):
            icon(child, *child._icon_info)
    theme_icon(host)
    host.chat.render()
    host._refresh_recording_status()
    script_view(host.script_panel)


def setup_script(panel, edit_controls, columns, left, right, render, outer):
    row = QHBoxLayout()
    label(row, "讲稿朗读台", "title")
    row.addStretch()
    panel.present_button = button(row, "演讲模式", lambda: switch_script(panel))
    panel.present_button.setCheckable(True)
    outer.insertLayout(0, row)
    panel.edit_controls = edit_controls
    panel.source_column = left
    panel.line_column = right
    panel.columns = columns
    panel.render_controls = render
    panel.prompt = QTextBrowser()
    panel.prompt.setPlaceholderText("切换到编辑模式，导入并切分讲稿。")
    columns.addWidget(panel.prompt)
    panel.prompt.hide()
    panel.presentation_progress = QProgressBar()
    panel.presentation_progress.setFixedHeight(6)
    panel.presentation_progress.setTextVisible(False)
    outer.insertWidget(outer.indexOf(columns)+1, panel.presentation_progress)
    panel.line_table.itemSelectionChanged.connect(lambda: script_view(panel))
    panel.line_table.setColumnWidth(2, 145)
    panel.paragraph_table.setColumnWidth(2, 120)
    columns.setSizes([350, 350, 460, 0])


def switch_script(panel):
    active = panel.present_button.isChecked()
    panel.present_button.setText("返回编辑" if active else "演讲模式")
    for widget in (panel.edit_controls, panel.source_column, panel.line_column, panel.render_controls):
        widget.setVisible(not active)
    panel.prompt.setVisible(active)
    panel.columns.setSizes([0, 380, 0, 700] if active else [350,350,460,0])
    script_view(panel)


def script_view(panel):
    if not hasattr(panel, "prompt") or not panel.present_button.isChecked():
        return
    p = panel._current_paragraph()
    if p is None:
        panel.prompt.clear()
        return
    c = colors()
    lines = []
    for i, line in enumerate(p.lines):
        color = c["accent"] if i == panel.line_table.currentRow() else c["ink"]
        lines.append(f'<p style="font-size:23px;line-height:145%;color:{color}"><a name="line{i}"></a>{html.escape(line.text)}</p>')
    backup = [s.strip() for s in panel._chinese_backup.splitlines() if s.strip()]
    if len(backup) == len(panel.document.paragraphs):
        lines.append(f'<p style="font-size:17px;color:{c["sub"]}">{html.escape(backup[panel.paragraph_table.currentRow()])}</p>')
    panel.prompt.setHtml("".join(lines))
    panel.prompt.scrollToAnchor("line"+str(panel.line_table.currentRow()))

def adapt(host):
    small = host.height() < 750
    host.recent_switch.setVisible(small)
    host.recent.setVisible(host.stage_tabs.currentIndex()!=2 and
                           (host.recent_switch.isChecked() if small else bool(host._recent_spoken)))
    panel = host.qa_panel
    if getattr(host, "_is_compact", None) == small:
        return
    host._is_compact = small
    host.centralWidget().layout().setSpacing(5 if small else 10)
    host.dock.layout().setSpacing(4 if small else 10)
    host.dock.layout().setContentsMargins(10, 5 if small else 11, 10, 5 if small else 11)
    panel.layout().setSpacing(4 if small else 6)
    panel.answer_scroll.setMaximumHeight(75 if small else 146)
    panel.answer_split.setSizes([600,400])
    # Editing actions use a compact row while speech transport stays in reach.
    if small:
        for b in (panel.restore_button, panel.save_bank_button):
            panel.edit_row.removeWidget(b)
            panel.options.layout().insertWidget(panel.options.layout().count()-1, b)
            b.show()
        panel.edit_row.removeWidget(panel.regen_button)
        panel.voice_row.insertWidget(1, panel.regen_button)
        panel.regen_button.show()
    else:
        for b in (panel.restore_button, panel.regen_button, panel.save_bank_button):
            panel.edit_row.addWidget(b)
            b.show()
    host.chat.follow = True
    QTimer.singleShot(0, host.chat, lambda: host.chat.browser.verticalScrollBar().setValue(
        host.chat.browser.verticalScrollBar().maximum()))
