# 发布 SSH Monitor

首次发布可保持 1.0.0。后续修改已收录的插件文件时，先提高 `plugins/ssh-monitor/plugin.json` 的版本号。始终保留插件 ID `lab.ssh-metrics`。

## 1. 检查源码

在仓库根目录执行 `python -B scripts/build.py`。如需在本机复现原生构建，在隔离的 Python 环境中安装 `scripts/requirements.txt` 后运行 `python -B scripts/build.py windows-x64`，目标须与当前机器一致。推荐 Python 3.13。若运行环境缺少 CPython 许可证，将对应 Python 版本的 LICENSE 放入 `build/CPython.txt`。

确认公开范围后，把项目根目录的内容推送至公开 GitHub 仓库的默认分支。仓库根目录应直接包含 `.github/` 和 `plugins/`。检查提交中没有个人配置、真实监控记录或生成目录。

## 2. 准备六个平台包

在 GitHub Actions 运行 **Build and verify SSH Monitor**，确认六个构建任务和汇总校验全部通过。每个构建任务都测试脚本版和实际打包的程序。汇总任务检查可执行文件格式、架构、文件大小和 SHA-256，并调用官方注册校验器。此阶段用临时注册信息做离线检查。

下载同一次构建的 `marketplace` 和 `portable` 两个产物，解压外层归档到空的 `dist/`。保留里面的 ZIP 完整。目录应包含以下文件。

- `plugin.json`，用于更新插件目录中的市场清单。
- 六个 `ssh-monitor-<系统>-<架构>.zip`，由 Winc 在安装时按平台下载。不要将这些包作为手动安装包导入。
- `Winc-SSH-Monitor-1.0.0.zip`，可独立安装的脚本版。

## 3. 发布和确认

核对清单中的仓库、版本与六个文件的哈希。用生成的 `dist/plugin.json` 替换 `plugins/ssh-monitor/plugin.json`，只提交这一处修改并合并到默认分支。其他插件源码如有变动，重新构建。

从该提交创建 GitHub Release，标签为 `v1.0.0`。附上六个原生 ZIP 和手动安装 ZIP，保留原文件名。先核对草稿，再公开发布。请勿把工作流下载的外层归档作为附件。

两种安装包均沿用 `plugins/ssh-monitor/plugin.json` 中的 `winc` 版本要求。插件基于 Winc 0.4.0 构建。用该版本从仓库安装原生版，检查程序下载和权限提示。在真实 SSH 工作区验证主机切换、断线恢复、多卡进程与暂停。记录实测平台和未验证范围。

## 4. 准备市场申请

需要 Python 3.11 及以上版本、Git 和已登录的 GitHub CLI。在项目根目录执行以下命令，替换仓库名与构建运行编号。使用可信的官方注册仓库副本。

```sh
git clone https://github.com/DEEIX-AI/winc-registry.git build/registry
python -m pip install jsonschema==4.25.1
python -B scripts/market.py register OWNER/winc-ssh-monitor build/registry RUN_ID
```

脚本只读访问 GitHub，核对默认分支、构建来源、已发布附件和本地文件。校验通过后生成 `dist/registration/plugins/lab.ssh-metrics.toml` 和 `dist/registration/PR.md`。它不会创建公开提交。

按[注册指南](https://github.com/DEEIX-AI/winc-registry/blob/main/.github/CONTRIBUTING.md)向官方仓库提交 PR。只添加上述 TOML 文件，使用 PR.md 作为说明，附上实测结果。不要修改 index.json。开发规范见[代码插件要求](https://github.com/DEEIX-AI/winc-registry/blob/main/docs/plugins/README.md#code-plugins)。
