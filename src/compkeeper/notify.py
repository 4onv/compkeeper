# Copyright 2026 James Liebel
# Licensed under the Apache License, Version 2.0. See LICENSE.
"""Desktop notifications for `ck watch`, with what the system already has. Best effort: never fails a command.

macOS: osascript. Linux: notify-send (if installed). Windows: a PowerShell balloon tip. The message is passed as an
argument or on stdin, never pasted into a script, so a submission description can't run as code.
"""

from __future__ import annotations

import shutil
import subprocess
import sys

_WINDOWS_SCRIPT = (
    "$ErrorActionPreference = 'SilentlyContinue'; Add-Type -AssemblyName System.Windows.Forms, System.Drawing; "
    "$t = [Console]::In.ReadToEnd(); "
    "$n = New-Object System.Windows.Forms.NotifyIcon; "
    "$n.Icon = [System.Drawing.SystemIcons]::Information; $n.Visible = $true; "
    "$n.ShowBalloonTip(10000, 'compkeeper', $t, 'Info'); Start-Sleep -Seconds 8; $n.Dispose()"
)


def desktop(text: str) -> bool:
    """Show one desktop notification. Returns False when this system has no way to show one."""
    try:
        if sys.platform == "darwin":
            script = ["-e", "on run argv", "-e", 'display notification (item 1 of argv) with title "compkeeper"']
            subprocess.run(["osascript", *script, "-e", "end run", text], timeout=10, capture_output=True)
            return True
        if sys.platform == "win32":
            exe = shutil.which("powershell") or shutil.which("pwsh")
            if not exe:
                return False
            p = subprocess.Popen(  # no console window, even when ck runs windowless from the timer
                [exe, "-NoProfile", "-NonInteractive", "-WindowStyle", "Hidden", "-Command", _WINDOWS_SCRIPT],
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                stdin=subprocess.PIPE,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                text=True,
            )
            p.stdin.write(text)  # the balloon stays up on its own; ck does not wait for it
            p.stdin.close()
            return True
        if shutil.which("notify-send"):
            subprocess.run(["notify-send", "compkeeper", text], timeout=10, capture_output=True)
            return True
    except (OSError, subprocess.SubprocessError):
        pass
    return False
