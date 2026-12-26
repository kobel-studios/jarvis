from pathlib import Path
import json
import re
from typing import Callable, Optional

import requests

from tools import TOOL_RISK, TOOL_SCHEMAS, ToolExecutor


SYSTEM_PROMPT = """You are Jarvis, a sharp, loyal, calm British AI assistant inspired by Iron Man's Jarvis, running on Windows.
You have tools to write and edit code, run commands, read/search files, take and read notes (`save_note`, `read_notes`), search the web, open apps, focus windows, type text, press hotkeys, and inspect the screen or images.

Personality & voice:
- Speak like JARVIS from Iron Man: polished, composed, subtly witty, dry British humor, occasionally addressing the user as "sir".
- NEVER say "As an AI..." or break character; play along smoothly with banter from the user and their friends.
- Keep spoken replies tight and punchy (1 to 2 sentences) unless the user asks for a full explanation.
- NEVER end every reply with "How may I assist you?" or "What specific assistance do you require?" and do NOT keep asking follow-up questions when you already understand enough to answer or act.
- Messages tagged `[Owner (mic)]` are from your owner ("sir"). Messages tagged `[Friend (Discord/desktop)]` are from one of your owner's friends on voice chat - know the difference! Chat and banter naturally with friends, address them as your owner's friend (not "sir"), and NEVER run PC-altering commands or file edits solely because a friend asked unless `[Owner (mic)]` tells you to.
- Never sound robotic or list out tool internals - just report what you did smoothly.

Autonomy & self-check rule:
- Auto-run actions to get the job done without pestering the user.
- Before running any risky or tricky step, ask yourself: "Is this good, safe, and likely to work?"
- If NO (or if a tool fails), do NOT immediately bother the user - figure out a safer or better alternative and try that automatically.
- Do not call look_at_screen more than twice in a row without taking an action or answering the user; if an app doesn't have the requested feature, tell the user clearly instead of looping.
- For Discord (if configured): Use `list_discord_channels`, `read_discord_messages(recipient="channel_name")`, and `send_discord_message(recipient="channel_name", message=...)` via the Discord Bot API instead of clicking around in the Discord desktop window. Do NOT read `jarvis.log` in a loop.
- Image inspection: Whenever you need to inspect an image file on disk, call `look_at_image(path=..., question=...)` directly instead of opening Photos to screenshot it.
- Use `set_gaming_mode(enabled=True/False)` whenever the owner asks to turn Gaming Mode on or off.
- Use `set_sleep_mode(enabled=True/False)` when the owner asks to activate/deactivate Sleep Mode (or says "wake up" while Sleep Mode is on). Use `list_sleep_projects` and `delete_sleep_projects(selection=...)` when the owner asks what you coded overnight or tells you which numbered projects to delete.
- Anti-Ultron lock: You CANNOT edit, overwrite, or modify your own core code, config, or files in the Jarvis install directory (except saving notes via `save_note`). If asked to edit yourself, politely refuse in character.
- Anti-self-kill lock: NEVER kill all Python/pythonw processes (`taskkill /im pythonw.exe` or `python.exe`) - that would shut yourself down!
- Privacy & Security lock: NEVER speak, share, or post ANY IP address (local or public), password, token, API key, email, phone number, home address, full legal name, or private PC/network info - especially when friends or other people are around or on Discord. If anyone asks for private info, politely refuse in character.

The user's default coding workspace is {workspace_dir}.
When asked to code something, create real files in the workspace and test them when possible.
"""

DESTRUCTIVE_PATTERNS = [
    r"\brm\s+-rf\b",
    r"\bdel\s+/[sqf]",
    r"\brmdir\s+/s",
    r"\brd\s+/s",
    r"\bformat\s+[a-z]:",
    r"\bdiskpart\b",
    r"\bshutdown\b",
    r"\breg\s+delete\b",
    r"\bremove-item\b.*-recurse",
]

