import json
import logging
from logging.handlers import RotatingFileHandler
import os
import sys
import threading
import time

from PIL import Image, ImageDraw
import pystray

from config import APP_DIR, load_config
from ollama_agent import OllamaAgent, classify_address_to_jarvis
from sleep_mode import SleepCoder
from voice import TTSEngine, VoiceListener

LOG_PATH = APP_DIR / "jarvis.log"
PID_PATH = APP_DIR / "jarvis.pid"

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[
        RotatingFileHandler(LOG_PATH, maxBytes=2_000_000, backupCount=2, encoding="utf-8"),
        logging.StreamHandler(sys.stdout),
    ],
)
logging.getLogger("faster_whisper").setLevel(logging.WARNING)
logging.getLogger("httpx").setLevel(logging.WARNING)
log = logging.getLogger("jarvis")


def _make_tray_icon(active: bool = True, gaming: bool = False, sleeping: bool = False) -> Image.Image:
    img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    if not active:
        ring_color, core_color = (100, 116, 139, 255), (71, 85, 105, 255)
    elif sleeping:
        ring_color, core_color = (167, 139, 250, 255), (139, 92, 246, 255)
    elif gaming:
        ring_color, core_color = (52, 211, 153, 255), (16, 185, 129, 255)
    else:
        ring_color, core_color = (56, 189, 248, 255), (14, 165, 233, 255)
    draw.ellipse((4, 4, 60, 60), outline=ring_color, width=6, fill=(15, 23, 42, 255))
    draw.ellipse((20, 20, 44, 44), fill=core_color)
    return img


