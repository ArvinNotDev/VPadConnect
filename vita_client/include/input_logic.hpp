#pragma once
#include <array>
#include <cstdint>
#include <cstddef>
namespace vpad {
struct RawInput {
 bool cross=false,circle=false,square=false,triangle=false,up=false,down=false,left=false,right=false,l=false,r=false,select=false,start=false;
 bool rear_left=false,rear_right=false;
 uint8_t rear_left_value=0,rear_right_value=0;
 uint8_t lx=128,ly=128,rx=128,ry=128;
 int mouse_dx=0,mouse_dy=0,scroll=0; bool mouse_left=false,mouse_right=false,mouse_middle=false;
};
struct Settings {
 uint8_t deadzone=8,rear_left_action=0,rear_right_action=1,rear_split=50;
 // 0 = analog (rear touch Y position), 1 = shooting (binary 0/255).
 uint8_t l2_mode=1,r2_mode=1;
 float stick_sensitivity=1.0f,touch_sensitivity=1.0f;
 bool invert_lx=false,invert_ly=false,invert_rx=false,invert_ry=false;
 bool rear_mouse_mode=false,tap_to_click=true;
 std::array<uint8_t,12> button_map{0,1,2,3,4,5,6,7,11,12,13,14};
};
struct State {
 std::array<uint8_t,15> buttons{};
 uint8_t l2=0,r2=0,lx=128,ly=128,rx=128,ry=128;
 int mouse_dx=0,mouse_dy=0,scroll=0; uint8_t mouse_left=0,mouse_right=0,mouse_middle=0;
};
uint8_t normalize_axis(uint8_t raw,uint8_t deadzone,bool invert,float sensitivity);
uint8_t rear_touch_value_from_y(int y,int min_y,int max_y);
State map_input(const RawInput& raw,const Settings& settings);
struct TouchPoint { int id=-1,x=0,y=0; };
struct TouchUpdate { int dx=0,dy=0,scroll=0; bool click=false; size_t active=0; };
class TouchTracker {
public:
 TouchUpdate update(const TouchPoint* points,size_t count,float sensitivity=1.0f);
 void reset();
private:
 struct Track { int id=-1,x=0,y=0,start_x=0,start_y=0; bool moved=false; };
 std::array<Track,8> tracks_{};
 size_t count_=0;
 float scroll_remainder_=0;
};
}
