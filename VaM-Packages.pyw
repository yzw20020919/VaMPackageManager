"""Windows desktop companion for the VaM preflight scanner. Python 3.10+."""
from vam_language import english, export_csv
import csv
import hashlib
import json
import sys
import os
import queue
import re
import shutil
import stat
import subprocess
import tempfile
import time
from contextlib import contextmanager, nullcontext
import threading
import tkinter as tk
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

HERE = Path(__file__).resolve().parent
APP_DIR = Path(sys.executable).parent if getattr(sys,"frozen",False) else HERE
DATA_DIR = Path(os.environ.get("LOCALAPPDATA") or tempfile.gettempdir()) / "VaMPackageManager"
REPORTS_DIR = DATA_DIR / "VaM-Reports"
SETTINGS_FILE = DATA_DIR / "settings.json"


def read_settings():
    try:
        values=json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
        return values if isinstance(values,dict) else {}
    except (OSError,ValueError):
        return {}


def save_settings(values):
    SETTINGS_FILE.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=SETTINGS_FILE.parent,mode="w",encoding="utf-8",delete=False) as f:
        staging=Path(f.name)
        try:
            json.dump(values,f,ensure_ascii=False,indent=2)
        except Exception:
            f.close()
            staging.unlink(missing_ok=True)
            raise
    try:
        staging.replace(SETTINGS_FILE)
    finally:
        staging.unlink(missing_ok=True)


def report_records(folder):
    # Each operation has its own folder. Exclude localized copies on retry.
    return sorted(p for p in folder.glob("*.csv") if (
        re.fullmatch(r"VaM-\d{8}-\d{6}-\d{3}(?:-issues)?\.csv",p.name)
        or p.name=="逐对修复结果.csv"))


def archive_mode(folder):
    return any(p.read_text(encoding="utf-8-sig").startswith("Archive ") for p in folder.glob("Mode-*.txt"))


CATEGORIES = {
    "MountFailed": "未能挂载", "DirectoryVar": "目录形式的 VAR",
    "DuplicateEntry": "包内条目冲突", "DuplicateUID": "包标识重复",
    "DuplicateVersion": "版本号冲突", "InvalidName": "命名不规范",
    "ZipCentralDirectory": "ZIP目录损坏", "MissingMeta": "缺少元数据",
    "RegisterException": "注册异常", "ScanLog": "扫描异常",
    "BrokenLink": "失效挂载链接", "Unreadable": "文件不可读", "InspectionFailure": "检查失败",
    "DirectoryRead": "目录读取失败", "DirectoryLinkSkipped": "未扫描的目录链接",
}
SOURCE = "移动源包，并移除当前挂载链接"
MOUNT = "只移动挂载项，保留链接指向的源包"
def fingerprint(path):
    s = path.lstat()
    return (s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns, s.st_mode)


@dataclass(frozen=True)
class Snapshot:
    identity: tuple
    link: str
    physical: Path
    content: tuple | None


def inspect(path):
    identity = fingerprint(path)
    link = os.readlink(path) if path.is_symlink() else ""
    physical = path.resolve(strict=False)
    try:
        content = fingerprint(physical)
    except FileNotFoundError:
        content = None
    return Snapshot(identity, link, physical, content)


@dataclass
class Issue:
    path: Path
    codes: list
    reasons: list
    snap: Snapshot | None
    note: str = ""

    @property
    def category(self):
        return "、".join(CATEGORIES.get(c, "其他异常") for c in self.codes)


def inventory(mount):
    snapshots = {}
    for folder, dirs, files in os.walk(mount):
        for name in dirs + files:
            if name.lower().endswith(".var"):
                path = Path(folder, name)
                try:
                    snapshots[path] = inspect(path)
                except (OSError, RuntimeError):
                    pass
        dirs[:] = [n for n in dirs if not (os.lstat(Path(folder,n)).st_file_attributes
                                         & stat.FILE_ATTRIBUTE_REPARSE_POINT)]
    return snapshots


@dataclass(frozen=True)
class Progress:
    text: str
    current: int = 0
    total: int | None = None


def unlink_staged(link, info):
    try:
        link.unlink()
    except PermissionError:
        if not info.st_file_attributes & stat.FILE_ATTRIBUTE_READONLY:
            raise
        # File attributes belong to every hard link. Remove only the staged name
        # using Windows' ignore-readonly disposition, preserving the source flags.
        import ctypes
        from ctypes import wintypes
        api = ctypes.WinDLL("kernel32", use_last_error=True)
        api.CreateFileW.argtypes = (wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD,
                                    ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE)
        api.CreateFileW.restype = wintypes.HANDLE
        api.SetFileInformationByHandle.argtypes = (wintypes.HANDLE, ctypes.c_int,
                                                    ctypes.c_void_p, wintypes.DWORD)
        api.CloseHandle.argtypes = (wintypes.HANDLE,)
        handle = api.CreateFileW(str(link), 0x10000, 7, None, 3, 0x00200000, None)
        if handle == wintypes.HANDLE(-1).value:
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            flags = wintypes.DWORD(1 | 2 | 16)  # DELETE | POSIX_SEMANTICS | IGNORE_READONLY
            if not api.SetFileInformationByHandle(handle, 21, ctypes.byref(flags), ctypes.sizeof(flags)):
                raise ctypes.WinError(ctypes.get_last_error())
        finally:
            api.CloseHandle(handle)


