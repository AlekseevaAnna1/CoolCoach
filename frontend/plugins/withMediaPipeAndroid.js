const { createRunOncePlugin, withAppBuildGradle, withDangerousMod } = require('expo/config-plugins');
const {
  ensureAppBuildGradleNoCompress,
  patchMediaPipeAndroid,
} = require('../scripts/patch-mediapipe-android');

const TAG = 'coolcoach-mediapipe';

function withMediaPipeTaskNoCompressApp(config) {
  return withAppBuildGradle(config, (config) => {
    config.modResults.contents = ensureAppBuildGradleNoCompress(config.modResults.contents);
    return config;
  });
}

function withMediaPipeTaskNoCompressLibrary(config) {
  return withDangerousMod(config, [
    'android',
    async (config) => {
      patchMediaPipeAndroid(config.modRequest.projectRoot);
      return config;
    },
  ]);
}

function withMediaPipeAndroid(config) {
  config = withMediaPipeTaskNoCompressApp(config);
  config = withMediaPipeTaskNoCompressLibrary(config);
  return config;
}

module.exports = createRunOncePlugin(withMediaPipeAndroid, TAG);