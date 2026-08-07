# 模具监视器 (Mold Inspector)

一款面向冲压产线的模具异物视觉检测系统。通过工业相机实时采集模具图像，与 OK 模板进行比对，自动识别模具内的异物、残留料片等缺陷，并通过 Modbus TCP 与冲床 PLC 联动，实现 NG 自动停机。

## 功能特性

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

## 项目结构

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
├── LICENSE                         # Apache-2.0
└── README.md                       # 本文件
```

## 环境要求

- Windows 10/11
- Python 3.10+
- OPT 工业相机及官方 SciCam SDK（`Win64_x64/` 目录，需自行安装或从官方获取，不可二次分发）

## 安装与运行

1. 克隆仓库：

   ```bash
   git clone https://github.com/<你的用户名>/MoldInspector.git
   cd MoldInspector
   ```

2. 安装 Python 依赖：

   ```bash
   pip install opencv-python pillow numpy pymodbus pyinstaller
   ```

3. 复制并修改配置文件：

   ```bash
   copy inspector_config.example.json inspector_config.json
   # 编辑 inspector_config.json，填写相机 IP、PLC 地址等实际参数
   ```

4. 运行程序：

   ```bash
   python app.py
   ```

   默认设定页密码：`888888`

## 打包为可执行文件

双击运行或在命令行执行：

```bash
build.bat
```

打包产物位于 `dist/MoldInspector/` 目录。

## 配置说明

主要配置项见 `inspector_config.example.json`：

| 配置项 | 说明 |
| --- | --- |
| `camera_ip` | OPT 相机 IP，如 `169.254.x.x` |
| `trigger_mode` | `hardware` / `software` / `continuous` |
| `exposure_time` | 曝光时间（ms） |
| `plc_enabled` | 是否启用 PLC 联动 |
| `plc_ip` / `plc_port` | PLC 地址与 Modbus TCP 端口 |
| `min_area` / `max_area` | 异物面积过滤范围 |
| `diff_threshold` | 差分阈值 |
| `roi_y1` / `roi_y2` / `roi_x1` / `roi_x2` | 检测 ROI（相对坐标 0~1） |

## 注意事项

- `inspector_config.json` 包含本地 IP、密码等敏感信息，已加入 `.gitignore`，请勿上传到公共仓库。
- `Win64_x64/` 目录下的 SDK 二进制文件、`.dll`、`.cti` 等受官方许可协议约束，同样已加入 `.gitignore`。
- 运行时产生的 `inspection_images/`、`SystemLog/`、`DrvLog/`、`System/` 等目录也不会被 Git 跟踪。

## 许可证

[Apache License 2.0](LICENSE)

Copyright 2026 AnneMoss
