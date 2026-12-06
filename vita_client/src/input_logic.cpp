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
namespace {
constexpr int kTapMoveThreshold=26;
constexpr int kSecondTapDistance=72;
constexpr std::uint64_t kTapMaxMs=280,kDoubleTapMs=150,kDragHoldMs=150;
constexpr std::uint64_t kClickMs=100,kDoubleClickGapMs=160;
}
void TouchTracker::schedule_click(bool right,std::uint64_t now_ms,std::uint64_t delay_ms) {
 for(auto& pulse:click_pulses_) {
  if(!pulse.active || pulse.end_ms<=now_ms) {
   pulse={now_ms+delay_ms,now_ms+delay_ms+kClickMs,right,true};
   return;
  }
 }
 click_pulses_[0]={now_ms+delay_ms,now_ms+delay_ms+kClickMs,right,true};
}
void TouchTracker::schedule_double_click(std::uint64_t now_ms) {
 schedule_click(false,now_ms);
 schedule_click(false,now_ms,kDoubleClickGapMs);
}
TouchUpdate TouchTracker::update(const TouchPoint* points,size_t count,float sensitivity,
                                 std::uint64_t now_ms,bool recognize_clicks,float scroll_sensitivity) {
 TouchUpdate result{};
 if(!points)count=0;
 count=std::min<size_t>(count,tracks_.size());
 result.active=count;
 const size_t previous_count=count_;
 bool second_tap=false;

 if(recognize_clicks && pending_tap_ && count>0 && previous_count==0) {
  const int dx=count==1?points[0].x-pending_tap_x_:999999;
  const int dy=count==1?points[0].y-pending_tap_y_:999999;
  if(count==1 && now_ms<=pending_tap_deadline_ms_ &&
     dx*dx+dy*dy<=kSecondTapDistance*kSecondTapDistance) {
   second_tap=true;
  } else schedule_click(false,now_ms);
  pending_tap_=false;
 }
 if(recognize_clicks && pending_tap_ && now_ms>=pending_tap_deadline_ms_ &&
    !(count>0 && previous_count==0)) {
  schedule_click(false,now_ms);
  pending_tap_=false;
 }
 if(previous_count==0 && count>0) {
  gesture_points_.fill(GesturePoint{});
  gesture_point_count_=0;
  gesture_had_multiple_=false;
  two_finger_tap_candidate_=false;
  scroll_remainder_=0;
  dragging_=false;
  tap_drag_id_=second_tap?points[0].id:-1;
  tap_drag_deadline_ms_=now_ms+kDragHoldMs;
 }

 std::array<Track,8> next{};
 int total_dx=0,total_dy=0;
 for(size_t i=0;i<count;i++) {
  int old=-1;
  for(size_t j=0;j<tracks_.size();j++)if(tracks_[j].id==points[i].id){old=static_cast<int>(j);break;}
  Track t{points[i].id,points[i].x,points[i].y,points[i].x,points[i].y,now_ms,false};
  if(old>=0) {
   t=tracks_[static_cast<size_t>(old)];
   total_dx+=points[i].x-t.x;total_dy+=points[i].y-t.y;
   t.x=points[i].x;t.y=points[i].y;
   const int sx=t.x-t.start_x,sy=t.y-t.start_y;
   if(sx*sx+sy*sy>kTapMoveThreshold*kTapMoveThreshold)t.moved=true;
  }
  next[i]=t;
  if(recognize_clicks) {
   bool known=false;
   for(size_t j=0;j<gesture_point_count_;j++)if(gesture_points_[j].id==t.id){
    known=true;if(t.moved)gesture_points_[j].moved=true;break;
   }
   if(!known && gesture_point_count_<gesture_points_.size())
    gesture_points_[gesture_point_count_++]={t.id,t.started_ms,0,t.moved,false};
  }
 }
 if(recognize_clicks) {
  for(size_t i=0;i<previous_count;i++) {
   bool still=false;
   for(size_t j=0;j<count;j++)if(tracks_[i].id==points[j].id)still=true;
   if(!still && tracks_[i].id>=0)
    for(size_t j=0;j<gesture_point_count_;j++)if(gesture_points_[j].id==tracks_[i].id && !gesture_points_[j].ended){
     gesture_points_[j].ended=true;gesture_points_[j].ended_ms=now_ms;break;
    }
  }
 }
 if(recognize_clicks && count>=2 && previous_count<2) {
  gesture_had_multiple_=true;
  two_finger_tap_candidate_=count==2 &&
   (previous_count==0 || (!tracks_[0].moved && now_ms>=tracks_[0].started_ms &&
                          now_ms-tracks_[0].started_ms<=150));
  tap_drag_id_=-1;dragging_=false;
 } else if(recognize_clicks && count>2)two_finger_tap_candidate_=false;
 if(recognize_clicks && two_finger_tap_candidate_)
  for(size_t i=0;i<gesture_point_count_;i++)if(gesture_points_[i].moved)two_finger_tap_candidate_=false;

 if(count>=2 && previous_count>=2) {
  scroll_remainder_-=static_cast<float>(total_dy)/static_cast<float>(count)*
      std::clamp(scroll_sensitivity,1.0f,10.0f);
  result.scroll=static_cast<int>(scroll_remainder_/40.0f);
  scroll_remainder_-=static_cast<float>(result.scroll)*40.0f;
 } else if(count==1 && previous_count==1) {
  if(recognize_clicks && tap_drag_id_==next[0].id) {
   if(!dragging_ && (next[0].moved || now_ms>=tap_drag_deadline_ms_))dragging_=true;
   if(dragging_){result.dx=static_cast<int>(std::lround(total_dx*sensitivity));result.dy=static_cast<int>(std::lround(total_dy*sensitivity));}
  } else if(!recognize_clicks || !gesture_had_multiple_) {
   result.dx=static_cast<int>(std::lround(total_dx*sensitivity));
   result.dy=static_cast<int>(std::lround(total_dy*sensitivity));
  }
 }
 if(recognize_clicks && tap_drag_id_>=0 && count==1 && next[0].id==tap_drag_id_ &&
    !dragging_ && now_ms>=tap_drag_deadline_ms_)dragging_=true;
 if(recognize_clicks && dragging_ && count==1 && next[0].id==tap_drag_id_)result.click=true;

 if(recognize_clicks && count==0 && previous_count>0) {
  if(gesture_had_multiple_) {
   bool valid=two_finger_tap_candidate_ && gesture_point_count_==2;
   if(valid) {
    const auto& a=gesture_points_[0];const auto& b=gesture_points_[1];
    valid=a.ended&&b.ended&&!a.moved&&!b.moved&&a.ended_ms>=a.started_ms&&
      b.ended_ms>=b.started_ms&&a.ended_ms-a.started_ms<=kTapMaxMs&&
      b.ended_ms-b.started_ms<=kTapMaxMs;
    const auto starts=a.started_ms>b.started_ms?a.started_ms-b.started_ms:b.started_ms-a.started_ms;
    const auto ends=a.ended_ms>b.ended_ms?a.ended_ms-b.ended_ms:b.ended_ms-a.ended_ms;
    valid=valid&&starts<=150&&ends<=180;
   }
   if(valid) { schedule_click(true,now_ms); }
   pending_tap_=false;
  } else if(previous_count==1) {
   const auto& last=tracks_[0];
   const bool tap=!dragging_&&!last.moved&&now_ms>=last.started_ms&&now_ms-last.started_ms<kTapMaxMs;
   if(tap) {
    if(tap_drag_id_==last.id)schedule_double_click(now_ms);
    else {pending_tap_=true;pending_tap_deadline_ms_=now_ms+kDoubleTapMs;
          pending_tap_x_=last.start_x;pending_tap_y_=last.start_y;}
   } else pending_tap_=false;
  }
 }
 tracks_=next;count_=count;
 if(recognize_clicks && count==0 && previous_count>0) {
  gesture_points_.fill(GesturePoint{});gesture_point_count_=0;
  gesture_had_multiple_=false;two_finger_tap_candidate_=false;
  tap_drag_id_=-1;dragging_=false;
 }
 for(auto& pulse:click_pulses_) {
  if(!pulse.active || now_ms>=pulse.end_ms){pulse.active=false;continue;}
  if(now_ms>=pulse.start_ms){if(pulse.right)result.right_click=true;else result.click=true;}
 }
 if(recognize_clicks && dragging_ && count_==1)result.click=true;
 return result;
}
void TouchTracker::reset() {
 tracks_.fill(Track{});gesture_points_.fill(GesturePoint{});click_pulses_.fill(ClickPulse{});
 count_=0;gesture_point_count_=0;scroll_remainder_=0;
 gesture_had_multiple_=false;two_finger_tap_candidate_=false;
 pending_tap_=false;dragging_=false;pending_tap_deadline_ms_=0;
 tap_drag_deadline_ms_=0;pending_tap_x_=pending_tap_y_=0;tap_drag_id_=-1;
}
}