@contextmanager
def stage_library(mount, library, notify):
    """Only unlink names created by this run, including on scanner failure."""
    if not library.is_dir():
        raise ValueError("找不到所选 VAR 素材库目录。")
    if library.stat().st_dev != mount.stat().st_dev:
        raise ValueError("硬链接要求素材库与游戏 AddonPackages 在同一卷。请选择同一卷上的目录。")
    notify(Progress("正在查找素材库中的 VAR 文件…"))
    files, skipped = {}, []
    last = time.monotonic()

    def skip(path, code, detail):
        skipped.append(Issue(Path(path), [code], [str(detail)], None, "仅报告，未挂载"))

    for folder, dirs, names in os.walk(library, onerror=lambda e: skip(e.filename, "DirectoryRead", e)):
        base = Path(folder)
        for name in dirs.copy():
            path = base / name
            try:
                if path == mount or name.startswith(".vam-preflight-"):
                    dirs.remove(name)
                elif path.lstat().st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT:
                    dirs.remove(name)
                    skip(path, "DirectoryLinkSkipped", "目录链接已跳过")
                elif path.suffix.lower() == ".var":
                    dirs.remove(name)
                    skip(path, "DirectoryVar", "Windows 硬链接只支持文件；该 VAR 为目录")
            except OSError as e:
                dirs.remove(name)
                skip(path, "DirectoryRead", e)
        for name in names:
            if not name.lower().endswith(".var"):
                continue
            path = base / name
            try:
                snap = inspect(path)
                if not snap.content or not stat.S_ISREG(snap.content[-1]):
                    raise ValueError("源文件不可读或链接失效")
                files[path] = snap
            except (OSError, RuntimeError, ValueError) as e:
                skip(path, "MountFailed", e)
        if time.monotonic() - last > .15:
            notify(Progress(f"正在查找 VAR，已找到 {len(files)} 个文件"))
            last = time.monotonic()

    stage = Path(tempfile.mkdtemp(prefix=".vam-preflight-", dir=mount))
    links, folders, sources = {}, {stage}, {}
    try:
        notify(Progress(f"正在建立临时硬链接 · 0/{len(files)}", 0, len(files)))
        for index, (source, snap) in enumerate(files.items(), 1):
            link = stage / source.relative_to(library)
            try:
                if link.parent not in folders:
                    missing = []
                    parent = link.parent
                    while parent not in folders:
                        missing.append(parent)
                        parent = parent.parent
                    for parent in reversed(missing):
                        parent.mkdir()
                        folders.add(parent)
                os.link(snap.physical, link)
                links[link] = snap.content[:2]
                if fingerprint(link) != snap.content:
                    raise ValueError("创建硬链接时源文件已变化，请复扫")
                sources[source] = snap
            except (ValueError, OSError) as e:
                # Never run the scanner on a link whose source changed.
                if link in links:
                    raise RuntimeError(f"挂载身份校验失败：{source}") from e
                skip(source, "MountFailed", e)
            if index == len(files) or time.monotonic() - last > .15:
                notify(Progress(f"正在建立临时硬链接 · {index}/{len(files)}", index, len(files)))
                last = time.monotonic()
        yield stage, sources, skipped
    finally:
        errors = []
        notify(Progress(f"正在清理临时硬链接 · 0/{len(links)}", 0, len(links)))
        for index, (link, identity) in enumerate(links.items(), 1):
            try:
                if link.parent.resolve() != link.parent:
                    raise ValueError("临时目录指向已改变")
                info = link.lstat()
                if (info.st_dev, info.st_ino) != identity or info.st_nlink < 2:
                    raise ValueError("文件已被替换或成为最后一个硬链接，已保留")
                unlink_staged(link, info)
            except FileNotFoundError:
                pass
            except (OSError, ValueError) as e:
                errors.append(f"{link}：{e}")
            if index == len(links) or time.monotonic() - last > .15:
                notify(Progress(f"正在清理临时硬链接 · {index}/{len(links)}", index, len(links)))
                last = time.monotonic()
        for folder in sorted(folders, key=lambda f: len(f.parts), reverse=True):
            try:
                if folder.resolve() != folder:
                    raise ValueError("临时目录指向已改变")
                folder.rmdir()
            except FileNotFoundError:
                pass
            except (ValueError, OSError) as e:
                errors.append(f"{folder}：{e}")
        if errors:
            raise RuntimeError("临时挂载未完全清理，请检查 " + str(stage) + "\n" + "\n".join(errors[:4]))


def scan(game, notify, library=None):
    mount = game / "AddonPackages"
    if not mount.is_dir():
        raise ValueError("游戏目录中找不到 AddonPackages。")
    notify(Progress("正在统计待扫描的包…"))
    context = (stage_library(mount.resolve(), library, notify) if library is not None
               else nullcontext((mount, inventory(mount), [])))
    with context as (folder, before, skipped):
        result = scan_folder(game, folder, before, skipped, library, notify)
    return result


