$ErrorActionPreference="Stop"
$Root=Join-Path $env:LOCALAPPDATA "AIKeyframeAnimator"
$cfg=Get-Content (Join-Path $Root "setup.json") -Raw | ConvertFrom-Json
try{
  if(!(Test-Path $cfg.python)){throw "后端 Python 不存在，请重新运行 Setup.cmd"}
  # Avoid leaking API tokens to the inference subprocess.
  foreach($n in @("DEEPSEEK_API_KEY","AI_ANIMATOR_API_KEY","HF_TOKEN","HUGGINGFACE_HUB_TOKEN","HY_MOTION_TOKEN")){Remove-Item "Env:$n" -ErrorAction SilentlyContinue}
  $env:HF_HUB_OFFLINE="1"
  $env:TRANSFORMERS_OFFLINE="1"
  if($cfg.backend -eq "HY_MOTION_LOCAL_BRIDGE"){
    Set-Location $cfg.hy_repo
    & $cfg.python (Join-Path $Root "runtime\hymotion_bridge.py") --repo $cfg.hy_repo --device $cfg.device --model $cfg.model --port 7861
  }elseif($cfg.backend -eq "HY_MOTION_COMFYUI"){
    Set-Location $cfg.comfy_root
    $a=@("-s","main.py","--listen","127.0.0.1","--port","8188","--windows-standalone-build")
    if($cfg.device -eq "cpu"){$a+= "--cpu"}else{$a+= "--lowvram"}
    & $cfg.python @a
  }else{throw "当前是云端或外部后端，无需此启动器"}
  if($LASTEXITCODE -ne 0){throw "后端退出，exit $LASTEXITCODE"}
}catch{Write-Host $_.Exception.Message -ForegroundColor Red}
Read-Host "按 Enter 关闭"
