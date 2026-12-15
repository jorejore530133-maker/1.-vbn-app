[app]
title = VBN Fortress
package.name = vbnfortress
package.domain = org.vbn
source.dir = .
source.include_exts = py,png,jpg,kv,atlas
version = 1.0
requirements = python3,kivy
orientation = portrait
fullscreen = 0

android.archs = arm64-v8a,armeabi-v7a
android.accept_sdk_license = True
android.minapi = 21
android.api = 33
android.build_tools_version = 35.0.0
android.ndk = 25b
android.allow_backup = False

[buildozer]
log_level = 2
warn_on_root = 1
