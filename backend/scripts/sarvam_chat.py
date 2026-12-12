"""One Sarvam chat completion call. Reads SARVAM_API_KEY from the environment (or the repo's .env).

Run from backend/:  python scripts/sarvam_chat.py
"""
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import app.config  # noqa: E402,F401  (loads .env into the environment)
from sarvamai import SarvamAI  # noqa: E402

key = os.environ.get("SARVAM_API_KEY")
if not key:
    sys.exit("SARVAM_API_KEY is not set. Paste your key into .env and run again.")

client = SarvamAI(api_subscription_key=key)
resp = client.chat.completions(
    model="sarvam-105b-conversations",
    messages=[{"role": "user", "content": "Say hello in Telugu and English, in one short line."}],
)
print(resp.choices[0].message.content)
