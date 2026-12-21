idf_component_register(SRCS "main.c" "display.c" INCLUDE_DIRS "." EMBED_TXTFILES "signal-ca.pem"
                       PRIV_REQUIRES esp_wifi esp_netif nvs_flash esp_http_server mbedtls esp_timer esp_driver_i2c lwip)
