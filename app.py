from pathlib import Path
import json
import threading
import tkinter as tk
from tkinter import filedialog

import customtkinter as ctk

from config import load_config, save_config
from ollama_agent import OllamaAgent, list_ollama_models
from voice import TTSEngine, VoiceListener, list_input_devices

SAFETY_LABELS = {
    "Smart Auto": "smart_auto",
    "Ask on Risky": "ask_risky",
    "Auto-Run All": "auto_all",
    "Always Confirm": "always_confirm",
}
SAFETY_REVERSE = {v: k for k, v in SAFETY_LABELS.items()}


class JarvisApp(ctk.CTk):
    def __init__(self):
        super().__init__()
        ctk.set_appearance_mode("dark")
        ctk.set_default_color_theme("blue")

        self.config_data = load_config()
        self.title("J.A.R.V.I.S. — Local Ollama Voice Assistant")
        self.geometry("920x680")
        self.minsize(780, 560)

        self.agent = OllamaAgent(self.config_data)
        self.tts = TTSEngine(voice_name=self.config_data.get("tts_voice", "en-GB-RyanNeural"))
        self._mic_muted = False
        self._busy_lock = threading.Lock()

        # Approval synchronization
        self._approval_event = threading.Event()
        self._approval_result = False

        self._devices = list_input_devices()
        self._models = list_ollama_models(self.config_data["ollama_url"])
        if not self._models:
            self._models = [self.config_data.get("model", "qwen3:8b")]
        elif self.config_data.get("model") not in self._models:
            self.config_data["model"] = self._models[0]

        self._build_ui()

        self.listener = VoiceListener(
            config=self.config_data,
            on_command=self._on_voice_command,
            on_status=self._set_status_threadsafe,
            on_level=self._set_level_threadsafe,
            on_heard=self._on_heard_threadsafe,
            tts=self.tts,
        )
        self.listener.start()
        self.protocol("WM_DELETE_WINDOW", self._on_close)

    def _build_ui(self):
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(2, weight=1)

        # --- Row 0: Header ---
        header = ctk.CTkFrame(self, corner_radius=10)
        header.grid(row=0, column=0, sticky="ew", padx=12, pady=(12, 6))
        header.grid_columnconfigure(1, weight=1)

        ctk.CTkLabel(header, text="J.A.R.V.I.S.", font=ctk.CTkFont(size=22, weight="bold")).grid(
            row=0, column=0, padx=(14, 10), pady=10
        )

        self.status_label = ctk.CTkLabel(
            header,
            text="Starting up...",
            font=ctk.CTkFont(size=13),
            text_color="#7dd3fc",
            anchor="w",
        )
        self.status_label.grid(row=0, column=1, sticky="ew", padx=6)

        self.level_bar = ctk.CTkProgressBar(header, width=110, height=10)
        self.level_bar.set(0)
        self.level_bar.grid(row=0, column=2, padx=8)

        self.listen_btn = ctk.CTkButton(
            header, text="Listen Now", width=98, command=self._on_listen_now
        )
        self.listen_btn.grid(row=0, column=3, padx=4, pady=8)

        self.mute_btn = ctk.CTkButton(
            header,
            text="Mute Mic",
            width=86,
            fg_color="#334155",
            hover_color="#475569",
            command=self._toggle_mute,
        )
        self.mute_btn.grid(row=0, column=4, padx=4, pady=8)

        self.stop_tts_btn = ctk.CTkButton(
            header,
            text="Quiet",
            width=64,
            fg_color="#334155",
            hover_color="#475569",
            command=self.tts.stop,
        )
        self.stop_tts_btn.grid(row=0, column=5, padx=(4, 10), pady=8)

        # --- Row 1: Controls ---
        controls = ctk.CTkFrame(self, corner_radius=10)
        controls.grid(row=1, column=0, sticky="ew", padx=12, pady=4)

        ctk.CTkLabel(controls, text="Model:").grid(row=0, column=0, padx=(12, 4), pady=8)
        self.model_var = ctk.StringVar(value=self.config_data["model"])
        self.model_menu = ctk.CTkOptionMenu(
            controls, variable=self.model_var, values=self._models, width=155, command=self._on_model_change
        )
        self.model_menu.grid(row=0, column=1, padx=4, pady=8)

        ctk.CTkLabel(controls, text="Safety:").grid(row=0, column=2, padx=(12, 4), pady=8)
        cur_safety = SAFETY_REVERSE.get(self.config_data.get("safety_mode", "smart_auto"), "Smart Auto")
        self.safety_var = ctk.StringVar(value=cur_safety)
        self.safety_menu = ctk.CTkOptionMenu(
            controls,
            variable=self.safety_var,
            values=list(SAFETY_LABELS.keys()),
            width=140,
            command=self._on_safety_change,
        )
        self.safety_menu.grid(row=0, column=3, padx=4, pady=8)

        ctk.CTkLabel(controls, text="Mic:").grid(row=0, column=4, padx=(12, 4), pady=8)
        mic_names = ["System Default"] + [label for _, label in self._devices]
        cur_mic = "System Default"
        if self.config_data.get("mic_device") is not None:
            for idx, label in self._devices:
                if idx == self.config_data["mic_device"]:
                    cur_mic = label
                    break
        self.mic_var = ctk.StringVar(value=cur_mic)
        self.mic_menu = ctk.CTkOptionMenu(
            controls, variable=self.mic_var, values=mic_names, width=180, command=self._on_mic_change
        )
        self.mic_menu.grid(row=0, column=5, padx=4, pady=8)

        self.tts_var = ctk.BooleanVar(value=bool(self.config_data.get("tts_enabled", True)))
        ctk.CTkCheckBox(
            controls, text="Voice", variable=self.tts_var, width=68, command=self._on_tts_toggle
        ).grid(row=0, column=6, padx=(10, 6), pady=8)

        ctk.CTkLabel(controls, text="Mic Threshold:").grid(row=1, column=0, padx=(12, 4), pady=(0, 8))
        self.sens_slider = ctk.CTkSlider(
            controls, from_=0.004, to=0.06, number_of_steps=56, width=155, command=self._on_sens_change
        )
        self.sens_slider.set(float(self.config_data.get("vad_threshold", 0.015)))
        self.sens_slider.grid(row=1, column=1, padx=4, pady=(0, 8))

        self.ws_label = ctk.CTkLabel(
            controls,
            text=f"Folder: {self.config_data.get('workspace_dir')}",
            text_color="#94a3b8",
            anchor="w",
        )
        self.ws_label.grid(row=1, column=2, columnspan=3, sticky="ew", padx=(12, 4), pady=(0, 8))

        ctk.CTkButton(
            controls,
            text="Change Folder",
            width=110,
            height=26,
            fg_color="#334155",
            hover_color="#475569",
            command=self._choose_workspace,
        ).grid(row=1, column=5, columnspan=2, sticky="e", padx=(4, 12), pady=(0, 8))

        # --- Row 2: Chat Log ---
        self.chat_box = ctk.CTkTextbox(self, font=ctk.CTkFont(family="Consolas", size=13), wrap="word")
        self.chat_box.grid(row=2, column=0, sticky="nsew", padx=12, pady=6)
        self.chat_box.configure(state="disabled")

        tb = self.chat_box._textbox
        tb.tag_config("user", foreground="#38bdf8")
        tb.tag_config("jarvis", foreground="#4ade80")
        tb.tag_config("tool", foreground="#fbbf24")
        tb.tag_config("muted", foreground="#64748b")
        tb.tag_config("error", foreground="#f87171")

        self._append_log(
            'At your service, sir. Say "Hey Jarvis ..." into your mic, click "Listen Now", or type below.\n',
            "muted",
        )

        # --- Row 3: Inline Approval Bar (hidden until needed) ---
        self.approval_frame = ctk.CTkFrame(
            self, fg_color="#1e293b", corner_radius=10, border_width=1, border_color="#f59e0b"
        )
        self.approval_frame.grid_columnconfigure(0, weight=1)
        self.approval_label = ctk.CTkLabel(
            self.approval_frame, text="", anchor="w", justify="left", wraplength=640, text_color="#fde68a"
        )
        self.approval_label.grid(row=0, column=0, sticky="ew", padx=12, pady=10)
        ctk.CTkButton(
            self.approval_frame, text="Approve", width=90, fg_color="#16a34a", hover_color="#15803d",
            command=lambda: self._resolve_approval(True)
        ).grid(row=0, column=1, padx=6, pady=8)
        ctk.CTkButton(
            self.approval_frame, text="Deny", width=80, fg_color="#dc2626", hover_color="#b91c1c",
            command=lambda: self._resolve_approval(False)
        ).grid(row=0, column=2, padx=(0, 10), pady=8)

        # --- Row 4: Text Input Bar ---
        bottom = ctk.CTkFrame(self, corner_radius=10)
        bottom.grid(row=4, column=0, sticky="ew", padx=12, pady=(4, 12))
        bottom.grid_columnconfigure(0, weight=1)

        self.input_entry = ctk.CTkEntry(
            bottom, placeholder_text='Type a command or say "Hey Jarvis..."', height=38
        )
        self.input_entry.grid(row=0, column=0, sticky="ew", padx=(10, 6), pady=8)
        self.input_entry.bind("<Return>", lambda _e: self._on_send_text())

        ctk.CTkButton(bottom, text="Send", width=80, height=38, command=self._on_send_text).grid(
            row=0, column=1, padx=4, pady=8
        )
        ctk.CTkButton(
            bottom,
            text="Clear",
            width=70,
            height=38,
            fg_color="#334155",
            hover_color="#475569",
            command=self._on_clear,
        ).grid(row=0, column=2, padx=(4, 10), pady=8)

    def _append_log(self, text: str, tag: str = None):
        def _do():
            self.chat_box.configure(state="normal")
            if tag:
                self.chat_box._textbox.insert("end", text, tag)
            else:
                self.chat_box._textbox.insert("end", text)
            self.chat_box.see("end")
            self.chat_box.configure(state="disabled")
        self.after(0, _do)

    def _set_status_threadsafe(self, msg: str):
        self.after(0, lambda: self.status_label.configure(text=msg))

    def _set_level_threadsafe(self, rms: float):
        val = min(1.0, rms * 14.0)
        self.after(0, lambda: self.level_bar.set(val))

    def _on_heard_threadsafe(self, text: str):
        self._append_log(f"  [heard] {text}\n", "muted")

    def _on_model_change(self, val: str):
        self.config_data["model"] = val
        save_config(self.config_data)

    def _on_safety_change(self, label: str):
        self.config_data["safety_mode"] = SAFETY_LABELS.get(label, "smart_auto")
        save_config(self.config_data)

    def _on_mic_change(self, label: str):
        if label == "System Default":
            self.config_data["mic_device"] = None
        else:
            for idx, name in self._devices:
                if name == label:
                    self.config_data["mic_device"] = idx
                    break
        save_config(self.config_data)
        self.listener.restart_stream()

    def _on_tts_toggle(self):
        self.config_data["tts_enabled"] = bool(self.tts_var.get())
        save_config(self.config_data)

    def _on_sens_change(self, val: float):
        self.config_data["vad_threshold"] = round(float(val), 4)
        save_config(self.config_data)

    def _choose_workspace(self):
        d = filedialog.askdirectory(initialdir=self.config_data.get("workspace_dir", str(Path.home() / "JarvisWorkspace")))
        if d:
            self.config_data["workspace_dir"] = d
            save_config(self.config_data)
            self.ws_label.configure(text=f"Folder: {d}")

    def _on_listen_now(self):
        self._mic_muted = False
        self.mute_btn.configure(text="Mute Mic")
        self.listener.trigger_listen_now(10.0)

    def _toggle_mute(self):
        self._mic_muted = not self._mic_muted
        self.mute_btn.configure(text="Unmute Mic" if self._mic_muted else "Mute Mic")
        self.listener.set_paused(self._mic_muted)

    def _on_clear(self):
        self.agent.clear_history()
        self.chat_box.configure(state="normal")
        self.chat_box.delete("1.0", "end")
        self.chat_box.configure(state="disabled")
        self._append_log("Memory cleared, sir.\n", "muted")

    def _request_approval(self, tool_name: str, args: dict) -> bool:
        self._approval_event.clear()
        self._approval_result = False
        preview = json.dumps(args, ensure_ascii=False)
        if len(preview) > 220:
            preview = preview[:220] + "..."

        def _show():
            self.approval_label.configure(text=f"Last-resort approval needed: {tool_name}({preview})?")
            self.approval_frame.grid(row=3, column=0, sticky="ew", padx=12, pady=4)
            self.lift()

        self.after(0, _show)
        self._approval_event.wait()
        return self._approval_result

    def _resolve_approval(self, allowed: bool):
        self._approval_result = allowed
        self.approval_frame.grid_forget()
        self._approval_event.set()

    def _on_voice_command(self, text: str):
        self._dispatch_command(text)

    def _on_send_text(self):
        text = self.input_entry.get().strip()
        if not text:
            return
        self.input_entry.delete(0, "end")
        self._dispatch_command(text)

    def _dispatch_command(self, text: str):
        if not self._busy_lock.acquire(blocking=False):
            self._append_log("One moment, sir — still finishing the previous request.\n", "muted")
            return

        def _worker():
            try:
                self.listener.set_busy(True)
                self._append_log(f"\nYou: {text}\n", "user")

                def on_tool_call(name, args):
                    short_args = json.dumps(args, ensure_ascii=False)
                    if len(short_args) > 140:
                        short_args = short_args[:140] + "..."
                    self._append_log(f"  -> {name}({short_args})\n", "tool")

                def on_tool_result(name, res):
                    first_line = (res or "").splitlines()[0] if res else ""
                    if len(first_line) > 140:
                        first_line = first_line[:140] + "..."
                    self._append_log(f"     [{name}] {first_line}\n", "muted")

                reply = self.agent.run_turn(
                    text,
                    on_status=self._set_status_threadsafe,
                    on_tool_call=on_tool_call,
                    on_tool_result=on_tool_result,
                    confirm_action=self._request_approval,
                )
                self._append_log(f"J.A.R.V.I.S.: {reply}\n", "jarvis")
                if self.config_data.get("tts_enabled", True):
                    self.tts.speak(reply)
            except Exception as e:
                self._append_log(f"Error: {e}\n", "error")
            finally:
                self.listener.set_busy(False)
                self._busy_lock.release()

        threading.Thread(target=_worker, daemon=True).start()

    def _on_close(self):
        self.listener.stop()
        self.tts.stop()
        self.destroy()


if __name__ == "__main__":
    app = JarvisApp()
    app.mainloop()
