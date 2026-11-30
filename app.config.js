// Lets the GitHub Pages workflow serve the web preview from a sub-path via EXPO_BASE_URL.
// Optional, non-secret overrides for the FINAL store identifiers (set in the EAS environment, never invent them in Git):
//   WMW_BUNDLE_ID  -> ios.bundleIdentifier and android.package
module.exports = ({ config }) => {
  const id = process.env.WMW_BUNDLE_ID;
  return {
    ...config,
    ...(id ? { ios: { ...config.ios, bundleIdentifier: id }, android: { ...config.android, package: id } } : {}),
    experiments: { ...(config.experiments ?? {}), ...(process.env.EXPO_BASE_URL ? { baseUrl: process.env.EXPO_BASE_URL } : {}) },
  };
};
