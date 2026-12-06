#include "app_config.hpp"
#include "input_logic.hpp"
#include "network.hpp"
#include "pthread_runtime.hpp"

#ifndef VPADCONNECT_VERSION
#define VPADCONNECT_VERSION "0.3.0"
#endif
#include <psp2/ctrl.h>
#include <psp2/touch.h>
#include <psp2/kernel/processmgr.h>
#include <psp2/display.h>
#include <cstdint>
#include <psp2/kernel/sysmem.h>
#include <psp2/net/net.h>
#include <psp2/net/netctl.h>
#include <psp2/sysmodule.h>
#include <psp2/io/fcntl.h>
#include <vita2d.h>
#include <openssl/ssl.h>
#include <algorithm>
#include <array>
#include <chrono>
#include <cmath>
#include <cstdio>
#include <cstdarg>
#include <cstring>
#include <cctype>
#include <string>
#include <vector>

namespace {
using namespace vpad;
constexpr unsigned C(unsigned r,unsigned g,unsigned b,unsigned a=255){return r|(g<<8)|(b<<16)|(a<<24);}
constexpr unsigned PANEL=C(24,32,47), PANEL2=C(31,43,62), BLUE=C(69,139,255), WHITE=C(239,244,252), MUTED=C(151,165,184), GREEN=C(76,208,145), RED=C(255,107,107), GOLD=C(255,198,89);
enum class Screen { Home, Pair, Play, Controller, Touchpad, Settings };
Screen screen=Screen::Home;
Profile profile;
Settings settings;
Network* net=nullptr;
vita2d_pgf* font=nullptr;
SceUID net_mem=-1;
bool net_initialized=false, running=true;
bool enter_play_when_connected=false;
bool play_exit_touch_active=false;
constexpr int SETTINGS_COUNT=30;
bool pair_editing=false;
int char_pos=0;
std::string pairing_hint="Choose a field with the D-pad and press X to edit.";
std::array<std::chrono::steady_clock::time_point,3> click_until{};
int ui_touch_id=-1;
SceTouchPanelInfo back_info{};
std::string edit_host,edit_port,edit_code,edit_name;
int pair_field=0,menu_index=0,setting_index=0;
uint32_t previous_buttons=0;
using Clock=std::chrono::steady_clock;
Clock::time_point tap_release{};
std::uint64_t monotonic_milliseconds() {
 return static_cast<std::uint64_t>(
     std::chrono::duration_cast<std::chrono::milliseconds>(
         Clock::now().time_since_epoch()).count());
}


TouchTracker front_tracker,back_tracker;
std::array<uint8_t,SCE_TOUCH_MAX_REPORT> previous_touch_ids{};
std::array<bool,SCE_TOUCH_MAX_REPORT> previous_touch_valid{};



void text(int x,int y,unsigned color,float scale,const char* fmt,...) {
 char b[512]; va_list args; va_start(args,fmt); std::vsnprintf(b,sizeof(b),fmt,args); va_end(args);
 if(font) vita2d_pgf_draw_text(font,x,y,color,scale*1.05f,b);
}
void box(float x,float y,float w,float h,unsigned color){vita2d_draw_rectangle(x,y,w,h,color);}
void label(const char* s,int x,int y,unsigned color=MUTED,float scale=0.78f){text(x,y,color,scale,"%s",s);}
std::string link_label(const LinkStatus& s){
 switch(s.state){case LinkState::Connected:return "CONNECTED";case LinkState::Pairing:return "PAIRING";case LinkState::Connecting:return "CONNECTING";case LinkState::Reconnecting:return "RECONNECTING";case LinkState::NeedsPair:return "PAIR AGAIN";case LinkState::Error:return "ERROR";default:return "OFFLINE";}
}
unsigned link_color(const LinkStatus& s){return s.state==LinkState::Connected?GREEN:(s.state==LinkState::Error||s.state==LinkState::NeedsPair?RED:GOLD);}
bool pressed(uint32_t now,uint32_t bit){return (now&bit)&&!(previous_buttons&bit);}
void begin_frame(){vita2d_start_drawing();vita2d_clear_screen();}
void end_frame(){vita2d_end_drawing();vita2d_swap_buffers();}
void header(const char* page) {
 box(0,0,960,64,C(18,25,38));
 text(32,43,WHITE,1.10f,"VPadConnect");
 label(page,260,42,BLUE,0.90f);
 box(0,62,960,2,BLUE);
}
void footer(const char* s){box(0,508,960,36,C(18,25,38));label(s,28,532,MUTED,0.66f);}

std::string* pair_value(int field) {
 static std::string* fields[] = {&edit_host, &edit_port, &edit_code, &edit_name};
 return fields[std::clamp(field,0,3)];
}
size_t pair_limit(int field) {
 static const size_t limits[] = {63,5,6,64};
 return limits[std::clamp(field,0,3)];
}
const char* pair_characters(int field) {
 static const char digits[]="0123456789";
 static const char host_chars[]="0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz.-:";
 static const char name_chars[]="0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz.-_ ";
 if(field==1||field==2)return digits;
 if(field==3)return name_chars;
 return host_chars;
}
void draw_home(const LinkStatus& ls) {
 header("VITA EDITION");
 box(30,76,900,116,PANEL);
 text(56,116,WHITE,1.08f,"VPadConnect Vita v%s",VPADCONNECT_VERSION);
 label("Native Vita controller and touch-mouse companion for Windows.",56,151,MUTED,0.73f);
 box(708,95,198,52,PANEL2);
 box(726,116,12,12,link_color(ls));
 text(750,128,link_color(ls),0.72f,"%s",link_label(ls).c_str());
 box(30,204,900,72,PANEL2);
 text(52,233,WHITE,0.74f,"%.38s",profile.host.empty()?"No PC paired":profile.host.c_str());
 text(52,258,MUTED,0.64f,"Web Companion port %d",profile.port);
 text(470,244,MUTED,0.68f,"%.54s",ls.message.c_str());
 const char* items[]={"Pair with a PC","Controller diagnostics","Immersive touchpad","Settings and mappings",
                      profile.token.empty()?"Play Mode (pair first)":"Resume Play Mode"};
 const char* details[]={"Securely pair with your Windows PC","Inspect buttons, sticks and rear triggers","Use the front panel as a precision mouse","Customize controls and connection behavior",
                        "Return to gameplay after changing settings"};
 for(int i=0;i<5;i++){
  const int y=282+i*43;const bool selected=menu_index==i;
  box(30,y,900,39,selected?PANEL2:PANEL);
  if(selected)box(30,y,5,39,BLUE);
  text(54,y+18,selected?BLUE:MUTED,0.58f,"0%d",i+1);
  text(92,y+18,WHITE,0.75f,"%s",items[i]);
  text(92,y+34,MUTED,0.53f,"%s",details[i]);
  if(selected)text(886,y+26,GOLD,0.62f,"X");
 }
 footer("D-pad: navigate     X: open     Start: exit");
}
void draw_pair() {
 header("SECURE PAIRING");
 text(34,88,WHITE,0.80f,"Connect this Vita to your Windows VPadConnect PC.");
 label(pair_editing
       ?"Editing the selected field: choose a character, then press X to add it."
       :"Choose a field with D-pad Up/Down, then press X to edit it.",34,111,MUTED,0.66f);
 const std::string values[]={edit_host,edit_port,edit_code,edit_name};
 const char* names[]={"PC address / LAN IP","Port","Six-digit pairing code","Device name"};
 const char* hints[]={"Example: 192.168.1.20","Default: 8765","Shown in PC Web Companion","Optional device label"};
 for(int i=0;i<4;i++){
  const int y=132+i*53;const bool selected=pair_field==i;
  box(34,y,892,45,selected?PANEL2:PANEL);
  if(selected)box(34,y,5,45,pair_editing?GREEN:BLUE);
  text(54,y+17,selected?BLUE:MUTED,0.58f,"%s",names[i]);
  text(54,y+37,WHITE,0.72f,"%s",values[i].empty()?hints[i]:values[i].c_str());
  if(selected)text(884,y+29,pair_editing?GREEN:GOLD,0.58f,pair_editing?"EDIT":"X");
 }
 box(34,356,892,62,PANEL);
 if(pair_editing){
  const char* chars=pair_characters(pair_field);
  const int count=static_cast<int>(std::strlen(chars));
  for(int offset=-4;offset<=4;offset++){
   const int index=(char_pos+count+offset)%count;
   const char ch=chars[index];
   const int x=54+(offset+4)*50;
   box(x,365,44,34,offset==0?BLUE:PANEL2);
   if(ch==' ')text(x+10,388,offset==0?WHITE:MUTED,0.63f,"SP");
   else text(x+14,389,offset==0?WHITE:MUTED,0.78f,"%c",ch);
  }
  text(520,379,BLUE,0.61f,"Character %d / %d",char_pos+1,count);
  label("X: add   Square: erase   Triangle: clear",520,398,MUTED,0.51f);
  label("Circle: finish editing",520,414,MUTED,0.51f);
 }else{
  text(54,381,BLUE,0.68f,"Press X to open the character selector for this field.");
  label("D-pad Up/Down: choose field   |   Start: pair",54,404,MUTED,0.57f);
  label("Use Circle to return to the previous screen.",54,416,MUTED,0.50f);
 }
 LinkStatus ls=net?net->status():LinkStatus{};
 box(34,429,892,54,PANEL2);
 text(54,452,link_color(ls),0.61f,"%s",link_label(ls).c_str());
 text(210,452,WHITE,0.58f,"%s",ls.message.c_str());
 label(pairing_hint.c_str(),54,475,GOLD,0.50f);
 if(!profile.fingerprint.empty())text(38,505,MUTED,0.45f,"Pinned PC identity: %.32s...",profile.fingerprint.c_str());
 footer(pair_editing
        ?"D-pad Up/Down: character   X: add   Square: erase   Triangle: clear"
        :"D-pad Up/Down: field   X: edit   Start: pair   Circle: back");
}
const char* xbox_names[]={"A","B","X","Y","LB","RB","BACK","START","GUIDE","L3","R3","DPAD UP","DPAD DOWN","DPAD LEFT","DPAD RIGHT"};
void draw_controller(const State& s,const LinkStatus& ls) {
 header("CONTROLLER DIAGNOSTICS");
 box(28,78,430,344,PANEL);text(50,108,WHITE,0.82f,"Xbox 360 output");
 for(int i=0;i<15;i++){int col=i/8,row=i%8;int x=50+col*196,y=144+row*31;box(x,y-18,12,12,s.buttons[i]?GREEN:PANEL2);text(x+24,y,WHITE,0.65f,"%s",xbox_names[i]);}
 text(50,392,s.l2?GREEN:MUTED,0.68f,"L2 %03u",s.l2);text(170,392,s.r2?GREEN:MUTED,0.68f,"R2 %03u",s.r2);
 box(478,78,454,344,PANEL);
 const int sx[]={590,790},sy[]={210,355};const uint8_t axes[][2]={{s.lx,s.ly},{s.rx,s.ry}};
 for(int k=0;k<2;k++){box(sx[k]-75,sy[k]-75,150,150,PANEL2);box(sx[k]-1,sy[k]-75,2,150,C(70,83,103));box(sx[k]-75,sy[k]-1,150,2,C(70,83,103));int px=sx[k]-60+axes[k][0]*120/255,py=sy[k]-60+axes[k][1]*120/255;box(px-6,py-6,12,12,BLUE);text(sx[k]-28,sy[k]+100,WHITE,0.66f,"%s stick",k?"Right":"Left");}
 text(50,459,link_color(ls),0.70f,"Rear L2/R2 send analog position or binary shooting input.");
 text(50,484,MUTED,0.64f,"Configure each trigger independently in Settings.");
 footer("Circle: back     Hold Select+Start+L+R: quit");
}
int visible_top(){return (setting_index/10)*10;}
const char* trigger_mode_names[]={"ANALOG","SHOOTING"};
const char* rear_names[]={"L2","R2","GUIDE","L3","R3","OFF"};
const char* mapping_names[]={"A","B","X","Y","LB","RB","BACK","START","GUIDE","L3","R3","UP","DOWN","LEFT","RIGHT"};
const char* physical_names[]={"Cross","Circle","Square","Triangle","L","R","Select","Start","Up","Down","Left","Right"};
void draw_settings() {
 header("SETTINGS & MAPPINGS");int top=visible_top();
 for(int row=top;row<std::min(SETTINGS_COUNT,top+10);row++){
  int y=84+(row-top)*42;box(30,y,900,36,row==setting_index?PANEL2:PANEL);
  if(row==0)text(48,y+25,WHITE,0.72f,"Stick deadzone: %u",settings.deadzone);
  else if(row==1)text(48,y+25,WHITE,0.72f,"Stick sensitivity: %.1fx",settings.stick_sensitivity);
  else if(row==2)text(48,y+25,WHITE,0.72f,"Touch sensitivity: %.1fx",settings.touch_sensitivity);
  else if(row==3)text(48,y+25,WHITE,0.72f,"Scroll speed: %.1fx",settings.scroll_sensitivity);
  else if(row>=4&&row<=7){const char* a[]={"Invert left X","Invert left Y","Invert right X","Invert right Y"};bool v[]={settings.invert_lx,settings.invert_ly,settings.invert_rx,settings.invert_ry};text(48,y+25,WHITE,0.72f,"%s: %s",a[row-4],v[row-4]?"Yes":"No");}
  else if(row==8)text(48,y+25,WHITE,0.72f,"Rear left zone: %s",rear_names[std::min<int>(5,settings.rear_left_action)]);
  else if(row==9)text(48,y+25,WHITE,0.72f,"Rear right zone: %s",rear_names[std::min<int>(5,settings.rear_right_action)]);
  else if(row==10)text(48,y+25,WHITE,0.72f,"Rear touch split: %u%%",settings.rear_split);
  else if(row==11)text(48,y+25,WHITE,0.72f,"L2 trigger mode: %s",trigger_mode_names[std::min<int>(1,settings.l2_mode)]);
  else if(row==12)text(48,y+25,WHITE,0.72f,"R2 trigger mode: %s",trigger_mode_names[std::min<int>(1,settings.r2_mode)]);
  else if(row>=13&&row<25){int i=row-13;text(48,y+25,WHITE,0.69f,"%s maps to %s",physical_names[i],mapping_names[settings.button_map[i]]);}
  else if(row==25)text(48,y+25,WHITE,0.72f,"Automatic reconnect: %s",profile.auto_reconnect?"On":"Off");
  else if(row==26)text(48,y+25,WHITE,0.72f,"Rear touch mouse: %s",settings.rear_mouse_mode?"On":"Off");
  else if(row==27)text(48,y+25,WHITE,0.72f,"Tap to click: %s",settings.tap_to_click?"On":"Off");
  else if(row==28)text(48,y+25,RED,0.72f,"Disconnect from PC and release all controls");
  else text(48,y+25,GOLD,0.72f,"Reset controller and touch settings");
 }
 text(42,505,MUTED,0.62f,"D-pad: choose/change     X: toggle     L/R: adjust     Square: default map");
 footer("Circle: back");
}
void draw_play(const LinkStatus& ls) {
 header("PLAY MODE");
 box(28,82,904,346,PANEL);
 text(58,124,WHITE,1.08f,"Controller + Touch Mouse");
 text(58,154,link_color(ls),0.76f,"%s",link_label(ls).c_str());
 text(58,184,MUTED,0.68f,"Your physical buttons and both sticks are forwarded to the PC.");
 box(58,210,390,90,PANEL2);
 text(82,242,BLUE,0.82f,"FRONT TOUCH");
 text(82,269,WHITE,0.68f,"Move mouse  |  Tap for left click");
  label("Double tap: double-click   Double tap + hold: drag   Two fingers: scroll",82,284,MUTED,0.48f);
 box(470,210,420,90,PANEL2);
 text(494,242,GREEN,0.82f,"VITA CONTROLS");
 text(494,269,WHITE,0.68f,"Buttons + D-pad + L/R + both analog sticks");
 box(58,310,832,76,PANEL2);
 text(82,342,GOLD,0.82f,"REAR TOUCHPAD");
 text(82,370,WHITE,0.68f,"L2 / R2 use analog position or full-strength shooting mode");
 box(868,72,64,52,RED);
 text(891,108,WHITE,1.04f,"X");
 label("Touch X to leave Play Mode",58,410,MUTED,0.56f);
 footer("Exit: hold Select + R (R1) + right rear touch (R2)   |   Circle remains a game button");
}
void draw_touchpad(const LinkStatus& ls) {
 header("TOUCHPAD");box(18,69,924,428,C(20,28,42));
 text(36,95,WHITE,0.76f,settings.rear_mouse_mode?"Front and rear touch move the mouse.":"Front touch moves the mouse; rear touch controls its assigned buttons.");
 label("One finger: move / tap     Two fingers: scroll / right-click     Double tap + hold: drag",36,115,MUTED,0.49f);
 box(36,130,888,283,C(15,22,34));
 for(int i=0;i<5;i++)box(36+i*222,130,1,283,C(35,47,66));
 for(int i=1;i<5;i++)box(36,130+i*56,888,1,C(35,47,66));
 text(52,158,BLUE,0.7f,"Mouse surface");
 box(36,422,888,58,PANEL2);
 text(61,458,WHITE,0.72f,"LEFT CLICK");text(310,458,WHITE,0.72f,"RIGHT CLICK");text(560,458,WHITE,0.72f,"MIDDLE");text(803,458,GOLD,0.72f,"EXIT");
 text(40,493,link_color(ls),0.58f,"%s   %s",link_label(ls).c_str(),ls.message.c_str());
 footer("X: hold left click     Circle: right click     Square: middle click     Triangle: leave");
}
void draw(const State& state) {
 LinkStatus ls=net?net->status():LinkStatus{};begin_frame();
 switch(screen){case Screen::Home:draw_home(ls);break;case Screen::Pair:draw_pair();break;case Screen::Play:draw_play(ls);break;case Screen::Controller:draw_controller(state,ls);break;case Screen::Touchpad:draw_touchpad(ls);break;case Screen::Settings:draw_settings();break;}
 end_frame();
}
void update_pairing() {
 if(edit_host.empty()||edit_code.size()!=6||
    !std::all_of(edit_code.begin(),edit_code.end(),[](unsigned char c){return std::isdigit(c);})) {
  pairing_hint="Enter a PC address and exactly six numeric pairing-code digits.";
  return;
 }
 int port=std::atoi(edit_port.c_str());
 if(port<1||port>65535){pairing_hint="Port must be between 1 and 65535.";return;}
 profile.host=edit_host;profile.port=port;profile.code=edit_code;
 if(!edit_name.empty())profile.device_name=edit_name;
 profile.token.clear();profile.fingerprint.clear();save_profile(profile);enter_play_when_connected=true;net->pair(profile);
 pairing_hint="Checking the PC certificate and pairing code...";
}
void adjust_setting(uint32_t pad) {
 bool changed=false;
 int dir=(pressed(pad,SCE_CTRL_RIGHT)||pressed(pad,SCE_CTRL_RTRIGGER))?1:((pressed(pad,SCE_CTRL_LEFT)||pressed(pad,SCE_CTRL_LTRIGGER))?-1:0);
 if(setting_index==0&&dir){settings.deadzone=static_cast<uint8_t>(std::clamp<int>(settings.deadzone+dir,0,63));changed=true;}
 else if(setting_index==1&&dir){settings.stick_sensitivity=std::clamp(settings.stick_sensitivity+dir*0.1f,0.25f,2.0f);changed=true;}
 else if(setting_index==2&&dir){settings.touch_sensitivity=std::clamp(settings.touch_sensitivity+dir*0.1f,0.25f,3.0f);changed=true;}
 else if(setting_index==3&&dir){settings.scroll_sensitivity=std::clamp(settings.scroll_sensitivity+dir*0.5f,1.0f,10.0f);changed=true;}
 else if(setting_index>=4&&setting_index<=7&&pressed(pad,SCE_CTRL_CROSS)){bool* v[]={&settings.invert_lx,&settings.invert_ly,&settings.invert_rx,&settings.invert_ry};*v[setting_index-4]=!*v[setting_index-4];changed=true;}
 else if(setting_index==8&&dir){settings.rear_left_action=static_cast<uint8_t>((settings.rear_left_action+6+dir)%6);changed=true;}
 else if(setting_index==9&&dir){settings.rear_right_action=static_cast<uint8_t>((settings.rear_right_action+6+dir)%6);changed=true;}
 else if(setting_index==10&&dir){settings.rear_split=static_cast<uint8_t>(std::clamp<int>(settings.rear_split+dir*2,30,70));changed=true;}
 else if(setting_index==11&&(dir||pressed(pad,SCE_CTRL_CROSS))){settings.l2_mode=static_cast<uint8_t>(1-settings.l2_mode);changed=true;}
 else if(setting_index==12&&(dir||pressed(pad,SCE_CTRL_CROSS))){settings.r2_mode=static_cast<uint8_t>(1-settings.r2_mode);changed=true;}
 else if(setting_index>=13&&setting_index<25&&dir){int i=setting_index-13;settings.button_map[i]=static_cast<uint8_t>((settings.button_map[i]+15+dir)%15);changed=true;}
 else if(setting_index==25&&pressed(pad,SCE_CTRL_CROSS)){profile.auto_reconnect=!profile.auto_reconnect;net->set_auto_reconnect(profile.auto_reconnect);changed=true;}
 else if(setting_index==26&&pressed(pad,SCE_CTRL_CROSS)){settings.rear_mouse_mode=!settings.rear_mouse_mode;back_tracker.reset();changed=true;}
 else if(setting_index==27&&pressed(pad,SCE_CTRL_CROSS)){settings.tap_to_click=!settings.tap_to_click;changed=true;}
 else if(setting_index==28&&pressed(pad,SCE_CTRL_CROSS)){net->disconnect();profile.token.clear();profile.fingerprint.clear();changed=true;}
 else if(setting_index==29&&pressed(pad,SCE_CTRL_CROSS)){settings=Settings{};changed=true;}
 if(pressed(pad,SCE_CTRL_SQUARE)&&setting_index>=13&&setting_index<25){int i=setting_index-13;const uint8_t defaults[]={0,1,2,3,4,5,6,7,11,12,13,14};settings.button_map[i]=defaults[i];changed=true;}
 if(changed){profile.settings=settings;save_profile(profile);}
}
void open_home_item() {
 if(menu_index==4&&net&&net->status().state==LinkState::Connected) {
  screen=Screen::Play;play_exit_touch_active=false;ui_touch_id=-1;front_tracker.reset();back_tracker.reset();
  return;
 }
 if(menu_index==1)screen=Screen::Controller;
 else if(menu_index==2)screen=Screen::Touchpad;
 else if(menu_index==3)screen=Screen::Settings;
 else screen=Screen::Pair;
 if(screen==Screen::Pair) {
  edit_host=profile.host;edit_port=std::to_string(profile.port);
  edit_code=profile.code;edit_name=profile.device_name;
  pair_editing=false;char_pos=0;
 }
}
void process_ui(uint32_t pad,const SceTouchData& front,RawInput& raw) {
 if(screen==Screen::Play) {
  bool exit_touch=false;
  for(unsigned i=0;i<std::min<unsigned>(front.reportNum,SCE_TOUCH_MAX_REPORT);i++) {
   const int touch_x=front.report[i].x*960/1920;
   const int touch_y=front.report[i].y*544/1088;
   if(touch_x>=860&&touch_y>=68&&touch_y<=128)exit_touch=true;
  }
  if(exit_touch&&!play_exit_touch_active) {
   screen=Screen::Home;menu_index=4;
   raw=RawInput{};
   ui_touch_id=-1;front_tracker.reset();back_tracker.reset();
  }
  play_exit_touch_active=exit_touch;
  const uint32_t exit_buttons=SCE_CTRL_SELECT|SCE_CTRL_RTRIGGER;
  if((pad&exit_buttons)==exit_buttons&&raw.rear_right) {
   screen=Screen::Home;menu_index=4;
   raw=RawInput{};
   ui_touch_id=-1;front_tracker.reset();back_tracker.reset();
   play_exit_touch_active=false;
  }
  return;
 }
 if(screen!=Screen::Touchpad) {
  int touch_id=front.reportNum?front.report[0].id:-1;
  if(touch_id<0)ui_touch_id=-1;
  else if(touch_id!=ui_touch_id) {
   ui_touch_id=touch_id;
   int y=front.report[0].y*544/1088;
   if(screen==Screen::Home&&y>=282&&y<496){
    menu_index=std::clamp((y-282)/43,0,4);
    open_home_item();
   }
   else if(screen==Screen::Pair&&y>=132&&y<344){
    pair_field=std::clamp((y-132)/53,0,3);
    pair_editing=false;char_pos=0;
    pairing_hint="Field selected. Press X to edit.";
   }
   else if(screen==Screen::Pair&&y>=448)update_pairing();
   else if(screen==Screen::Settings&&y>=84&&y<504)setting_index=std::clamp(visible_top()+(y-84)/42,0,SETTINGS_COUNT-1);
  }
 } else ui_touch_id=-1;
 if(pressed(pad,SCE_CTRL_START)&&screen==Screen::Home){running=false;return;}
 if(pressed(pad,SCE_CTRL_CIRCLE)){
  if(screen==Screen::Pair&&pair_editing){
   pair_editing=false;
   pairing_hint="Editing finished. Select another field or press Start to pair.";
   return;
  }
  screen=Screen::Home;ui_touch_id=-1;front_tracker.reset();previous_touch_valid.fill(false);
  pair_editing=false;
  return;
 }
 if(screen==Screen::Home) {
  if(pressed(pad,SCE_CTRL_DOWN))menu_index=(menu_index+1)%5;
  if(pressed(pad,SCE_CTRL_UP))menu_index=(menu_index+4)%5;
  if(pressed(pad,SCE_CTRL_CROSS))open_home_item();
 } else if(screen==Screen::Pair) {
  if(pair_editing){
   const char* chars=pair_characters(pair_field);
   const int count=static_cast<int>(std::strlen(chars));
   if(pressed(pad,SCE_CTRL_UP)||pressed(pad,SCE_CTRL_LEFT))
    char_pos=(char_pos+count-1)%count;
   if(pressed(pad,SCE_CTRL_DOWN)||pressed(pad,SCE_CTRL_RIGHT))
    char_pos=(char_pos+1)%count;
   if(pressed(pad,SCE_CTRL_CROSS)){
    std::string* value=pair_value(pair_field);
    if(value->size()<pair_limit(pair_field))value->push_back(chars[char_pos]);
    else pairing_hint="This field has reached its character limit.";
   }
   if(pressed(pad,SCE_CTRL_SQUARE)){
    std::string* value=pair_value(pair_field);
    if(!value->empty())value->pop_back();
   }
   if(pressed(pad,SCE_CTRL_TRIANGLE))pair_value(pair_field)->clear();
  }else{
   if(pressed(pad,SCE_CTRL_LTRIGGER)||pressed(pad,SCE_CTRL_LEFT)||pressed(pad,SCE_CTRL_UP))
    pair_field=(pair_field+3)%4;
   if(pressed(pad,SCE_CTRL_RTRIGGER)||pressed(pad,SCE_CTRL_RIGHT)||pressed(pad,SCE_CTRL_DOWN))
    pair_field=(pair_field+1)%4;
   if(pressed(pad,SCE_CTRL_CROSS)){
    pair_editing=true;char_pos=0;
    pairing_hint="Editing field. X adds the selected character.";
   }
  }
  if(pressed(pad,SCE_CTRL_START))update_pairing();
 } else if(screen==Screen::Settings) {
  if(pressed(pad,SCE_CTRL_DOWN))setting_index=(setting_index+1)%SETTINGS_COUNT;
  if(pressed(pad,SCE_CTRL_UP))setting_index=(setting_index+SETTINGS_COUNT-1)%SETTINGS_COUNT;
  adjust_setting(pad);
 } else if(screen==Screen::Touchpad&&pressed(pad,SCE_CTRL_TRIANGLE))screen=Screen::Home;
}
void process_touchpad(const SceTouchData& td,const SceCtrlData& pad,vpad::RawInput& raw) {
 auto now=Clock::now();int n=std::min<int>(td.reportNum,SCE_TOUCH_MAX_REPORT);
 std::array<TouchPoint,SCE_TOUCH_MAX_REPORT> surface{};size_t surface_count=0;bool control_touch=false;
 for(int i=0;i<n;i++) {
  const auto& p=td.report[i];
  if(p.y>=844) {
   control_touch=true;bool is_new=true;
   for(size_t j=0;j<previous_touch_ids.size();j++)if(previous_touch_valid[j]&&previous_touch_ids[j]==p.id)is_new=false;
   if(is_new) {
    if(p.x>=1600)screen=Screen::Home;
    else click_until[p.x<550?0:(p.x<1080?1:2)]=now+std::chrono::milliseconds(130);
   }
  } else surface[surface_count++]={p.id,p.x,p.y};
 }
 if(control_touch)front_tracker.reset();
 else {
  TouchUpdate touch=front_tracker.update(surface.data(),surface_count,settings.touch_sensitivity*0.5f,monotonic_milliseconds(),true,settings.scroll_sensitivity);
  raw.mouse_dx=touch.dx;raw.mouse_dy=touch.dy;raw.scroll=touch.scroll;
  if(settings.tap_to_click)raw.mouse_left=raw.mouse_left||touch.click;
  raw.mouse_right=raw.mouse_right||touch.right_click;
 }
 previous_touch_valid.fill(false);
 for(int i=0;i<n;i++){previous_touch_ids[i]=td.report[i].id;previous_touch_valid[i]=true;}
 raw.mouse_left=raw.mouse_left||Clock::now()<click_until[0]||(pad.buttons&SCE_CTRL_CROSS);
 raw.mouse_right=raw.mouse_right||Clock::now()<click_until[1]||(pad.buttons&SCE_CTRL_CIRCLE);
 raw.mouse_middle=raw.mouse_middle||Clock::now()<click_until[2]||(pad.buttons&SCE_CTRL_SQUARE);
}
void process_play_touch(const SceTouchData& td,RawInput& raw) {
 std::array<TouchPoint,SCE_TOUCH_MAX_REPORT> points{};
 size_t count=0;
 for(unsigned i=0;i<std::min<unsigned>(td.reportNum,SCE_TOUCH_MAX_REPORT);i++) {
  const auto& p=td.report[i];
  const int x=p.x*960/1920;
  const int y=p.y*544/1088;
  // The upper-right X control is reserved for touch-to-exit, not mouse motion.
  if(x>=860&&y>=68&&y<=128)continue;
  points[count++]={p.id,p.x,p.y};
 }
 const TouchUpdate touch=front_tracker.update(points.data(),count,settings.touch_sensitivity*0.5f,monotonic_milliseconds(),true,settings.scroll_sensitivity);
 raw.mouse_dx=std::clamp(raw.mouse_dx+touch.dx,-2048,2048);
 raw.mouse_dy=std::clamp(raw.mouse_dy+touch.dy,-2048,2048);
 raw.scroll=std::clamp(raw.scroll+touch.scroll,-20,20);
 if(settings.tap_to_click)raw.mouse_left=raw.mouse_left||touch.click;
 raw.mouse_right=raw.mouse_right||touch.right_click;
}
void poll_input(SceCtrlData& pad,SceTouchData& front,SceTouchData& back,RawInput& raw) {
 sceCtrlPeekBufferPositive(0,&pad,1);sceTouchPeek(SCE_TOUCH_PORT_FRONT,&front,1);sceTouchPeek(SCE_TOUCH_PORT_BACK,&back,1);
 uint32_t b=pad.buttons;
 raw.cross=b&SCE_CTRL_CROSS;raw.circle=b&SCE_CTRL_CIRCLE;raw.square=b&SCE_CTRL_SQUARE;raw.triangle=b&SCE_CTRL_TRIANGLE;
 raw.up=b&SCE_CTRL_UP;raw.down=b&SCE_CTRL_DOWN;raw.left=b&SCE_CTRL_LEFT;raw.right=b&SCE_CTRL_RIGHT;
 raw.l=b&SCE_CTRL_LTRIGGER;raw.r=b&SCE_CTRL_RTRIGGER;raw.start=b&SCE_CTRL_START;raw.select=b&SCE_CTRL_SELECT;
 raw.lx=pad.lx;raw.ly=pad.ly;raw.rx=pad.rx;raw.ry=pad.ry;
 const int split=back_info.minAaX+(back_info.maxAaX-back_info.minAaX)*settings.rear_split/100;
 for(unsigned i=0;i<std::min<unsigned>(back.reportNum,SCE_TOUCH_MAX_REPORT);i++) {
  const auto& point=back.report[i];
  const uint8_t value=rear_touch_value_from_y(point.y,back_info.minAaY,back_info.maxAaY);
  if(point.x<split) {
   raw.rear_left=true;
   raw.rear_left_value=std::max(raw.rear_left_value,value);
  } else {
   raw.rear_right=true;
   raw.rear_right_value=std::max(raw.rear_right_value,value);
  }
 }
 if(settings.rear_mouse_mode) {
  std::array<TouchPoint,SCE_TOUCH_MAX_REPORT> points{};
  const size_t count=std::min<unsigned>(back.reportNum,SCE_TOUCH_MAX_REPORT);
  for(size_t i=0;i<count;i++)points[i]={back.report[i].id,back.report[i].x,back.report[i].y};
  const TouchUpdate motion=back_tracker.update(points.data(),count,settings.touch_sensitivity*0.5f,monotonic_milliseconds(),false,settings.scroll_sensitivity);
  raw.mouse_dx=std::clamp(raw.mouse_dx+motion.dx,-2048,2048);
  raw.mouse_dy=std::clamp(raw.mouse_dy+motion.dy,-2048,2048);
  raw.scroll=std::clamp(raw.scroll+motion.scroll,-20,20);
 } else back_tracker.reset();
}
void init_network() {
 sceSysmoduleLoadModule(SCE_SYSMODULE_NET);
 SceNetInitParam p{};p.size=8*1024*1024;p.flags=0;
 net_mem=sceKernelAllocMemBlock("VPadConnectNet",SCE_KERNEL_MEMBLOCK_TYPE_USER_RW,p.size,nullptr);
 if(net_mem>=0){sceKernelGetMemBlockBase(net_mem,&p.memory);if(sceNetInit(&p)>=0){net_initialized=true;sceNetCtlInit();}}
}
void shutdown_network() {
 if(net){net->stop();delete net;net=nullptr;}
 if(net_initialized){sceNetCtlTerm();sceNetTerm();}
 if(net_mem>=0)sceKernelFreeMemBlock(net_mem);
 sceSysmoduleUnloadModule(SCE_SYSMODULE_NET);
}
}
int main() {
 if(!vpad::pthread_startup_self_test()) {
  sceKernelExitProcess(-1);
  return -1;
 }

 sceCtrlSetSamplingMode(SCE_CTRL_MODE_ANALOG);
 sceTouchSetSamplingState(SCE_TOUCH_PORT_FRONT,SCE_TOUCH_SAMPLING_STATE_START);
 sceTouchSetSamplingState(SCE_TOUCH_PORT_BACK,SCE_TOUCH_SAMPLING_STATE_START);
 sceTouchEnableTouchForce(SCE_TOUCH_PORT_FRONT);sceTouchEnableTouchForce(SCE_TOUCH_PORT_BACK);
 sceTouchGetPanelInfo(SCE_TOUCH_PORT_BACK,&back_info);
 init_network();
 OPENSSL_init_ssl(0,nullptr);
 profile=load_profile();settings=profile.settings;save_profile(profile);
 vita2d_init();font=vita2d_load_default_pgf();
 net=new Network(profile);net->start();
 enter_play_when_connected=!profile.token.empty();
 SceCtrlData pad{};SceTouchData front{},back{};
 while(running) {
  RawInput raw{};poll_input(pad,front,back,raw);
  const uint32_t buttons=pad.buttons;
  process_ui(buttons,front,raw);
  if(screen==Screen::Play)process_play_touch(front,raw);
  else if(screen==Screen::Touchpad)process_touchpad(front,pad,raw);
  State state=map_input(raw,settings);
  if(net) {
   net->set_input(state);
   Profile live=net->profile();
   if(live.token!=profile.token||live.fingerprint!=profile.fingerprint) {
    profile.token=live.token;profile.fingerprint=live.fingerprint;save_profile(profile);
   }
   if(enter_play_when_connected&&net->status().state==LinkState::Connected) {
    screen=Screen::Play;menu_index=4;play_exit_touch_active=false;
    enter_play_when_connected=false;
    pair_editing=false;ui_touch_id=-1;front_tracker.reset();back_tracker.reset();
   }
  }
  if(screen!=Screen::Play&&
     (buttons&(SCE_CTRL_SELECT|SCE_CTRL_START|SCE_CTRL_LTRIGGER|SCE_CTRL_RTRIGGER))==
     (SCE_CTRL_SELECT|SCE_CTRL_START|SCE_CTRL_LTRIGGER|SCE_CTRL_RTRIGGER))running=false;
  draw(state);
  previous_buttons=buttons;
  // Wait for the next display refresh instead of adding a second 16.7 ms limiter.
  sceDisplayWaitVblankStart();
 }
 save_profile(profile);shutdown_network();
 if(font) vita2d_free_pgf(font);
 vita2d_fini();
 return 0;
}
