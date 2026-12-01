#include "app_config.hpp"
#include "input_logic.hpp"
#include "network.hpp"
#include "pthread_runtime.hpp"
#include <psp2/ctrl.h>
#include <psp2/touch.h>
#include <psp2/ime_dialog.h>
#include <psp2/apputil.h>
#include <psp2/kernel/processmgr.h>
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
enum class Screen { Home, Pair, Controller, Touchpad, Settings };
Screen screen=Screen::Home;
Profile profile;
Settings settings;
Network* net=nullptr;
vita2d_pgf* font=nullptr;
SceUID net_mem=-1;
bool net_initialized=false, running=true;
bool app_util_initialized=false, ime_module_loaded=false;
bool ime_active=false, ime_just_closed=false;
int app_util_init_result=-1;
int common_dialog_config_result=-1;
int ime_module_load_result=-1;
int last_ime_init_result=0;
int ime_field=-1;
std::array<SceWChar16,SCE_IME_DIALOG_MAX_TEXT_LENGTH+1> ime_input{};
std::array<SceWChar16,SCE_IME_DIALOG_MAX_TEXT_LENGTH+1> ime_initial{};
std::string pairing_hint="Select a field and press X to open the Vita system keyboard.";
std::array<std::chrono::steady_clock::time_point,3> click_until{};
int ui_touch_id=-1;
SceTouchPanelInfo back_info{};
std::string edit_host,edit_port,edit_code,edit_name;
int pair_field=0,menu_index=0,setting_index=0;
uint32_t previous_buttons=0;
using Clock=std::chrono::steady_clock;
Clock::time_point tap_release{};


TouchTracker front_tracker,back_tracker;
std::array<uint8_t,SCE_TOUCH_MAX_REPORT> previous_touch_ids{};
std::array<bool,SCE_TOUCH_MAX_REPORT> previous_touch_valid{};



void text(int x,int y,unsigned color,float scale,const char* fmt,...) {
 char b[512]; va_list args; va_start(args,fmt); std::vsnprintf(b,sizeof(b),fmt,args); va_end(args);
 if(font) vita2d_pgf_draw_text(font,x,y,color,scale,b);
}
void box(float x,float y,float w,float h,unsigned color){vita2d_draw_rectangle(x,y,w,h,color);}
void label(const char* s,int x,int y,unsigned color=MUTED,float scale=0.78f){text(x,y,color,scale,"%s",s);}
std::string link_label(const LinkStatus& s){
 switch(s.state){case LinkState::Connected:return "CONNECTED";case LinkState::Pairing:return "PAIRING";case LinkState::Connecting:return "CONNECTING";case LinkState::Reconnecting:return "RECONNECTING";case LinkState::NeedsPair:return "PAIR AGAIN";case LinkState::Error:return "ERROR";default:return "OFFLINE";}
}
unsigned link_color(const LinkStatus& s){return s.state==LinkState::Connected?GREEN:(s.state==LinkState::Error||s.state==LinkState::NeedsPair?RED:GOLD);}
bool pressed(uint32_t now,uint32_t bit){return (now&bit)&&!(previous_buttons&bit);}
void begin_frame(){vita2d_start_drawing();vita2d_clear_screen();}
void end_frame(){
 vita2d_end_drawing();
 if(ime_active)vita2d_common_dialog_update();
 vita2d_swap_buffers();
}
void header(const char* page) {
 box(0,0,960,58,C(18,25,38)); text(32,38,WHITE,1.05f,"VPadConnect"); label(page,250,37,BLUE,0.86f);
 box(0,57,960,2,BLUE);
}
void footer(const char* s){box(0,512,960,32,C(18,25,38));label(s,28,534,MUTED,0.62f);}

