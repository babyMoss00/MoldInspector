"""
准备 GitHub Release 用的纯净运行包。
功能：
  1. 复制 dist/MoldInspector 到 release/MoldInspector-v4.0
  2. 用 inspector_config.example.json 替换运行时配置，清除敏感信息
  3. 删除运行时产生的空目录（DrvLog、inspection_images、log、System、SystemLog）
  4. 打包为 MoldInspector-v4.0-windows.zip
"""
import shutil
import os
from datetime import datetime

PROJECT_ROOT = os.path.dirname(os.path.abspath(__file__))
SRC_DIST = os.path.join(PROJECT_ROOT, "dist", "MoldInspector")
VERSION = "v4.0"
RELEASE_DIR = os.path.join(PROJECT_ROOT, "release", f"MoldInspector-{VERSION}")
ZIP_PATH = os.path.join(PROJECT_ROOT, "release", f"MoldInspector-{VERSION}-windows")

if not os.path.exists(SRC_DIST):
    print(f"[ERROR] 找不到打包目录: {SRC_DIST}")
    print("请先运行 build.bat 生成 exe。")
    exit(1)

# 清理旧的 release 目录
if os.path.exists(RELEASE_DIR):
    shutil.rmtree(RELEASE_DIR)
if os.path.exists(ZIP_PATH + ".zip"):
    os.remove(ZIP_PATH + ".zip")

print(f"[1/4] 复制 {SRC_DIST} -> {RELEASE_DIR}")
shutil.copytree(SRC_DIST, RELEASE_DIR)

print("[2/4] 替换 inspector_config.json 为示例配置（清除敏感信息）")
src_config = os.path.join(PROJECT_ROOT, "inspector_config.example.json")
dst_config = os.path.join(RELEASE_DIR, "inspector_config.json")
shutil.copy(src_config, dst_config)

print("[3/4] 清理运行时空目录")
runtime_dirs = ["DrvLog", "inspection_images", "log", "System", "SystemLog"]
for name in runtime_dirs:
    path = os.path.join(RELEASE_DIR, name)
    if os.path.exists(path):
        shutil.rmtree(path)
        print(f"  已删除: {name}")

print("[4/4] 打包为 zip")
shutil.make_archive(ZIP_PATH, "zip", root_dir=os.path.dirname(RELEASE_DIR), base_dir=os.path.basename(RELEASE_DIR))

zip_file = ZIP_PATH + ".zip"
size_mb = os.path.getsize(zip_file) / 1024 / 1024
print(f"\n[SUCCESS] 发布包已生成: {zip_file}")
print(f"          大小: {size_mb:.2f} MB")
print(f"\n下一步：把该 zip 文件上传到 GitHub Releases。")
