/* ds-os DS/DSi settings applets: the sb_transport over the melonDS mailbox (docs/melonds-patch.md). One request line goes into the guest's
 * main-RAM block, the emulator forwards it to sysbridge on a worker thread and writes the reply line back; we wait frame by frame. */
#ifndef ETERNALOS_TRANSPORT_MELONDS_H
#define ETERNALOS_TRANSPORT_MELONDS_H
#include "sbtransport.h"

/* Builds the block (the emulator binds to it by its magic) and returns the transport. */
sb_transport melonds_transport(void);
#endif
