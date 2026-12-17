# Recovery

## Go back to your stock system

1. Shut down EternalOS. From the 3DS HOME Menu, hold Power for about 1 second to open the power menu, then choose **Power Off**.
2. Remove the EternalOS microSD card.
3. Power on to start the RG DS stock system from internal storage. If you used a separate card with the stock system, you can put it back before powering on.

To use EternalOS again, power off, put the EternalOS card back in and power on.

## The device will not start

1. If the device is stuck, hold Power until it turns off.
2. Remove the EternalOS card, then power on to check whether the stock system starts.
3. Power off before you put the EternalOS card back in and try again.
4. Still stuck? Check the `ETERNALOS` drive with a card reader. Back up your saves if you can read the card. Try a fresh card if this one has failed.

## The system files screen keeps coming back

If you see **System files missing**, use EternalOS Connect on a computer to check the files for your chosen system. On the card, the files go in `system/3ds/`, `system/ds/` and `system/dsi/` on the `ETERNALOS` drive. DSi also uses the two BIOS files in `system/ds/`. See the [FAQ](faq.md) for the file list.

If you added the files while the screen was open, select **Retry**. You only need a complete set for the system you want to start.

If **Card storage not ready** keeps appearing, power off, check the card in a reader and try again.

## An update fails

The RG DS card has two system slots. EternalOS puts the update in the other slot and restarts. The bootloader goes back to the old version after up to three failed boot attempts. If it gets stuck on a black screen, hold Power until the device turns off, then power it on again so it can continue the boot attempts. If it still will not start, follow the steps above to check the card.

To return to a working previous version yourself, open **Settings → Updates → Roll Back** in 3DS or **Settings → Updates → Roll back** in DS and DSi. Restart to finish. The system slots share the same saves.

## Back up your saves

1. In **Settings → About**, choose **Export to Card** in 3DS or **Export to card** in DS and DSi.
2. Power off. Put the card in a computer and copy `transfer/saves-export.zip` from the `ETERNALOS` drive to a safe place.

To restore, put the ZIP at `transfer/saves-import.zip` on the `ETERNALOS` drive. Boot the device and choose **Import from Card** or **Import from card** under **Settings → About**. EternalOS backs up your current saves first. If you are using a computer with USB, you can also use **Export saves** and **Import saves…** on the EternalOS saves page.
