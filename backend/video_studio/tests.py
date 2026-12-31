"""Test cho app video_studio (parser, timeline, renderer, compositor, lệnh render_video).

Không gọi mạng: edge-tts được thay bằng bản giả trong test. Phần render thật
(ffmpeg/Playwright) tự bỏ qua nếu máy không có công cụ.
"""

from __future__ import annotations

import json
import math
import os
import struct
import subprocess
import sys
import tempfile
import types
import wave
from io import StringIO
from types import SimpleNamespace
from unittest import mock, skipUnless

from django.core.management import CommandError, call_command
from django.test import SimpleTestCase

from video_studio import audio, compositor, pipeline, renderer, runtime
from video_studio.audio import (
    AUDIO_SAMPLE_RATE,
    MUSIC_BELOW_VOICE_DB,
    AudioError,
    build_audio_and_timeline,
    build_music_mix_filter,
    build_voice_filter,
    compute_timeline,
    measure_mean_volume,
    synthesize_scene,
)
from video_studio.compositor import (
    TOTAL_TIMEOUT_SECONDS,
    CompositorError,
    LockTimeout,
    build_ffmpeg_command,
    compose_video,
    probe_video_info,
    render_lock,
    write_concat_file,
)
from video_studio.renderer import RendererError, build_scene_html, render_scenes, safe_zone
from video_studio.script import (
    DEFAULT_LOGO,
    DEFAULT_VOICE,
    ScriptError,
    VideoScript,
    duration_warnings,
)

