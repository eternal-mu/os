#ifndef ETERNALOS_TRANSPORT_ETERNALOS_H
#define ETERNALOS_TRANSPORT_ETERNALOS_H
#include "sbtransport.h"
#define SB_REPLY_MAX 8192
int eternalos_transport_open(void);  /* 0 = eos:sb reachable */
void eternalos_transport_close(void);
sb_transport eternalos_transport(void);
#endif
