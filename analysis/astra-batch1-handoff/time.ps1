$ErrorActionPreference='Stop'
$old=[Environment]::CurrentDirectory
try {
 [Environment]::CurrentDirectory=$PSScriptRoot
 Add-Type -Path "$PSScriptRoot/Walk.cs" -CompilerOptions '/optimize+'
 [Walk]::MainRun()
} finally {[Environment]::CurrentDirectory=$old}
