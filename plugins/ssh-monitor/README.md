# SSH Monitor

Monitor the Linux server connected to your current Winc SSH workspace from the sidebar.

- **Overview** shows CPU load, memory, mounted disks, disk I/O and network rates.
- **GPUs** shows each NVIDIA card's model, usage, memory, temperature and power. Select a card to see its processes and users.
- **Processes** lets you sort by CPU, RAM or GPU memory, search by program, user, PID or command, and copy a command line.
- **Controls** let you pause sampling, change the interval and switch between English and Chinese. The layout adapts to sidebar width and follows the editor theme.

## Getting started

The remote Linux host needs Python 3.8+ and, for NVIDIA metrics, `nvidia-smi`. Data visibility depends on the SSH account.

Built against Winc 0.4.0.

- **Manual install**: Put Python 3.8+ on your PATH (`python` on Windows, `python3` elsewhere). Select `Winc-SSH-Monitor-1.0.0.zip` under Settings → Plugins → Add Plugin, then enable it.
- **Native build**: The local runtime is bundled, so you can use it without installing Python locally.

Open an SSH folder and select the pulse icon in the sidebar. Use the toolbar to change the sampling interval or pause. Plugin settings control the initial language, font size and status bar summary.

## Permissions and data

Winc starts the local panel and runs a read-only Python probe through the current SSH session. It reads Linux system counters, mount information, process metadata and NVIDIA metrics. The process view also requests visible command lines. Arguments can contain secrets and are displayed without masking.

Samples return over SSH and stay in memory. The plugin writes no monitoring logs and sends no telemetry to external services.
