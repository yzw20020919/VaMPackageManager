# VaMPackageManager

在启动 Virt-A-Mate 前扫描 VAR 包，定位错误文件，按类型隔离异常包，并验证同名变体能否共同注册。Windows x64 桌面工具，支持简体中文和 English。

**[下载 Windows x64 独立版](https://github.com/yzw20020919/VaMPackageManager/releases/download/v1.0.0/VaMPackageManager.exe)** · [下载完整 ZIP](https://github.com/yzw20020919/VaMPackageManager/raw/refs/heads/main/VaM-%E5%BC%82%E5%B8%B8%E5%8C%85%E7%AE%A1%E7%90%86%E5%B7%A5%E5%85%B7.zip) · [中文使用说明](./VaM-异常包管理工具/README.md#简体中文) · [English guide](./VaM-异常包管理工具/README.md#english)

![VaMPackageManager 中文桌面窗口，显示已扫描的包、错误分类、包路径和操作按钮。](./docs/images/package-manager-zh.png)

*图中为 v1.0.0 桌面窗口，包名、路径和计数为演示数据。*

## 开始使用

1. 双击 `VaMPackageManager.exe`，选择包含 `VaM.exe` 的游戏根目录。独立版包含 Python 和 Tk，运行环境需要 Windows PowerShell 5.1。
2. 使用 VaM Box 时，等 Box 准备好本次挂载列表，再点 **扫描当前挂载**。要检查整个仓库，选择 **VAR 素材库目录 → 扫描素材库（临时硬链接）**。素材库与游戏的 `AddonPackages` 需处于支持硬链接的同一卷。
3. 点选异常行查看原因、挂载位置和源包路径。需要隔离时，选择目标目录、勾选包，核对移动方式后执行。报告默认自动导出中文 CSV，可切换到英文或中英对照。

| 遇到的问题 | 可以怎么处理 |
|---|---|
| 一个 VAR 内有路径冲突 | 查看具体的冲突条目。修改外部包名无法消除包内冲突。 |
| 不同 VAR 使用同一包标识 | 从隔离批次的移动记录打开 **修复重复标识**，预览 `_Classic` 副本的放回位置，再验证两个版本是否能共同注册。 |
| 其他 VaM 1.x 构建 | 文件管理实现匹配时使用游戏内核；其他兼容目录布局使用归档检查。报告会注明检查模式。 |

旧场景和依赖声明中写明的原包名仍指向保留原名的包。需要使用 `_Classic` 的场景，可在 VaM 中重新选择资源后另存。[改名与依赖说明](./VaM-异常包管理工具/README.md#改成-_classic-后原依赖会怎样)

## English

VaMPackageManager checks mounted VARs or a separate library before VaM starts. Select a finding to see the affected package and path. The GUI supports quarantine, duplicate-ID recovery and CSV reports in Chinese, English or both. Use **语言 / Language → English** to switch the interface.

[Windows x64 executable](https://github.com/yzw20020919/VaMPackageManager/releases/download/v1.0.0/VaMPackageManager.exe) · [Setup, compatibility and dependency behavior](./VaM-异常包管理工具/README.md#english) · [Release notes](https://github.com/yzw20020919/VaMPackageManager/releases/tag/v1.0.0)
