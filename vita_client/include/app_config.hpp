#pragma once
#include "input_logic.hpp"
#include <string>
namespace vpad {
struct Profile {
    std::string host, code, device_name="VPadConnect PS Vita", device_id, token, fingerprint;
    int port=8765;
    bool auto_reconnect=true;
    Settings settings{};
};
Profile load_profile();
bool save_profile(const Profile& profile);
}