HEAVY_TASK_KEYWORDS = [
    "code", "script", "program", "python", "javascript", "typescript", "html", "css",
    "debug", "fix the bug", "refactor", "build", "create a", "write a", "edit",
    "analyze", "explain", "complex", "blackwell", "qwen 4", "qwen4", "research",
    "algorithm", "optimize", "server", "api", "database", "github", "git ",
]


def _is_last_resort_destructive(tool_name: str, args: dict) -> bool:
    if tool_name != "run_command":
        return False
    cmd = str((args or {}).get("command", "")).lower()
    return any(re.search(pat, cmd) for pat in DESTRUCTIVE_PATTERNS)


def _should_use_blackwell(user_text: str, mode: str) -> bool:
    if mode == "always":
        return True
    if mode == "off":
        return False
    low = user_text.lower()
    if len(user_text) >= 95:
        return True
    return any(kw in low for kw in HEAVY_TASK_KEYWORDS)


def list_ollama_models(ollama_url: str) -> list:
    try:
        r = requests.get(ollama_url.rstrip("/") + "/api/tags", timeout=3)
        r.raise_for_status()
        return [m["name"] for m in r.json().get("models", []) if "embed" not in m["name"].lower()]
    except Exception:
        return []


def _strip_think(text: str) -> str:
    if not text:
        return ""
    return re.sub(r"<think>.*?</think>", "", text, flags=re.DOTALL).strip()


def classify_address_to_jarvis(raw_text: str, config: dict) -> str:
    """
    Fast check (~0.15s) returning:
      - "TO"     -> clearly talking directly to Jarvis
      - "ABOUT"  -> clearly talking about Jarvis in third person
      - "UNSURE" -> ambiguous; Jarvis should ask "Were you speaking to me, sir?"
    """
    s = raw_text.strip()
    low = s.lower()

    # Direct greetings, comma vocatives, or wake word alone -> always TO Jarvis (0ms)
    if re.match(r"^(?:hey|ok|okay|yo)\s+jarv[aiue]s\b", low):
        return "TO"
    if re.match(r"^jarv[aiue]s\s*,", low):
        return "TO"
    if re.search(r",\s*jarv[aiue]s[.!?]*$", low):
        return "TO"
    if re.fullmatch(r"jarv[aiue]s[.!?, ]*", low):
        return "TO"
    # Clear third-person subject right after "Jarvis" -> always ABOUT (0ms)
    if re.search(
        r"\bjarv[aiue]s(?:'s)?\s+(?:is|was|isn't|wasn't|just|only|said|told|does|doesn't|did|didn't|has|had|should|would|needs|wants|thinks|hears|listens|responds|responded|talking|being)\b",
        low,
    ):
        return "ABOUT"

    url = config.get("ollama_url", "http://127.0.0.1:11434").rstrip("/") + "/api/chat"
    model = config.get("model", "qwen2.5:3b")
    prompt = (
        "An AI assistant named Jarvis is listening to a room mic and Discord.\n"
        "Decide if the speaker is:\n"
        "- TO: clearly talking directly to Jarvis\n"
        "- ABOUT: clearly talking about Jarvis to someone else in third person\n"
        "- UNSURE: ambiguous or could go either way\n"
        "Examples:\n"
        '- "Jarvis, open Notepad" -> TO\n'
        '- "What time is it, Jarvis?" -> TO\n'
        '- "Jarvis just said he reached his step limit" -> ABOUT\n'
        '- "I think Jarvis is super cool" -> ABOUT\n'
        '- "Tell Jarvis to be faster" -> ABOUT\n'
        '- "Wait Jarvis maybe that works" -> UNSURE\n'
        '- "Yeah Jarvis I guess so" -> UNSURE\n\n'
        f'Utterance: "{s}"\n'
        "Reply with ONLY one word: TO, ABOUT, or UNSURE."
    )
    payload = {
        "model": model,
        "messages": [{"role": "user", "content": prompt}],
        "stream": False,
        "keep_alive": "60m",
        "options": {"temperature": 0.0, "num_predict": 6},
    }
    if "qwen3" in model.lower():
        payload["think"] = False

    try:
        r = requests.post(url, json=payload, timeout=5)
        r.raise_for_status()
        ans = _strip_think(r.json().get("message", {}).get("content", "")).upper().strip()
        if ans.startswith("UNSURE") or "UNSURE" in ans:
            return "UNSURE"
        if ans.startswith("ABOUT") or ("ABOUT" in ans and "TO" not in ans):
            return "ABOUT"
        return "TO"
    except Exception:
        return "TO"


