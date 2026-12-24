# Add project specific ProGuard rules here.
# By default, the flags in this file are appended to flags specified
# in /usr/local/Cellar/android-sdk/24.3.3/tools/proguard/proguard-android.txt
# You can edit the include path and order by changing the proguardFiles
# directive in build.gradle.
#
# For more details, see
#   http://developer.android.com/guide/developing/tools/proguard.html

# react-native-reanimated
-keep class com.swmansion.reanimated.** { *; }
-keep class com.facebook.react.turbomodule.** { *; }

# MediaPipe Tasks + expo-mediapipe-pose (release / R8)
# https://github.com/google-ai-edge/mediapipe/issues/6138 — Graph.<clinit> / Flogger under R8
-keep class com.google.mediapipe.** { *; }
-keep class expo.modules.mediapipepose.** { *; }
-dontwarn com.google.mediapipe.**
-keep class com.google.common.flogger.** { *; }
-keepclassmembers class * extends com.google.protobuf.GeneratedMessageLite { *; }

# Add any project specific keep options here:
