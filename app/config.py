from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
APP_DIR = ROOT_DIR / "app"
WEB_DIR = ROOT_DIR / "web"
DATA_DIR = ROOT_DIR / "data"
EXPORTS_DIR = DATA_DIR / "exports"
CACHE_DIR = DATA_DIR / "cache"
PROFILE_PATH = ROOT_DIR / "engreader_profile.json"
LEGACY_STATE_PATH = DATA_DIR / "reader_state.json"

DATA_DIR.mkdir(parents=True, exist_ok=True)
EXPORTS_DIR.mkdir(parents=True, exist_ok=True)
CACHE_DIR.mkdir(parents=True, exist_ok=True)

IGNORED_DIRS = {".venv", "venv", "node_modules", ".git", "app", "web", "data", "__pycache__"}

UA_SUFFIXES = ("_UA", "_ua", "_UK", "_uk", ".ua", ".uk", "-UA", "-ua", " UA", " ua")
