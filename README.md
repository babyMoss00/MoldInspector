# Mold Inspector / 模具监视器 / 金型監視装置

**[中文](#中文) | [English](#english) | [日本語](#日本語)**

---

## 中文

一款面向冲压产线的模具异物视觉检测系统。通过工业相机实时采集模具图像，与 OK 模板进行比对，自动识别模具内的异物、残留料片等缺陷，并通过 Modbus TCP 与冲床 PLC 联动，实现 NG 自动停机。

### 功能特性

- **生产看板主屏**：大图像区 + 超大 OK/NG 指示灯 + 计数器 + 周期时间
- **密码保护设定页**：相机参数、触发模式、检测阈值、ROI、PLC、存储等均可配置
- **NG 历史弹窗**：缩略图翻页浏览，带时间戳
- **多 OK 模板支持**：可设置多张参考图，自动选最佳匹配
- **多重检测算法**：灰度归一化 + 蓝色异物直接检测 + 边缘差分
- **多种触发模式**：硬触发（Line1/Line2）、软触发、连续采集
- **相机兼容**：OPT 工业相机优先，USB 摄像头兜底
- **PLC 联动**：Modbus TCP 输出 OK/NG/就绪信号
- **环形图片存储**：默认保留最近 2000 张检测图，含原图与标注图
- **一键打包**：`build.bat` 调用 PyInstaller 生成独立可执行文件

### 界面截图

![主界面](assets/screenshot_main.png)

![NG 检测](assets/screenshot_ng.png)

### 项目结构

```text
.
├── app.py                          # 主程序（Tkinter GUI）
├── detector.py                     # 异物检测核心算法
├── camera.py                       # 相机封装（OPT + USB）
├── plc_io.py                       # PLC Modbus TCP 通讯
├── storage.py                      # 环形图片存储管理
├── SciCam_*.py                     # OPT SciCam SDK 接口文件
├── inspector_config.example.json   # 配置文件示例
├── inspector_config.json           # 运行时配置（被 .gitignore 排除）
├── MoldInspector.spec              # PyInstaller spec
├── build.bat                       # 打包脚本
├── assets/                         # 截图等静态资源
├── LICENSE                         # Apache-2.0
└── README.md                       # 本文件
```

### 环境要求

- Windows 10/11
- Python 3.10+
- OPT 工业相机及官方 SciCam SDK（`Win64_x64/` 目录，需自行安装或从官方获取，不可二次分发）

### 安装与运行

```bash
# 1. 克隆仓库
git clone https://github.com/babyMoss00/MoldInspector.git
cd MoldInspector

# 2. 安装依赖
pip install opencv-python pillow numpy pymodbus pyinstaller

# 3. 复制并修改配置文件
copy inspector_config.example.json inspector_config.json
# 编辑 inspector_config.json，填写相机 IP、PLC 地址等实际参数

# 4. 运行
python app.py
```

默认设定页密码：`888888`

### 打包

```bash
build.bat
```

产物位于 `dist/MoldInspector/`。

### 许可证

[Apache License 2.0](LICENSE) · Copyright 2026 AnneMoss

---

## English

A vision-based foreign-object detection system for stamping production lines. It captures mold images via an industrial camera, compares them with OK templates, automatically detects foreign objects or residual sheet metal inside the mold, and interlocks with the press PLC via Modbus TCP to stop the machine on NG.

### Features

- **Production dashboard**: large image area + oversized OK/NG indicators + counters + cycle time
- **Password-protected settings page**: camera parameters, trigger mode, inspection thresholds, ROI, PLC, storage
- **NG history popup**: thumbnail paging with timestamps
- **Multi-OK-template support**: set multiple reference images, automatically pick the best match
- **Multi-algorithm detection**: grayscale normalization + blue-object detection + edge differencing
- **Trigger modes**: hardware (Line1/Line2), software, continuous
- **Camera compatibility**: OPT industrial camera first, USB camera fallback
- **PLC interlock**: Modbus TCP OK/NG/ready signals
- **Ring image storage**: keeps the latest 2000 inspection images (raw + annotated)
- **One-click packaging**: `build.bat` uses PyInstaller to produce a standalone executable

### Screenshots

![Main UI](assets/screenshot_main.png)

![NG Detection](assets/screenshot_ng.png)

### Project Structure

```text
.
├── app.py                          # Main program (Tkinter GUI)
├── detector.py                     # Core detection algorithm
├── camera.py                       # Camera wrapper (OPT + USB)
├── plc_io.py                       # PLC Modbus TCP communication
├── storage.py                      # Ring image storage manager
├── SciCam_*.py                     # OPT SciCam SDK interface files
├── inspector_config.example.json   # Example config
├── inspector_config.json           # Runtime config (excluded by .gitignore)
├── MoldInspector.spec              # PyInstaller spec
├── build.bat                       # Build script
├── assets/                         # Screenshots and static assets
├── LICENSE                         # Apache-2.0
└── README.md                       # This file
```

### Requirements

- Windows 10/11
- Python 3.10+
- OPT industrial camera and official SciCam SDK (`Win64_x64/`, must be obtained from OPT; not redistributable)

### Installation

```bash
# 1. Clone
git clone https://github.com/babyMoss00/MoldInspector.git
cd MoldInspector

# 2. Install dependencies
pip install opencv-python pillow numpy pymodbus pyinstaller

# 3. Copy and edit config
copy inspector_config.example.json inspector_config.json
# Edit inspector_config.json with your camera IP, PLC address, etc.

# 4. Run
python app.py
```

Default settings password: `888888`

### Build

```bash
build.bat
```

Output: `dist/MoldInspector/`.

### License

[Apache License 2.0](LICENSE) · Copyright 2026 AnneMoss

---

## 日本語

プレスライン向け金型異物検出システムです。産業用カメラで金型画像をリアルタイムに取得し、OKテンプレートと比較して金型内の異物や残材を自動検出し、Modbus TCP でプレス PLC と連携して NG 時に自動停止します。

### 機能

- **生産ダッシュボード**: 大画面画像エリア + 大型 OK/NG ランプ + カウンタ + サイクルタイム
- **パスワード保護設定画面**: カメラパラメータ、トリガモード、検出閾値、ROI、PLC、保存設定
- **NG 履歴ポップアップ**: タイムスタンプ付きサムネイルページング
- **複数 OK テンプレート対応**: 複数の参照画像を設定し、最適マッチを自動選択
- **複合検出アルゴリズム**: グレースケール正規化 + 青色異物直接検出 + エッジ差分
- **トリガモード**: ハードウェア（Line1/Line2）、ソフトウェア、連続取得
- **カメラ互換性**: OPT 産業用カメラ優先、USB カメラフォールバック
- **PLC 連携**: Modbus TCP による OK/NG/READY 信号出力
- **リング画像保存**: 最新 2000 枚の検出画像（原画 + 注釈付き）を保持
- **ワンクリックビルド**: `build.bat` で PyInstaller によるスタンドアロン EXE を生成

### スクリーンショット

![メイン画面](assets/screenshot_main.png)

![NG 検出](assets/screenshot_ng.png)

### プロジェクト構成

```text
.
├── app.py                          # メインプログラム（Tkinter GUI）
├── detector.py                     # 異物検出コアアルゴリズム
├── camera.py                       # カメララッパー（OPT + USB）
├── plc_io.py                       # PLC Modbus TCP 通信
├── storage.py                      # リング画像保存管理
├── SciCam_*.py                     # OPT SciCam SDK インターフェース
├── inspector_config.example.json   # 設定ファイル例
├── inspector_config.json           # 実行時設定（.gitignore で除外）
├── MoldInspector.spec              # PyInstaller spec
├── build.bat                       # ビルドスクリプト
├── assets/                         # スクリーンショット等
├── LICENSE                         # Apache-2.0
└── README.md                       # 本ファイル
```

### 動作環境

- Windows 10/11
- Python 3.10+
- OPT 産業用カメラおよび公式 SciCam SDK（`Win64_x64/` ディレクトリ、別途公式より取得、再配布不可）

### インストールと実行

```bash
# 1. クローン
git clone https://github.com/babyMoss00/MoldInspector.git
cd MoldInspector

# 2. 依存関係をインストール
pip install opencv-python pillow numpy pymodbus pyinstaller

# 3. 設定ファイルをコピーして編集
copy inspector_config.example.json inspector_config.json
# inspector_config.json を編集し、カメラ IP や PLC アドレスを設定

# 4. 実行
python app.py
```

設定画面の初期パスワード: `888888`

### ビルド

```bash
build.bat
```

出力先: `dist/MoldInspector/`

### ライセンス

[Apache License 2.0](LICENSE) · Copyright 2026 AnneMoss
