# Recovery: getting back to your stock system

EternalOS is a beta. This page tells you how to go back, and what to do if something goes wrong.

## How EternalOS runs

EternalOS runs from the microSD card only. It writes nothing to the internal storage of your device. Your stock system is not changed.

## Go back to your stock system

1. Power off the device. Hold the power button, then choose power off.
2. Remove the EternalOS microSD card.
3. If you have your old stock card, put it back in.
4. Power on. The device starts the stock system again.

To use EternalOS again, put the EternalOS card back in and power on.

## The device will not start

1. Hold the power button for about 10 seconds. The device turns off.
2. Remove the microSD card.
3. Power on with no card. If the stock system starts, the device is fine.
4. Put the card back in and try again.
5. Still stuck? Try the card in a card reader on a computer. If the computer cannot read the card, the card may be damaged. Install again on a new card.

## Setup keeps starting over

If the setup screens come back every time you power on:

1. Make sure the card is pushed all the way in.
2. Finish all the steps, including "Add your system files". Setup repeats until it can find them.
3. If you have already added your files, power off and check the card on a computer. The files must be in the `system` folder on the card, in the folder for the mode (3DS, DS or DSi).
4. Still looping? Send a bug report (see the FAQ) or install again on a fresh card. Back up your saves first (see below).

## An update fails

EternalOS keeps two copies of the system. An update goes into the copy you are not using. If the new copy does not start, EternalOS goes back to the old one by itself. You do not need to do anything.

What you will see:

1. After the update, the device restarts.
2. If the new version does not start, the device restarts again, up to three times.
3. Then it starts in your old version, as before. The version number in Settings is the old one.
4. Settings says the update failed. The same update is not tried again by itself.

Your saves are not touched by an update. If the screen stays black after several minutes, hold power for 10 seconds and follow "The device will not start".

## Back up your saves first

Back up before you update or change cards.

1. Open Settings, then Saves, and export them. (This feature is still being built. It may not be in your version yet.)
2. Or use Export in Connect on the EternalOS site. Plug the device into your computer with USB.
3. Or power off, take out the card, and copy the `saves` folder from the card to your computer.

Keep the copy somewhere safe. To restore, copy the folder back to the card.
