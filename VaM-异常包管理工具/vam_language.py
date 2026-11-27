"""Presentation strings and read-only CSV export for VaM Package Manager."""
import csv
import re
import tempfile
from pathlib import Path

# Chinese is also the on-disk vocabulary of the original quarantine journals.
_STRINGS = """设置保存失败|Could not save preferences
转换历史记录…|Convert an existing record…
正在自动导出记录…|Exporting localized records…
请选择游戏根目录。|Select the game installation folder.
兼容模式：仅检查归档结构。|Compatibility mode: archive inspection only.
仅归档检查通过|Archive check passed; game registration unverified
仅完成归档结构检查|Archive structure checked only
目录包：已检查命名和根元数据|Directory package: name and root metadata checked
包内存在上级目录路径|Archive contains a parent-directory path
包名格式应为作者.名称.整数版本.var|Expected Creator.Name.IntegerVersion.var
VaM 异常包管理|VaM Package Manager
VaM 游戏目录|VaM game folder
VAR 素材库目录|VAR library
移动目标目录|Quarantine folder
浏览…|Browse…
链接处理方式|Link handling
移动源包，并移除当前挂载链接|Move source package and remove its mount link
只移动挂载项，保留链接指向的源包|Move mount entry only; keep the link target
移动素材库中的勾选项|Move selected library entries
扫描素材库（临时硬链接）|Scan library (hard links)
扫描当前挂载|Scan mounts
全选|Select all
清空勾选|Clear selection
修复重复标识…|Repair duplicate IDs…
打开扫描报告|Open report folder
勾选|Select
错误分类|Issue type
VAR 包名|VAR filename
挂载形式|Entry type
状态|Status
按错误分类移动勾选项…|Move selected by issue…
待扫描|Ready
进行中|Working
未完成|Incomplete
操作未完成|Operation incomplete
请选择扫描方式。|Choose a scan mode.
选择游戏目录，然后扫描当前挂载的 VAR。|Choose a game folder, then scan its mounts or a VAR library.
选择目录|Select folder
扫描报告|Scan report
完成扫描后可打开本次报告目录。|Complete a scan to open its report folder.
素材库目录|VAR library
请选择素材库的绝对路径。|Select an absolute library path.
正在核对挂载列表并启动游戏预检…|Reading the mount list and starting preflight…
素材库文件|Library file
失效链接|Broken link
符号链接|Symbolic link
本地项目|Local entry
仅报告|Report only
待处理|Pending
未定位|Not located
素材库位置|Library entry
挂载位置|Mount entry
源包位置|Source package
选择隔离批次的移动记录.csv|Select the batch journal (移动记录.csv)
移动记录|Move journal
正在从移动记录和素材库核对每一对包…|Matching the quarantine journal against the library…
修复包标识|Repair package IDs
这份移动记录中没有已隔离的重复标识包。|This journal has no quarantined duplicate-ID packages.
修复包标识重复|Repair duplicate package IDs
库中保留的包名|Retained package name
普通版新包名|New name for restored copy
仅勾选 BaGe 鞋包|Select BaGe shoes only
已有目标，将校验内容|Target exists; will compare contents
待放回|Ready to restore
隔离原件|Quarantined original
保留原名|Retained package
放回位置|Restore path
复制回原目录并复扫所选两版|Restore copies and verify both variants
正在检查所选包和目标路径…|Checking selected packages and destinations…
复扫结果|Registration results
移动目标|Move destination
请选择绝对路径。|Select an absolute path.
素材库中的源 VAR 将移至目标目录，随后移除当前挂载链接。其他引用该源路径的库或游戏可能受影响。失效链接只移走链接本身。|Source VAR files will move to quarantine and their mount links will be removed. Other libraries or games using those paths may be affected. For a broken link, only the link moves.
符号链接会移出当前挂载目录，Box 以后可能重新生成。普通 VAR 文件将直接移动。|Symbolic links will move out of the mount folder. Box may recreate them later. Regular VAR files will move directly.
将移动素材库中勾选的文件。若素材库条目本身是符号链接，仅移动该链接。|Selected library files will move. If a library entry is a symbolic link, only the link moves.
请在游戏的 AddonPackages 之外选择隔离目录。|Select a quarantine folder outside the game's AddonPackages.
确认分类移动|Confirm move
移动结果|Move results
操作进行中|Operation in progress
请等待当前操作完成。|Wait for the current operation to finish.
请等待当前操作完成再关闭窗口。|Wait for this operation to finish before closing the window.
依赖仍按原 UID 解析。要在旧场景使用 _Classic，请重新选择该版本并另存场景。|Existing dependencies still resolve to the original UID. To use _Classic in an old scene, select that variant and save a new copy of the scene.
记录导出|Export records
选择原始记录 CSV|Choose an original report CSV
保存导出表格|Save exported CSV
导出完成|Export complete
导出失败|Export failed
请选择扫描、移动或逐对修复的原始 CSV。|Choose an original scan report, move journal or pair verification CSV.
请选择新文件名，保留原始记录。|Choose a new filename to preserve the original record.
其他异常|Other issue
未能挂载|Mount failed
目录形式的 VAR|Directory VAR
包内条目冲突|Conflicting entries within package
包标识重复|Duplicate package UID
版本号冲突|Duplicate numeric version
命名不规范|Invalid package name
ZIP目录损坏|Unreadable ZIP central directory
缺少元数据|Missing metadata
注册异常|Registration exception
扫描异常|Scan error
失效挂载链接|Broken mount link
文件不可读|Unreadable file
检查失败|Inspection failed
目录读取失败|Directory read error
未扫描的目录链接|Directory link skipped
找不到所选 VAR 素材库目录。|The selected library folder does not exist.
硬链接要求素材库与游戏 AddonPackages 在同一卷。请选择同一卷上的目录。|Hard links require the library and AddonPackages to be on the same volume.
正在查找素材库中的 VAR 文件…|Finding library VAR files…
仅报告，未挂载|Report only; not mounted
目录链接已跳过|Directory link skipped
Windows 硬链接只支持文件；该 VAR 为目录|Windows hard links support files only; this VAR is a directory
源文件不可读或链接失效|Source unreadable or link broken
创建硬链接时源文件已变化，请复扫|Source changed during linking; rescan
临时目录指向已改变|Temporary directory target changed
文件已被替换或成为最后一个硬链接，已保留|File replaced or last remaining hard link; retained
游戏目录中找不到 AddonPackages。|AddonPackages is missing from the game folder.
正在统计待扫描的包…|Counting packages…
预检未完成。|Preflight did not finish.
预检报告缺失|Preflight report missing
临时挂载未返回扫描结果，请复扫|No scan result for this staged package; rescan
仅报告，无法确认可移动的 VAR|Report only; could not identify a movable VAR
扫描期间文件已变化，请重新扫描|File changed during scan; rescan
路径已变化，请重新扫描|Path changed; rescan
跨盘复制校验失败，源文件已保留|Cross-volume copy verification failed; source retained
目录形式的 VAR 请选同一磁盘作为目标目录。|Choose a destination on the same volume for a directory VAR.
目标目录必须在本次扫描目录之外。|Choose a destination outside the scanned directory.
目标目录不能位于选中的包内。|The destination cannot be inside a selected package.
挂载位置已改变，请复扫|Mount location changed; rescan
文件或链接在扫描后已改变，请复扫|File or link changed after scan; rescan
源文件扩展名异常，可选择只移出挂载项|Unexpected source extension; use mount-entry-only mode
同一源包有多个挂载项，请使用只移动挂载项模式|Multiple mounts share this source; use mount-entry-only mode
源包缺失，仅移出失效链接|Source missing; moving the broken link only
挂载链接已改变|Mount link changed
准备|Planned
已移动|Moved
部分完成|Partially completed
失败|Failed
请指定原素材库，并选择位于库外的隔离批次。|Select the original library and a quarantine batch outside it.
隔离文件不匹配|Quarantined file does not match
原目录不在所选素材库内，或经过目录链接|Original folder is outside the library or traverses a directory link
无法唯一定位保留原名的另一份包|Could not identify one unique package retaining the original UID
保留包不是素材库中的普通文件|Retained package is not a regular library file
其他位置已有相同的 Classic 标识|A Classic UID already exists elsewhere
目标不是普通文件|Destination is not a regular file
本批多个项目会生成相同的新标识，请每个标识仅选一份|Multiple selections would create the same UID; select one per UID
包或路径已改变，请重新预览|Package or path changed; refresh the preview
目标已有不同文件，已跳过|A different file exists at the destination; skipped
已有相同副本|Identical copy already present
复制校验失败|Copy verification failed
已放回|Restored
未验证|Unverified
跳过|Skipped
缺少本次注册报告|Registration report missing
缺少记录|Missing record
通过|Passed
未通过|Did not pass
所选包清单为空|No packages selected
路径不可读或链接目标不存在|Unreadable path or missing link target
包内缺少根目录 meta.json|Missing meta.json at the package root
目录链接未递归；可指定实际目录单独扫描|Directory link skipped; scan its target separately
时间|Time
结果|Result
分类|Category
挂载路径|Mount path
扫描时源路径|Source at scan time
移出路径|Moved from
目标路径|Destination
详情|Detail
库中保留原名|Retained original path
普通版放回位置|Restored copy path
复制结果|Copy result
共同注册|Joint registration
正常|OK
异常|ISSUE
错误|ERROR
已注册|Registered
已禁用|Disabled"""
EN = dict(line.split("|", 1) for line in _STRINGS.splitlines())