std::string* pair_value(int field) {
 static std::string* fields[] = {&edit_host, &edit_port, &edit_code, &edit_name};
 return fields[std::clamp(field,0,3)];
}
size_t pair_limit(int field) {
 static const size_t limits[] = {63,5,6,64};
 return limits[std::clamp(field,0,3)];
}
void utf8_to_utf16(const std::string& source,SceWChar16* target,size_t capacity) {
 size_t out=0;
 for(size_t i=0;i<source.size() && out+1<capacity;) {
  const unsigned char c=static_cast<unsigned char>(source[i]);
  uint32_t cp=0;size_t width=1;
  if(c<0x80)cp=c;
  else if((c&0xE0)==0xC0&&i+1<source.size()){cp=((c&0x1F)<<6)|(static_cast<unsigned char>(source[i+1])&0x3F);width=2;}
  else if((c&0xF0)==0xE0&&i+2<source.size()){cp=((c&0x0F)<<12)|((static_cast<unsigned char>(source[i+1])&0x3F)<<6)|(static_cast<unsigned char>(source[i+2])&0x3F);width=3;}
  else if((c&0xF8)==0xF0&&i+3<source.size()){cp=((c&7)<<18)|((static_cast<unsigned char>(source[i+1])&0x3F)<<12)|((static_cast<unsigned char>(source[i+2])&0x3F)<<6)|(static_cast<unsigned char>(source[i+3])&0x3F);width=4;}
  else cp='?';
  i+=width;
  if(cp<=0xFFFF)target[out++]=static_cast<SceWChar16>(cp);
  else if(out+2<capacity){cp-=0x10000;target[out++]=static_cast<SceWChar16>(0xD800+(cp>>10));target[out++]=static_cast<SceWChar16>(0xDC00+(cp&0x3FF));}
 }
 target[out]=0;
}
std::string utf16_to_utf8(const SceWChar16* source) {
 std::string out;
 for(size_t i=0;source[i]&&i<SCE_IME_DIALOG_MAX_TEXT_LENGTH;++i) {
  uint32_t cp=source[i];
  if(cp>=0xD800&&cp<=0xDBFF&&source[i+1]>=0xDC00&&source[i+1]<=0xDFFF)
   cp=0x10000+((cp-0xD800)<<10)+(source[++i]-0xDC00);
  if(cp<0x80)out.push_back(static_cast<char>(cp));
  else if(cp<0x800){out.push_back(static_cast<char>(0xC0|(cp>>6)));out.push_back(static_cast<char>(0x80|(cp&0x3F)));}
  else if(cp<0x10000){out.push_back(static_cast<char>(0xE0|(cp>>12)));out.push_back(static_cast<char>(0x80|((cp>>6)&0x3F)));out.push_back(static_cast<char>(0x80|(cp&0x3F)));}
  else{out.push_back(static_cast<char>(0xF0|(cp>>18)));out.push_back(static_cast<char>(0x80|((cp>>12)&0x3F)));out.push_back(static_cast<char>(0x80|((cp>>6)&0x3F)));out.push_back(static_cast<char>(0x80|(cp&0x3F)));}
 }
 return out;
}
void open_pair_keyboard() {
 if(ime_active)return;
 if(!app_util_initialized||common_dialog_config_result<0||!ime_module_loaded) {
  char message[112];
  if(!app_util_initialized)
   std::snprintf(message,sizeof(message),"AppUtil init failed: 0x%08X",static_cast<unsigned>(app_util_init_result));
  else if(common_dialog_config_result<0)
   std::snprintf(message,sizeof(message),"Common Dialog config failed: 0x%08X",static_cast<unsigned>(common_dialog_config_result));
  else
   std::snprintf(message,sizeof(message),"IME module load failed: 0x%08X",static_cast<unsigned>(ime_module_load_result));
  pairing_hint=message;
  return;
 }

 static const SceWChar16 titles[4][24]={
  {'P','C',' ','a','d','d','r','e','s','s',0},{'P','o','r','t',0},
  {'P','a','i','r','i','n','g',' ','c','o','d','e',0},
  {'D','e','v','i','c','e',' ','n','a','m','e',0}
 };
 ime_input.fill(0);
 ime_initial.fill(0);
 utf8_to_utf16(*pair_value(pair_field),ime_initial.data(),ime_initial.size());

 SceImeDialogParam param{};
 sceImeDialogParamInit(&param);
 param.supportedLanguages=SCE_IME_LANGUAGE_ENGLISH;
 param.languagesForced=SCE_TRUE;
 // The official VitaSDK sample uses the default IME type, options and dialog
 // mode. Keep the same path for best compatibility with retail firmware.
 param.type=SCE_IME_TYPE_DEFAULT;
 param.option=0;
 param.dialogMode=SCE_IME_DIALOG_DIALOG_MODE_DEFAULT;
 param.textBoxMode=SCE_IME_DIALOG_TEXTBOX_MODE_DEFAULT;
 param.title=titles[pair_field];
 param.maxTextLength=static_cast<SceUInt32>(pair_limit(pair_field));
 param.initialText=ime_initial.data();
 param.inputTextBuffer=ime_input.data();

 last_ime_init_result=sceImeDialogInit(&param);
 if(last_ime_init_result>0) {
  ime_active=true;
  ime_field=pair_field;
  pairing_hint="Use the system keyboard and press Enter to save this field.";
 } else {
  char message[80];
  std::snprintf(message,sizeof(message),"IME init failed: 0x%08X",static_cast<unsigned>(last_ime_init_result));
  pairing_hint=message;
 }
}
void update_pair_keyboard() {
 if(!ime_active||sceImeDialogGetStatus()!=SCE_COMMON_DIALOG_STATUS_FINISHED)return;
 SceImeDialogResult result{};
 if(sceImeDialogGetResult(&result)>=0&&result.button==SCE_IME_DIALOG_BUTTON_ENTER){
  std::string value=utf16_to_utf8(ime_input.data());
  if(ime_field==1||ime_field==2)
   value.erase(std::remove_if(value.begin(),value.end(),[](unsigned char c){return !std::isdigit(c);}),value.end());
  *pair_value(ime_field)=value;
  pairing_hint="Field updated. Press X on another field or Start to pair.";
 }else pairing_hint="Input cancelled. Existing field value was kept.";
 sceImeDialogTerm();ime_active=false;ime_just_closed=true;ime_field=-1;
}
void draw_home(const LinkStatus& ls) {
 header("VITA EDITION");
 box(30,78,900,104,PANEL);
 text(56,116,WHITE,1.18f,"VPadConnect Vita");
 label("A native controller and touch companion for your Windows PC.",56,145,MUTED,0.66f);
 box(700,96,206,48,PANEL2);
 box(718,114,10,10,link_color(ls));
 text(740,123,link_color(ls),0.68f,"%s",link_label(ls).c_str());
 box(30,194,900,66,PANEL2);
 text(52,220,WHITE,0.68f,"%.38s",profile.host.empty()?"No PC paired":profile.host.c_str());
 text(52,244,MUTED,0.58f,"Web Companion port %d",profile.port);
 text(470,232,MUTED,0.62f,"%.54s",ls.message.c_str());
 const char* items[]={"Pair with a PC","Controller diagnostics","Immersive touchpad","Settings and mappings"};
 const char* details[]={"Securely pair with your Windows PC","Inspect buttons, sticks and rear triggers","Use the front panel as a precision mouse","Customize controls and connection behavior"};
 for(int i=0;i<4;i++){
  const int y=276+i*49;const bool selected=menu_index==i;
  box(30,y,900,42,selected?PANEL2:PANEL);
  if(selected)box(30,y,5,42,BLUE);
  text(54,y+19,selected?BLUE:MUTED,0.55f,"0%d",i+1);
  text(92,y+19,WHITE,0.72f,"%s",items[i]);
  text(92,y+35,MUTED,0.52f,"%s",details[i]);
  if(selected)text(886,y+27,GOLD,0.60f,"X");
 }
 footer("D-pad: navigate     X: open     Start: exit");
}
void draw_pair() {
 header("SECURE PAIRING");
 text(34,88,WHITE,0.80f,"Connect this Vita to your Windows VPadConnect PC.");
 label("Select a field and press X to open the built-in PS Vita keyboard.",34,111,MUTED,0.66f);
 const std::string values[]={edit_host,edit_port,edit_code,edit_name};
 const char* names[]={"PC address / LAN IP","Port","Six-digit pairing code","Device name"};
 const char* hints[]={"Example: 192.168.1.20","Default: 8765","Shown in PC Web Companion","Optional; shown in PC client list"};
 for(int i=0;i<4;i++){
  const int y=132+i*53;const bool selected=pair_field==i;
  box(34,y,892,45,selected?PANEL2:PANEL);
  if(selected)box(34,y,5,45,BLUE);
  text(54,y+17,selected?BLUE:MUTED,0.58f,"%s",names[i]);
  text(54,y+37,WHITE,0.72f,"%s",values[i].empty()?hints[i]:values[i].c_str());
  if(selected)text(884,y+29,GOLD,0.58f,"X");
 }
 box(34,356,892,62,PANEL);
 text(54,380,BLUE,0.66f,"X  Open system keyboard");
 label(pairing_hint.c_str(),54,403,MUTED,0.55f);
 LinkStatus ls=net?net->status():LinkStatus{};
 box(34,429,892,54,PANEL2);
 text(54,452,link_color(ls),0.61f,"%s",link_label(ls).c_str());
 text(210,452,WHITE,0.58f,"%s",ls.message.c_str());
 if(!profile.fingerprint.empty())text(38,505,MUTED,0.45f,"Pinned PC identity: %.32s...",profile.fingerprint.c_str());
 footer("D-pad / L-R: select field     X: keyboard     Start: pair");
}
const char* xbox_names[]={"A","B","X","Y","LB","RB","BACK","START","GUIDE","L3","R3","DPAD UP","DPAD DOWN","DPAD LEFT","DPAD RIGHT"};
void draw_controller(const State& s,const LinkStatus& ls) {
 header("CONTROLLER DIAGNOSTICS");
 box(28,78,430,344,PANEL);text(50,108,WHITE,0.82f,"Xbox 360 output");
 for(int i=0;i<15;i++){int col=i/8,row=i%8;int x=50+col*196,y=144+row*31;box(x,y-18,12,12,s.buttons[i]?GREEN:PANEL2);text(x+24,y,WHITE,0.65f,"%s",xbox_names[i]);}
 text(50,392,s.l2?GREEN:MUTED,0.68f,"L2 %s",s.l2?"ON":"off");text(170,392,s.r2?GREEN:MUTED,0.68f,"R2 %s",s.r2?"ON":"off");
 box(478,78,454,344,PANEL);
 const int sx[]={590,790},sy[]={210,355};const uint8_t axes[][2]={{s.lx,s.ly},{s.rx,s.ry}};
 for(int k=0;k<2;k++){box(sx[k]-75,sy[k]-75,150,150,PANEL2);box(sx[k]-1,sy[k]-75,2,150,C(70,83,103));box(sx[k]-75,sy[k]-1,150,2,C(70,83,103));int px=sx[k]-60+axes[k][0]*120/255,py=sy[k]-60+axes[k][1]*120/255;box(px-6,py-6,12,12,BLUE);text(sx[k]-28,sy[k]+100,WHITE,0.66f,"%s stick",k?"Right":"Left");}
 text(50,459,link_color(ls),0.65f,"L2/R2 are binary rear touch zones. Sticks and buttons update together.");
 text(50,484,MUTED,0.6f,"Back zone: L2 | Right zone: R2 by default. Change zones in Settings.");
 footer("Circle: back     Hold Select+Start+L+R: quit");
}
int visible_top(){return (setting_index/10)*10;}
const char* rear_names[]={"L2","R2","GUIDE","L3","R3","OFF"};
const char* mapping_names[]={"A","B","X","Y","LB","RB","BACK","START","GUIDE","L3","R3","UP","DOWN","LEFT","RIGHT"};
const char* physical_names[]={"Cross","Circle","Square","Triangle","L","R","Select","Start","Up","Down","Left","Right"};
void draw_settings() {
 header("SETTINGS & MAPPINGS");int top=visible_top();
 for(int row=top;row<std::min(27,top+10);row++){
  int y=86+(row-top)*40;box(30,y,900,34,row==setting_index?PANEL2:PANEL);
  if(row==0)text(48,y+24,WHITE,0.68f,"Stick deadzone: %u",settings.deadzone);
  else if(row==1)text(48,y+24,WHITE,0.68f,"Stick sensitivity: %.1fx",settings.stick_sensitivity);
  else if(row==2)text(48,y+24,WHITE,0.68f,"Touch sensitivity: %.1fx",settings.touch_sensitivity);
  else if(row>=3&&row<=6){const char* a[]={"Invert left X","Invert left Y","Invert right X","Invert right Y"};bool v[]={settings.invert_lx,settings.invert_ly,settings.invert_rx,settings.invert_ry};text(48,y+24,WHITE,0.68f,"%s: %s",a[row-3],v[row-3]?"Yes":"No");}
  else if(row==7)text(48,y+24,WHITE,0.68f,"Rear left zone: %s",rear_names[std::min<int>(5,settings.rear_left_action)]);
  else if(row==8)text(48,y+24,WHITE,0.68f,"Rear right zone: %s",rear_names[std::min<int>(5,settings.rear_right_action)]);
  else if(row==9)text(48,y+24,WHITE,0.68f,"Rear touch split: %u%%",settings.rear_split);
  else if(row>=10&&row<22){int i=row-10;text(48,y+24,WHITE,0.65f,"%s maps to %s",physical_names[i],mapping_names[settings.button_map[i]]);}
  else if(row==22)text(48,y+24,WHITE,0.68f,"Automatic reconnect: %s",profile.auto_reconnect?"On":"Off");
  else if(row==23)text(48,y+24,WHITE,0.68f,"Rear touch mouse: %s",settings.rear_mouse_mode?"On":"Off");
  else if(row==24)text(48,y+24,WHITE,0.68f,"Tap to click: %s",settings.tap_to_click?"On":"Off");
  else if(row==25)text(48,y+24,RED,0.68f,"Disconnect from PC and release all controls");
  else text(48,y+24,GOLD,0.68f,"Reset controller and touch settings");
 }
 text(42,505,MUTED,0.58f,"D-pad: choose/change     X: toggle     L/R: adjust     Square: default map");
 footer("Circle: back");
}
void draw_touchpad(const LinkStatus& ls) {
 header("TOUCHPAD");box(18,69,924,428,C(20,28,42));
 text(36,98,WHITE,0.85f,settings.rear_mouse_mode?"Front and rear touch move the mouse.":"Front touch moves the mouse; rear touch controls its assigned buttons.");
 box(36,116,888,297,C(15,22,34));
 for(int i=0;i<5;i++)box(36+i*222,116,1,297,C(35,47,66));
 for(int i=1;i<5;i++)box(36,116+i*59,888,1,C(35,47,66));
 text(52,145,BLUE,0.7f,"Mouse surface");
 box(36,422,888,58,PANEL2);
 text(61,458,WHITE,0.72f,"LEFT CLICK");text(310,458,WHITE,0.72f,"RIGHT CLICK");text(560,458,WHITE,0.72f,"MIDDLE");text(803,458,GOLD,0.72f,"EXIT");
 text(40,493,link_color(ls),0.58f,"%s   %s",link_label(ls).c_str(),ls.message.c_str());
 footer("X: hold left click     Circle: right click     Square: middle click     Triangle: leave");
}
void draw(const State& state) {
 LinkStatus ls=net?net->status():LinkStatus{};begin_frame();
 switch(screen){case Screen::Home:draw_home(ls);break;case Screen::Pair:draw_pair();break;case Screen::Controller:draw_controller(state,ls);break;case Screen::Touchpad:draw_touchpad(ls);break;case Screen::Settings:draw_settings();break;}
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
 profile.token.clear();profile.fingerprint.clear();save_profile(profile);net->pair(profile);
 pairing_hint="Checking the PC certificate and pairing code...";
}
void adjust_setting(uint32_t pad) {
 bool changed=false;
 int dir=(pressed(pad,SCE_CTRL_RIGHT)||pressed(pad,SCE_CTRL_RTRIGGER))?1:((pressed(pad,SCE_CTRL_LEFT)||pressed(pad,SCE_CTRL_LTRIGGER))?-1:0);
 if(setting_index==0&&dir){settings.deadzone=static_cast<uint8_t>(std::clamp<int>(settings.deadzone+dir,0,63));changed=true;}
 else if(setting_index==1&&dir){settings.stick_sensitivity=std::clamp(settings.stick_sensitivity+dir*0.1f,0.25f,2.0f);changed=true;}
 else if(setting_index==2&&dir){settings.touch_sensitivity=std::clamp(settings.touch_sensitivity+dir*0.1f,0.25f,3.0f);changed=true;}
 else if(setting_index>=3&&setting_index<=6&&pressed(pad,SCE_CTRL_CROSS)){bool* v[]={&settings.invert_lx,&settings.invert_ly,&settings.invert_rx,&settings.invert_ry};*v[setting_index-3]=!*v[setting_index-3];changed=true;}
 else if(setting_index==7&&dir){settings.rear_left_action=static_cast<uint8_t>((settings.rear_left_action+6+dir)%6);changed=true;}
 else if(setting_index==8&&dir){settings.rear_right_action=static_cast<uint8_t>((settings.rear_right_action+6+dir)%6);changed=true;}
 else if(setting_index==9&&dir){settings.rear_split=static_cast<uint8_t>(std::clamp<int>(settings.rear_split+dir*2,30,70));changed=true;}
 else if(setting_index>=10&&setting_index<22&&dir){int i=setting_index-10;settings.button_map[i]=static_cast<uint8_t>((settings.button_map[i]+15+dir)%15);changed=true;}
 else if(setting_index==22&&pressed(pad,SCE_CTRL_CROSS)){profile.auto_reconnect=!profile.auto_reconnect;net->set_auto_reconnect(profile.auto_reconnect);changed=true;}
 else if(setting_index==23&&pressed(pad,SCE_CTRL_CROSS)){settings.rear_mouse_mode=!settings.rear_mouse_mode;back_tracker.reset();changed=true;}
 else if(setting_index==24&&pressed(pad,SCE_CTRL_CROSS)){settings.tap_to_click=!settings.tap_to_click;changed=true;}
 else if(setting_index==25&&pressed(pad,SCE_CTRL_CROSS)){net->disconnect();profile.token.clear();profile.fingerprint.clear();changed=true;}
 else if(setting_index==26&&pressed(pad,SCE_CTRL_CROSS)){settings=Settings{};changed=true;}
 if(pressed(pad,SCE_CTRL_SQUARE)&&setting_index>=10&&setting_index<22){int i=setting_index-10;const uint8_t defaults[]={0,1,2,3,4,5,6,7,11,12,13,14};settings.button_map[i]=defaults[i];changed=true;}
 if(changed){profile.settings=settings;save_profile(profile);}
}
void process_ui(uint32_t pad,const SceTouchData& front) {
 if(ime_active)return;
 if(ime_just_closed){ime_just_closed=false;return;}
 if(screen!=Screen::Touchpad) {
  int touch_id=front.reportNum?front.report[0].id:-1;
  if(touch_id<0)ui_touch_id=-1;
  else if(touch_id!=ui_touch_id) {
   ui_touch_id=touch_id;
   int y=front.report[0].y*544/1088;
   if(screen==Screen::Home&&y>=285&&y<489){menu_index=std::clamp((y-285)/51,0,3);screen=menu_index==0?Screen::Pair:menu_index==1?Screen::Controller:menu_index==2?Screen::Touchpad:Screen::Settings;if(screen==Screen::Pair){edit_host=profile.host;edit_port=std::to_string(profile.port);edit_code=profile.code;edit_name=profile.device_name;}}
   else if(screen==Screen::Pair&&y>=132&&y<344)pair_field=std::clamp((y-132)/53,0,3);
   else if(screen==Screen::Pair&&y>=448)update_pairing();
   else if(screen==Screen::Settings&&y>=86&&y<486)setting_index=std::clamp(visible_top()+(y-86)/40,0,26);
  }
 } else ui_touch_id=-1;
 if(pressed(pad,SCE_CTRL_START)&&screen==Screen::Home){running=false;return;}
 if(pressed(pad,SCE_CTRL_CIRCLE)){screen=Screen::Home;ui_touch_id=-1;front_tracker.reset();previous_touch_valid.fill(false);return;}
 if(screen==Screen::Home) {
  if(pressed(pad,SCE_CTRL_DOWN))menu_index=(menu_index+1)%4;
  if(pressed(pad,SCE_CTRL_UP))menu_index=(menu_index+3)%4;
  if(pressed(pad,SCE_CTRL_CROSS)){screen=menu_index==0?Screen::Pair:menu_index==1?Screen::Controller:menu_index==2?Screen::Touchpad:Screen::Settings;if(screen==Screen::Pair){edit_host=profile.host;edit_port=std::to_string(profile.port);edit_code=profile.code;edit_name=profile.device_name;}}
 } else if(screen==Screen::Pair) {
  if(pressed(pad,SCE_CTRL_LTRIGGER)||pressed(pad,SCE_CTRL_UP))pair_field=(pair_field+3)%4;
  if(pressed(pad,SCE_CTRL_RTRIGGER)||pressed(pad,SCE_CTRL_DOWN))pair_field=(pair_field+1)%4;
  if(pressed(pad,SCE_CTRL_CROSS))open_pair_keyboard();
  if(pressed(pad,SCE_CTRL_SQUARE))pair_value(pair_field)->clear();
  if(pressed(pad,SCE_CTRL_START))update_pairing();
 } else if(screen==Screen::Settings) {
  if(pressed(pad,SCE_CTRL_DOWN))setting_index=(setting_index+1)%27;
  if(pressed(pad,SCE_CTRL_UP))setting_index=(setting_index+26)%27;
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
  TouchUpdate touch=front_tracker.update(surface.data(),surface_count,settings.touch_sensitivity*0.5f);
  raw.mouse_dx=touch.dx;raw.mouse_dy=touch.dy;raw.scroll=touch.scroll;
  if(touch.click&&settings.tap_to_click)click_until[0]=now+std::chrono::milliseconds(130);
 }
 previous_touch_valid.fill(false);
 for(int i=0;i<n;i++){previous_touch_ids[i]=td.report[i].id;previous_touch_valid[i]=true;}
 raw.mouse_left=Clock::now()<click_until[0]||(pad.buttons&SCE_CTRL_CROSS);
 raw.mouse_right=Clock::now()<click_until[1]||(pad.buttons&SCE_CTRL_CIRCLE);
 raw.mouse_middle=Clock::now()<click_until[2]||(pad.buttons&SCE_CTRL_SQUARE);
}
void poll_input(SceCtrlData& pad,SceTouchData& front,SceTouchData& back,RawInput& raw) {
 sceCtrlPeekBufferPositive(0,&pad,1);sceTouchPeek(SCE_TOUCH_PORT_FRONT,&front,1);sceTouchPeek(SCE_TOUCH_PORT_BACK,&back,1);
 uint32_t b=pad.buttons;
 raw.cross=b&SCE_CTRL_CROSS;raw.circle=b&SCE_CTRL_CIRCLE;raw.square=b&SCE_CTRL_SQUARE;raw.triangle=b&SCE_CTRL_TRIANGLE;
 raw.up=b&SCE_CTRL_UP;raw.down=b&SCE_CTRL_DOWN;raw.left=b&SCE_CTRL_LEFT;raw.right=b&SCE_CTRL_RIGHT;
 raw.l=b&SCE_CTRL_LTRIGGER;raw.r=b&SCE_CTRL_RTRIGGER;raw.start=b&SCE_CTRL_START;raw.select=b&SCE_CTRL_SELECT;
 raw.lx=pad.lx;raw.ly=pad.ly;raw.rx=pad.rx;raw.ry=pad.ry;
 if(settings.rear_mouse_mode) {
  std::array<TouchPoint,SCE_TOUCH_MAX_REPORT> points{};size_t count=std::min<unsigned>(back.reportNum,SCE_TOUCH_MAX_REPORT);
  for(size_t i=0;i<count;i++)points[i]={back.report[i].id,back.report[i].x,back.report[i].y};
  TouchUpdate motion=back_tracker.update(points.data(),count,settings.touch_sensitivity*0.5f);
  raw.mouse_dx=std::clamp(raw.mouse_dx+motion.dx,-2048,2048);raw.mouse_dy=std::clamp(raw.mouse_dy+motion.dy,-2048,2048);
 } else {
  back_tracker.reset();
  const int split=back_info.minAaX+(back_info.maxAaX-back_info.minAaX)*settings.rear_split/100;
  for(unsigned i=0;i<std::min<unsigned>(back.reportNum,SCE_TOUCH_MAX_REPORT);i++) {
   if(back.report[i].x<split)raw.rear_left=true;else raw.rear_right=true;
  }
 }
 if(screen==Screen::Touchpad)process_touchpad(front,pad,raw);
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

 // VitaSDK's AppUtil header requires initialization before AppUtil/Common
 // Dialog operations. Follow the official IME sample's initialization order.
 SceAppUtilInitParam app_util_param{};
 SceAppUtilBootParam app_boot_param{};
 app_util_init_result=sceAppUtilInit(&app_util_param,&app_boot_param);
 app_util_initialized=(app_util_init_result>=0);

 SceCommonDialogConfigParam dialog_config{};
 common_dialog_config_result=sceCommonDialogSetConfigParam(&dialog_config);

 ime_module_load_result=sceSysmoduleLoadModule(SCE_SYSMODULE_IME);
 ime_module_loaded=(ime_module_load_result>=0);

 if(!app_util_initialized) {
  char message[80];
  std::snprintf(message,sizeof(message),"AppUtil init failed: 0x%08X",static_cast<unsigned>(app_util_init_result));
  pairing_hint=message;
 } else if(common_dialog_config_result<0) {
  char message[80];
  std::snprintf(message,sizeof(message),"Dialog config failed: 0x%08X",static_cast<unsigned>(common_dialog_config_result));
  pairing_hint=message;
 } else if(!ime_module_loaded) {
  char message[80];
  std::snprintf(message,sizeof(message),"IME module failed: 0x%08X",static_cast<unsigned>(ime_module_load_result));
  pairing_hint=message;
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
 SceCtrlData pad{};SceTouchData front{},back{};
 while(running) {
  RawInput raw{};poll_input(pad,front,back,raw);
  State state=map_input(raw,settings);
  if(net) {
   net->set_input(state);
   Profile live=net->profile();
   if(live.token!=profile.token||live.fingerprint!=profile.fingerprint) {
    profile.token=live.token;profile.fingerprint=live.fingerprint;save_profile(profile);
   }
  }
  uint32_t buttons=pad.buttons;
  if((buttons&(SCE_CTRL_SELECT|SCE_CTRL_START|SCE_CTRL_LTRIGGER|SCE_CTRL_RTRIGGER))==(SCE_CTRL_SELECT|SCE_CTRL_START|SCE_CTRL_LTRIGGER|SCE_CTRL_RTRIGGER))running=false;
  update_pair_keyboard();
  process_ui(buttons,front);draw(state);
  previous_buttons=buttons;
  sceKernelDelayThread(16667);
 }
 if(ime_active){sceImeDialogAbort();sceImeDialogTerm();ime_active=false;}
 save_profile(profile);shutdown_network();
 if(ime_module_loaded)sceSysmoduleUnloadModule(SCE_SYSMODULE_IME);
 if(font) vita2d_free_pgf(font);
 vita2d_fini();
 if(app_util_initialized)sceAppUtilShutdown();
 return 0;
}
