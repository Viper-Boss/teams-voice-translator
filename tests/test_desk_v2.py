"""Exercise the real writers and Qt views without an account, network or devices."""
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import wave
from pathlib import Path
from unittest.mock import patch, Mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtWidgets import QApplication
from teams_voice_translator import audio
from teams_voice_translator.audio import SystemAudioCapture as RealCapture
from teams_voice_translator.defense import ui, archive, review
from teams_voice_translator.defense.records import new_meeting_folder
from teams_voice_translator.defense.pipeline import DefenseEngine, EngineCallbacks, SegmentRecord
from teams_voice_translator.defense.settings import DefenseSettings


def pcm(seconds, value):
    return value.to_bytes(2, "little") * round(16000*seconds)


def samples(path):
    with wave.open(str(path), "rb") as wav:
        return wav.readframes(wav.getnframes())


def wait(predicate):
    start = time.monotonic()
    while time.monotonic() - start < 4:
        if predicate():
            return True
        time.sleep(.02)
    return False


class RecordingTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.base = Path(folder.name)
        self.settings = DefenseSettings(self.base)
        self.settings.set("output_directory", str(self.base))
        self.settings.shared.update({"loopback_device": 41})
        self.engine = DefenseEngine(self.settings, EngineCallbacks())
        self.addCleanup(self.engine.shutdown)
        for target in ("teams_voice_translator.audio.sd.RawInputStream", "teams_voice_translator.audio.SystemAudioCapture"):
            ctx = patch(target)
            ctx.start()
            self.addCleanup(ctx.stop)

    def start(self):
        self.engine._start_recording()
        return self.engine.recorder

    def test_restart_uses_same_named_headphones_after_device_renumbering(self):
        self.settings.shared.update({"loopback_device_name":"G4 [Loopback]"})
        available = [audio.LoopbackDevice(41,"CABLE Input [Loopback]",2,48000),
                     audio.LoopbackDevice(56,"G4 [Loopback]",2,48000)]
        with patch("teams_voice_translator.defense.pipeline.list_loopback_devices",return_value=available):
            rec = self.start()
        self.assertEqual(rec.system_capture.start.call_args.args[0], 56)
        self.engine._stop_recording()

    def test_wrong_physical_device_and_cable_rejected_before_open(self):
        with patch.object(audio, "pyaudio") as api:
            for name, loop in [("Other [Loopback]",True), ("CABLE Input [Loopback]",True), ("microphone",False)]:
                api.PyAudio.return_value.get_device_info_by_index.return_value = {"name":name, "isLoopbackDevice":loop}
                rec = RealCapture()
                rec.expected_name = "G4 [Loopback]"
                with self.assertRaises(RuntimeError):
                    rec.start(41, lambda b:None)
                api.PyAudio.return_value.open.assert_not_called()

    def test_mic_failure_still_writes_teacher(self):
        with patch.object(audio.sd, "RawInputStream", side_effect=RuntimeError("busy")):
            r = self.start()
        self.assertIn("仅录评委", self.engine.recording_status()[1])
        r.system_sink.write(pcm(1, 350))
        self.engine._stop_recording()
        self.assertEqual(samples(r.paths["system"]), pcm(1, 350))
        self.assertFalse(r.paths["mixed"].exists())

    def test_loopback_failure_still_writes_mic(self):
        audio.SystemAudioCapture.return_value.start.side_effect = RuntimeError("offline")
        r = self.start()
        self.assertIn("仅录麦克风", self.engine.recording_status()[1])
        r.microphone.write(pcm(1, 330))
        self.engine._stop_recording()
        self.assertEqual(samples(r.paths["microphone"]), pcm(1, 330))

    def test_idle_writes_last_callback_to_the_header(self):
        r = self.start()
        sink = r.system_sink
        sink.write(pcm(.1, 300))
        self.assertTrue(wait(lambda: sink.frames_written == 1600))
        sink.write(pcm(.1, 350))
        self.assertTrue(wait(lambda: archive.duration(sink.path) == .2))
        self.engine._stop_recording()

    def test_ten_minutes_crossing_two_boundaries_is_sample_exact(self):
        r = self.start()
        for i in range(61):
            n = 10 if i < 60 else .125
            r.microphone.write(pcm(n, 400))
            r.system_sink.write(pcm(n, 1500))
        self.engine._stop_recording()
        folder = self.engine.archive_folder
        for prefix, level in [("microphone",400), ("teacher_system",1500), ("meeting_mixed",1900)]:
            parts = archive.files(folder, prefix)
            self.assertEqual([archive.duration(f) for f in parts], [300,300,.125])
            for f in parts:
                self.assertEqual(samples(f), pcm(archive.duration(f),level))
        self.assertFalse((folder/archive.MARK).exists())
        _, starts, log = archive.read_archive(folder)
        self.assertIn("600.1",log[-1])
        spans = archive.replay_parts(folder, "teacher_system", starts)
        self.assertAlmostEqual(spans[1][0]-spans[0][0], 300)

    def test_silent_input_is_not_a_healthy_recording(self):
        r = self.start()
        r.system_sink.write(pcm(1,0))
        r.microphone.write(pcm(1,500))
        self.assertTrue(wait(lambda:r.system_sink.frames_written==16000))
        self.assertEqual(self.engine.recording_status()[0],"waiting")
        self.assertIn("静音",self.engine.recording_status()[1])
        r.system_sink.started_at -= 15
        self.engine._register_segment("committee","What is the method?")
        self.assertIn("识别有", self.engine.recording_status()[1])
        self.engine.check_recording()
        r.system_sink.write(pcm(.1,800))
        self.assertTrue(wait(lambda:r.system_sink.signal_frames>0))
        self.engine.check_recording()
        self.assertEqual(self.engine.recording_status()[0],"recording")
        self.assertGreater(r.system_sink.gap_frames,0)
        self.assertTrue(any("恢复" in note for note in archive.read_archive(self.engine.archive_folder)[2]))

    def test_disk_alert_and_stalled_writer(self):
        r = self.start()
        with patch("shutil.disk_usage",return_value=Mock(free=1024)):
            self.engine.check_recording()
        self.assertIn("空间不足",self.engine.recording_status()[1])
        r.system_sink.last_audio_at=time.monotonic()
        r.system_sink.last_write_at=time.monotonic()-7
        self.assertIn("停滞",self.engine.recording_status()[1])

    def test_journal_survives_incomplete_last_row_before_normal_exit(self):
        self.start()
        folder = self.engine.archive_folder
        self.assertTrue((folder/archive.MARK).is_file())
        key = self.engine._register_segment("committee","How?")
        self.engine._store_segment(key,"怎么做？",latency_ms=50)
        with (folder/archive.JOURNAL).open("ab") as f:
            f.write(b'{"partial":')
        self.assertTrue(archive.needs_check(folder))
        output, n, _ = archive.recover(folder)
        self.assertFalse(archive.needs_check(folder))
        self.assertTrue((folder/archive.MARK).exists())
        self.assertEqual(n,1)
        self.assertIn("怎么做？",(output/"会议全记录.md").read_text(encoding="utf8"))
        self.assertFalse((folder/"会议全记录.md").exists())

    def test_abrupt_child_exit_recovers_unpatched_final_pcm_without_overwriting(self):
        folder = new_meeting_folder(self.base)
        path = folder/"录音"/"teacher_system_20260101_120000.wav"
        code = """
import os,sys,time
from pathlib import Path
from teams_voice_translator.audio import PcmWaveSink
r=PcmWaveSink()
r.start(Path(sys.argv[1]),16000)
r.write(bytes(3200))
r.write(bytes(64000))
deadline=time.monotonic()+4
while r.frames_written < 33600 and time.monotonic()<deadline: time.sleep(.002)
os._exit(27 if r.frames_written==33600 else 1)
"""
        run = subprocess.run([sys.executable,"-c",code,str(path)],timeout=20)
        self.assertEqual(run.returncode,27)
        before = path.read_bytes()
        self.assertGreater(len(before),44)
        target, _, fixed = archive.recover(folder)
        self.assertEqual(path.read_bytes(),before)
        self.assertEqual(fixed,1)
        self.assertEqual(samples(target/path.name),before[44:])

    def test_disk_full_does_not_suppress_recognition(self):
        self.start()
        with patch.object(Path,"open", side_effect=OSError("disk full")):
            self.engine._register_segment("committee","Hello.")
        self.assertIn("disk full",self.engine.recording_status()[1])
        self.assertEqual(self.engine.segments()[0].source,"Hello.")

    def test_replay_seeks_and_does_not_use_program_output(self):
        r=self.start()
        r.system_sink.write(pcm(1,222)+pcm(1,777))
        self.engine._stop_recording()
        cancel = threading.Event()
        with patch.object(review,"resolve_monitor_device",return_value=12), \
             patch.object(audio.sd,"query_devices",return_value={"name":"Headphones"}), \
             patch.object(review,"MultiOutputPlayer") as player:
            review.play_local(self.settings, [(100,102,r.paths["system"])],101,cancel,lambda _:None)
            player.assert_called_once_with([12],16000)
            data = b"".join(c.args[0] for c in player.return_value.__enter__.return_value.write.call_args_list)
            self.assertEqual(data,pcm(1,777))
        with patch.object(audio.sd,"query_devices",return_value={"name":"CABLE Input (VB-Audio Virtual Cable)"}):
            with self.assertRaises(ValueError):
                review.play_local(self.settings, [],0,cancel,lambda _:None)

    def test_unique_folder_same_instant(self):
        self.assertNotEqual(new_meeting_folder(self.base,100000),new_meeting_folder(self.base,100000))


class DeskUiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app=QApplication.instance() or QApplication([])

    def setUp(self):
        t=tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.settings=DefenseSettings(Path(t.name))
        self.settings.set("output_directory",t.name)
        with patch.object(ui,"apply_default_loopback"), patch.object(ui.DefenseEngine,"start"):
            self.w=ui.DefenseWindow(self.settings)
        self.addCleanup(self.w.close)
        self.w.show()
        self.app.processEvents()

    def test_themes_and_navigation_keep_controls(self):
        w=self.w
        before=w.engine
        for width,height in ((1280,650),(1440,900),(1060,628)):
            w.resize(width,height)
            w.theme_button.click()
            self.app.processEvents()
            self.assertFalse(w.grab().isNull())
            self.assertTrue(w.direct_button.isVisible())
            self.assertTrue(w.translate_button.isVisible())
            self.assertTrue(w.qa_panel.regen_button.isVisible())
            self.assertTrue(w.recording_status_label.isVisible())
            self.assertGreaterEqual(w.qa_panel.answer_en.height(),52)
            self.assertEqual(DefenseSettings(self.settings.base_dir).get("desk_theme"),self.settings.get("desk_theme"))
        w.focus_check.click()
        self.assertFalse(w.qa_panel.isVisible())
        self.assertTrue(w.recording_status_label.isVisible())
        w.focus_check.click()
        self.assertTrue(w.qa_panel.isVisible())
        for i in range(6):
            w.stage_tabs.setCurrentIndex(i)
            self.app.processEvents()
            self.assertTrue(w.recording_status_label.isVisible())
            self.assertFalse(w.grab().isNull())
        self.assertIs(before,w.engine)
        w.theme_button.click()

    def test_original_and_translation_update_one_turn(self):
        w=self.w
        with patch.object(w.qa_panel,"collect_committee_segment"),patch.object(w.qa_panel,"update_committee_translation"),patch.object(w.phrase_panel,"suggest_for"):
            w._on_committee_recognized(1,"What <method>?")
            w._on_committee_done(1,"What <method>?","什么方法？")
        self.assertEqual(w.chat.browser.toPlainText().count("What <method>?"),1)
        self.assertIn("什么方法？",w.chat.browser.toPlainText())
        self.assertEqual(w.timeline.rowCount(),1)
        w.chat.languages.setCurrentIndex(1)
        self.assertNotIn("What",w.chat.browser.toPlainText())

    def test_replay_index_and_script_prompt(self):
        folder=new_meeting_folder(self.settings.base_dir)
        archive.Journal().segment(folder,SegmentRecord(1,"committee","Why?","为什么？"))
        self.w.open_review()
        self.w.review.questions.setCurrentRow(0)
        self.assertIn("为什么",self.w.review.detail.toPlainText())
        self.w.stage_tabs.setCurrentIndex(1)
        panel=self.w.script_panel
        panel.source_edit.setPlainText("Hello everyone.\nThis is the second page.")
        panel._split_clicked()
        panel.present_button.click()
        panel.paragraph_table.selectRow(1)
        self.assertIn("second page",panel.prompt.toPlainText())
        panel.present_button.click()
        self.assertTrue(panel.source_edit.isVisible())
