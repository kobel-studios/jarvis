import re
from pathlib import Path

_IPV4_RE = re.compile(r"\b(?:(?:25[0-5]|2[0-4]\d|1\d\d|[1-9]?\d)\.){3}(?:25[0-5]|2[0-4]\d|1\d\d|[1-9]?\d)\b")
_IPV6_RE = re.compile(r"\b(?:[0-9a-fA-F]{1,4}:){3,7}[0-9a-fA-F]{1,4}\b")
_DISCORD_TOKEN_RE = re.compile(r"\b[A-Za-z0-9_-]{20,}\.[A-Za-z0-9_-]{6}\.[A-Za-z0-9_-]{20,}\b")
_SECRET_KEY_RE = re.compile(r"\b(?:sk-[A-Za-z0-9_-]{16,}|ghp_[A-Za-z0-9]{20,}|AIza[0-9A-Za-z_-]{20,}|xox[baprs]-[0-9A-Za-z-]{10,})\b")
_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
_PHONE_RE = re.compile(r"\b(?:\+?1[-.\s]?)?\(?\d{3}\)?[-.\s]?\d{3}[-.\s]?\d{4}\b")

_SENSITIVE_NAMES = {
    "bot_token.txt", ".env", ".env.local", "id_rsa", "id_ed25519",
    "credentials", "credentials.json", "login data", "cookies", "local state",
}
_SENSITIVE_PARTS = {".ssh", ".aws", ".gnupg", "credential"}
_SENSITIVE_EXTS = {".pem", ".key", ".pfx", ".p12"}

_BLOCKED_CMD_PATTERNS = (
    "ipconfig", "ifconfig", "get-netipaddress", "get-netipconfiguration",
    "whatismyip", "ifconfig.me", "icanhazip", "ipify", "checkip",
    "myexternalip", "ident.me", "bot_token.txt", ".ssh", ".aws",
)


def redact_sensitive(text: str, for_discord: bool = False) -> str:
    if not text:
        return text
    out = _DISCORD_TOKEN_RE.sub("[redacted token]", text)
    out = _SECRET_KEY_RE.sub("[redacted key]", out)
    out = _IPV4_RE.sub("[redacted IP]", out)
    out = _IPV6_RE.sub("[redacted IP]", out)
    if for_discord:
        out = _EMAIL_RE.sub("[redacted email]", out)
        out = _PHONE_RE.sub("[redacted phone]", out)
    return out


def is_sensitive_path(p: Path) -> bool:
    name = p.name.lower()
    if name in _SENSITIVE_NAMES or p.suffix.lower() in _SENSITIVE_EXTS:
        return True
    parts = {part.lower() for part in p.parts}
    return any(sp in part for part in parts for sp in _SENSITIVE_PARTS)


def is_ip_or_secret_command(command: str) -> bool:
    low = (command or "").lower()
    return any(pat in low for pat in _BLOCKED_CMD_PATTERNS)