# Slots carry user paths, package names, counters and raw exception messages verbatim.
_FORMATS = """兼容模式：{0} 对归档检查通过，游戏注册待验证。|Compatibility mode: {0} pairs passed archive checks. Game registration is unverified.
已勾选 {0} 个|{0} selected
已勾选 {0} 对|{0} pairs selected
正在查找 VAR，已找到 {0} 个文件|Finding VAR files · {0} found
正在建立临时硬链接 · {0}|Creating temporary hard links · {0}
正在清理临时硬链接 · {0}|Removing temporary hard links · {0}
正在注册检查 · {0}，发现 {1} 条异常|Registering · {0} · {1} issues
正在注册检查 · {0}|Registering · {0}
注册检查结束 · 已扫描 {0} 个，发现 {1} 条异常|Registration complete · {0} scanned · {1} issues
正在移动 · {0} · {1}|Moving · {0} · {1}
放回普通版 · {0} · {1}|Restoring copies · {0} · {1}
已检查 {0} 个包，列出 {1} 个异常项目。 有跳过的项目，或挂载为空。|Checked {0} packages; {1} issues. Some entries were skipped or the mount was empty.
已检查 {0} 个包，列出 {1} 个异常项目。|Checked {0} packages; {1} issues.
共存验证通过 {0} 对。可打开扫描报告查看逐对结果。|{0} pairs passed joint registration. Open the report folder for details.
已移动 {0} 个。可重新扫描核对。|Moved {0} items. Rescan to verify.
隔离批次　{0}　｜　普通版加 _Classic，复制回移动记录中的原目录|Batch {0} · Copy quarantined variants back to their original folders with the _Classic suffix.
将处理 {0} 个项目。|Process {0} items?
目标：{0}|Destination: {0}
将在目标下按批次和错误类型分目录保存。|Items will be grouped by batch and issue type.
已移动 {0} 个。|Moved {0} items.
其余项目可点选查看原因。|Select remaining entries for details.
移动记录：{0}|Move journal: {0}
挂载身份校验失败：{0}|Hard-link identity check failed: {0}
临时挂载未完全清理，请检查 {0}|Temporary links remain. Inspect {0}
源包已移动；挂载链接未清理：{0}|Source moved; mount link remains: {0}
UID [{0}]；另一个包 [{1}]|UID [{0}]; other package [{1}]
整数版本相同，另一个包 [{0}]|Duplicate numeric version; other package [{0}]
字段 {0}；键 [{1}]；条目 #{2} [{3}] 与 #{4} [{5}]|Field {0}; key [{1}]; entry #{2} [{3}] and #{4} [{5}]
文件名解码冲突。按 GBK 读取分别为 [{0}] 和 [{1}]|Filename decoding collision. The GBK filenames are [{0}] and [{1}]
无法读取 ZIP 中央目录，可能文件不完整或格式错误。 {0}|Cannot read ZIP central directory; incomplete or invalid archive. {0}
所选目录中找不到 VaM_Data\\Managed\\Assembly-CSharp.dll。请选择包含 VaM.exe 的游戏根目录：{0}|Game assembly missing. Select the folder containing VaM.exe: {0}
这个 VaM 程序集版本尚未适配，预检尚未扫描任何包。游戏目录：{0}；程序集 SHA256：{1}|Unsupported game assembly; no packages scanned. Game: {0}; SHA-256: {1}
包不在指定素材库内：{0}|Package is outside the selected library: {0}
{0}：复扫期间文件或同标识清单变化|{0}: file or UID inventory changed during verification
计划目标　{0}|Planned destination: {0}"""
def _compile(source):
    chunks = re.split(r"(\{\d+\})", source)
    return re.compile("".join("(.+?)" if chunk.startswith("{") else re.escape(chunk) for chunk in chunks))
