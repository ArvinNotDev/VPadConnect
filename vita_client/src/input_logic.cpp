#include "input_logic.hpp"
#include <algorithm>
#include <cmath>
namespace vpad {
uint8_t normalize_axis(uint8_t raw,uint8_t deadzone,bool invert,float sensitivity) {
 const int delta=static_cast<int>(raw)-128,dz=std::min<int>(deadzone,63);
 float value=0.0f;
 if(std::abs(delta)>dz) {
  const bool negative=(delta<0)!=invert;
  const float span=static_cast<float>((delta<0?128:127)-dz);
  const float magnitude=static_cast<float>(std::abs(delta)-dz)/span;
  const float extent=negative?128.0f:127.0f;
  value=(negative?-1.0f:1.0f)*std::min(extent,magnitude*extent*std::max(0.0f,sensitivity));
 }
 return static_cast<uint8_t>(std::clamp(static_cast<int>(std::lround(128.0f+value)),0,255));
}
uint8_t rear_touch_value_from_y(int y,int min_y,int max_y) {
 if(max_y<=min_y)return 0;
 const int clamped=std::clamp(y,min_y,max_y);
 const int value=(max_y-clamped)*255/(max_y-min_y);
 return static_cast<uint8_t>(std::clamp(value,0,255));
}
State map_input(const RawInput& r,const Settings& s) {
 State o{};
 const bool pressed[12]={r.cross,r.circle,r.square,r.triangle,r.l,r.r,r.select,r.start,r.up,r.down,r.left,r.right};
 for(size_t i=0;i<12;i++) if(s.button_map[i]<o.buttons.size()) o.buttons[s.button_map[i]]|=static_cast<uint8_t>(pressed[i]);
 auto rear=[&](bool down,uint8_t analog_value,uint8_t action) {
  if(!down) return;
  switch(action) {
   case 0:o.l2=std::max(o.l2,s.l2_mode?static_cast<uint8_t>(255):analog_value);break;
   case 1:o.r2=std::max(o.r2,s.r2_mode?static_cast<uint8_t>(255):analog_value);break;
   case 2:o.buttons[8]=1;break;
   case 3:o.buttons[9]=1;break;
   case 4:o.buttons[10]=1;break;
   default:break;
  }
 };
 rear(r.rear_left,r.rear_left_value,s.rear_left_action);
 rear(r.rear_right,r.rear_right_value,s.rear_right_action);
 o.lx=normalize_axis(r.lx,s.deadzone,s.invert_lx,s.stick_sensitivity);o.ly=normalize_axis(r.ly,s.deadzone,s.invert_ly,s.stick_sensitivity);
 o.rx=normalize_axis(r.rx,s.deadzone,s.invert_rx,s.stick_sensitivity);o.ry=normalize_axis(r.ry,s.deadzone,s.invert_ry,s.stick_sensitivity);
 o.mouse_dx=std::clamp(r.mouse_dx,-2048,2048);o.mouse_dy=std::clamp(r.mouse_dy,-2048,2048);o.scroll=std::clamp(r.scroll,-20,20);
 o.mouse_left=r.mouse_left;o.mouse_right=r.mouse_right;o.mouse_middle=r.mouse_middle;return o;
}
TouchUpdate TouchTracker::update(const TouchPoint* points,size_t count,float sensitivity) {
 TouchUpdate result{};count=std::min<size_t>(count,tracks_.size());result.active=count;
 std::array<Track,8> next{};int total_dx=0,total_dy=0;
 for(size_t i=0;i<count;i++) {
  int old=-1;for(size_t j=0;j<tracks_.size();j++)if(tracks_[j].id==points[i].id){old=static_cast<int>(j);break;}
  Track t{points[i].id,points[i].x,points[i].y,points[i].x,points[i].y,false};
  if(old>=0) {
   t=tracks_[old];int dx=points[i].x-t.x,dy=points[i].y-t.y;total_dx+=dx;total_dy+=dy;t.x=points[i].x;t.y=points[i].y;
   if(std::abs(t.x-t.start_x)+std::abs(t.y-t.start_y)>20)t.moved=true;
  }
  next[i]=t;
 }
 if(count==1&&count_==1){result.dx=static_cast<int>(std::lround(total_dx*sensitivity));result.dy=static_cast<int>(std::lround(total_dy*sensitivity));}
 else if(count>=2&&count_>=1){scroll_remainder_-=static_cast<float>(total_dy)/static_cast<float>(count);result.scroll=static_cast<int>(scroll_remainder_/40.0f);scroll_remainder_-=result.scroll*40.0f;}
 if(count==0&&count_==1)for(const auto& t:tracks_)if(t.id>=0&&!t.moved)result.click=true;
 tracks_=next;count_=count;return result;
}
void TouchTracker::reset(){tracks_.fill(Track{});count_=0;scroll_remainder_=0;}
}
