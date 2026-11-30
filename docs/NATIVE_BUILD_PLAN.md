# Native test builds: plan (A5)

Status 2026-11-30. Nothing here contacted EAS, Apple or Google; no paid action was taken. Reuses PR #4 (draft, `chore/native-testing-prep`): its per-profile `EXPO_PUBLIC_APP_ENV` is kept; its CLAUDE.md state section is stale (staging exists) and is NOT reused.

## Ready (in the repo)
- `app.json`: `scheme: wearmyweek`; Hebrew permission strings for photos, camera, calendar; microphone disabled for the image picker (app never records audio); reminders text states they are unused; `android.blockedPermissions` = `RECORD_AUDIO`, `WRITE_CALENDAR` (the app only reads events). iOS and Android ids are still the placeholder `app.wearmyweek.dev`.
- `app.config.js`: optional non-secret `WMW_BUNDLE_ID` overrides both ids (set it in the EAS environment once the id is final).
- `eas.json`: `development` (dev client, internal), `development-simulator` (iOS simulator, free), `preview` (staging, internal), `production` (AAB, autoIncrement). Each sets `EXPO_PUBLIC_APP_ENV` and an EAS `environment` (development / preview / production) where `EXPO_PUBLIC_SUPABASE_URL`, `EXPO_PUBLIC_SUPABASE_ANON_KEY` live. No secrets, no project id.
- `scripts/native-checks.ts`: `npx tsx scripts/native-checks.ts` (offline, uses `expo config --type public`) checks scheme, ids, Hebrew strings, mic/reminders/blocked permissions. `--release` additionally fails while the bundle id is a placeholder, `owner` is unset or `extra.eas.projectId` is missing. Verified: default run passes; `--release` fails with those 3 reasons, as intended.

## Gaps found in `src/` (not edited, recommendations)
1. **Session storage is AsyncStorage** (`src/cloud/client.ts`), i.e. unencrypted on device. Recommend `expo-secure-store` behind the supabase `auth.storage` adapter on native (keep AsyncStorage on web). iOS Keychain/Android Keystore values are limited in size (~2 KB on older Android), so use the common pattern: encrypt the session with a key kept in SecureStore, store the ciphertext in AsyncStorage. Needs a new dependency (`npx expo install expo-secure-store`, which needs network, not run).
2. **No native deep-link handling.** `detectSessionInUrl` is web only and `src/auth/callback.ts` reads `globalThis.location`. On native the confirmation link opens the app via the scheme but nothing reads it. Needed: `expo-linking` (also not installed): on `Linking.addEventListener('url')` / `getInitialURL()`, parse the fragment (`access_token`, `refresh_token`) with the existing `parseAuthCallback` and call `supabase.auth.setSession`, then show the existing expired-link screen on errors. `emailRedirectTo` must be `wearmyweek://auth/callback` on native (today it is the page origin).
3. Receipt/product flows use the library only; the camera string mentions only clothing.

## Owner decisions needed
1. **Final bundle id / package.** Recommendation: a reverse-DNS name of a domain you control, e.g. `com.<yourdomain>.wearmyweek`. Reasons: it is permanent once published (cannot be renamed on either store), must be globally unique, and `app.wearmyweek.dev` is only unique if you own `wearmyweek.dev`. Use ONE id for iOS and Android. Do not add `.dev/.staging` suffixes to the store id unless you want side-by-side installs (then use `WMW_BUNDLE_ID` per EAS environment; Supabase redirect schemes stay the same).
2. **EAS account/org** (`owner`) and `eas init` (writes `extra.eas.projectId`). Prefer a personal account or an org you control long term. Expo pricing page (https://expo.dev/pricing, read 2026-11-30): Free plan has up to 15 Android and 15 iOS builds with a low-priority queue (waits can exceed 90 minutes); Starter $19/month plus usage, Production $199/month. Whether the free allowance is monthly was not stated: not confirmed.
3. **Apple Developer Program**: 99 USD per membership year (https://developer.apple.com/programs/whats-included/, read). Needed for builds on a physical iPhone, TestFlight and the store. Not needed for the iOS simulator.
4. **Google Play Console**: one-time US$25 (https://support.google.com/googleplay/android-developer/answer/6112435, read). Personal accounts must complete app-testing requirements and verify an Android device before publishing; the page does not list the steps (not read; follow its linked article). Not needed for an APK installed directly.
5. Signing: let EAS manage iOS certificates/profiles and the Android keystore (recommended); registering test iPhones uses `eas device:create` after the Apple membership.
6. Whether a first pass on simulator/emulator is enough (free) before paying for Apple.

## Commands
Local, no accounts (needs Xcode / Android Studio; after the `src/` changes above):
```
npx tsx scripts/native-checks.ts
npm run typecheck && npm test
# iOS simulator / Android emulator (creates ios/ android/ locally, both git-ignored):
npx expo install expo-secure-store expo-linking     # needs network
npx expo run:ios            # or: npx expo run:android
```
Cloud builds, after the owner has an Expo account (these contact EAS and may bill; Claude does not run them):
```
npx eas-cli login && npx eas-cli init
npx eas-cli build --profile development-simulator --platform ios     # free-tier build
npx eas-cli build --profile development --platform android           # APK
npx eas-cli device:create && npx eas-cli build --profile development --platform ios   # needs Apple membership
npx tsx scripts/native-checks.ts --release                            # must pass before a production build
```
Set per-environment values with `eas env:create` in the matching EAS environment (public `EXPO_PUBLIC_*` only; dev, staging and prod keep their own Supabase project).

## Email-confirmation deep link per environment (Supabase Auth)
- Native `emailRedirectTo`: `wearmyweek://auth/callback` (scheme from `app.json`). Web keeps its own origin URL.
- Add it to Authentication > URL Configuration > Redirect URLs of EACH project: dev, staging (`osjbyvfzrmnjoshkkwxz`), prod, next to the existing web URLs. Keep the Site URL as the web URL. Check with `supabase config diff` and never push the repo's localhost `config.toml` to staging.
- Custom schemes can be claimed by other apps; for production consider universal links (iOS associated domains) / Android App Links on a domain you own, which also needs the domain and a hosted association file. Deferred until the domain decision.
- Implicit-flow links work from another device only on web; on native the mail must be opened on the phone with the app installed. Test: sign up in the simulator, open the link with `xcrun simctl openurl booted "wearmyweek://auth/callback#access_token=x&refresh_token=y"` (fake tokens: expect the error path) and with a real mail on a device.

## Risks
- Placeholder id shipped by accident: guarded by `--release` check, but it is only run if someone runs it (wire it into the release workflow later).
- AsyncStorage session on a lost/rooted phone: fix in gap 1 before external testers.
- Deep link not handled in code yet: signup on native would dead-end after the mail (gap 2).
- Custom-scheme hijacking until universal/app links exist.
- Permission copy claims "events stay on the device": must stay true if calendar sync to a server is ever added (needs owner approval per CLAUDE.md).
- `expo config` offline check proves config, not a successful native build; no prebuild or simulator launch was run here.
- EAS `environment` field and eas.json validity were not checked by eas-cli (no network); first `eas build` may reject a field.
- Store requirements still open: account deletion, privacy policy URL, App Store privacy labels / Play Data Safety, export-compliance answer (`ITSAppUsesNonExemptEncryption`, owner's declaration), Hebrew locale review on a device, Play testing requirement.
