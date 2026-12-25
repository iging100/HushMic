<div align="center">

<img src="assets/icon.png" width="96" alt="YetiNoise icon: a small horned yeti">

# YetiNoise

**A free noise blocker for any microphone on Windows. No ads.**

### [⬇ Download for Windows](https://github.com/iging100/YetiNoise/releases/latest/download/YetiNoise-Setup.exe)

About 47 MB · Windows 10 and 11 (64-bit, Intel or AMD) · English, Hebrew, Arabic and Russian

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/screenshot-dark.png">
  <source media="(prefers-color-scheme: light)" srcset="assets/screenshot-light.png">
  <img src="assets/screenshot-light.png" width="760" alt="The main window of YetiNoise: a yeti in the snow, the noise blocking switch, the Auto-adjust button, and live bars of voice and noise">
</picture>

</div>

- **Clean sound in every call.** It cleans the microphone itself, so Discord, Zoom, Teams, OBS and games all get the clean sound.
- **Also while you talk.** The YetiNoise filter takes out fans, keyboards and room noise, even in the middle of a sentence.
- **One slider.** From gentle to strong. The middle is the recommended setting.
- **Auto-adjust.** Stay silent for 3 seconds, then read a line out loud. YetiNoise sets the microphone's volume and the slider for you, and one press puts everything back.
- **Hear what they hear.** Record a few words and play them back, exactly as others would hear you.
- **Your voice stays with you.** The sound is cleaned on your computer and is not sent anywhere. No usage data collected.
- **Light or dark**, and out of the way: it starts with Windows and waits next to the clock.

## Install

1. Download [YetiNoise-Setup.exe](https://github.com/iging100/YetiNoise/releases/latest/download/YetiNoise-Setup.exe) and run it.
2. If Windows shows a blue warning, click **More info**, then **Run anyway**. It appears because the file is not digitally signed.
3. Restart the computer when Windows asks for it, after the first installation. From then on YetiNoise starts by itself.

## Good to know

- Turn off the noise suppression inside Discord, Zoom and Teams. Two at once make a voice sound robotic.
- YetiNoise removes noise, not people. Someone who talks next to you can still be heard.

<details>
<summary><b>Updates and uninstalling</b></summary>

- **Updates:** YetiNoise asks GitHub for a new version shortly after it starts, and then once a day. It installs one only if you agree.
- **Uninstall:** Windows Settings > Apps > YetiNoise. Your microphone goes back to how it was.

</details>

<details>
<summary><b>If the window does not open</b></summary>

The window uses Microsoft WebView2, which is part of Windows 11 and of most Windows 10 computers. If it is missing, YetiNoise says so and offers Microsoft's download page. Noise blocking works without it.

</details>

<details>
<summary><b>Source code and license</b></summary>

YetiNoise is open source under the [GPL-3.0-or-later](LICENSE). The open-source parts it uses, with their licenses, are listed in [THIRD-PARTY.md](THIRD-PARTY.md). `build.ps1` builds the engine, the program and the installer.

</details>

More at [yetipeer.com](https://yetipeer.com/noise/).
