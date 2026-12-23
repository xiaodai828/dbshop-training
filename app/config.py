import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
WEB_DIR = BASE_DIR / "web"
DATA_DIR = BASE_DIR / "data"


def _load_dotenv() -> None:
    env_path = BASE_DIR / ".env"
    if not env_path.exists():
        return
    for raw in env_path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value


_load_dotenv()

DATA_DIR.mkdir(parents=True, exist_ok=True)

TRAINING_DB = Path(os.getenv("TRAINING_DB", str(DATA_DIR / "training.db")))
STATE_DB = Path(os.getenv("STATE_DB", str(DATA_DIR / "app_state.db")))

# 兼容 OpenAI Chat Completions 协议的大模型配置；留空时使用本地规则评审。
LLM_API_KEY = os.getenv("LLM_API_KEY", "").strip()
LLM_BASE_URL = os.getenv("LLM_BASE_URL", "https://api.openai.com/v1").rstrip("/")
LLM_MODEL = os.getenv("LLM_MODEL", "gpt-4o-mini").strip()
LLM_TIMEOUT = float(os.getenv("LLM_TIMEOUT", "25"))

# 企业场景中的固定评测参数
BENCH_INITIAL_STOCK = 40
BENCH_TOTAL_REQUESTS = 200
BENCH_WORKERS = 32
BENCH_BUSY_TIMEOUT_MS = 25
