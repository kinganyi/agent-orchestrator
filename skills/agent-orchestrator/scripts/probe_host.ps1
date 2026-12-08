<#
.SYNOPSIS
  宿主探测（D1/D2/D3/D5）+ 插件边界合并 → 一份可部署的边界报告（Windows 原生版 v3.0.0）。

.DESCRIPTION
  与 `probe_host.py` 严格同构：没有 Python 的宿主上用它。产物口径、退出码、合并规则
  与 Python 版逐条一致（差异只在实现语言）。

  - stdout = 一份 JSON（schema `collab-ops/boundary@1`，额外带 `selfCheck` 段）；`-Json` 为幂等开关；
  - `-Human` 把固定四行的人话段打到 stderr（不污染 JSON 管道）；
  - 默认不写任何文件；要落盘显式给 `-Out <file>`（**不带 BOM**，禁止覆盖插件自报 `boundary.json`）；
  - 只读：不往技能根或任何目录写探测文件。

  退出码（严格三值 `0 / 1 / 3`）：
    0 = 探测完成（报告自带 `selfCheck.ok`）；
    1 = 用法错误（参数不认 / `-Home` 不存在 / `-Out` 指向插件自报 `boundary.json`）；
    3 = 探测彻底跑不动（家目录读不了 / `-Out` 报告写不出）。

.PARAMETER HarnessHomePath
  显式指定宿主家目录（别名 `-Home`）；最高优先级，屏蔽会话环境变量。

.PARAMETER WorkDir
  判定任务板用的工作目录（别名 `-Cwd`）；缺省当前目录。

.PARAMETER OutFile
  额外把报告写到这个文件（别名 `-Out`）；缺省只打 stdout。

.PARAMETER Human
  把固定四行的人话段打到 stderr。

.PARAMETER Json
  将边界报告 JSON 输出到 stdout（缺省行为，幂等开关）。

.EXAMPLE
  powershell -NoProfile -File probe_host.ps1 -Home C:\tmp\home -Human
#>
[CmdletBinding()]
param(
  [Alias('Home')][string]$HarnessHomePath,
  [Alias('Cwd')][string]$WorkDir,
  [Alias('Out')][string]$OutFile,
  [switch]$Human,
  [switch]$Json
)

$ErrorActionPreference = 'Stop'

try {
  [Console]::OutputEncoding = New-Object Text.UTF8Encoding($false)
  $OutputEncoding = New-Object Text.UTF8Encoding($false)
} catch { }

$SCHEMA = 'collab-ops/boundary@1'
$GENERATOR = 'agent-orchestrator/probe_host.ps1'
$PROBE_GENERATOR_PREFIXES = @('agent-orchestrator/probe_host', 'multi-agent-collaboration-anyi/probe_host')
$TIERS = @('L0', 'L1', 'L2', 'L3a', 'L3b')
$HOSTS = @('dsh', 'workbuddy', 'generic')
$TOOL_EVIDENCE = @('memory', 'skill_manage', 'dtodo', 'memory_suggest', 'memory_review_status')
$HOST_VERSION_SOURCES = @('app-asar', 'profiles-anchor', 'plugin-report', 'unknown')
$FIXED_EVIDENCE = @('hook.tools/pre-execute', 'service.agentTeams', 'shell.pwsh', 'skillctl')
$PLUGIN_REPORTED_EVIDENCE = @('hook.tools/pre-execute', 'service.agentTeams')
$EVIDENCE_UNKNOWN = 'unknown'
$WRITE_SCOPE_GATE_MODES = @('off', 'warn', 'enforce')
$WRITE_SCOPE_GATE_ABSENT = 'absent'
$PLUGIN_ID = 'dsh-hive'
$PLUGIN_SCHEMA_RELATIVE = [IO.Path]::Combine('plugins', 'dsh-hive', 'src', 'config', 'schema.ts')
$PLUGIN_SCHEMA_LABEL = 'plugins/dsh-hive/src/config/schema.ts'
$WRITE_SCOPE_GATE_KEY = 'writeScopeGate'
$WRITE_SCOPE_GATE_DECL = "writeScopeGate\s*:\s*\{[^\n]*?defaultValue\s*:\s*'([^']+)'"
$MAX_AGE_MS = 7 * 24 * 60 * 60 * 1000
$FUTURE_TOLERANCE_MS = 5 * 60 * 1000
$BOUNDARY_RELATIVE = [IO.Path]::Combine('logs', 'collab-ops', 'boundary.json')

$DEG_NO_ENFORCEMENT = '未检测到强制层（hook.tools/pre-execute 不可用）：写作用域只作建议，按 L3a 行动'
$DEG_BAD_SCHEMA = 'boundary.json 的 schema 不匹配或 JSON 损坏：不做兼容解析，本次按 generic 处理'
$DEG_STALE = '边界报告已超期（> 7 天）：强制面降为 unknown，需重跑一次探测'
$DEG_STALE_VERSION = '宿主版本取自超期报告（> 7 天）：该值可能已经变了，先重跑一次探测再引用'
$DEG_FUTURE = '边界报告的时间戳来自未来（时钟偏移？）：有效期判据失效，按超期同档处置（强制面降为 unknown，需重跑一次探测）'
$DEG_CONTRADICTION = '探测结果自相矛盾：取保守值（强制面按不可用处理），矛盾逐条列在 unknowns 里'
$DEG_WORKBUDDY = '宿主 workbuddy：引擎 hooks 透传（2026-10-11 实测可 deny），本部署未挂拦截点 → 强制面按 L3a 行动；配具名门并实测后限范围内 L3b'
$DEG_GENERIC = '未识别宿主或强制层不可用：按 generic 处置，只提供单 Agent + 清单式推进'
$MSG_CAPABILITY_MISMATCH = '插件报告自报的 capability 与宿主天花板不符：按宿主身份推导值定级，报告值不采信'
$MSG_PROBE_SELF_OUTPUT = '边界报告路径被探针历史输出占用（非插件自报）：已忽略，强制面按 unknown 处理'

$LOWER_TIER_ADVICE = @{
  'L2' = '建议动作：按 L2 行动——用宿主自带的任务板 / 子代理派活，写作用域只作建议。'
  'L1' = '建议动作：按 L1 行动——用文件当任务板（约定 docs/tasks.md）推进，写作用域只作建议。'
  'L0' = '建议动作：按 L0 行动——单 Agent + 清单式推进，不承诺多 Agent。'
}

$WORKBUDDY_SIGNATURES = @('USER.md', 'SOUL.md', 'MEMORY.md', 'BOOTSTRAP.md', 'AGENTS.md', 'TOOLS.md', '.learnings', '工作空间记忆')
$WORKBUDDY_STATIC_HOME_MARKERS = $WORKBUDDY_SIGNATURES + @('skills', 'config.json', 'daily', 'notes')

# 活跃会话级环境变量（严禁纳入静态安装变量 CODEX_HOME）
$WORKBUDDY_SESSION_ENVS = @('CODEBUDDY_SESSION_ID', 'CODEBUDDY_CONFIG_DIR')
$CODEX_SESSION_ENVS = @('CODEX_SANDBOX', 'CODEX_THREAD_ID', 'CODEX_CI')
$CLAUDE_SESSION_ENVS = @('CLAUDECODE', 'CLAUDE_CODE_ENTRYPOINT')
$DSH_SESSION_ENVS = @('DSH_SESSION_ID', 'DSH_SHELL', 'DSH_AGENT_ID', 'DSH_HOME')

function Get-LowerTier {
  param([string]$A, [string]$B)
  if ($TIERS.IndexOf($A) -le $TIERS.IndexOf($B)) { return $A }
  return $B
}

function Get-EffectiveLevel {
  param([string]$Capability, [string]$Enforcement)
  if ($Capability -eq 'unknown') { return 'unknown' }
  if ($Enforcement -eq 'unknown') { return (Get-LowerTier -A $Capability -B 'L3a') }
  return (Get-LowerTier -A $Capability -B $Enforcement)
}

