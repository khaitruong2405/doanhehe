from pathlib import Path
p=Path('firmware/ESP_S3_CAMERA/main/camera_capture.c')
s=p.read_text();s=s.replace('#include "freertos/FreeRTOS.h"','#include <stdatomic.h>\n#include <string.h>\n#include "freertos/FreeRTOS.h"').replace('static bool s_ready;','static atomic_bool s_ready;\nstatic bool s_initialized;\nstatic bool s_vga;\nstatic unsigned s_generation;\nstatic unsigned s_width, s_height, s_quality;')
s=s.replace('bool camera_capture_init(void)\n{','static bool init_locked(bool vga)\n{').replace('    s_mutex = xSemaphoreCreateMutex();','    /* Mutex is created once by camera_capture_init. */').replace('.frame_size = FRAMESIZE_QVGA','.frame_size = vga ? FRAMESIZE_VGA : FRAMESIZE_QVGA').replace('.jpeg_quality = 15','.jpeg_quality = vga ? 10 : 15')
s=s.replace('    sensor_t *sensor =','    s_initialized = true;\n    sensor_t *sensor =').replace('        esp_camera_deinit();','        esp_camera_deinit();\n        s_initialized = false;')
a=s.index('    for (int i = 0; i < 4;');b=s.index('\nbool camera_capture_ready',a)
s=s[:a]+'''    s_width = s_height = s_quality = 0;
    for (int i = 0; i < 6; ++i) {
        camera_fb_t *frame = esp_camera_fb_get();
        bool valid = frame && frame->format == PIXFORMAT_JPEG &&
            frame->width == (vga ? 640 : 320) && frame->height == (vga ? 480 : 240);
        if (frame) esp_camera_fb_return(frame);
        if (i >= 3 && valid) {
            s_width = vga ? 640 : 320;
            s_height = vga ? 480 : 240;
            s_quality = sensor->status.quality;
            s_vga = vga;
            s_ready = true;
            s_error = ESP_OK;
            return true;
        }
        vTaskDelay(pdMS_TO_TICKS(60));
    }
    s_error = ESP_FAIL;
    return false;
}

bool camera_capture_init(void)
{
    if (!s_mutex) s_mutex = xSemaphoreCreateMutex();
    if (!s_mutex) return false;
    xSemaphoreTake(s_mutex, portMAX_DELAY);
    bool ok = init_locked(false);
    xSemaphoreGive(s_mutex);
    return ok;
}

esp_err_t camera_capture_profile(bool vga)
{
    if (!s_mutex || xSemaphoreTake(s_mutex, pdMS_TO_TICKS(6000)) != pdTRUE)
        return ESP_ERR_TIMEOUT;
    if (s_ready && s_vga == vga) {
        xSemaphoreGive(s_mutex);
        return ESP_OK;
    }
    s_ready = false;
    ++s_generation;
    s_width = s_height = s_quality = 0;
    s_error = s_initialized ? esp_camera_deinit() : ESP_OK;
    if (s_error == ESP_OK) {
        s_initialized = false;
        init_locked(vga);
    }
    esp_err_t result = s_error;
    xSemaphoreGive(s_mutex);
    return result;
}

bool camera_capture_status(unsigned *width, unsigned *height, unsigned *quality, unsigned *generation)
{
    if (!s_mutex || xSemaphoreTake(s_mutex, pdMS_TO_TICKS(6000)) != pdTRUE) return false;
    *width = s_ready ? s_width : 0;
    *height = s_ready ? s_height : 0;
    *quality = s_ready ? s_quality : 0;
    *generation = s_generation;
    xSemaphoreGive(s_mutex);
    return true;
}
''' +s[b:]
s=s.replace('    camera_fb_t *frame = esp_camera_fb_get();\n    if (!frame) xSemaphoreGive(s_mutex);','    camera_fb_t *frame = s_ready ? esp_camera_fb_get() : NULL;\n    if (!frame) xSemaphoreGive(s_mutex);')
p.write_text(s)
p=Path('firmware/ESP_S3_CAMERA/include/camera_capture.h');s=p.read_text();a=s.index('#define ADAS_CAMERA_WIDTH');b=s.index('bool camera_capture_init',a);s=s[:a]+'''esp_err_t camera_capture_profile(bool vga);
bool camera_capture_status(unsigned *width, unsigned *height, unsigned *quality, unsigned *generation);

'''+s[b:];p.write_text(s)
p=Path('firmware/ESP_S3_CAMERA/main/camera_http.c');s=p.read_text();s=s.replace('    wifi_ap_record_t ap = {0};','    unsigned width=0, height=0, quality=0, generation=0;\n    camera_capture_status(&width, &height, &quality, &generation);\n    cJSON_AddNumberToObject(json, "generation", generation);\n    cJSON_AddNumberToObject(json, "free_psram_bytes", heap_caps_get_free_size(MALLOC_CAP_SPIRAM));\n    wifi_ap_record_t ap = {0};',1).replace('ADAS_CAMERA_WIDTH','width').replace('ADAS_CAMERA_HEIGHT','height').replace('ADAS_CAMERA_QUALITY','quality')
# Disable preview cache delivery across configuration changes; obtain real framebuffer instead.
s=s.replace('    if (atomic_load(&s_streaming)) {\n        return preview_capture(request);\n    }','')
# Keep capture lease across packet transmission: switch cannot succeed while old packet in flight.
s=s.replace('            camera_capture_release(frame);','            /* Lease retained until TCP send finishes. */')
s=s.replace('        if (!packet_size) {','        if (!packet_size) {\n            if (frame) camera_capture_release(frame);')
s=s.replace('        atomic_store(\n\n            &s_send_us,','        if (frame) camera_capture_release(frame);\n\n        atomic_store(\n\n            &s_send_us,')
# unused preview_capture removed (cache not served)
a=s.index('static esp_err_t preview_capture(');b=s.index('static esp_err_t capture_handler',a);s=s[:a]+s[b:]
p.write_text(s)
p=Path('firmware/ESP_S3_CAMERA/main/wifi_https.c');s=p.read_text().replace('#include "wifi_security_config.h"','#include "wifi_security_config.h"\n#include "camera_capture.h"')
pos=s.index('static esp_err_t register_route(')
s=s[:pos]+'''static esp_err_t camera_profile_handler(httpd_req_t *request)
{
    if (!authorized(request)) return unauthorized(request);
    if (request->method == HTTP_POST) {
        char body[64];
        if (request->content_len <= 0 || request->content_len >= sizeof(body))
            return httpd_resp_send_err(request, HTTPD_400_BAD_REQUEST, "Expected profile LDW, FCW or LKA");
        size_t received = 0;
        while (received < request->content_len) {
            int n = httpd_req_recv(request, body + received, request->content_len - received);
            if (n <= 0) return httpd_resp_send_err(request, HTTPD_400_BAD_REQUEST, "Incomplete profile request");
            received += n;
        }
        body[received] = 0;
        cJSON *json = cJSON_Parse(body);
        cJSON *profile = cJSON_GetObjectItemCaseSensitive(json, "profile");
        bool valid = cJSON_IsString(profile) &&
            (!strcmp(profile->valuestring, "FCW") || !strcmp(profile->valuestring, "LDW") || !strcmp(profile->valuestring, "LKA"));
        bool vga = valid && !strcmp(profile->valuestring, "FCW");
        cJSON_Delete(json);
        if (!valid) return httpd_resp_send_err(request, HTTPD_400_BAD_REQUEST, "Unknown camera profile");
        esp_err_t err = camera_capture_profile(vga);
        if (err != ESP_OK) {
            char error[128];
            snprintf(error, sizeof(error), "Camera profile failed: %s; camera data invalid", esp_err_to_name(err));
            httpd_resp_set_status(request, "503 Service Unavailable");
            return httpd_resp_sendstr(request, error);
        }
    }
    unsigned w=0,h=0,q=0,g=0;
    if (!camera_capture_status(&w,&h,&q,&g) || !camera_capture_ready()) {
        httpd_resp_set_status(request, "503 Service Unavailable");
        return httpd_resp_sendstr(request, "Camera data invalid");
    }
    char body[160];
    snprintf(body,sizeof(body), "{\\"width\\":%u,\\"height\\":%u,\\"quality\\":%u,\\"generation\\":%u,\\"camera_ready\\":true}",w,h,q,g);
    httpd_resp_set_type(request,"application/json");
    httpd_resp_set_hdr(request,"Cache-Control","no-store");
    return httpd_resp_sendstr(request,body);
}

'''+s[pos:]
s=s.replace('config.httpd.max_uri_handlers = 4','config.httpd.max_uri_handlers = 6').replace('    atomic_store(&s_https_ready, true);','    err = register_route("/api/camera/profile", HTTP_GET, camera_profile_handler);\n    if (err != ESP_OK) goto fail;\n    err = register_route("/api/camera/profile", HTTP_POST, camera_profile_handler);\n    if (err != ESP_OK) goto fail;\n\n    atomic_store(&s_https_ready, true);');p.write_text(s)
# Profile selection before every reconnect, including direct Tool3 capture.
p=Path('1_bat_tool/tool_launcher.py');s=p.read_text().replace('    kind=sys.argv[1]','    kind=sys.argv[1]\n    os.environ["ADAS_CAMERA_PROFILE"] = kind');p.write_text(s)
p=Path('lka/hieu_chinh_va_day_lai/hinh_anh/thu_nhan_hinh_anh.py');s=p.read_text().replace('import http.client','import os\nimport http.client');s=s.replace("        hang_trang_thai.put(('ip', ip))",'''        from tools.wifi_https_client import WiFiHTTPSClient
        profile = os.environ.get('ADAS_CAMERA_PROFILE', 'LKA')
        expected = (640, 480, 10) if profile == 'FCW' else (320, 240, 15)
        buoc = 'Xác thực và chuyển profile camera ' + profile
        status = WiFiHTTPSClient('camera', ip).request('POST', '/api/camera/profile', {'profile': profile})
        if tuple(status.get(k) for k in ('width','height','quality')) != expected or not status.get('camera_ready'):
            raise RuntimeError('Profile camera chưa hợp lệ')
        hang_trang_thai.put(('ip', ip))''');s=s.replace('                bay_gio = time.monotonic()',"                if anh.size != expected[:2]:\n                    raise RuntimeError(f'JPEG sai kích thước: {anh.size}, cần {expected[:2]}')\n                bay_gio = time.monotonic()")
p.write_text(s)
p=Path('FCW/tool02_fcw/screen.py');s=p.read_text().replace('    ow,oh = (320,180) if aspect==\'16:9\' else OUTPUT_SIZE',"    ow = w\n    oh = round(w * 9 / 16) if aspect == '16:9' else round(w * 3 / 4)").replace('cv2.getPerspectiveTransform(p,dst),OUTPUT_SIZE)','cv2.getPerspectiveTransform(p,dst),(ow,oh))');p.write_text(s)
p=Path('FCW/tool02_fcw/benchmark.py');s=p.read_text().replace('1_bat_tool/hieu_chinh_va_day_lai','lka/hieu_chinh_va_day_lai').replace('frames.append(cv2.resize(frame,(320,240)))','frames.append(frame)');p.write_text(s)