def run_preflight(cmd,cwd,total,notify):
    env = os.environ.copy()
    env["PSModulePath"] = str(Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/Modules")
    with subprocess.Popen(cmd, cwd=cwd, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                          creationflags=subprocess.CREATE_NO_WINDOW) as proc:
        tail = []
        for raw in proc.stdout:
            line = raw.decode("mbcs", errors="replace").strip()
            tail = (tail + [line])[-12:]
            match = re.match(r"Checked (\d+) / issues (\d+)", line)
            if match:
                notify(Progress(f"正在注册检查 · {match[1]}/{total}，发现 {match[2]} 条异常", int(match[1]), total))
            final_count = re.match(r"Checked (\d+) packages\. Issue rows (\d+)", line)
            if final_count:
                n = int(final_count[1])
                notify(Progress(f"注册检查结束 · 已扫描 {n} 个，发现 {final_count[2]} 条异常", n, total))
        code = proc.wait()
    if not any(s.startswith("Report: ") for s in tail) or code not in (0,1,2):
        raise RuntimeError("预检未完成。\n" + "\n".join(tail))
    return code


def scan_folder(game, folder, before, skipped, library, notify):
    reports = REPORTS_DIR
    reports.mkdir(parents=True,exist_ok=True)
    run = Path(tempfile.mkdtemp(prefix="GUI-", dir=reports))
    cmd = ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
           str(HERE / "VaM-Preflight.ps1"), "-GameRoot", str(game), "-ReportDir", str(run)]
    if library is not None:
        cmd += ["-PackageFolder", str(Path("AddonPackages") / folder.name), "-TemporaryHardLinks"]
    notify(Progress(f"正在注册检查 · 0/{len(before)}", 0, len(before)))
    code = run_preflight(cmd,game,len(before),notify)
    reports = [f for f in run.glob("VaM-*.csv") if not f.name.endswith("-issues.csv")]
    if len(reports) != 1:
        raise RuntimeError("预检报告缺失")
    if library is not None:
        # Persist original library locations, including paths quoted in duplicate diagnostics.
        full = reports[0]
        rewritten = full.with_suffix(".tmp")
        fields = ["Status","Code","Package","LinkTarget","Detail"]
        issues_file = full.with_name(full.stem + "-issues.csv")
        with full.open(encoding="utf-8-sig", newline="") as inp, rewritten.open("w",encoding="utf-8-sig",newline="") as out, issues_file.open("w",encoding="utf-8-sig",newline="") as bad:
            writers = [csv.DictWriter(f, fieldnames=fields) for f in (out,bad)]
            for writer in writers:
                writer.writeheader()
            reported = set()
            for row in csv.DictReader(inp):
                source = library / Path(row["Package"]).relative_to(game / "AddonPackages" / folder.name)
                reported.add(source)
                row["Package"] = str(source)
                row["LinkTarget"] = before[source].link if source in before else ""
                row["Detail"] = row["Detail"].replace(str(game / "AddonPackages" / folder.name), str(library)).replace(str(Path("AddonPackages") / folder.name),str(library))
                writers[0].writerow(row)
                if row["Status"] != "OK":
                    writers[1].writerow(row)
            for missing in before.keys() - reported:
                skipped.append(Issue(missing, ["MountFailed"], ["临时挂载未返回扫描结果，请复扫"], None))
            for item in skipped:
                row = dict(zip(fields, ("ISSUE",item.codes[0],str(item.path),"",item.reasons[0])))
                for writer in writers:
                    writer.writerow(row)
        rewritten.replace(full)
    issues, checked = {}, set()
    shared = defaultdict(set)
    for path, snap in before.items():
        shared[snap.physical].add(path)
    with reports[0].open(encoding="utf-8-sig", newline="") as f:
        for row in csv.DictReader(f):
            path = Path(row["Package"])
            c = row["Code"]
            if c not in ("DirectoryRead", "DirectoryLinkSkipped", "DirectoryVar", "MountFailed"):
                checked.add(path)
            if row["Status"] == "OK":
                continue
            issue = issues.setdefault(path, Issue(path, [], [], before.get(path)))
            if issue.snap and issue.snap.link and issue.snap.content is None and c in ("ScanLog", "Unreadable"):
                c = "BrokenLink"
            if c not in issue.codes:
                issue.codes.append(c)
            issue.reasons.append(row["Detail"])
    for item in issues.values():
        if not item.snap or "MountFailed" in item.codes or not item.path.is_relative_to(library or folder) or item.path.suffix.lower() != ".var" or any(c.startswith("Directory") for c in item.codes):
            item.note = "仅报告，无法确认可移动的 VAR"
        else:
            try:
                if inspect(item.path) != item.snap:
                    item.note = "扫描期间文件已变化，请重新扫描"
            except (OSError, RuntimeError):
                item.note = "路径已变化，请重新扫描"
    return list(issues.values()), shared, len(checked), run, 2 if skipped else code


def digest(path):
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1024*1024), b""):
            h.update(block)
    return h.digest()


def transfer(src, dst):
    """Windows rename never replaces an existing destination. Cross-volume copies
    are verified before removing a regular file from its original location."""
    if os.path.lexists(dst):
        raise FileExistsError(dst)
    same_volume = src.lstat().st_dev == dst.parent.stat().st_dev
    if src.is_symlink():
        target = src.resolve(strict=False)
        if same_volume and Path(os.readlink(src)).is_absolute():
            src.rename(dst)
        else:
            dst.symlink_to(target, target_is_directory=src.is_dir())
            try:
                src.unlink()
            except OSError:
                dst.unlink()
                raise
    elif same_volume:
        src.rename(dst)
    elif src.is_file():
        identity = fingerprint(src)
        with tempfile.NamedTemporaryFile(dir=dst.parent, prefix=".copy-", delete=False) as f:
            tmp = Path(f.name)
        try:
            shutil.copy2(src,tmp)
            if digest(src) != digest(tmp) or fingerprint(src) != identity:
                raise OSError("跨盘复制校验失败，源文件已保留")
            tmp.rename(dst)
            try:
                src.unlink()
            except OSError:
                dst.unlink()
                raise
        finally:
            tmp.unlink(missing_ok=True)
    else:
        raise ValueError("目录形式的 VAR 请选同一磁盘作为目标目录。")


def process_batch(items, mode, quarantine, mount, shared, notify):
    mount = mount.resolve(strict=True)
    quarantine = quarantine.resolve(strict=False)
    if quarantine.is_relative_to(mount):
        raise ValueError("目标目录必须在本次扫描目录之外。")
    for item in items:
        if item.snap and quarantine.is_relative_to(item.snap.physical):
            raise ValueError("目标目录不能位于选中的包内。")
    quarantine.mkdir(exist_ok=True,parents=True)
    batch = Path(tempfile.mkdtemp(prefix=datetime.now().strftime("%Y%m%d-%H%M%S-"),dir=quarantine))
    results = {}
    with (batch / "移动记录.csv").open("x",encoding="utf-8-sig",newline="") as f:
        log = csv.writer(f)
        log.writerow(["时间","结果","分类","挂载路径","扫描时源路径","移出路径","目标路径","详情"])
        for index, item in enumerate(items,1):
            src = dst = ""
            p, s = item.path, item.snap
            desc = ""
            def record(state, detail):
                log.writerow([datetime.now().isoformat(timespec="seconds"),state,item.category,
                              str(p),str(s.physical) if s else "",str(src),str(dst),detail])
                f.flush()
                os.fsync(f.fileno())
            try:
                if item.note or not s or not p.parent.resolve(strict=True).is_relative_to(mount) or p.suffix.lower() != ".var":
                    raise ValueError(item.note or "挂载位置已改变，请复扫")
                if inspect(p) != s:
                    raise ValueError("文件或链接在扫描后已改变，请复扫")
                real = mode == SOURCE and bool(s.link) and s.content is not None
                if real and s.physical.suffix.lower() != ".var":
                    raise ValueError("源文件扩展名异常，可选择只移出挂载项")
                if real and len(shared.get(s.physical, ())) > 1:
                    raise ValueError("同一源包有多个挂载项，请使用只移动挂载项模式")
                src = s.physical if real else p
                folder = batch / item.category
                folder.mkdir(exist_ok=True)
                dst = folder / src.name
                # Preserve the VaM UID even when two packages have identical names.
                n = 1
                while os.path.lexists(dst):
                    n += 1
                    sub = folder / f"同名-{n}"
                    sub.mkdir(exist_ok=True)
                    dst = sub / src.name
                record("准备", "源包缺失，仅移出失效链接" if s.link and s.content is None else mode)
                transfer(src,dst)
                if real:
                    try:
                        if fingerprint(p) != s.identity or os.readlink(p) != s.link:
                            raise ValueError("挂载链接已改变")
                        p.unlink()
                    except (ValueError,OSError) as e:
                        desc = f"源包已移动；挂载链接未清理：{e}"
                state = "部分完成" if desc else "已移动"
            except Exception as e:
                state, desc = "失败", str(e)
            record(state, desc)
            results[p] = (state,desc,str(dst))
            notify(Progress(f"正在移动 · {index}/{len(items)} · {p.name}", index, len(items)))
    return results,batch


