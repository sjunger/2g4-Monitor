"""Aufbau von „Störsucher.app“ (nur macOS)."""

import plistlib
import shutil
import sys

import pytest

pytestmark = pytest.mark.skipif(sys.platform != "darwin" or not shutil.which("iconutil"),
                                reason="nur unter macOS mit iconutil")


def test_app_mit_hilfs_app(tmp_path):
    sys.path.insert(0, str(__import__("pathlib").Path(__file__).parent.parent / "tools"))
    import macos_app

    app = macos_app.build_app(tmp_path)
    launcher = (app / "Contents/MacOS/stoersucher").read_text()
    # Server nicht als Kindprozess (macOS 27 beendet diese mit dem Startskript), sondern per open
    assert '/usr/bin/open -g "$DIENST"' in launcher and "nohup" not in launcher
    # hängende Instanz (läuft, antwortet nicht) wird erkannt und ersetzt
    assert 'pgrep -f -- "-m stoersucher --config $CONF"' in launcher and "kill -KILL" in launcher
    service = app / "Contents/Resources/Störsucher-Dienst.app/Contents"
    info = plistlib.loads((service / "Info.plist").read_bytes())
    assert info["LSUIElement"] is True and info["CFBundleExecutable"] == "stoersucher-dienst"
    script = service / "MacOS/stoersucher-dienst"
    assert script.stat().st_mode & 0o111
    assert "exec " in script.read_text() and "-m stoersucher" in script.read_text()
    assert (app / "Contents/Resources/AppIcon.icns").exists()
