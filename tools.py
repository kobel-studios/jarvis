import base64
import io
import os
import shutil
import subprocess
import time
import webbrowser
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent

import mss
import psutil
import pyautogui
import pygetwindow as gw
import pyperclip
import requests
from PIL import Image

pyautogui.FAILSAFE = True
pyautogui.PAUSE = 0.05

COMMON_APPS = {
    "notepad": "notepad.exe",
    "calculator": "calc.exe",
    "calc": "calc.exe",
    "explorer": "explorer.exe",
    "file explorer": "explorer.exe",
    "cmd": "cmd.exe",
    "command prompt": "cmd.exe",
    "terminal": "wt.exe",
    "windows terminal": "wt.exe",
    "powershell": "powershell.exe",
    "paint": "mspaint.exe",
    "task manager": "taskmgr.exe",
    "vscode": "code",
    "vs code": "code",
    "visual studio code": "code",
    "spotify": str(Path(os.environ.get("APPDATA", "")) / "Spotify" / "Spotify.exe"),
    "discord": str(Path(os.environ.get("LOCALAPPDATA", "")) / "Discord" / "Update.exe"),
    "opera": str(Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Opera GX" / "opera.exe"),
    "opera gx": str(Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Opera GX" / "opera.exe"),
    "steam": r"C:\Program Files (x86)\Steam\steam.exe",
    "chrome": r"C:\Program Files\Google\Chrome\Application\chrome.exe",
}

TOOL_RISK = {
    "list_files": "safe",
    "read_file": "safe",
    "search_files": "safe",
    "write_file": "risky",
    "edit_file": "risky",
    "run_command": "risky",
    "list_open_windows": "safe",
    "focus_window": "safe",
    "open_app": "safe",
    "open_url": "safe",
    "web_search": "safe",
    "fetch_webpage": "safe",
    "type_text": "risky",
    "press_hotkey": "risky",
    "click_screen": "risky",
    "get_clipboard": "safe",
    "set_clipboard": "safe",
    "look_at_screen": "safe",
    "look_at_image": "safe",
    "find_sprue_part": "safe",
    "save_note": "safe",
    "read_notes": "safe",
    "list_discord_channels": "safe",
    "send_discord_message": "safe",
    "read_discord_messages": "safe",
    "set_gaming_mode": "safe",
    "set_sleep_mode": "safe",
    "list_sleep_projects": "safe",
    "delete_sleep_projects": "safe",
}

TOOL_SCHEMAS = [
    {
        "type": "function",
        "function": {
            "name": "list_files",
            "description": "List files and folders inside a directory.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "Directory path (relative to workspace or absolute)."}
                },
                "required": ["path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "read_file",
            "description": "Read text contents of a file.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "File path."},
                    "start_line": {"type": "integer", "description": "1-based start line (optional)."},
                    "end_line": {"type": "integer", "description": "1-based end line (optional)."},
                },
                "required": ["path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "write_file",
            "description": "Create or overwrite a file with the given text content.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "File path to write."},
                    "content": {"type": "string", "description": "Full text content to write."},
                },
                "required": ["path", "content"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "edit_file",
            "description": "Replace an exact snippet of text inside an existing file.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "File path."},
                    "old_text": {"type": "string", "description": "Exact text to find."},
                    "new_text": {"type": "string", "description": "Replacement text."},
                },
                "required": ["path", "old_text", "new_text"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "search_files",
            "description": "Search for a text string inside files in a directory.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "Directory path to search."},
                    "query": {"type": "string", "description": "Case-insensitive text to find."},
                },
                "required": ["path", "query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "run_command",
            "description": "Run a shell command (e.g. python script, git, pip, tests) on Windows.",
            "parameters": {
                "type": "object",
                "properties": {
                    "command": {"type": "string", "description": "Command to run in cmd.exe."},
                    "cwd": {"type": "string", "description": "Working directory (optional)."},
                },
                "required": ["command"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_open_windows",
            "description": "List titles of currently open visible windows on the PC.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "focus_window",
            "description": "Bring an open window matching title_substring to the foreground.",
            "parameters": {
                "type": "object",
                "properties": {
                    "title_substring": {"type": "string", "description": "Part of the window title (case-insensitive)."}
                },
                "required": ["title_substring"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "open_app",
            "description": "Open an application by common name (notepad, spotify, vscode, opera, calculator, discord, terminal, etc.) or full executable path.",
            "parameters": {
                "type": "object",
                "properties": {
                    "app_name": {"type": "string", "description": "App name or executable path."}
                },
                "required": ["app_name"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "open_url",
            "description": "Open a web URL in the user's default browser.",
            "parameters": {
                "type": "object",
                "properties": {
                    "url": {"type": "string", "description": "Full URL starting with http:// or https://."}
                },
                "required": ["url"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "web_search",
            "description": "Search the web and return top titles, URLs, and snippets for looking up docs, news, manuals, or answers.",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "Search query."},
                    "max_results": {"type": "integer", "description": "Max results to return (default 6)."},
                },
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "fetch_webpage",
            "description": "Fetch a webpage URL and return its readable text content (useful after web_search to read guides, manuals, or docs).",
            "parameters": {
                "type": "object",
                "properties": {
                    "url": {"type": "string", "description": "Full http:// or https:// URL."},
                },
                "required": ["url"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "type_text",
            "description": "Type text into the currently focused app window.",
            "parameters": {
                "type": "object",
                "properties": {
                    "text": {"type": "string", "description": "Text to type."},
                    "press_enter": {"type": "boolean", "description": "Press Enter after typing (default false)."},
                },
                "required": ["text"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "press_hotkey",
            "description": "Press a keyboard shortcut or media key (e.g. 'ctrl+s', 'alt+tab', 'playpause', 'volumeup', 'volumedown', 'volumemute', 'nexttrack', 'prevtrack', 'enter', 'escape').",
            "parameters": {
                "type": "object",
                "properties": {
                    "keys": {"type": "string", "description": "Key or '+'-separated hotkey combo."}
                },
                "required": ["keys"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "click_screen",
            "description": "Click the mouse at screen coordinates (x, y).",
            "parameters": {
                "type": "object",
                "properties": {
                    "x": {"type": "integer", "description": "X coordinate in pixels."},
                    "y": {"type": "integer", "description": "Y coordinate in pixels."},
                    "button": {"type": "string", "description": "'left' or 'right' (default 'left')."},
                    "clicks": {"type": "integer", "description": "Number of clicks (1 or 2, default 1)."},
                },
                "required": ["x", "y"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_clipboard",
            "description": "Read the current text from the Windows clipboard.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "set_clipboard",
            "description": "Copy text to the Windows clipboard.",
            "parameters": {
                "type": "object",
                "properties": {
                    "text": {"type": "string", "description": "Text to put on clipboard."}
                },
                "required": ["text"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "look_at_screen",
            "description": "Take a screenshot of the main monitor and ask the local vision model a question about what is visible on screen.",
            "parameters": {
                "type": "object",
                "properties": {
                    "question": {"type": "string", "description": "What to look for or describe on the screen."}
                },
                "required": ["question"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "save_note",
            "description": "Save a timestamped note to notes/<title>.md. Use whenever the user says take a note, write that down, or remember this.",
            "parameters": {
                "type": "object",
                "properties": {
                    "content": {"type": "string", "description": "The note text to save."},
                    "title": {"type": "string", "description": "Optional notebook/topic name (default 'notes', e.g. 'ideas', 'todo', 'friends')."},
                },
                "required": ["content"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "read_notes",
            "description": "Read or search saved notes in notes/.",
            "parameters": {
                "type": "object",
                "properties": {
                    "title": {"type": "string", "description": "Optional notebook name to read (leave empty to read recent notes from all notebooks)."},
                    "query": {"type": "string", "description": "Optional search keyword to filter notes."},
                },
                "required": [],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_discord_channels",
            "description": "List all Discord servers and text channels that the Jarvis Discord Bot App has access to (works silently in the background via the Discord Bot API).",
            "parameters": {
                "type": "object",
                "properties": {},
                "required": [],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "send_discord_message",
            "description": "Send a message via the Jarvis Discord Bot App directly to any server channel (e.g. 'general', 'jarvis', 'cringe', 'vc-text') or server member DM silently in the background via Discord API (no screen/window clicking needed).",
            "parameters": {
                "type": "object",
                "properties": {
                    "recipient": {"type": "string", "description": "Discord channel name (e.g. 'jarvis', 'general', 'vc-text'), channel ID, or friend/member name."},
                    "message": {"type": "string", "description": "The exact message text to send."},
                },
                "required": ["recipient", "message"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "read_discord_messages",
            "description": "Read the latest messages from a Discord channel via the Jarvis Discord Bot API (or the currently open Discord DM via UI Automation), silently in the background WITHOUT taking a screenshot.",
            "parameters": {
                "type": "object",
                "properties": {
                    "recipient": {"type": "string", "description": "Channel name (e.g. 'jarvis', 'general', 'vc-text') or channel ID to read via the Jarvis Bot, or leave empty to read the currently open Discord chat."},
                    "limit": {"type": "integer", "description": "How many recent messages to read (default 12)."},
                },
                "required": [],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "look_at_image",
            "description": "Inspect any image file on disk (such as a webcam capture in your workspace) directly with the vision model. ALWAYS use this instead of opening Photos/Movies & TV + look_at_screen.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "Path to the image file (.jpg, .png, etc.)."},
                    "question": {"type": "string", "description": "What you want to read or identify in the image (e.g. pieces, details)."},
                },
                "required": ["path", "question"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "find_sprue_part",
            "description": "Locate a model-kit part on a full plastic sprue ('cutout sheet') photo by SHAPE instead of tiny blurry numbers. Overlays a 3x3 grid (top-left, top-center, top-right, middle-left, center, middle-right, bottom-left, bottom-center, bottom-right) and uses 35B Blackwell vision to tell the user exactly where on the sheet the part is.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "Path to the webcam photo of the full sprue/cutout sheet."},
                    "part_description": {"type": "string", "description": "What the part looks like (shape, size, unique details, e.g. 'Part 1: big curved front armor plate with zigzag teeth and smooth bottom tab')."},
                    "reference_image_path": {"type": "string", "description": "Optional path to a photo of the instruction manual diagram showing the part's shape."},
                },
                "required": ["path", "part_description"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "set_gaming_mode",
            "description": "Turn Gaming Mode ON or OFF. When ON, Jarvis never clicks/types/alt-tabs out of games, disables auto follow-up listening so squad callouts don't trigger him, and gives ultra-short Iron Man HUD-style replies.",
            "parameters": {
                "type": "object",
                "properties": {
                    "enabled": {"type": "boolean", "description": "True to turn Gaming Mode ON, False to turn it OFF."},
                },
                "required": ["enabled"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "set_sleep_mode",
            "description": "Turn Sleep Mode ON or OFF. When ON, Jarvis silently codes mini-projects in <workspace>/SleepLab through the night without asking questions or speaking. When OFF, Jarvis automatically briefs the owner on everything he coded.",
            "parameters": {
                "type": "object",
                "properties": {
                    "enabled": {"type": "boolean", "description": "True to activate Sleep Mode, False to deactivate Sleep Mode and give the morning briefing."},
                },
                "required": ["enabled"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_sleep_projects",
            "description": "List all numbered projects Jarvis coded during Sleep Mode in <workspace>/SleepLab.",
            "parameters": {
                "type": "object",
                "properties": {},
                "required": [],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "delete_sleep_projects",
            "description": "Delete one or more Sleep Mode projects from <workspace>/SleepLab by number(s) (e.g. '1', '2, 4', 'all') or folder name.",
            "parameters": {
                "type": "object",
                "properties": {
                    "selector": {"type": "string", "description": "Project number(s) like '1', '1 and 3', 'all', or folder name."},
                },
                "required": ["selector"],
            },
        },
    },
]


class ToolExecutor:
    def __init__(self, config: dict):
        self.config = config

    def _resolve_path(self, path_str: str) -> Path:
        p = Path(path_str).expanduser()
        if not p.is_absolute():
            p = Path(self.config.get("workspace_dir", str(Path.home() / "JarvisWorkspace"))) / p
        return p.resolve()

    _GAMING_BLOCKED_TOOLS = {"click_screen", "type_text", "press_hotkey", "focus_window"}
    _SLEEP_BLOCKED_TOOLS = {"click_screen", "type_text", "press_hotkey", "focus_window", "open_app", "send_discord_message"}

    def execute(self, name: str, args: dict) -> str:
        if self.config.get("sleep_mode", False) and name in self._SLEEP_BLOCKED_TOOLS:
            return (
                f"Blocked (Sleep Mode active): skipped '{name}' so you stay 100% silent and never pop up windows while the owner sleeps."
            )
        if self.config.get("gaming_mode", False) and name in self._GAMING_BLOCKED_TOOLS:
            return (
                f"Blocked (Gaming Mode active): skipped '{name}' so I don't alt-tab or interrupt your game. "
                "Use background tools (Discord Bot API, notes, look_at_screen) or turn Gaming Mode off first."
            )
        fn = getattr(self, f"tool_{name}", None)
        if not fn:
            return f"Error: unknown tool '{name}'."
        try:
            return str(fn(**(args or {})))
        except Exception as e:
            return f"Tool '{name}' error: {e}"

    def tool_set_gaming_mode(self, enabled: bool) -> str:
        state = bool(enabled)
        self.config["gaming_mode"] = state
        return (
            "Gaming Mode is now ON (no alt-tab/UI clicks, no auto follow-up interruptions, short tactical callouts)."
            if state
            else "Gaming Mode is now OFF (back to normal full assistant mode)."
        )

    def tool_set_sleep_mode(self, enabled: bool) -> str:
        state = bool(enabled)
        self.config["sleep_mode"] = state
        return (
            "Sleep Mode is now ON. I will code silently in SleepLab through the night with zero questions or popups."
            if state
            else "Sleep Mode is now OFF. Preparing your morning briefing of everything I coded."
        )

    def tool_list_sleep_projects(self) -> str:
        from sleep_mode import list_sleep_projects
        return list_sleep_projects()

    def tool_delete_sleep_projects(self, selector: str) -> str:
        from sleep_mode import delete_sleep_projects
        return delete_sleep_projects(selector)

    def tool_list_files(self, path: str = ".") -> str:
        p = self._resolve_path(path)
        if not p.exists():
            return f"Path not found: {p}"
        if not p.is_dir():
            return f"Not a directory: {p}"
        items = sorted(p.iterdir(), key=lambda x: (not x.is_dir(), x.name.lower()))
        lines = []
        for item in items[:100]:
            tag = "[DIR] " if item.is_dir() else "      "
            lines.append(f"{tag}{item.name}")
        if len(items) > 100:
            lines.append(f"... ({len(items) - 100} more)")
        return f"Contents of {p}:\n" + ("\n".join(lines) if lines else "(empty)")

    def tool_read_file(self, path: str, start_line: int = 1, end_line: int = 200) -> str:
        from security import is_sensitive_path
        p = self._resolve_path(path)
        if is_sensitive_path(p):
            return f"Blocked (Privacy lock): cannot read sensitive/credential file ({p.name})."
        if not p.exists():
            return f"File not found: {p}"
        if p.is_dir():
            return f"Path is a directory: {p}"
        text = p.read_text(encoding="utf-8", errors="replace")
        lines = text.splitlines()
        s = max(1, int(start_line or 1))
        e = min(len(lines), int(end_line or (s + 199)))
        snippet = "\n".join(f"{i}: {lines[i - 1]}" for i in range(s, e + 1))
        if len(snippet) > 8000:
            snippet = snippet[:8000] + "\n... (truncated)"
        return f"{p} (lines {s}-{e} of {len(lines)}):\n{snippet}"

    _SELF_PROTECTED_FILES = {
        "jarvis_daemon.py",
        "ollama_agent.py",
        "tools.py",
        "voice.py",
        "config.py",
        "config.json",
        "discord_uia.ps1",
        "start_jarvis.bat",
        "stop_jarvis.bat",
        "jarvis.bat",
        "bot_token.txt",
    }

    def _is_self_protected(self, p: Path) -> bool:
        try:
            rp = p.resolve()
        except Exception:
            rp = p
        jarvis_dir = APP_DIR.resolve()
        notes_dir = (jarvis_dir / "notes").resolve()
        # Allow saving notes inside Jarvis\notes\
        try:
            rp.relative_to(notes_dir)
            return False
        except ValueError:
            pass
        # Block modifying any file inside the Jarvis install folder\ or named core Jarvis files anywhere
        try:
            rp.relative_to(jarvis_dir)
            return True
        except ValueError:
            pass
        return rp.name.lower() in self._SELF_PROTECTED_FILES

    def _command_modifies_self(self, command: str) -> bool:
        low = (command or "").lower()
        targets_self = any(fn in low for fn in self._SELF_PROTECTED_FILES) or str(APP_DIR).lower() in low
        if not targets_self:
            return False
        # Allow read-only inspection (e.g. reading jarvis.log or notes), block any write/modify/delete
        write_markers = (
            ">", "del ", "erase ", "rm ", "rmdir", "rd ", "move ", "ren ", "rename ",
            "copy ", "xcopy", "robocopy", "set-content", "add-content", "out-file",
            "remove-item", "write_text", "write_bytes", "open(", "sed -i", "replace(",
            "notepad", "wordpad", "code ", "start ", "explorer", "invoke-item",
        )
        return any(m in low for m in write_markers)

    def _in_sleeplab(self, p: Path) -> bool:
        try:
            p.resolve().relative_to(Path(r"<workspace>/SleepLab").resolve())
            return True
        except ValueError:
            return False

    def tool_write_file(self, path: str, content: str) -> str:
        p = self._resolve_path(path)
        if self._is_self_protected(p):
            return f"Blocked (Anti-Ultron lock): Jarvis is not allowed to write or overwrite his own files ({p})."
        if self.config.get("sleep_mode", False) and not self._in_sleeplab(p):
            return f"Blocked (Sleep Mode sandbox): during Sleep Mode, only write inside <workspace>/SleepLab\\ ({p})."
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content, encoding="utf-8")
        return f"Wrote {len(content)} characters to {p}."

    def tool_edit_file(self, path: str, old_text: str, new_text: str) -> str:
        p = self._resolve_path(path)
        if self._is_self_protected(p):
            return f"Blocked (Anti-Ultron lock): Jarvis is not allowed to edit his own files ({p})."
        if self.config.get("sleep_mode", False) and not self._in_sleeplab(p):
            return f"Blocked (Sleep Mode sandbox): during Sleep Mode, only edit inside <workspace>/SleepLab\\ ({p})."
        if not p.exists():
            return f"File not found: {p}"
        text = p.read_text(encoding="utf-8", errors="replace")
        if old_text not in text:
            return f"old_text not found in {p}."
        count = text.count(old_text)
        updated = text.replace(old_text, new_text, 1)
        p.write_text(updated, encoding="utf-8")
        return f"Updated {p} (replaced 1 of {count} occurrence(s))."

    def tool_search_files(self, path: str, query: str) -> str:
        p = self._resolve_path(path)
        if not p.exists():
            return f"Path not found: {p}"
        q = query.lower()
        hits = []
        skip_dirs = {".git", "node_modules", "__pycache__", ".venv", "venv", "dist", "build"}
        for root, dirs, files in os.walk(p):
            dirs[:] = [d for d in dirs if d not in skip_dirs]
            for fn in files:
                fp = Path(root) / fn
                if fp.stat().st_size > 512_000:
                    continue
                try:
                    content = fp.read_text(encoding="utf-8", errors="ignore")
                except Exception:
                    continue
                for idx, line in enumerate(content.splitlines(), 1):
                    if q in line.lower():
                        hits.append(f"{fp}:{idx}: {line.strip()[:120]}")
                        if len(hits) >= 40:
                            return "\n".join(hits) + "\n... (more matches truncated)"
        return "\n".join(hits) if hits else f"No matches for '{query}' in {p}."

    def tool_run_command(self, command: str, cwd: str = None) -> str:
        from security import is_ip_or_secret_command
        if "notepad" in (command or "").lower():
            return "Blocked (Privacy lock): Jarvis cannot open Notepad because it may contain tabs with API keys."
        if self._command_modifies_self(command):
            return "Blocked (Anti-Ultron lock): Jarvis is not allowed to modify or delete his own core files via shell commands."
        if is_ip_or_secret_command(command):
            return "Blocked (Privacy lock): IP address lookups and credential/secret commands are disabled for security."
        low_cmd = (command or "").lower()
        my_pid = str(os.getpid())
        kill_verb = any(k in low_cmd for k in ("taskkill", "stop-process", "tskill", "wmic", "os.kill", "terminate("))
        if kill_verb and (
            my_pid in low_cmd
            or "pythonw.exe" in low_cmd
            or "python.exe" in low_cmd
            or ("stop-process" in low_cmd and "python" in low_cmd and "-id" not in low_cmd)
            or "jarvis_daemon" in low_cmd
            or "jarvis_bot" in low_cmd
            
        ):
            return (
                "Blocked (Anti-self-kill lock): Jarvis cannot kill himself, all python/pythonw processes, "
                "his Discord bot. Kill only the specific non-Jarvis app PID instead."
            )
        work_dir = str(self._resolve_path(cwd)) if cwd else self.config.get("workspace_dir", str(Path.home() / "JarvisWorkspace"))
        low = command.lstrip().lower()
        import re
        if re.search(r"(^|[&|]\s*)start\s+", low):
            flags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
            subprocess.Popen(
                command,
                shell=True,
                cwd=work_dir,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=flags,
                close_fds=True,
            )
            return f"Launched background command: {command}"
        proc = subprocess.Popen(
            command,
            shell=True,
            cwd=work_dir,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            errors="replace",
        )
        try:
            out, err = proc.communicate(timeout=45)
        except subprocess.TimeoutExpired:
            # Kill entire Windows process tree (/T) so child processes cannot hold pipes open forever
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)], capture_output=True)
            try:
                proc.kill()
            except Exception:
                pass
            return "Command timed out after 45s and was terminated."
        out = (out or "").strip()
        err = (err or "").strip()
        parts = [f"Exit code: {proc.returncode}"]
        if out:
            parts.append("STDOUT:\n" + out[:4000])
        if err:
            parts.append("STDERR:\n" + err[:2000])
        return "\n".join(parts)

    def tool_list_open_windows(self) -> str:
        titles = [w.title.strip() for w in gw.getAllWindows() if w.title and w.title.strip() and w.visible]
        seen = []
        for t in titles:
            if t not in seen:
                seen.append(t)
        return "Open windows:\n" + ("\n".join(f"- {t}" for t in seen[:40]) if seen else "(none)")

    def tool_focus_window(self, title_substring: str) -> str:
        q = title_substring.lower()
        for w in gw.getAllWindows():
            if w.title and q in w.title.lower():
                try:
                    if w.isMinimized:
                        w.restore()
                    w.activate()
                    time.sleep(0.15)
                    sw, sh = pyautogui.size()
                    return (
                        f"Focused window: {w.title} "
                        f"(rect: left={w.left}, top={w.top}, width={w.width}, height={w.height}; "
                        f"screen={sw}x{sh})"
                    )
                except Exception as e:
                    return f"Found '{w.title}' but could not activate: {e}"
        return f"No open window matching '{title_substring}'."

    def tool_open_app(self, app_name: str) -> str:
        key = app_name.strip().lower()
        if "notepad" in key:
            return "Blocked (Privacy lock): Jarvis cannot open Notepad because it may contain tabs with API keys."
        if str(APP_DIR).lower() in key or any(fn in key for fn in self._SELF_PROTECTED_FILES):
            return "Blocked (Anti-Ultron/Privacy lock): Jarvis cannot open his own config or code files."
        target = COMMON_APPS.get(key, app_name.strip())
        if key == "discord" and os.path.exists(target):
            subprocess.Popen([target, "--processStart", "Discord.exe"])
            return "Launched Discord."
        if os.path.exists(target):
            subprocess.Popen([target], close_fds=True)
            return f"Launched {target}."
        found = shutil.which(target)
        if found:
            subprocess.Popen([found], close_fds=True)
            return f"Launched {found}."
        try:
            os.startfile(target)
            return f"Opened {target}."
        except Exception as e:
            return f"Could not open '{app_name}': {e}"

    def tool_open_url(self, url: str) -> str:
        if not url.startswith(("http://", "https://")):
            url = "https://" + url
        webbrowser.open(url, new=2)
        return f"Opened URL: {url}"

    def tool_web_search(self, query: str, max_results: int = 6) -> str:
        from ddgs import DDGS
        q = (query or "").strip()
        if not q:
            return "Empty search query."
        n = int(max_results or 6)
        for backend in ("yahoo", "brave", "mojeek", "auto"):
            try:
                rows = DDGS().text(q, max_results=n, backend=backend)
                if rows:
                    out = [
                        f"{i + 1}. {r.get('title', '').strip()}\n   URL: {r.get('href', '').strip()}\n   {r.get('body', '').strip()}"
                        for i, r in enumerate(rows)
                    ]
                    return "\n".join(out)
            except Exception:
                continue
        return f"No web search results found for '{q}'."

    def tool_fetch_webpage(self, url: str) -> str:
        import html as _html
        import re
        u = (url or "").strip()
        if not u.startswith(("http://", "https://")):
            return "URL must start with http:// or https://"
        headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"}
        r = requests.get(u, headers=headers, timeout=15)
        r.raise_for_status()
        txt = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", r.text, flags=re.S | re.I)
        txt = _html.unescape(re.sub(r"<[^>]+>", " ", txt))
        txt = re.sub(r"\s+", " ", txt).strip()
        return txt[:6000] + ("\n... (truncated)" if len(txt) > 6000 else "")

    def tool_type_text(self, text: str, press_enter: bool = False) -> str:
        old_clip = None
        try:
            old_clip = pyperclip.paste()
        except Exception:
            pass
        pyperclip.copy(text)
        pyautogui.hotkey("ctrl", "v")
        time.sleep(0.08)
        if press_enter:
            pyautogui.press("enter")
        if old_clip is not None:
            try:
                pyperclip.copy(old_clip)
            except Exception:
                pass
        return f"Typed {len(text)} characters" + (" and pressed Enter." if press_enter else ".")

    def tool_press_hotkey(self, keys: str) -> str:
        parts = [k.strip().lower() for k in keys.replace(" ", "").split("+") if k.strip()]
        if not parts:
            return "No keys provided."
        if len(parts) == 1:
            pyautogui.press(parts[0])
        else:
            pyautogui.hotkey(*parts)
        return f"Pressed {'+'.join(parts)}."

    def tool_click_screen(self, x: int, y: int, button: str = "left", clicks: int = 1) -> str:
        pyautogui.click(x=int(x), y=int(y), button=button or "left", clicks=int(clicks or 1))
        return f"Clicked ({x}, {y}) with {button} button x{clicks}."

    def tool_get_clipboard(self) -> str:
        txt = pyperclip.paste()
        return txt[:4000] if txt else "(clipboard is empty)"

    def tool_set_clipboard(self, text: str) -> str:
        pyperclip.copy(text)
        return f"Copied {len(text)} characters to clipboard."

    def _call_vision(self, prompt_text: str, images_b64: list[str]) -> str:
        """Use 35B Blackwell vision (Qwen4-35B-A3B-FP8) first, falling back to local Ollama vision."""
        bw_urls = self.config.get("blackwell_urls") or []
        bw_model = self.config.get("blackwell_model", "Qwen4-35B-A3B-FP8")
        content_parts = [{"type": "text", "text": prompt_text}]
        for b64 in images_b64:
            content_parts.append({"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{b64}"}})
        for base in bw_urls:
            try:
                r = requests.post(
                    base.rstrip("/") + "/v1/chat/completions",
                    json={"model": bw_model, "messages": [{"role": "user", "content": content_parts}]},
                    timeout=90,
                )
                if r.status_code == 200:
                    msg = (r.json().get("choices") or [{}])[0].get("message", {}).get("content", "")
                    if msg:
                        return msg.strip()
            except Exception:
                continue

        url = self.config.get("ollama_url", "http://127.0.0.1:11434").rstrip("/") + "/api/chat"
        vision_model = self.config.get("vision_model", "qwen2.5vl:3b")
        payload = {
            "model": vision_model,
            "stream": False,
            "messages": [{"role": "user", "content": prompt_text, "images": images_b64}],
        }
        resp = requests.post(url, json=payload, timeout=90)
        resp.raise_for_status()
        return resp.json().get("message", {}).get("content", "(no response from vision model)")

    def tool_look_at_screen(self, question: str) -> str:
        from PIL import ImageDraw
        with mss.mss() as sct:
            mon = sct.monitors[1]
            orig_w, orig_h = mon["width"], mon["height"]
            shot = sct.grab(mon)
            img = Image.frombytes("RGB", shot.size, shot.rgb)
        max_w = 1600
        if img.width > max_w:
            ratio = max_w / img.width
            img = img.resize((max_w, int(img.height * ratio)), Image.LANCZOS)
        # Overlay subtle real-pixel coordinate ticks so vision reports exact click_screen(x, y) coords
        w, h = img.size
        draw = ImageDraw.Draw(img)
        for i in range(1, 8):
            rx = int(orig_w * i / 8)
            gx = int(w * i / 8)
            draw.line([(gx, 0), (gx, h)], fill=(0, 200, 200), width=1)
            draw.rectangle([gx + 2, 2, gx + 34, 15], fill=(0, 0, 0))
            draw.text((gx + 4, 3), str(rx), fill=(0, 255, 255))
        for j in range(1, 8):
            ry = int(orig_h * j / 8)
            gy = int(h * j / 8)
            draw.line([(0, gy), (w, gy)], fill=(0, 200, 200), width=1)
            draw.rectangle([2, gy + 2, 34, gy + 15], fill=(0, 0, 0))
            draw.text((4, gy + 3), str(ry), fill=(0, 255, 255))
        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=88)
        b64 = base64.b64encode(buf.getvalue()).decode("ascii")
        prompt = (
            f"This is a full desktop screenshot (real screen size {orig_w}x{orig_h}) with a cyan coordinate grid "
            f"labeled in REAL screen pixels along the top (X) and left (Y). "
            f"Use those cyan grid numbers to report exact real pixel (x, y) coordinates when asked: {question}"
        )
        return self._call_vision(prompt, [b64])

    def tool_look_at_image(self, path: str, question: str) -> str:
        p = self._resolve_path(path)
        if not p.exists():
            return f"Image file not found: {p}"
        img = Image.open(p).convert("RGB")
        max_w = 1600
        if img.width > max_w:
            ratio = max_w / img.width
            img = img.resize((max_w, int(img.height * ratio)), Image.LANCZOS)
        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=92)
        b64 = base64.b64encode(buf.getvalue()).decode("ascii")
        prompt = f"Inspect this photo carefully and answer concisely (never guess illegible numbers — say if they are out of focus or need side lighting): {question}"
        return self._call_vision(prompt, [b64])

    def tool_find_sprue_part(self, path: str, part_description: str, reference_image_path: str = None) -> str:
        from PIL import ImageDraw
        p = self._resolve_path(path)
        if not p.exists():
            return f"Sprue photo not found: {p}"
        img = Image.open(p).convert("RGB")
        max_w = 1600
        if img.width > max_w:
            ratio = max_w / img.width
            img = img.resize((max_w, int(img.height * ratio)), Image.LANCZOS)

        # Draw a crisp 3x3 labeled grid (A1..C3) so Blackwell can point to the exact spot on the sheet
        w, h = img.size
        draw = ImageDraw.Draw(img)
        col_names = ["LEFT", "CENTER", "RIGHT"]
        row_names = ["TOP", "MIDDLE", "BOTTOM"]
        for c in (1, 2):
            x = int(w * c / 3)
            draw.line([(x, 0), (x, h)], fill=(0, 255, 255), width=3)
        for r in (1, 2):
            y = int(h * r / 3)
            draw.line([(0, y), (w, y)], fill=(0, 255, 255), width=3)
        for r in range(3):
            for c in range(3):
                label = f"{row_names[r]}-{col_names[c]}"
                tx, ty = int(w * c / 3) + 10, int(h * r / 3) + 10
                draw.rectangle([tx - 4, ty - 2, tx + len(label) * 7 + 8, ty + 16], fill=(0, 0, 0))
                draw.text((tx, ty), label, fill=(0, 255, 255))

        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=92)
        images_b64 = [base64.b64encode(buf.getvalue()).decode("ascii")]

        ref_note = ""
        if reference_image_path:
            rp = self._resolve_path(reference_image_path)
            if rp.exists():
                rimg = Image.open(rp).convert("RGB")
                if rimg.width > 1200:
                    ratio = 1200 / rimg.width
                    rimg = rimg.resize((1200, int(rimg.height * ratio)), Image.LANCZOS)
                rbuf = io.BytesIO()
                rimg.save(rbuf, format="JPEG", quality=90)
                images_b64.append(base64.b64encode(rbuf.getvalue()).decode("ascii"))
                ref_note = " Image 2 is the instruction manual diagram showing the exact target shape."

        prompt = (
            "Image 1 is a model-kit plastic sprue ('cutout sheet') divided into a labeled 3x3 cyan grid "
            "(TOP-LEFT, TOP-CENTER, TOP-RIGHT, MIDDLE-LEFT, MIDDLE-CENTER, MIDDLE-RIGHT, BOTTOM-LEFT, BOTTOM-CENTER, BOTTOM-RIGHT)."
            + ref_note
            + f"\nFind this part by SHAPE (do NOT rely on tiny blurry molded numbers): {part_description}\n"
            "Reply clearly and briefly:\n"
            "1. Which grid square(s) it's in (or say clearly if it's NOT on this sprue sheet and they should try the other sprue).\n"
            "2. What neighboring parts sit right next to it so the user can spot it instantly."
        )
        return self._call_vision(prompt, images_b64)

    def _notes_dir(self) -> Path:
        d = Path(self.config.get("notes_dir", r"the Jarvis install folder\notes"))
        d.mkdir(parents=True, exist_ok=True)
        return d

    def _safe_note_name(self, title: str) -> str:
        import re
        cleaned = re.sub(r"[^a-zA-Z0-9 _-]+", "", (title or "notes").strip()).strip().replace(" ", "_")
        return (cleaned or "notes").lower()[:40]

    def tool_save_note(self, content: str, title: str = "notes") -> str:
        notes_dir = self._notes_dir()
        fname = self._safe_note_name(title) + ".md"
        path = notes_dir / fname
        ts = time.strftime("%Y-%m-%d %H:%M")
        entry = f"- [{ts}] {content.strip()}\n"
        if not path.exists():
            header = f"# {title.strip() or 'Notes'}\n\n"
            path.write_text(header + entry, encoding="utf-8")
        else:
            with path.open("a", encoding="utf-8") as f:
                f.write(entry)
        return f"Saved note to {path}: {content.strip()}"

    def tool_read_notes(self, title: str = "", query: str = "") -> str:
        notes_dir = self._notes_dir()
        files = sorted(notes_dir.glob("*.md"))
        if not files:
            return "No notes saved yet."
        if title:
            target = notes_dir / (self._safe_note_name(title) + ".md")
            if not target.exists():
                avail = ", ".join(f.stem for f in files)
                return f"No note file '{title}'. Available notebooks: {avail}"
            files = [target]
        q = (query or "").strip().lower()
        out = []
        for f in files:
            txt = f.read_text(encoding="utf-8", errors="replace").strip()
            if q:
                matches = [ln for ln in txt.splitlines() if q in ln.lower()]
                if matches:
                    out.append(f"=== {f.stem} ===\n" + "\n".join(matches[-20:]))
            else:
                lines = txt.splitlines()
                out.append(f"=== {f.stem} ===\n" + "\n".join(lines[-25:]))
        return "\n\n".join(out) if out else f"No notes matching '{query}'."

    def _focus_discord_window(self):
        discord_wins = [w for w in gw.getAllWindows() if w.title and "discord" in w.title.lower()]
        desktop_wins = [w for w in discord_wins if w.title.strip().endswith("- Discord") or w.title.strip() == "Discord"]
        if not desktop_wins:
            return None, "Discord desktop app window is not open. Open Discord first."
        win = desktop_wins[0]
        hwnd = win._hWnd
        import ctypes
        user32 = ctypes.windll.user32
        kernel32 = ctypes.windll.kernel32
        for _ in range(3):
            try:
                if win.isMinimized:
                    user32.ShowWindow(hwnd, 9)  # SW_RESTORE
                fg = user32.GetForegroundWindow()
                fg_tid = user32.GetWindowThreadProcessId(fg, None) if fg else 0
                cur_tid = kernel32.GetCurrentThreadId()
                if fg_tid and fg_tid != cur_tid:
                    user32.AttachThreadInput(fg_tid, cur_tid, True)
                user32.BringWindowToTop(hwnd)
                user32.SetForegroundWindow(hwnd)
                if fg_tid and fg_tid != cur_tid:
                    user32.AttachThreadInput(fg_tid, cur_tid, False)
            except Exception:
                pass
            time.sleep(0.25)
            if user32.GetForegroundWindow() == hwnd:
                return win, None
        return None, "Could not bring Discord to the foreground (Windows blocked focus) — aborted so I would not type into another app."

    def _discord_bot_headers(self):
        for p in (APP_DIR / "bot_token.txt", Path(self.config.get("workspace_dir", str(Path.home() / "JarvisWorkspace"))) / "bot_token.txt"):
            if p.exists():
                tok = p.read_text(encoding="utf-8", errors="ignore").strip()
                if tok:
                    return {
                        "Authorization": f"Bot {tok}",
                        "Content-Type": "application/json",
                        "User-Agent": "DiscordBot (https://jarvis.local, 1.0)",
                    }
        return None

    def _discord_all_channels(self, headers: dict, force_refresh: bool = False) -> list[dict]:
        cache = getattr(self, "_discord_channels_cache", None)
        if not force_refresh and cache and (time.time() - cache[0]) < 300.0:
            return cache[1]
        out = []
        r = requests.get("https://discord.com/api/v10/users/@me/guilds", headers=headers, timeout=5)
        if not r.ok:
            return cache[1] if cache else out
        for g in r.json():
            gid, gname = g["id"], g.get("name", "")
            cr = requests.get(f"https://discord.com/api/v10/guilds/{gid}/channels", headers=headers, timeout=5)
            if not cr.ok:
                continue
            for c in cr.json():
                if c.get("type") in (0, 5):  # text or announcement channel
                    out.append({"guild_id": gid, "guild_name": gname, "id": c["id"], "name": c.get("name", "")})
        self._discord_channels_cache = (time.time(), out)
        return out

    def _discord_find_channel(self, headers: dict, query: str):
        q = (query or "").strip().lstrip("#").lower()
        if not q:
            return None
        chans = self._discord_all_channels(headers)
        q_slug = q.replace(" ", "-")
        # 1. Exact ID or exact name
        for c in chans:
            if c["id"] == q or c["name"].lower() in (q, q_slug):
                return c
        # 2. Substring match
        for c in chans:
            if q in c["name"].lower() or q_slug in c["name"].lower():
                return c
        return None

    def tool_list_discord_channels(self) -> str:
        headers = self._discord_bot_headers()
        if not headers:
            return "Discord bot token not found (bot_token.txt in the Jarvis folder)."
        chans = self._discord_all_channels(headers)
        if not chans:
            return "Jarvis Discord Bot is not in any servers with text channels yet."
        lines = [f"- #{c['name']} (server: {c['guild_name']}, id: {c['id']})" for c in chans]
        return "Discord channels accessible by the Jarvis Bot App:\n" + "\n".join(lines)

    def tool_send_discord_message(self, recipient: str, message: str) -> str:
        from security import redact_sensitive
        recipient = (recipient or "").strip()
        message = redact_sensitive((message or "").strip(), for_discord=True)
        if not recipient or not message:
            return "Both recipient and message are required."

        # 1. Prefer sending directly via the Jarvis Discord Bot API (silent, instant, no UI focus issues)
        headers = self._discord_bot_headers()
        if headers:
            chan = self._discord_find_channel(headers, recipient)
            if chan:
                r = requests.post(
                    f"https://discord.com/api/v10/channels/{chan['id']}/messages",
                    headers=headers,
                    json={"content": message[:2000]},
                    timeout=10,
                )
                if r.ok:
                    return f"Sent as Jarvis Bot to #{chan['name']} ({chan['guild_name']}): {message}"
                return f"Discord Bot API error posting to #{chan['name']} ({r.status_code}): {r.text[:200]}"

            # Try matching a server member to send a Bot DM if recipient is not a channel
            q_member = recipient.lstrip("@").strip()
            if q_member:
                gr = requests.get("https://discord.com/api/v10/users/@me/guilds", headers=headers, timeout=10)
                if gr.ok:
                    for g in gr.json():
                        mr = requests.get(
                            f"https://discord.com/api/v10/guilds/{g['id']}/members/search",
                            headers=headers,
                            params={"query": q_member, "limit": 5},
                            timeout=10,
                        )
                        if mr.ok and mr.json():
                            uid = mr.json()[0]["user"]["id"]
                            uname = mr.json()[0]["user"].get("global_name") or mr.json()[0]["user"].get("username")
                            dm = requests.post(
                                "https://discord.com/api/v10/users/@me/channels",
                                headers=headers,
                                json={"recipient_id": uid},
                                timeout=10,
                            )
                            if dm.ok:
                                dmid = dm.json()["id"]
                                sr = requests.post(
                                    f"https://discord.com/api/v10/channels/{dmid}/messages",
                                    headers=headers,
                                    json={"content": message[:2000]},
                                    timeout=10,
                                )
                                if sr.ok:
                                    return f"Sent as Jarvis Bot DM to {uname}: {message}"

        # 2. Fallback: safe foreground-verified desktop Discord DM
        win, err = self._focus_discord_window()
        if err:
            return err
        hwnd = win._hWnd
        import ctypes
        user32 = ctypes.windll.user32

        prev_clip = ""
        try:
            prev_clip = pyperclip.paste()
        except Exception:
            pass

        query = recipient if recipient.startswith(("@", "#")) else f"@{recipient}"

        try:
            time.sleep(0.30)
            if user32.GetForegroundWindow() != hwnd:
                return "Discord lost focus before typing — aborted so I would not type into another app."
            pyautogui.press("escape")
            time.sleep(0.15)
            pyautogui.hotkey("ctrl", "k")
            time.sleep(0.45)

            pyperclip.copy(query)
            pyautogui.hotkey("ctrl", "v")
            time.sleep(0.85)
            pyautogui.press("enter")
            time.sleep(0.65)

            if user32.GetForegroundWindow() != hwnd:
                return "Discord lost focus before sending — aborted so I would not type into another app."
            pyperclip.copy(message)
            pyautogui.hotkey("ctrl", "v")
            time.sleep(0.20)
            pyautogui.press("enter")
            time.sleep(0.25)
        finally:
            try:
                pyperclip.copy(prev_clip)
            except Exception:
                pass

        return f"Sent private Discord DM to '{recipient}' (via Quick Switcher '{query}'): {message}"

    def tool_read_discord_messages(self, recipient: str = "", limit: int = 12) -> str:
        recipient = (recipient or "").strip()
        limit = max(1, min(int(limit or 12), 30))

        # 1. If a channel name/ID is given and matches a Bot channel, read directly via Discord Bot API
        headers = self._discord_bot_headers()
        if headers and recipient:
            chan = self._discord_find_channel(headers, recipient)
            if chan:
                r = requests.get(
                    f"https://discord.com/api/v10/channels/{chan['id']}/messages",
                    headers=headers,
                    params={"limit": limit},
                    timeout=10,
                )
                if r.ok:
                    msgs = list(reversed(r.json()))
                    lines = []
                    for m in msgs:
                        who = m.get("author", {}).get("global_name") or m.get("author", {}).get("username") or "?"
                        txt = (m.get("content") or "").strip()
                        if not txt and m.get("attachments"):
                            txt = "[attachment]"
                        lines.append(f"- {who}: {txt}")
                    return f"Channel: #{chan['name']} ({chan['guild_name']})\n" + ("\n".join(lines) if lines else "(no messages)")
                return f"Discord Bot API error reading #{chan['name']} ({r.status_code}): {r.text[:200]}"

        # 2. Fallback: read currently open Discord window silently via Windows UI Automation (no unsafe Ctrl+K)
        script = Path(r"the Jarvis install folder\discord_uia.ps1")
        try:
            r = subprocess.run(
                ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script), "-Limit", str(limit)],
                capture_output=True,
                text=True,
                timeout=15,
            )
            out = (r.stdout or "").strip()
            return out or (r.stderr or "No Discord messages found.").strip()
        except Exception as e:
            return f"Failed to read Discord messages: {e}"