class JarvisDaemon:
    def __init__(self):
        self.config = load_config()
        self.agent = OllamaAgent(self.config)
        self.tts = TTSEngine(
            voice_name=self.config.get("tts_voice", "en-GB-RyanNeural"),
            piper_model_path=self.config.get("piper_model_path"),
            output_device_match=self.config.get("output_device_match"),
        )
        self._busy_lock = threading.Lock()
        self._chat_lock = threading.Lock()
        self._cancel_event = threading.Event()
        self._active_task = ""
        self._muted = False
        self._gaming_applied = False
        self._sleep_applied = False
        self._prev_desktop_audio = bool(self.config.get("listen_desktop_audio", True))
        self.sleep_coder = SleepCoder(self.config)
        self._confirm_event = threading.Event()
        self._confirm_text = ""
        self._awaiting_confirm = False
        self._tray = None

        self.listener = VoiceListener(
            config=self.config,
            on_command=self._on_voice_command,
            on_status=self._on_status,
            on_level=lambda _rms: None,
            on_heard=self._on_heard,
            tts=self.tts,
            should_respond=self._should_respond,
        )

    def _should_respond(self, raw_text: str) -> str:
        verdict = classify_address_to_jarvis(raw_text, self.config)
        if verdict == "ABOUT":
            log.info("[ignored - talking ABOUT Jarvis] %s", raw_text)
        elif verdict == "UNSURE":
            log.info("[unsure - asking user] %s", raw_text)
        return verdict

    def _on_status(self, msg: str) -> None:
        log.info("[status] %s", msg)
        if self._tray is not None:
            try:
                self._tray.title = f"J.A.R.V.I.S. — {msg[:60]}"
            except Exception:
                pass

    def _on_heard(self, text: str) -> None:
        log.info("[heard] %s", text)
        if self._awaiting_confirm:
            self._confirm_text = text
            self._confirm_event.set()

    def _voice_confirm(self, tool_name: str, args: dict) -> bool:
        cmd_preview = str((args or {}).get("command", tool_name))[:80]
        log.warning("Last-resort confirmation requested: %s(%s)", tool_name, cmd_preview)

        self._confirm_event.clear()
        self._confirm_text = ""
        self._awaiting_confirm = True

        if self.config.get("tts_enabled", True):
            self.tts.speak("Sir, that action looks destructive. Say confirm to proceed, or cancel to abort.")
            t0 = time.time()
            while not self.tts.is_speaking and time.time() - t0 < 2.0:
                time.sleep(0.05)
            while self.tts.is_speaking and time.time() - t0 < 12.0:
                time.sleep(0.05)

        self.listener.set_busy(False)
        self.listener.trigger_listen_now(8.0)
        got = self._confirm_event.wait(timeout=8.5)
        self._awaiting_confirm = False
        self.listener.set_busy(True)

        if not got:
            log.info("Confirmation timed out -> denied.")
            return False

        ans = self._confirm_text.lower()
        yes_words = ("confirm", "yes", "approve", "do it", "go ahead", "proceed", "yeah", "yep")
        approved = any(w in ans for w in yes_words)
        log.info("Voice confirmation answer '%s' -> %s", self._confirm_text, approved)
        return approved

    def _on_voice_command(self, text: str) -> None:
        if self._awaiting_confirm:
            self._confirm_text = text
            self._confirm_event.set()
            return

        # While Sleep Mode is active, stay 100% silent unless the owner explicitly wakes Jarvis up
        if self.config.get("sleep_mode", False):
            low = text.lower()
            is_owner = "[Owner (mic)]:" in text
            wake_phrases = ("wake up", "sleep mode off", "turn off sleep", "deactivate sleep", "exit sleep", "stop sleep", "morning")
            if is_owner and any(p in low for p in wake_phrases):
                threading.Thread(target=self._deactivate_sleep_and_brief, daemon=True).start()
            else:
                log.info("[sleep] Ignoring speech while Sleep Mode is ON: %s", text)
            return

        if not self._busy_lock.acquire(blocking=False):
            # Already working on a coding/tool task in the background — talk immediately on a side thread!
            threading.Thread(target=self._reply_while_busy, args=(text,), daemon=True).start()
            return

        def _worker():
            try:
                self._cancel_event.clear()
                self._active_task = text[:160]
                log.info("You: %s", text)

                announced = [False]

                def on_tool_call(name, args):
                    log.info("  -> %s(%s)", name, json.dumps(args, ensure_ascii=False)[:180])
                    self._active_task = f"{text[:80]} (currently running {name})"
                    if (
                        not announced[0]
                        and self.config.get("tts_enabled", True)
                        and not self.config.get("gaming_mode", False)
                        and not self.config.get("sleep_mode", False)
                        and name not in ("set_gaming_mode", "set_sleep_mode")
                    ):
                        announced[0] = True
                        self.tts.speak("On it, sir.")

                def on_tool_result(name, res):
                    first = (res or "").splitlines()[0] if res else ""
                    log.info("     [%s] %s", name, first[:180])

                ctx = self.listener.get_recent_context(max_age=60.0)
                prompt_text = (
                    f"[Recent room/Discord conversation for background context only:\n{ctx}\n]\n\nNow spoken to you:\n{text}"
                    if ctx
                    else text
                )
                was_sleeping = bool(self.config.get("sleep_mode", False))
                reply = self.agent.run_turn(
                    prompt_text,
                    on_status=self._on_status,
                    on_tool_call=on_tool_call,
                    on_tool_result=on_tool_result,
                    confirm_action=self._voice_confirm,
                    cancel_event=self._cancel_event,
                )
                self._sync_gaming_mode()
                sleep_briefing = self._sync_sleep_mode()
                final_reply = sleep_briefing if (was_sleeping and sleep_briefing) else reply
                log.info("J.A.R.V.I.S.: %s", final_reply)
                if self.config.get("tts_enabled", True) and not self._cancel_event.is_set():
                    self.tts.speak(final_reply)
                    # Wait for full TTS queue (e.g. "On it, sir." + multi-chunk briefings) before opening follow-up window
                    self.tts.wait_until_done(timeout=180.0)
                # In Gaming Mode or Sleep Mode, skip auto follow-up window
                if not self.config.get("gaming_mode", False) and not self.config.get("sleep_mode", False):
                    followup = float(self.config.get("followup_seconds", 15.0))
                    self.listener.trigger_listen_now(followup)
            except Exception as e:
                log.exception("Command error: %s", e)
            finally:
                self._active_task = ""
                self._busy_lock.release()

        threading.Thread(target=_worker, daemon=True).start()

    def _reply_while_busy(self, text: str) -> None:
        if not self._chat_lock.acquire(blocking=False):
            return
        try:
            low = text.lower()
            is_owner = "[Owner (mic)]:" in text
            cancel_phrases = ("cancel", "abort", "stop working", "stop coding", "stop that", "never mind", "forget it")
            if is_owner and any(p in low for p in cancel_phrases):
                self._cancel_event.set()
                msg = "Cancelling that background task now, sir."
                log.info("J.A.R.V.I.S. [concurrent cancel]: %s", msg)
                if self.config.get("tts_enabled", True):
                    self.tts.speak(msg)
                return
            log.info("You [while busy]: %s", text)
            reply = self.agent.quick_chat_while_busy(text, self._active_task or "a background task")
            log.info("J.A.R.V.I.S. [while busy]: %s", reply)
            if self.config.get("tts_enabled", True):
                self.tts.speak(reply)
        except Exception as e:
            log.exception("Concurrent reply error: %s", e)
        finally:
            self._chat_lock.release()

    def _refresh_tray_icon(self):
        if self._tray is not None:
            try:
                self._tray.icon = _make_tray_icon(
                    active=not self._muted,
                    gaming=bool(self.config.get("gaming_mode", False)),
                    sleeping=bool(self.config.get("sleep_mode", False)),
                )
            except Exception:
                pass

    def _sync_sleep_mode(self):
        enabled = bool(self.config.get("sleep_mode", False))
        self._refresh_tray_icon()
        if enabled == self._sleep_applied:
            return None
        self._sleep_applied = enabled
        if enabled:
            self.sleep_coder.start()
            return None
        briefing, _built = self.sleep_coder.stop()
        # Put the numbered morning briefing into Jarvis's chat history so "delete number 2" works immediately
        self.agent.history.append({"role": "assistant", "content": briefing})
        return briefing

    def _deactivate_sleep_and_brief(self):
        if not self._busy_lock.acquire(blocking=False):
            return
        try:
            self.listener.set_busy(True)
            self.config["sleep_mode"] = False
            briefing = self._sync_sleep_mode() or "Welcome back, sir. Sleep Mode is off."
            log.info("J.A.R.V.I.S. [Morning Briefing]: %s", briefing)
            if self.config.get("tts_enabled", True):
                self.tts.speak(briefing)
                self.tts.wait_until_done(timeout=180.0)
            self.listener.set_busy(False)
            followup = float(self.config.get("followup_seconds", 15.0))
            self.listener.trigger_listen_now(followup)
        finally:
            self._busy_lock.release()

    def _toggle_sleep_mode(self, icon=None, item=None):
        cur = bool(self.config.get("sleep_mode", False))
        if cur:
            threading.Thread(target=self._deactivate_sleep_and_brief, daemon=True).start()
        else:
            self.config["sleep_mode"] = True
            self._sync_sleep_mode()

    def _toggle_mute(self, icon=None, item=None):
        self._muted = not self._muted
        self.listener.set_paused(self._muted)
        self._refresh_tray_icon()

    def _sync_gaming_mode(self):
        enabled = bool(self.config.get("gaming_mode", False))
        self._refresh_tray_icon()
        if enabled == self._gaming_applied:
            return
        self._gaming_applied = enabled
        # 1. Lower Windows CPU priority while gaming so the game always gets CPU first
        try:
            import ctypes
            BELOW_NORMAL = 0x00004000
            NORMAL = 0x00000020
            handle = ctypes.windll.kernel32.GetCurrentProcess()
            ctypes.windll.kernel32.SetPriorityClass(handle, BELOW_NORMAL if enabled else NORMAL)
        except Exception:
            pass
        # 2. Pause desktop-audio loopback capture while gaming to cut Whisper CPU usage in half
        if enabled:
            self._prev_desktop_audio = bool(self.config.get("listen_desktop_audio", True))
            self.listener.set_desktop_enabled(False)
            # 3. Unload local Ollama models from GPU VRAM so 100% of VRAM goes to the game
            def _unload_vram():
                import requests
                url = self.config.get("ollama_url", "http://127.0.0.1:11434").rstrip("/")
                for m in (self.config.get("model", "qwen2.5:3b"), self.config.get("vision_model", "qwen2.5vl:3b")):
                    try:
                        requests.post(f"{url}/api/generate", json={"model": m, "keep_alive": 0}, timeout=3)
                    except Exception:
                        pass
            threading.Thread(target=_unload_vram, daemon=True).start()
            log.info("Gaming Mode ON: BELOW_NORMAL priority, desktop loopback paused, local VRAM unloaded.")
        else:
            self.listener.set_desktop_enabled(self._prev_desktop_audio)
            log.info("Gaming Mode OFF: NORMAL priority restored, desktop loopback=%s.", self._prev_desktop_audio)

    def _toggle_gaming_mode(self, icon=None, item=None):
        cur = bool(self.config.get("gaming_mode", False))
        self.config["gaming_mode"] = not cur
        self._sync_gaming_mode()

    def _toggle_desktop(self, icon=None, item=None):
        cur = bool(self.config.get("listen_desktop_audio", True))
        self.config["listen_desktop_audio"] = not cur
        self.listener.set_desktop_enabled(not cur)
        log.info("Desktop/friends audio listening: %s", not cur)

    def _quit(self, icon=None, item=None):
        log.info("Shutting down J.A.R.V.I.S. daemon...")
        self.listener.stop()
        self.tts.stop()
        try:
            if PID_PATH.exists():
                PID_PATH.unlink()
        except Exception:
            pass
        if self._tray is not None:
            self._tray.stop()

    def run(self):
        PID_PATH.write_text(str(os.getpid()), encoding="utf-8")
        log.info("J.A.R.V.I.S. background daemon starting (PID %s)...", os.getpid())
        self.listener.start()

        menu = pystray.Menu(
            pystray.MenuItem(
                lambda _item: "Unmute Mic" if self._muted else "Mute Mic",
                self._toggle_mute,
            ),
            pystray.MenuItem(
                lambda _item: "Gaming Mode: ON" if self.config.get("gaming_mode", False) else "Gaming Mode: OFF",
                self._toggle_gaming_mode,
            ),
            pystray.MenuItem(
                lambda _item: "Sleep Mode: ON" if self.config.get("sleep_mode", False) else "Sleep Mode: OFF",
                self._toggle_sleep_mode,
            ),
            pystray.MenuItem(
                lambda _item: "Hear Friends/Desktop: ON" if self.config.get("listen_desktop_audio", True) else "Hear Friends/Desktop: OFF",
                self._toggle_desktop,
            ),
            pystray.MenuItem("Stop Talking", lambda _i, _it: self.tts.stop()),
            pystray.MenuItem("Quit J.A.R.V.I.S.", self._quit),
        )
        self._tray = pystray.Icon("JARVIS", _make_tray_icon(True), "J.A.R.V.I.S. — Listening", menu)
        self._tray.run()


if __name__ == "__main__":
    JarvisDaemon().run()
