const path = require('path');
const { getDefaultConfig } = require('expo/metro-config');

const config = getDefaultConfig(__dirname);

// expo-font is already installed with expo, one level down. The app imports it
// by name, and this points Metro at that copy.
config.resolver.extraNodeModules = {
  ...config.resolver.extraNodeModules,
  'expo-font': path.join(__dirname, 'node_modules/expo/node_modules/expo-font'),
};

module.exports = config;
