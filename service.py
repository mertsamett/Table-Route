"""Launch one service. Each invocation is an independent OS process."""
import argparse
import importlib
import logging
import os
from waitress import serve

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("name", choices=["gateway", "restaurant", "order", "delivery"])
    parser.add_argument("--port", type=int)
    args = parser.parse_args()
    defaults = {"gateway": 8080, "restaurant": 5101, "order": 5102, "delivery": 5103}
    port = args.port or int(os.environ.get("PORT", defaults[args.name]))
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    factory = importlib.import_module(f"services.{args.name}.app").create_app
    serve(factory(), host=os.environ.get("HOST", "127.0.0.1"), port=port, threads=8,
          max_request_body_size=450000, channel_timeout=30)
