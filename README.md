# Winc SSH Monitor

Monitor the Linux server behind your active Winc SSH workspace from the sidebar: CPU, memory, disks, network, and multiple NVIDIA GPUs, with one-click process filtering per GPU. No server daemon required.

[简体中文](README.zh-CN.md) · [Plugin Guide](plugins/ssh-monitor/README.md) · [MIT](LICENSE)

## Features

- **Overview**: CPU load, memory, mounted disks with threshold colors, network rates, and disk I/O.
- **Multi-GPU**: Model, utilization, sparkline, VRAM, temperature, power, and owner; card/list toggle and click-to-filter processes.
- **Processes**: Sort by CPU/RAM/VRAM, search by name, user, PID, `GPU0`, or command, and copy full command lines.
- **Controls**: English/Chinese toggle, light/dark theme adaptation, responsive layout, status bar summary, interval selector, and pause.

## Install & Requirements

Built against Winc 0.4.0.

- **Remote Linux**: Python 3.8+ is required. NVIDIA GPU monitoring also requires `nvidia-smi` on the host.
- **Manual install**: Install Python 3.8+ locally and select `Winc-SSH-Monitor-1.0.0.zip` under **Settings → Plugins → Add Plugin**.
- **Native build**: The local runtime is bundled.

Open an SSH folder and click the pulse icon in the sidebar.

## Build & Test

Requires Python 3.10+. From the repo root:

```sh
python -B scripts/build.py
```

Builds `dist/Winc-SSH-Monitor-<version>.zip` and runs regression and simulated Winc RPC tests.

[MIT License](LICENSE).
