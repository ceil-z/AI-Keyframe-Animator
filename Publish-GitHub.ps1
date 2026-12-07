$ErrorActionPreference="Stop"
Set-Location $PSScriptRoot
if(!(Test-Path "VERSION") -or !(Test-Path ".github/workflows/release.yml")){throw "Run from the extracted source repository."}
foreach($c in @("git","gh")){
  if(!(Get-Command $c -ErrorAction SilentlyContinue)){throw "Install $c first. See docs/PUBLISH_zh.md."}
}
function Run($exe,[string[]]$a){ & $exe @a; if($LASTEXITCODE -ne 0){throw "$exe failed ($LASTEXITCODE)"} }
if(Test-Path ".git"){throw "A Git repository already exists. Use the update instructions; this helper is first-publish only."}
& gh auth status
if($LASTEXITCODE -ne 0){Run gh @("auth","login","--hostname","github.com","--git-protocol","https","--web")}
Run gh @("auth","setup-git")
$owner=(& gh api user --jq ".login")
if($LASTEXITCODE -ne 0){throw "Cannot identify GitHub account"}
$repo=Read-Host "Repository name under $owner (Enter=AI-Keyframe-Animator)"
if(!$repo){$repo="AI-Keyframe-Animator"}
if($repo -notmatch "^[A-Za-z0-9][A-Za-z0-9_.-]{0,99}$"){throw "Invalid repository name"}
Write-Host "Target: https://github.com/$owner/$repo"
$visibility=Read-Host "Visibility: public or private (default private)"
if(!$visibility){$visibility="private"}
if($visibility -notin @("public","private")){throw "Invalid visibility"}
$ok=Read-Host "Confirm source redistribution rights, no secrets/private assets, and create this repository? Type YES"
if($ok -cne "YES"){exit}
Run git @("init","-b","main")
Run git @("add",".")
Run git @("status","--short")
Run git @("commit","-m","Initial cross-platform preview")
Run gh @("repo","create","$owner/$repo","--source=.","--$visibility","--remote=origin","--push")
$tag="v"+(Get-Content VERSION -Raw).Trim()
Run git @("tag",$tag)
Run git @("push","origin",$tag)
Write-Host "Repository and tag submitted. Release is conditional on GitHub Actions passing."
Write-Host "Actions: https://github.com/$owner/$repo/actions"
Write-Host "Releases: https://github.com/$owner/$repo/releases"
