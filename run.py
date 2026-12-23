"""云杉商城 · 大促数据库实训台：启动入口。

用法：
    python run.py                  # 默认 0.0.0.0:8000
    python run.py --port 9000
"""
import argparse
import os
import sys


def main() -> None:
    parser = argparse.ArgumentParser(description="云杉商城 · 大促数据库实训台")
    parser.add_argument("--host", default=os.getenv("HOST", "0.0.0.0"))
    parser.add_argument("--port", type=int, default=int(os.getenv("PORT", "8000")))
    parser.add_argument("--reload", action="store_true", help="开发模式自动重载")
    args = parser.parse_args()

    try:
        import uvicorn
    except ImportError:
        print("缺少依赖，请先执行：pip install -r requirements.txt")
        sys.exit(1)

    print(f"启动实训台：http://127.0.0.1:{args.port}")
    print("首次启动会生成约 12 万订单 / 24 万订单明细的 SQLite 种子数据，大约需要 2~5 秒。")
    uvicorn.run(
        "app.main:app",
        host=args.host,
        port=args.port,
        reload=args.reload,
        log_level="info",
    )


if __name__ == "__main__":
    main()
