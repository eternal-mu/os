// EternalOS control, liveness and overlay for PPSSPP (the PSP home, ppsspp/patches). Off unless $ETERNALOS_RUN is set, so a desktop PPSSPP is untouched.
#pragma once

class ScreenManager;

namespace EternalOS {

bool Active();                  ///< $ETERNALOS_RUN is set
void Init();                    ///< end of NativeInit: starts the helper threads
void Tick(ScreenManager *sm);   ///< every NativeFrame, on the main thread: counts the frame, runs what the helper threads asked for (quit, overlay)
void Shutdown();                ///< NativeShutdown: stops the threads, removes the socket and the status file

} // namespace EternalOS
