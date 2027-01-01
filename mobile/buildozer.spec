[app]
title = AvtoQuiz
package.name = avtoquiz
package.domain = uz.avtoquiz
source.dir = .
source.include_exts = py,png,jpg,kv,atlas
source.exclude_dirs = bin,.buildozer
version = 0.1.1

# Versiyalar qat'iy belgilangan: aks holda yangi, mos kelmaydigan relizlar olinadi.
# charset-normalizer 2.x sof Python (Android'da ishlamaydigan .so yo'q).
requirements = python3,kivy==2.3.0,openssl,requests==2.32.3,urllib3==2.2.3,idna==3.10,charset-normalizer==2.1.1,certifi

orientation = portrait
fullscreen = 0

android.permissions = INTERNET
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
