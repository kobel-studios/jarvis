import asyncio
import collections
import ctypes
import io
import os
import queue
import re
import tempfile
import threading
import time
import wave
import winsound
from typing import Callable, Optional

import numpy as np
import sounddevice as sd


SAMPLE_RATE = 16000
BLOCK_MS = 100
BLOCK_SIZE = int(SAMPLE_RATE * BLOCK_MS / 1000)


def list_input_devices() -> list:
    devices = []
    try:
        for i, d in enumerate(sd.query_devices()):
            if d.get("max_input_channels", 0) > 0:
                hostapi = sd.query_hostapis(d["hostapi"])["name"]
                if "MME" in hostapi or "WASAPI" in hostapi:
                    devices.append((i, f"[{i}] {d['name']} ({hostapi})"))
    except Exception:
        pass
    return devices


def extract_wake_command(text: str, wake_words: list) -> tuple:
    """
    Returns (triggered: bool, command: str).
    Triggers if any wake word (e.g. 'jarvis') appears ANYWHERE in the sentence
    (start, middle, or end), strips the wake word (and optional 'hey/ok/yo' before it),
    and keeps the entire remaining command.
    """
    cleaned = text.strip()
    if not cleaned:
        return False, ""

    # Build pattern matching optional greeting + any wake word anywhere in sentence
    escaped = "|".join(re.escape(w.lower()) for w in sorted(wake_words, key=len, reverse=True))
    pattern = re.compile(rf"(?:\b(?:hey|ok|okay|yo)\s+)?\b(?:{escaped})\b", re.IGNORECASE)
    if not pattern.search(cleaned):
        return False, ""

    # Remove wake word occurrence(s) and tidy surrounding punctuation/spaces
    remainder = pattern.sub(" ", cleaned, count=1)
    remainder = re.sub(r"^[\s,.:;!?-]+", "", remainder)
    remainder = re.sub(r"[\s,]+([.!?])$", r"\1", remainder)
    remainder = re.sub(r"[\s,]+$", "", remainder)
    remainder = re.sub(r"\s{2,}", " ", remainder).strip()
    return True, remainder


def _mci_send(cmd: str) -> str:
    buf = ctypes.create_unicode_buffer(255)
    ctypes.windll.winmm.mciSendStringW(cmd, buf, 254, 0)
    return buf.value