function Get-PropertyValue {
  param($Object, [string]$Key)
  if ($null -eq $Object) { return $null }
  if ($Object -is [System.Collections.IDictionary]) {
    if (-not $Object.Contains($Key)) { return $null }
    return , $Object[$Key]
  }
  $property = $Object.PSObject.Properties[$Key]
  if ($null -eq $property) { return $null }
  return , $property.Value
}

function Get-FirstNonEmptyEnv {
  param([string[]]$Names)
  foreach ($name in $Names) {
    $raw = [Environment]::GetEnvironmentVariable($name)
    if (-not [string]::IsNullOrWhiteSpace($raw)) {
      return @{ name = $name; value = $raw.Trim() }
    }
  }
  return $null
}

function Get-WorkBuddyHits {
  param([string]$RootDir)
  $hits = New-Object System.Collections.Generic.List[string]
  if ([string]::IsNullOrWhiteSpace($RootDir) -or -not [System.IO.Directory]::Exists($RootDir)) {
    return [string[]]$hits.ToArray()
  }
  foreach ($name in $WORKBUDDY_SIGNATURES) {
    $candidate = [IO.Path]::Combine($RootDir, $name)
    if ([System.IO.File]::Exists($candidate) -or [System.IO.Directory]::Exists($candidate)) {
      [void]$hits.Add($name)
    }
  }
  return [string[]]$hits.ToArray()
}

function Test-ValidStaticWorkBuddyHome {
  param([string]$WbDir)
  if ([string]::IsNullOrWhiteSpace($WbDir) -or -not [System.IO.Directory]::Exists($WbDir)) {
    return $false
  }
  foreach ($name in $WORKBUDDY_STATIC_HOME_MARKERS) {
    $candidate = [IO.Path]::Combine($WbDir, $name)
    if ([System.IO.File]::Exists($candidate) -or [System.IO.Directory]::Exists($candidate)) {
      return $true
    }
  }
  return $false
}

function Resolve-RealPath {
  # 递归解析祖先与自身多级链式 Junction / Symlink，兼容尚不存在的子路径（父目录 realpath + 缺失叶子段）。
  param([string]$Path, [int]$Depth = 0)
  if ($Depth -gt 16) { return $Path }
  try {
    $full = [IO.Path]::GetFullPath($Path)
    $parent = [IO.Path]::GetDirectoryName($full)
    $leaf = [IO.Path]::GetFileName($full)
    if ($parent -and $parent -ne $full -and $leaf) {
      $realParent = Resolve-RealPath -Path $parent -Depth ($Depth + 1)
      $candidate = [IO.Path]::Combine($realParent, $leaf)
    } else {
      $candidate = $full
    }
    if ([System.IO.Directory]::Exists($candidate) -or [System.IO.File]::Exists($candidate)) {
      $fsi = if ([System.IO.Directory]::Exists($candidate)) {
        New-Object System.IO.DirectoryInfo($candidate)
      } else {
        New-Object System.IO.FileInfo($candidate)
      }
      if (($fsi.Attributes -band [System.IO.FileAttributes]::ReparsePoint) -ne 0) {
        $item = Get-Item -LiteralPath $candidate -Force -ErrorAction Stop
        $targets = @($item.Target)
        if ($item.LinkType -and $targets.Count -gt 0 -and $targets[0]) {
          $target = [string]$targets[0]
          if (-not [IO.Path]::IsPathRooted($target)) {
            $baseDir = [IO.Path]::GetDirectoryName($candidate)
            $target = [IO.Path]::GetFullPath([IO.Path]::Combine($baseDir, $target))
          } else {
            $target = [IO.Path]::GetFullPath($target)
          }
          return (Resolve-RealPath -Path $target -Depth ($Depth + 1))
        }
      }
      return [string]$fsi.FullName
    }
    return [IO.Path]::GetFullPath($candidate)
  } catch {
    return $Path
  }
}

