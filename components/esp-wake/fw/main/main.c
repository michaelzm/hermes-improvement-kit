// esp-wake: wake the AI box (Wake-on-LAN) when a Signal message for the assistant arrives.
//
// The ESP32 is a linked Signal device of the assistant's account ("esp-wake"). It holds the authenticated websocket to
// chat.signal.org, sees every envelope for its own device queue (end-to-end encrypted; it has no keys and never
// decrypts), acks it, and reads only the cleartext envelope metadata: "urgent" (real messages and typing are urgent,
// receipts/sync are not) and the sender service id (copies of the assistant's own outgoing messages are skipped).
// For an urgent foreign envelope (message, typing, reaction; tested 2026-12-21) it broadcasts a WoL magic packet;
// receipts are not urgent and don't wake the box. GET /status (JSON) and GET /wake on port 80.
//
// TLS: Signal's server picks an Ed25519 certificate (unsupported by mbedTLS) whenever the client offers ECDSA, so the
// client offers RSA PKCS#1 signatures and ECDHE-RSA suites only; Signal's own root CA is pinned (signal-ca.pem).
#include <string.h>
#include <stdio.h>
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "freertos/event_groups.h"
#include "esp_wifi.h"
#include "esp_event.h"
#include "esp_log.h"
#include "esp_netif.h"
#include "esp_system.h"
#include "esp_timer.h"
#include "esp_random.h"
#include "nvs_flash.h"
#include "esp_http_server.h"
#include "lwip/sockets.h"
#include "mbedtls/net_sockets.h"
#include "mbedtls/ssl.h"
#include "mbedtls/entropy.h"
#include "mbedtls/ctr_drbg.h"
#include "mbedtls/base64.h"
#include "mbedtls/error.h"
#include "esp_netif_sntp.h"
#include <time.h>
#include "display.h"
#include "secrets.h"

#define HOST "chat.signal.org"
#define MAX_FRAME (96 * 1024)
#define KEEPALIVE_S 30
#define DEAD_S 95
#define WOL_MIN_GAP_S 20

static const char *TAG = "esp-wake";
extern const char ca_pem_start[] asm("_binary_signal_ca_pem_start");
extern const char ca_pem_end[] asm("_binary_signal_ca_pem_end");

static EventGroupHandle_t wifi_ev;
#define WIFI_UP BIT0

// ------------------------------------------------------------------------------------------------ status
static struct {
    int64_t boot_us, connected_since_us, last_rx_us, last_wol_us, last_urgent_us;
    uint32_t wol_count, urgent_count, envelope_count, connects, wol_today;
    int wol_day, pc_awake;
    const char *last_wol_by;          // "signal" or "manual"
    bool connected;
    char last_err[80];
} st;

static int64_t now_us(void) { return esp_timer_get_time(); }
static long ago_s(int64_t t) { return t ? (long)((now_us() - t) / 1000000) : -1; }

// ------------------------------------------------------------------------------------------------ wake-on-lan
static void send_wol(const char *why)
{
    if (st.last_wol_us && ago_s(st.last_wol_us) < WOL_MIN_GAP_S) return;
    uint8_t pkt[102];
    memset(pkt, 0xFF, 6);
    for (int i = 0; i < 16; i++) memcpy(pkt + 6 + i * 6, WOL_MAC, 6);
    int s = socket(AF_INET, SOCK_DGRAM, IPPROTO_UDP);
    if (s < 0) return;
    int yes = 1;
    setsockopt(s, SOL_SOCKET, SO_BROADCAST, &yes, sizeof yes);
    const char *targets[] = {"255.255.255.255", WOL_SUBNET_BCAST};
    for (int r = 0; r < 3; r++) {
        for (int t = 0; t < 2; t++) {
            struct sockaddr_in a = {.sin_family = AF_INET, .sin_port = htons(9)};
            inet_pton(AF_INET, targets[t], &a.sin_addr);
            sendto(s, pkt, sizeof pkt, 0, (struct sockaddr *)&a, sizeof a);
        }
        vTaskDelay(pdMS_TO_TICKS(30));
    }
    close(s);
    st.last_wol_us = now_us();
    st.last_wol_by = strncmp(why, "manual", 6) ? "signal" : "manual";
    st.wol_count++;
    time_t t = time(NULL);
    struct tm lt;
    localtime_r(&t, &lt);
    if (lt.tm_yday != st.wol_day) { st.wol_day = lt.tm_yday; st.wol_today = 0; }
    st.wol_today++;
    ESP_LOGI(TAG, "WoL sent (%s)", why);
}

