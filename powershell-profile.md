# Setup

Brief overview how to create a powershell profile and add a bash -c command.

## create a profile file

'''
New-Item -ItemType Directory -Path (Split-Path $PROFILE) -Force
'''

## test if creation succeeded

'''
if (!(Test-Path $PROFILE)) {
	New-Item -ItemType File -Path $PROFILE
}
'''

## launch in notepad

'''
& "C:\Program Files\Notepad++\notepad++.exe" $PROFILE
'''

## add to notepad

'''
function bs {
	bash -c ($args -join ' ')
}
'''

## relaunch profile in powershell

'''
. $PROFILE
'''