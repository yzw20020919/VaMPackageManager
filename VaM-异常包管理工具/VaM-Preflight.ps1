param(
    [string]$GameRoot = (Get-Location).Path,
    [string]$ReportDir = (Join-Path $PSScriptRoot 'VaM-Reports'),
    [string]$PackageFolder = 'AddonPackages',
    [int]$ZipCodePage = 65001,
    [switch]$TemporaryHardLinks,
    [string]$PairList,
    [string]$LibraryRoot
)
# Use a fresh Windows PowerShell 5.1 process for isolated assembly loading.
$ErrorActionPreference = 'Stop'
if ($PSVersionTable.PSEdition -ne 'Desktop') { throw 'Run with Windows powershell.exe (5.1).' }
$root = (Resolve-Path -LiteralPath $GameRoot).ProviderPath
$managed = Join-Path $root 'VaM_Data\Managed'
$dll = Join-Path $managed 'Assembly-CSharp.dll'
if (![IO.File]::Exists($dll)) { throw "所选目录中找不到 VaM_Data\Managed\Assembly-CSharp.dll。请选择包含 VaM.exe 的游戏根目录：$root" }
$verifiedBuilds = @(
    'B368D7A6BF3C2A51861741D26C13A0E92E687DB55C99C6285320717D7E4978DB'
    '16B541C725167619D5BB104E3BE5E2FFA6EE67EB0B579818F66859D3FA07F9A3'
)
$buildHash = (Get-FileHash -LiteralPath $dll -Algorithm SHA256).Hash
function Get-RegistrationProfile($managed,$dll) {
    # Different game builds can carry the same file manager. Compare the managed
    # structures and implementation used by this adapter, ignoring PE timestamps and MVIDs.
    $signature = [Text.StringBuilder]::new()
    foreach ($dep in 'Mono.Cecil.dll','ICSharpCode.SharpZipLib.dll','UnityEngine.CoreModule.dll','UnityEngine.dll') {
        [void]$signature.AppendLine((Get-FileHash -LiteralPath (Join-Path $managed $dep)).Hash)
    }
    [void][Reflection.Assembly]::LoadFrom((Join-Path $managed 'Mono.Cecil.dll'))
    $image = [Mono.Cecil.ModuleDefinition]::ReadModule($dll)
    $types = @($image.Types | Where-Object { $_.Namespace -eq 'MVR.FileManagement' })
    if (!$types.Count) { return '' }
    foreach ($type in $types) {
        [void]$signature.AppendLine("$($type.FullName) $($type.BaseType) $($type.Attributes)")
        foreach ($field in $type.Fields) { [void]$signature.AppendLine("$($field.FullName) $($field.Attributes)") }
        foreach ($method in $type.Methods) {
            [void]$signature.AppendLine("$($method.FullName) $($method.Attributes)")
            if (!$method.HasBody) { continue }
            foreach ($v in $method.Body.Variables) { [void]$signature.AppendLine($v.VariableType.FullName) }
            foreach ($h in $method.Body.ExceptionHandlers) {
                [void]$signature.AppendLine("$($h.HandlerType) $($h.CatchType) $($h.TryStart.Offset) $($h.TryEnd.Offset) $($h.HandlerStart.Offset) $($h.HandlerEnd.Offset)")
            }
            foreach ($ins in $method.Body.Instructions) { [void]$signature.AppendLine($ins.ToString()) }
        }
    }
    $sha=[Security.Cryptography.SHA256]::Create()
    try { return [BitConverter]::ToString($sha.ComputeHash([Text.Encoding]::UTF8.GetBytes($signature.ToString()))).Replace('-','') }
    finally { $sha.Dispose() }
}