// ------------------------------------------------------------------------------------------------ protobuf
static bool pb_varint(const uint8_t **p, const uint8_t *end, uint64_t *v)
{
    uint64_t r = 0;
    for (int s = 0; *p < end && s < 64; s += 7) {
        uint8_t c = *(*p)++;
        r |= (uint64_t)(c & 0x7F) << s;
        if (!(c & 0x80)) { *v = r; return true; }
    }
    return false;
}

typedef struct { uint32_t field, wt; uint64_t v; const uint8_t *d; size_t n; } pbf_t;

static bool pb_next(const uint8_t **p, const uint8_t *end, pbf_t *f)
{
    uint64_t key;
    if (*p >= end || !pb_varint(p, end, &key)) return false;
    f->field = key >> 3; f->wt = key & 7; f->d = NULL; f->n = 0; f->v = 0;
    switch (f->wt) {
    case 0: return pb_varint(p, end, &f->v);
    case 1: if (end - *p < 8) return false; *p += 8; return true;
    case 5: if (end - *p < 4) return false; *p += 4; return true;
    case 2: {
        uint64_t n;
        if (!pb_varint(p, end, &n) || n > (uint64_t)(end - *p)) return false;
        f->d = *p; f->n = n; *p += n; return true;
    }
    default: return false;
    }
}

static size_t pb_put_varint(uint8_t *o, uint64_t v)
{
    size_t i = 0;
    do { uint8_t c = v & 0x7F; v >>= 7; o[i++] = c | (v ? 0x80 : 0); } while (v);
    return i;
}
static size_t pb_put_int(uint8_t *o, uint32_t field, uint64_t v)
{
    size_t i = pb_put_varint(o, field << 3);
    return i + pb_put_varint(o + i, v);
}
static size_t pb_put_bytes(uint8_t *o, uint32_t field, const void *d, size_t n)
{
    size_t i = pb_put_varint(o, field << 3 | 2);
    i += pb_put_varint(o + i, n);
    memcpy(o + i, d, n);
    return i + n;
}

// ------------------------------------------------------------------------------------------------ TLS
static mbedtls_ssl_config conf;
static mbedtls_x509_crt ca;
static mbedtls_entropy_context ent;
static mbedtls_ctr_drbg_context drbg;
static mbedtls_ssl_context ssl;
static mbedtls_net_context net;

static const uint16_t SIG_ALGS[] = {MBEDTLS_TLS1_3_SIG_RSA_PKCS1_SHA256, MBEDTLS_TLS1_3_SIG_RSA_PKCS1_SHA384,
                                    MBEDTLS_TLS1_3_SIG_RSA_PKCS1_SHA512, MBEDTLS_TLS1_3_SIG_NONE};
static const int SUITES[] = {MBEDTLS_TLS_ECDHE_RSA_WITH_AES_128_GCM_SHA256, MBEDTLS_TLS_ECDHE_RSA_WITH_AES_256_GCM_SHA384, 0};

static void err(const char *what, int rc)
{
    char b[48] = "";
    if (rc) mbedtls_strerror(rc, b, sizeof b);
    snprintf(st.last_err, sizeof st.last_err, "%s %d %s", what, rc, b);
    ESP_LOGW(TAG, "%s", st.last_err);
}

