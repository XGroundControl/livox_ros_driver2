#!/usr/bin/env python3
"""Verify XGC Debian Maintainer while preserving upstream Livox ROS1/ROS2 package.xml attribution."""
from pathlib import Path
import re
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[2]
deb_script = (ROOT / ".xgc2/scripts/package_debs.sh").read_text(encoding="utf-8")
maintainers = re.findall(r"^[ \t]*Maintainer:[ \t]*(.*)$", deb_script, re.M)
assert maintainers == ["XGroundControl Maintainers <apt@xgroundcontrol.com>"], maintainers

ms1 = [(m.get("email"), (m.text or "").strip()) for m in ET.parse(ROOT / "package_ROS1.xml").getroot().findall("maintainer")]
assert ms1 == [("dev@livoxtech.com", "Livox Dev Team")], f"upstream ROS1 maintainer drifted: {ms1}"
ms2 = [(m.get("email"), (m.text or "").strip()) for m in ET.parse(ROOT / "package_ROS2.xml").getroot().findall("maintainer")]
assert ms2 == [("dev@livoxtech.com", "feng")], f"upstream ROS2 maintainer drifted: {ms2}"
print("livox-ros-driver2 maintainer identity check passed")
