# RBC Map for Android - alpha test guide

RBC Map for Android is the RBC Community Map app in an early alpha build.
It opens the RBC game website inside the app and adds the map panel.
This is an alpha test build. It is not on Google Play.

## Requirements

- Android 10 or newer (API 29+).
- An arm64 device (almost all current phones). An x86_64 build is only for
  emulators and PCs with an x86_64 Android image.
- The APK file from the latest alpha release.

## Install

1. Copy the APK file to the device (for example by USB or a download link).
2. Open the APK file in the Files app.
3. If Android asks, allow the Files app to install unknown apps.
4. Tap Install. If an older test build is installed, Android upgrades it in
   place when the signing key is the same.

## Test character

Use this character for login tests:

- Character name: `Map Thrall 1`
- Password: `Trouble3`

This is a throwaway test account made for the alpha. Do not use a personal
account for testing without permission.

## First use

1. Open RBC Map.
2. Wait about 15 seconds on first open while the map data loads. Do not tap
   the screen during this time, or Android may show an "app not responding"
   message.
3. Add your character (game name and password). For tests, use `Map Thrall 1`
   with password `Trouble3`. The password is stored in the Android Keystore,
   encrypted, in app-private storage.
4. Log in on the game page.
5. Tap **GPS** in the toolbar to show the map panel. Tap **Game** to go back
   to the game page.

## What to test

- First start and start after a reboot or an app update.
- Log in with the test character `Map Thrall 1` / `Trouble3`, or your own
  character. Check that coins, AP and your location show in the map panel.
- Set a destination and check the route line and compass text. The route lines must show on the minimap and over the 3x3 grid on the game page.
- Rotate the device. Check that both the game page and the map panel still
  fit the screen.
- On a tablet or a Samsung DeX window, resize the window.
- Add a second character and switch between characters.
- Report any crash, freeze, wrong location, blank page or clipped button.

## Known limits in this alpha

- HttpOnly login cookies (such as the game `ip` cookie) cannot be read by the
  app, so the password from the Android Keystore is used to log in again.
- The full in-page map panel is not part of this alpha. The map is a
  separate panel, opened with the **GPS** button. Route lines are drawn over
  the 3x3 grid on the game page.
- Auto-update is not part of this alpha. Install new APKs by hand.
- The game website must be reachable from the device. The map data update
  uses the same network connection.
- A 16 KB-page kernel device has not been tested yet.

## Report a bug

Send the device model, the Android version, the app version (from the release
file name), and what you did before the problem. A screenshot or a screen
recording helps. Logs are in the app's private `logs` directory and can be
shared with `adb logcat` if you use a PC.
