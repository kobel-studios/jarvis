import json
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent
CONFIG_PATH = APP_DIR / "config.json"

DEFAULT_CONFIG = {
    "ollama_url": "http://127.0.0.1:11434",
    "model": "qwen2.5:3b",
    "vision_model": "qwen2.5vl:3b",
    # Optional OpenAI-compatible remote GPU server (e.g. vLLM / LM Studio / Ollama on LAN)
    "blackwell_urls": [],
    "blackwell_model": "",
    "blackwell_mode": "off",  # "off" (local Ollama) | "auto" | "always"
    "wake_words": ["jarvis", "jarvas", "jarves", "jarvus"],
    "whisper_model": "base.en",
    "mic_device": None,
    "mic_device_match": "",       # Empty = Windows default microphone
    "output_device_match": "",    # Empty = Windows default speakers
    "listen_desktop_audio": True,
    "gaming_mode": False,
    "sleep_mode": False,
    "desktop_vad_threshold": 0.015,
    "vad_threshold": 0.020,
    "silence_seconds": 1.6,
    "followup_seconds": 15.0,
    "safety_mode": "smart_auto",  # "smart_auto" | "ask_risky" | "auto_all" | "always_confirm"
    "tts_enabled": True,
    "piper_model_path": str(APP_DIR / "voices" / "en_GB-jarvis-high.onnx"),
    "tts_voice": "en-GB-RyanNeural",
    "workspace_dir": str(Path.home() / "JarvisWorkspace"),
    "notes_dir": str(APP_DIR / "notes"),
    "max_agent_steps": 30,  # Set to 0 for unlimited steps
}


def load_config() -> dict:
    cfg = dict(DEFAULT_CONFIG)
    if CONFIG_PATH.exists():
        try:
            with open(CONFIG_PATH, "r", encoding="utf-8") as f:
                saved = json.load(f)
            if isinstance(saved, dict):
                cfg.update(saved)
        except Exception:
            pass
    Path(cfg["workspace_dir"]).mkdir(parents=True, exist_ok=True)
    Path(cfg.get("notes_dir", str(APP_DIR / "notes"))).mkdir(parents=True, exist_ok=True)
    return cfg


def save_config(cfg: dict) -> None:
    try:
        with open(CONFIG_PATH, "w", encoding="utf-8") as f:
            json.dump(cfg, f, indent=2)
    except Exception:
        pass