class TTSEngine:
    """
    Iron Man J.A.R.V.I.S. neural voice via Piper (en_GB-jarvis-high.onnx),
    with edge-tts (en-GB-RyanNeural) and offline pyttsx3 fallbacks.
    """

    def __init__(
        self,
        voice_name: str = "en-GB-RyanNeural",
        piper_model_path: Optional[str] = None,
        output_device_match: Optional[str] = None,
    ):
        self.voice_name = voice_name
        self.piper_model_path = piper_model_path
        self.output_device_match = output_device_match
        self._queue = queue.Queue()
        self._speaking = threading.Event()
        self._stop_flag = threading.Event()
        self.last_spoke_time = 0.0
        self._piper = None
        self._pyttsx3 = None
        self._alias = "jarvis_tts_audio"
        self._thread = threading.Thread(target=self._worker, daemon=True)
        self._thread.start()

    @property
    def is_speaking(self) -> bool:
        return self._speaking.is_set()

    def wait_until_done(self, timeout: float = 30.0) -> None:
        t0 = time.time()
        # Give worker a moment to pick up newly queued item
        while not self._speaking.is_set() and not self._queue.empty() and time.time() - t0 < 2.0:
            time.sleep(0.05)
        while (self._speaking.is_set() or not self._queue.empty()) and time.time() - t0 < timeout:
            time.sleep(0.05)

    def speak(self, text: str) -> None:
        if not text or not text.strip():
            return
        from security import redact_sensitive
        clean = redact_sensitive(text)
        clean = re.sub(r"[`*#_~]+", "", clean)
        clean = re.sub(r"\bJ\s*\.\s*A\s*\.\s*R\s*\.\s*V\s*\.\s*I\s*\.\s*S\.?\b", "Jarvis", clean, flags=re.IGNORECASE)
        clean = re.sub(r"\bJARVIS\b", "Jarvis", clean)
        clean = re.sub(r"\s+", " ", clean).strip()
        # Split long replies (e.g. Sleep Mode morning briefings) into ~420-char chunks
        # instead of truncating at 480 chars, so Jarvis finishes the entire list cleanly
        # while still letting "stop talking" interrupt between or during chunks.
        if len(clean) <= 450:
            self._queue.put(clean)
        else:
            sentences = re.split(r"(?<=[.!?])\s+", clean)
            buf = ""
            for s in sentences:
                if not s:
                    continue
                if len(buf) + len(s) + 1 <= 420:
                    buf = f"{buf} {s}".strip()
                else:
                    if buf:
                        self._queue.put(buf)
                    while len(s) > 420:
                        cut = s[:420].rsplit(" ", 1)[0]
                        self._queue.put(cut)
                        s = s[len(cut):].strip()
                    buf = s
            if buf:
                self._queue.put(buf)

    def stop(self) -> None:
        self._stop_flag.set()
        while not self._queue.empty():
            try:
                self._queue.get_nowait()
            except queue.Empty:
                break
        try:
            winsound.PlaySound(None, 0)
        except Exception:
            pass
        try:
            sd.stop()
        except Exception:
            pass
        try:
            _mci_send(f"stop {self._alias}")
            _mci_send(f"close {self._alias}")
        except Exception:
            pass
        if self._pyttsx3 is not None:
            try:
                self._pyttsx3.stop()
            except Exception:
                pass

    def _init_piper(self) -> None:
        if not self.piper_model_path or not os.path.exists(self.piper_model_path):
            return
        try:
            try:
                from piper_tts import PiperVoice
            except ImportError:
                from piper import PiperVoice
            self._piper = PiperVoice.load(self.piper_model_path)
        except Exception:
            self._piper = None

    def _find_output_device(self) -> tuple:
        """Returns (device_index_or_None, sample_rate, channels)."""
        target = (self.output_device_match or "").strip().lower()
        if target:
            candidates = []
            try:
                for i, d in enumerate(sd.query_devices()):
                    if d.get("max_output_channels", 0) >= 2 and target in d["name"].lower():
                        ha = sd.query_hostapis(d["hostapi"])["name"]
                        # Prefer WASAPI (exact 2ch 48kHz), then MME
                        prio = 0 if "WASAPI" in ha else (1 if "MME" in ha else 2)
                        candidates.append((prio, i, int(d["default_samplerate"]), min(2, d["max_output_channels"])))
            except Exception:
                pass
            if candidates:
                candidates.sort()
                _, idx, sr, ch = candidates[0]
                return idx, sr, ch
        return None, 44100, 2

    def _speak_piper(self, text: str) -> bool:
        if self._piper is None:
            return False
        src_sr = self._piper.config.sample_rate
        dev_idx, dst_sr, dst_ch = self._find_output_device()

        with sd.OutputStream(device=dev_idx, samplerate=dst_sr, channels=dst_ch, dtype="float32") as stream:
            for chunk in self._piper.synthesize(text):
                if self._stop_flag.is_set():
                    break
                mono = np.frombuffer(chunk.audio_int16_bytes, dtype=np.int16).astype(np.float32) / 32768.0
                if src_sr != dst_sr and len(mono) > 1:
                    new_len = int(round(len(mono) * dst_sr / float(src_sr)))
                    x_old = np.linspace(0.0, 1.0, len(mono), endpoint=False)
                    x_new = np.linspace(0.0, 1.0, new_len, endpoint=False)
                    mono = np.interp(x_new, x_old, mono).astype(np.float32)
                if dst_ch == 2:
                    audio = np.column_stack((mono, mono))
                else:
                    audio = mono.reshape(-1, 1)
                step = int(dst_sr * 0.15)
                for i in range(0, len(audio), step):
                    if self._stop_flag.is_set():
                        return True
                    stream.write(audio[i:i + step])
        return True

    def _speak_edge(self, text: str) -> bool:
        import edge_tts

        tmp_path = os.path.join(tempfile.gettempdir(), f"jarvis_tts_{os.getpid()}.mp3")
        async def _synth():
            comm = edge_tts.Communicate(text, voice=self.voice_name, rate="+6%")
            await comm.save(tmp_path)

        asyncio.run(_synth())
        if self._stop_flag.is_set():
            return True

        _mci_send(f"close {self._alias}")
        _mci_send(f'open "{tmp_path}" type mpegvideo alias {self._alias}')
        _mci_send(f"play {self._alias}")
        while not self._stop_flag.is_set():
            mode = _mci_send(f"status {self._alias} mode")
            if mode.lower() != "playing":
                break
            time.sleep(0.05)
        _mci_send(f"close {self._alias}")
        try:
            os.remove(tmp_path)
        except Exception:
            pass
        return True

    def _speak_offline(self, text: str) -> None:
        if self._pyttsx3 is None:
            import pyttsx3
            self._pyttsx3 = pyttsx3.init()
            self._pyttsx3.setProperty("rate", 185)
        self._pyttsx3.say(text)
        self._pyttsx3.runAndWait()

    def _worker(self) -> None:
        self._init_piper()
        while True:
            text = self._queue.get()
            self._stop_flag.clear()
            self._speaking.set()
            try:
                spoke = False
                if self._piper is not None:
                    try:
                        spoke = self._speak_piper(text)
                    except Exception:
                        spoke = False
                if not spoke and not self._stop_flag.is_set():
                    try:
                        spoke = self._speak_edge(text)
                    except Exception:
                        spoke = False
                if not spoke and not self._stop_flag.is_set():
                    self._speak_offline(text)
            except Exception as e:
                import logging
                logging.getLogger("jarvis").warning("TTS playback error: %s", e)
            finally:
                self.last_spoke_time = time.time()
                self._speaking.clear()