static bool tls_setup_once(void)
{
    mbedtls_ssl_config_init(&conf);
    mbedtls_x509_crt_init(&ca);
    mbedtls_entropy_init(&ent);
    mbedtls_ctr_drbg_init(&drbg);
    int rc = mbedtls_ctr_drbg_seed(&drbg, mbedtls_entropy_func, &ent, (const uint8_t *)"esp-wake", 8);
    if (!rc) rc = mbedtls_x509_crt_parse(&ca, (const uint8_t *)ca_pem_start, ca_pem_end - ca_pem_start);
    if (!rc) rc = mbedtls_ssl_config_defaults(&conf, MBEDTLS_SSL_IS_CLIENT, MBEDTLS_SSL_TRANSPORT_STREAM,
                                              MBEDTLS_SSL_PRESET_DEFAULT);
    if (rc) { err("tls setup", rc); return false; }
    mbedtls_ssl_conf_authmode(&conf, MBEDTLS_SSL_VERIFY_REQUIRED);
    mbedtls_ssl_conf_ca_chain(&conf, &ca, NULL);
    mbedtls_ssl_conf_rng(&conf, mbedtls_ctr_drbg_random, &drbg);
    mbedtls_ssl_conf_max_tls_version(&conf, MBEDTLS_SSL_VERSION_TLS1_2);
    mbedtls_ssl_conf_min_tls_version(&conf, MBEDTLS_SSL_VERSION_TLS1_2);
    mbedtls_ssl_conf_sig_algs(&conf, SIG_ALGS);
    mbedtls_ssl_conf_ciphersuites(&conf, SUITES);
    mbedtls_ssl_conf_read_timeout(&conf, 1000);
    return true;
}

static void tls_close(void)
{
    mbedtls_ssl_close_notify(&ssl);
    mbedtls_ssl_free(&ssl);
    mbedtls_net_free(&net);
    st.connected = false;
}

static bool tls_open(void)
{
    mbedtls_net_init(&net);
    mbedtls_ssl_init(&ssl);
    int rc = mbedtls_ssl_setup(&ssl, &conf);
    if (!rc) rc = mbedtls_ssl_set_hostname(&ssl, HOST);
    if (!rc) rc = mbedtls_net_connect(&net, HOST, "443", MBEDTLS_NET_PROTO_TCP);
    if (rc) { err("connect", rc); mbedtls_ssl_free(&ssl); mbedtls_net_free(&net); return false; }
    mbedtls_ssl_set_bio(&ssl, &net, mbedtls_net_send, NULL, mbedtls_net_recv_timeout);
    int64_t t0 = now_us();
    while ((rc = mbedtls_ssl_handshake(&ssl)) != 0) {
        if ((rc != MBEDTLS_ERR_SSL_WANT_READ && rc != MBEDTLS_ERR_SSL_WANT_WRITE && rc != MBEDTLS_ERR_SSL_TIMEOUT) ||
            now_us() - t0 > 20000000) {
            err("handshake", rc);
            tls_close();
            return false;
        }
    }
    uint32_t vf = mbedtls_ssl_get_verify_result(&ssl);
    if (vf) { err("cert verify", (int)vf); tls_close(); return false; }
    ESP_LOGI(TAG, "TLS ok: %s", mbedtls_ssl_get_ciphersuite(&ssl));
    return true;
}

static bool tls_write(const uint8_t *b, size_t n)
{
    while (n) {
        int rc = mbedtls_ssl_write(&ssl, b, n);
        if (rc == MBEDTLS_ERR_SSL_WANT_WRITE || rc == MBEDTLS_ERR_SSL_WANT_READ) continue;
        if (rc <= 0) { err("write", rc); return false; }
        b += rc; n -= rc;
    }
    return true;
}

// read exactly n bytes; 1 = ok, 0 = nothing arrived before the deadline (only when nothing read yet), -1 = error
static int tls_read(uint8_t *b, size_t n, int timeout_ms, bool idle_ok)
{
    size_t got = 0;
    int64_t dl = now_us() + (int64_t)timeout_ms * 1000;
    while (got < n) {
        int rc = mbedtls_ssl_read(&ssl, b + got, n - got);
        if (rc > 0) { got += rc; continue; }
        if (rc == MBEDTLS_ERR_SSL_TIMEOUT || rc == MBEDTLS_ERR_SSL_WANT_READ || rc == MBEDTLS_ERR_SSL_WANT_WRITE) {
            if (now_us() > dl) {
                if (got == 0 && idle_ok) return 0;
                err("read timeout", rc);
                return -1;
            }
            continue;
        }
        err("read", rc);
        return -1;
    }
    return 1;
}