PATTERNS = [(_compile(s), e) for s, e in (line.split("|",1) for line in _FORMATS.splitlines())]


def english(value):
    if value in EN:
        return EN[value]
    if "\n" in value:
        return "\n".join(english(line) for line in value.split("\n"))
    for separator in ("；文件名解码冲突。", "；备用编码检查不可用"):
        if value.startswith("字段 ") and separator in value:
            left, right = value.split(separator, 1)
            return english(left) + "; " + (english(separator[1:] + right) if right else "Alternate decoding unavailable")
    for pattern, template in PATTERNS:
        match = pattern.fullmatch(value)
        if match:
            return template.format(*match.groups())
    return value


SCAN = ("Status","Code","Package","LinkTarget","Detail")
MOVE = ("时间","结果","分类","挂载路径","扫描时源路径","移出路径","目标路径","详情")
RESTORE = ("隔离原件","库中保留原名","普通版放回位置","复制结果","共同注册","详情")
HEAD_ZH = dict(zip(SCAN, ("状态","代码","包路径","链接目标","详情")))
CODE_ZH = dict(ArchiveChecked="仅完成归档结构检查", Registered="已注册", Disabled="已禁用", DuplicateEntry="包内条目冲突", DuplicateUID="包标识重复",
               DuplicateVersion="版本号冲突", InvalidName="命名不规范", ZipCentralDirectory="ZIP目录损坏",
               MissingMeta="缺少元数据", RegisterException="注册异常", ScanLog="扫描异常", BrokenLink="失效挂载链接",
               Unreadable="文件不可读", InspectionFailure="检查失败", DirectoryRead="目录读取失败",
               DirectoryLinkSkipped="未扫描的目录链接", DirectoryVar="目录形式的 VAR", MountFailed="未能挂载")
