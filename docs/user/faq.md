# EternalOS FAQ

## What is EternalOS?

EternalOS is an operating system for dual-screen handheld devices. It starts straight into a 3DS-style home menu on both screens. It also runs DS and DSi. It runs from the microSD card. Your stock system stays as it is.

## Which devices work?

The RG DS is the beta device. Other devices may come later. Nothing is promised.

## Is it finished?

No. It is a beta. Some things are rough. See Known issues.

## What do I need to supply?

You supply your own system files, from your own console. This is how EternalOS stays legal. We do not provide them, host them or link to tools for getting them.

- 3DS: system files from your own 3DS.
- DS: the three system files from your own DS.
- DSi: the same three, plus the DSi system file, from your own DSi.

Setup asks for them. You can add them with Connect over USB, or by copying them to the card from a computer. The first-boot screens list what is missing.

## Why don't you provide them?

They belong to Nintendo. We only ship our own work and open-source parts. Your files stay on your card and your device.

## What about games?

Bring your own. Put them in the `games` folder for the mode (3DS, DS or DSi) on the card.

## What is supported: DS, DSi and 3DS?

All three are part of the beta.

- 3DS: the home menu, settings, an overlay, and suspend and resume.
- DS and DSi: their own settings pages. DSi starts games directly, without a menu icon.

How fast each game runs varies. Speed notes will be published as we test.

## Does it have achievements?

RetroAchievements for DS and DSi are in progress. They are not in the beta yet. 3DS: no. The 3DS emulator does not support them.

## Does online play work?

Not yet reliably. Wi-Fi works for setup, updates and bug reports. Treat online play in games as unsupported for now.

## How do updates work?

Open Settings, or Nintendo's System Settings, then System Update. There are two channels: stable and beta. Stable is the default. Updates install into a second copy of the system. If one fails, EternalOS goes back to the old copy by itself. See Recovery.

## How do I report a bug?

1. Open Settings, then Report a Problem.
2. Pick a category.
3. Choose whether to include screenshots.
4. Tap Send Report and type a short note.

You get a report code. With no Wi-Fi, the report waits and is sent later. Reports hide your game names, Wi-Fi names and addresses. You do not need an account.

## Battery and sleep

- Close the lid or press the sleep button to sleep. Waking is instant.
- If it stays asleep about 3 hours, or the battery gets low, the device saves your place and powers off. Power on and you come back to where you were.
- Plug in power before a system update.
- Battery life varies by game. Dimming the screens helps.

## How do I go back to the stock system?

Power off and take out the card. See Recovery.
