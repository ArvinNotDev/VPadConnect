#pragma once

namespace vpad {

// Performs a real std::thread create/join test. Call this before starting
// services or using mutex-backed application state.
bool pthread_startup_self_test();

}  // namespace vpad