@dataclass(frozen=True)
class RestorePair:
    source: Path
    kept: Path | None
    destination: Path
    source_stamp: tuple | None
    kept_stamp: tuple | None
    problem: str


def uid_key(name):
    parts = name.split(".")
    if len(parts) == 4 and parts[-1].lower() == "var":
        try:
            return (parts[0].casefold(), parts[1].casefold(), int(parts[2]))
        except ValueError:
            pass
    return None


def lookup_names(library, keys):
    found = defaultdict(list)
    def fail(error):
        raise error
    for folder, dirs, files in os.walk(library, onerror=fail):
        for name in dirs + files:
            key = uid_key(name)
            if key in keys:
                found[key].append(Path(folder, name))
        dirs[:] = [n for n in dirs if not (Path(folder,n).lstat().st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT)]
    return found


def load_pairs(batch, library):
    if not library.is_dir() or library.resolve() == batch.resolve() or batch.resolve().is_relative_to(library.resolve()):
        raise ValueError("请指定原素材库，并选择位于库外的隔离批次。")
    with (batch/"移动记录.csv").open(encoding="utf-8-sig", newline="") as f:
        records = list(csv.DictReader(f))
    inputs = {}
    for row in records:
        if row["结果"] != "已移动" or "包标识重复" not in row["分类"].split("、"):
            continue
        source, old = Path(row["目标路径"]), Path(row["移出路径"])
        if not (source.is_absolute() and old.is_absolute() and uid_key(old.name)):
            continue
        author, title, version, ext = old.name.split(".")
        dest = old.with_name(f"{author}.{title}_Classic.{version}.{ext}")
        inputs[source] = (old,dest)
    keys = {uid_key(p.name) for pair in inputs.values() for p in pair}
    matches = lookup_names(library, keys) if keys else {}
    pairs = []
    for source, (old,dest) in inputs.items():
        kept = None
        ss = ks = None
        reason = ""
        try:
            if (not source.resolve(strict=True).is_relative_to(batch.resolve()) or source.resolve()!=source
                or source.name != old.name or not source.is_file()):
                raise ValueError("隔离文件不匹配")
            if not old.parent.resolve(strict=True).is_relative_to(library.resolve()) or old.parent.resolve()!=old.parent:
                raise ValueError("原目录不在所选素材库内，或经过目录链接")
            keepers = matches.get(uid_key(old.name),[])
            if len(keepers)!=1 or keepers[0]==old:
                raise ValueError("无法唯一定位保留原名的另一份包")
            kept = keepers[0]
            if not kept.is_file() or kept.resolve()!=kept:
                raise ValueError("保留包不是素材库中的普通文件")
            classics = matches.get(uid_key(dest.name),[])
            if any(p!=dest for p in classics):
                raise ValueError("其他位置已有相同的 Classic 标识")
            if os.path.lexists(dest) and (not dest.is_file() or dest.resolve()!=dest):
                raise ValueError("目标不是普通文件")
            ss,ks = fingerprint(source),fingerprint(kept)
        except (OSError,ValueError,RuntimeError) as e:
            reason=str(e)
        pairs.append(RestorePair(source,kept,dest,ss,ks,reason))
    return pairs


def restore_pairs(game, library, batch, selected, notify):
    # Read the batch and library again after the user has reviewed the preview.
    fresh = {p.source:p for p in load_pairs(batch,library)}
    reports=REPORTS_DIR
    reports.mkdir(parents=True,exist_ok=True)
    run=Path(tempfile.mkdtemp(prefix="Classic-",dir=reports))
    ready, result = [], {}
    planned=defaultdict(int)
    for p in selected:
        planned[uid_key(p.destination.name)]+=1
    for i,p in enumerate(selected,1):
        notify(Progress(f"放回普通版 · {i}/{len(selected)} · {p.source.name}",i,len(selected)))
        tmp=None
        try:
            if planned[uid_key(p.destination.name)]!=1:
                raise ValueError("本批多个项目会生成相同的新标识，请每个标识仅选一份")
            if p.problem or fresh.get(p.source)!=p or fingerprint(p.source)!=p.source_stamp or fingerprint(p.kept)!=p.kept_stamp:
                raise ValueError("包或路径已改变，请重新预览")
            if os.path.lexists(p.destination):
                if p.destination.resolve()!=p.destination or digest(p.destination)!=digest(p.source):
                    raise ValueError("目标已有不同文件，已跳过")
                action="已有相同副本"
            else:
                with tempfile.NamedTemporaryFile(dir=p.destination.parent,prefix=".vam-restore-",suffix=".tmp",delete=False) as f:
                    tmp=Path(f.name)
                shutil.copy2(p.source,tmp)
                if fingerprint(p.source)!=p.source_stamp or digest(p.source)!=digest(tmp):
                    raise ValueError("复制校验失败")
                tmp.rename(p.destination)  # Windows refuses to overwrite an existing name.
                action="已放回"
            ready.append(p)
            result[p]=[action,"未验证",""]
        except (OSError,ValueError) as e:
            result[p]=["跳过","未验证",str(e)]
        finally:
            if tmp:
                tmp.unlink(missing_ok=True)
    report=run/"逐对修复结果.csv"
    def save():
        with report.open("w",encoding="utf-8-sig",newline="") as f:
            w=csv.writer(f)
            w.writerow(["隔离原件","库中保留原名","普通版放回位置","复制结果","共同注册","详情"])
            for pair in selected:
                w.writerow([pair.source,pair.kept,pair.destination,*result[pair]])
    save()
    if ready:
        try:
            paths=[v for p in ready for v in (p.kept,p.destination)]
            expected={path:fingerprint(path) for path in paths}
            manifest=run/"待复扫路径.txt"
            manifest.write_text("\n".join(map(str,paths)),encoding="utf-8-sig")
            cmd=["powershell.exe","-NoProfile","-ExecutionPolicy","Bypass","-File",str(HERE/"VaM-Preflight.ps1"),
                 "-GameRoot",str(game),"-ReportDir",str(run),"-PairList",str(manifest),"-LibraryRoot",str(library)]
            run_preflight(cmd,library,len(paths),notify)
            reports=list(f for f in run.glob("VaM-*.csv") if not f.name.endswith("-issues.csv"))
            if len(reports)!=1:
                raise ValueError("缺少本次注册报告")
            rows=defaultdict(list)
            with reports[0].open(encoding="utf-8-sig",newline="") as f:
                for row in csv.DictReader(f):
                    rows[Path(row["Package"])].append(row)
            names=lookup_names(library,{uid_key(v.name) for v in paths})
            archive=archive_mode(run)
            for p in ready:
                details=[]
                for path in (p.kept,p.destination):
                    entries=rows[path]
                    if len(entries)!=1 or entries[0]["Code"]!=("ArchiveChecked" if archive else "Registered") or entries[0]["Status"]!="OK":
                        details.append(f"{path.name}：" + ("；".join(r["Code"]+" "+r["Detail"] for r in entries) or "缺少记录"))
                    if names[uid_key(path.name)]!=[path] or fingerprint(path)!=expected[path]:
                        details.append(f"{path.name}：复扫期间文件或同标识清单变化")
                result[p][1:]=["未通过" if details else ("仅归档检查通过" if archive else "通过"),"；".join(details)]
        except Exception as e:
            for p in ready:
                result[p][1:]=["未验证",str(e)]
        save()
    return result,run




