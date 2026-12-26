import json
import logging
import re
import shutil
import threading
from datetime import datetime
from pathlib import Path

from ollama_agent import OllamaAgent

log = logging.getLogger("jarvis")

SLEEPLAB_DIR = Path.home() / "JarvisWorkspace" / "SleepLab"
MANIFEST_PATH = SLEEPLAB_DIR / "manifest.json"
NOTES_DIR = Path(__file__).resolve().parent / "notes"
MIN_FREE_DISK_GB = 2.0  # Safety floor only so Windows never runs out of disk space


def load_manifest() -> list[dict]:
    SLEEPLAB_DIR.mkdir(parents=True, exist_ok=True)
    if not MANIFEST_PATH.exists():
        return []
    try:
        data = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except Exception:
        return []


def save_manifest(items: list[dict]) -> None:
    SLEEPLAB_DIR.mkdir(parents=True, exist_ok=True)
    MANIFEST_PATH.write_text(json.dumps(items, indent=2), encoding="utf-8")


def list_sleep_projects() -> str:
    items = load_manifest()
    if not items:
        return f"No Sleep Mode projects in {SLEEPLAB_DIR} yet."
    lines = [f"#{it['id']} [{it['folder']}] - {it['summary']}" for it in items]
    return "SleepLab projects:\n" + "\n".join(lines)


def delete_sleep_projects(selector: str) -> str:
    sel = (selector or "").strip().lower()
    if not sel:
        return "Specify project number(s) (e.g. '1', '2, 4', 'all') or folder name to delete."
    items = load_manifest()
    if not items:
        return "SleepLab is already empty."

    if sel in ("all", "everything", "all of them"):
        targets = list(items)
    else:
        nums = {int(n) for n in re.findall(r"\d+", sel)}
        targets = [
            it for it in items
            if it["id"] in nums or sel in it["folder"].lower() or sel in it["summary"].lower()
        ]

    if not targets:
        return f"No SleepLab project matched '{selector}'."

    deleted = []
    keep_ids = {it["id"] for it in items} - {t["id"] for t in targets}
    root = SLEEPLAB_DIR.resolve()
    for t in targets:
        target_dir = (SLEEPLAB_DIR / t["folder"]).resolve()
        try:
            target_dir.relative_to(root)
        except ValueError:
            continue
        if target_dir.exists() and target_dir.is_dir():
            shutil.rmtree(target_dir, ignore_errors=True)
        deleted.append(f"#{t['id']} ({t['folder']})")

    remaining = [it for it in items if it["id"] in keep_ids]
    save_manifest(remaining)
    return "Deleted from SleepLab: " + ", ".join(deleted)


def _read_recent_notes() -> str:
    if not NOTES_DIR.exists():
        return ""
    chunks = []
    for f in sorted(NOTES_DIR.glob("*.md"))[:4]:
        try:
            txt = f.read_text(encoding="utf-8", errors="ignore").strip()
            if txt:
                chunks.append(f"[{f.stem}]\n" + txt[-800:])
        except Exception:
            continue
    return "\n\n".join(chunks)[:2000]


