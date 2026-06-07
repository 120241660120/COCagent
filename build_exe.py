"""打包为独立 exe（需先安装 pyinstaller: pip install pyinstaller）

用法:
  python build_exe.py

生成 dist/COC守秘人助手.exe，可直接发给未安装 Python 的用户。
"""
import os
import shutil
import subprocess
import sys

PROJECT_DIR = os.path.dirname(os.path.abspath(__file__))


def build():
    # 入口脚本
    entry = os.path.join(PROJECT_DIR, "app.py")
    icon = os.path.join(PROJECT_DIR, "static", "favicon.ico")

    # 需要打包的数据目录
    add_data = [
        ("templates", "templates"),
        ("static", "static"),
        ("configs", "configs"),
        ("data/occupations.json", "data"),
    ]

    cmd = [
        sys.executable, "-m", "PyInstaller",
        "--onedir",
        "--name", "COC守秘人助手",
        "--console",  # 方便看到启动信息和日志
        "--clean",
        "--noconfirm",
    ]

    for src, dst in add_data:
        cmd += ["--add-data", f"{os.path.join(PROJECT_DIR, src)}{os.pathsep}{dst}"]

    # 隐藏导入（这些包不会被自动检测）
    hidden = [
        "langchain", "langgraph", "chromadb",
        "sentence_transformers", "jieba", "rank_bm25",
        "langchain_chroma", "langchain_huggingface",
        "langchain_openai", "pypdf", "dotenv",
    ]
    for m in hidden:
        cmd += ["--hidden-import", m]

    cmd.append(entry)

    print("开始打包...")
    subprocess.run(cmd, check=True)

    # 额外目录
    dist_dir = os.path.join(PROJECT_DIR, "dist", "COC守秘人助手")
    os.makedirs(os.path.join(dist_dir, "knowledge"), exist_ok=True)
    os.makedirs(os.path.join(dist_dir, "data"), exist_ok=True)
    os.makedirs(os.path.join(dist_dir, "chroma_db"), exist_ok=True)
    os.makedirs(os.path.join(dist_dir, "logs"), exist_ok=True)

    # 复制 .env.example
    shutil.copy(
        os.path.join(PROJECT_DIR, ".env.example"),
        os.path.join(dist_dir, ".env.example"),
    )

    print(f"\n打包完成: {dist_dir}")
    print("发给他整个 dist/COC守秘人助手 文件夹即可。")
    print("他需要:")
    print("  1. 将 .env.example 重命名为 .env，填入 API Key")
    print("  2. 将规则书 PDF 放入 knowledge/ 目录")
    print("  3. 双击 COC守秘人助手.exe")


if __name__ == "__main__":
    build()
