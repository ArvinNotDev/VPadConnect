#include "app_config.hpp"
#include <psp2/io/fcntl.h>
#include <psp2/io/stat.h>
#include <openssl/rand.h>
#include <algorithm>
#include <fstream>
#include <cstdlib>
namespace vpad {
static const char* path="ux0:data/VPadConnect/profile.ini";
static std::string clean(std::string v) { for(char& c:v) if(c=='\n'||c=='\r'||c=='=') c='_'; return v; }
Profile load_profile() {
 sceIoMkdir("ux0:data",0777); sceIoMkdir("ux0:data/VPadConnect",0777);
 Profile p; std::ifstream f(path); std::string line;
 while(std::getline(f,line)) {
  auto pos=line.find('='); if(pos==std::string::npos) continue;
  std::string k=line.substr(0,pos),v=line.substr(pos+1);
  if(k=="host")p.host=v; else if(k=="port")p.port=std::clamp(std::atoi(v.c_str()),1,65535);
  else if(k=="code")p.code=v; else if(k=="device_name")p.device_name=v;
  else if(k=="device_id")p.device_id=v; else if(k=="token")p.token=v;
  else if(k=="fingerprint")p.fingerprint=v; else if(k=="auto_reconnect")p.auto_reconnect=v=="1";
  else if(k=="deadzone")p.settings.deadzone=static_cast<uint8_t>(std::clamp(std::atoi(v.c_str()),0,63));
  else if(k=="stick_sensitivity")p.settings.stick_sensitivity=std::clamp(static_cast<float>(std::atof(v.c_str())),0.25f,2.0f);
  else if(k=="touch_sensitivity")p.settings.touch_sensitivity=std::clamp(static_cast<float>(std::atof(v.c_str())),0.25f,3.0f);
  else if(k=="scroll_sensitivity")p.settings.scroll_sensitivity=std::clamp(static_cast<float>(std::atof(v.c_str())),1.0f,10.0f);
  else if(k=="invert_lx")p.settings.invert_lx=v=="1"; else if(k=="invert_ly")p.settings.invert_ly=v=="1";
  else if(k=="invert_rx")p.settings.invert_rx=v=="1"; else if(k=="invert_ry")p.settings.invert_ry=v=="1";
  else if(k=="rear_left_action")p.settings.rear_left_action=static_cast<uint8_t>(std::clamp(std::atoi(v.c_str()),0,5));
  else if(k=="rear_right_action")p.settings.rear_right_action=static_cast<uint8_t>(std::clamp(std::atoi(v.c_str()),0,5));
  else if(k=="rear_split")p.settings.rear_split=static_cast<uint8_t>(std::clamp(std::atoi(v.c_str()),30,70));
  else if(k=="l2_mode")p.settings.l2_mode=static_cast<uint8_t>(std::clamp(std::atoi(v.c_str()),0,1));
  else if(k=="r2_mode")p.settings.r2_mode=static_cast<uint8_t>(std::clamp(std::atoi(v.c_str()),0,1));
  else if(k=="rear_mouse_mode")p.settings.rear_mouse_mode=v=="1";
  else if(k=="tap_to_click")p.settings.tap_to_click=v!="0";
  else if(k.size()==4 && k.compare(0,3,"map")==0) { int i=k[3]-'0'; if(i>=0&&i<10)p.settings.button_map[i]=std::clamp(std::atoi(v.c_str()),0,14); }
  else if(k.size()==5 && k.compare(0,3,"map")==0) { int i=(k[3]-'0')*10+k[4]-'0'; if(i>=10&&i<12)p.settings.button_map[i]=std::clamp(std::atoi(v.c_str()),0,14); }
 }
 const bool valid_device_id=p.device_id.size()==32 && std::all_of(p.device_id.begin(),p.device_id.end(),[](unsigned char c){return (c>='0'&&c<='9')||(c>='a'&&c<='f');});
 if(!valid_device_id) {
  unsigned char bytes[16];
  if(RAND_bytes(bytes,sizeof(bytes))==1) { static const char hex[]="0123456789abcdef"; p.device_id.reserve(32); for(auto b:bytes){p.device_id.push_back(hex[b>>4]);p.device_id.push_back(hex[b&15]);} }
  else p.device_id="00000000000000000000000000000001";
 }
 if(p.device_name.empty()) p.device_name="VPadConnect PS Vita";
 return p;
}
bool save_profile(const Profile& p) {
 sceIoMkdir("ux0:data",0777);sceIoMkdir("ux0:data/VPadConnect",0777);
 std::ofstream f(path,std::ios::trunc);if(!f)return false;
 f<<"host="<<clean(p.host)<<"\nport="<<p.port<<"\ncode="<<clean(p.code)<<"\ndevice_name="<<clean(p.device_name)
 <<"\ndevice_id="<<clean(p.device_id)<<"\ntoken="<<clean(p.token)<<"\nfingerprint="<<clean(p.fingerprint)<<"\nauto_reconnect="<<(p.auto_reconnect?1:0)
 <<"\ndeadzone="<<static_cast<int>(p.settings.deadzone)<<"\nstick_sensitivity="<<p.settings.stick_sensitivity<<"\ntouch_sensitivity="<<p.settings.touch_sensitivity<<"\nscroll_sensitivity="<<p.settings.scroll_sensitivity
 <<"\ninvert_lx="<<p.settings.invert_lx<<"\ninvert_ly="<<p.settings.invert_ly<<"\ninvert_rx="<<p.settings.invert_rx<<"\ninvert_ry="<<p.settings.invert_ry
 <<"\nrear_left_action="<<static_cast<int>(p.settings.rear_left_action)<<"\nrear_right_action="<<static_cast<int>(p.settings.rear_right_action)<<"\nrear_split="<<static_cast<int>(p.settings.rear_split)<<"\nl2_mode="<<static_cast<int>(p.settings.l2_mode)<<"\nr2_mode="<<static_cast<int>(p.settings.r2_mode)<<"\nrear_mouse_mode="<<p.settings.rear_mouse_mode<<"\ntap_to_click="<<p.settings.tap_to_click<<"\n";
 for(int i=0;i<12;i++) f<<"map"<<i<<"="<<static_cast<int>(p.settings.button_map[i])<<"\n";
 return f.good();
}
}
