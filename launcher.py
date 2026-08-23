"""黑客松 · 记忆回响 一键启动器。

双击「启动黑客松工具.bat」即可进入本菜单。
自动检查依赖与模拟数据，无需手动执行命令。
"""

from __future__ import annotations

import subprocess
import sys
import threading
import time
import webbrowser
from pathlib import Path

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

ROOT = Path(__file__).resolve().parent
PY = sys.executable

REQUIRED_DATA = ("orders.json", "products.json", "policies.json", "customers.json")

BANNER = r"""
 ╔══════════════════════════════════════════════╗
 ║     记忆回响 · 电商客服 Agent 启动器          ║
 ╚══════════════════════════════════════════════╝
"""

OPTIONS = [
    ("1", "启动客服工作台（网页界面，浏览器自动打开）"),
    ("2", "运行三幕演示（命令行）"),
    ("3", "运行评测（5 轮 + 对照实验）"),
    ("4", "生成/刷新模拟数据"),
    ("5", "在线连通性测试"),
    ("6", "运行回归测试（pytest）"),
    ("0", "退出"),
]


def check_env() -> bool:
    """检查运行环境；返回 False 表示存在未解决的阻塞问题。"""
    ok = True
    if sys.version_info < (3, 10):
        print("警告：建议使用 Python 3.10+（当前 {}.{}）".format(*sys.version_info[:2]))
    missing_pkgs = []
    for mod in ("streamlit", "pandas", "numpy", "dotenv"):
        try:
            __import__(mod)
        except ImportError:
            missing_pkgs.append(mod)
    if missing_pkgs:
        print(f"缺少依赖 {', '.join(missing_pkgs)}，正在安装（需要联网，请稍候）……")
        # 必须检查返回码：pip 失败时不能继续打印"安装完成"
        proc = subprocess.run([PY, "-m", "pip", "install", "-r", str(ROOT / "requirements.txt")])
        if proc.returncode != 0:
            print("\n依赖安装失败（pip 退出码 %s）。请手动执行：" % proc.returncode)
            print(f"  {PY} -m pip install -r requirements.txt")
            ok = False
        else:
            print("依赖安装完成。")
    missing = [n for n in REQUIRED_DATA if not (ROOT / "data" / n).exists()]
    if missing:
        print("检测到模拟数据缺失，正在生成……")
        proc = subprocess.run([PY, str(ROOT / "scripts" / "seed_data.py")])
        if proc.returncode != 0:
            print("模拟数据生成失败，请手动执行：python scripts/seed_data.py")
            ok = False
    return ok


def run(name: str, args: list[str]) -> None:
    print(f"\n>>> {name}")
    subprocess.run([PY] + args, cwd=str(ROOT))
    input("\n按回车返回菜单……")


def start_workbench() -> None:
    print(">>> 启动客服工作台（将在浏览器中打开 http://localhost:8501）")

    def _open_browser() -> None:
        time.sleep(3)
        webbrowser.open("http://localhost:8501")

    threading.Thread(target=_open_browser, daemon=True).start()
    subprocess.run([PY, "-m", "streamlit", "run", "app/ui.py", "--server.headless", "true"], cwd=str(ROOT))


def main() -> None:
    if not check_env():
        print("\n环境未就绪，上面的问题解决后再重新启动。")
        input("按回车退出……")
        return
    print(BANNER)
    while True:
        try:
            print("请选择功能：")
            for key, label in OPTIONS:
                print(f"  [{key}] {label}")
            choice = input("输入序号回车：").strip()
        except (EOFError, KeyboardInterrupt):
            print("\n再见！")
            break
        if choice == "1":
            start_workbench()
            input("\n工作台已退出，按回车返回菜单……")
        elif choice == "2":
            run("三幕演示", ["scripts/demo.py"])
        elif choice == "3":
            run("评测", ["scripts/evaluate.py"])
        elif choice == "4":
            run("生成模拟数据", ["scripts/seed_data.py"])
        elif choice == "5":
            run("在线连通性测试", ["scripts/test_online.py"])
        elif choice == "6":
            run("回归测试", ["-m", "pytest", "tests/", "-q"])
        elif choice == "0":
            print("再见！")
            break
        else:
            print("无效输入，请重新选择。\n")


if __name__ == "__main__":
    main()