$archiveOnly = $buildHash -notin $verifiedBuilds
if ($archiveOnly) {
    try {
        $profile = Get-RegistrationProfile $managed $dll
        $archiveOnly = $profile -notin @(
            'D60D9E731EDDC5290934C9B285F8BF4E7FE8F11C17A286909F4E679F79949E39'
            'FBFB0819B0BEB1E649E92E7EE39A5E375855C764053EFB1E298D688A29734B57'
        )
    } catch { $archiveOnly = $true }
}
if ([IO.Path]::IsPathRooted($PackageFolder) -or $PackageFolder -match '(^|[\\/])\.\.([\\/]|$)') { throw 'PackageFolder must be relative to GameRoot.' }
$ReportDir = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($ReportDir)
$scanRoot = $root
if ($PairList) {
    $scanRoot = (Resolve-Path -LiteralPath $LibraryRoot).ProviderPath
    $pairPaths = @(Get-Content -LiteralPath $PairList -Encoding UTF8)
    if (!$pairPaths.Count) { throw "所选包清单为空" }
}
if (!$PairList -and !(Test-Path -LiteralPath (Join-Path $root $PackageFolder) -PathType Container)) { throw 'Package folder unavailable.' }

# Adapt only the Unity host services in an in-memory copy. Leave entry creation,
# dictionary insertion and the ZIP reader in the installed game assemblies.
if ($archiveOnly) {
    Add-Type -AssemblyName System.IO.Compression
    Write-Host "ScanMode: Archive"
} else {
    Write-Host "ScanMode: Game"
    [void][Reflection.Assembly]::LoadFrom((Join-Path $managed 'Mono.Cecil.dll'))
    $cecilResolver = New-Object Mono.Cecil.DefaultAssemblyResolver
    $cecilResolver.AddSearchDirectory($managed)
    $params = New-Object Mono.Cecil.ReaderParameters
    $params.AssemblyResolver = $cecilResolver
    $asm = [Mono.Cecil.AssemblyDefinition]::ReadAssembly($dll,$params)
    $module = $asm.MainModule
    $fmDef = $module.GetType('MVR.FileManagement.FileManager')
    $vpDef = $module.GetType('MVR.FileManagement.VarPackage')
    foreach ($method in @($fmDef.Methods | Where-Object Name -eq RegisterPackage) + @($vpDef.Methods | Where-Object Name -eq Scan)) {
        foreach ($ins in $method.Body.Instructions) {
            if ($ins.OpCode.Code -ne 'Call') { continue }
            switch -Wildcard ($ins.Operand.FullName) {
                '*GlobalStopwatch::GetElapsedMilliseconds()*' {
                    $ins.OpCode = [Mono.Cecil.Cil.OpCodes]::Ldc_R4
                    $ins.Operand = [single]0
                }
                '*VarPackage::SyncJSONCache()*' {
                    $ins.OpCode = [Mono.Cecil.Cil.OpCodes]::Pop
                    $ins.Operand = $null
                }
                '*::LogError(*)' {
                    $type = if ($ins.Operand.Parameters[0].ParameterType.FullName -eq 'System.String') { [string] } else { [object] }
                    $ins.Operand = $module.Import([Console].GetMethod('WriteLine', [type[]]@($type)))
                }
            }
        }
    }
    $buffer = New-Object IO.MemoryStream
    $asm.Write($buffer)
    $binary = $buffer.ToArray()
    $buffer.Dispose()
    # LoadFrom gives the CLR the game's dependency probe directory.
    [void][Reflection.Assembly]::LoadFrom((Join-Path $managed 'UnityEngine.CoreModule.dll'))
    [void][Reflection.Assembly]::LoadFrom((Join-Path $managed 'UnityEngine.dll'))
    [void][Reflection.Assembly]::LoadFrom((Join-Path $managed 'ICSharpCode.SharpZipLib.dll'))
    [ICSharpCode.SharpZipLib.Zip.ZipConstants]::DefaultCodePage = $ZipCodePage
    $resolver = [ResolveEventHandler]{
        param($sender,$eventArgs)
        $name = ([Reflection.AssemblyName]$eventArgs.Name).Name
        if ($name -eq 'Assembly-CSharp') { return $game }
        $path = Join-Path $managed ($name + '.dll')
        if ([IO.File]::Exists($path)) { return [Reflection.Assembly]::LoadFrom($path) }
        return $null
    }
    [AppDomain]::CurrentDomain.add_AssemblyResolve($resolver)
    $game = [Reflection.Assembly]::Load($binary)
    $fm = $game.GetType('MVR.FileManagement.FileManager',$true)
    $flags = [Reflection.BindingFlags]'NonPublic,Static'
    $register = $fm.GetMethod('RegisterPackage',$flags)
    $getUid = $fm.GetMethod('packagePathToUid',$flags)
    $stores = foreach ($name in ('packagesByUid','packagesByPath','packageGroups','enabledPackages','allVarFileEntries','allVarDirectoryEntries','uidToVarFileEntry','pathToVarFileEntry','uidToVarDirectoryEntry','pathToVarDirectoryEntry','varPackagePathToRootVarDirectory')) {
        $field = $fm.GetField($name,$flags)
        $store = [Activator]::CreateInstance($field.FieldType)
        $field.SetValue($null,$store)
        Write-Output -NoEnumerate $store
    }
}
$owners = New-Object 'System.Collections.Generic.Dictionary[string,string]'
$versions = New-Object 'System.Collections.Generic.Dictionary[string,string]'
function Find-Collision($entries, $archive) {
    $uids = New-Object 'System.Collections.Generic.Dictionary[string,int]'
    $paths = New-Object 'System.Collections.Generic.Dictionary[string,int]'
    for ($i = 0; $i -lt $entries.Count; $i++) {
        $entry = $entries[$i]
        foreach ($field in 'Uid','Path','SlashPath','FullPath','FullSlashPath') {
            $map = if ($field -eq 'Uid') { $uids } else { $paths }
            $key = $entry.$field
            if ($map.ContainsKey($key)) {
                $first = $map[$key]
                $detail = "字段 $field；键 [$key]；条目 #$($first+1) [$($entries[$first].InternalSlashPath)] 与 #$($i+1) [$($entry.InternalSlashPath)]"
                if ($archive -and $key.Contains([char]0xfffd)) {
                    $alternate = $null
                    try {
                        [ICSharpCode.SharpZipLib.Zip.ZipConstants]::DefaultCodePage = 936
                        $alternate = New-Object ICSharpCode.SharpZipLib.Zip.ZipFile($archive)
                        $n = 0
                        $a = $null
                        foreach ($member in $alternate) {
                            if (!$member.IsFile) { continue }
                            if ($n -eq $first) { $a = $member.Name }
                            if ($n -eq $i) {
                                if ($a -cne $member.Name) { $detail += "；文件名解码冲突。按 GBK 读取分别为 [$a] 和 [$($member.Name)]" }
                                break
                            }
                            $n++
                        }
                    } catch { $detail += '；备用编码检查不可用' }
                    finally {
                        if ($alternate) { $alternate.Close() }
                        [ICSharpCode.SharpZipLib.Zip.ZipConstants]::DefaultCodePage = $ZipCodePage
                    }
                }
                return $detail
            }
            $map.Add($key,$i)
        }
    }
}
$stamp = Get-Date -Format 'yyyyMMdd-HHmmss-fff'
[void][IO.Directory]::CreateDirectory($ReportDir)
$modeName = if ($archiveOnly) { 'Archive' } else { 'Game' }
[IO.File]::WriteAllText((Join-Path $ReportDir "Mode-$stamp.txt"), "$modeName SHA256=$buildHash")
$report = Join-Path $ReportDir "VaM-$stamp.csv"
$writer = New-Object IO.StreamWriter($report,$false,(New-Object Text.UTF8Encoding($true)))
$writer.WriteLine('"Status","Code","Package","LinkTarget","Detail"')
$counts = @{Checked=0; Issues=0; Discovery=0}
function Record($status,$code,$path,$target,$detail) {
    $cols = foreach ($s in @($status,$code,$path,$target,$detail)) { '"' + ([string]$s).Replace('"','""') + '"' }
    $writer.WriteLine(($cols -join ','))
    if ($status -ne 'OK') { $counts.Issues++; $writer.Flush() }
}
function Check-Archive($item,$target,$issueStart) {
    $file = $item.FullName
    if ($item.PSIsContainer) {
        if (![IO.File]::Exists((Join-Path $file 'meta.json'))) { Record ISSUE MissingMeta $file $target '包内缺少根目录 meta.json' }
        elseif ($counts.Issues -eq $issueStart) { Record OK ArchiveChecked $file $target '目录包：已检查命名和根元数据' }
        return
    }
    $stream = $null
    $zip = $null
    try {
        $stream = [IO.File]::Open($file, 'Open', 'Read', ([IO.FileShare]::ReadWrite -bor [IO.FileShare]::Delete))
        $zip = [IO.Compression.ZipArchive]::new($stream, 'Read', $false, [Text.Encoding]::GetEncoding($ZipCodePage))
        $names = [Collections.Generic.Dictionary[string,int]]::new([StringComparer]::Ordinal)
        $meta = $false
        for ($index=0; $index -lt $zip.Entries.Count; $index++) {
            $entry = $zip.Entries[$index]
            $raw = $entry.FullName
            $key = $raw.Replace('\','/')
            if ($key.Contains('../')) { Record ISSUE ScanLog $file $target '包内存在上级目录路径'; return }
            if ($key.EndsWith('/')) { continue }
            if ($names.ContainsKey($key)) {
                $first = $names[$key]
                Record ERROR DuplicateEntry $file $target "字段 Path；键 [$key]；条目 #$($first+1) [$($zip.Entries[$first].FullName)] 与 #$($index+1) [$raw]"
                return
            }
            $names.Add($key,$index)
            if ($raw -ceq 'meta.json') { $meta = $true }
        }
        if (!$meta) { Record ISSUE MissingMeta $file $target '包内缺少根目录 meta.json' }
        elseif ($counts.Issues -eq $issueStart) { Record OK ArchiveChecked $file $target '仅完成归档结构检查' }
    } catch {
        Record ISSUE ScanLog $file $target $_.Exception.GetBaseException().Message
    } finally {
        if ($zip) { $zip.Dispose() }
        if ($stream) { $stream.Dispose() }
    }
}
function Check-Package($item) {
    $counts.Checked++
    $issueStart = $counts.Issues
    $relative = $item.FullName.Substring($scanRoot.TrimEnd('\').Length+1)
    if ($PairList) { $relative = '.\' + $relative }
    $target = if ($TemporaryHardLinks -or $PairList) { '' } else { $item.Target -join ' | ' }
    $log = New-Object IO.StringWriter
    $original = [Console]::Out
    $pkg = $null
    try {
        $uid = if ($archiveOnly) { [IO.Path]::GetFileNameWithoutExtension($item.Name) } else { $getUid.Invoke($null,@($relative)) }
        $parts = $uid.Split('.')
        $ver = 0
        $valid = $parts.Count -eq 3 -and [int]::TryParse($parts[-1],[ref]$ver)
        if ($valid) {
            $groupKey = $parts[0] + '.' + $parts[1] + '.' + $ver
            if ($owners.ContainsKey($uid)) { Record ISSUE DuplicateUID $item.FullName $target "UID [$uid]；另一个包 [$($owners[$uid])]" }
            elseif ($versions.ContainsKey($groupKey)) { Record ISSUE DuplicateVersion $item.FullName $target "整数版本相同，另一个包 [$($versions[$groupKey])]" }
            if (!$owners.ContainsKey($uid)) { $owners.Add($uid,$item.FullName) }
            if (!$versions.ContainsKey($groupKey)) { $versions.Add($groupKey,$item.FullName) }
        }
        if (!([IO.File]::Exists($item.FullName) -or [IO.Directory]::Exists($item.FullName))) { Record ISSUE Unreadable $item.FullName $target '路径不可读或链接目标不存在'; return }
        if ($archiveOnly) {
            if (!$valid) { Record ISSUE InvalidName $item.FullName $target '包名格式应为作者.名称.整数版本.var'; return }
            Check-Archive $item $target $issueStart
            return
        }
        [Console]::SetOut($log)
        $failure = $null
        try { $pkg = $register.Invoke($null,@($relative)) }
        catch { $failure = $_.Exception.GetBaseException() }
        finally { [Console]::SetOut($original) }
        if (!$pkg) { $pkg = $stores[0][$uid] }
        $message = $log.ToString().Trim()
        if ($message) {
            $code = if (!$valid) { 'InvalidName' } elseif ($message.Contains('Cannot find central directory')) { 'ZipCentralDirectory' } else { 'ScanLog' }
            if ($code -eq 'ZipCentralDirectory') { $message = "无法读取 ZIP 中央目录，可能文件不完整或格式错误。 $message" }
            Record ISSUE $code $item.FullName $target $message
        }
        if ($failure) {
            $collision = if ($pkg -and $failure -is [ArgumentException]) { Find-Collision $pkg.FileEntries $item.FullName }
            if (!$collision -and $pkg -and $failure -is [ArgumentException]) { $collision = Find-Collision $pkg.DirectoryEntries }
            if ($collision) { Record ERROR DuplicateEntry $item.FullName $target $collision }
            else { Record ERROR RegisterException $item.FullName $target $failure.ToString() }
        } elseif ($pkg -and $pkg.invalid -and !$message) {
            Record ISSUE MissingMeta $item.FullName $target '包内缺少根目录 meta.json'
        } elseif ($pkg -and !$message -and $counts.Issues -eq $issueStart) {
            Record OK $(if ($pkg.Enabled){'Registered'}else{'Disabled'}) $item.FullName $target ''
        }
    } finally {
        [Console]::SetOut($original)
        if ($pkg -and $pkg.ZipFile) { $pkg.ZipFile.Close() }
        if (!$archiveOnly -and !$PairList) { foreach ($store in $stores) { $store.Clear() } }
        $log.Dispose()
    }

}

$progressClock = [Diagnostics.Stopwatch]::StartNew()
$previous = [Environment]::CurrentDirectory
try {
    if ([Environment]::CurrentDirectory -ne $scanRoot) { [Environment]::CurrentDirectory = $scanRoot }
    if ($PairList) {
        $prefix = $scanRoot.TrimEnd('\') + '\'
        foreach ($path in $pairPaths) {
            $item = Get-Item -LiteralPath $path
            if (!$item.FullName.StartsWith($prefix,[StringComparison]::OrdinalIgnoreCase) -or $item.Extension -ine '.var' -or $item.PSIsContainer) { throw "包不在指定素材库内：$path" }
            Check-Package $item
            Write-Host "Checked $($counts.Checked) / issues $($counts.Issues)"
        }
    }
    $dirs = New-Object 'System.Collections.Generic.Stack[string]'
    if (!$PairList) { $dirs.Push((Join-Path $root $PackageFolder)) }
    while ($dirs.Count) {
        $dir = $dirs.Pop()
        try { $items = @(Get-ChildItem -LiteralPath $dir -Force -ErrorAction Stop) }
        catch { $counts.Discovery++; Record ERROR DirectoryRead $dir '' $_.Exception.Message; continue }
        foreach ($item in $items) {
            if ($item.PSIsContainer -and ($item.Attributes -band [IO.FileAttributes]::ReparsePoint)) {
                $counts.Discovery++; Record ISSUE DirectoryLinkSkipped $item.FullName ($item.Target -join ' | ') '目录链接未递归；可指定实际目录单独扫描'; continue
            }
            if ($item.PSIsContainer) { $dirs.Push($item.FullName) }
            if ($item.Name.EndsWith('.var',[StringComparison]::OrdinalIgnoreCase)) {
                try { Check-Package $item }
                catch { Record ERROR InspectionFailure $item.FullName ($item.Target -join ' | ') $_.Exception.ToString() }
                if ($counts.Checked -eq 1 -or $progressClock.ElapsedMilliseconds -ge 200) {
                    Write-Host "Checked $($counts.Checked) / issues $($counts.Issues)"
                    $progressClock.Restart()
                }
            }
        }
    }
} finally {
    if ([Environment]::CurrentDirectory -ne $previous) { [Environment]::CurrentDirectory = $previous }
    $writer.Dispose()
    if (!$archiveOnly) { [AppDomain]::CurrentDomain.remove_AssemblyResolve($resolver) }
}
Write-Host "Checked $($counts.Checked) packages. Issue rows $($counts.Issues). Unscanned directories $($counts.Discovery)."
Write-Host "Report: $report"
$issuesPath = Join-Path $ReportDir "VaM-$stamp-issues.csv"
if ($counts.Issues) {
    Import-Csv -LiteralPath $report -Encoding UTF8 | Where-Object Status -ne OK | Export-Csv -LiteralPath $issuesPath -Encoding UTF8 -NoTypeInformation
    Write-Host "Issues: $issuesPath"
}
if ($counts.Checked -eq 0 -or $counts.Discovery) { exit 2 }
if ($counts.Issues) { exit 1 }
exit 0
