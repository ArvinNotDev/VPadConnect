#include "input_logic.hpp"
#include <cassert>
#include <iostream>
using namespace vpad;
int main() {
 RawInput r{};Settings s{};State o=map_input(r,s);
 assert(o.buttons[0]==0&&o.buttons[1]==0&&o.lx==128&&o.ly==128&&o.rx==128&&o.ry==128);
 r.cross=r.circle=r.square=r.triangle=r.up=r.down=r.left=r.right=r.l=r.r=r.select=r.start=true;r.rear_left=r.rear_right=true;
 o=map_input(r,s);for(int i=0;i<8;i++)assert(o.buttons[i]==1);for(int i=11;i<15;i++)assert(o.buttons[i]==1);
 assert(o.l2==255&&o.r2==255);
 assert(rear_touch_value_from_y(0,0,1087)==255&&rear_touch_value_from_y(1087,0,1087)==0);
 assert(rear_touch_value_from_y(-10,0,1087)==255&&rear_touch_value_from_y(1200,0,1087)==0);
 assert(rear_touch_value_from_y(0,100,100)==0);
 s.l2_mode=0;s.r2_mode=0;r.rear_left_value=173;r.rear_right_value=91;o=map_input(r,s);assert(o.l2==173&&o.r2==91);
 s.l2_mode=1;o=map_input(r,s);assert(o.l2==255&&o.r2==91);s.r2_mode=1;o=map_input(r,s);assert(o.l2==255&&o.r2==255);
 s.rear_left_action=2;s.rear_right_action=4;o=map_input(r,s);assert(o.buttons[8]&&o.buttons[10]);
 assert(normalize_axis(0,0,false,1)==0&&normalize_axis(255,0,false,1)==255);
 assert(normalize_axis(128,8,false,1)==128&&normalize_axis(0,8,true,1)==255&&normalize_axis(255,8,true,1)==0&&normalize_axis(132,8,false,1)==128);
 assert(normalize_axis(255,0,false,0.5f)<255);s.button_map[0]=1;o=map_input(r,s);assert(o.buttons[1]);
 s.rear_left_action=0;s.rear_right_action=1;r.rear_left=true;r.mouse_dx=12;r.mouse_dy=-7;r.mouse_left=true;o=map_input(r,s);
 assert(o.l2==255&&o.mouse_dx==12&&o.mouse_dy==-7&&o.mouse_left==1);
 r.mouse_dx=3000;r.mouse_dy=-3000;r.scroll=100;o=map_input(r,s);assert(o.mouse_dx==2048&&o.mouse_dy==-2048&&o.scroll==20);

 TouchTracker tracker;TouchPoint one{4,100,100};
 auto t=tracker.update(&one,1,1.0f,0);assert(t.active==1&&t.dx==0&&!t.click);
 one.x+=14;one.y+=8;t=tracker.update(&one,1,1.0f,20);assert(t.dx==14&&t.dy==8);
 tracker.reset();one={4,100,100};tracker.update(&one,1,1.0f,0);
 t=tracker.update(nullptr,0,1.0f,60);assert(!t.click);t=tracker.update(nullptr,0,1.0f,311);assert(t.click);
 t=tracker.update(nullptr,0,1.0f,412);assert(!t.click);

 // Double tap emits two separate mouse-click pulses.
 tracker.reset();one={1,250,250};tracker.update(&one,1,1.0f,0);tracker.update(nullptr,0,1.0f,40);
 one={2,254,252};tracker.update(&one,1,1.0f,100);t=tracker.update(nullptr,0,1.0f,150);assert(t.click);
 t=tracker.update(nullptr,0,1.0f,260);assert(!t.click);t=tracker.update(nullptr,0,1.0f,350);assert(t.click);
 t=tracker.update(nullptr,0,1.0f,451);assert(!t.click);

 // Two-finger tap sends right-click; two-finger movement scrolls.
 tracker.reset();TouchPoint pair[2]={{4,114,108},{9,400,400}};
 tracker.update(pair,2,1.0f,0);t=tracker.update(nullptr,0,1.0f,120);assert(t.right_click&&!t.click);
 tracker.reset();TouchPoint pair_start[2]={{4,100,100},{9,400,400}};
 tracker.update(pair_start,2,1.0f,0);TouchPoint pair_move[2]={{4,100,160},{9,400,460}};
 t=tracker.update(pair_move,2,1.0f,20);assert(t.scroll<0);

 // Configured scroll sensitivity increases wheel output proportionally.
 TouchTracker normal_scroll, faster_scroll;
 TouchPoint scroll_start[2]={{4,100,100},{9,400,300}};
 TouchPoint scroll_move[2]={{4,100,140},{9,400,340}};
 normal_scroll.update(scroll_start,2,1.0f,0,true,1.0f);
 faster_scroll.update(scroll_start,2,1.0f,0,true,6.0f);
 auto normal_wheel=normal_scroll.update(scroll_move,2,1.0f,20,true,1.0f);
 auto faster_wheel=faster_scroll.update(scroll_move,2,1.0f,20,true,6.0f);
 assert(normal_wheel.scroll==-1&&faster_wheel.scroll==-6);

 // Double-tap-and-hold produces a held left button and pointer movement.
 tracker.reset();one={1,300,300};tracker.update(&one,1,1.0f,0);tracker.update(nullptr,0,1.0f,40);
 one={2,302,300};tracker.update(&one,1,1.0f,100);t=tracker.update(&one,1,1.0f,251);assert(t.click);
 one.x+=32;t=tracker.update(&one,1,1.0f,270);assert(t.click&&t.dx>0);
 t=tracker.update(nullptr,0,1.0f,300);assert(!t.click);

 tracker.reset();one={8,100,100};tracker.update(&one,1,1.0f,0,false);one.x+=20;
 t=tracker.update(&one,1,1.0f,20,false);assert(t.dx==20&&!t.click&&!t.right_click);
 std::cout<<"input logic: all checks passed\n";
}