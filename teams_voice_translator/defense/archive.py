"""Crash-safe local meeting journal and read-only replay index."""
from __future__ import annotations

import json
import os
import threading
import time
import wave
from dataclasses import asdict
from pathlib import Path
from types import SimpleNamespace

JOURNAL = "答辩日志.jsonl"
MARK = "录音未结束.flag"


def needs_check(folder):
    # A recovery report acknowledges only the previous marker. Never delete
    # a live marker or suppress a later crash in the same meeting directory.
    marker = folder / MARK
    if not marker.is_file():
        return False
    try:
        created = marker.stat().st_mtime_ns
        return not any(p.stat().st_mtime_ns >= created for p in folder.glob("恢复_*/检查结果.txt"))
    except OSError:
        return True


class Journal:
    def __init__(self):
        self.lock = threading.Lock()
        self.error = ""

    def add(self, folder, kind, **data):
        if not folder:
            return
        try:
            with self.lock:
                with (folder / JOURNAL).open("a", encoding="utf-8") as f:
                    f.write(json.dumps(dict(event=kind, timestamp=time.time(), **data), ensure_ascii=False) + "\n")
                    f.flush()
                    os.fsync(f.fileno())
        except OSError as exc:
            self.error = f"会议日志写入失败：{exc}"

    def segment(self, folder, record):
        self.add(folder, "text", **asdict(record))


def read_archive(folder: Path):
    """Incomplete last rows after process termination are safe to ignore."""
    texts, parts, events = {}, {}, []
    log = folder / JOURNAL
    if log.is_file():
        with log.open("r", encoding="utf-8", errors="replace") as f:
            for line in f:
                try:
                    row = json.loads(line)
                    if row["event"] == "text":
                        item = SimpleNamespace(**row)
                        if item.role in ("committee", "me") and isinstance(item.source, str) and isinstance(item.translation, str):
                            float(item.at)
                            texts[int(item.seg_id)] = item
                    elif row["event"] == "start":
                        parts[row["stamp"]] = float(row.get("started", row["timestamp"]))
                    elif row["event"] in ("warning", "stop"):
                        events.append(str(row["message"]))
                except (AttributeError, KeyError, ValueError, TypeError):
                    continue
    return [texts[key] for key in sorted(texts)], parts, events


def files(folder, prefix):
    return sorted((folder / "录音").glob(prefix + "_*.wav"))


def duration(path):
    with wave.open(str(path), "rb") as wav:
        return wav.getnframes() / wav.getframerate()


def summary(folder):
    result = []
    for label, prefix in (("评委", "teacher_system"), ("麦克风", "microphone"), ("混合", "meeting_mixed")):
        seconds = broken = 0
        paths = files(folder, prefix)
        if prefix == "microphone":
            paths += files(folder, "我的麦克风")
        for path in paths:
            try:
                seconds += duration(path)
            except (wave.Error, OSError, EOFError):
                broken += 1
        result.append(f"{label} {int(seconds)//60:02d}:{int(seconds)%60:02d} / {len(paths)} 段"
                      + (f"（{broken} 段损坏）" if broken else ""))
    return "　".join(result)


def replay_parts(folder, prefix, starts):
    result = []
    offsets = {}
    for path in files(folder, prefix):
        stamp = path.stem[len(prefix)+1:].split("_p")[0]
        try:
            start = starts.get(stamp)
            if start is None:
                start = time.mktime(time.strptime(stamp[:15], "%Y%m%d_%H%M%S"))
            length = duration(path)
        except (ValueError, wave.Error, OSError, EOFError):
            continue
        pos = start + offsets.get(stamp, 0)
        result.append((pos, pos+length, path))
        offsets[stamp] = offsets.get(stamp, 0) + length
    return sorted(result)


def recover(folder):
    """Publish recovered copies separately. Never rewrite a user's original WAV or notes."""
    from .records import write_transcripts
    from ..audio import recording_stamp
    target = folder / ("恢复_" + recording_stamp())
    target.mkdir()
    rows, _, _ = read_archive(folder)
    if rows:
        (target / "字幕").mkdir()
        write_transcripts(target, rows)
    count = 0
    for prefix in ("teacher_system", "microphone", "我的麦克风"):
        for path in files(folder, prefix):
            # Only our own fixed 44-byte, mono PCM16 header is eligible.
            with path.open("rb") as src:
                h = src.read(44)
                if (len(h) != 44 or h[:4] != b"RIFF" or h[8:16] != b"WAVEfmt "
                        or h[20:24] != b"\x01\x00\x01\x00" or h[34:40] != b"\x10\x00data"):
                    continue
                n = (os.fstat(src.fileno()).st_size-44)//2
                if n <= 0 or n*2 == int.from_bytes(h[40:44], "little"):
                    continue
                with wave.open(str(target / path.name), "wb") as out:
                    out.setparams((1, 2, int.from_bytes(h[24:28], "little"), 0, "NONE", ""))
                    while n:
                        data = src.read(min(n, 65536)*2)
                        if len(data) < 2:
                            break
                        out.writeframesraw(data)
                        n -= len(data)//2
                count += 1
    (target / "检查结果.txt").write_text(summary(folder) + f"\n恢复字幕 {len(rows)} 条，修复 WAV 副本 {count} 个。正常音轨保留在原目录。", encoding="utf8")
    return target, len(rows), count
