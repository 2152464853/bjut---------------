# coding = utf-8
import os
from pathlib import Path
from dotenv import load_dotenv
from bjutNet import bjutNet


if __name__ == "__main__":
    project_dir = Path(__file__).resolve().parent.parent
    load_dotenv(project_dir / ".env", override=True)
    account = os.environ.get("CAMPUS_ACCOUNT")
    password = os.environ.get("CAMPUS_PASSWORD")
    if not account or not password:
        raise SystemExit("请先设置 CAMPUS_ACCOUNT 和 CAMPUS_PASSWORD 环境变量。")

    net = bjutNet(account, password)
    print(net.login_ipv4())