STATUS_ZH = {"OK":"正常","ISSUE":"异常","ERROR":"错误"}


def bilingual(zh, en, lang):
    if lang=="en":
        return en
    if lang=="zh" or zh==en:
        return zh
    return f"{zh} / {en}"


def export_csv(source, target, lang):
    """Export a display copy. Original logs retain the schema used by restore."""
    if lang not in ("zh","en","both"):
        raise ValueError(lang)
    if target.resolve()==source.resolve() or target.exists():
        raise ValueError("请选择新文件名，保留原始记录。")
    with source.open(encoding="utf-8-sig",newline="") as inp:
        reader=csv.reader(inp)
        fields=tuple(next(reader, ()))
        if fields not in (SCAN,MOVE,RESTORE):
            raise ValueError("请选择扫描、移动或逐对修复的原始 CSV。")
        headers=[bilingual(HEAD_ZH.get(k,k), EN.get(k,k), lang) for k in fields]
        if fields==SCAN:
            headers.insert(2,bilingual("检查结果","Finding",lang))
        # Write atomically; a malformed source must not leave a partial export.
        with tempfile.NamedTemporaryFile(dir=target.parent,delete=False) as tmp:
            staging=Path(tmp.name)
        try:
            with staging.open("w",encoding="utf-8-sig",newline="") as out:
                writer=csv.writer(out)
                writer.writerow(headers)
                for row in reader:
                    if len(row)!=len(fields):
                        raise ValueError("请选择扫描、移动或逐对修复的原始 CSV。")
                    values=[]
                    for key,val in zip(fields,row):
                        if key=="Status":
                            values.append(bilingual(STATUS_ZH.get(val,val),val,lang))
                        elif key=="Code":
                            zh=CODE_ZH.get(val,val)
                            values.extend([val,bilingual(zh,english(zh),lang)])
                        elif key in ("详情","Detail","结果","共同注册","复制结果"):
                            values.append(bilingual(val,english(val),lang))
                        elif key=="分类":
                            values.append(bilingual(val,", ".join(english(v) for v in val.split("、")),lang))
                        else:
                            values.append(val)
                    writer.writerow(values)
            staging.rename(target)
        finally:
            staging.unlink(missing_ok=True)
