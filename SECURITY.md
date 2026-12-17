# Security policy

## Report a vulnerability privately

Use GitHub's private vulnerability reporting: on this repository, open **Security**, then **Report a vulnerability**. Please don't open a public issue or post in a chat server for anything that could hurt other people's devices.

Include what you found, the EternalOS version (Settings, About), the device, and the steps to reproduce it. A short proof of concept helps. Don't attach game files, system files or keys.

## What's in scope

- The OS image and the things that run on it: the home menus, Settings, the overlay, and the first-run setup.
- sysbridge, the service that handles commands from the apps.
- Updates: manifest signing and verification, slot switching, rollback, and the release workflow that builds and signs them.
- EternalOS Connect, over USB and over Wi-Fi: login, the lockout, and what a page on the same network can reach.
- Problem and crash report upload, and what the scrubbing removes.

## Out of scope

- Third-party software we ship unmodified (the Linux kernel, Azahar, melonDS, RetroArch and its cores, and so on). Report those upstream. If our patch or our configuration is what makes it exploitable, tell us.
- Anything that needs physical access to an unlocked device or the SD card, such as editing files on a card you hold.
- Piracy and game compatibility questions. Use a regular issue for compatibility.

## What to expect

We read every report and reply to say we got it. We'll tell you whether we can reproduce it, work on a fix, and credit you in the release notes if you want that. We don't promise fix dates; a serious problem gets handled before feature work.

Please give us a reasonable chance to ship a fix before you publish details.
