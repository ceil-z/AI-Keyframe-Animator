$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
$Root = Join-Path $env:LOCALAPPDATA "AIKeyframeAnimator"
$Source = $PSScriptRoot
$Addon = "ai_keyframe_animator-4.2.2-blender42plus.zip"
$Legacy = "ai_keyframe_animator-4.2.2-legacy36_41.zip"
New-Item -ItemType Directory -Force -Path $Root | Out-Null
if ([IO.Path]::GetFullPath($Source) -ne [IO.Path]::GetFullPath($Root)) {
  foreach($f in @("Setup.ps1","Setup.cmd","StartBackend.ps1","StartBackend.cmd",$Addon,$Legacy,"README.md","README_zh.md","USER_GUIDE_zh.md","USER_GUIDE_en.md","PUBLISH_zh.md","PUBLISH_en.md","FREE_CPU_zh.md","FREE_CPU_en.md","runtime")) {
    if($f -eq "runtime"){
      $dst=Join-Path $Root "runtime";New-Item -ItemType Directory -Force $dst | Out-Null
      Copy-Item -Path (Join-Path $Source "runtime\*") -Destination $dst -Recurse -Force
    }else{Copy-Item -Path (Join-Path $Source $f) -Destination $Root -Force}
  }
}
$ConfigFile = Join-Path $Root "setup.json"
$Config = @{profile="Free-CPU"; backend="FREE_PROCEDURAL"; base_url=""; model="HY-Motion-1.0-Lite"; gguf="Qwen3-8B-Q4_K_M.gguf"; flow_exe=""}
if(Test-Path $ConfigFile) {
  try { $saved = Get-Content $ConfigFile -Raw | ConvertFrom-Json; $saved.PSObject.Properties | ForEach-Object {$Config[$_.Name]=$_.Value} } catch {}
}
$Data = if($Config.data_root){$Config.data_root}else{$Root}
New-Item -ItemType Directory -Force -Path $Data | Out-Null
function Save-Config { $Config | ConvertTo-Json -Depth 5 | Set-Content -Path $ConfigFile -Encoding UTF8 }
function Ask($Message) { return ((Read-Host "$Message [y/N]") -match "^[yY]$") }
function Run($Exe,[string[]]$Arguments) {
  Write-Host ("Running: " + $Exe + " " + ($Arguments -join " ")) -ForegroundColor Cyan
  & $Exe @Arguments | Out-Host
  if($LASTEXITCODE -ne 0){throw "Command failed: $Exe (exit $LASTEXITCODE)"}
}
function Command-Path($Name) { $c=Get-Command $Name -ErrorAction SilentlyContinue; if($c){return $c.Source}; return "" }
function Find-Blender {
  if($Config.blender -and (Test-Path $Config.blender -PathType Leaf)){return $Config.blender}
  $p=Command-Path "blender.exe";if($p){return $p}
  $candidates=@(Get-ChildItem "$env:ProgramFiles\Blender Foundation\Blender*\blender.exe" -ErrorAction SilentlyContinue | Sort-Object FullName -Descending)
  if($candidates.Count){return $candidates[0].FullName}
  $p=Read-Host "请输入 Blender 3.6+ 的 blender.exe 完整路径（空=稍后手动安装）"
  $p=$p.Trim('"');if($p -and (Test-Path $p -PathType Leaf)){return $p}
  return ""
}
function Install-Addon {
  if(Get-Process blender -ErrorAction SilentlyContinue){throw "请先保存并关闭所有 Blender 窗口，避免覆盖偏好设置。"}
  $b=Find-Blender
  if(!$b){Write-Host "请在 Blender 中从磁盘安装: $(Join-Path $Root $Addon)";return}
  $versionText=(& $b --version | Select-Object -First 1)
  if($versionText -notmatch "Blender (\d+)\.(\d+)\.(\d+)"){throw "无法识别 Blender 版本: $versionText"}
  $version=[version]::new([int]$Matches[1],[int]$Matches[2],[int]$Matches[3])
  if($version -lt [version]"3.6.0"){throw "最低 Blender 3.6；推荐 4.5 LTS"}
  Write-Host "Selected Blender: $b ($version)"
  if(!(Ask "确认安装/更新到此 Blender 版本？")){return}
  if($version -lt [version]"4.2.0"){
    Write-Warning "3.6–4.1 传统插件适配属于预览支持，尚未实机验证。"
  }elseif($version -ge [version]"5.0.0"){
    Write-Warning "Blender 5.x 或更新版需按实机测试确认兼容性。"
  }
  $Config.blender=$b;Save-Config
  # Uses Blender's supported CLI rather than copying into version-dependent extension folders.
  if($version -lt [version]"4.2.0"){
    Run $b @("--background","--python-exit-code","1","--python",(Join-Path $Root "runtime\install_legacy.py"),"--",(Join-Path $Root $Legacy))
  }else{
    Run $b @("--command","extension","install-file","-r","user_default","--enable",(Join-Path $Root $Addon))
  }
  Run $b @("--background","--python-exit-code","1","--python",(Join-Path $Root "runtime\configure_blender.py"),"--","apply")
  Write-Host "Blender 扩展安装和配置命令成功。请启动 Blender 并测试各服务。" -ForegroundColor Green
}
function Find-Flow {
  if($Config.flow_exe -and (Test-Path $Config.flow_exe -PathType Leaf)){return $Config.flow_exe}
  $p=Join-Path $Data "FlowHMR"
  if(Test-Path $p){$f=Get-ChildItem $p -Filter FlowHMR.exe -Recurse -File -ErrorAction SilentlyContinue | Select-Object -First 1;if($f){return $f.FullName}}
  foreach($c in @("C:\FlowHMR\FlowHMR.exe","D:\FlowHMR\FlowHMR.exe")){if(Test-Path $c){return $c}}
  return ""
}
function Fetch-Release($Repo,$AssetName,$Target) {
  $url="https://api.github.com/repos/$Repo/releases/latest"
  $release=Invoke-RestMethod -Uri $url -Headers @{"User-Agent"="AIAnimatorSetup/4.1";Accept="application/vnd.github+json"}
  $asset=@($release.assets | Where-Object {$_.name -eq $AssetName})
  if($asset.Count -ne 1){throw "发布版本 $($release.tag_name) 未找到唯一资产 $AssetName；请从项目发布页手动下载。"}
  $a=$asset[0]
  Write-Host "Release: $Repo $($release.tag_name) / $($a.name) / $([math]::Round($a.size/1GB,2)) GB"
  if(!(Ask "确认从上游 GitHub 下载并使用该发行文件？")){throw "用户取消"}
  $uri=[Uri]$a.browser_download_url
  if($uri.Scheme -ne "https" -or $uri.Host -ne "github.com" -or !$uri.AbsolutePath.StartsWith("/$Repo/releases/download/")){throw "Unexpected release URL"}
  if(!(Test-Path $Target) -or (Get-Item $Target).Length -ne $a.size) {
    $tmp="$Target.part"
    $curl=Command-Path "curl.exe"
    if($curl){Run $curl @("-fL","--retry","3","--output",$tmp,$uri.AbsoluteUri)}
    else{Invoke-WebRequest -UseBasicParsing -Uri $uri.AbsoluteUri -OutFile $tmp}
    if((Get-Item $tmp).Length -ne $a.size){throw "下载长度与发布资产不一致"}
    Move-Item $tmp $Target -Force
  }
  if($a.digest -and $a.digest.StartsWith("sha256:")) {
    if((Get-FileHash $Target -Algorithm SHA256).Hash.ToLower() -ne $a.digest.Substring(7).ToLower()){throw "SHA256 校验失败，请删除下载文件并重试"}
    Write-Host "GitHub release SHA256 verified."
  }else{Write-Warning "上游未提供摘要；仅验证 HTTPS 来源和文件长度。"}
  return $release.tag_name
}
function Setup-Flow {
  $p=Find-Flow
  if(!$p) {
    $p=(Read-Host "已有 FlowHMR.exe？输入路径；空=下载官方 Windows 便携包").Trim('"')
    if($p -and !(Test-Path $p -PathType Leaf)){throw "找不到 FlowHMR.exe"}
  }
  if(!$p) {
    $zip=Join-Path $Data "FlowHMR-Windows.zip"
    $Config.flow_release=Fetch-Release "xiaoerofficial021-collab/FlowHMR-Windows" "FlowHMR-Windows.zip" $zip
    $dir=Join-Path $Data "FlowHMR"
    if(Test-Path $dir){throw "已有 FlowHMR 目录但未找到 exe；请指定已有程序或移动损坏目录，不自动覆盖。"}
    Expand-Archive -Path $zip -DestinationPath $dir
    $p=Find-Flow
    if(!$p){throw "便携包解压后未找到 FlowHMR.exe"}
  }
  $Config.flow_exe=$p;Save-Config
  Write-Host "FlowHMR 程序: $p" -ForegroundColor Green
  Write-Host "首次运行仍需在 FlowHMR 内选择运行环境、下载公开模型、导入 MANO/SMPL-H 官方模型，并开启 MCP。"
  if(Ask "现在启动 FlowHMR 桌面程序？"){Start-Process -FilePath $p -WorkingDirectory (Split-Path $p)}
}
function Get-Python310 {
  $launcher=Command-Path "py.exe"
  if($launcher) {
    $p=& $launcher -3.10 -c "import sys; print(sys.executable)" 2>$null
    if($LASTEXITCODE -eq 0 -and $p){return ([string]($p | Select-Object -Last 1)).Trim()}
  }
  $default=Join-Path $env:LOCALAPPDATA "Programs\Python\Python310\python.exe"
  if(Test-Path $default){return $default}
  $p=(Read-Host "输入 Python 3.10 的 python.exe 路径；空=通过 winget 安装").Trim('"')
  if($p -and (Test-Path $p)){return $p}
  $winget=Command-Path "winget.exe"
  if(!$winget -or !(Ask "安装 Python 3.10（官方 winget 包）？")){throw "需要 Python 3.10"}
  Run $winget @("install","--id","Python.Python.3.10","-e","--accept-package-agreements","--accept-source-agreements")
  if(Test-Path $default){return $default}
  throw "Python 已请求安装，请重新启动 Setup.cmd 或输入 python.exe 路径。"
}
function Get-Git {
  $g=Command-Path "git.exe"
  if($g){return $g}
  $g=Join-Path $env:ProgramFiles "Git\cmd\git.exe";if(Test-Path $g){return $g}
  $g=(Read-Host "输入 git.exe 路径；空=通过 winget 安装").Trim('"')
  if($g -and (Test-Path $g)){return $g}
  $w=Command-Path "winget.exe"
  if(!$w -or !(Ask "安装 Git for Windows？")){throw "需要 Git"}
  Run $w @("install","--id","Git.Git","-e","--accept-package-agreements","--accept-source-agreements")
  $g=Join-Path $env:ProgramFiles "Git\cmd\git.exe"
  if(Test-Path $g){return $g}
  throw "请重新启动 Setup.cmd 或指定 git.exe 路径。"
}
function Clone-Repo($Url,$Dir) {
  if(Test-Path (Join-Path $Dir ".git")){Write-Host "保留已有仓库 $Dir（不自动升级）";return}
  if(Test-Path $Dir){throw "目标目录已存在但不是 Git 仓库：$Dir"}
  if(!(Ask "从 $Url 克隆并运行其开源代码？")){throw "用户取消"}
  $g=Get-Git
  Run $g @("clone","--depth","1",$Url,$Dir)
}
function Setup-Official($Device) {
  $model="HY-Motion-1.0-Lite"
  if($Device -eq "cuda" -and (Ask "显存至少 26 GB 并希望使用 Standard 版？")){$model="HY-Motion-1.0"}
  if($Device -eq "cpu"){Write-Warning "CPU 官方模式为实验性，完整 Qwen3-8B 编码器可能使 32 GB 内存不足。建议先用云端或 ComfyUI。"}
  if(!(Ask "确认下载 HY-Motion、完整文本编码器及隔离 Python 环境（建议预留 60 GB 以上磁盘）？")){return}
  $py=Get-Python310
  Run $py @("-c","import sys; assert sys.version_info[:2]==(3,10),sys.version")
  $repo=Join-Path $Data "HY-Motion-1.0"
  Clone-Repo "https://github.com/Tencent-Hunyuan/HY-Motion-1.0.git" $repo
  $git=Get-Git
  Push-Location $repo
  try{Run $git @("lfs","pull")}finally{Pop-Location}
  $envdir=Join-Path $Data ("venv-hy-"+$Device)
  $vpy=Join-Path $envdir "Scripts\python.exe"
  if(!(Test-Path $vpy)){Run $py @("-m","venv",$envdir)}
  Run $vpy @("-m","pip","install","--upgrade","pip")
  # Keep the upstream 2.5.1 CPU/CUDA stack; Blackwell requires the newer cu128 wheel.
  $torch="torch==2.5.1";$vision="torchvision==0.20.1";$index="https://download.pytorch.org/whl/cpu"
  if($Device -eq "cuda"){
    $index="https://download.pytorch.org/whl/cu124"
    if(Ask "RTX 50 系列或需要 CUDA 12.8？（新版 PyTorch 与上游组合为实验性）"){
      $torch="torch==2.7.1";$vision="torchvision==0.22.1";$index="https://download.pytorch.org/whl/cu128"
    }
  }
  Run $vpy @("-m","pip","install",$torch,$vision,"--index-url",$index)
  # FBX SDK not required by our SMPL-H bridge. Do not fetch optional package index.
  $req=Join-Path $Root "hy_requirements_managed.txt"
  Get-Content (Join-Path $repo "requirements.txt") | Where-Object {$_ -notmatch "^\s*(torch==|torchvision==|fbxsdkpy|--extra-index-url)"} | Set-Content $req -Encoding ASCII
  Run $vpy @("-m","pip","install","-r",$req)
  Run $vpy @("-m","pip","check")
  if($Device -eq "cuda"){Run $vpy @("-c","import torch; assert torch.cuda.is_available(), 'CUDA unavailable'; print(torch.cuda.get_device_name(0))")}
  Push-Location $repo
  try {
    Run $vpy @((Join-Path $Root "runtime\download_weights.py"),"--root",(Join-Path $repo "ckpts"),"--model",$model)
    Run $vpy @("-c","from hymotion.utils.t2m_runtime import T2MRuntime; from hymotion.pipeline.body_model import construct_smpl_data_dict; print('imports OK')")
  }finally{Pop-Location}
  $Config.backend="HY_MOTION_LOCAL_BRIDGE";$Config.base_url="http://127.0.0.1:7861";$Config.model=$model
  $Config.profile="Official-"+$Device;$Config.hy_repo=$repo;$Config.python=$vpy;$Config.device=$Device
  Save-Config
  Write-Host "官方后端依赖和模型已准备；请启动本地服务并生成短动作实测。"
}
function Find-7zip {
  $p=Command-Path "7z.exe";if($p){return $p}
  $p=Join-Path $env:ProgramFiles "7-Zip\7z.exe";if(Test-Path $p){return $p}
  $w=Command-Path "winget.exe"
  if($w -and (Ask "安装 7-Zip 用于解压 ComfyUI 便携包？")){
    Run $w @("install","--id","7zip.7zip","-e","--accept-package-agreements","--accept-source-agreements")
    if(Test-Path $p){return $p}
  }
  throw "请安装 7-Zip，或自行解压 ComfyUI 后指定路径。"
}
function Setup-Comfy {
  Write-Host "低内存社区方案：Intel XPU / AMD / NVIDIA / CPU。均需实际推理验证。"
  $dir=(Read-Host "已有 ComfyUI_windows_portable 根目录？输入路径；空=下载官方便携版").Trim('"')
  $device="auto"
  if(!$dir) {
    $choice=Read-Host "选择便携版: 1 Intel, 2 AMD, 3 NVIDIA, 4 CPU(使用 NVIDIA 便携包的 CPU 启动方式)"
    $asset=switch($choice){"1"{"ComfyUI_windows_portable_intel.7z"}"2"{"ComfyUI_windows_portable_amd.7z"}"3"{"ComfyUI_windows_portable_nvidia.7z"}"4"{$device="cpu";"ComfyUI_windows_portable_nvidia.7z"}default{throw "无效选择"}}
    $archive=Join-Path $Data $asset
    $Config.comfy_release=Fetch-Release "Comfy-Org/ComfyUI" $asset $archive
    $dest=Join-Path $Data ("ComfyPortable-"+$choice)
    if(!(Test-Path $dest)){
      $seven=Find-7zip
      Run $seven @("x",$archive,"-o$dest","-y")
    }
    $main=Get-ChildItem $dest -Filter main.py -File -Recurse | Where-Object {$_.Directory.Name -eq "ComfyUI"} | Select-Object -First 1
    if(!$main){throw "未找到 ComfyUI/main.py"}
    $dir=$main.Directory.Parent.FullName
  }else{
    if(Ask "在 CPU 上启动这个 ComfyUI？"){$device="cpu"}
  }
  $dir=(Resolve-Path $dir).Path
  $py=Join-Path $dir "python_embeded\python.exe"
  $comfy=Join-Path $dir "ComfyUI"
  if(!(Test-Path $py) -or !(Test-Path (Join-Path $comfy "main.py"))){throw "此向导需要标准 Windows portable 目录。其他安装可手动配置现有 ComfyUI 服务。"}
  if(!(Ask "确认安装第三方 HY-Motion 自定义节点、依赖和模型权重？建议预留 50 GB 以上磁盘。")){return}
  $custom=Join-Path $comfy "custom_nodes\ComfyUI-HY-Motion1"
  Clone-Repo "https://github.com/jtydhr88/ComfyUI-HY-Motion1.git" $custom
  $req=Join-Path $Root "comfy_hy_requirements_managed.txt"
  Get-Content (Join-Path $custom "requirements.txt") | Where-Object {$_ -notmatch "^\s*(fbxsdkpy|--extra-index-url|bitsandbytes)"} | Set-Content $req -Encoding ASCII
  # Preserve the portable PyTorch environment. Only add required node dependencies.
  Run $py @("-s","-m","pip","install","-r",$req,"transformers>=4.53.3","gguf","sentencepiece")
  $models=Join-Path $comfy "models\HY-Motion\ckpts"
  Run $py @("-s",(Join-Path $Root "runtime\download_weights.py"),"--root",$models,"--model","HY-Motion-1.0-Lite","--gguf")
  $outnode=Join-Path $comfy "custom_nodes\ai_animator_comfy_output"
  New-Item -ItemType Directory -Force $outnode | Out-Null
  Copy-Item (Join-Path $Root "runtime\ai_animator_comfy_output\*.py") $outnode -Force
  if($device -ne "cpu"){
    Run $py @("-s","-c","import torch; x=getattr(torch,'xpu',None); print('CUDA/ROCm:',torch.cuda.is_available(),'XPU:',bool(x and x.is_available())); assert torch.cuda.is_available() or (x and x.is_available()), 'GPU runtime unavailable; choose CPU or update driver'")
  }
  $Config.backend="HY_MOTION_COMFYUI";$Config.base_url="http://127.0.0.1:8188";$Config.model="HY-Motion-1.0-Lite";$Config.gguf="Qwen3-8B-Q4_K_M.gguf"
  $Config.profile="ComfyUI-"+$device;$Config.comfy_root=$comfy;$Config.python=$py;$Config.device=$device
  Save-Config
  Write-Host "ComfyUI 后端已配置，请启动后端并在 Blender 测试节点、实际生成短动作。"
}
function Detect {
  $ram=[math]::Round((Get-CimInstance Win32_ComputerSystem).TotalPhysicalMemory/1GB,1)
  Write-Host "RAM: $ram GB"
  Get-CimInstance Win32_VideoController | ForEach-Object {Write-Host ("GPU: "+$_.Name+" (WMI 显存值不用于可靠判断)")}
  $n=Command-Path "nvidia-smi.exe"
  if($n){& $n --query-gpu=name,memory.total --format=csv,noheader}
  Write-Host "安装目录: $Root；模型/程序目录: $Data"
  $disk=Get-PSDrive -Name ([IO.Path]::GetPathRoot($Data).Substring(0,1)) -ErrorAction SilentlyContinue
  if($disk){Write-Host ("Free disk: "+[math]::Round($disk.Free/1GB,1)+" GB")}
  Write-Host "建议：核显/无独显先使用免费程序化 CPU 或按 FREE_CPU_zh.md 配置 MDM/DiP；Intel/AMD 可试 ComfyUI；NVIDIA 24GB 可试 Lite，26GB+ 可试 Standard。CPU 方案实验性。"
  Write-Host "当前配置: $($Config.profile), $($Config.base_url)"
  $f=Find-Flow;if($f){Write-Host "FlowHMR: $f"}else{Write-Host "FlowHMR: 尚未找到"}
}
function Cloud {
  $Config.backend="HY_MOTION_HF_OFFICIAL";$Config.base_url="https://tencent-hy-motion-1-0.hf.space";$Config.profile="Cloud";Save-Config
  Write-Host "云端模式已保存；HF 与 DeepSeek Key 在 Blender 偏好设置中由用户自行配置。"
}
while($true){
  Write-Host "`n=== AI Keyframe Animator 4.2.2 | Windows 安装 / 维护向导 ===" -ForegroundColor Cyan
  Write-Host "1 硬件检测 / 查看当前配置"
  Write-Host "2 云端模式（任意电脑，保留 API 配额限制）"
  Write-Host "3 安装 FlowHMR Windows / 绑定已有桌面端"
  Write-Host "4 本地官方 HY-Motion（NVIDIA CUDA）"
  Write-Host "5 本地官方 HY-Motion（CPU 实验性）"
  Write-Host "6 本地 ComfyUI HY-Motion（Intel / AMD / NVIDIA / CPU 实验性）"
  Write-Host "7 安装 / 更新 Blender 扩展并应用当前配置"
  Write-Host "8 启动已安装本地动作后端"
  Write-Host "9 打开安装目录"
  Write-Host "10 选择其他模型/程序存储目录（不迁移已有文件）"
  Write-Host "11 快速配置（默认程序化 CPU/保留既有后端，选装 FlowHMR，再安装插件）"
  Write-Host "12 切换目标 Blender 程序"
  Write-Host "13 免费本地程序化 CPU（无需额外依赖）"
  Write-Host "0 退出"
  $c=Read-Host "请选择（Enter=快速配置）"
  if(!$c){$c="11"}
  try{
    switch($c){
      "1"{Detect}
      "2"{Cloud}
      "3"{Setup-Flow}
      "4"{Setup-Official "cuda"}
      "5"{Setup-Official "cpu"}
      "6"{Setup-Comfy}
      "7"{Install-Addon}
      "8"{Start-Process powershell.exe -ArgumentList @("-NoProfile","-ExecutionPolicy","Bypass","-File",('"' + (Join-Path $Root "StartBackend.ps1") + '"')) -WorkingDirectory $Root}
      "9"{Start-Process explorer.exe -ArgumentList @(('"' + $Root + '"'))}
      "10"{
        $new=(Read-Host "输入本机磁盘的完整路径，例如 D:\AI_Motion").Trim('"')
        if(!$new -or ![IO.Path]::IsPathRooted($new)){throw "请输入绝对路径"}
        New-Item -ItemType Directory -Force $new | Out-Null
        $Data=(Resolve-Path $new).Path;$Config.data_root=$Data;Save-Config
        Write-Host "后续下载保存到 $Data；已有后端保持原路径。"
      }
      "11"{
        Detect
        if(Ask "配置/安装 FlowHMR Windows 桌面端？"){Setup-Flow}
        Install-Addon
      }
      "12"{
        $Config.blender=""
        $b=(Read-Host "输入目标 blender.exe 完整路径").Trim('"')
        if(!(Test-Path $b -PathType Leaf)){throw "Blender 程序不存在"}
        $Config.blender=$b;Save-Config
      }
      "13"{$Config.backend="FREE_PROCEDURAL";$Config.base_url="";$Config.profile="Free-CPU";Save-Config;Write-Host "已保存免费 CPU 配置；安装/应用配置后使用。MDM/DiP 请阅读 FREE_CPU_zh.md。本机 HY-Motion/ComfyUI 可保持锁定；远程服务须在 Blender 手动解锁。"}
      "0"{Save-Config;exit}
      default{Write-Host "请输入菜单数字"}
    }
  }catch{Write-Host ("操作未完成: "+$_.Exception.Message) -ForegroundColor Red;Write-Host "可修复问题后重试；已有程序和模型不会自动删除。"}
}
