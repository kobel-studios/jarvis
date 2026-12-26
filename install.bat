@echo off
cd /d "%~dp0"
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
python download_voice.py
ollama pull qwen2.5:3b
ollama pull qwen2.5vl:3b
echo Done! Double-click Start_Jarvis.bat to launch J.A.R.V.I.S.
pause
