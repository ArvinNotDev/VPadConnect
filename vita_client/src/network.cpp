#include "network.hpp"
#include <openssl/ssl.h>
#include <openssl/err.h>
#include <openssl/sha.h>
#include <openssl/rand.h>
#include <arpa/inet.h>
#include <netdb.h>
#include <netinet/in.h>
#include <netinet/tcp.h>
#include <sys/select.h>
#include <sys/socket.h>
#include <sys/time.h>
#include <unistd.h>
#include <algorithm>
#include <cctype>
#include <chrono>
#include <cstdio>
#include <cstring>
#include <cerrno>
#include <vector>

namespace vpad {
namespace {
struct Tls { int fd=-1; SSL_CTX* ctx=nullptr; SSL* ssl=nullptr; };
void close_tls(Tls& t) {
    if (t.ssl) {
        SSL_set_quiet_shutdown(t.ssl, 1);
        SSL_free(t.ssl);
    }
    if (t.ctx) SSL_CTX_free(t.ctx);
    if (t.fd >= 0) {
        ::shutdown(t.fd, SHUT_RDWR);
        close(t.fd);
    }
    t = {};
}
bool send_all(SSL* ssl,const void* bytes,size_t len) {
    const char* p=static_cast<const char*>(bytes);
    while(len) { int n=SSL_write(ssl,p,static_cast<int>(std::min<size_t>(len,16384))); if(n<=0) return false; p+=n; len-=static_cast<size_t>(n); }
    return true;
}
std::string fingerprint(SSL* ssl) {
    X509* cert=SSL_get_peer_certificate(ssl); if(!cert) return {};
    int n=i2d_X509(cert,nullptr); std::vector<unsigned char> der(n>0?static_cast<size_t>(n):0);
    unsigned char* at=der.data(); if(n<=0 || i2d_X509(cert,&at)!=n) { X509_free(cert); return {}; }
    unsigned char digest[SHA256_DIGEST_LENGTH]; SHA256(der.data(),der.size(),digest); X509_free(cert);
    static const char hex[]="0123456789abcdef"; std::string out; out.reserve(64);
    for(auto b:digest) { out.push_back(hex[b>>4]); out.push_back(hex[b&15]); } return out;
}
std::string normalize_fp(std::string v) {
    std::string out; for(unsigned char c:v) if(std::isxdigit(c)) out.push_back(static_cast<char>(std::tolower(c))); return out;
}
bool open_tls(Tls& t,const std::string& host,int port,const std::string& pin,std::string& actual,std::string& error) {
    addrinfo hints{}; hints.ai_family=AF_UNSPEC; hints.ai_socktype=SOCK_STREAM;
    char service[8]; std::snprintf(service,sizeof(service),"%d",port); addrinfo* list=nullptr;
    if(getaddrinfo(host.c_str(),service,&hints,&list)!=0) { error="PC address could not be resolved"; return false; }
    for(addrinfo* a=list;a;a=a->ai_next) {
        int fd=socket(a->ai_family,a->ai_socktype,a->ai_protocol); if(fd<0) continue;
        timeval tv{4,0}; setsockopt(fd,SOL_SOCKET,SO_RCVTIMEO,&tv,sizeof(tv)); setsockopt(fd,SOL_SOCKET,SO_SNDTIMEO,&tv,sizeof(tv));
        if(connect(fd,a->ai_addr,a->ai_addrlen)==0) {
            // Interactive controller packets are small; disable Nagle so TLS
            // frames are not held waiting for an ACK before reaching the PC.
            int no_delay = 1;
            (void)setsockopt(fd, IPPROTO_TCP, TCP_NODELAY, &no_delay, sizeof(no_delay));
            t.fd=fd;
            break;
        }
        close(fd);
    }
    freeaddrinfo(list); if(t.fd<0) { error="Could not connect to the PC"; return false; }
    t.ctx=SSL_CTX_new(TLS_client_method()); if(!t.ctx) { error="TLS setup failed"; close_tls(t); return false; }
    SSL_CTX_set_min_proto_version(t.ctx,TLS1_2_VERSION);
    SSL_CTX_set_verify(t.ctx,SSL_VERIFY_NONE,nullptr);
    t.ssl=SSL_new(t.ctx); if(!t.ssl) { error="TLS setup failed"; close_tls(t); return false; }
    SSL_set_tlsext_host_name(t.ssl,host.c_str()); SSL_set_fd(t.ssl,t.fd);
    if(SSL_connect(t.ssl)!=1) { error="Secure connection to the PC failed"; close_tls(t); return false; }
    actual=fingerprint(t.ssl); if(actual.size()!=64) { error="Could not read the PC certificate"; close_tls(t); return false; }
    if(!pin.empty() && normalize_fp(pin)!=actual) { error="The PC certificate does not match the saved fingerprint"; close_tls(t); return false; }
    return true;
}
std::string lower(std::string s) { for(char& c:s) c=static_cast<char>(std::tolower(static_cast<unsigned char>(c))); return s; }
bool read_http(SSL* ssl,std::string& body,int& code) {
    std::string all; char buf[2048]; size_t header_end=std::string::npos; int content_length=-1;
    for(int tries=0;tries<40;++tries) {
        int n=SSL_read(ssl,buf,sizeof(buf)); if(n<=0) return false; all.append(buf,n);
        if(header_end==std::string::npos) {
            header_end=all.find("\r\n\r\n");
            if(header_end!=std::string::npos) {
                std::string headers=all.substr(0,header_end); size_t sp=headers.find(' ');
                if(sp!=std::string::npos) code=std::atoi(headers.c_str()+sp+1);
                std::string h=lower(headers); size_t p=h.find("\r\ncontent-length:");
                if(p!=std::string::npos) content_length=std::atoi(h.c_str()+p+17);
                else if(h.rfind("content-length:",0)==0) content_length=std::atoi(h.c_str()+15);
            }
        }
        if(header_end!=std::string::npos) {
            size_t start=header_end+4;
            if(content_length>=0 && all.size()>=start+static_cast<size_t>(content_length)) { body=all.substr(start,content_length); return true; }
        }
    }
    return false;
}
bool http_request(const Profile& p,const char* method,const char* path,const std::string& payload,const std::string& pin,std::string& actual,int& code,std::string& body,std::string& error,const std::string& bearer=std::string()) {
    Tls t; if(!open_tls(t,p.host,p.port,pin,actual,error)) return false;
    std::string req=std::string(method)+" "+path+" HTTP/1.1\r\nHost: "+p.host+":"+std::to_string(p.port)+"\r\nAccept: application/json\r\nConnection: close\r\n";
    if(!bearer.empty()) req+="Authorization: Bearer "+bearer+"\r\n";
    if(std::strcmp(method,"POST")==0) req+="Content-Type: application/json\r\nContent-Length: "+std::to_string(payload.size())+"\r\n";
    req+="\r\n"+payload;
    bool ok=send_all(t.ssl,req.data(),req.size()) && read_http(t.ssl,body,code); close_tls(t);
    if(!ok) error="The PC did not return a complete response";
    return ok;
}
std::string json_string(const std::string& json,const char* key) {
    std::string needle=std::string("\"")+key+"\""; size_t p=json.find(needle); if(p==std::string::npos) return {};
    p=json.find(':',p+needle.size()); if(p==std::string::npos) return {}; p=json.find('"',p+1); if(p==std::string::npos) return {};
    ++p; std::string out; bool esc=false;
    for(;p<json.size();++p) { char c=json[p]; if(esc) { out.push_back(c); esc=false; } else if(c=='\\') esc=true; else if(c=='"') return out; else out.push_back(c); }
    return {};
}
bool json_true(const std::string& json,const char* key) {
    std::string needle=std::string("\"")+key+"\""; size_t p=json.find(needle); if(p==std::string::npos) return false;
    p=json.find(':',p+needle.size()); if(p==std::string::npos) return false; p=json.find_first_not_of(" \t\r\n",p+1);
    return p!=std::string::npos && json.compare(p,4,"true")==0;
}
std::string quote(const std::string& s) {
    std::string out="\""; for(unsigned char c:s) { if(c=='"'||c=='\\') { out.push_back('\\'); out.push_back(c); } else if(c>=32) out.push_back(c); } out.push_back('"'); return out;
}
std::string b64(const unsigned char* p,size_t n) { std::string out(4*((n+2)/3),'\0'); EVP_EncodeBlock(reinterpret_cast<unsigned char*>(&out[0]),p,static_cast<int>(n)); return out; }

enum class FrameReadResult { Frame, Timeout, Closed, Error };

FrameReadResult recv_exact(SSL* ssl, std::vector<unsigned char>& buf,
                           size_t count, int timeout_ms) {
    const auto deadline = std::chrono::steady_clock::now() +
                          std::chrono::milliseconds(timeout_ms);
    bool wait_for_write = false;
    bool wait_for_socket = false;
    while (buf.size() < count) {
        if (SSL_pending(ssl) <= 0 && (wait_for_socket || !SSL_has_pending(ssl))) {
            const auto now = std::chrono::steady_clock::now();
            if (now >= deadline) return FrameReadResult::Timeout;
            const auto left = std::chrono::duration_cast<std::chrono::microseconds>(deadline - now);
            timeval tv{static_cast<long>(left.count() / 1000000),
                       static_cast<long>(left.count() % 1000000)};
            const int fd = SSL_get_fd(ssl);
            fd_set read_set, write_set;
            FD_ZERO(&read_set); FD_ZERO(&write_set);
            if (wait_for_write) FD_SET(fd, &write_set); else FD_SET(fd, &read_set);
            const int ready = select(fd + 1,
                wait_for_write ? nullptr : &read_set,
                wait_for_write ? &write_set : nullptr, nullptr, &tv);
            if (ready == 0) return FrameReadResult::Timeout;
            if (ready < 0) {
                if (errno == EINTR) continue;
                return FrameReadResult::Error;
            }
            wait_for_socket = false;
        }

        unsigned char chunk[2048];
        const int n = SSL_read(ssl, chunk, sizeof(chunk));
        if (n <= 0) {
            const int ssl_error = SSL_get_error(ssl, n);
            if (ssl_error == SSL_ERROR_ZERO_RETURN ||
                (ssl_error == SSL_ERROR_SYSCALL && n == 0))
                return FrameReadResult::Closed;
            if (ssl_error == SSL_ERROR_WANT_READ) {
                wait_for_write = false;
                wait_for_socket = true;
            } else if (ssl_error == SSL_ERROR_WANT_WRITE) {
                wait_for_write = true;
                wait_for_socket = true;
            } else if (ssl_error == SSL_ERROR_SYSCALL &&
                       (errno == EAGAIN || errno == EWOULDBLOCK || errno == EINTR)) {
                wait_for_write = false;
                wait_for_socket = true;
            } else {
                return FrameReadResult::Error;
            }
            if (std::chrono::steady_clock::now() >= deadline)
                return FrameReadResult::Timeout;
            continue;
        }
        buf.insert(buf.end(), chunk, chunk + n);
        wait_for_write = false;
        wait_for_socket = false;
    }
    return FrameReadResult::Frame;
}

FrameReadResult read_frame(SSL* ssl, std::vector<unsigned char>& buf,
                           int& opcode, std::string& payload, int timeout_ms) {
    FrameReadResult result = recv_exact(ssl, buf, 2, timeout_ms);
    if (result != FrameReadResult::Frame) return result;
    const bool final_frame = (buf[0] & 0x80) != 0;
    opcode = buf[0] & 0x0f;
    uint64_t length = buf[1] & 0x7f;
    size_t header_size = 2;
    if (length == 126) {
        result = recv_exact(ssl, buf, 4, timeout_ms);
        if (result != FrameReadResult::Frame) return result;
        length = (static_cast<uint64_t>(buf[2]) << 8) | buf[3];
        header_size = 4;
    } else if (length == 127) {
        result = recv_exact(ssl, buf, 10, timeout_ms);
        if (result != FrameReadResult::Frame) return result;
        if ((buf[2] & 0x80) != 0) return FrameReadResult::Error;
        length = 0;
        for (int k = 2; k < 10; ++k) length = (length << 8) | buf[k];
        header_size = 10;
    }
    if (length > 8192) return FrameReadResult::Error;
    if (opcode >= 8 && (!final_frame || length > 125)) return FrameReadResult::Error;
    const bool masked = (buf[1] & 0x80) != 0;
    const size_t mask_size = masked ? 4 : 0;
    const size_t frame_size = header_size + mask_size + static_cast<size_t>(length);
    result = recv_exact(ssl, buf, frame_size, timeout_ms);
    if (result != FrameReadResult::Frame) return result;
    const size_t payload_offset = header_size + mask_size;
    payload.assign(reinterpret_cast<const char*>(buf.data() + payload_offset),
                   static_cast<size_t>(length));
    if (masked) {
        for (size_t k = 0; k < length; ++k)
            payload[k] ^= static_cast<char>(buf[header_size + (k % 4)]);
    }
    buf.erase(buf.begin(), buf.begin() + frame_size);
    return FrameReadResult::Frame;
}
bool send_frame(SSL* ssl,uint8_t opcode,const std::string& payload) {
    if(payload.size()>8192) return false;
    std::vector<unsigned char> f; f.push_back(0x80|opcode);
    if(payload.size()<126) f.push_back(0x80|static_cast<uint8_t>(payload.size()));
    else { f.push_back(0x80|126); f.push_back((payload.size()>>8)&255); f.push_back(payload.size()&255); }
    unsigned char mask[4]; if(RAND_bytes(mask,4)!=1) return false;
    f.insert(f.end(),mask,mask+4);
    for(size_t i=0;i<payload.size();++i) f.push_back(static_cast<unsigned char>(payload[i])^mask[i%4]);
    return send_all(ssl,f.data(),f.size());
}
bool ws_handshake(const Profile& p,Tls& t,std::vector<unsigned char>& buf,bool& expired) {
    expired=false; std::string actual,error;
    if(!open_tls(t,p.host,p.port,p.fingerprint,actual,error)) return false;
    unsigned char nonce[16]; if(RAND_bytes(nonce,sizeof(nonce))!=1) return false;
    std::string key=b64(nonce,sizeof(nonce));
    std::string req="GET /api/stream HTTP/1.1\r\nHost: "+p.host+":"+std::to_string(p.port)+"\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Key: "+key+"\r\nSec-WebSocket-Version: 13\r\n\r\n";
    if(!send_all(t.ssl,req.data(),req.size())) return false;
    std::string headers; char chunk[512]; size_t end=std::string::npos;
    while(headers.size()<8192 && end==std::string::npos) { int n=SSL_read(t.ssl,chunk,sizeof(chunk)); if(n<=0) return false; headers.append(chunk,n); end=headers.find("\r\n\r\n"); }
    if(end==std::string::npos || headers.find(" 101 ")==std::string::npos) return false;
    std::string accept_src=key+"258EAFA5-E914-47DA-95CA-C5AB0DC85B11"; unsigned char digest[SHA_DIGEST_LENGTH];
    SHA1(reinterpret_cast<const unsigned char*>(accept_src.data()),accept_src.size(),digest);
    std::string expected=b64(digest,sizeof(digest));
    std::string h=lower(headers.substr(0,end));
    size_t pos=h.find("sec-websocket-accept:");
    if(pos==std::string::npos) return false;
    pos=h.find_first_not_of(' ',pos+21); size_t e=h.find("\r\n",pos);
    if(h.substr(pos,e-pos)!=lower(expected)) return false;
    if(headers.size()>end+4) buf.insert(buf.end(),headers.begin()+end+4,headers.end());
    std::string auth="{\"type\":\"auth\",\"token\":"+quote(p.token)+"}";
    if(!send_frame(t.ssl,1,auth)) return false;
    auto until=std::chrono::steady_clock::now()+std::chrono::seconds(5);
    while(std::chrono::steady_clock::now()<until) {
        int op; std::string msg; int remain=static_cast<int>(std::chrono::duration_cast<std::chrono::milliseconds>(until-std::chrono::steady_clock::now()).count());
        const FrameReadResult result = read_frame(t.ssl,buf,op,msg,std::max(1,remain));
        if (result == FrameReadResult::Timeout) continue;
        if (result != FrameReadResult::Frame) return false;
        if (op == 8) return false;
        if (op == 9) { if(!send_frame(t.ssl,10,msg)) return false; continue; }
        if (op == 1) {
            const std::string type = json_string(msg,"type");
            const std::string reason = json_string(msg,"error");
            if (type == "ready") return true;
            if (type == "error" && (reason == "session_expired" || reason == "server_shutdown")) {
                expired = true;
                return false;
            }
        }
    } return false;
}
std::string state_json(const State& s) {
    static const char* keys[]={"A","B","X","Y","LB","RB","BACK","START","GUIDE","L3","R3","DPAD_UP","DPAD_DOWN","DPAD_LEFT","DPAD_RIGHT"};
    char b[1000]; int n=std::snprintf(b,sizeof(b),"{\"mode\":\"combined\",\"buttons\":{");
    for(size_t i=0;i<s.buttons.size();++i) n+=std::snprintf(b+n,sizeof(b)-n,"%s\"%s\":%u",i?",":"",keys[i],s.buttons[i]);
    std::snprintf(b+n,sizeof(b)-n,"},\"analog\":{\"L2\":%u,\"R2\":%u},\"joystick\":{\"left_x\":%u,\"left_y\":%u,\"right_x\":%u,\"right_y\":%u},\"mouse\":{\"dx\":%d,\"dy\":%d,\"scroll\":%d,\"left\":%u,\"right\":%u,\"middle\":%u}}",
        s.l2,s.r2,s.lx,s.ly,s.rx,s.ry,s.mouse_dx,s.mouse_dy,s.scroll,s.mouse_left,s.mouse_right,s.mouse_middle);
    return std::string(b);
}
}

Network::Network(Profile p):profile_(std::move(p)) {}
Network::~Network(){ stop(); }
void Network::start() { if(thread_.joinable()) return; stopping_=false; thread_=std::thread(&Network::run,this); }
void Network::stop() {
    stopping_ = true;
    if (thread_.joinable()) thread_.join();
    const Profile p = profile();
    if (!p.host.empty() && !p.token.empty() && !p.fingerprint.empty()) {
        std::string fp, body, error;
        int code = 0;
        http_request(p, "POST", "/api/disconnect", "{}", p.fingerprint,
                     fp, code, body, error, p.token);
    }

    Profile persisted;
    {
        std::lock_guard<std::mutex> g(mutex_);
        if (!p.token.empty() && profile_.token == p.token) {
            profile_.token.clear();
            profile_.fingerprint.clear();
        }
        persisted = profile_;
    }
    // Persist the cleared token after the best-effort server disconnect so
    // the next Vita launch does not try to reuse a session we just closed.
    save_profile(persisted);
}
void Network::pair(const Profile& target) {
    std::lock_guard<std::mutex> g(mutex_); profile_.host=target.host; profile_.port=target.port; profile_.code=target.code;
    profile_.device_name=target.device_name; profile_.token.clear(); profile_.fingerprint.clear(); disconnect_requested_=true; pair_requested_=true; status_={LinkState::Pairing,"Checking PC identity"};
}
void Network::disconnect() { std::lock_guard<std::mutex> g(mutex_); disconnect_requested_=true; status_={LinkState::Connecting,"Disconnecting and releasing PC controls"}; }
void Network::set_auto_reconnect(bool enabled) { std::lock_guard<std::mutex> g(mutex_); profile_.auto_reconnect=enabled; }
void Network::set_input(const State& s) {
    std::lock_guard<std::mutex> g(mutex_);
    int dx=std::clamp(input_.mouse_dx+s.mouse_dx,-2048,2048), dy=std::clamp(input_.mouse_dy+s.mouse_dy,-2048,2048);
    int scroll=std::clamp(input_.scroll+s.scroll,-20,20); input_=s; input_.mouse_dx=dx; input_.mouse_dy=dy; input_.scroll=scroll;
}
LinkStatus Network::status() const { std::lock_guard<std::mutex> g(mutex_); return status_; }
Profile Network::profile() const { std::lock_guard<std::mutex> g(mutex_); return profile_; }

bool Network::pair_server(Profile& p,std::string& error) {
    std::string actual,body; int code=0;
    if(!http_request(p,"GET","/api/info","", "",actual,code,body,error) || code!=200) { if(error.empty()) error="Could not read the PC identity"; return false; }
    std::string reported=normalize_fp(json_string(body,"fingerprint"));
    if(!json_true(body,"secure") || reported.size()!=64 || reported!=actual) { error="PC certificate verification failed"; return false; }
    p.fingerprint=actual;
    std::string check,info; int status=0;
    if(!http_request(p,"GET","/api/info","",p.fingerprint,check,status,info,error) || status!=200 || normalize_fp(json_string(info,"fingerprint"))!=p.fingerprint || check!=p.fingerprint) {
        error="PC identity changed during pairing"; return false;
    }
    std::string data="{\"code\":"+quote(p.code)+",\"name\":"+quote(p.device_name)+",\"device_id\":"+quote(p.device_id)+"}";
    if(!http_request(p,"POST","/api/pair",data,p.fingerprint,check,status,body,error) || status!=200) {
        std::string server_error=json_string(body,"error"); error=server_error.empty()?"Pairing failed. Check the six-digit code.":server_error; return false;
    }
    if(!json_true(body,"ok")) { error=json_string(body,"error"); if(error.empty()) error="Pairing was rejected"; return false; }
    p.token=json_string(body,"token"); if(p.token.empty()) { error="The PC returned an invalid session"; return false; }
    return true;
}
void Network::run() {
    int backoff=1;
    while(!stopping_) {
        Profile p; bool do_pair=false, do_disconnect=false;
        { std::lock_guard<std::mutex> g(mutex_);
          if(pair_requested_) { pair_requested_=false; disconnect_requested_=false; do_pair=true; }
          else if(disconnect_requested_) { disconnect_requested_=false; do_disconnect=true; }
          p=profile_;
        }
        if(do_disconnect) {
            if(!p.token.empty()) { std::string fp,body,error; int code=0; http_request(p,"POST","/api/disconnect","{}",p.fingerprint,fp,code,body,error,p.token); }
            std::lock_guard<std::mutex> g(mutex_);
            if(profile_.token==p.token) { profile_.token.clear(); profile_.fingerprint.clear(); }
            if(!pair_requested_) status_={LinkState::NeedsPair,"Disconnected. Pair again to reconnect."};
            continue;
        }
        if(do_pair) {
            std::string error; { std::lock_guard<std::mutex> g(mutex_); status_={LinkState::Pairing,"Verifying TLS certificate"}; }
            if(pair_server(p,error)) { std::lock_guard<std::mutex> g(mutex_); profile_=p; status_={LinkState::Connecting,"Pairing complete; opening secure stream"}; backoff=1; }
            else { std::lock_guard<std::mutex> g(mutex_); status_={LinkState::Error,error}; }
            continue;
        }
        if(p.host.empty() || p.token.empty() || p.fingerprint.empty()) {
            std::this_thread::sleep_for(std::chrono::milliseconds(100)); continue;
        }
        { std::lock_guard<std::mutex> g(mutex_); status_={LinkState::Connecting,"Connecting to "+p.host}; }
        Tls t; std::vector<unsigned char> rx; bool expired=false;
        if(!ws_handshake(p,t,rx,expired)) {
            close_tls(t);
            if(expired) {
                std::lock_guard<std::mutex> g(mutex_); profile_.token.clear(); status_={LinkState::NeedsPair,"Session expired. Pair with the PC again."};
                input_.mouse_dx=input_.mouse_dy=input_.scroll=0;
                continue;
            }
            { std::lock_guard<std::mutex> g(mutex_);
              if(!p.auto_reconnect) { profile_.token.clear(); status_={LinkState::Error,"PC unavailable. Pair again to reconnect."}; }
              else status_={LinkState::Reconnecting,"PC unavailable; retrying securely"};
              input_.mouse_dx=input_.mouse_dy=input_.scroll=0;
            }
            if(!p.auto_reconnect) continue;
            for(int i=0;i<backoff*10 && !stopping_;++i) std::this_thread::sleep_for(std::chrono::milliseconds(100));
            backoff=std::min(30,backoff*2); continue;
        }
        backoff=1;
        { std::lock_guard<std::mutex> g(mutex_); status_={LinkState::Connected,"Secure controller and mouse stream connected"}; input_.mouse_dx=input_.mouse_dy=input_.scroll=0; }
        timeval stream_timeout{0, 100000};
        setsockopt(SSL_get_fd(t.ssl), SOL_SOCKET, SO_RCVTIMEO, &stream_timeout, sizeof(stream_timeout));
        auto last_state = std::chrono::steady_clock::now();
        auto last_ping = last_state;
        auto last_pong = last_state;
        std::string stream_failure;
        while (!stopping_) {
            {
                std::lock_guard<std::mutex> g(mutex_);
                if (disconnect_requested_) break;
            }
            const auto now = std::chrono::steady_clock::now();
            if (now - last_ping >= std::chrono::seconds(3)) {
                if (!send_frame(t.ssl, 1, "{\"type\":\"ping\"}")) {
                    stream_failure = "Could not send the heartbeat";
                    break;
                }
                last_ping = now;
            }
            if (now - last_pong > std::chrono::seconds(12)) {
                stream_failure = "The PC heartbeat timed out";
                break;
            }
            // The Vita samples touch and buttons at 60 Hz; keep the network
            // stream at the same cadence instead of dropping every other sample.
            if (now - last_state >= std::chrono::milliseconds(16)) {
                State snap;
                {
                    std::lock_guard<std::mutex> g(mutex_);
                    snap = input_;
                    input_.mouse_dx = input_.mouse_dy = input_.scroll = 0;
                }
                const std::string message = "{\"type\":\"state\",\"state\":" + state_json(snap) + "}";
                if (!send_frame(t.ssl, 1, message)) {
                    stream_failure = "The secure input stream stopped accepting data";
                    break;
                }
                last_state = now;
            }
            int op = 0;
            std::string payload;
            const FrameReadResult result = read_frame(t.ssl, rx, op, payload, 8);
            if (result == FrameReadResult::Timeout) continue;
            if (result == FrameReadResult::Closed) {
                stream_failure = "The PC closed the WebSocket stream";
                break;
            }
            if (result == FrameReadResult::Error) {
                stream_failure = "The WebSocket frame could not be decoded";
                break;
            }
            if (op == 8) {
                send_frame(t.ssl, 8, payload);
                stream_failure = "The PC sent a WebSocket close frame";
                break;
            }
            if (op == 9) {
                if (!send_frame(t.ssl, 10, payload)) {
                    stream_failure = "Could not answer the PC WebSocket ping";
                    break;
                }
                continue;
            }
            if (op != 1) continue;
            const std::string type = json_string(payload, "type");
            if (type == "pong") {
                last_pong = std::chrono::steady_clock::now();
            } else if (type == "error") {
                const std::string reason = json_string(payload, "error");
                if (reason == "session_expired" || reason == "server_shutdown") {
                    expired = true;
                    stream_failure = reason == "session_expired"
                        ? "The paired PC session expired"
                        : "VPadConnect on the PC was stopped";
                    break;
                }
            }
        }
        close_tls(t);
        bool manual_disconnect=false;
        { std::lock_guard<std::mutex> g(mutex_); input_.mouse_dx=input_.mouse_dy=input_.scroll=0; manual_disconnect=disconnect_requested_; disconnect_requested_=false; }
        if(stopping_) break;
        if(manual_disconnect) {
            std::string fp,body,error; int code=0;
            if(!p.token.empty()) http_request(p,"POST","/api/disconnect","{}",p.fingerprint,fp,code,body,error,p.token);
            std::lock_guard<std::mutex> g(mutex_);
            if(profile_.token==p.token) { profile_.token.clear(); profile_.fingerprint.clear(); }
            if(!pair_requested_) status_={LinkState::NeedsPair,"Disconnected. Pair again to reconnect."};
            continue;
        }
        if(expired) {
            std::lock_guard<std::mutex> g(mutex_); profile_.token.clear(); status_={LinkState::NeedsPair,"Session expired. Pair with the PC again."}; continue;
        }
        { std::lock_guard<std::mutex> g(mutex_);
          if(!p.auto_reconnect) { profile_.token.clear(); status_={LinkState::Error,"Connection lost. Pair again to reconnect."}; }
          else status_={LinkState::Reconnecting,
                          stream_failure.empty() ? "Connection lost; retrying"
                                                  : stream_failure + "; retrying"};
        }
        if(!p.auto_reconnect) continue;
        for(int i=0;i<backoff*10 && !stopping_;++i) std::this_thread::sleep_for(std::chrono::milliseconds(100));
        backoff=std::min(30,backoff*2);
    }
    std::lock_guard<std::mutex> g(mutex_); status_={LinkState::Stopping,"Disconnected"};
}
}
