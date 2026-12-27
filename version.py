# TaskLight · version.py
# Original work by somore100 · https://github.com/somore100/tasklight
# Copyright (c) 2026 somore100 · SPDX-License-Identifier: LicenseRef-TaskLight-1.0

APP_NAME = "TaskLight"
APP_VERSION = "1.3.1-beta"

# Packaged builds record when they were made (written by the .spec files), so
# two builds of the same version can be told apart.
import sys
BUILD = "source"
if getattr(sys, "frozen", False):
    try: from build_info import BUILD
    except ImportError: BUILD = "unknown build"
SUPPORT_EMAIL = "support.somore100@gmail.com"
