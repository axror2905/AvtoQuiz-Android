[app]
title = AvtoQuiz
package.name = avtoquiz
package.domain = uz.avtoquiz
source.dir = .
source.include_exts = py,png,jpg,kv,atlas
version = 0.1.0
requirements = python3,kivy,requests
orientation = portrait
fullscreen = 0
android.permissions = INTERNET
android.api = 35
android.minapi = 23
android.sdk_path = /usr/local/lib/android/sdk
android.build_tools_version = 35.0.0
android.archs = arm64-v8a
p4a.branch = develop
p4a.python_version = 3.11

[buildozer]
log_level = 2
warn_on_root = 1
