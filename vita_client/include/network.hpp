#pragma once
#include "app_config.hpp"
#include "input_logic.hpp"
#include <atomic>
#include <mutex>
#include <string>
#include <thread>
namespace vpad {
enum class LinkState { Idle, Pairing, Connecting, Connected, Reconnecting, NeedsPair, Error, Stopping };
struct LinkStatus { LinkState state=LinkState::Idle; std::string message="Not paired"; };
class Network {
public:
    explicit Network(Profile profile);
    ~Network();
    void start();
    void stop();
    void pair(const Profile& target);
    void disconnect();
    void set_auto_reconnect(bool enabled);
    void set_input(const State& state);
    LinkStatus status() const;
    Profile profile() const;
private:
    void run();
    bool pair_server(Profile& p, std::string& error);
    bool stream_session(const Profile& p, bool& expired);
    mutable std::mutex mutex_;
    std::thread thread_;
    std::atomic<bool> stopping_{false};
    bool pair_requested_=false, disconnect_requested_=false;
    Profile profile_;
    State input_{};
    LinkStatus status_{};
};
}
