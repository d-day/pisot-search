$ErrorActionPreference='Stop'
$old=[Environment]::CurrentDirectory
try {
 [Environment]::CurrentDirectory=$PSScriptRoot
 Add-Type -Path "$PSScriptRoot/Pivot.cs" -CompilerOptions '/optimize+'
 [Walk]::MainRun()
} finally {[Environment]::CurrentDirectory=$old}

