#pragma once

#include <stdbool.h>
#include <stddef.h>
#include "esp_http_client.h"

bool fg_network_init(void);
bool fg_network_ready(void);
void fg_network_tick(void);
esp_http_client_handle_t fg_http_open(const char *path, const char *type, const void *body, size_t size);
int fg_http_read(void *client, char *data, size_t size);
void fg_http_close(esp_http_client_handle_t client);
