
idf_build_get_property(adas_python PYTHON)

# Project root

set(adas_root
    "${CMAKE_CURRENT_LIST_DIR}/../../../mang_chung"
)

# Wi-Fi configuration

set(adas_settings
    "${adas_root}/config/wifi.bootstrap.json"
)

set(adas_generator
    "${CMAKE_CURRENT_LIST_DIR}/../scripts/configure_wifi.py"
)

set(adas_generated
    "${CMAKE_CURRENT_BINARY_DIR}/generated"
)

# Security configuration

set(adas_security
    "${adas_root}/config/private/camera"
)

set(adas_security_generator
    "${adas_root}/tools/embed_security.py"
)

# Track configuration changes

set_property(
    DIRECTORY APPEND
    PROPERTY CMAKE_CONFIGURE_DEPENDS

    "${adas_settings}"
    "${adas_generator}"
    "${adas_security_generator}"

    "${adas_security}/server_cert.pem"
    "${adas_security}/server_key.pem"
    "${adas_security}/wifi_token.txt"
)

# Generate Wi-Fi header

execute_process(

    COMMAND
        "${adas_python}"
        "${adas_generator}"
        --settings "${adas_settings}"
        --output "${adas_generated}/adas_wifi_config.h"

    RESULT_VARIABLE adas_config_result
)

if(NOT adas_config_result EQUAL 0)

    message(
        FATAL_ERROR
        "Cannot generate Wi-Fi configuration."
    )

endif()

# Generate TLS security header

execute_process(

    COMMAND
        "${adas_python}"
        "${adas_security_generator}"
        --source "${adas_security}"
        --output "${adas_generated}/wifi_security_config.h"

    RESULT_VARIABLE adas_security_result
)

if(NOT adas_security_result EQUAL 0)

    message(
        FATAL_ERROR
        "Cannot generate Camera TLS security configuration."
    )

endif()

# Register ESP-IDF component

idf_component_register(

    SRCS

        "app_main.c"

        "wifi_station.c"
        "wifi_store.c"
        "wifi_http.c"
        "wifi_https.c"

        "camera_capture.c"
        "camera_http.c"

    INCLUDE_DIRS

        "../include"

        "${adas_generated}"

    PRIV_REQUIRES

        esp_wifi
        esp_event
        esp_netif
        esp_http_server
        esp_https_server
        esp_timer
        esp_psram
        esp_system
        esp_hw_support
        lwip
        json
        nvs_flash
)