class SleepCoder:
    def __init__(self, base_config: dict):
        self.base_config = base_config
        self._stop_event = threading.Event()
        self._thread = None
        self._running = False
        self.session_projects: list[dict] = []

    @property
    def is_running(self) -> bool:
        return self._running

    def start(self) -> None:
        if self._running:
            return
        self._stop_event.clear()
        self.session_projects = []
        self._running = True
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()
        log.info("Sleep Mode started: overnight autonomous coder running in %s", SLEEPLAB_DIR)

    def stop(self) -> tuple[str, list[dict]]:
        self._stop_event.set()
        self._running = False
        built = list(self.session_projects)
        return self.format_briefing(built), built

    def format_briefing(self, projects: list[dict]) -> str:
        if not projects:
            return (
                "Welcome back, sir. Sleep Mode is off — I didn't finish a full project before you woke me up, "
                "so SleepLab is clean."
            )
        plural = "s" if len(projects) != 1 else ""
        parts = [
            f"Welcome back, sir. Sleep Mode is off. While you were asleep, I coded {len(projects)} "
            f"project{plural} in SleepLab."
        ]
        for p in projects:
            parts.append(f"Number {p['id']}, {p['folder']}: {p['summary']}")
        parts.append("Just tell me which numbers to delete and which to keep.")
        return " ".join(parts)

    def _loop(self) -> None:
        while not self._stop_event.is_set():
            try:
                free_gb = shutil.disk_usage(SLEEPLAB_DIR.drive + "\\").free / (1024 ** 3)
                if free_gb < MIN_FREE_DISK_GB:
                    log.warning("Sleep Mode paused: free disk space %.2f GB < %.1f GB.", free_gb, MIN_FREE_DISK_GB)
                    break
            except Exception:
                pass
            try:
                self._build_one_project()
            except Exception as e:
                log.exception("Sleep Mode cycle error: %s", e)
            if self._stop_event.wait(timeout=45.0):
                break
        self._running = False
        log.info("Sleep Mode worker loop exited (built %d project(s)).", len(self.session_projects))

    def _build_one_project(self) -> None:
        if self._stop_event.is_set():
            return
        SLEEPLAB_DIR.mkdir(parents=True, exist_ok=True)
        manifest = load_manifest()
        next_id = max((int(it.get("id", 0)) for it in manifest), default=0) + 1
        existing_names = [it.get("folder", "") for it in manifest]
        notes = _read_recent_notes()

        cfg = dict(self.base_config)
        cfg["sleep_mode"] = True
        cfg["tts_enabled"] = False
        cfg["safety_mode"] = "smart_auto"
        cfg["max_agent_steps"] = 0
        agent = OllamaAgent(cfg)

        folder_prefix = f"{next_id:02d}_"
        prompt = (
            "[OVERNIGHT SLEEP MODE - AUTONOMOUS CODING SESSION]\n"
            "The owner is asleep. NEVER ask any questions or wait for input.\n"
            f"Build ONE cool, genuinely useful, self-contained mini-project inside a new folder under "
            f"{SLEEPLAB_DIR}/ named '{folder_prefix}<short_slug>' "
            f"(for example {folder_prefix}pomodoro_hud or {folder_prefix}file_organizer).\n"
            "Ideas the owner loves: real, cool, practical coding projects — PC/system utilities, automation scripts, "
            "developer/coding helpers, Stark-themed dashboards/CLI tools, file/media organizers, or ideas from their notes.\n"
            "STRICT RULE: NO GAMES (no Snake, no reflex games, no arcade/browser mini-games). Build real, useful software tools only.\n"
            f"Already built (do NOT duplicate these): {existing_names}\n"
            + (f"Owner's notes for inspiration:\n{notes}\n" if notes else "")
            + "Rules:\n"
            "1. Write clean, working code + a tiny README.md inside your new folder ONLY.\n"
            "2. If it's Python, run a quick non-GUI syntax/unit test via run_command (never launch GUI windows while the owner sleeps).\n"
            "3. Never touch files outside {SLEEPLAB_DIR}/.\n"
            "4. End your reply with EXACTLY two lines:\n"
            "FOLDER: <exact_folder_name>\n"
            "SUMMARY: <one short spoken sentence explaining what it does>"
        )

        # Auto-deny any last-resort destructive prompt while sleeping (zero questions!)
        reply = agent.run_turn(
            prompt,
            on_status=lambda s: log.info("[sleep] %s", s),
            on_tool_call=lambda n, a: log.info("[sleep ->] %s(%s)", n, json.dumps(a, ensure_ascii=False)[:140]),
            on_tool_result=lambda n, r: log.info("[sleep <- %s] %s", n, (r or "").splitlines()[0][:140] if r else ""),
            confirm_action=lambda _n, _a: False,
        )

        if self._stop_event.is_set():
            return

        m_folder = re.search(r"FOLDER:\s*([A-Za-z0-9_\-]+)", reply)
        m_summary = re.search(r"SUMMARY:\s*(.+)", reply)
        folder = m_folder.group(1).strip() if m_folder else ""
        if not folder or not (SLEEPLAB_DIR / folder).exists():
            cands = [d.name for d in SLEEPLAB_DIR.iterdir() if d.is_dir() and d.name.startswith(folder_prefix)]
            folder = cands[0] if cands else ""
        if not folder:
            log.warning("[sleep] Cycle finished without creating a folder under SleepLab.")
            return

        summary = m_summary.group(1).strip() if m_summary else reply.splitlines()[-1][:140]
        entry = {
            "id": next_id,
            "folder": folder,
            "summary": summary,
            "created_at": datetime.now().strftime("%Y-%m-%d %H:%M"),
        }
        manifest = load_manifest()
        manifest.append(entry)
        save_manifest(manifest)
        self.session_projects.append(entry)
        log.info("[sleep] Recorded project #%d: %s - %s", next_id, folder, summary)
