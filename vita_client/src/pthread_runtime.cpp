#include "pthread_runtime.hpp"

#include <thread>

namespace vpad {

bool pthread_startup_self_test() {
    // VitaSDK's whole-archived pthread library installs its pthread_setup
    // constructor before the app's global C++ constructors. That constructor
    // calls pthread_init() and __sinit(_REENT). Exercise both create and join
    // before the UI or networking code can use std::mutex/std::thread.
    bool worker_ran = false;
    std::thread probe([&worker_ran]() { worker_ran = true; });
    probe.join();
    return worker_ran;
}

}  // namespace vpad
