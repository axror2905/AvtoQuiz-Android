[app]
title = AvtoQuiz
package.name = avtoquiz
package.domain = uz.avtoquiz
source.dir = .
source.include_exts = py,png,jpg,kv,atlas
source.exclude_dirs = bin,.buildozer
version = 1.1.0
icon.filename = %(source.dir)s/assets/icon.png
presplash.filename = %(source.dir)s/assets/robot.png
android.presplash_color = #06142E

# Versiyalar qat'iy belgilangan: aks holda yangi, mos kelmaydigan relizlar olinadi.
requirements = python3,kivy==2.3.0,pypdf==5.1.0

orientation = portrait
fullscreen = 0

android.api = 35
android.minapi = 23
android.ndk = 25b
android.ndk_api = 23
android.archs = arm64-v8a
android.accept_sdk_license = True

# Barqaror teg: Python 3.11 + Kivy 2.3.0 + NDK 25b
p4a.branch = v2024.01.21

[buildozer]
log_level = 2
warn_on_root = 1