BACKEND_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def write_wav(path: str, seconds: float, sample_rate: int = AUDIO_SAMPLE_RATE) -> None:
    """Ghi tệp WAV im lặng thật (không cần thư viện ngoài)."""
    frames = int(round(seconds * sample_rate))
    with wave.open(path, "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(sample_rate)
        handle.writeframes(b"\x00\x00" * frames)


def write_tone(path: str, seconds: float, freq: float = 440.0, amplitude: float = 0.3,
               sample_rate: int = AUDIO_SAMPLE_RATE) -> None:
    """Ghi WAV có tiếng (sóng sin) để đo mức âm thật."""
    frames = int(round(seconds * sample_rate))
    with wave.open(path, "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(sample_rate)
        samples = []
        for index in range(frames):
            value = int(32767 * amplitude * math.sin(2 * math.pi * freq * index / sample_rate))
            samples.append(struct.pack("<h", max(-32768, min(32767, value))))
        handle.writeframes(b"".join(samples))


def write_png(path: str, size=(108, 192), color=(20, 60, 140)) -> None:
    try:
        from PIL import Image
    except ImportError:  # pragma: no cover - Pillow có trong requirements
        Image = None
    if Image is not None:
        Image.new("RGB", size, color).save(path)
    else:  # pragma: no cover
        # PNG 1x1 tối thiểu nếu không có Pillow.
        with open(path, "wb") as handle:
            handle.write(
                bytes.fromhex(
                    "89504e470d0a1a0a0000000d49484452000000010000000108020000009077"
                    "53de0000000c4944415478da6364f8cf0000000300010f8f4b5e0000000049454e44ae426082"
                )
            )


class ScriptTests(SimpleTestCase):
    def test_defaults_vertical_1080x1920_vietnamese_voice(self):
        script = VideoScript.from_dict(
            {"title": "Reel thử", "scenes": [{"text": "Xin chào tiếng Việt"}]}
        )
        self.assertEqual(script.aspect_ratio, "9:16")
        self.assertEqual((script.width, script.height), (1080, 1920))
        self.assertEqual(script.fps, 30)
        self.assertEqual(script.voice, "vi-VN-HoaiMyNeural")
        self.assertEqual(script.voice, DEFAULT_VOICE)
        self.assertEqual(script.logo, DEFAULT_LOGO)
        self.assertTrue(os.path.isfile(script.logo))
        self.assertTrue(script.is_reel)
        scene = script.scenes[0]
        self.assertEqual(scene.text, "Xin chào tiếng Việt")
        self.assertEqual(scene.subtitle, "")
        self.assertIsNone(scene.image)
        self.assertIsNone(scene.duration)

    def test_16_9_option(self):
        script = VideoScript.from_dict(
            {
                "aspect_ratio": "16:9",
                "scenes": [{"headline": "Chữ chính", "sub": "Phụ đề", "duration": 4}],
            }
        )
        self.assertEqual((script.width, script.height), (1920, 1080))
        self.assertEqual(script.scenes[0].text, "Chữ chính")
        self.assertEqual(script.scenes[0].subtitle, "Phụ đề")
        self.assertEqual(script.scenes[0].duration, 4.0)

    def test_relative_image_and_music_resolved_from_script_dir(self):
        with tempfile.TemporaryDirectory() as tmp:
            write_png(os.path.join(tmp, "anh.png"))
            write_wav(os.path.join(tmp, "nhac.wav"), 0.2)
            script = VideoScript.from_dict(
                {
                    "music": "nhac.wav",
                    "scenes": [{"text": "A", "image": "anh.png"}],
                },
                base_dir=tmp,
            )
            self.assertEqual(script.scenes[0].image, os.path.join(tmp, "anh.png"))
            self.assertEqual(script.music, os.path.join(tmp, "nhac.wav"))

    def test_invalid_scripts_rejected(self):
        bad_cases = [
            ({"scenes": []}, "scenes"),
            ({"aspect_ratio": "1:1", "scenes": [{"text": "A"}]}, "9:16"),
            ({"scenes": [{"text": "   "}]}, "text"),
            ({"scenes": ["không phải dict"]}, "đối tượng"),
            ({"scenes": [{"text": "A", "duration": 0}]}, "duration"),
            ({"scenes": [{"text": "A", "duration": "năm"}]}, "duration"),
            ({"scenes": [{"text": "A", "subtitle": 5}]}, "subtitle"),
            ({"scenes": [{"text": "A", "image": "không-có.png"}]}, "Không tìm thấy"),
            ({"music": "không-có.mp3", "scenes": [{"text": "A"}]}, "Không tìm thấy"),
            ({"fps": 5, "scenes": [{"text": "A"}]}, "fps"),
            ({"scenes": [{"text": "A"}], "voice": ""}, "voice"),
        ]
        for data, expected in bad_cases:
            with self.subTest(data=data):
                with self.assertRaises(ScriptError) as ctx:
                    VideoScript.from_dict(data)
                self.assertIn(expected, str(ctx.exception))

    def test_load_json_errors_and_base_dir(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(ScriptError):
                VideoScript.load_json(os.path.join(tmp, "khong-ton-tai.json"))
            bad = os.path.join(tmp, "bad.json")
            with open(bad, "w", encoding="utf-8") as handle:
                handle.write("{not json")
            with self.assertRaises(ScriptError) as ctx:
                VideoScript.load_json(bad)
            self.assertIn("JSON", str(ctx.exception))
            write_png(os.path.join(tmp, "hinh.png"))
            good = os.path.join(tmp, "good.json")
            with open(good, "w", encoding="utf-8") as handle:
                json.dump(
                    {
                        "title": "Từ file",
                        "scenes": [{"text": "Cảnh một", "image": "hinh.png", "duration": 25}],
                    },
                    handle,
                    ensure_ascii=False,
                )
            script = VideoScript.load_json(good)
            self.assertEqual(script.scenes[0].image, os.path.join(tmp, "hinh.png"))
            self.assertEqual(script.base_dir, tmp)

    def test_reel_duration_warnings_20_to_30_seconds(self):
        self.assertEqual(duration_warnings(24.0, "9:16"), [])
        self.assertEqual(duration_warnings(20.0, "9:16"), [])
        self.assertEqual(duration_warnings(30.0, "9:16"), [])
        short = duration_warnings(12.5, "9:16")
        self.assertEqual(len(short), 1)
        self.assertIn("ngắn hơn", short[0])
        long = duration_warnings(45.0, "9:16")
        self.assertEqual(len(long), 1)
        self.assertIn("dài hơn", long[0])
        # 16:9 không áp khuyến nghị reel dọc.
        self.assertEqual(duration_warnings(5.0, "16:9"), [])

    def test_script_attaches_estimated_warnings_and_keeps_in_range_clean(self):
        short = VideoScript.from_dict(
            {"scenes": [{"text": "Một câu ngắn", "duration": 2}, {"text": "Hai", "duration": 2}]}
        )
        self.assertTrue(short.warnings)
        ok = VideoScript.from_dict({"scenes": [{"text": "Chào", "duration": 25}]})
        self.assertEqual(ok.warnings, [])
        self.assertEqual(ok.estimated_total_duration(), 25.0)


class AudioTests(SimpleTestCase):
    def test_voice_and_music_levels(self):
        self.assertEqual(DEFAULT_VOICE, "vi-VN-HoaiMyNeural")
        self.assertGreaterEqual(MUSIC_BELOW_VOICE_DB, 20)
        flt = build_music_mix_filter(12.5)
        self.assertIn("volume=-22.00dB", flt)
        self.assertIn("amix=inputs=2:duration=first,volume=2", flt)
        self.assertIn("atrim=0:12.500", flt)
        custom = build_music_mix_filter(5.0, gain_db=-25.5)
        self.assertIn("volume=-25.50dB", custom)
        self.assertIn("atrim=0:5.000", custom)

    def test_compute_timeline_uses_real_audio_and_script_minimum(self):
        script = VideoScript.from_dict(
            {
                "scenes": [
                    {"text": "Cảnh một", "subtitle": "Phụ 1"},
                    {"text": "Cảnh hai", "duration": 5.0},
                ]
            }
        )
        timeline = compute_timeline(script, [2.0, 1.2])
        first, second = timeline["scenes"]
        # Cảnh 1: giọng 2.0 + nghỉ 0.35.
        self.assertEqual(first["start"], 0.0)
        self.assertEqual(first["voice_end"], 2.0)
        self.assertEqual(first["end"], 2.35)
        self.assertEqual(first["pad_seconds"], 0.35)
        # Cảnh 2: tối thiểu 5.0 giây kịch bản dù giọng chỉ 1.2s.
        self.assertEqual(second["start"], 2.35)
        self.assertEqual(second["voice_end"], 3.55)
        self.assertEqual(second["end"], 7.35)
        self.assertEqual(second["duration"], 5.0)
        self.assertEqual(second["pad_seconds"], 3.8)
        self.assertEqual(timeline["total_duration"], 7.35)
        self.assertEqual(timeline["width"], 1080)
        self.assertEqual(timeline["height"], 1920)

    def test_compute_timeline_rejects_bad_inputs(self):
        script = VideoScript.from_dict({"scenes": [{"text": "A"}, {"text": "B"}]})
        with self.assertRaises(AudioError):
            compute_timeline(script, [1.0])
        with self.assertRaises(AudioError):
            compute_timeline(script, [1.0, 0.0])

    def test_voice_filter_pads_only_when_needed(self):
        flt = build_voice_filter([0.35, 0.0])
        self.assertIn("[0:a]aresample=24000", flt)
        self.assertIn("apad=pad_len=8400", flt)
        self.assertNotIn("[1:a]aresample=24000,aformat=sample_fmts=fltp:channel_layouts=mono,apad", flt)
        self.assertIn("concat=n=2:v=0:a=1[voice]", flt)

    def test_build_audio_with_mocked_tts_and_runner(self):
        script = VideoScript.from_dict(
            {
                "scenes": [{"text": "Xin chào", "subtitle": "Chào"}, {"text": "Tạm biệt"}],
                "music": None,
            }
        )
        calls = {"synth": [], "cmd": []}

        def fake_synth(text, voice, path):
            calls["synth"].append((text, voice, path))
            with open(path, "wb") as handle:
                handle.write(b"fake-mp3")

        def fake_measure(path):
            return 1.5 if path.endswith("01.mp3") else 2.0

        def fake_runner(cmd, timeout, label):
            calls["cmd"].append((cmd, timeout, label))
            return SimpleNamespace(returncode=0, stderr="", stdout="")

        with tempfile.TemporaryDirectory() as tmp:
            timeline = build_audio_and_timeline(
                script,
                tmp,
                synthesize_scene=fake_synth,
                measure_duration=fake_measure,
                run_command=fake_runner,
                timeout=123,
            )
            self.assertEqual(len(calls["synth"]), 2)
            self.assertEqual(calls["synth"][0][1], "vi-VN-HoaiMyNeural")
            self.assertEqual(calls["synth"][0][0], "Xin chào")
            self.assertEqual(len(calls["cmd"]), 1)
            cmd, timeout, label = calls["cmd"][0]
            self.assertEqual(timeout, 123)
            self.assertEqual(label, "ghép lời đọc")
            self.assertIn("-filter_complex", cmd)
            self.assertIn("concat=n=2:v=0:a=1[voice]", " ".join(cmd))
            self.assertEqual(timeline["audio_path"], os.path.join(tmp, "voice.wav"))
            self.assertFalse(timeline["has_music"])
            self.assertEqual(timeline["scenes"][0]["duration"], 1.85)
            self.assertEqual(timeline["scenes"][1]["duration"], 2.6)
            self.assertEqual(timeline["total_duration"], 4.45)
            self.assertTrue(os.path.isfile(os.path.join(tmp, "timeline.json")))
            with open(os.path.join(tmp, "timeline.json"), encoding="utf-8") as handle:
                saved = json.load(handle)
            self.assertEqual(saved["total_duration"], 4.45)
            self.assertEqual(saved["audio_path"], timeline["audio_path"])

    def test_build_audio_with_music_mixes_twice(self):
        commands = []

        def fake_synth(text, voice, path):
            with open(path, "wb") as handle:
                handle.write(b"x")

        def fake_runner(cmd, **kwargs):
            commands.append(cmd)
            return SimpleNamespace(returncode=0, stderr="")

        with tempfile.TemporaryDirectory() as tmp:
            music_path = os.path.join(tmp, "nhac.wav")
            write_wav(music_path, 1.0)
            script = VideoScript.from_dict(
                {
                    "music": music_path,
                    "scenes": [{"text": "Một cảnh"}],
                }
            )
            timeline = build_audio_and_timeline(
                script,
                tmp,
                synthesize_scene=fake_synth,
                measure_duration=lambda path: 2.0,
                run_command=fake_runner,
            )
            self.assertEqual(len(commands), 2)
            mix_cmd = commands[1]
            self.assertIn("-stream_loop", mix_cmd)
            self.assertIn("volume=-22.00dB", " ".join(mix_cmd))
            self.assertIn("amix=inputs=2:duration=first,volume=2[aout]", " ".join(mix_cmd))
            self.assertEqual(timeline["audio_path"], os.path.join(tmp, "final_audio.wav"))
            self.assertTrue(timeline["has_music"])
            self.assertEqual(timeline["total_duration"], 2.6)
            self.assertEqual(timeline["music_below_voice_db"], MUSIC_BELOW_VOICE_DB)

    def test_default_edge_tts_synth_uses_configured_voice_without_network(self):
        recorded = {}

        class FakeCommunicate:
            def __init__(self, text, voice, rate, pitch):
                recorded.update(text=text, voice=voice, rate=rate, pitch=pitch)

            async def save(self, path):
                with open(path, "wb") as handle:
                    handle.write(b"audio")

        fake_module = types.ModuleType("edge_tts")
        fake_module.Communicate = FakeCommunicate
        with tempfile.TemporaryDirectory() as tmp:
            target = os.path.join(tmp, "scene.mp3")
            with mock.patch.dict(sys.modules, {"edge_tts": fake_module}):
                synthesize_scene("Xin chào Việt Nam", "vi-VN-HoaiMyNeural", target)
            self.assertEqual(recorded["voice"], "vi-VN-HoaiMyNeural")
            self.assertEqual(recorded["text"], "Xin chào Việt Nam")
            self.assertEqual(recorded["rate"], "+0%")
            self.assertEqual(recorded["pitch"], "-2Hz")
            self.assertTrue(os.path.isfile(target))

    def test_measure_mean_volume_parses_ffmpeg_output(self):
        fake = SimpleNamespace(
            returncode=0,
            stderr="[Parsed_volumedetect_0 @ 0x1] mean_volume: -23.4 dB\nmax_volume: -3.0 dB",
            stdout="",
        )
        with mock.patch.object(runtime, "find_ffmpeg", return_value="/bin/ffmpeg"), \
             mock.patch.object(runtime, "run_media_command", return_value=fake) as runner:
            self.assertEqual(measure_mean_volume("/tmp/a.wav", max_duration=2.0), -23.4)
            cmd = runner.call_args[0][0]
            self.assertIn("volumedetect", " ".join(cmd))
            self.assertIn("-t", cmd)
        with mock.patch.object(runtime, "find_ffmpeg", return_value=None):
            self.assertIsNone(measure_mean_volume("/tmp/a.wav"))
        with mock.patch.object(runtime, "find_ffmpeg", return_value="/bin/ffmpeg"), \
             mock.patch.object(runtime, "run_media_command", return_value=SimpleNamespace(returncode=0, stderr="", stdout="")):
            self.assertIsNone(measure_mean_volume("/tmp/a.wav"))

    @skipUnless(runtime.find_ffmpeg(), "máy không có ffmpeg — bỏ qua ghép âm thanh thật")
    def test_real_ffmpeg_music_mixed_at_least_20db_below_voice(self):
        with tempfile.TemporaryDirectory() as tmp:
            music_path = os.path.join(tmp, "music.wav")
            write_tone(music_path, 0.8, freq=880.0, amplitude=0.9)  # nhạc nền rất to
            script = VideoScript.from_dict(
                {"music": music_path, "scenes": [{"text": "Cảnh một"}]}
            )

            def fake_synth(text, voice, path):
                write_tone(path, 1.0, freq=220.0, amplitude=0.2)

            timeline = build_audio_and_timeline(
                script,
                tmp,
                synthesize_scene=fake_synth,
                measure_duration=lambda path: 1.0,
            )
            self.assertTrue(timeline["has_music"])
            self.assertTrue(os.path.isfile(timeline["audio_path"]))
            self.assertEqual(timeline["total_duration"], 1.6)
            self.assertGreater(os.path.getsize(timeline["audio_path"]), 1000)
            # Gain nhạc tính từ chênh mức thật: mức nhạc sau hạ = mức lời - 22 dB (≥ 20 dB).
            voice_level = measure_mean_volume(os.path.join(tmp, "voice.wav"), max_duration=1.6)
            music_level = measure_mean_volume(music_path, max_duration=1.6)
            mixed_level = measure_mean_volume(timeline["audio_path"], max_duration=1.6)
            self.assertIsNotNone(voice_level)
            self.assertIsNotNone(music_level)
            self.assertIsNotNone(mixed_level)
            expected_gain = (voice_level - MUSIC_BELOW_VOICE_DB) - music_level
            self.assertAlmostEqual(timeline["music_gain_db"], expected_gain, delta=0.05)
            self.assertGreaterEqual(expected_gain * -1.0, MUSIC_BELOW_VOICE_DB)
            # Nhạc bị hạ đủ sâu nên bản trộn không to hơn lời đọc (ffmpeg mono->stereo hạ thêm ~3 dB).
            self.assertLessEqual(mixed_level, voice_level + 0.5)
            self.assertGreaterEqual(mixed_level, voice_level - 4.0)
            with wave.open(timeline["audio_path"], "rb") as handle:
                duration = handle.getnframes() / float(handle.getframerate())
            self.assertAlmostEqual(duration, 1.6, delta=0.08)

    @skipUnless(runtime.find_ffmpeg(), "máy không có ffmpeg — bỏ qua ghép âm thanh thật")
    def test_real_ffmpeg_voice_concat(self):
        script = VideoScript.from_dict(
            {"scenes": [{"text": "Cảnh một"}, {"text": "Cảnh hai", "duration": 3.0}]}
        )
        texts = []

        def fake_synth(text, voice, path):
            texts.append(text)
            write_wav(path, 0.5)

        with tempfile.TemporaryDirectory() as tmp:
            timeline = build_audio_and_timeline(
                script,
                tmp,
                synthesize_scene=fake_synth,
                measure_duration=lambda path: 0.5,
            )
            self.assertEqual(texts, ["Cảnh một", "Cảnh hai"])
            voice_path = timeline["audio_path"]
            self.assertTrue(os.path.isfile(voice_path))
            with wave.open(voice_path, "rb") as handle:
                duration = handle.getnframes() / float(handle.getframerate())
                self.assertEqual(handle.getnchannels(), 1)
            # Cảnh 1: 0.5 + 0.35 = 0.85; cảnh 2: max(3.0, 0.5+0.6)=3.0 => 3.85s.
            self.assertAlmostEqual(timeline["total_duration"], 3.85, places=3)
            self.assertAlmostEqual(duration, 3.85, delta=0.08)


class RendererTests(SimpleTestCase):
    def _script(self, **extra):
        data = {
            "title": "Tiếng Việt",
            "scenes": [
                {
                    "text": "Chữ lớn <b>tiếng Việt</b>: Đặng, ẩm ướt, ỹ",
                    "subtitle": "Phụ đề: Ứng dụng đủ dấu",
                },
                {"text": "Cảnh hai", "subtitle": "Hai"},
            ],
        }
        data.update(extra)
        return VideoScript.from_dict(data)

    def test_safe_zone_and_large_text_for_vertical(self):
        script = self._script()
        zone = safe_zone(script)
        self.assertEqual(zone, {"top": 160, "bottom": 380, "left": 72, "right": 72, "logo_height": 64})
        horizontal = VideoScript.from_dict(
            {"aspect_ratio": "16:9", "scenes": [{"text": "A"}]}
        )
        self.assertEqual(safe_zone(horizontal)["top"], 72)
        self.assertEqual(safe_zone(horizontal)["left"], 96)

    def test_scene_html_has_vietnamese_font_logo_safe_zone_and_escaped_text(self):
        script = self._script()
        timeline_scene = {
            "index": 1,
            "text": script.scenes[0].text,
            "subtitle": script.scenes[0].subtitle,
            "image": None,
        }
        html = build_scene_html(script, timeline_scene)
        self.assertIn('lang="vi"', html)
        self.assertIn('charset="utf-8"', html)
        self.assertIn("DejaVuSansEmbedded", html)
        self.assertIn("data:font/ttf;base64,", html)
        self.assertIn("data:image/png;base64,", html)  # logo Fermat nhúng
        self.assertIn("alt=\"Fermat\"", html)
        self.assertIn("Chữ lớn &lt;b&gt;tiếng Việt&lt;/b&gt;: Đặng, ẩm ướt, ỹ", html)
        self.assertIn("Phụ đề: Ứng dụng đủ dấu", html)
        # Safe zone 9:16: top 160 / bottom 380 / trái-phải 72.
        self.assertIn("top: 160px", html)
        self.assertIn("bottom: 380px", html)
        self.assertIn("left: 72px", html)
        self.assertIn("1080px", html)
        self.assertIn("1920px", html)
        self.assertIn("font-size: 104px", html)  # chữ lớn cho điện thoại

    def test_scene_html_embeds_optional_image(self):
        with tempfile.TemporaryDirectory() as tmp:
            image = os.path.join(tmp, "anh.png")
            write_png(image)
            script = VideoScript.from_dict(
                {"scenes": [{"text": "Có ảnh", "image": image}]},
                base_dir=tmp,
            )
            html = build_scene_html(
                script,
                {"index": 1, "text": "Có ảnh", "subtitle": "", "image": image},
            )
            self.assertIn("background-image:url('data:image/png;base64,", html)

    def test_render_scenes_walks_one_page_and_closes(self):
        script = self._script()
        timeline = {
            "scenes": [
                {"index": 1, "text": "Cảnh một", "subtitle": "P1", "image": None, "duration": 1.0},
                {"index": 2, "text": "Cảnh hai", "subtitle": "P2", "image": None, "duration": 1.0},
            ]
        }
        state = {"contents": [], "evaluated": [], "shots": [], "closed": 0, "launches": 0}

        class FakePage:
            def set_content(self, html, wait_until="load"):
                state["contents"].append(html)

            def evaluate(self, script_text):
                state["evaluated"].append(script_text)

            def screenshot(self, path, type="png"):
                state["shots"].append(path)
                with open(path, "wb") as handle:
                    handle.write(b"\x89PNG\r\n\x1a\nfake")

        def fake_launcher(script_arg, timeout_ms):
            state["launches"] += 1
            self.assertIs(script_arg, script)
            self.assertEqual(timeout_ms, 5000)

            def close():
                state["closed"] += 1

            return FakePage(), close

        with tempfile.TemporaryDirectory() as tmp:
            outputs = render_scenes(script, timeline, tmp, launcher=fake_launcher, timeout_ms=5000)
            self.assertEqual(state["launches"], 1)
            self.assertEqual(state["closed"], 1)
            self.assertEqual(len(state["contents"]), 2)
            self.assertEqual(len(state["shots"]), 2)
            self.assertEqual(len(outputs), 2)
            self.assertIn("Cảnh một", state["contents"][0])
            self.assertIn("Cảnh hai", state["contents"][1])
            self.assertIn("document.fonts.ready", state["evaluated"][0])
            for path in outputs:
                self.assertTrue(os.path.isfile(path))

    def test_render_scenes_closes_page_on_error(self):
        script = self._script()
        timeline = {"scenes": [{"index": 1, "text": "A", "subtitle": "", "image": None, "duration": 1}]}
        closed = {"value": False}

        class BadPage:
            def set_content(self, *args, **kwargs):
                pass

            def evaluate(self, *args, **kwargs):
                pass

            def screenshot(self, **kwargs):
                raise RuntimeError("chrome crash")

        def launcher(script_arg, timeout_ms):
            return BadPage(), lambda: closed.__setitem__("value", True)

        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(RendererError) as ctx:
                render_scenes(script, timeline, tmp, launcher=launcher)
            self.assertIn("chụp khung hình lỗi", str(ctx.exception))
            self.assertTrue(closed["value"])

    def test_bundled_font_has_vietnamese_glyphs(self):
        try:
            from PIL import ImageFont
        except ImportError:
            self.skipTest("Pillow chưa cài")
        font_path = os.path.join(BACKEND_DIR, "video_studio", "assets", "fonts", "DejaVuSans-Bold.ttf")
        font = ImageFont.truetype(font_path, 48)
        for char in "ĂÂĐÊÔƠƯăâđêôơưỹỵợẩẫạ":
            mask = font.getmask(char)
            self.assertGreater(mask.size[0], 0, f"thiếu glyph {char}")
            self.assertNotEqual(font.getbbox(char), (0, 0, 0, 0), f"glyph rỗng {char}")

    def test_real_playwright_screenshot_vertical(self):
        try:
            import playwright.sync_api  # noqa: F401
        except ImportError:
            self.skipTest("playwright chưa cài — bỏ qua render thật")
        with tempfile.TemporaryDirectory() as tmp:
            image = os.path.join(tmp, "pellet.png")
            write_png(image, size=(400, 300))
            script = VideoScript.from_dict(
                {
                    "scenes": [
                        {
                            "text": "Ứng dụng tiếng Việt đủ dấu: Đặng, ẩm ướt",
                            "subtitle": "Phụ đề có dấu ỹ, ỵ, ợ",
                            "image": image,
                        }
                    ]
                },
                base_dir=tmp,
            )
            timeline = {
                "scenes": [
                    {
                        "index": 1,
                        "text": script.scenes[0].text,
                        "subtitle": script.scenes[0].subtitle,
                        "image": image,
                        "duration": 2.0,
                    }
                ]
            }
            try:
                outputs = render_scenes(script, timeline, os.path.join(tmp, "out"))
            except RendererError as exc:
                self.skipTest(f"Chrome headless không mở được trên máy này: {exc}")
            self.assertEqual(len(outputs), 1)
            self.assertTrue(os.path.isfile(outputs[0]))
            self.assertGreater(os.path.getsize(outputs[0]), 10_000)
            try:
                from PIL import Image
            except ImportError:
                return
            with Image.open(outputs[0]) as shot:
                self.assertEqual(shot.size, (1080, 1920))
                # Ảnh phải có nội dung (nhiều màu), không phải khung trống.
                colors = shot.convert("RGB").resize((54, 96)).getcolors(maxcolors=54 * 96)
                self.assertGreater(len(colors or []), 10)


class CompositorTests(SimpleTestCase):
    def _timeline(self, tmp, total=2.0):
        audio_path = os.path.join(tmp, "audio.wav")
        write_wav(audio_path, total)
        return {
            "width": 1080,
            "height": 1920,
            "fps": 30,
            "total_duration": total,
            "audio_path": audio_path,
            "scenes": [
                {"index": 1, "duration": 1.0},
                {"index": 2, "duration": 1.0},
            ],
        }

    def _images(self, tmp):
        paths = []
        for position in (1, 2):
            path = os.path.join(tmp, f"scene_{position:02d}.png")
            write_png(path, size=(108, 192))
            paths.append(path)
        return paths

    def test_write_concat_file_durations_and_last_repeat(self):
        with tempfile.TemporaryDirectory() as tmp:
            timeline = self._timeline(tmp)
            images = self._images(tmp)
            concat_path = os.path.join(tmp, "concat.txt")
            write_concat_file(images, timeline, concat_path)
            text = open(concat_path, encoding="utf-8").read()
            lines = text.strip().splitlines()
            self.assertEqual(lines[0], "ffconcat version 1.0")
            self.assertIn(f"file '{images[0]}'", text)
            self.assertIn("duration 1.000", text)
            self.assertEqual(lines[-1], f"file '{images[1]}'")
            self.assertEqual(text.count(f"file '{images[1]}'"), 2)
            # Lệch số ảnh / thiếu ảnh thì báo lỗi.
            with self.assertRaises(CompositorError):
                write_concat_file(images[:1], timeline, concat_path)
            with self.assertRaises(CompositorError):
                write_concat_file(["khong-co.png", images[1]], timeline, concat_path)

    def test_ffmpeg_command_h264_aac_vertical(self):
        with tempfile.TemporaryDirectory() as tmp:
            timeline = self._timeline(tmp, total=3.25)
            cmd = build_ffmpeg_command("c.txt", "a.wav", "out.mp4", timeline, "/usr/bin/ffmpeg")
            joined = " ".join(cmd)
            self.assertIn("libx264", joined)
            self.assertIn("aac", joined)
            self.assertIn("-pix_fmt yuv420p", joined)
            self.assertIn("-movflags +faststart", joined)
            self.assertIn("scale=1080:1920", joined)
            self.assertIn("fps=30", joined)
            self.assertIn("-t 3.250", joined)
            self.assertIn("-threads 2", joined)
            self.assertIn("-filter_threads 1", joined)
            self.assertEqual(cmd[-1], "out.mp4")

    def test_compose_video_with_fake_ffmpeg(self):
        with tempfile.TemporaryDirectory() as tmp:
            timeline = self._timeline(tmp)
            images = self._images(tmp)
            output = os.path.join(tmp, "out.mp4")
            calls = []

            def fake_runner(cmd, timeout, nice_level, mem_limit):
                calls.append({"cmd": cmd, "timeout": timeout, "nice_level": nice_level, "mem_limit": mem_limit})
                return SimpleNamespace(returncode=0, stderr="", stdout="")

            result = compose_video(timeline, images, output, ffmpeg_path="/bin/ffmpeg", run_command=fake_runner, use_lock=False)
            self.assertEqual(result, output)
            self.assertEqual(len(calls), 1)
            self.assertEqual(calls[0]["timeout"], 600)
            self.assertEqual(calls[0]["nice_level"], 10)
            self.assertIsNone(calls[0]["mem_limit"])
            self.assertEqual(calls[0]["cmd"][0], "/bin/ffmpeg")
            self.assertIn("libx264", calls[0]["cmd"])
            self.assertIn("aac", calls[0]["cmd"])
            self.assertEqual(TOTAL_TIMEOUT_SECONDS, 600)

    def test_compose_video_reports_ffmpeg_failure_and_timeout(self):
        with tempfile.TemporaryDirectory() as tmp:
            timeline = self._timeline(tmp)
            images = self._images(tmp)
            output = os.path.join(tmp, "out.mp4")
            with open(output, "wb") as handle:
                handle.write(b"partial")

            def failing(cmd, **kwargs):
                return SimpleNamespace(returncode=1, stderr="lỗi mã hóa")

            with self.assertRaises(CompositorError) as ctx:
                compose_video(timeline, images, output, ffmpeg_path="/bin/ffmpeg", run_command=failing, use_lock=False)
            self.assertIn("mã 1", str(ctx.exception))
            self.assertIn("lỗi mã hóa", str(ctx.exception))
            self.assertFalse(os.path.exists(output))  # không để lại mp4 hỏng

            def timing_out(cmd, **kwargs):
                raise subprocess.TimeoutExpired(cmd, 10)

            with self.assertRaises(CompositorError) as ctx:
                compose_video(timeline, images, output, ffmpeg_path="/bin/ffmpeg", run_command=timing_out, timeout=10, use_lock=False)
            self.assertIn("quá thời gian", str(ctx.exception))

    def test_compose_video_missing_dependencies(self):
        with tempfile.TemporaryDirectory() as tmp:
            timeline = self._timeline(tmp)
            images = self._images(tmp)
            output = os.path.join(tmp, "out.mp4")
            with mock.patch.object(runtime, "find_ffmpeg", return_value=None):
                with self.assertRaises(CompositorError) as ctx:
                    compose_video(timeline, images, output, use_lock=False)
                self.assertIn("ffmpeg", str(ctx.exception))
            timeline["audio_path"] = os.path.join(tmp, "khong-co.wav")
            with self.assertRaises(CompositorError):
                compose_video(timeline, images, output, ffmpeg_path="/bin/ffmpeg", use_lock=False)

    @skipUnless(os.name != "nt", "nice/rlimit chỉ có trên POSIX")
    def test_preexec_nice_and_memory_limit(self):
        before = os.nice(0)
        code = (
            "import os, resource; "
            "print(os.nice(0)); "
            "soft, hard = resource.getrlimit(resource.RLIMIT_AS); print(soft)"
        )
        limit = 256 * 1024 * 1024
        result = subprocess.run(
            [sys.executable, "-c", code],
            capture_output=True,
            text=True,
            timeout=30,
            preexec_fn=runtime.make_preexec(nice_level=5, mem_limit=limit),
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        nice_value, soft_limit = [int(line) for line in result.stdout.strip().splitlines()]
        self.assertEqual(nice_value, min(19, before + 5))
        self.assertEqual(soft_limit, limit)

    def test_memory_limit_default_and_env(self):
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("VIDEO_STUDIO_FFMPEG_MEM_MB", None)
            self.assertEqual(runtime.mem_limit_bytes(), 1024 * 1024 * 1024)
        with mock.patch.dict(os.environ, {"VIDEO_STUDIO_FFMPEG_MEM_MB": "512"}):
            self.assertEqual(runtime.mem_limit_bytes(), 512 * 1024 * 1024)

    @skipUnless(os.name != "nt", "flock chỉ có trên POSIX")
    def test_compose_video_holds_lock_by_default(self):
        with tempfile.TemporaryDirectory() as tmp:
            timeline = self._timeline(tmp)
            images = self._images(tmp)
            output = os.path.join(tmp, "out.mp4")
            lock_path = os.path.join(tmp, "compose.lock")
            with render_lock(lock_path=lock_path, timeout=1):
                with self.assertRaises(LockTimeout):
                    compose_video(
                        timeline, images, output,
                        ffmpeg_path="/bin/ffmpeg",
                        run_command=lambda cmd, **kwargs: SimpleNamespace(returncode=0, stderr=""),
                        lock_path=lock_path,
                        lock_timeout=0.1,
                    )

    @skipUnless(os.name != "nt", "flock chỉ có trên POSIX")
    def test_render_lock_excludes_other_process(self):
        with tempfile.TemporaryDirectory() as tmp:
            lock_path = os.path.join(tmp, "video.lock")
            holder_code = (
                "import sys, time\n"
                f"sys.path.insert(0, {BACKEND_DIR!r})\n"
                "from video_studio.compositor import render_lock\n"
                f"with render_lock(lock_path={lock_path!r}, timeout=5):\n"
                "    print('LOCKED', flush=True)\n"
                "    time.sleep(1.2)\n"
            )
            process = subprocess.Popen(
                [sys.executable, "-c", holder_code],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
            )
            try:
                line = process.stdout.readline().strip()
                self.assertEqual(line, "LOCKED", process.stderr.read() if line != "LOCKED" else "")
                with self.assertRaises(LockTimeout):
                    with render_lock(lock_path=lock_path, timeout=0.2, poll=0.05):
                        pass
            finally:
                process.wait(timeout=10)
            # Sau khi tiến trình kia nhả khóa, lấy được ngay.
            with render_lock(lock_path=lock_path, timeout=1.0):
                pass

    @skipUnless(
        runtime.find_ffmpeg() and runtime.find_ffprobe(),
        "máy không có ffmpeg/ffprobe — bỏ qua render thật",
    )
    def test_real_ffmpeg_produces_h264_aac_vertical_mp4(self):
        with tempfile.TemporaryDirectory() as tmp:
            timeline = self._timeline(tmp, total=1.5)
            timeline["scenes"] = [
                {"index": 1, "duration": 0.75},
                {"index": 2, "duration": 0.75},
            ]
            images = self._images(tmp)
            output = os.path.join(tmp, "real.mp4")
            compose_video(timeline, images, output, use_lock=False)
            self.assertTrue(os.path.isfile(output))
            self.assertGreater(os.path.getsize(output), 1000)
            info = probe_video_info(output)
            self.assertEqual(info["video_codec"], "h264")
            self.assertEqual(info["audio_codec"], "aac")
            self.assertEqual((info["width"], info["height"]), (1080, 1920))
            self.assertAlmostEqual(info["duration"], 1.5, delta=0.35)


class PipelineTests(SimpleTestCase):
    def _write_script(self, tmp, duration=25.0, music=None):
        data = {
            "title": "Reel thử",
            "scenes": [
                {"text": "Cảnh một tiếng Việt", "subtitle": "Phụ", "duration": duration},
            ],
        }
        if music:
            data["music"] = music
        path = os.path.join(tmp, "script.json")
        with open(path, "w", encoding="utf-8") as handle:
            json.dump(data, handle, ensure_ascii=False)
        return path

    def test_pipeline_with_fakes_and_auto_cleanup(self):
        with tempfile.TemporaryDirectory() as tmp:
            script_path = self._write_script(tmp, duration=25.0)
            output = os.path.join(tmp, "out.mp4")
            lock_path = os.path.join(tmp, "lock")
            calls = {"compose": 0, "synth": 0}

            def fake_synth(text, voice, path):
                calls["synth"] += 1
                write_wav(path, 1.0)

            def fake_audio_runner(cmd, timeout, label):
                # Tạo tệp đầu ra cuối của lệnh ffmpeg giả.
                with open(cmd[-1], "wb") as handle:
                    handle.write(b"wav")
                return SimpleNamespace(returncode=0, stderr="")

            class FakePage:
                def set_content(self, html, wait_until="load"):
                    pass

                def evaluate(self, text):
                    pass

                def screenshot(self, path, type="png"):
                    write_png(path, size=(54, 96))

            def fake_launcher(script, timeout_ms):
                return FakePage(), lambda: None

            def fake_compose(cmd, timeout, nice_level, mem_limit):
                calls["compose"] += 1
                with open(cmd[-1], "wb") as handle:
                    handle.write(b"mp4")
                return SimpleNamespace(returncode=0, stderr="")

            result = pipeline.render_video(
                script_path,
                output,
                synth=fake_synth,
                measure=lambda path: 1.0,
                audio_run_command=fake_audio_runner,
                launcher=fake_launcher,
                compose_run_command=fake_compose,
                ffmpeg_path="/bin/ffmpeg",
                lock_path=lock_path,
                timeout=30,
            )
            self.assertEqual(result["output_path"], os.path.abspath(output))
            self.assertTrue(os.path.isfile(output))
            self.assertEqual(result["duration"], 25.0)
            self.assertEqual(result["scenes"], 1)
            self.assertEqual(result["warnings"], [])
            self.assertEqual(result["aspect_ratio"], "9:16")
            self.assertEqual(calls["synth"], 1)
            self.assertEqual(calls["compose"], 1)
            # Thư mục tạm tự sinh được dọn sau khi xong.
            self.assertFalse(os.path.isdir(result["work_dir"]))
            # Khóa đã nhả.
            with render_lock(lock_path=lock_path, timeout=0.5):
                pass

    def test_pipeline_keeps_explicit_workdir(self):
        with tempfile.TemporaryDirectory() as tmp:
            script_path = self._write_script(tmp, duration=25.0)
            work = os.path.join(tmp, "work")
            output = os.path.join(tmp, "out.mp4")

            def fake_audio_runner(cmd, timeout, label):
                with open(cmd[-1], "wb") as handle:
                    handle.write(b"wav")
                return SimpleNamespace(returncode=0, stderr="")

            class FakePage:
                def set_content(self, *a, **k):
                    pass

                def evaluate(self, *a, **k):
                    pass

                def screenshot(self, path, **k):
                    write_png(path, size=(54, 96))

            def fake_compose(cmd, timeout, nice_level, mem_limit):
                with open(cmd[-1], "wb") as handle:
                    handle.write(b"mp4")
                return SimpleNamespace(returncode=0, stderr="")

            result = pipeline.render_video(
                script_path,
                output,
                work_dir=work,
                synth=lambda text, voice, path: write_wav(path, 0.5),
                measure=lambda path: 0.5,
                audio_run_command=fake_audio_runner,
                launcher=lambda script, timeout_ms: (FakePage(), lambda: None),
                compose_run_command=fake_compose,
                ffmpeg_path="/bin/ffmpeg",
                lock_path=os.path.join(tmp, "lock"),
                timeout=30,
            )
            self.assertEqual(result["work_dir"], work)
            self.assertTrue(os.path.isdir(work))
            self.assertTrue(os.path.isfile(os.path.join(work, "timeline.json")))

    def test_pipeline_does_not_call_edge_tts_when_mocked(self):
        with tempfile.TemporaryDirectory() as tmp:
            script_path = self._write_script(tmp, duration=25.0)
            output = os.path.join(tmp, "out.mp4")

            def fake_audio_runner(cmd, timeout, label):
                with open(cmd[-1], "wb") as handle:
                    handle.write(b"wav")
                return SimpleNamespace(returncode=0, stderr="")

            class FakePage:
                def set_content(self, *a, **k):
                    pass

                def evaluate(self, *a, **k):
                    pass

                def screenshot(self, path, **k):
                    write_png(path, size=(54, 96))

            def fake_compose(cmd, **kwargs):
                with open(cmd[-1], "wb") as handle:
                    handle.write(b"mp4")
                return SimpleNamespace(returncode=0, stderr="")

            with mock.patch.dict(sys.modules, {"edge_tts": None}):
                result = pipeline.render_video(
                    script_path,
                    output,
                    synth=lambda text, voice, path: write_wav(path, 0.5),
                    measure=lambda path: 0.5,
                    audio_run_command=fake_audio_runner,
                    launcher=lambda script, timeout_ms: (FakePage(), lambda: None),
                    compose_run_command=fake_compose,
                    ffmpeg_path="/bin/ffmpeg",
                    lock_path=os.path.join(tmp, "lock"),
                    timeout=30,
                )
            self.assertEqual(result["scenes"], 1)

    def test_command_rejects_missing_or_invalid_script(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = os.path.join(tmp, "out.mp4")
            with self.assertRaises(CommandError):
                call_command("render_video", os.path.join(tmp, "missing.json"), out)
            bad = os.path.join(tmp, "bad.json")
            with open(bad, "w", encoding="utf-8") as handle:
                handle.write('{"scenes": []}')
            with self.assertRaises(CommandError) as ctx:
                call_command("render_video", bad, out)
            self.assertIn("scenes", str(ctx.exception))

    def test_command_prints_warnings_and_output(self):
        result = {
            "output_path": "/tmp/out.mp4",
            "duration": 18.0,
            "width": 1080,
            "height": 1920,
            "scenes": 3,
            "warnings": ["Video dọc dài 18.0s, ngắn hơn khuyến nghị 20–30s."],
        }
        with tempfile.TemporaryDirectory() as tmp:
            script = os.path.join(tmp, "s.json")
            with open(script, "w", encoding="utf-8") as handle:
                handle.write("{}")
            out = os.path.join(tmp, "o.mp4")
            with mock.patch(
                "video_studio.management.commands.render_video.render_video",
                return_value=result,
            ) as patched:
                stdout, stderr = StringIO(), StringIO()
                call_command("render_video", script, out, stdout=stdout, stderr=stderr)
            patched.assert_called_once()
            self.assertIn("CẢNH BÁO", stderr.getvalue())
            self.assertIn("Đã dựng /tmp/out.mp4", stdout.getvalue())
            self.assertIn("1080x1920", stdout.getvalue())
