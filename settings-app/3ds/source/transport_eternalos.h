#ifndef ETERNALOS_TRANSPORT_ETERNALOS_H
#define ETERNALOS_TRANSPORT_ETERNALOS_H
#include "sbtransport.h"
#define SB_REPLY_MAX 8192
void eternalos_transport_start(void);  /* begin opening eos:sb on a thread; never blocks */
int eternalos_transport_state(void);   /* 0 opening, 1 open, 2 refused */
void eternalos_transport_close(void);
sb_transport eternalos_transport(void);
#endif
