#include "input_logic.hpp"
#include <cassert>
#include <iostream>
using namespace vpad;
int main() {
 RawInput r{}; Settings s{}; State o=map_input(r,s);
 assert(o.buttons[0]==0 && o.buttons[1]==0 && o.lx==128 && o.ly==128 && o.rx==128 && o.ry==128);
 r.cross=r.circle=r.square=r.triangle=r.up=r.down=r.left=r.right=r.l=r.r=r.select=r.start=true; r.rear_left=r.rear_right=true;
 o=map_input(r,s); for(int i=0;i<8;i++) assert(o.buttons[i]==1); for(int i=11;i<15;i++) assert(o.buttons[i]==1);
 assert(o.l2==255 && o.r2==255);
 assert(rear_touch_value_from_y(0,0,1087)==255);
 assert(rear_touch_value_from_y(1087,0,1087)==0);
 assert(rear_touch_value_from_y(-10,0,1087)==255);
 assert(rear_touch_value_from_y(1200,0,1087)==0);
 assert(rear_touch_value_from_y(0,100,100)==0);
 s.l2_mode=0;s.r2_mode=0;r.rear_left_value=173;r.rear_right_value=91;
 o=map_input(r,s);assert(o.l2==173&&o.r2==91);
 s.l2_mode=1;o=map_input(r,s);assert(o.l2==255&&o.r2==91);
 s.r2_mode=1;o=map_input(r,s);assert(o.l2==255&&o.r2==255);
 s.rear_left_action=2; s.rear_right_action=4; o=map_input(r,s); assert(o.buttons[8] && o.buttons[10]);
 assert(normalize_axis(0,0,false,1)==0 && normalize_axis(255,0,false,1)==255);
 assert(normalize_axis(128,8,false,1)==128 && normalize_axis(0,8,true,1)==255 && normalize_axis(255,8,true,1)==0 && normalize_axis(132,8,false,1)==128);
 assert(normalize_axis(255,0,false,0.5f)<255); s.button_map[0]=1; o=map_input(r,s); assert(o.buttons[1]);
 s.rear_left_action=0;s.rear_right_action=1;r.rear_left=true;r.mouse_dx=12;r.mouse_dy=-7;r.mouse_left=true;o=map_input(r,s);assert(o.l2==255&&o.mouse_dx==12&&o.mouse_dy==-7&&o.mouse_left==1);
 r.mouse_dx=3000;r.mouse_dy=-3000;r.scroll=100;o=map_input(r,s); assert(o.mouse_dx==2048&&o.mouse_dy==-2048&&o.scroll==20);
 TouchTracker tracker; TouchPoint a{4,100,100};
 auto t=tracker.update(&a,1);assert(t.active==1&&t.dx==0);
 a.x+=14;a.y+=8;t=tracker.update(&a,1);assert(t.dx==14&&t.dy==8);
 TouchPoint pair1[2]={{4,114,108},{9,400,400}};t=tracker.update(pair1,2);assert(t.dx==0);
 TouchPoint reordered[2]={{9,400,440},{4,114,148}};t=tracker.update(reordered,2);assert(t.scroll==-1);
 TouchPoint one{9,400,440};t=tracker.update(&one,1);assert(t.dx==0&&!t.click);
 one.y+=10;t=tracker.update(&one,1);assert(t.dy==10);
 tracker.update(&one,1);t=tracker.update(nullptr,0);assert(!t.click);
 TouchPoint tap{2,30,30};tracker.update(&tap,1);t=tracker.update(nullptr,0);assert(t.click);
 std::cout<<"input logic: all checks passed\n";
}
