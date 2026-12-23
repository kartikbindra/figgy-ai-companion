#include "network.h"

#include <stdatomic.h>
#include <stdio.h>
#include <string.h>
#include <time.h>

#include "esp_event.h"
#include "esp_log.h"
#include "esp_netif.h"
#include "esp_netif_sntp.h"
#include "esp_timer.h"
#include "esp_wifi.h"
#include "nvs_flash.h"
#include "sdkconfig.h"
#ifdef CONFIG_MBEDTLS_CERTIFICATE_BUNDLE
#include "esp_crt_bundle.h"
#endif
#ifdef FIGGY_PRIVATE_CA
#include "figgy_ca.h"
#endif

static atomic_bool got_ip, connecting;
static bool sntp_ready, https;
static int64_t connect_started;

static void on_network(void *arg, esp_event_base_t base, int32_t event, void *data)
{
    if (base == IP_EVENT && event == IP_EVENT_STA_GOT_IP) {
        if (sntp_ready) esp_netif_sntp_start();
        atomic_store(&got_ip, true);
        atomic_store(&connecting, false);
    } else if ((base == WIFI_EVENT && event == WIFI_EVENT_STA_DISCONNECTED) ||
               (base == IP_EVENT && event == IP_EVENT_STA_LOST_IP)) {
        atomic_store(&got_ip, false);
        atomic_store(&connecting, false);
    }
}

bool fg_network_init(void)
{
    const char *ssid = CONFIG_FIGGY_WIFI_SSID;
    const char *password = CONFIG_FIGGY_WIFI_PASSWORD;
    const char *url = CONFIG_FIGGY_URL;
    const char *token = CONFIG_FIGGY_DEVICE_TOKEN;
    size_t url_size = strlen(url);
    https = !strncmp(url, "https://", 8);
    wifi_config_t wifi = {0};
    if (!ssid[0] || strlen(ssid) > sizeof(wifi.sta.ssid) || strlen(password) > sizeof(wifi.sta.password) ||
        strlen(token) < 24 || strlen(token) > 128 || url_size > 200 || url_size <= (https ? 8 : 7) ||
        url[url_size-1] == '/' || (!https && strncmp(url, "http://", 7))) {
        ESP_LOGW("figgy-network", "Configure Wi-Fi, the Figgy base URL and the device key to enable the link.");
        return false;
    }
    memcpy(wifi.sta.ssid, ssid, strlen(ssid));
    memcpy(wifi.sta.password, password, strlen(password));
    wifi.sta.threshold.authmode = password[0] ? WIFI_AUTH_WPA2_PSK : WIFI_AUTH_OPEN;
    wifi_init_config_t config = WIFI_INIT_CONFIG_DEFAULT();
    esp_err_t nvs = nvs_flash_init();
    if (nvs != ESP_OK || esp_netif_init() != ESP_OK || esp_event_loop_create_default() != ESP_OK ||
        !esp_netif_create_default_wifi_sta() || esp_wifi_init(&config) != ESP_OK ||
        esp_event_handler_register(WIFI_EVENT, WIFI_EVENT_STA_DISCONNECTED, on_network, NULL) != ESP_OK ||
        esp_event_handler_register(IP_EVENT, ESP_EVENT_ANY_ID, on_network, NULL) != ESP_OK ||
        esp_wifi_set_storage(WIFI_STORAGE_RAM) != ESP_OK || esp_wifi_set_mode(WIFI_MODE_STA) != ESP_OK ||
        esp_wifi_set_config(WIFI_IF_STA, &wifi) != ESP_OK) {
        ESP_LOGE("figgy-network", "Wi-Fi initialization failed. Local timer remains available.");
        return false;
    }
    if (https && CONFIG_FIGGY_NTP_SERVER[0]) {
        esp_sntp_config_t sntp = ESP_NETIF_SNTP_DEFAULT_CONFIG(CONFIG_FIGGY_NTP_SERVER);
        sntp.start = false;
        sntp_ready = esp_netif_sntp_init(&sntp) == ESP_OK;
    }
    if (https && !sntp_ready) ESP_LOGW("figgy-network", "Configure a reachable time server for HTTPS.");
    return esp_wifi_start() == ESP_OK;
}

bool fg_network_ready(void) { return atomic_load(&got_ip); }

void fg_network_tick(void)
{
    if (fg_network_ready()) return;
    int64_t now = esp_timer_get_time();
    if (atomic_exchange(&connecting, true)) {
        if (now - connect_started >= 15000000) {
            esp_wifi_disconnect();
            atomic_store(&connecting, false);
        }
        return;
    }
    connect_started = now;
    if (esp_wifi_connect() != ESP_OK) atomic_store(&connecting, false);
}

void fg_http_close(esp_http_client_handle_t client)
{
    if (client) esp_http_client_cleanup(client);
}

esp_http_client_handle_t fg_http_open(const char *path, const char *type, const void *body, size_t size)
{
    if (!fg_network_ready() || (https && time(NULL) < 1704067200)) return NULL;
    char url[320];
    char authorization[144];
    int url_len = snprintf(url, sizeof(url), "%s%s", CONFIG_FIGGY_URL, path);
    int key_len = snprintf(authorization, sizeof(authorization), "Bearer %s", CONFIG_FIGGY_DEVICE_TOKEN);
    if (url_len < 0 || (size_t)url_len >= sizeof(url) || key_len < 0 || (size_t)key_len >= sizeof(authorization)) return NULL;
    esp_http_client_config_t config = {
        .url = url, .timeout_ms = 1800, .disable_auto_redirect = true,
        .method = type ? HTTP_METHOD_POST : HTTP_METHOD_GET,
#ifdef FIGGY_PRIVATE_CA
        .cert_pem = figgy_ca,
#elif defined(CONFIG_MBEDTLS_CERTIFICATE_BUNDLE)
        .crt_bundle_attach = esp_crt_bundle_attach,
#endif
    };
    esp_http_client_handle_t client = esp_http_client_init(&config);
    if (!client) return NULL;
    if (esp_http_client_set_header(client, "Authorization", authorization) != ESP_OK ||
        (type && esp_http_client_set_header(client, "Content-Type", type) != ESP_OK) ||
        esp_http_client_open(client, (int)size) != ESP_OK) goto failure;
    const char *bytes = body;
    while (size) {
        int written = esp_http_client_write(client, bytes, (int)size);
        if (written <= 0 || (size_t)written > size) goto failure;
        size -= written;
        bytes += written;
    }
    if (esp_http_client_fetch_headers(client) < 0) goto failure;
    int status = esp_http_client_get_status_code(client);
    if (status < 200 || status >= 300) goto failure;
    return client;

failure:
    fg_http_close(client);
    return NULL;
}

int fg_http_read(void *client, char *data, size_t size)
{
    return esp_http_client_read(client, data, (int)size);
}