// ------------------------------------------------------------------------------------------------ websocket
static bool ws_send(uint8_t op, const uint8_t *d, size_t n)
{
    uint8_t h[8];
    size_t hl = 0;
    h[hl++] = 0x80 | op;
    if (n < 126) h[hl++] = 0x80 | n;
    else { h[hl++] = 0x80 | 126; h[hl++] = n >> 8; h[hl++] = n & 0xFF; }
    uint8_t mask[4];
    esp_fill_random(mask, 4);
    memcpy(h + hl, mask, 4); hl += 4;
    uint8_t *buf = malloc(hl + n);
    if (!buf) return false;
    memcpy(buf, h, hl);
    for (size_t i = 0; i < n; i++) buf[hl + i] = d[i] ^ mask[i & 3];
    bool ok = tls_write(buf, hl + n);
    free(buf);
    return ok;
}

static bool ws_handshake(void)
{
    char cred[160], auth[220], key[32];
    uint8_t rnd[16];
    size_t olen;
    snprintf(cred, sizeof cred, "%s:%s", SIGNAL_USER, SIGNAL_PASS);
    mbedtls_base64_encode((uint8_t *)auth, sizeof auth, &olen, (uint8_t *)cred, strlen(cred));
    auth[olen] = 0;
    esp_fill_random(rnd, 16);
    mbedtls_base64_encode((uint8_t *)key, sizeof key, &olen, rnd, 16);
    key[olen] = 0;
    char req[512];
    int n = snprintf(req, sizeof req,
                     "GET /v1/websocket/ HTTP/1.1\r\nHost: " HOST "\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                     "Sec-WebSocket-Key: %s\r\nSec-WebSocket-Version: 13\r\nAuthorization: Basic %s\r\n"
                     "X-Signal-Agent: esp-wake\r\n\r\n", key, auth);
    memset(cred, 0, sizeof cred);
    memset(auth, 0, sizeof auth);
    if (!tls_write((uint8_t *)req, n)) return false;
    char head[512];
    size_t hl = 0;
    while (hl < sizeof head - 1) {
        if (tls_read((uint8_t *)head + hl, 1, 10000, false) != 1) return false;
        hl++;
        if (hl >= 4 && !memcmp(head + hl - 4, "\r\n\r\n", 4)) break;
    }
    head[hl] = 0;
    if (!strstr(head, " 101 ")) {
        char *eol = strstr(head, "\r\n");
        if (eol) *eol = 0;
        snprintf(st.last_err, sizeof st.last_err, "ws: %.60s", head);
        ESP_LOGW(TAG, "%s", st.last_err);
        return false;
    }
    return true;
}

// ------------------------------------------------------------------------------------------------ signal
static void handle_envelope(const uint8_t *d, size_t n)
{
    const uint8_t *p = d, *end = d + n;
    pbf_t f;
    bool urgent = true, ephemeral = false, own = false;
    while (pb_next(&p, end, &f)) {
        if (f.field == 14 && f.wt == 0) urgent = f.v != 0;
        else if (f.field == 12 && f.wt == 0) ephemeral = f.v != 0;
        else if (f.field == 19 && f.wt == 2 && f.n == 16 && !memcmp(f.d, OWN_UUID, 16)) own = true;
    }
    st.envelope_count++;
    ESP_LOGI(TAG, "envelope urgent=%d ephemeral=%d own=%d", urgent, ephemeral, own);
    if ((urgent || ephemeral) && !own) {
        st.urgent_count++;
        st.last_urgent_us = now_us();
        send_wol("signal message");
    }
}

