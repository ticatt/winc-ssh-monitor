# Winc SSH Monitor

在 Winc 侧栏监控当前 SSH 连接的 Linux 服务器：CPU、内存、磁盘、网络与多卡 NVIDIA GPU，并支持从 GPU 卡片直接定位进程。免服务端部署。

[English](README.md) · [插件使用说明](plugins/ssh-monitor/README.zh-CN.md) · [MIT](LICENSE)

## 功能

- **主机概览**：CPU 负载、内存、磁盘挂载点容量与告警着色、网络速率、磁盘读写 I/O。
- **多卡 GPU**：型号、利用率、历史趋势、显存、温度、功耗与占用用户；支持卡片/列表切换，点击过滤进程。
- **进程查询**：按 CPU / 内存 / 显存排序，按程序名、用户、PID、`GPU0` 或命令搜索，查看并复制启动命令。
- **其他**：中英文切换、深浅主题自适应、多列布局、状态栏摘要、采样间隔调整与暂停。

## 安装与要求

插件基于 Winc 0.4.0 构建。

- **远端 Linux**：需要 Python 3.8+，查看 NVIDIA GPU 还需要 `nvidia-smi`。
- **手动安装**：本机需要 Python 3.8+。在「设置 → 插件 → 添加插件」中选择 `Winc-SSH-Monitor-1.0.0.zip`。
- **原生版**：内置本机运行环境。

打开 SSH 远程目录，点击侧栏心电图图标即可使用。

## 本地构建与测试

需要 Python 3.10+，在仓库根目录运行：

```sh
python -B scripts/build.py
```

自动生成 `dist/Winc-SSH-Monitor-<版本>.zip`，并运行回归测试与模拟 Winc 会话测试。

采用 [MIT 许可证](LICENSE)。