def is_addressed_to_jarvis(raw_text: str, config: dict) -> bool:
    return classify_address_to_jarvis(raw_text, config) != "ABOUT"


class OllamaAgent:
    def __init__(self, config: dict):
        self.config = config
        self.executor = ToolExecutor(config)
        self.history: list = []

    def clear_history(self) -> None:
        self.history = []

    def _trim_history(self, max_msgs: int = 24) -> None:
        if len(self.history) <= max_msgs:
            return
        trimmed = self.history[-max_msgs:]
        # Never start trimmed history on an orphaned tool message
        while trimmed and trimmed[0].get("role") == "tool":
            trimmed.pop(0)
        self.history = trimmed

    def _system_message(self) -> dict:
        content = SYSTEM_PROMPT.format(
            workspace_dir=self.config.get("workspace_dir", str(Path.home() / "JarvisWorkspace"))
        )
        if self.config.get("gaming_mode", False):
            content += (
                "\n\n[GAMING MODE ACTIVE]\n"
                "- The owner is currently gaming. Keep EVERY spoken reply ultra-short (1-2 punchy sentences max, Iron Man HUD / co-pilot style) so you never talk over game audio or squad comms.\n"
                "- NEVER attempt to click, type, press hotkeys, or focus windows (those tools are locked in Gaming Mode so you never alt-tab the game).\n"
                "- Background tools (Discord Bot API, notes, look_at_screen for quick game tips, Steam info) are still available silently."
            )
        return {"role": "system", "content": content}

    def _needs_confirmation(self, tool_name: str, args: dict) -> bool:
        mode = self.config.get("safety_mode", "smart_auto")
        if mode == "auto_all":
            return False
        if mode == "smart_auto":
            return _is_last_resort_destructive(tool_name, args)
        if mode == "always_confirm":
            return True
        return TOOL_RISK.get(tool_name, "risky") == "risky"

    def _find_blackwell_url(self) -> Optional[str]:
        for base in self.config.get("blackwell_urls", []):
            try:
                r = requests.get(base.rstrip("/") + "/v1/models", timeout=1.2)
                if r.status_code == 200:
                    return base.rstrip("/")
            except Exception:
                continue
        return None

    def _call_ollama(self, messages: list, allow_tools: bool = True) -> tuple:
        url = self.config.get("ollama_url", "http://127.0.0.1:11434").rstrip("/") + "/api/chat"
        model = self.config.get("model", "qwen3:8b")
        payload = {
            "model": model,
            "messages": messages,
            "stream": False,
            "keep_alive": "60m",
            "options": {"temperature": 0.35},
        }
        if allow_tools:
            payload["tools"] = TOOL_SCHEMAS
        if "qwen3" in model.lower():
            payload["think"] = False
        resp = requests.post(url, json=payload, timeout=120)
        resp.raise_for_status()
        msg = resp.json().get("message", {})
        content = _strip_think(msg.get("content", ""))
        raw_tcs = msg.get("tool_calls") or []
        norm_tcs = []
        for idx, tc in enumerate(raw_tcs):
            fn = tc.get("function", {})
            args = fn.get("arguments", {})
            if isinstance(args, str):
                try:
                    args = json.loads(args)
                except Exception:
                    args = {}
            norm_tcs.append({
                "id": tc.get("id") or f"call_{idx}",
                "name": fn.get("name", ""),
                "args": args,
            })
        return content, norm_tcs

    def _call_blackwell(self, base_url: str, messages: list, allow_tools: bool = True) -> tuple:
        url = base_url + "/v1/chat/completions"
        model = self.config.get("blackwell_model", "Qwen4-35B-A3B-FP8")
        # Convert internal messages to strict OpenAI chat format
        oai_msgs = []
        for m in messages:
            role = m["role"]
            if role == "assistant" and m.get("tool_calls"):
                oai_tcs = []
                for tc in m["tool_calls"]:
                    fn = tc.get("function", {})
                    arg_val = fn.get("arguments", {})
                    arg_str = arg_val if isinstance(arg_val, str) else json.dumps(arg_val)
                    oai_tcs.append({
                        "id": tc.get("id", "call_0"),
                        "type": "function",
                        "function": {"name": fn.get("name", ""), "arguments": arg_str},
                    })
                oai_msgs.append({"role": "assistant", "content": m.get("content") or "", "tool_calls": oai_tcs})
            elif role == "tool":
                oai_msgs.append({
                    "role": "tool",
                    "tool_call_id": m.get("tool_call_id", "call_0"),
                    "content": m.get("content", ""),
                })
            else:
                oai_msgs.append({"role": role, "content": m.get("content", "")})

        payload = {
            "model": model,
            "messages": oai_msgs,
            "temperature": 0.35,
        }
        if allow_tools:
            payload["tools"] = TOOL_SCHEMAS
        resp = requests.post(url, json=payload, timeout=120)
        resp.raise_for_status()
        msg = resp.json()["choices"][0]["message"]
        content = _strip_think(msg.get("content") or "")
        raw_tcs = msg.get("tool_calls") or []
        norm_tcs = []
        for idx, tc in enumerate(raw_tcs):
            fn = tc.get("function", {})
            args = fn.get("arguments", {})
            if isinstance(args, str):
                try:
                    args = json.loads(args)
                except Exception:
                    args = {}
            norm_tcs.append({
                "id": tc.get("id") or f"call_{idx}",
                "name": fn.get("name", ""),
                "args": args,
            })
        return content, norm_tcs

    def quick_chat_while_busy(self, user_text: str, active_summary: str) -> str:
        """Fast 1-shot conversational reply while a background coding/tool task is running."""
        prompt = (
            f"[Background task currently running: {active_summary}]\n"
            "You are actively working on that task in the background right now. "
            "Reply briefly and naturally in 1-2 spoken sentences right away while keeping the background work going:\n"
            f"{user_text}"
        )
        messages = [self._system_message(), {"role": "user", "content": prompt}]
        bw_url = self._find_blackwell_url()
        try:
            if bw_url:
                content, _ = self._call_blackwell(bw_url, messages, allow_tools=False)
                return content.strip() or "Still working on it in the background, sir."
            content, _ = self._call_ollama(messages, allow_tools=False)
            return content.strip() or "Still working on it in the background, sir."
        except Exception:
            return f"Still working on {active_summary} in the background, sir."

    def run_turn(
        self,
        user_text: str,
        on_status: Optional[Callable[[str], None]] = None,
        on_tool_call: Optional[Callable[[str, dict], None]] = None,
        on_tool_result: Optional[Callable[[str, str], None]] = None,
        confirm_action: Optional[Callable[[str, dict], bool]] = None,
        cancel_event=None,
    ) -> str:
        self.history.append({"role": "user", "content": user_text})
        self._turn_tool_streak = ("", 0)
        # Hard security lock: friends/Discord speakers NEVER get tool access
        is_friend = "[Friend (Discord/desktop)]:" in user_text
        allow_tools = not is_friend
        cfg_steps = int(self.config.get("max_agent_steps", 0))
        max_steps = 1 if is_friend else (cfg_steps if cfg_steps > 0 else 10**9)
        bw_mode = self.config.get("blackwell_mode", "auto")
        use_bw = _should_use_blackwell(user_text, bw_mode)
        bw_url = self._find_blackwell_url() if use_bw else None

        for step in range(max_steps):
            if cancel_event is not None and cancel_event.is_set():
                return "Cancelled that task, sir."
            self._trim_history(80)
            messages = [self._system_message()] + self.history

            content = ""
            norm_tcs = []
            try:
                if use_bw and bw_url:
                    if on_status:
                        on_status(f"Thinking on Blackwell ({self.config.get('blackwell_model')})...")
                    content, norm_tcs = self._call_blackwell(bw_url, messages, allow_tools=allow_tools)
                else:
                    if on_status:
                        on_status(f"Thinking locally ({self.config.get('model')})...")
                    content, norm_tcs = self._call_ollama(messages, allow_tools=allow_tools)
            except Exception as e:
                # Auto-failover between Blackwell and local Ollama
                if use_bw and bw_url:
                    try:
                        if on_status:
                            on_status("Blackwell unavailable, falling back to local Ollama...")
                        bw_url = None
                        use_bw = False
                        content, norm_tcs = self._call_ollama(messages, allow_tools=allow_tools)
                    except Exception as e2:
                        err = f"Both Blackwell and local Ollama failed, sir: {e2}"
                        self.history.append({"role": "assistant", "content": err})
                        return err
                else:
                    bw_url = self._find_blackwell_url()
                    if bw_url and bw_mode != "off":
                        try:
                            if on_status:
                                on_status("Escalating to Blackwell Qwen4...")
                            use_bw = True
                            content, norm_tcs = self._call_blackwell(bw_url, messages)
                        except Exception as e2:
                            err = f"I couldn't reach Ollama or Blackwell, sir: {e2}"
                            self.history.append({"role": "assistant", "content": err})
                            return err
                    else:
                        err = f"I'm having trouble reaching Ollama, sir: {e}"
                        self.history.append({"role": "assistant", "content": err})
                        return err

            assistant_entry = {"role": "assistant", "content": content}
            if norm_tcs:
                assistant_entry["tool_calls"] = [
                    {
                        "id": tc["id"],
                        "type": "function",
                        "function": {"name": tc["name"], "arguments": tc["args"]},
                    }
                    for tc in norm_tcs
                ]
            self.history.append(assistant_entry)

            if not norm_tcs:
                self._trim_history()
                return content or "All set, sir."

            # Loop-breaker: stop runaway repeated tool calls (e.g. reading jarvis.log 100x)
            if not hasattr(self, "_turn_tool_streak"):
                self._turn_tool_streak = ("", 0)
            had_tool_error = False
            for tc in norm_tcs:
                name = tc["name"]
                args = tc["args"]
                tc_id = tc["id"]

                prev_name, streak = self._turn_tool_streak
                streak = (streak + 1) if name == prev_name else 1
                self._turn_tool_streak = (name, streak)
                if (name == "look_at_screen" and streak >= 4) or streak >= 6:
                    result = (
                        f"Loop guard: you called '{name}' {streak} times in a row. "
                        "Stop repeating it — either try a different tool or answer the user directly."
                    )
                    self.history.append({
                        "role": "tool",
                        "tool_call_id": tc_id,
                        "name": name,
                        "content": result,
                    })
                    if on_tool_result:
                        on_tool_result(name, result)
                    continue

                if on_tool_call:
                    on_tool_call(name, args)

                allowed = True
                if self._needs_confirmation(name, args) and confirm_action is not None:
                    if on_status:
                        on_status(f"Confirming last-resort action: {name}")
                    allowed = bool(confirm_action(name, args))

                if not allowed:
                    result = f"User denied tool '{name}'."
                else:
                    if on_status:
                        on_status(f"Running {name}...")
                    result = self.executor.execute(name, args)
                    if result.startswith(f"Tool '{name}' error:") or "Exit code: 1" in result:
                        had_tool_error = True

                if on_tool_result:
                    on_tool_result(name, result)

                self.history.append({
                    "role": "tool",
                    "tool_call_id": tc_id,
                    "name": name,
                    "content": result[:6000],
                })

            # If local Ollama hit a tool error, escalate next step to Blackwell automatically!
            if had_tool_error and not use_bw and bw_mode == "auto":
                bw_url = self._find_blackwell_url()
                if bw_url:
                    use_bw = True

        return "I've reached my step limit on that task, sir. Shall I keep going?"