class VoiceListener:
    def __init__(
        self,
        config: dict,
        on_command: Callable[[str], None],
        on_status: Callable[[str], None],
        on_level: Callable[[float], None],
        on_heard: Optional[Callable[[str], None]] = None,
        tts: Optional[TTSEngine] = None,
        should_respond: Optional[Callable[[str], bool]] = None,
    ):
        self.config = config
        self.on_command = on_command
        self.on_status = on_status
        self.on_level = on_level
        self.on_heard = on_heard
        self.tts = tts
        self.should_respond = should_respond

        self._running = threading.Event()
        self._paused = threading.Event()
        self._busy = threading.Event()
        self._active_until = 0.0
        self._pending_unsure_cmd = None
        self._recent_context = collections.deque(maxlen=8)
        self._last_cmd_norm = ""
        self._last_cmd_time = 0.0
        self._audio_queue = queue.Queue(maxsize=200)
        self._desktop_queue = queue.Queue(maxsize=200)
        self._whisper = None
        self._whisper_lock = threading.Lock()
        self._stream = None
        self._worker_thread = None
        self._desktop_thread = None
        self._desktop_enabled = bool(config.get("listen_desktop_audio", True))

    def set_desktop_enabled(self, enabled: bool) -> None:
        self._desktop_enabled = bool(enabled)

    def get_recent_context(self, max_age: float = 60.0) -> str:
        now = time.time()
        lines = [f"[{src}] {txt}" for ts, src, txt in self._recent_context if now - ts <= max_age]
        return "\n".join(lines)

    def _speak_and_open_window(self, line: str, seconds: float = 12.0) -> None:
        if self.tts is not None and self.config.get("tts_enabled", True):
            self.tts.speak(line)
            t0 = time.time()
            while not self.tts.is_speaking and time.time() - t0 < 1.5:
                time.sleep(0.05)
            while self.tts.is_speaking and time.time() - t0 < 10.0:
                time.sleep(0.05)
        self._active_until = time.time() + seconds

    def _is_tts_active(self) -> bool:
        if self.tts is None:
            return False
        if self.tts.is_speaking:
            return True
        # Brief tail guard so loopback doesn't catch the end of Jarvis's own voice
        return (time.time() - getattr(self.tts, "last_spoke_time", 0.0)) < 0.55

    def start(self) -> None:
        if self._running.is_set():
            return
        self._running.set()
        self._worker_thread = threading.Thread(target=self._run_loop, daemon=True)
        self._worker_thread.start()
        self._desktop_thread = threading.Thread(target=self._run_desktop_loop, daemon=True)
        self._desktop_thread.start()

    def stop(self) -> None:
        self._running.clear()
        self._close_stream()

    def set_paused(self, paused: bool) -> None:
        if paused:
            self._paused.set()
            self.on_status("Mic muted")
        else:
            self._paused.clear()
            self.on_status('Listening for "Jarvis"...')

    def set_busy(self, busy: bool) -> None:
        if busy:
            self._busy.set()
        else:
            self._busy.clear()
            if not self._paused.is_set():
                self.on_status('Listening for "Jarvis"...')

    def trigger_listen_now(self, seconds: float = 10.0) -> None:
        self._paused.clear()
        self._active_until = time.time() + seconds
        self.on_status("Listening for your command, sir...")

    def restart_stream(self) -> None:
        self._close_stream()

    def _close_stream(self) -> None:
        if self._stream is not None:
            try:
                self._stream.stop()
                self._stream.close()
            except Exception:
                pass
            self._stream = None

    def _load_whisper(self) -> bool:
        if self._whisper is not None:
            return True
        model_name = self.config.get("whisper_model", "small.en")
        self.on_status(f"Loading speech model ({model_name})...")
        try:
            from faster_whisper import WhisperModel
            self._whisper = WhisperModel(
                model_name,
                device="cpu",
                compute_type="int8",
                cpu_threads=6,
            )
            return True
        except Exception as e:
            self.on_status(f"Speech model error: {e}")
            return False

    def _audio_callback(self, indata, frames, time_info, status) -> None:
        chunk = indata[:, 0].copy()
        rms = float(np.sqrt(np.mean(chunk * chunk)))
        try:
            self.on_level(rms)
        except Exception:
            pass
        if self._paused.is_set() or self._busy.is_set():
            return
        if self._is_tts_active():
            return
        try:
            self._audio_queue.put_nowait((chunk, rms))
        except queue.Full:
            pass

    def _open_stream(self) -> bool:
        dev = self.config.get("mic_device", None)
        dev_name = "default"
        if dev is None:
            target = (self.config.get("mic_device_match") or "").strip().lower()
            if target:
                candidates = []
                try:
                    for i, d in enumerate(sd.query_devices()):
                        if d.get("max_input_channels", 0) >= 1 and target in d["name"].lower():
                            ha = sd.query_hostapis(d["hostapi"])["name"]
                            prio = 0 if "MME" in ha else (1 if "DirectSound" in ha else 2)
                            candidates.append((prio, i, d["name"]))
                except Exception:
                    pass
                if candidates:
                    candidates.sort()
                    _, dev, dev_name = candidates[0]
        try:
            self._stream = sd.InputStream(
                samplerate=SAMPLE_RATE,
                blocksize=BLOCK_SIZE,
                channels=1,
                dtype="float32",
                device=dev,
                callback=self._audio_callback,
            )
            self._stream.start()
            self.on_status(f"Mic listening: {dev_name}")
            return True
        except Exception as e:
            self.on_status(f"Mic error: {e}")
            return False

    def _run_loop(self) -> None:
        if not self._load_whisper():
            return
        if not self._open_stream():
            return

        self.on_status('Listening for "Jarvis"...')
        pre_buffer = collections.deque(maxlen=10)
        recording = []
        is_recording = False
        last_voice_time = 0.0
        rec_start_time = 0.0

        while self._running.is_set():
            if self._stream is None:
                if not self._open_stream():
                    time.sleep(1.0)
                    continue
                self.on_status('Listening for "Jarvis"...')

            try:
                chunk, rms = self._audio_queue.get(timeout=0.2)
            except queue.Empty:
                if is_recording and (time.time() - last_voice_time) >= float(self.config.get("silence_seconds", 1.2)):
                    self._finish_utterance(recording)
                    recording = []
                    is_recording = False
                continue

            threshold = float(self.config.get("vad_threshold", 0.015))
            now = time.time()

            if not is_recording:
                pre_buffer.append(chunk)
                if rms >= threshold:
                    is_recording = True
                    rec_start_time = now
                    last_voice_time = now
                    recording = list(pre_buffer)
                    if now < self._active_until:
                        self.on_status("Hearing command...")
            else:
                recording.append(chunk)
                if rms >= threshold * 0.7:
                    last_voice_time = now
                silence_len = now - last_voice_time
                total_len = now - rec_start_time
                if silence_len >= float(self.config.get("silence_seconds", 1.2)) or total_len >= 45.0:
                    self._finish_utterance(recording, source="mic")
                    recording = []
                    is_recording = False

        self._close_stream()

    def _finish_utterance(self, chunks: list, source: str = "mic") -> None:
        if not chunks:
            return
        audio = np.concatenate(chunks).astype(np.float32)
        if len(audio) < int(SAMPLE_RATE * 0.45):
            return

        try:
            with self._whisper_lock:
                segments, _ = self._whisper.transcribe(
                    audio,
                    language="en",
                    beam_size=1,
                    vad_filter=True,
                    without_timestamps=True,
                    initial_prompt="Jarvis, Hey Jarvis.",
                )
                text = " ".join(seg.text.strip() for seg in segments).strip()
        except Exception as e:
            self.on_status(f"Transcribe error: {e}")
            return

        if not text:
            return

        hallucinations = {"thank you.", "thanks for watching.", "you", "bye.", "thank you"}
        if text.lower().strip() in hallucinations:
            return

        if self.on_heard:
            self.on_heard(text)

        now = time.time()
        # Only your mic gets automatic follow-up without saying "Jarvis";
        # friends on Discord/desktop audio must say "Jarvis" so background chatter doesn't hijack conversations.
        in_active_window = (source == "mic") and (now < self._active_until)

        # Dismiss / stop-talking phrases -> immediately stop TTS and silently go to standby until "Jarvis" is said again
        dismiss_patterns = [
            r"\bi[' ]?m done\b",
            r"\bdone talking\b",
            r"\bstop talking\b",
            r"\bstop speaking\b",
            r"\bthat[' ]?s all\b",
            r"\bthat[' ]?s enough\b",
            r"\bgo to sleep\b",
            r"\bstop listening\b",
            r"\bnever ?mind\b",
            r"\bdismissed\b",
            r"\bgoodbye\b",
            r"\bbye jarvis\b",
            r"\bshut up\b",
            r"\bbe quiet\b",
            r"\bquiet\b",
            r"\bhush\b",
            r"\bsilence\b",
            r"\bzip it\b",
            r"\bnot talking to you\b",
        ]
        low = text.lower()
        triggered, cmd = extract_wake_command(text, self.config.get("wake_words", ["jarvis"]))
        is_say_request = bool(re.search(r"\b(say|repeat|quote|announce)\b", low))
        if (in_active_window or triggered) and not is_say_request and any(re.search(p, low) for p in dismiss_patterns):
            self._active_until = 0.0
            self._pending_unsure_cmd = None
            if self.tts is not None:
                self.tts.stop()
            self.on_status('Standing by — listening for "Jarvis"...')
            return

        # Handle yes/no reply after Jarvis asked "Were you speaking to me, sir?"
        if in_active_window and self._pending_unsure_cmd is not None:
            pending, pending_src = self._pending_unsure_cmd
            self._pending_unsure_cmd = None
            if re.match(r"^(?:no|nope|nah|not you|no sir)\b", low):
                self._active_until = 0.0
                self.on_status('Standing by — listening for "Jarvis"...')
                return
            if re.match(r"^(?:yes|yeah|yep|yup|sure|uh[- ]?huh|i was|yes sir)\b", low):
                self._active_until = 0.0
                self._emit_command(pending, pending_src)
                return

        if triggered:
            if not in_active_window and self.should_respond is not None:
                verdict = self.should_respond(text)
                if verdict is False or verdict == "ABOUT":
                    self._recent_context.append((now, "Owner (mic)" if source == "mic" else "Friend (Discord/desktop)", text))
                    self.on_status('Ignored (talking about Jarvis)')
                    return
                if verdict == "UNSURE":
                    self._pending_unsure_cmd = (cmd or text, source)
                    self.on_status("Unsure if addressed — asking...")
                    self._speak_and_open_window("Were you speaking to me, sir?", 10.0)
                    return
            if cmd:
                self._active_until = 0.0
                self._emit_command(cmd, source)
            else:
                self.on_status("At your service, sir. Listening...")
                self._speak_and_open_window("Yes, sir?", 12.0)
        elif in_active_window:
            self._active_until = 0.0
            self._emit_command(text, source)
        else:
            self._recent_context.append((now, "Owner (mic)" if source == "mic" else "Friend (Discord/desktop)", text))

    def _emit_command(self, cmd: str, source: str) -> None:
        # Deduplicate speaker bleed when both mic and desktop loopback hear the same line
        norm = re.sub(r"[^a-z0-9]+", " ", cmd.lower()).strip()
        now = time.time()
        if norm and (now - self._last_cmd_time) < 3.0:
            if norm == self._last_cmd_norm or norm in self._last_cmd_norm or self._last_cmd_norm in norm:
                return
        self._last_cmd_norm = norm
        self._last_cmd_time = now
        tag = "Owner (mic)" if source == "mic" else "Friend (Discord/desktop)"
        self.on_command(f"[{tag}]: {cmd}")

    def _run_desktop_loop(self) -> None:
        """Captures WASAPI loopback audio (Discord, games, friends, etc.) alongside the mic."""
        while self._running.is_set() and self._whisper is None:
            time.sleep(0.25)
        if not self._running.is_set():
            return

        try:
            import pyaudiowpatch as pyaudio
        except Exception:
            return

        pa = pyaudio.PyAudio()
        target = (self.config.get("output_device_match") or "").strip().lower()
        dev = None
        try:
            # Prefer loopback matching user's HD Audio speakers
            for i in range(pa.get_device_count()):
                d = pa.get_device_info_by_index(i)
                if d.get("isLoopbackDevice") and target and target in d["name"].lower():
                    dev = d
                    break
            if dev is None:
                dev = pa.get_default_wasapi_loopback()
        except Exception:
            pa.terminate()
            return

        if dev is None:
            pa.terminate()
            return

        sr = int(dev["defaultSampleRate"])
        ch = int(dev["maxInputChannels"])
        frames_per_buf = int(sr * BLOCK_MS / 1000)

        try:
            stream = pa.open(
                format=pyaudio.paFloat32,
                channels=ch,
                rate=sr,
                input=True,
                input_device_index=int(dev["index"]),
                frames_per_buffer=frames_per_buf,
            )
        except Exception as e:
            self.on_status(f"Desktop loopback open error: {e}")
            pa.terminate()
            return

        self.on_status(f"Desktop audio listening: {dev['name']}")
        pre_buffer = collections.deque(maxlen=10)
        recording = []
        is_recording = False
        last_voice_time = 0.0
        rec_start_time = 0.0

        try:
            while self._running.is_set():
                try:
                    raw = stream.read(frames_per_buf, exception_on_overflow=False)
                except Exception:
                    time.sleep(0.1)
                    continue

                if not self._desktop_enabled or self._paused.is_set() or self._busy.is_set() or self._is_tts_active():
                    if is_recording:
                        recording = []
                        is_recording = False
                    pre_buffer.clear()
                    continue

                data = np.frombuffer(raw, dtype=np.float32)
                if ch > 1:
                    data = data.reshape(-1, ch).mean(axis=1)
                # Downsample to 16 kHz cleanly
                if sr == 48000:
                    n = (len(data) // 3) * 3
                    chunk = data[:n].reshape(-1, 3).mean(axis=1).astype(np.float32)
                elif sr != SAMPLE_RATE and len(data) > 1:
                    new_len = int(round(len(data) * SAMPLE_RATE / float(sr)))
                    x_old = np.linspace(0.0, 1.0, len(data), endpoint=False)
                    x_new = np.linspace(0.0, 1.0, new_len, endpoint=False)
                    chunk = np.interp(x_new, x_old, data).astype(np.float32)
                else:
                    chunk = data

                rms = float(np.sqrt(np.mean(chunk * chunk)))
                threshold = float(self.config.get("desktop_vad_threshold", 0.015))
                now = time.time()

                if not is_recording:
                    pre_buffer.append(chunk)
                    if rms >= threshold:
                        is_recording = True
                        rec_start_time = now
                        last_voice_time = now
                        recording = list(pre_buffer)
                else:
                    recording.append(chunk)
                    if rms >= threshold * 0.7:
                        last_voice_time = now
                    silence_len = now - last_voice_time
                    total_len = now - rec_start_time
                    if silence_len >= float(self.config.get("silence_seconds", 1.0)) or total_len >= 45.0:
                        self._finish_utterance(recording, source="desktop")
                        recording = []
                        is_recording = False
        finally:
            try:
                stream.stop_stream()
                stream.close()
            except Exception:
                pass
            pa.terminate()