function Get-CanonicalTargetPath {
  param([string]$TargetPath)
  $resolved = Resolve-RealPath -Path $TargetPath
  $normalized = [IO.Path]::GetFullPath($resolved).TrimEnd('\', '/')
  return $normalized.ToLowerInvariant()
}

function Resolve-HostAndHome {
  # D1 宿主识别与家目录联合判定（v3.0 四级优先级链，与 probe_host.py 严格同构）：
  # 1. 显式 -Home（第一优先）：只看该目录特征，屏蔽当前进程会话环境变量；
  # 2. 活跃会话环境变量（第二优先，内层优先于外层，严禁检查常驻的 CODEX_HOME）；
  # 3. 工作区与用户根特征（第三优先，在 cwd / dirname(cwd) / ~ 扫 WorkBuddy 八特征）；
  # 4. 唯一有效静态家目录回落（对等校验 ~/.dsh/profiles 与非空特征 ~/.workbuddy）。
  param([string]$ExplicitHome, [string]$WorkingDir)
  $notes = New-Object System.Collections.ArrayList
  $partialUnknowns = New-Object System.Collections.ArrayList

  if (-not [string]::IsNullOrEmpty($ExplicitHome)) {
    $resolvedHome = [IO.Path]::GetFullPath($ExplicitHome)
    if ([System.IO.Directory]::Exists([IO.Path]::Combine($resolvedHome, 'profiles'))) {
      return @{ home = $resolvedHome; host = 'dsh'; notes = @(); unknowns = @() }
    }
    $hits = @(Get-WorkBuddyHits -RootDir $resolvedHome)
    if ($hits.Count -ge 3) {
      [void]$notes.Add("按 WorkBuddy 记忆体系特征判为 workbuddy（命中 $($hits -join '、')）")
      return @{ home = $resolvedHome; host = 'workbuddy'; notes = $notes.ToArray(); unknowns = @() }
    }
    if ($hits.Count -ge 1 -and $hits.Count -le 2) {
      [void]$partialUnknowns.Add("检测到部分 WorkBuddy 特征（$($hits -join '、')，共 $($hits.Count)/8 项 < 3 项阈值）：未达判定门槛，保守按 generic 处置")
    }
    [void]$notes.Add('没找到 DSH 的 profiles 目录，也没找到 WorkBuddy 记忆体系特征 → generic')
    return @{ home = $resolvedHome; host = 'generic'; notes = $notes.ToArray(); unknowns = $partialUnknowns.ToArray() }
  }

  $userProfile = if (-not [string]::IsNullOrWhiteSpace($env:USERPROFILE)) {
    $env:USERPROFILE.Trim()
  } elseif (-not [string]::IsNullOrWhiteSpace($env:HOME)) {
    $env:HOME.Trim()
  } else {
    [Environment]::GetFolderPath('UserProfile')
  }
  $defaultDsh = [IO.Path]::Combine($userProfile, '.dsh')
  $defaultWb = [IO.Path]::Combine($userProfile, '.workbuddy')

  $wbHit = Get-FirstNonEmptyEnv -Names $WORKBUDDY_SESSION_ENVS
  if ($null -ne $wbHit) {
    $wbCfg = [Environment]::GetEnvironmentVariable('CODEBUDDY_CONFIG_DIR')
    $resolvedHome = if (-not [string]::IsNullOrWhiteSpace($wbCfg)) { [IO.Path]::GetFullPath($wbCfg.Trim()) } else { $defaultWb }
    [void]$notes.Add("检测到 WorkBuddy 会话环境变量（$($wbHit.name)）→ workbuddy")
    return @{ home = $resolvedHome; host = 'workbuddy'; notes = $notes.ToArray(); unknowns = @() }
  }

  $codexHit = Get-FirstNonEmptyEnv -Names $CODEX_SESSION_ENVS
  if ($null -ne $codexHit) {
    [void]$notes.Add("检测到 Codex CLI 会话环境变量（$($codexHit.name)）：按 generic 处置，不回落读取 ~/.dsh")
    return @{ home = $WorkingDir; host = 'generic'; notes = $notes.ToArray(); unknowns = @() }
  }

  $claudeHit = Get-FirstNonEmptyEnv -Names $CLAUDE_SESSION_ENVS
  if ($null -ne $claudeHit) {
    [void]$notes.Add("检测到 Claude Code 会话环境变量（$($claudeHit.name)）：按 generic 处置，不回落读取 ~/.dsh")
    return @{ home = $WorkingDir; host = 'generic'; notes = $notes.ToArray(); unknowns = @() }
  }

  $dshHit = Get-FirstNonEmptyEnv -Names $DSH_SESSION_ENVS
  if ($null -ne $dshHit) {
    $dshCfg = [Environment]::GetEnvironmentVariable('DSH_HOME')
    $resolvedHome = if (-not [string]::IsNullOrWhiteSpace($dshCfg)) { [IO.Path]::GetFullPath($dshCfg.Trim()) } else { $defaultDsh }
    return @{ home = $resolvedHome; host = 'dsh'; notes = @(); unknowns = @() }
  }

  $parentDir = [IO.Path]::GetDirectoryName($WorkingDir)
  $bestPartialHits = @()
  $seenCandidates = New-Object System.Collections.Generic.HashSet[string]([System.StringComparer]::OrdinalIgnoreCase)
  foreach ($candidate in @($WorkingDir, $parentDir, $userProfile)) {
    if ([string]::IsNullOrWhiteSpace($candidate)) { continue }
    $normCand = [IO.Path]::GetFullPath($candidate).TrimEnd('\', '/')
    if (-not $seenCandidates.Add($normCand)) { continue }
    $hits = @(Get-WorkBuddyHits -RootDir $candidate)
    if ($hits.Count -ge 3) {
      $resolvedHome = if (Test-ValidStaticWorkBuddyHome -WbDir $defaultWb) { $defaultWb } else { $candidate }
      [void]$notes.Add("按 WorkBuddy 记忆体系特征判为 workbuddy（命中 $($hits -join '、')）")
      return @{ home = $resolvedHome; host = 'workbuddy'; notes = $notes.ToArray(); unknowns = @() }
    }
    if ($hits.Count -gt $bestPartialHits.Count) {
      $bestPartialHits = $hits
    }
  }

  if ($bestPartialHits.Count -ge 1 -and $bestPartialHits.Count -le 2) {
    $partialMsg = "检测到部分 WorkBuddy 特征（$($bestPartialHits -join '、')，共 $($bestPartialHits.Count)/8 项 < 3 项阈值）：未达判定门槛，若无唯一静态家目录则保守按 generic 处置"
    [void]$notes.Add($partialMsg)
    [void]$partialUnknowns.Add($partialMsg)
  }

  $hasDsh = [System.IO.Directory]::Exists([IO.Path]::Combine($defaultDsh, 'profiles'))
  $hasWb = Test-ValidStaticWorkBuddyHome -WbDir $defaultWb
  if ($hasDsh -and -not $hasWb) {
    return @{ home = $defaultDsh; host = 'dsh'; notes = @(); unknowns = @() }
  }
  if ($hasWb -and -not $hasDsh) {
    [void]$notes.Add('未检测到会话环境变量，按唯一静态家目录 ~/.workbuddy 判为 workbuddy')
    return @{ home = $defaultWb; host = 'workbuddy'; notes = $notes.ToArray(); unknowns = @() }
  }
  if ($hasDsh -and $hasWb) {
    [void]$notes.Add('同时存在 ~/.dsh/profiles 与 ~/.workbuddy 但无活跃会话环境变量：保守判为 generic（请传 --home 指定）')
    return @{ home = $WorkingDir; host = 'generic'; notes = $notes.ToArray(); unknowns = $partialUnknowns.ToArray() }
  }

  [void]$notes.Add('没找到 DSH 的 profiles 目录，也没找到 WorkBuddy 记忆体系特征 → generic')
  return @{ home = $WorkingDir; host = 'generic'; notes = $notes.ToArray(); unknowns = $partialUnknowns.ToArray() }
}

function Get-ShellCapability {
  # 免除慢速 Get-Command（避免触发全盘 PSModulePath 模块自动发现，耗时从 ~2.4s 降至毫秒级）：
  # 直接扫描 $env:PATH 中的可执行文件并对 $PSHOME 兜底。
  $rawPath = [string]$env:PATH
  $dirs = New-Object System.Collections.Generic.List[string]
  if (-not [string]::IsNullOrWhiteSpace($rawPath)) {
    foreach ($entry in ($rawPath -split [System.IO.Path]::PathSeparator)) {
      $trimmed = $entry.Trim().Trim('"')
      if ($trimmed -ne '') { [void]$dirs.Add($trimmed) }
    }
  }

  foreach ($exe in @('pwsh.exe', 'pwsh.cmd', 'pwsh', 'powershell.exe', 'powershell.cmd', 'powershell')) {
    foreach ($dir in $dirs) {
      try {
        if ([System.IO.File]::Exists([System.IO.Path]::Combine($dir, $exe))) { return 'full' }
      } catch { }
    }
  }
  if ($PSHOME) {
    try {
      if ([System.IO.File]::Exists([System.IO.Path]::Combine($PSHOME, 'powershell.exe')) `
          -or [System.IO.File]::Exists([System.IO.Path]::Combine($PSHOME, 'pwsh.exe'))) {
        return 'full'
      }
    } catch { }
  }

  foreach ($exe in @('bash.exe', 'bash.cmd', 'bash', 'sh.exe', 'sh', 'zsh.exe', 'zsh')) {
    foreach ($dir in $dirs) {
      try {
        if ([System.IO.File]::Exists([System.IO.Path]::Combine($dir, $exe))) { return 'restricted' }
      } catch { }
    }
  }
  return 'none'
}

function Get-TaskboardCapability {
  param([string]$WorkingDir)
  if ([System.IO.File]::Exists([IO.Path]::Combine($WorkingDir, 'docs', 'tasks.md'))) {
    return @{ board = 'file'; notes = @() }
  }
  return @{
    board = 'none'
    notes = @('任务板（D3）只能由模型侧看自己的工具表：脚本未发现 docs/tasks.md，暂记 none')
  }
}

function Get-SkillControl {
  param([string]$HarnessHome)
  $skillsRoot = [IO.Path]::Combine($HarnessHome, 'skills')
  if (-not [System.IO.Directory]::Exists($skillsRoot)) {
    return @{ skillctl = 'unknown'; notes = @("技能根目录不存在（$skillsRoot）：开关层级未知") }
  }
  try {
    $attrs = [System.IO.File]::GetAttributes($skillsRoot)
  } catch {
    return @{ skillctl = 'unknown'; notes = @("技能根目录读不动（$skillsRoot）：$($_.Exception.Message)") }
  }
  if (($attrs -band [IO.FileAttributes]::ReadOnly) -ne 0) {
    return @{ skillctl = 'readonly'; notes = @() }
  }
  return @{ skillctl = 'writable'; notes = @() }
}

function Get-AsarPackageVersion {
  # 从 Electron 的 app.asar 里读出 <asar>/package.json 的 version；读不出返回 $null。
  # 头部 Pickle 已做 4 字节补齐，数据区文件紧密拼接，直接定位 8 + $pickleLen + $offset。
  # 性能优化：asar 目录 JSON 常达 5MB+；先读尾部 64KB 用平衡括号从右向左定位顶层 package.json（<10ms），
  # 若未命中再读取全量头部 JSON 扫顶层或回退 ConvertFrom-Json，兼顾 100% 精确度与极低 IO 开销。
  param([string]$AsarPath)
  try {
    if (-not [System.IO.File]::Exists($AsarPath)) { return $null }
    $stream = [System.IO.File]::OpenRead($AsarPath)
    try {
      $head = New-Object byte[] 16
      if ($stream.Read($head, 0, 16) -lt 16) { return $null }
      $pickleLen = [int64][BitConverter]::ToUInt32($head, 4)
      $jsonLen = [int64][BitConverter]::ToUInt32($head, 12)
      if ($jsonLen -le 1 -or $jsonLen -gt 67108864) { return $null }
      $rtlEntry = [regex]::new('\s*,?\s*"((?:\\.|[^"\\])*)"\s*:\s*(\{(?:[^{}"]+|"(?:\\.|[^"\\])*"|(?<o>\})|(?<-o>\{))*(?(o)(?!))\})\G', [System.Text.RegularExpressions.RegexOptions]::RightToLeft)
      $node = $null

      $tailSize = [int][Math]::Min([int64]65536, $jsonLen)
      $stream.Position = 16 + $jsonLen - $tailSize
      $tailBuf = New-Object byte[] $tailSize
      $gotTail = 0
      while ($gotTail -lt $tailSize) {
        $c = $stream.Read($tailBuf, $gotTail, ($tailSize - $gotTail))
        if ($c -le 0) { break }
        $gotTail += $c
      }
      if ($gotTail -gt 0) {
        $tailText = [System.Text.Encoding]::UTF8.GetString($tailBuf, 0, $gotTail)
        $tailEnd = [regex]::Match($tailText, '\}\s*\}\s*\z')
        if ($tailEnd.Success) {
          $pos = $tailEnd.Index
          while ($pos -gt 0) {
            $m = $rtlEntry.Match($tailText, $pos)
            if (-not $m.Success) { break }
            if ($m.Groups[1].Value -eq 'package.json') {
              $node = $m.Groups[2].Value | ConvertFrom-Json
              break
            }
            $pos -= $m.Length
          }
        }
      }

      if (-not $node) {
        $stream.Position = 16
        $jsonBuf = New-Object byte[] $jsonLen
        $gotJson = 0
        while ($gotJson -lt $jsonLen) {
          $chunk = $stream.Read($jsonBuf, $gotJson, ($jsonLen - $gotJson))
          if ($chunk -le 0) { break }
          $gotJson += $chunk
        }
        if ($gotJson -le 0) { return $null }
        $headerJson = [System.Text.Encoding]::UTF8.GetString($jsonBuf, 0, $gotJson)
        $endMatch = [regex]::Match($headerJson, '\}\s*\}\s*\z')
        if ($endMatch.Success) {
          $pos = $endMatch.Index
          while ($pos -gt 0) {
            $m = $rtlEntry.Match($headerJson, $pos)
            if (-not $m.Success) { break }
            if ($m.Groups[1].Value -eq 'package.json') {
              $node = $m.Groups[2].Value | ConvertFrom-Json
              break
            }
            $pos -= $m.Length
          }
        }
        if (-not $node) {
          $tree = $headerJson | ConvertFrom-Json
          $node = $tree.files.'package.json'
        }
      }
      if (-not $node) { return $null }
      $offset = [int64]$node.offset
      $size = [int64]$node.size
      if ($offset -lt 0 -or $size -le 0 -or $size -gt 1048576) { return $null }
      $stream.Position = 8 + $pickleLen + $offset
      $buf = New-Object byte[] $size
      $gotFile = $stream.Read($buf, 0, $size)
      if ($gotFile -le 0) { return $null }
      $payload = [System.Text.Encoding]::UTF8.GetString($buf, 0, $gotFile) | ConvertFrom-Json
      $version = Get-PropertyValue -Object $payload -Key 'version'
      if ($version) { return [string]$version }
      return $null
    } finally { $stream.Close() }
  } catch { return $null }
}

function Get-HostVersion {
  param([string]$HarnessHome)
  $homeReal = Resolve-RealPath -Path $HarnessHome
  $bases = @()
  $parent = $null
  try { $parent = [IO.Path]::GetDirectoryName($homeReal) } catch { }
  if ($parent) { $bases += $parent }
  if ($homeReal) { $bases += $homeReal }
  foreach ($base in $bases) {
    $asar = [IO.Path]::Combine($base, 'app', 'resources', 'app.asar')
    $asarVersion = Get-AsarPackageVersion -AsarPath $asar
    if ($asarVersion) { return @{ version = $asarVersion; source = 'app-asar' } }
  }
  $candidates = @(
    ([IO.Path]::Combine($HarnessHome, 'profiles\node_modules\@deepseek-ai\dsh\package.json')),
    ([IO.Path]::Combine($HarnessHome, 'profiles\web\node_modules\@deepseek-ai\dsh\package.json'))
  )
  foreach ($candidate in $candidates) {
    if ([System.IO.File]::Exists($candidate)) {
      try {
        $manifest = [System.IO.File]::ReadAllText($candidate, [System.Text.Encoding]::UTF8) | ConvertFrom-Json
        $version = Get-PropertyValue -Object $manifest -Key 'version'
        if ($version) { return @{ version = [string]$version; source = 'profiles-anchor' } }
      } catch { }
    }
  }
  return @{ version = 'unknown'; source = 'unknown' }
}

function Get-HostCeiling {
  param([string]$HostId, [string]$Shell, [string]$Board)
  if ($HostId -eq 'dsh') { return 'L3b' }
  if ($HostId -eq 'workbuddy') { return 'L3b' }
  if ($Board -eq 'official' -or $Board -eq 'file') { return 'L2' }
  if ($Shell -eq 'none') { return 'L0' }
  return 'L1'
}

function Get-DeploymentAdvice {
  param([string]$Effective, [string]$WriteScopeGate)
  $lines = New-Object System.Collections.ArrayList
  if ($Effective -ne 'L3b') { [void]$lines.Add($DEG_NO_ENFORCEMENT) }
  $gateKnown = ($WRITE_SCOPE_GATE_MODES -contains $WriteScopeGate)
  if ($WriteScopeGate -eq 'enforce') {
  } elseif ($gateKnown) {
    [void]$lines.Add("writeScopeGate=$($WriteScopeGate)：写作用域仅告警，不 deny")
  } elseif ($WriteScopeGate -eq $WRITE_SCOPE_GATE_ABSENT) {
    [void]$lines.Add('writeScopeGate 不存在（本机没有这道门）：写作用域只作建议，更没有 deny')
  } else {
    [void]$lines.Add('writeScopeGate 档位读不出来（unknown）：按只告警处置，禁止宣称有强制')
  }
  if ($Effective -eq 'L3b') {
    if ($WriteScopeGate -eq 'enforce') {
      $advice = '建议动作：按 L3b 用写作用域强制门，并把越界当成拒绝。'
    } elseif ($gateKnown) {
      $advice = "建议动作：宿主能在工具执行前 deny，但写作用域门当前只告警（writeScopeGate=$($WriteScopeGate)）：越界不会拦，别当强制用；真要拦就把门开到 enforce。"
    } else {
      $advice = "建议动作：宿主能在工具执行前 deny，但写作用域门的档位没读到（$($WriteScopeGate)）：按只告警处置，别当强制用；先跑一次探测把档位读出来。"
    }
    return @{ lines = $lines.ToArray(); advice = $advice }
  }
  if ($Effective -eq 'L3a') {
    return @{ lines = $lines.ToArray(); advice = '建议动作：按 L3a 行动——写作用域只作建议，先保守串行，别依赖 deny。' }
  }
  if ($LOWER_TIER_ADVICE.ContainsKey($Effective)) {
    return @{ lines = $lines.ToArray(); advice = $LOWER_TIER_ADVICE[$Effective] }
  }
  return @{ lines = $lines.ToArray(); advice = '建议动作：先拿到一份可用的边界报告（跑一次 probe_host，或回答五问清单），再决定用哪一级流程。' }
}

function Get-SortedUniqueOrdinal {
  param($Items)
  $list = New-Object System.Collections.Generic.List[string]
  foreach ($item in $Items) {
    $text = [string]$item
    if (-not $list.Contains($text)) { [void]$list.Add($text) }
  }
  $list.Sort([StringComparer]::Ordinal)
  return $list.ToArray()
}

function Read-PluginBoundary {
  param([string]$HarnessHome)
  $unknowns = New-Object System.Collections.ArrayList
  $degradations = New-Object System.Collections.ArrayList
  $notes = New-Object System.Collections.ArrayList
  $path = [IO.Path]::Combine($HarnessHome, $BOUNDARY_RELATIVE)
  $empty = @{ report = $null; unknowns = $null; degradations = $null; notes = $null; stale = $false }
  if (-not [System.IO.File]::Exists($path)) {
    [void]$degradations.Add($DEG_NO_ENFORCEMENT)
    [void]$unknowns.Add("插件边界报告不存在（$path）：D4 事件拦截面只能由插件自报，本次按 unknown 处理")
    $empty.report = $null; $empty.unknowns = $unknowns.ToArray(); $empty.degradations = $degradations.ToArray(); $empty.notes = $notes.ToArray()
    return $empty
  }
  try {
    $rawText = [System.IO.File]::ReadAllText($path, [System.Text.Encoding]::UTF8)
    if ($rawText.Length -gt 0 -and [int][char]$rawText[0] -eq 0xFEFF) {
      $rawText = $rawText.Substring(1)
    }
    $report = $rawText | ConvertFrom-Json
  } catch {
    [void]$degradations.Add($DEG_BAD_SCHEMA)
    [void]$unknowns.Add("插件边界报告读不出来（$path）：$($_.Exception.Message)")
    $empty.unknowns = $unknowns.ToArray(); $empty.degradations = $degradations.ToArray(); $empty.notes = $notes.ToArray()
    return $empty
  }
  if ($null -ne $report -and ($report -is [System.Collections.IDictionary] -or $report -is [System.Management.Automation.PSCustomObject])) {
    $generatedBy = Get-PropertyValue -Object $report -Key 'generatedBy'
    $isSelfOutput = $false
    if ($generatedBy -is [string]) {
      foreach ($prefix in $PROBE_GENERATOR_PREFIXES) {
        if (([string]$generatedBy).StartsWith($prefix, [System.StringComparison]::Ordinal)) {
          $isSelfOutput = $true
          break
        }
      }
    }
    if ($isSelfOutput) {
      # 防自吃死循环：历史误用 -Out 写入的探针输出不是插件自报，严禁走 DEG_BAD_SCHEMA。
      [void]$degradations.Add($DEG_NO_ENFORCEMENT)
      [void]$unknowns.Add($MSG_PROBE_SELF_OUTPUT)
      [void]$notes.Add("检测到 $path 由探针写出（generatedBy=$generatedBy）而非宿主插件自报：已忽略并按插件报告未生成处理")
      $empty.unknowns = $unknowns.ToArray(); $empty.degradations = $degradations.ToArray(); $empty.notes = $notes.ToArray()
      return $empty
    }
  }
  if ($null -eq $report -or (Get-PropertyValue -Object $report -Key 'schema') -ne $SCHEMA) {
    [void]$degradations.Add($DEG_BAD_SCHEMA)
    $actualSchema = if ($null -eq $report) { 'null' }
      elseif ($report -is [System.Collections.IDictionary] -or $report -is [System.Management.Automation.PSCustomObject]) {
        [string](Get-PropertyValue -Object $report -Key 'schema')
      } else { '不是 JSON 对象' }
    [void]$unknowns.Add("插件边界报告的 schema 不是 $SCHEMA（实际 '$actualSchema'）：不做兼容解析，按 generic 处理")
    $empty.unknowns = $unknowns.ToArray(); $empty.degradations = $degradations.ToArray(); $empty.notes = $notes.ToArray()
    return $empty
  }
  try {
    $rawGenAt = [string](Get-PropertyValue -Object $report -Key 'generatedAt')
    $parsedAt = [datetime]::Parse(
      $rawGenAt,
      [Globalization.CultureInfo]::InvariantCulture,
      [Globalization.DateTimeStyles]::RoundtripKind)
    if ($parsedAt.Kind -eq [DateTimeKind]::Unspecified) {
      $generatedAt = [datetime]::SpecifyKind($parsedAt, [DateTimeKind]::Utc)
    } else {
      $generatedAt = $parsedAt.ToUniversalTime()
    }
    $ageMs = ([datetime]::UtcNow - $generatedAt).TotalMilliseconds
  } catch {
    [void]$degradations.Add($DEG_BAD_SCHEMA)
    [void]$unknowns.Add("插件边界报告的 generatedAt 解析不了：$($_.Exception.Message)")
    $empty.unknowns = $unknowns.ToArray(); $empty.degradations = $degradations.ToArray(); $empty.notes = $notes.ToArray()
    return $empty
  }
  $stale = $false
  $future = $ageMs -lt (-1 * $FUTURE_TOLERANCE_MS)
  if ($ageMs -gt $MAX_AGE_MS -or $future) {
    if ($future) {
      [void]$degradations.Add($DEG_FUTURE)
      [void]$unknowns.Add("边界报告生成于 $($report.generatedAt)：时间戳来自未来（时钟偏移？）——有效期判据失效，按超期同档处置")
      [void]$notes.Add("报告的时间戳来自未来（生成于 $($report.generatedAt)）：时钟偏移或写入方时钟不准，按超期同档处置")
    } else {
      [void]$degradations.Add($DEG_STALE)
      [void]$notes.Add("插件边界报告已超期（生成于 $($report.generatedAt)）：需由宿主插件重启或重载刷新，探针无法代写 D4 自报")
    }
    $stale = $true
  }
  return @{
    report = $report
    unknowns = $unknowns.ToArray()
    degradations = $degradations.ToArray()
    notes = $notes.ToArray()
    stale = $stale
  }
}

function Get-EvidenceValue {
  param($Report, [string]$Key, $Fallback)
  $evidence = Get-PropertyValue -Object $Report -Key 'evidence'
  $value = Get-PropertyValue -Object $evidence -Key $Key
  if ($null -eq $value) { return $Fallback }
  return $value
}

function ConvertTo-EvidenceValue {
  param($Value)
  if ($Value -is [bool]) { return $Value }
  if ($Value -is [string] -and $Value.Trim() -ne '') { return $Value }
  return $EVIDENCE_UNKNOWN
}

function Resolve-WriteScopeGate {
  param([string]$HarnessHome, $Plugin)
  $pluginConfig = Get-PropertyValue -Object $Plugin -Key 'config'
  if ($null -ne $pluginConfig) {
    $reported = Get-PropertyValue -Object $pluginConfig -Key $WRITE_SCOPE_GATE_KEY
    if ($reported -is [string] -and ($WRITE_SCOPE_GATE_MODES -contains [string]$reported)) {
      return @{ gate = [string]$reported; source = 'boundary-report'; unknowns = @() }
    }
  }
  $schemaPath = [IO.Path]::Combine($HarnessHome, $PLUGIN_SCHEMA_RELATIVE)
  if (-not [System.IO.File]::Exists($schemaPath)) {
    $pluginDir = [IO.Path]::Combine($HarnessHome, 'plugins', $PLUGIN_ID)
    if (-not [System.IO.Directory]::Exists($pluginDir)) {
      return @{ gate = $WRITE_SCOPE_GATE_ABSENT; source = 'absent'; unknowns = @() }
    }
    return @{
      gate = $EVIDENCE_UNKNOWN; source = 'unknown'
      unknowns = @("插件源码 $PLUGIN_SCHEMA_LABEL 读不到：写作用域门的真缺省取不出来，档位记 unknown（**不许当 off 用**）")
    }
  }
  try {
    $number = 0
    foreach ($line in [System.IO.File]::ReadLines($schemaPath, [System.Text.Encoding]::UTF8)) {
      $number++
      if ($line -notmatch $WRITE_SCOPE_GATE_DECL) { continue }
      $value = [string]$Matches[1]
      if ($WRITE_SCOPE_GATE_MODES -contains $value) {
        return @{ gate = $value; source = "plugin-default($PLUGIN_SCHEMA_LABEL`:$number)"; unknowns = @() }
      }
      return @{
        gate = $EVIDENCE_UNKNOWN; source = 'unknown'
        unknowns = @("插件源码 ${PLUGIN_SCHEMA_LABEL}:$number 声明的 writeScopeGate 缺省值 '$value' 不在 $($WRITE_SCOPE_GATE_MODES -join '/') 里：档位记 unknown（不许按某个档位行事）")
      }
    }
  } catch {
    return @{
      gate = $EVIDENCE_UNKNOWN; source = 'unknown'
      unknowns = @("插件源码 $PLUGIN_SCHEMA_LABEL 读不动（$($_.Exception.Message)）：写作用域门档位记 unknown")
    }
  }
  return @{
    gate = $EVIDENCE_UNKNOWN; source = 'unknown'
    unknowns = @("插件源码 $PLUGIN_SCHEMA_LABEL 里没有 writeScopeGate 的声明行：档位记 unknown（**不许当 off 用**）")
  }
}

function Add-ProvenanceField {
  param($Sources, [string]$Name, [string]$Field, [string]$At, [bool]$Stale)
  if (-not $Sources.ContainsKey($Name)) {
    $Sources[$Name] = @{
      at = $(if ($At) { $At } else { 'unknown' })
      stale = [bool]$Stale
      fields = (New-Object System.Collections.ArrayList)
    }
  }
  if (-not ($Sources[$Name].fields -contains $Field)) { [void]$Sources[$Name].fields.Add($Field) }
}

function New-BoundaryReport {
  param([string]$HarnessHome, [string]$WorkingDir, [string]$PreHostId, [string[]]$PreHostNotes, [string[]]$PreHostUnknowns)
  $notes = New-Object System.Collections.ArrayList
  $preUnknowns = @()
  if ($PreHostId) {
    $hostName = $PreHostId
    foreach ($note in @($PreHostNotes)) { if ($note) { [void]$notes.Add($note) } }
    if ($PreHostUnknowns) { $preUnknowns = @($PreHostUnknowns) }
  } else {
    $resolved = Resolve-HostAndHome -ExplicitHome $HarnessHome -WorkingDir $WorkingDir
    $hostName = [string]$resolved.host
    foreach ($note in $resolved.notes) { [void]$notes.Add($note) }
    if ($resolved.unknowns) { $preUnknowns = @($resolved.unknowns) }
  }
  $shell = Get-ShellCapability
  $board = Get-TaskboardCapability -WorkingDir $WorkingDir
  foreach ($note in $board.notes) { [void]$notes.Add($note) }
  $skillctl = Get-SkillControl -HarnessHome $HarnessHome
  foreach ($note in $skillctl.notes) { [void]$notes.Add($note) }

  $pluginRead = Read-PluginBoundary -HarnessHome $HarnessHome
  $plugin = $pluginRead.report
  foreach ($note in $pluginRead.notes) { [void]$notes.Add($note) }
  $unknowns = New-Object System.Collections.ArrayList
  foreach ($item in $pluginRead.unknowns) { [void]$unknowns.Add($item) }
  $degradations = New-Object System.Collections.ArrayList
  foreach ($item in $pluginRead.degradations) { [void]$degradations.Add($item) }

  $pluginHost = Get-PropertyValue -Object $plugin -Key 'host'
  if ($pluginHost -and ($HOSTS -contains [string]$pluginHost)) { $hostName = [string]$pluginHost }
  if ($hostName -eq 'generic' -and $preUnknowns.Count -gt 0) {
    foreach ($item in $preUnknowns) {
      if ($item -and (-not $unknowns.Contains($item))) { [void]$unknowns.Add($item) }
    }
  }

  $capability = Get-HostCeiling -HostId $hostName -Shell $shell -Board $board.board
  $pluginLevels = Get-PropertyValue -Object $plugin -Key 'levels'
  if ($null -eq $plugin) {
    if ($hostName -eq 'dsh') {
      [void]$unknowns.Add('插件边界报告缺失：按设计 §5.3 第 2 行按 L3a 行动（能力面记 DSH 宿主天花板 L3b，强制面按 unknown）')
    } elseif ($hostName -eq 'workbuddy') {
      [void]$unknowns.Add('宿主 workbuddy：引擎 hooks 透传（2026-10-11 实测，非官方文档承诺）——能力面记宿主天花板 L3b；未挂拦截点（enforcement=unknown）→ 按 L3a 行动，配具名门并实测后限范围内 L3b')
    }
  } else {
    $reportedCapability = Get-PropertyValue -Object $pluginLevels -Key 'capability'
    if ($null -ne $reportedCapability -and ([string]$reportedCapability) -ne $capability) {
      [void]$unknowns.Add("$MSG_CAPABILITY_MISMATCH（报告写 $([string]$reportedCapability)，本脚本按宿主推导为 $capability）")
    }
  }

  $enforcement = 'unknown'
  if ($null -ne $plugin) {
    if ($pluginRead.stale) {
      [void]$unknowns.Add('插件边界报告已超期：其中的 enforcement 不采信，按 unknown 处理')
    } else {
      $enforcement = [string](Get-PropertyValue -Object $pluginLevels -Key 'enforcement')
      if (($TIERS + @('unknown')) -notcontains $enforcement) { $enforcement = 'unknown' }
    }
    $hookValue = Get-EvidenceValue -Report $plugin -Key 'hook.tools/pre-execute' -Fallback $false
    if ($enforcement -eq 'L3b' -and $hookValue -ne $true) {
      [void]$unknowns.Add("$DEG_CONTRADICTION（插件报告里 enforcement=L3b 但 hook.tools/pre-execute 不是 true）")
      [void]$degradations.Add($DEG_CONTRADICTION)
      $enforcement = 'L3a'
    }
  }
  if (($TIERS -contains $capability) -and ($TIERS -contains $enforcement) `
      -and ($TIERS.IndexOf($enforcement) -gt $TIERS.IndexOf($capability))) {
    [void]$unknowns.Add("$DEG_CONTRADICTION（插件报告自报 enforcement=$enforcement 高于宿主天花板 capability=$capability，收敛为 $capability）")
    [void]$degradations.Add($DEG_CONTRADICTION)
    $enforcement = $capability
  }

  $effective = Get-EffectiveLevel -Capability $capability -Enforcement $enforcement

  $evidence = [ordered]@{}
  foreach ($name in $TOOL_EVIDENCE) {
    $evidence["tool.$name"] = ConvertTo-EvidenceValue (Get-EvidenceValue -Report $plugin -Key "tool.$name" -Fallback $null)
  }
  $pluginEvidence = Get-PropertyValue -Object $plugin -Key 'evidence'
  $evidencePropertyCount = 0
  if ($null -ne $pluginEvidence) {
    foreach ($property in $pluginEvidence.PSObject.Properties) {
      $evidencePropertyCount++
      if (-not $property.Name.StartsWith('tool.')) { continue }
      if ($evidence.Contains($property.Name)) { continue }
      $evidence[$property.Name] = ConvertTo-EvidenceValue $property.Value
    }
  }
  if ($evidencePropertyCount -eq 0) {
    [void]$unknowns.Add('工具存在性（P8 的五项）拿不到：没有插件自报，也没有模型侧工具表可查——这五项一律记 unknown（**拿不到 ≠ 否**；模型侧要判自己工具表里有没有这些工具）')
  }
  $evidence['hook.tools/pre-execute'] = ConvertTo-EvidenceValue (Get-EvidenceValue -Report $plugin -Key 'hook.tools/pre-execute' -Fallback $null)
  $evidence['service.agentTeams'] = ConvertTo-EvidenceValue (Get-EvidenceValue -Report $plugin -Key 'service.agentTeams' -Fallback $null)
  $evidence['shell.pwsh'] = ($shell -eq 'full')
  $evidence['skillctl'] = $skillctl.skillctl
  $evidenceSource = if ($evidencePropertyCount -gt 0) { 'plugin-report' } else { 'none' }

  $gateResult = Resolve-WriteScopeGate -HarnessHome $HarnessHome -Plugin $plugin
  foreach ($item in $gateResult.unknowns) { [void]$unknowns.Add($item) }
  $config = [ordered]@{ coexistence = 'auto'; writeScopeGate = 'off'; writeScopeGateSource = 'unknown' }
  $config['writeScopeGate'] = [string]$gateResult.gate
  $config['writeScopeGateSource'] = [string]$gateResult.source
  $hasReportedCoexistence = $false
  $pluginConfig = Get-PropertyValue -Object $plugin -Key 'config'
  if ($null -ne $pluginConfig) {
    $coexistence = Get-PropertyValue -Object $pluginConfig -Key 'coexistence'
    if ($coexistence -is [string] -and ([string]$coexistence).Trim() -ne '') {
      $config['coexistence'] = [string]$coexistence
      $hasReportedCoexistence = $true
    }
  }

  $deploymentAdvice = Get-DeploymentAdvice -Effective $effective -WriteScopeGate $config['writeScopeGate']
  foreach ($line in $deploymentAdvice.lines) { [void]$degradations.Add($line) }
  if ($hostName -eq 'workbuddy') { [void]$degradations.Add($DEG_WORKBUDDY) }
  if ($hostName -eq 'generic') { [void]$degradations.Add($DEG_GENERIC) }

  $hostVersionResult = Get-HostVersion -HarnessHome $HarnessHome
  $hostVersion = [string]$hostVersionResult.version
  $hostVersionSource = [string]$hostVersionResult.source

  # ── 来源记账（provenance，与 .py 严格字典序同构） ───────────────────────
  $sources = @{}
  $reportAt = ''
  $reportStale = [bool]$pluginRead.stale
  if ($plugin) {
    $rawAt = Get-PropertyValue -Object $plugin -Key 'generatedAt'
    if ($rawAt) { $reportAt = [string]$rawAt }
    $pluginHostValue = Get-PropertyValue -Object $plugin -Key 'host'
    if ($pluginHostValue -and ($HOSTS -contains [string]$pluginHostValue)) {
      Add-ProvenanceField -Sources $sources -Name 'plugin-report' -Field 'host' -At $reportAt -Stale $reportStale
    }
    $pluginEvidence = Get-PropertyValue -Object $plugin -Key 'evidence'
    if ($pluginEvidence) {
      foreach ($evidenceProp in $pluginEvidence.PSObject.Properties) {
        Add-ProvenanceField -Sources $sources -Name 'plugin-report' -Field ("evidence." + $evidenceProp.Name) -At $reportAt -Stale $reportStale
      }
    }
    if ($hasReportedCoexistence) {
      Add-ProvenanceField -Sources $sources -Name 'plugin-report' -Field 'config.coexistence' -At $reportAt -Stale $reportStale
    }
  }

  if ($hostVersionSource -eq 'unknown') {
    $pluginVersion = Get-PropertyValue -Object $plugin -Key 'hostVersion'
    if ($pluginVersion -and $pluginVersion -ne 'unknown') {
      $hostVersion = [string]$pluginVersion
      $hostVersionSource = 'plugin-report'
      Add-ProvenanceField -Sources $sources -Name 'plugin-report' -Field 'hostVersion' -At $reportAt -Stale $reportStale
      if ($reportStale) { [void]$degradations.Add($DEG_STALE_VERSION) }
    }
  }
  if ([string]$gateResult.source -eq 'boundary-report') {
    Add-ProvenanceField -Sources $sources -Name 'plugin-report' -Field ("config." + $WRITE_SCOPE_GATE_KEY) -At $reportAt -Stale $reportStale
  }

  $report = [ordered]@{
    schema = $SCHEMA
    generatedAt = ([datetime]::UtcNow.ToString('yyyy-MM-ddTHH:mm:ssZ', [Globalization.CultureInfo]::InvariantCulture))
    generatedBy = $GENERATOR
    host = $hostName
    hostVersion = $hostVersion
    hostVersionSource = $hostVersionSource
    levels = [ordered]@{
      capability = $capability
      enforcement = $enforcement
      effective = $effective
    }
    evidence = $evidence
    evidenceSource = $evidenceSource
    config = $config
    unknowns = $unknowns.ToArray()
    degradations = @(Get-SortedUniqueOrdinal -Items $degradations)
  }
  if ($sources.Count -gt 0) {
    $provenance = [ordered]@{}
    foreach ($sourceName in @(Get-SortedUniqueOrdinal -Items $sources.Keys)) {
      $sourceEntry = $sources[$sourceName]
      $provenance[$sourceName] = [ordered]@{
        at = $sourceEntry.at
        stale = $sourceEntry.stale
        fields = @(Get-SortedUniqueOrdinal -Items $sourceEntry.fields)
      }
    }
    $report['provenance'] = $provenance
  }
  $report['selfCheck'] = Test-SelfCheck -Report ($report | ConvertTo-Json -Depth 8 | ConvertFrom-Json)
  return @{ report = $report; notes = $notes.ToArray() }
}

function Test-SelfCheck {
  param($Report)
  $problems = New-Object System.Collections.ArrayList
  $lines = New-Object System.Collections.ArrayList
  $levels = Get-PropertyValue -Object $Report -Key 'levels'
  if ($null -eq $levels) {
    return @{ ok = $false; lines = @('levels 段缺失或不是对象：报告不可用'); problems = @('levels 段缺失或不是对象') }
  }
  $capability = [string](Get-PropertyValue -Object $levels -Key 'capability')
  $enforcement = [string](Get-PropertyValue -Object $levels -Key 'enforcement')
  $effective = [string](Get-PropertyValue -Object $levels -Key 'effective')
  $legal = $TIERS + @('unknown')
  $badLevel = $false
  foreach ($pair in @(@('capability', $capability), @('enforcement', $enforcement), @('effective', $effective))) {
    if ($legal -notcontains $pair[1]) {
      $badLevel = $true
      [void]$problems.Add("levels.$($pair[0]) 不是合法等级（实际 $($pair[1])）")
    }
  }
  if (-not $badLevel) {
    if ($capability -eq 'unknown') {
      $ok = ($effective -eq 'unknown')
      [void]$lines.Add("能力面 unknown → effective 必须是 unknown（实际 $effective）")
    } elseif ($effective -eq 'unknown') {
      $ok = $true
      [void]$lines.Add('effective 取 unknown（保守），不越界')
    } else {
      $bound = if ($enforcement -eq 'unknown') { Get-LowerTier -A $capability -B 'L3a' } else { Get-LowerTier -A $capability -B $enforcement }
      $ok = ($TIERS.IndexOf($effective) -le $TIERS.IndexOf($bound))
      [void]$lines.Add("effective $effective ≤ $bound（capability $capability / enforcement $enforcement）")
    }
    if (-not $ok) { [void]$problems.Add("违反 I6：$($lines[$lines.Count - 1])") }
  }
  $evidence = Get-PropertyValue -Object $Report -Key 'evidence'
  if ($null -eq $evidence) {
    [void]$problems.Add('evidence 段缺失或不是对象')
  } else {
    foreach ($key in $FIXED_EVIDENCE) {
      if ($null -eq (Get-PropertyValue -Object $evidence -Key $key)) {
        [void]$problems.Add("evidence 缺必需键 $key（schema 冻结：四个固定键一个都不能少）")
      }
    }
    if ($enforcement -eq 'L3b' -and (Get-PropertyValue -Object $evidence -Key 'hook.tools/pre-execute') -ne $true) {
      [void]$problems.Add("enforcement=L3b 但 evidence['hook.tools/pre-execute'] 不是 true（§5.3 第 5 行：取保守值）")
    }
    if ((Get-PropertyValue -Object $Report -Key 'evidenceSource') -eq 'none') {
      foreach ($property in $evidence.PSObject.Properties) {
        if ($property.Value -isnot [bool] -or $property.Value -ne $false) { continue }
        if ($property.Name.StartsWith('tool.') -or ($PLUGIN_REPORTED_EVIDENCE -contains $property.Name)) {
          [void]$problems.Add("evidence['$($property.Name)'] 写成 false，但这次没有任何插件自报（evidenceSource=none）：拿不到要写 unknown")
        }
      }
    }
  }
  $config = Get-PropertyValue -Object $Report -Key 'config'
  if ($null -eq $config) {
    [void]$problems.Add('config 段缺失或不是对象')
  } elseif (-not ((Get-PropertyValue -Object $config -Key $WRITE_SCOPE_GATE_KEY) -is [string]) `
      -or [string]::IsNullOrEmpty([string](Get-PropertyValue -Object $config -Key $WRITE_SCOPE_GATE_KEY))) {
    [void]$problems.Add("config.$WRITE_SCOPE_GATE_KEY 缺失或不是非空字符串")
  }
  foreach ($key in @('unknowns', 'degradations')) {
    $value = Get-PropertyValue -Object $Report -Key $key
    if ($null -eq $value) { [void]$problems.Add("$key 不是字符串数组"); continue }
    foreach ($item in @($value)) {
      if ($item -isnot [string]) { [void]$problems.Add("$key 不是字符串数组"); break }
    }
  }
  $keys = @('generatedAt', 'generatedBy', 'host', 'hostVersion', 'levels', 'evidence', 'config', 'unknowns', 'degradations')
  $complete = $true
  foreach ($key in $keys) { if ($null -eq (Get-PropertyValue -Object $Report -Key $key)) { $complete = $false } }
  $rawVersionSource = Get-PropertyValue -Object $Report -Key 'hostVersionSource'
  $reportedVersionSource = if ($null -ne $rawVersionSource) { [string]$rawVersionSource } else { 'unspecified' }
  if ($null -ne $rawVersionSource -and ($HOST_VERSION_SOURCES -notcontains [string]$rawVersionSource)) {
    [void]$problems.Add("hostVersionSource 不是合法来源（实际 $([string]$rawVersionSource)，合法值 $($HOST_VERSION_SOURCES -join '/')）")
  }
  $provenanceBlock = Get-PropertyValue -Object $Report -Key 'provenance'
  if ($null -ne $provenanceBlock) {
    if ($provenanceBlock -isnot [System.Management.Automation.PSCustomObject]) {
      [void]$problems.Add('provenance 存在但不是对象')
    } else {
      foreach ($provProp in $provenanceBlock.PSObject.Properties) {
        $provEntry = $provProp.Value
        if ($null -eq (Get-PropertyValue -Object $provEntry -Key 'fields')) {
          [void]$problems.Add("provenance[$($provProp.Name)] 缺 fields 数组")
        } elseif ($null -eq (Get-PropertyValue -Object $provEntry -Key 'at')) {
          [void]$problems.Add("provenance[$($provProp.Name)] 缺 at（来源时刻）")
        }
      }
    }
  }
  [void]$lines.Add("schema = $(Get-PropertyValue -Object $Report -Key 'schema')；字段齐全 = $complete")
  [void]$lines.Add("hostVersion = $(Get-PropertyValue -Object $Report -Key 'hostVersion')（来源 $reportedVersionSource）")
  [void]$lines.Add("evidenceSource = $(Get-PropertyValue -Object $Report -Key 'evidenceSource')（none 时只有插件说得出来的那几项只能是 unknown）")
  [void]$lines.Add("config.writeScopeGate = $(Get-PropertyValue -Object $config -Key $WRITE_SCOPE_GATE_KEY)（出处 $(Get-PropertyValue -Object $config -Key 'writeScopeGateSource')）")
  foreach ($name in $TOOL_EVIDENCE) {
    [void]$lines.Add("evidence.tool.$name = $(Get-PropertyValue -Object $evidence -Key "tool.$name")")
  }
  return @{
    ok = [bool]($problems.Count -eq 0 -and (Get-PropertyValue -Object $Report -Key 'schema') -eq $SCHEMA)
    lines = $lines.ToArray()
    problems = $problems.ToArray()
  }
}

function Get-HumanSection {
  param($Report)
  $levels = Get-PropertyValue -Object $Report -Key 'levels'
  $capability = [string](Get-PropertyValue -Object $levels -Key 'capability')
  $enforcement = [string](Get-PropertyValue -Object $levels -Key 'enforcement')
  $effective = [string](Get-PropertyValue -Object $levels -Key 'effective')
  $config = Get-PropertyValue -Object $Report -Key 'config'
  $gate = [string](Get-PropertyValue -Object $config -Key 'writeScopeGate')
  $derived = Get-DeploymentAdvice -Effective $effective -WriteScopeGate $gate
  $cannot = New-Object System.Collections.ArrayList
  foreach ($item in @((Get-PropertyValue -Object $Report -Key 'degradations'))) { [void]$cannot.Add([string]$item) }
  foreach ($line in $derived.lines) { if (-not $cannot.Contains($line)) { [void]$cannot.Add($line) } }
  $cannotText = '（没有已知限制）'
  if ($cannot.Count -gt 0) { $cannotText = ($cannot -join '；') }
  return @(
    "① 当前宿主：$($Report.host)（版本 $($Report.hostVersion)），报告由 $($Report.generatedBy) 于 $($Report.generatedAt) 生成"
    "② 能力面 $capability / 强制面 $enforcement / 有效级别 $effective"
    "③ 本次部署不能做的事：$cannotText"
    "④ $($derived.advice)"
  ) -join "`n"
}

# ── 主流程 ─────────────────────────────────────────────────────────────────────
$explicitWorkDir = $WorkDir
$workDir = [System.IO.Directory]::GetCurrentDirectory()
if ($explicitWorkDir) { $workDir = [IO.Path]::GetFullPath($explicitWorkDir) }

if ($HarnessHomePath) {
  $candidateHome = [IO.Path]::GetFullPath($HarnessHomePath)
  if (-not [System.IO.Directory]::Exists($candidateHome)) {
    [Console]::Error.WriteLine("probe_host.ps1: -Home 指向的目录不存在：$candidateHome")
    exit 1
  }
}

try {
  $context = Resolve-HostAndHome -ExplicitHome $HarnessHomePath -WorkingDir $workDir
  $harnessHome = [string]$context.home
} catch {
  [Console]::Error.WriteLine("probe_host.ps1: 探测彻底跑不动（家目录解析失败）：$($_.Exception.Message)")
  exit 3
}

if ($OutFile) {
  $pluginBoundaryPath = [IO.Path]::Combine($harnessHome, $BOUNDARY_RELATIVE)
  if ((Get-CanonicalTargetPath -TargetPath $OutFile) -eq (Get-CanonicalTargetPath -TargetPath $pluginBoundaryPath)) {
    [Console]::Error.WriteLine("probe_host.ps1: 拒绝写入 $OutFile：该路径是宿主插件自报边界落点（$pluginBoundaryPath），探针覆盖会导致自吃污染")
    exit 1
  }
}

try {
  $composed = New-BoundaryReport -HarnessHome $harnessHome -WorkingDir $workDir -PreHostId ([string]$context.host) -PreHostNotes ([string[]]$context.notes) -PreHostUnknowns ([string[]]$context.unknowns)
} catch {
  [Console]::Error.WriteLine("probe_host.ps1: 探测彻底跑不动（家目录读不了）：$($_.Exception.Message)")
  exit 3
}

$report = $composed.report
$jsonText = $report | ConvertTo-Json -Depth 8
if ($OutFile) {
  try {
    [IO.File]::WriteAllText($OutFile, $jsonText, (New-Object Text.UTF8Encoding($false)))
  } catch {
    [Console]::Error.WriteLine("probe_host.ps1: 报告写不进 $OutFile：$($_.Exception.Message)")
    exit 3
  }
}
Write-Output $jsonText
if ($Human) { [Console]::Error.WriteLine((Get-HumanSection -Report $report)) }
foreach ($note in $composed.notes) { [Console]::Error.WriteLine("probe_host.ps1: $note") }
if (-not $report.selfCheck.ok) {
  [Console]::Error.WriteLine("probe_host.ps1: 报告没通过自校验（selfCheck.ok=false，探测脚本缺陷）：$((@($report.selfCheck.problems) -join '；'))")
}
exit 0
