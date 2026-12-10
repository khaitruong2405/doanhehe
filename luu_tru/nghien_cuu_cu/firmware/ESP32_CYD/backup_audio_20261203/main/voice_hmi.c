/* Additive SETTINGS subpage; existing controls retain their positions/styles. */
#include "voice_manager.h"
#include "ui/fonts.h"
#include "ui/screens.h"
static lv_obj_t *panel,*enabled_sw,*turn_sw,*adas_sw,*volume_slider,*volume_text,*ready_text;
static void close_panel(lv_event_t *e){(void)e;lv_obj_add_flag(panel,LV_OBJ_FLAG_HIDDEN);}
static void save(lv_event_t *e) {
 (void)e;int volume=lv_slider_get_value(volume_slider);
 voice_settings_set(lv_obj_has_state(enabled_sw,LV_STATE_CHECKED),volume,lv_obj_has_state(turn_sw,LV_STATE_CHECKED),lv_obj_has_state(adas_sw,LV_STATE_CHECKED));
 lv_label_set_text_fmt(volume_text,"%d%%",volume);
}
static void test(lv_event_t *e){(void)e;voice_test();}
static void open_panel(lv_event_t *e) {
 (void)e;voice_settings_t s;voice_settings_get(&s);
 lv_obj_t *switches[]={enabled_sw,turn_sw,adas_sw};bool values[]={s.enabled,s.turns,s.adas};
 for(int i=0;i<3;i++) {if(values[i])lv_obj_add_state(switches[i],LV_STATE_CHECKED);else lv_obj_remove_state(switches[i],LV_STATE_CHECKED);}
 lv_slider_set_value(volume_slider,s.volume,LV_ANIM_OFF);lv_label_set_text_fmt(volume_text,"%u%%",s.volume);
 lv_label_set_text(ready_text,s.ready?"Offline · Hoài My":"Âm thanh chưa sẵn sàng");
 lv_obj_remove_flag(panel,LV_OBJ_FLAG_HIDDEN);lv_obj_move_foreground(panel);
}
static lv_obj_t *label(lv_obj_t *parent,const char *text,int x,int y,int width) {
 lv_obj_t *o=lv_label_create(parent);lv_obj_set_pos(o,x,y);lv_obj_set_width(o,width);lv_label_set_text(o,text);
 lv_obj_set_style_text_font(o,&ui_font_font_vi_12,0);lv_obj_set_style_text_color(o,lv_color_hex(0xffffff),0);return o;
}
static lv_obj_t *button(lv_obj_t *parent,const char *text,int x,int y,int w,int h,lv_event_cb_t cb) {
 lv_obj_t *o=lv_button_create(parent);lv_obj_set_pos(o,x,y);lv_obj_set_size(o,w,h);lv_obj_set_style_bg_color(o,lv_color_hex(0x0b2631),0);lv_obj_set_style_border_color(o,lv_color_hex(0x00e5ff),0);lv_obj_set_style_border_width(o,1,0);lv_obj_set_style_radius(o,5,0);
 lv_obj_t *t=label(o,text,0,0,w-4);lv_obj_center(t);lv_obj_set_style_text_align(t,LV_TEXT_ALIGN_CENTER,0);lv_obj_add_event_cb(o,cb,LV_EVENT_CLICKED,NULL);return o;
}
static lv_obj_t *toggle(const char *text,int y) {
 label(panel,text,12,y+3,230);lv_obj_t *o=lv_switch_create(panel);lv_obj_set_pos(o,266,y);lv_obj_set_size(o,40,21);lv_obj_set_style_bg_color(o,lv_color_hex(0x00e5ff),LV_PART_INDICATOR|LV_STATE_CHECKED);lv_obj_add_event_cb(o,save,LV_EVENT_VALUE_CHANGED,NULL);return o;
}
void voice_hmi_init(lv_obj_t *settings_panel) {
 if(!settings_panel||panel)return;
 if(objects.voice_panel) {
  panel=objects.voice_panel;enabled_sw=objects.voice_enabled;turn_sw=objects.voice_turns;adas_sw=objects.voice_adas;volume_slider=objects.voice_volume;volume_text=objects.voice_volume_text;ready_text=objects.voice_ready;
  lv_obj_add_event_cb(objects.voice_open,open_panel,LV_EVENT_CLICKED,NULL);
  lv_obj_add_event_cb(objects.voice_close,close_panel,LV_EVENT_CLICKED,NULL);
  lv_obj_add_event_cb(objects.voice_test,test,LV_EVENT_CLICKED,NULL);
  lv_obj_t *controls[]={enabled_sw,turn_sw,adas_sw,volume_slider};
  for(int i=0;i<4;i++)lv_obj_add_event_cb(controls[i],save,LV_EVENT_VALUE_CHANGED,NULL);
  lv_obj_add_flag(panel,LV_OBJ_FLAG_HIDDEN);return;
 }

 button(settings_panel,"Loa",248,0,60,20,open_panel);
 panel=lv_obj_create(settings_panel);lv_obj_set_pos(panel,0,0);lv_obj_set_size(panel,320,170);
 lv_obj_remove_flag(panel,LV_OBJ_FLAG_SCROLLABLE);lv_obj_set_style_bg_color(panel,lv_color_hex(0x000000),0);lv_obj_set_style_bg_opa(panel,255,0);lv_obj_set_style_pad_all(panel,0,0);lv_obj_set_style_border_width(panel,0,0);lv_obj_set_style_radius(panel,0,0);
 lv_obj_t *title=label(panel,"THÔNG BÁO GIỌNG NÓI",12,2,230);lv_obj_set_style_text_color(title,lv_color_hex(0x00e5ff),0);
 button(panel,"Đóng",252,0,56,21,close_panel);
 enabled_sw=toggle("Bật giọng nói",28);
 label(panel,"Âm lượng",12,61,100);volume_text=label(panel,"50%",270,61,40);
 volume_slider=lv_slider_create(panel);lv_obj_set_pos(volume_slider,122,67);lv_obj_set_size(volume_slider,132,7);lv_slider_set_range(volume_slider,0,100);lv_obj_set_style_bg_color(volume_slider,lv_color_hex(0x00e5ff),LV_PART_INDICATOR);lv_obj_add_event_cb(volume_slider,save,LV_EVENT_VALUE_CHANGED,NULL);
 turn_sw=toggle("Thông báo hướng rẽ",87);adas_sw=toggle("Cảnh báo ADAS",116);
 ready_text=label(panel,"",12,150,190);lv_obj_set_style_text_font(ready_text,&ui_font_font_vi_10,0);
 button(panel,"Thử âm thanh",202,143,106,23,test);
 lv_obj_add_flag(panel,LV_OBJ_FLAG_HIDDEN);
}