static bool handle_frame(const uint8_t *d, size_t n)
{
    const uint8_t *p = d, *end = d + n;
    pbf_t f;
    uint64_t type = 0;
    const uint8_t *req = NULL;
    size_t req_n = 0;
    while (pb_next(&p, end, &f)) {
        if (f.field == 1 && f.wt == 0) type = f.v;
        else if (f.field == 2 && f.wt == 2) { req = f.d; req_n = f.n; }
    }
    if (type != 1 || !req) return true;            // a response to our keepalive (or unknown): nothing to do
    p = req; end = req + req_n;
    uint64_t id = 0;
    const uint8_t *path = NULL, *body = NULL;
    size_t path_n = 0, body_n = 0;
    while (pb_next(&p, end, &f)) {
        if (f.field == 2 && f.wt == 2) { path = f.d; path_n = f.n; }
        else if (f.field == 3 && f.wt == 2) { body = f.d; body_n = f.n; }
        else if (f.field == 4 && f.wt == 0) id = f.v;
    }
    static const char MSG[] = "/api/v1/message";
    if (path && path_n == sizeof MSG - 1 && !memcmp(path, MSG, path_n) && body) handle_envelope(body, body_n);
    uint8_t inner[32], out[48];
    size_t il = pb_put_int(inner, 1, id);
    il += pb_put_int(inner + il, 2, 200);
    il += pb_put_bytes(inner + il, 3, "OK", 2);
    size_t ol = pb_put_int(out, 1, 2);
    ol += pb_put_bytes(out + ol, 3, inner, il);
    return ws_send(0x2, out, ol);
}

static bool send_keepalive(uint32_t kid)
{
    uint8_t inner[48], out[64];
    size_t il = pb_put_bytes(inner, 1, "GET", 3);
    il += pb_put_bytes(inner + il, 2, "/v1/keepalive", 13);
    il += pb_put_int(inner + il, 4, kid);
    size_t ol = pb_put_int(out, 1, 1);
    ol += pb_put_bytes(out + ol, 2, inner, il);
    return ws_send(0x2, out, ol);
}

static void session(void)
{
    if (!tls_open()) return;
    if (!ws_handshake()) { tls_close(); return; }
    st.connected = true;
    st.connects++;
    st.connected_since_us = st.last_rx_us = now_us();
    st.last_err[0] = 0;
    ESP_LOGI(TAG, "connected to Signal as linked device");
    uint8_t *msg = NULL;
    size_t msg_n = 0;
    int64_t last_ka = now_us();
    uint32_t kid = 1;
    while (true) {
        if (ago_s(last_ka) >= KEEPALIVE_S) {
            if (!send_keepalive(kid++)) break;
            last_ka = now_us();
        }
        if (ago_s(st.last_rx_us) > DEAD_S) { err("no traffic, reconnecting", 0); break; }
        uint8_t h[2];
        int r = tls_read(h, 2, 1000, true);
        if (r == 0) continue;
        if (r < 0) break;
        uint8_t op = h[0] & 0x0F;
        bool fin = h[0] & 0x80;
        uint64_t len = h[1] & 0x7F;
        uint8_t ext[8];
        if (len == 126) { if (tls_read(ext, 2, 10000, false) != 1) break; len = (ext[0] << 8) | ext[1]; }
        else if (len == 127) {
            if (tls_read(ext, 8, 10000, false) != 1) break;
            len = 0;
            for (int i = 0; i < 8; i++) len = (len << 8) | ext[i];
        }
        if (h[1] & 0x80) { uint8_t m[4]; if (tls_read(m, 4, 10000, false) != 1) break; }   // servers don't mask
        if (msg_n + len > MAX_FRAME) { err("frame too large", (int)len); break; }
        uint8_t *nb = realloc(msg, msg_n + len + 1);
        if (!nb) { err("out of memory", (int)len); break; }
        msg = nb;
        if (len && tls_read(msg + msg_n, len, 15000, false) != 1) break;
        st.last_rx_us = now_us();
        if (op == 0x8) { err("server closed", 0); break; }
        if (op == 0x9) { if (!ws_send(0xA, msg + msg_n, len)) break; continue; }
        if (op == 0xA) continue;
        msg_n += len;
        if (!fin) continue;
        bool ok = handle_frame(msg, msg_n);
        msg_n = 0;
        if (!ok) break;
    }
    free(msg);
    tls_close();
}

