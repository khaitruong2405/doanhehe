idf_build_get_property(adas_python PYTHON)

set(adas_root "${CMAKE_CURRENT_LIST_DIR}/../../../mang_chung")
set(adas_config "${adas_root}/config")
set(adas_generated "${CMAKE_CURRENT_BINARY_DIR}/generated")
set(adas_wifi_generator "${CMAKE_CURRENT_LIST_DIR}/../scripts/configure_wifi.py")
set(adas_security_generator "${adas_root}/tools/embed_security.py")
set(adas_security "${adas_config}/private/cyd")

file(MAKE_DIRECTORY "${adas_generated}")
set_property(DIRECTORY APPEND PROPERTY CMAKE_CONFIGURE_DEPENDS
    "${adas_wifi_generator}"
    "${adas_config}/wifi.bootstrap.json"
    "${adas_config}/gateway.local.json"
    "${adas_security_generator}"
    "${adas_security}/server_cert.pem"
    "${adas_security}/server_key.pem"
    "${adas_security}/wifi_token.txt"
)

execute_process(
    COMMAND "${adas_python}" "${adas_wifi_generator}"
            "${adas_generated}/gateway_network_config.h"
    RESULT_VARIABLE config_result
)
if(NOT config_result EQUAL 0)
    message(FATAL_ERROR "CYD network configuration could not be generated")
endif()

execute_process(
    COMMAND "${adas_python}" "${adas_security_generator}"
            --source "${adas_security}"
            --output "${adas_generated}/wifi_security_config.h"
    RESULT_VARIABLE security_result
)
if(NOT security_result EQUAL 0)
    message(FATAL_ERROR "CYD TLS security header could not be generated")
endif()

file(GLOB_RECURSE UI_SOURCES "ui/*.c" "ui/*.cpp")

idf_component_register(
    SRCS "main.c" "gateway_state.c" "gateway_uart.c"
         "gateway_display.c" "touch_xpt2046.c"
         "gateway_wifi.c" "gateway_http.c" "gateway_web.c" "gateway_blynk.c"
         "wifi_store.c" "gateway_https.c"
         "audio_pcm.c" "voice_policy.c" "voice_manager.c" "voice_monitor.c" "voice_hmi.c" "voice_http.c"
         ${UI_SOURCES}
    INCLUDE_DIRS "../include" "${adas_generated}" "ui"
    REQUIRES lvgl esp_driver_dac esp_driver_gpio esp_driver_spi esp_driver_uart esp_timer
             esp_wifi esp_netif esp_event nvs_flash esp_http_server json
             esp_http_client esp_https_server esp_system
)
