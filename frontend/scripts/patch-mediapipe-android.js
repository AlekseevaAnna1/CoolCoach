/**
 * Idempotent Android patches for expo-mediapipe-pose (noCompress .task + modelLoad logging).
 * Used by eas-build-post-install and the Expo config plugin.
 */
const fs = require('fs');
const path = require('path');

const PACKAGE = 'expo-mediapipe-pose';
const NO_COMPRESS_MARKER = '// @generated coolcoach-mediapipe noCompress .task';
const LOG_MARKER = '// @generated coolcoach-mediapipe modelLoad logging';

function packageRoot(projectRoot) {
  return path.join(projectRoot, 'node_modules', PACKAGE);
}

function ensureLibraryBuildGradleNoCompress(contents) {
  if (contents.includes(NO_COMPRESS_MARKER) || /noCompress\s+['"]task['"]/.test(contents)) {
    return contents;
  }
  if (!contents.includes('android {')) {
    throw new Error('expo-mediapipe-pose android/build.gradle: missing android block');
  }
  if (contents.includes('androidResources {')) {
    return contents.replace(
      /androidResources\s*\{/,
      `androidResources {\n    ${NO_COMPRESS_MARKER}\n    noCompress 'task'`,
    );
  }
  return contents.replace(
    /android\s*\{/,
    `android {\n  androidResources {\n    ${NO_COMPRESS_MARKER}\n    noCompress 'task'\n  }`,
  );
}

const MODEL_INIT_CATCH = `            } catch (error: Throwable) {
                ${LOG_MARKER}
                android.util.Log.e("ExpoMediaPipePose", "PoseLandmarker modelInitialization failed", error)
                emitFailure("modelInitialization", token)
            }`;

function ensureModelInitLogging(contents) {
  if (contents.includes(LOG_MARKER)) {
    if (contents.includes('catch (error: Throwable)')) {
      return contents;
    }
    if (contents.includes('catch (error: Exception)')) {
      return contents.replace(
        /catch \(error: Exception\)/,
        'catch (error: Throwable)',
      );
    }
    throw new Error(
      'expo-mediapipe-pose ExpoMediaPipePoseView.kt: LOG_MARKER without recognized catch type',
    );
  }
  const target = `            } catch (_: Exception) {
                emitFailure("modelInitialization", token)
            }`;
  if (!contents.includes(target)) {
    throw new Error(
      'expo-mediapipe-pose ExpoMediaPipePoseView.kt: modelInitialization catch block not found',
    );
  }
  return contents.replace(target, MODEL_INIT_CATCH);
}

function ensureAppBuildGradleNoCompress(contents) {
  if (contents.includes(NO_COMPRESS_MARKER) || /noCompress\s+['"]task['"]/.test(contents)) {
    return contents;
  }
  if (contents.includes('androidResources {')) {
    return contents.replace(
      /androidResources\s*\{/,
      `androidResources {\n        ${NO_COMPRESS_MARKER}\n        noCompress 'task'`,
    );
  }
  return contents.replace(
    /(\n}\s*\n\/\/ Apply static values)/,
    `\n    androidResources {\n        ${NO_COMPRESS_MARKER}\n        noCompress 'task'\n    }\n}$1`,
  );
}

function writeIfChanged(filePath, nextContents) {
  const previous = fs.readFileSync(filePath, 'utf8');
  if (previous === nextContents) {
    return false;
  }
  fs.writeFileSync(filePath, nextContents);
  return true;
}

function verifyLibraryPatch(projectRoot) {
  const gradle = fs.readFileSync(
    path.join(packageRoot(projectRoot), 'android', 'build.gradle'),
    'utf8',
  );
  const kotlin = fs.readFileSync(
    path.join(
      packageRoot(projectRoot),
      'android',
      'src',
      'main',
      'java',
      'expo',
      'modules',
      'mediapipepose',
      'ExpoMediaPipePoseView.kt',
    ),
    'utf8',
  );
  if (!/noCompress\s+['"]task['"]/.test(gradle)) {
    throw new Error('verify failed: library build.gradle missing noCompress');
  }
  if (
    !kotlin.includes(LOG_MARKER)
    || !kotlin.includes('android.util.Log.e("ExpoMediaPipePose"')
    || !kotlin.includes('catch (error: Throwable)')
  ) {
    throw new Error('verify failed: ExpoMediaPipePoseView.kt missing modelLoad Throwable catch');
  }
}

function patchMediaPipeAndroid(projectRoot = path.join(__dirname, '..')) {
  const root = packageRoot(projectRoot);
  if (!fs.existsSync(root)) {
    throw new Error(`${PACKAGE} not found at ${root}; run npm install first`);
  }

  const libraryGradlePath = path.join(root, 'android', 'build.gradle');
  const poseViewPath = path.join(
    root,
    'android',
    'src',
    'main',
    'java',
    'expo',
    'modules',
    'mediapipepose',
    'ExpoMediaPipePoseView.kt',
  );

  const gradleNext = ensureLibraryBuildGradleNoCompress(
    fs.readFileSync(libraryGradlePath, 'utf8'),
  );
  const kotlinNext = ensureModelInitLogging(fs.readFileSync(poseViewPath, 'utf8'));

  writeIfChanged(libraryGradlePath, gradleNext);
  writeIfChanged(poseViewPath, kotlinNext);
  verifyLibraryPatch(projectRoot);

  const appGradlePath = path.join(projectRoot, 'android', 'app', 'build.gradle');
  if (fs.existsSync(appGradlePath)) {
    const appNext = ensureAppBuildGradleNoCompress(fs.readFileSync(appGradlePath, 'utf8'));
    writeIfChanged(appGradlePath, appNext);
  }

  return { ok: true, packageRoot: root };
}

if (require.main === module) {
  try {
    const result = patchMediaPipeAndroid();
    console.log('patch-mediapipe-android: ok', result.packageRoot);
  } catch (error) {
    console.error('patch-mediapipe-android:', error.message);
    process.exit(1);
  }
}

module.exports = {
  NO_COMPRESS_MARKER,
  LOG_MARKER,
  ensureAppBuildGradleNoCompress,
  patchMediaPipeAndroid,
  verifyLibraryPatch,
};