static void signal_task(void *arg)
{
    if (!tls_setup_once()) { vTaskDelay(pdMS_TO_TICKS(10000)); esp_restart(); }
    int backoff = 5;
    while (true) {
        xEventGroupWaitBits(wifi_ev, WIFI_UP, pdFALSE, pdTRUE, portMAX_DELAY);
        int64_t t0 = now_us();
        session();
        if (ago_s(t0) > 300) backoff = 5;                 // a long healthy session resets the backoff
        if (st.connected_since_us && ago_s(st.connected_since_us) > 1800 && !st.connected &&
            ago_s(st.last_rx_us) > 1800) esp_restart();   // 30 min without Signal: start clean
        ESP_LOGI(TAG, "reconnect in %d s (heap %lu)", backoff, (unsigned long)esp_get_free_heap_size());
        vTaskDelay(pdMS_TO_TICKS(backoff * 1000));
        backoff = backoff < 60 ? backoff * 2 : 60;
    }
}

// ------------------------------------------------------------------------------------------------ PC awake?
static void pc_task(void *arg)
{
    for (;;) {
        if (xEventGroupGetBits(wifi_ev) & WIFI_UP) {
            int s = socket(AF_INET, SOCK_STREAM, IPPROTO_TCP);
            if (s >= 0) {
                struct sockaddr_in a = {.sin_family = AF_INET, .sin_port = htons(22)};
                inet_pton(AF_INET, PC_IP, &a.sin_addr);
                fcntl(s, F_SETFL, O_NONBLOCK);
                connect(s, (struct sockaddr *)&a, sizeof a);
                fd_set w;
                FD_ZERO(&w);
                FD_SET(s, &w);
                struct timeval tv = {.tv_sec = 1};
                int ok = 0;
                if (select(s + 1, NULL, &w, NULL, &tv) > 0) {
                    int e = 0;
                    socklen_t l = sizeof e;
                    getsockopt(s, SOL_SOCKET, SO_ERROR, &e, &l);
                    ok = e == 0;
                }
                close(s);
                st.pc_awake = ok;
            }
        }
        vTaskDelay(pdMS_TO_TICKS(15000));
    }
}

void display_get_state(disp_state_t *d)
{
    wifi_ap_record_t ap = {0};
    bool w = esp_wifi_sta_get_ap_info(&ap) == ESP_OK;
    time_t t = time(NULL);
    struct tm lt;
    localtime_r(&t, &lt);
    d->signal_ok = st.connected;
    d->last_urgent_s = ago_s(st.last_urgent_us);
    d->last_wol_s = ago_s(st.last_wol_us);
    d->uptime_s = ago_s(st.boot_us);
    d->wol_today = lt.tm_yday == st.wol_day ? st.wol_today : 0;
    d->pc_awake = st.pc_awake;
    d->rssi = w ? ap.rssi : 0;
}

// ------------------------------------------------------------------------------------------------ http
static esp_err_t status_get(httpd_req_t *r)
{
    wifi_ap_record_t ap = {0};
    esp_wifi_sta_get_ap_info(&ap);
    char b[512];
    snprintf(b, sizeof b,
             "{\"connected\":%s,\"connected_for_s\":%ld,\"last_rx_s\":%ld,\"last_wol_s\":%ld,\"last_urgent_s\":%ld,"
             "\"wol_count\":%lu,\"urgent_count\":%lu,\"envelopes\":%lu,\"connects\":%lu,\"uptime_s\":%ld,"
             "\"heap\":%lu,\"rssi\":%d,\"pc_awake\":%d,\"last_wol_by\":\"%s\",\"last_error\":\"%s\"}",
             st.connected ? "true" : "false", st.connected ? ago_s(st.connected_since_us) : -1, ago_s(st.last_rx_us),
             ago_s(st.last_wol_us), ago_s(st.last_urgent_us), (unsigned long)st.wol_count,
             (unsigned long)st.urgent_count, (unsigned long)st.envelope_count, (unsigned long)st.connects,
             ago_s(st.boot_us), (unsigned long)esp_get_free_heap_size(), ap.rssi, st.pc_awake, st.last_wol_by, st.last_err);
    httpd_resp_set_type(r, "application/json");
    return httpd_resp_sendstr(r, b);
}

