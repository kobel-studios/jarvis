# J.A.R.V.I.S. - Local Voice AI Assistant for Windows

A background, voice-first J.A.R.V.I.S. desktop assistant powered by Ollama, faster-whisper, and Piper TTS.

## Features
- Always-on background daemon + tray icon (no main window)
- Wake-word ("Jarvis") + TO-vs-ABOUT intent filter
- Iron Man JARVIS voice via local Piper TTS (`en_GB-jarvis-high`) with instant "stop talking" interruption
- Desktop-audio friend listening (natural banter, zero PC tools for friends)
- Coding, shell, web search, notes, screen vision (with real-pixel grid), image inspection, app control
- Concurrent replies while coding + "Jarvis, cancel that"
- Gaming Mode (low CPU/VRAM, no alt-tabbing) & Sleep Mode (overnight coding in `~/JarvisWorkspace/SleepLab/`)
- Built-in safety locks: Anti-Ultron self-edit lock, Anti-self-kill lock, and automatic IP/secret redaction

## Quick Start (Windows 10/11)
1. Install Python 3.10+ (Add Python to PATH) and Ollama (https://ollama.com/).
2. Download/clone this repo and run `install.bat`.
3. Double-click `Start_Jarvis.bat` (look for the blue tray icon) and say "Jarvis, hello"!
4. Use `Stop_Jarvis.bat` (or tray -> Quit) to stop.

## Optional Config (`config.json`)
- `model` / `vision_model`: any Ollama models
- `blackwell_urls` / `blackwell_model` / `blackwell_mode`: optional OpenAI-compatible remote GPU server
- `mic_device_match` / `output_device_match`: optional partial audio device names (empty = Windows default)
- `bot_token.txt` (gitignored): optional Discord Bot token for Discord channel reading/posting
