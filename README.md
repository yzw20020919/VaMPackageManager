# VaMPackageManager

在启动 Virt-A-Mate 前扫描 VAR 包，定位错误文件，按类型隔离异常包，并验证同名变体能否共同注册。Windows x64 桌面工具，支持简体中文和 English。

**[下载 Windows x64 独立版](https://github.com/yzw20020919/VaMPackageManager/releases/download/v1.0.0/VaMPackageManager.exe)** · [下载完整 ZIP](https://github.com/yzw20020919/VaMPackageManager/releases/download/v1.0.0/VaMPackageManager-Windows-x64.zip) · [中文使用说明](#简体中文) · [English guide](#english)

![VaMPackageManager 中文桌面窗口，显示已扫描的包、错误分类、包路径和操作按钮。](./docs/images/package-manager-zh.png)

*图中为 v1.0.0 桌面窗口，包名、路径和计数为演示数据。*

## 简体中文

在启动 Virt-A-Mate (VaM) 前，检查当前挂载或整个 VAR 素材库。工具在独立进程中调用所选安装的包注册逻辑，逐包记录错误。可以按错误类型隔离文件，也可以让两个占用同一标识的变体分别注册。

### 启动与扫描

1. 在 Windows 10/11 x64 上解压发行包，双击 **`VaMPackageManager.exe`**。EXE 内含 Python、Tk 和预检脚本，需要系统提供 Windows PowerShell 5.1。源码启动方式另需 Python 3.10+（含 Tkinter）。
2. 也可用 `Manage-VaM.cmd` 启动。首次运行选择这台电脑上的游戏、素材库和隔离目录。菜单 **语言 / Language** 可以随时在主窗口切换简体中文与 English，已有勾选和扫描结果会保留。
3. 选择含 `VaM.exe` 的游戏根目录。**扫描当前挂载** 检查 `AddonPackages`。使用 VaM Box 时，先让 Box 生成本次挂载列表。
4. 要扫描仓库，选择 **VAR 素材库目录 → 扫描素材库（临时硬链接）**。素材库和游戏挂载目录必须位于支持硬链接的同一卷。等待查找、挂载、注册和清理结束后再启动游戏。跳过项及失败原因会进入报告。
5. 需要命令行扫描时，运行 `powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\VaM-Preflight.ps1 -GameRoot "D:\Games\VaM"`。退出码 0 表示扫描完成且未发现异常，1 也可能表示启动失败，请核对控制台和报告；2 表示包列表为空或部分目录未扫描。

**VaM 1.x 兼容。** 已验证的程序集直接使用游戏注册逻辑。遇到新的程序集指纹，扫描器会比对文件管理代码及相关运行库的签名；匹配时也使用游戏内核。其他具备同一游戏目录布局的构建自动进入归档检查模式，核对包名、重复 UID、ZIP 目录、条目路径冲突和根 `meta.json`。目录式 VAR 只核对命名和根元数据。报告目录内的 `Mode-*.txt` 记录模式和程序集指纹；`ArchiveChecked` 表示归档检查完成，实际游戏注册仍待验证。

### 隔离、修复和导出

- **隔离。** 勾选异常项并选择目标目录。文件按批次和错误类型归档。`移动记录.csv` 保存原路径和目标路径。若为符号链接，可选择只移走挂载入口，或移动源包并清理当前链接；后者会影响其他引用该源路径的安装。
- **修复重复标识。** 点 **修复重复标识…** 并打开隔离批次的原始 `移动记录.csv`。预览中核对保留包、隔离原件和放回路径，再勾选项目。工具保留现用包的原名，把隔离包以 `作者.包名_Classic.版本.var` 复制回记录中的原目录，然后在同一次注册检查中验证两份。隔离原件保留。相同副本可再次验证；目标文件内容不同时会跳过。
- **自动导出。** 菜单 **记录导出** 的单选项默认为 **中文 CSV**，也可选 English 或中英对照。设置当即保存。从下一次任务开始，扫描表（含异常表，如有）、移动日志和配对修复记录自动在各自原始 CSV 旁生成 `-zh.csv`、`-en.csv` 或 `-both.csv`，无需选择文件或保存位置。**转换历史记录…** 使用当前格式另存旧表。原始日志仍用于恢复。
- **数据位置。** 设置保存在 `%LOCALAPPDATA%\VaMPackageManager\settings.json`，扫描和修复表在同目录的 `VaM-Reports` 下，移动记录留在隔离批次目录。更换电脑后选择该电脑的路径；旧移动记录中的绝对路径仍对应原盘符和目录。发布 CSV 前请检查本地路径。

### 改成 _Classic 后，原依赖会怎样？

例如素材库中的复杂版继续叫 `BaGe.VAM_BaGe_Shoe13.1.var`，普通版复制为 `BaGe.VAM_BaGe_Shoe13_Classic.1.var`。VaM 会将它们放进两个包组。**应把旧场景需要的那一份留在原名下。** 工具只给副本更换外部文件名，包内的文件、场景及依赖声明都保持原内容。

| 引用位置或写法 | 恢复两份之后的行为 |
|---|---|
| 旧场景指定 `BaGe.VAM_BaGe_Shoe13.1:/…` | 原名的第 1 版可用时，加载它。若资源只存在于普通版，旧场景仍可能缺资源。 |
| `BaGe.VAM_BaGe_Shoe13.latest:/…` 或 `.min1:/…` | 仍在原作者和原包名的版本组内查找。`_Classic` 属于另一个组。 |
| 包内在当前包上下文中使用 `SELF:/Custom/…` | 从正在加载的那份包解析；从 `_Classic` 加载时，引用它自己内部的路径。 |
| 副本内写死原 UID，或其他包的 `meta.json` 声明依赖原名 | 这些字面引用继续指向原包。仅安装 `_Classic` 不能满足对原包名的依赖。 |

**要让某个旧场景使用普通版**，在 VaM 内选中来自 `_Classic` 的服装或资源，把场景另存后重新加载。若由插件代码或包内预设写死原 UID，需要针对那条引用单独检查。**「共同注册通过」验证两个 UID 和包条目可注册；实际贴图、插件、穿戴效果和场景依赖需在 VaM 中检验。** 「包内条目冲突」是同一 VAR 内出现重复注册键，修改外部包名不能解决这类问题。

## English

Scan a Virt-A-Mate (VaM) installation’s mounted packages or a separate VAR library before launching the game. The scanner runs the selected installation’s package registration code in a separate process and records package-level findings. The GUI can quarantine selected files and restore variants that previously shared one package ID.

### Start and scan

1. On Windows 10/11 x64, extract the release and open **`VaMPackageManager.exe`**. The executable includes Python, Tk and the preflight script. Windows PowerShell 5.1 is required. Running from source requires Python 3.10+ with Tkinter.
2. Alternatively, run `Manage-VaM.cmd`. Select this computer’s game, library and quarantine folders on first use. Use **语言 / Language → English** in the main window. Switching languages preserves the scan results and selection.
3. Select the game folder containing `VaM.exe`. **Scan mounts** checks `AddonPackages`. With VaM Box, wait until Box has prepared the mount list for the session.
4. To check a repository, choose the **VAR library** and click **Scan library (hard links)**. The library and the game’s mount folder must be on the same volume with hard-link support. Allow discovery, staging, registration and cleanup to finish before launching VaM. The report lists skipped entries and errors.
5. For a command-line scan, run `powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\VaM-Preflight.ps1 -GameRoot "D:\Games\VaM"`. Exit code 0 means a completed scan with no findings. Code 1 can indicate findings or a startup error; check the console and report. Code 2 means the package list was empty or directory discovery was incomplete.

**VaM 1.x compatibility.** Known assembly hashes select the game registration engine. For a new assembly hash, the scanner compares the file management implementation and relevant runtime libraries with verified profiles. Matching profiles use the game engine. Other builds with the same game layout use archive inspection for package names, duplicate UIDs, ZIP directories, entry path collisions and root `meta.json`. Directory VARs get name and root metadata checks only. Each report’s `Mode-*.txt` records the mode and assembly hash. `ArchiveChecked` leaves actual game registration unverified.

### Quarantine, repair and export

- **Quarantine.** Select findings and a destination. Files are grouped by batch and issue type. The batch journal, `移动记录.csv`, records the original and destination paths. For a symbolic link you can move the mount entry alone, or move its source and remove the mount link. Other installations referencing that source path may be affected.
- **Repair duplicate IDs.** Choose **Repair duplicate IDs…** and select the batch’s original `移动记录.csv`. Review the retained package, quarantined original and destination before selecting pairs. The tool keeps the active package under its original name and copies the quarantined variant back as `Creator.Package_Classic.Version.var`. It verifies both variants in one registration pass. The quarantined original remains available. Identical copies can be verified again; a different file at the destination is skipped.
- **Automatic export.** The **Export records** menu stores one format. Chinese CSV is selected on first use; English and bilingual formats are available. Each subsequent scan, quarantine move or pair repair writes localized copies next to the original CSVs with `-zh.csv`, `-en.csv` or `-both.csv` suffixes. Use **Convert an existing record…** for older files. Restore operations read the original journal.
- **Data locations.** Preferences are stored in `%LOCALAPPDATA%\VaMPackageManager\settings.json`; scan and repair reports are in the adjacent `VaM-Reports` folder. Move journals stay in the quarantine batch. On a new PC, select its local folders. Existing journals contain absolute paths tied to their original drive layout. Review those paths before sharing reports.

### What happens to dependencies after a _Classic repair?

Suppose the retained variant is `BaGe.VAM_BaGe_Shoe13.1.var` and the restored copy is `BaGe.VAM_BaGe_Shoe13_Classic.1.var`. VaM treats these as separate package groups. **Keep the variant your existing scenes expect under the original name.** The repair gives the copy a new outer filename. The files, scenes and dependency declarations inside the archive keep their original contents.

| Reference | Behavior after restoring both packages |
|---|---|
| A scene specifies `BaGe.VAM_BaGe_Shoe13.1:/…` | While the original version 1 is available, the scene uses it. An asset found only in the restored variant may still be missing from that scene. |
| `BaGe.VAM_BaGe_Shoe13.latest:/…` or `.min1:/…` | Version lookup stays within the original creator and package-name group. The `_Classic` variant belongs to its own group. |
| An asset uses `SELF:/Custom/…` in its package context | The path resolves within the package being loaded, including the restored variant when loaded from `_Classic`. |
| The copy contains a literal original UID, or another package declares the original name in `meta.json` | Those references still identify the original package. Installing only `_Classic` does not satisfy a dependency on the original name. |

**To use the restored variant in a particular scene**, reselect the clothing or asset from the `_Classic` package in VaM, save a separate copy of the scene and reload it. Presets or plugins that hard-code the original UID need individual review. **Passing joint registration verifies that both UIDs and package entries register.** Verify textures, plugin behavior, clothing fit and scene dependencies in VaM. A duplicate entry *inside* one VAR is a separate issue and persists if only the outer filename changes.

### 已验证程序集 / Verified assembly hashes

| 本地测试目录名 / Tested installation label | Assembly-CSharp.dll SHA-256 |
|---|---|
| `VAM1.22.11` | `B368D7A6BF3C2A51861741D26C13A0E92E687DB55C99C6285320717D7E4978DB` |
| `VAM1.22.0.3` | `16B541C725167619D5BB104E3BE5E2FFA6EE67EB0B579818F66859D3FA07F9A3` |

### 从源码构建 / Build from source

在 Windows x64 的源码目录中运行以下命令。Run these commands from the source directory on Windows x64 (release build: CPython 3.12.4, PyInstaller 6.22.3).

```powershell
python -m pip install PyInstaller==6.22.3
python -m PyInstaller --onefile --windowed --noupx --name VaMPackageManager --add-data "VaM-Preflight.ps1;." VaM-Packages.pyw
```

生成文件 / Output: `dist/VaMPackageManager.exe`.

## 开源协议 / License

本项目的原创源码使用 GNU 通用公共许可证第 3 版（仅此版本），标识为 **GPL-3.0-only**。第三方组件各自的许可声明位于 [third-party/](./third-party/)。

The original source code is licensed under the [GNU General Public License, version 3 only](./LICENSE) (SPDX: `GPL-3.0-only`). See [third-party notices](./third-party/) for the licenses of bundled components.