static esp_err_t wake_get(httpd_req_t *r)
{
    st.last_wol_us = 0;                                     // manual wake ignores the rate limit
    send_wol("manual /wake");
    return httpd_resp_sendstr(r, "{\"ok\":true}");
}

static void http_start(void)
{
    httpd_config_t c = HTTPD_DEFAULT_CONFIG();
    httpd_handle_t h;
    if (httpd_start(&h, &c) != ESP_OK) return;
    httpd_uri_t s = {.uri = "/status", .method = HTTP_GET, .handler = status_get};
    httpd_uri_t w = {.uri = "/wake", .method = HTTP_GET, .handler = wake_get};
    httpd_register_uri_handler(h, &s);
    httpd_register_uri_handler(h, &w);
}

// ------------------------------------------------------------------------------------------------ wifi
static void on_wifi(void *arg, esp_event_base_t base, int32_t id, void *data)
{
    if (base == WIFI_EVENT && id == WIFI_EVENT_STA_START) esp_wifi_connect();
    else if (base == WIFI_EVENT && id == WIFI_EVENT_STA_DISCONNECTED) {
        xEventGroupClearBits(wifi_ev, WIFI_UP);
        vTaskDelay(pdMS_TO_TICKS(2000));
        esp_wifi_connect();
    } else if (base == IP_EVENT && id == IP_EVENT_STA_GOT_IP) {
        ip_event_got_ip_t *e = data;
        ESP_LOGI(TAG, "wifi up, ip " IPSTR, IP2STR(&e->ip_info.ip));
        xEventGroupSetBits(wifi_ev, WIFI_UP);
    }
}

void app_main(void)
{
    st.boot_us = now_us();
    st.pc_awake = -1;
    st.last_wol_by = "";
    st.wol_day = -1;
    setenv("TZ", "CET-1CEST,M3.5.0,M10.5.0/3", 1);
    tzset();
    esp_err_t e = nvs_flash_init();
    if (e == ESP_ERR_NVS_NO_FREE_PAGES || e == ESP_ERR_NVS_NEW_VERSION_FOUND) { nvs_flash_erase(); nvs_flash_init(); }
    wifi_ev = xEventGroupCreate();
    ESP_ERROR_CHECK(esp_netif_init());
    ESP_ERROR_CHECK(esp_event_loop_create_default());
    esp_netif_t *sta = esp_netif_create_default_wifi_sta();
    esp_netif_set_hostname(sta, "esp-wake");
    wifi_init_config_t wc = WIFI_INIT_CONFIG_DEFAULT();
    ESP_ERROR_CHECK(esp_wifi_init(&wc));
    esp_event_handler_register(WIFI_EVENT, ESP_EVENT_ANY_ID, on_wifi, NULL);
    esp_event_handler_register(IP_EVENT, IP_EVENT_STA_GOT_IP, on_wifi, NULL);
    wifi_config_t cfg = {0};
    strncpy((char *)cfg.sta.ssid, WIFI_SSID, sizeof cfg.sta.ssid);
    strncpy((char *)cfg.sta.password, WIFI_PASS, sizeof cfg.sta.password);
    ESP_ERROR_CHECK(esp_wifi_set_mode(WIFI_MODE_STA));
    ESP_ERROR_CHECK(esp_wifi_set_config(WIFI_IF_STA, &cfg));
    ESP_ERROR_CHECK(esp_wifi_start());
    esp_sntp_config_t sc = ESP_NETIF_SNTP_DEFAULT_CONFIG("pool.ntp.org");
    esp_netif_sntp_init(&sc);
    http_start();
    display_start();
    xTaskCreate(signal_task, "signal", 16384, NULL, 5, NULL);
    xTaskCreate(pc_task, "pc", 3072, NULL, 2, NULL);
}