class DisplayVar(tk.StringVar):
    """Keep the source text so switching languages also updates existing results."""
    def __init__(self, window, value):
        self.window=window
        self.source=value
        super().__init__(master=window.root,value=window.t(value))

    def set(self, value):
        self.source=value
        super().set(self.window.t(value))


class Window:
    def __init__(self, root):
        self.root = root
        prefs=read_settings()
        self.export_mode=tk.StringVar(root,value=prefs.get("export","zh") if prefs.get("export") in ("zh","en","both") else "zh")
        self.language=tk.StringVar(root,value="en" if prefs.get("language")=="en" else "zh")
        root.title("VaM 异常包管理")
        root.geometry("1090x740")
        root.minsize(760,540)
        self.messages = queue.Queue()
        self.busy = False
        self.row_states={}
        self.data = {}
        self.selected = set()
        self.shared = {}
        self.report = None
        self.scanned_game = None
        self.scanned_library = None
        discovered=next((str(p) for p in (APP_DIR,APP_DIR.parent,Path.cwd()) if (p/"VaM.exe").is_file()),"")
        game_path=str(prefs.get("game") or discovered)
        library_path=str(Path(game_path)/"VaM Box") if game_path and (Path(game_path)/"VaM Box").is_dir() else ""
        self.library=tk.StringVar(value=prefs.get("library") or library_path)
        self.game=tk.StringVar(value=game_path)
        self.dest=tk.StringVar(value=prefs.get("destination") or (str(Path(game_path).parent/"VaM-Quarantine") if game_path else ""))
        self.mode = tk.StringVar(value=SOURCE)
        self.status = DisplayVar(self,"选择游戏目录，然后扫描当前挂载的 VAR。")
        self.total = DisplayVar(self,"已勾选 0 个")
        frame = ttk.Frame(root,padding=16)
        frame.pack(fill="both",expand=True)
        frame.columnconfigure(1,weight=1)
        frame.rowconfigure(5,weight=1)
        self.controls = []
        for r,label,var in ((0,"VaM 游戏目录",self.game),(1,"VAR 素材库目录",self.library),(2,"移动目标目录",self.dest)):
            ttk.Label(frame,text=label).grid(row=r,column=0,sticky="w",padx=(0,12))
            edit=ttk.Entry(frame,textvariable=var)
            edit.grid(row=r,column=1,sticky="ew",pady=4)
            browse=ttk.Button(frame,text="浏览…",command=lambda v=var:self.browse(v))
            browse.grid(row=r,column=2,padx=(8,0))
            self.controls.extend([edit,browse])
        ttk.Label(frame,text="链接处理方式").grid(row=3,column=0,sticky="w")
        self.mode_display=tk.StringVar(root,value=self.mode.get())
        self.choice=ttk.Combobox(frame,textvariable=self.mode_display,values=(SOURCE,MOUNT),state="readonly")
        self.choice.grid(row=3,column=1,sticky="ew",pady=4)
        bar=ttk.Frame(frame)
        bar.grid(row=4,column=0,columnspan=3,sticky="ew",pady=8)
        for text,cmd in (("扫描素材库（临时硬链接）",lambda:self.start_scan(True)),("扫描当前挂载",self.start_scan),("全选",lambda:self.select(True)),("清空勾选",lambda:self.select(False)),("修复重复标识…",self.choose_restore_batch),("打开扫描报告",self.open_report)):
            btn=ttk.Button(bar,text=text,command=cmd)
            btn.pack(side="left",padx=(0,6))
            self.controls.append(btn)
        ttk.Label(bar,textvariable=self.total).pack(side="right")
        listframe=ttk.Frame(frame)
        listframe.grid(row=5,column=0,columnspan=3,sticky="nsew")
        self.tree=ttk.Treeview(listframe,columns=("check","type","name","kind","state"),show="headings",selectmode="browse")
        for c,title,w in (("check","勾选",52),("type","错误分类",160),("name","VAR 包名",350),("kind","挂载形式",85),("state","状态",100)):
            self.tree.heading(c,text=title)
            self.tree.column(c,width=w,minwidth=45,stretch=c in ("name","type","state"))
        scroll=ttk.Scrollbar(listframe,command=self.tree.yview)
        self.tree.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right",fill="y")
        self.tree.pack(fill="both",expand=True)
        self.tree.bind("<Button-1>",self.click)
        self.tree.bind("<space>",lambda e:self.toggle(self.tree.focus()))
        self.tree.bind("<<TreeviewSelect>>",lambda e:self.details())
        self.detailsbox=tk.Text(frame,height=6,wrap="word",state="disabled")
        self.detailsbox.grid(row=6,column=0,columnspan=3,sticky="ew",pady=8)
        self.movebtn=ttk.Button(frame,text="按错误分类移动勾选项…",command=self.move,state="disabled")
        self.movebtn.grid(row=8,column=2,sticky="e")
        ttk.Label(frame,textvariable=self.status,wraplength=650).grid(row=8,column=0,columnspan=2,sticky="w")
        progressrow=ttk.Frame(frame)
        progressrow.grid(row=7,column=0,columnspan=3,sticky="ew",pady=(2,8))
        self.progress=ttk.Progressbar(progressrow,maximum=100)
        self.progress.pack(side="left",fill="x",expand=True)
        self.percent=DisplayVar(self,"待扫描")
        ttk.Label(progressrow,textvariable=self.percent,width=9,anchor="e").pack(side="right")
        self.library.trace_add("write",lambda *a:self.invalidate())
        self.game.trace_add("write",lambda *a:self.invalidate())
        self.mode.trace_add("write",lambda *a:self.sync_mode())
        self.choice.bind("<<ComboboxSelected>>",lambda e:self.mode.set((SOURCE,MOUNT)[self.choice.current()]))
        self.last_csv=None
        self.static_text={}
        for parent in (frame,bar):
            for widget in parent.winfo_children():
                if isinstance(widget,(ttk.Button,ttk.Label)) and widget.cget("text") and not widget.cget("textvariable"):
                    self.static_text[widget]=str(widget.cget("text"))
        self.headings={k:self.tree.heading(k,"text") for k in self.tree["columns"]}
        self.apply_language()
        root.after(120,self.poll)
        root.protocol("WM_DELETE_WINDOW",self.close)

    def t(self,value):
        return english(value) if self.language.get()=="en" else value

    def remember(self):
        try:
            save_settings(dict(export=self.export_mode.get(),language=self.language.get(),
                               game=self.game.get(),library=self.library.get(),destination=self.dest.get()))
        except OSError as e:
            self.error("设置保存失败",str(e))

    def change_language(self):
        self.apply_language()
        self.remember()

    def sync_mode(self):
        self.mode_display.set(self.t(self.mode.get()))
        self.details()

    def apply_language(self):
        self.root.title(self.t("VaM 异常包管理"))
        menu=tk.Menu(self.root)
        langs=tk.Menu(menu,tearoff=False)
        for code,label in (("zh","简体中文"),("en","English")):
            langs.add_radiobutton(label=label,variable=self.language,value=code,command=self.change_language)
        menu.add_cascade(label="语言 / Language",menu=langs)
        exports=tk.Menu(menu,tearoff=False)
        for code,label in (("zh","中文 CSV"),("en","English CSV"),("both","中文 + English CSV")):
            exports.add_radiobutton(label=label,variable=self.export_mode,value=code,command=self.remember)
        exports.add_separator()
        exports.add_command(label=self.t("转换历史记录…"),command=lambda:self.export_records(self.export_mode.get()))
        menu.add_cascade(label=self.t("记录导出"),menu=exports)
        previous=getattr(self,"menubar",None)
        self.root.configure(menu=menu)
        self.menubar=menu
        if previous:
            previous.destroy()
        for widget,text in self.static_text.items():
            widget.configure(text=self.t(text))
        for key,text in self.headings.items():
            self.tree.heading(key,text=self.t(text))
        self.choice.configure(values=tuple(self.t(v) for v in (SOURCE,MOUNT)))
        self.sync_mode()
        for var in (self.percent,self.status,self.total):
            var.set(var.source)
        for i,item in self.data.items():
            self.render_row(i,item)

    def render_row(self,i,item):
        kind=("素材库文件" if self.scanned_library and item.snap else "失效链接" if item.snap and item.snap.link and item.snap.content is None
              else "符号链接" if item.snap and item.snap.link else "本地项目")
        category=", ".join(self.t(CATEGORIES.get(c,"其他异常")) for c in item.codes) if self.language.get()=="en" else item.category
        state=self.row_states.get(i,"仅报告" if item.note else "待处理")
        self.tree.item(i,values=("—" if item.note else "☑" if i in self.selected else "☐",
                                category,item.path.name,self.t(kind),self.t(state)))

    def export_records(self,lang):
        if self.busy:
            self.info("操作进行中","请等待当前操作完成。")
            return
        initial=self.last_csv.parent if self.last_csv else self.report or REPORTS_DIR
        opts={"initialdir":initial}
        if self.last_csv:
            opts["initialfile"]=self.last_csv.name
        chosen=filedialog.askopenfilename(parent=self.root,title=self.t("选择原始记录 CSV"),
                                          filetypes=[("CSV","*.csv")],**opts)
        if not chosen:
            return
        source=Path(chosen)
        name=filedialog.asksaveasfilename(parent=self.root,title=self.t("保存导出表格"),
                initialdir=source.parent,initialfile=f"{source.stem}-{lang}.csv",
                defaultextension=".csv",filetypes=[("CSV","*.csv")])
        if not name:
            return
        try:
            export_csv(source,Path(name),lang)
        except (ValueError,OSError,csv.Error) as e:
            self.error("导出失败",str(e))
            return
        self.info("导出完成",name)

    def info(self,title,text):
        messagebox.showinfo(self.t(title),self.t(text))

    def error(self,title,text):
        messagebox.showerror(self.t(title),self.t(text))

    def invalidate(self):
        self.scanned_game=None
        self.scanned_library=None
        if self.mode.get()=="移动素材库中的勾选项":
            self.mode.set(SOURCE)
        self.choice.configure(state="readonly")
        self.show_progress(Progress("请选择扫描方式。",0,1))
        self.select(False)
        self.tree.delete(*self.tree.get_children())
        self.data.clear()
        self.row_states.clear()
        self.report=None
        self.last_csv=None
        self.details()
        self.status.set("请选择扫描方式。")

    def browse(self,var):
        folder=filedialog.askdirectory(parent=self.root,title=self.t("选择目录"),initialdir=var.get() if Path(var.get()).is_dir() else None)
        if folder:
            var.set(str(Path(folder)))

    def refresh(self):
        self.total.set(f"已勾选 {len(self.selected)} 个")
        self.movebtn.configure(state="normal" if self.selected and not self.busy and self.scanned_game else "disabled")

    def toggle(self,i):
        if i in self.data and not self.data[i].note and not self.busy:
            if i in self.selected:
                self.selected.remove(i)
            else:
                self.selected.add(i)
            self.tree.set(i,"check","☑" if i in self.selected else "☐")
            self.refresh()

    def click(self,e):
        if self.tree.identify_column(e.x)=="#1":
            self.toggle(self.tree.identify_row(e.y))

    def select(self,all_items):
        self.selected={i for i,v in self.data.items() if not v.note} if all_items else set()
        for i,v in self.data.items():
            self.tree.set(i,"check","—" if v.note else "☑" if i in self.selected else "☐")
        self.refresh()

    def details(self):
        item=self.data.get(self.tree.focus())
        text=""
        if item:
            src=item.snap.physical if item.snap else "未定位"
            label="素材库位置" if self.scanned_library else "挂载位置"
            text=f"{self.t(label)}　{item.path}\n{self.t('源包位置')}　{src}\n"+"\n".join(self.t(reason) for reason in item.reasons)
            if item.note:
                text+="\n"+self.t(item.note)
        self.detailsbox.configure(state="normal")
        self.detailsbox.delete("1.0","end")
        self.detailsbox.insert("1.0",text)
        self.detailsbox.configure(state="disabled")

    def open_report(self):
        if self.report:
            os.startfile(self.report)
        else:
            self.info("扫描报告","完成扫描后可打开本次报告目录。")

    def run(self,fn,done,records=None):
        export_lang=self.export_mode.get()
        self.busy=True
        for w in self.controls:
            w.configure(state="disabled")
        self.choice.configure(state="disabled")
        self.refresh()
        def worker():
            try:
                notify=lambda t:self.messages.put(("progress",t))
                result=fn(notify)
                errors=[]
                if records:
                    notify(Progress("正在自动导出记录…"))
                    for source in records(result):
                        try:
                            target=source.with_name(f"{source.stem}-{export_lang}.csv")
                            export_csv(source,target,export_lang)
                        except (OSError,csv.Error,ValueError) as e:
                            errors.append(f"{source}: {e}")
                self.messages.put(("done",done,result,errors))
            except Exception as e:
                self.messages.put(("error",str(e)))
        threading.Thread(target=worker,daemon=True).start()

    def show_progress(self, event):
        self.status.set(event.text)
        if event.total is None:
            if str(self.progress["mode"])!="indeterminate":
                self.progress.configure(mode="indeterminate")
                self.progress.start(24)
            self.percent.set("进行中")
        else:
            self.progress.stop()
            percent=min(100,round(100*event.current/max(1,event.total)))
            self.progress.configure(mode="determinate",value=percent)
            self.percent.set(f"{percent}%")

    def poll(self):
        while not self.messages.empty():
            msg=self.messages.get()
            if msg[0]=="progress":
                self.show_progress(msg[1] if isinstance(msg[1],Progress) else Progress(msg[1]))
                continue
            self.busy=False
            for w in self.controls:
                w.configure(state="normal")
            self.choice.configure(state="disabled" if self.scanned_library else "readonly")
            self.progress.stop()
            self.progress.configure(mode="determinate")
            if msg[0]=="error":
                self.percent.set("未完成")
                self.status.set("操作未完成")
                self.error("操作未完成",msg[1])
            else:
                self.progress.configure(value=100)
                self.percent.set("100%")
                msg[1](msg[2])
                if msg[3]:
                    self.error("导出失败","\n".join(msg[3]))
            self.refresh()
        self.root.after(120,self.poll)

    def start_scan(self, use_library=False):
        if use_library and (not self.library.get().strip() or not Path(self.library.get()).is_absolute()):
            self.error("素材库目录","请选择素材库的绝对路径。")
            return
        library=Path(self.library.get()).resolve() if use_library else None
        if not self.game.get().strip() or not Path(self.game.get()).is_absolute():
            self.error("VaM 游戏目录","请选择游戏根目录。")
            return
        self.remember()
        game=Path(self.game.get()).resolve()
        self.invalidate()
        self.status.set("正在核对挂载列表并启动游戏预检…")
        def done(result):
            issues,self.shared,n,self.report,code=result
            self.scanned_game=game
            self.scanned_library=library
            if library:
                self.mode.set("移动素材库中的勾选项")
                self.choice.configure(state="disabled")
            for k,item in enumerate(sorted(issues,key=lambda x:("DuplicateEntry" not in x.codes,x.path.name.casefold()))):
                i=str(k)
                self.data[i]=item
                self.tree.insert("","end",iid=i)
                self.render_row(i,item)
            self.last_csv=next((p for p in report_records(self.report) if not p.name.endswith("-issues.csv")),None)
            if self.data:
                self.tree.focus("0")
                self.tree.selection_set("0")
            self.status.set(f"已检查 {n} 个包，列出 {len(issues)} 个异常项目。" + (" 有跳过的项目，或挂载为空。" if code==2 else ""))
            if archive_mode(self.report):
                self.status.set(self.status.source+"\n兼容模式：仅检查归档结构。")
        self.run(lambda tell:scan(game,tell,library),done,lambda result:report_records(result[3]))

    def choose_restore_batch(self):
        library=Path(self.library.get()).resolve()
        game=Path(self.game.get()).resolve()
        base=Path(self.dest.get())
        picked=filedialog.askopenfilename(parent=self.root,title=self.t("选择隔离批次的移动记录.csv"),
                 initialdir=base if base.is_dir() else None,filetypes=[(self.t("移动记录"),"移动记录.csv")])
        if not picked:
            return
        batch=Path(picked).resolve().parent
        self.status.set("正在从移动记录和素材库核对每一对包…")
        self.run(lambda tell:load_pairs(batch,library),lambda pairs:self.restore_dialog(game,library,batch,pairs))

    def restore_dialog(self,game,library,batch,pairs):
        if not pairs:
            self.info("修复包标识","这份移动记录中没有已隔离的重复标识包。")
            return
        dlg=tk.Toplevel(self.root)
        dlg.title(self.t("修复包标识重复"))
        dlg.geometry("1010x540")
        dlg.transient(self.root)
        dlg.grab_set()
        frame=ttk.Frame(dlg,padding=14)
        frame.pack(fill="both",expand=True)
        ttk.Label(frame,text=self.t(f"隔离批次　{batch.name}　｜　普通版加 _Classic，复制回移动记录中的原目录")).pack(anchor="w")
        bar=ttk.Frame(frame)
        bar.pack(fill="x",pady=8)
        ttk.Label(frame,text=self.t("依赖仍按原 UID 解析。要在旧场景使用 _Classic，请重新选择该版本并另存场景。"),wraplength=930).pack(anchor="w")
        picked=set()
        counter=DisplayVar(self,"已勾选 0 对")
        table=ttk.Treeview(frame,columns=("pick","old","new","state"),show="headings",selectmode="browse",height=12)
        for key,label,width in (("pick","勾选",48),("old","库中保留的包名",280),("new","普通版新包名",320),("state","状态",150)):
            table.heading(key,text=self.t(label))
            table.column(key,width=width,stretch=key!="pick")
        def update():
            for i,p in enumerate(pairs):
                table.set(str(i),"pick","—" if p.problem else "☑" if i in picked else "☐")
            counter.set(f"已勾选 {len(picked)} 对")
            execute.configure(state="normal" if picked else "disabled")
        def choose_bage():
            picked.clear()
            picked.update(i for i,p in enumerate(pairs) if not p.problem and re.fullmatch(r"BaGe\.VAM_BaGe_Shoe\d+\.\d+\.var",p.source.name,re.I))
            update()
        def toggle(i):
            if i and not pairs[int(i)].problem:
                k=int(i)
                if k in picked: picked.remove(k)
                else: picked.add(k)
                update()
        ttk.Button(bar,text=self.t("仅勾选 BaGe 鞋包"),command=choose_bage).pack(side="left")
        ttk.Label(bar,textvariable=counter).pack(side="right")
        scroll=ttk.Scrollbar(frame,command=table.yview)
        scroll.pack(side="right",fill="y")
        table.configure(yscrollcommand=scroll.set)
        table.pack(fill="both",expand=True)
        for i,p in enumerate(pairs):
            table.insert("","end",iid=str(i),values=("—" if p.problem else "☐",p.source.name,p.destination.name,
                self.t(p.problem or ("已有目标，将校验内容" if p.destination.exists() else "待放回"))))
        info=tk.StringVar()
        def details(_=None):
            if table.focus():
                p=pairs[int(table.focus())]
                info.set(f"{self.t('隔离原件')}　{p.source}\n{self.t('保留原名')}　{p.kept or self.t('未定位')}\n{self.t('放回位置')}　{p.destination}\n{self.t(p.problem)}")
        ttk.Label(frame,textvariable=info,wraplength=935).pack(fill="x",pady=8)
        table.bind("<<TreeviewSelect>>",details)
        table.bind("<space>",lambda e:toggle(table.focus()))
        table.bind("<Button-1>",lambda e:toggle(table.identify_row(e.y)) if table.identify_column(e.x)=="#1" else None)
        def execute_selected():
            selected=[pairs[i] for i in sorted(picked)]
            if not selected:
                return
            dlg.destroy()
            self.invalidate()
            self.status.set("正在检查所选包和目标路径…")
            def done(out):
                results,self.report=out
                self.last_csv=self.report/"逐对修复结果.csv"
                passed=sum(r[1]=="通过" for r in results.values())
                self.status.set(f"共存验证通过 {passed}/{len(results)} 对。可打开扫描报告查看逐对结果。")
                if archive_mode(self.report):
                    checked=sum(r[1]=="仅归档检查通过" for r in results.values())
                    self.status.set(f"兼容模式：{checked}/{len(results)} 对归档检查通过，游戏注册待验证。")
                self.info("复扫结果",self.status.get()+"\n\n"+str(self.report/"逐对修复结果.csv"))
            self.run(lambda tell:restore_pairs(game,library,batch,selected,tell),done,lambda result:report_records(result[1]))
        execute=ttk.Button(frame,text=self.t("复制回原目录并复扫所选两版"),command=execute_selected,state="disabled")
        execute.pack(anchor="e")
        table.focus("0")
        table.selection_set("0")
        details()


    def move(self):
        if not self.selected or self.busy:
            return
        if not self.dest.get().strip() or not Path(self.dest.get()).is_absolute():
            self.error("移动目标","请选择绝对路径。")
            return
        dest=Path(self.dest.get()).resolve()
        items=[v for i,v in self.data.items() if i in self.selected]
        mode=self.mode.get()
        detail=("素材库中的源 VAR 将移至目标目录，随后移除当前挂载链接。其他引用该源路径的库或游戏可能受影响。失效链接只移走链接本身。"
                if mode==SOURCE else "符号链接会移出当前挂载目录，Box 以后可能重新生成。普通 VAR 文件将直接移动。")
        if self.scanned_library:
            mode=MOUNT
            detail="将移动素材库中勾选的文件。若素材库条目本身是符号链接，仅移动该链接。"
            if dest.is_relative_to((self.scanned_game/"AddonPackages").resolve()):
                self.error("移动目标","请在游戏的 AddonPackages 之外选择隔离目录。")
                return
        if not messagebox.askokcancel(self.t("确认分类移动"),self.t(f"将处理 {len(items)} 个项目。\n\n{detail}\n\n目标：{dest}\n将在目标下按批次和错误类型分目录保存。"),default="cancel"):
            return
        mount=self.scanned_library or self.scanned_game/"AddonPackages"
        def done(result):
            outcomes,batch=result
            self.last_csv=batch/"移动记录.csv"
            for i,v in self.data.items():
                if v.path in outcomes:
                    state,why,target=outcomes[v.path]
                    v.note="\n".join(v for v in (state,why,f"计划目标　{target}") if v)
                    self.row_states[i]=state
                    self.tree.set(i,"state",self.t(state))
            self.select(False)
            self.details()
            moved=sum(s=="已移动" for s,_,_ in outcomes.values())
            self.status.set(f"已移动 {moved}/{len(items)} 个。可重新扫描核对。")
            self.info("移动结果",f"已移动 {moved}/{len(items)} 个。\n其余项目可点选查看原因。\n\n移动记录：{batch / '移动记录.csv'}")
        self.remember()
        self.run(lambda tell:process_batch(items,mode,dest,mount,self.shared,tell),done,lambda result:[result[1]/"移动记录.csv"])

    def close(self):
        if self.busy:
            self.info("操作进行中","请等待当前操作完成再关闭窗口。")
        else:
            self.remember()
            self.root.destroy()


if __name__=="__main__":
    root=tk.Tk()
    Window(root)
    root.mainloop()



