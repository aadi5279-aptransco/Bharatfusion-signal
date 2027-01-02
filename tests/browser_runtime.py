"""Use an installed Chromium browser or let Playwright use its managed browser."""
import os
from pathlib import Path
from shutil import which


def executable():
    found=which('google-chrome') or which('chromium')
    if found or os.name!='nt':
        return found
    for variable in ('PROGRAMFILES','PROGRAMFILES(X86)','LOCALAPPDATA'):
        root=os.environ.get(variable)
        if root:
            for relative in ('Google/Chrome/Application/chrome.exe','Microsoft/Edge/Application/msedge.exe'):
                browser=Path(root)/relative
                if browser.is_file():
                    return str(browser)
    return None
