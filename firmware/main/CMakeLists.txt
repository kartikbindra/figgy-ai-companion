idf_component_register(SRCS "main.c" "state.c" "audio.c" "audio_format.c" "network.c"
    INCLUDE_DIRS "."
    REQUIRES esp_driver_gpio esp_driver_i2s esp_driver_ledc esp_event esp_http_client
             esp_netif esp_timer esp_wifi json nvs_flash mbedtls)
if(EXISTS "${PROJECT_DIR}/ca.pem")
    set_property(DIRECTORY APPEND PROPERTY CMAKE_CONFIGURE_DEPENDS "${PROJECT_DIR}/ca.pem")
    file(STRINGS "${PROJECT_DIR}/ca.pem" ca_lines)
    string(JOIN "\\n" ca_text ${ca_lines})
    file(WRITE "${CMAKE_CURRENT_BINARY_DIR}/figgy_ca.h" "static const char figgy_ca[] = \"${ca_text}\\n\";\n")
    target_include_directories(${COMPONENT_LIB} PRIVATE "${CMAKE_CURRENT_BINARY_DIR}")
    target_compile_definitions(${COMPONENT_LIB} PRIVATE FIGGY_PRIVATE_CA)
endif()
