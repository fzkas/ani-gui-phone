# ani-gui for Android

A touch interface for [ani-cli](https://github.com/pystardust/ani-cli). A small
server runs in Termux, uses ani-cli to find episodes, and shows everything in
your phone's browser. Nothing is reachable from outside the phone.

## Install

1. Install **Termux** from [F-Droid](https://f-droid.org/packages/com.termux/),
   not the Play Store.
2. Copy `dist/ani-gui.pyz` to your phone's **Download** folder.
3. In Termux, run these one at a time (accept the storage permission):

   ```sh
   pkg upgrade -y
   pkg install -y ani-cli python
   termux-setup-storage
   python ~/storage/downloads/ani-gui.pyz --setup
   ani-gui
   ```

The page opens in your browser. In Chrome's menu, choose **Add to Home screen**
to keep it as an app.

**To start it without typing:** install
[Termux:Widget](https://f-droid.org/packages/com.termux.widget/) from F-Droid
too, then add its widget to your home screen and tap **ani-gui**. Stop it again
in Settings with *Stop ani-gui*.

If playback stops when you switch apps, turn off battery optimisation for Termux
in Android's app settings.

## When something breaks

- **Search or episodes stop working:** the site probably changed. Run `ani-cli -U`.
- **An episode won't play:** pick another entry under *Source*.
- **ani-gui itself needs a fix:** it looks for updates once a day and offers them on
  the home page. You can also check in Settings.

## Development

`./build.sh` runs the tests and writes `dist/ani-gui.pyz`. On a PC with ani-cli,
`python3 dist/ani-gui.pyz` works as well; it shares its progress with the
desktop ani-gui.

`./release.sh 1.2.0 "What changed."` publishes an update as a GitHub release of
the repository named in `src/version.py`. The repository must be public for
phones to see it. An update is only installed if its checksum matches and it
starts on the phone; whoever controls the repository controls the updates.

Includes [hls.js](https://github.com/video-dev/hls.js) (Apache-2.0) and
[Rounded M+ 1c](https://github.com/coz-m/MPLUS_FONTS) (OFL-1.1).
