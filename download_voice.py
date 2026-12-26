from pathlib import Path
import requests
VOICES_DIR = Path(__file__).resolve().parent / "voices"
VOICES_DIR.mkdir(parents=True, exist_ok=True)
BASE = "https://huggingface.co/jgkawell/jarvis/resolve/main/en/en_GB/jarvis/high"
for fn in ("en_GB-jarvis-high.onnx", "en_GB-jarvis-high.onnx.json"):
    out = VOICES_DIR / fn
    if out.exists() and out.stat().st_size > 100:
        print("Already downloaded:", out); continue
    print("Downloading", fn)
    with requests.get(f"{BASE}/{fn}", stream=True, timeout=120) as r:
        r.raise_for_status()
        with open(out, "wb") as f:
            for chunk in r.iter_content(262144):
                if chunk: f.write(chunk)
    print("Saved", out)
