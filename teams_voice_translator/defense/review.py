"""Local dual-track preflight, recovery and question-linked replay."""
from __future__ import annotations

import os
import threading
import time
import wave
from pathlib import Path

from PySide6.QtCore import Qt, Signal, QTimer
from PySide6.QtWidgets import (QWidget, QHBoxLayout, QVBoxLayout, QLabel, QComboBox, QListWidget,
                                QPushButton, QTextBrowser, QSplitter, QFileDialog, QSlider)

from ..audio import DualTrackRecorder, MultiOutputPlayer, resolve_monitor_device, is_virtual_endpoint
from .archive import needs_check, read_archive, replay_parts, recover, summary
from .records import default_base_dir, new_meeting_folder


def play_local(settings, parts, start, cancel, progress):
    """A single monitor stream. Never use the meeting output for replay."""
    from ..audio import sd
    device = resolve_monitor_device(settings)
    info = sd.query_devices(device, "output")
    if is_virtual_endpoint(info["name"]) or device is not None and device == settings.shared.get("teams_output_device"):
        raise ValueError("试听输出是虚拟声卡，请在声卡设置里选择本机耳机")
    for begin, end, path in parts:
        if cancel.is_set():
            return
        if end <= start:
            continue
        with wave.open(str(path), "rb") as src:
            if src.getnchannels() != 1 or src.getsampwidth() != 2:
                raise ValueError("只支持本机单声道 PCM16 录音")
            rate = src.getframerate()
            src.setpos(min(src.getnframes(), round(max(0, start-begin)*rate)))
            with MultiOutputPlayer([device], rate) as out:
                while not cancel.is_set():
                    block = src.readframes(rate//10)
                    if not block:
                        break
                    out.write(block)
                    progress(begin+src.tell()/rate)


class Review(QWidget):
    result = Signal(str)
    position = Signal(float)
    test_done = Signal(object, str)
    checked = Signal(object, str)

    def __init__(self, window):
        super().__init__()
        self.host = window
        self.cancel = threading.Event()
        self.worker = None
        self.folder = None
        self.offset = None
        self.parts = []
        self.rows = []
        self.base = Path(window.settings.get("output_directory", "") or default_base_dir())
        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 6, 6, 6)
        top = QHBoxLayout()
        layout.addLayout(top)
        self.folders = QComboBox()
        self.folders.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        top.addWidget(self.folders, 1)

        def button(row, title, slot):
            b = QPushButton(title)
            b.clicked.connect(slot)
            row.addWidget(b)
            return b

        button(top, "刷新", lambda: self.refresh())
        button(top, "选择记录目录", self.choose)
        button(top, "检查并恢复副本", self.repair)
        self.test_button = button(top, "10 秒双轨试录", self.test_record)
        self.test_button.setToolTip("会前试录本机麦克风与评委回环，保存在记录目录。请让对方说话或播放测试音。")
        self.summary = QLabel()
        self.summary.setWordWrap(True)
        layout.addWidget(self.summary)
        split = QSplitter(Qt.Horizontal)
        self.questions = QListWidget()
        self.questions.setWordWrap(True)
        self.questions.setSpacing(6)
        self.questions.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.detail = QTextBrowser()
        split.addWidget(self.questions)
        split.addWidget(self.detail)
        split.setSizes([360, 640])
        layout.addWidget(split, 1)
        actions = QHBoxLayout()
        layout.addLayout(actions)
        self.track = QComboBox()
        for label, key in (("只听评委", "teacher_system"), ("我的麦克风", "microphone"), ("混合录音", "meeting_mixed")):
            self.track.addItem(label, key)
        actions.addWidget(self.track)
        self.start = button(actions, "本机回听", self.play)
        self.start.setObjectName("primaryButton")
        button(actions, "停止", self.stop)
        self.slider = QSlider(Qt.Horizontal)
        actions.addWidget(self.slider, 1)
        self.clock = QLabel("00:00")
        actions.addWidget(self.clock)
        self.status = QLabel("选择一次会议，点击问题定位到识别完成前约 12 秒，再点本机回听。")
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self.folders.currentIndexChanged.connect(self.load)
        self.track.currentIndexChanged.connect(self.index)
        self.questions.currentRowChanged.connect(self.seek_question)
        self.slider.sliderPressed.connect(self.stop)
        self.slider.valueChanged.connect(self.display_time)
        self.position.connect(self.tick)
        self.result.connect(self.status.setText)
        self.test_done.connect(self.after_test)
        self.checked.connect(self.after_check)

    def after_check(self, folder, message):
        self.refresh(folder)
        if not any(needs_check(f) for f in self.base.glob("答辩_*")):
            self.host.nav.button(2).setText("会后复盘")
        self.status.setText(message)

    def refresh(self, preferred=None):
        self.base = Path(self.host.settings.get("output_directory", "") or default_base_dir())
        self.stop()
        preferred = preferred or self.host.engine.archive_folder or self.folder
        try:
            folders = sorted((f for f in self.base.glob("答辩_*") if f.is_dir()), reverse=True)
            if preferred and preferred not in folders:
                folders.insert(0, preferred)
            self.folders.blockSignals(True)
            self.folders.clear()
            for f in folders:
                self.folders.addItem(f.name + (" · 待检查" if needs_check(f) and f != self.host.engine.archive_folder else ""), f)
            self.folders.setCurrentIndex(folders.index(preferred) if preferred in folders else 0)
        except OSError as exc:
            self.status.setText(str(exc))
        finally:
            self.folders.blockSignals(False)
        self.load()

    def choose(self):
        path = QFileDialog.getExistingDirectory(self, "选择包含录音文件夹的会议目录", str(self.base))
        if path:
            self.refresh(Path(path))

    def load(self):
        self.stop()
        self.folder = self.folders.currentData()
        self.questions.clear()
        self.rows, self.starts = [], {}
        self.detail.clear()
        self.summary.setText("暂无录音。开始答辩前可进行 10 秒双轨试录。")
        if self.folder:
            try:
                rows, self.starts, notes = read_archive(self.folder)
                self.rows = [r for r in rows if r.role == "committee"]
                for r in self.rows:
                    self.questions.addItem(time.strftime("%H:%M:%S", time.localtime(r.at)) + "    " + (r.translation or r.source))
                self.summary.setText(summary(self.folder))
                self.detail.setPlainText("录音检查记录\n\n" + ("\n".join(notes) or "暂无检查记录，可直接回听音轨。"))
                if notes:
                    self.questions.addItem("查看录音检查记录")
                self.notes = notes
                self.status.setText("点击评委发言可近似定位，拖动进度条微调。旧版记录可直接回听音轨。")
            except (OSError, ValueError, TypeError) as exc:
                self.status.setText(f"读取失败：{exc}")
        self.index()

    def index(self):
        self.stop()
        self.parts = []
        if self.folder:
            key = self.track.currentData()
            self.parts = replay_parts(self.folder, key, self.starts)
            if key == "microphone" and not self.parts:
                self.parts = replay_parts(self.folder, "我的麦克风", self.starts)
        self.offset = self.parts[0][0] if self.parts else 0
        self.slider.setRange(0, min(2147483647, max(0, int((self.parts[-1][1]-self.offset)*10))) if self.parts else 0)
        self.slider.setValue(0)
        self.start.setEnabled(bool(self.parts))
        self.display_time()
        self.seek_question(self.questions.currentRow())

    def display_time(self):
        def fmt(t):
            return f"{t//600:02d}:{(t//10)%60:02d}"
        self.clock.setText(f"{fmt(self.slider.value())} / {fmt(self.slider.maximum())}")

    def seek_question(self, i):
        if i < 0:
            return
        self.stop()
        if i >= len(self.rows):
            self.detail.setPlainText("\n".join(self.notes))
            return
        r = self.rows[i]
        self.detail.setPlainText(r.source + "\n\n" + r.translation)
        self.slider.setValue(min(self.slider.maximum(), max(0, int((r.at-self.offset-12)*10))))
        hit = any(a <= r.at <= b+2 for a, b, _ in self.parts)
        self.status.setText("已定位至识别完成前约 12 秒，可手动微调。" if hit else "此时间没有对应录音，请检查其他音轨或片段。")

    def tick(self, at):
        if not self.cancel.is_set() and not self.slider.isSliderDown():
            self.slider.setValue(int((at-self.offset)*10))

    def stop(self):
        self.cancel.set()

    def busy(self):
        return bool(self.worker and self.worker.is_alive())

    def available(self):
        if self.busy():
            self.stop()
            self.status.setText("正在停止上一次操作，请稍后重试。")
            return False
        if self.host.engine.state != "idle" or self.host.engine.recorder or self.host.engine.mic_recorder:
            self.status.setText("请先结束答辩，避免回听内容被录入会议。")
            return False
        return True

    def play(self):
        if not self.available() or not self.parts:
            return
        self.host._on_cancel()
        self.cancel = cancel = threading.Event()
        at = self.offset + self.slider.value()/10
        if at >= self.parts[-1][1]-.1:
            at = self.offset
        parts = self.parts
        self.status.setText("仅在本机试听设备回听，Esc 停止。")

        def run():
            try:
                play_local(self.host.settings, parts, at, cancel, self.position.emit)
                self.result.emit("已停止" if cancel.is_set() else "回听结束")
            except Exception as exc:
                self.result.emit(f"回听失败：{exc}")

        self.worker = threading.Thread(target=run, daemon=True)
        self.worker.start()

    def repair(self):
        if not self.folder or not self.available():
            return
        folder = self.folder
        self.status.setText("正在检查文件头和字幕日志，原件保持不变…")

        def run():
            try:
                dest, rows, count = recover(folder)
                self.checked.emit(folder, f"已恢复 {rows} 条字幕，修复 WAV 副本 {count} 个。目录 {dest}")
            except Exception as exc:
                self.result.emit(f"恢复失败：{exc}")

        self.worker = threading.Thread(target=run, daemon=True)
        self.worker.start()

    def test_record(self):
        if not self.available():
            return
        self.host._on_cancel()
        settings = self.host.settings.shared
        loop = settings.get("loopback_device")
        mic = settings.get("input_device")
        if loop is None:
            self.status.setText("请先在设置 → 声卡中指定评委声音回环。")
            return
        self.cancel = cancel = threading.Event()
        self.test_button.setEnabled(False)
        self.status.setText("正在试录，请说话，同时让对方发声或在会议耳机播放一段声音…")

        def run():
            rec = DualTrackRecorder()
            folder = None
            try:
                folder = new_meeting_folder(self.base)
                self.host.engine._resolve_recording_endpoint()
                rec.system_capture.expected_name = str(settings.get("loopback_device_name", "") or "")
                rec.start(mic, settings.get("loopback_device"), folder / "录音")
                try:
                    for i in range(10):
                        self.result.emit(f"试录还剩 {10-i} 秒，请说话并让会议耳机播放声音。")
                        if cancel.wait(1):
                            break
                finally:
                    rec.stop()
                missing = [name for name, sink in (("评委", rec.system_sink), ("麦克风", rec.microphone)) if not sink.signal_frames]
                msg = "、".join(missing)+"未检测到信号，请检查设备。" if missing else "两轨均检测到信号，请分别回听确认。"
                if rec.startup_warning:
                    msg = rec.startup_warning + "。" + msg
                self.test_done.emit(folder, ("已提前停止。" if cancel.is_set() else "") + msg)
            except Exception as exc:
                self.test_done.emit(folder, f"试录异常：{exc}")

        self.worker = threading.Thread(target=run, daemon=True)
        self.worker.start()

    def after_test(self, folder, message):
        self.test_button.setEnabled(True)
        self.refresh(folder)
        self.track.setCurrentIndex(0)
        self.status.setText(message)
