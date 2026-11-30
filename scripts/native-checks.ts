// Offline check of the resolved Expo config. `npx tsx scripts/native-checks.ts` (draft checks) or
// `npx tsx scripts/native-checks.ts --release` (also fails on placeholders that must be replaced before a store build).
// No network, no prebuild, no secrets.
import { execFileSync } from 'node:child_process';

const release = process.argv.includes('--release');
const raw = execFileSync('npx', ['expo', 'config', '--type', 'public', '--json'], { encoding: 'utf8', env: { ...process.env, EXPO_OFFLINE: '1', CI: '1' } });
const cfg = JSON.parse(raw.slice(raw.indexOf('{')));
const problems: string[] = [];
const warn: string[] = [];
const fail = (m: string) => problems.push(m);

const ios = cfg.ios ?? {}, android = cfg.android ?? {};
const plugins: [string, any][] = (cfg.plugins ?? []).map((p: any) => (Array.isArray(p) ? p : [p, {}]));
const plugin = (n: string) => plugins.find(([x]) => x === n)?.[1];
const hebrew = (s: unknown) => typeof s === 'string' && /[֐-׿]/.test(s);

if (!cfg.scheme || !/^[a-z][a-z0-9+.-]*$/.test(cfg.scheme)) fail('scheme missing or invalid (needed for the email-confirmation deep link)');
if (!ios.bundleIdentifier) fail('ios.bundleIdentifier missing');
if (!android.package) fail('android.package missing');
if (ios.bundleIdentifier !== android.package) warn.push('iOS bundle id and Android package differ');
const placeholder = (v?: string) => !v || /(^|\.)dev$|placeholder|example/i.test(v);
if (release) {
  if (placeholder(ios.bundleIdentifier) || placeholder(android.package)) fail('RELEASE: bundle id/package is still the placeholder (set the final id in app.json or WMW_BUNDLE_ID)');
  if (!cfg.owner) fail('RELEASE: expo "owner" (EAS account/org) not set');
  if (!cfg.extra?.eas?.projectId) fail('RELEASE: extra.eas.projectId missing (run `eas init` by the owner)');
} else if (placeholder(ios.bundleIdentifier)) warn.push('bundle id is still the placeholder (fine for dev, blocks --release)');

const pic = plugin('expo-image-picker');
if (!hebrew(pic?.photosPermission) || !hebrew(pic?.cameraPermission)) fail('expo-image-picker photos/camera permission text must be Hebrew');
if (pic?.microphonePermission !== false) fail('microphone must be disabled for expo-image-picker (app never records audio)');
const cal = plugin('expo-calendar');
if (!hebrew(cal?.calendarPermission)) fail('expo-calendar calendarPermission must be Hebrew');
if (cal && cal.remindersPermission === undefined) fail('expo-calendar remindersPermission would fall back to the English default');
const blocked: string[] = android.blockedPermissions ?? [];
for (const p of ['android.permission.RECORD_AUDIO', 'android.permission.WRITE_CALENDAR']) if (!blocked.includes(p)) fail(`android.blockedPermissions should include ${p}`);

for (const w of warn) console.log('WARN ', w);
for (const p of problems) console.log('FAIL ', p);
console.log(problems.length ? `${problems.length} problem(s)` : `native config OK${release ? ' (release mode)' : ''}`);
process.exit(problems.length ? 1 : 0);
