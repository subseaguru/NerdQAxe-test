#!/usr/bin/env python3
"""Apply narrowly scoped reliability improvements to the upstream NerdOS v1.1.2 sources.
Fails closed if a source anchor differs. Do not use for other versions.
"""
from pathlib import Path

def replace_once(path, before, after):
    p = Path(path)
    contents = p.read_text(encoding="utf-8")
    count = contents.count(before)
    if count != 1:
        raise SystemExit(f"Refusing to patch {path}: expected exactly one anchor, found {count}")
    p.write_text(contents.replace(before, after, 1), encoding="utf-8")
    print(f"patched {path}")

WIFI = "main/network/connect.cpp"
JOBS = "main/tasks/create_jobs_task.cpp"

# A Wi-Fi disconnect callback runs on the shared ESP event-loop task.
# Do not sleep in that task while trying to reconnect: enqueue a one-shot
# retry on a FreeRTOS software timer instead, retaining the 1 second backoff.
replace_once(WIFI,
    '#include "freertos/task.h"\n',
    '#include "freertos/task.h"\n#include "freertos/timers.h"\n')
replace_once(WIFI,
    'static EventGroupHandle_t s_wifi_event_group = nullptr;\n',
    'static EventGroupHandle_t s_wifi_event_group = nullptr;\n'
    'static TimerHandle_t s_wifi_retry_timer = nullptr;\n')
replace_once(WIFI,
    'static WifiHookFn s_hook_disconnected = nullptr;\n',
    '''static WifiHookFn s_hook_disconnected = nullptr;

// Work in a FreeRTOS timer task, NEVER block the shared ESP event loop.
// A retry is not attempted if a user-initiated scan has suppressed reconnects.
static void wifi_retry_timer_cb(TimerHandle_t timer)
{
    (void)timer;
    if (!s_has_ssid || s_scan_suppress_reconnect || s_is_scanning) return;
    esp_err_t err = esp_wifi_connect();
    if (err != ESP_OK) {
        ESP_LOGW(TAG, "WiFi retry request failed: %s", esp_err_to_name(err));
    }
}
''')
replace_once(WIFI,
    '''    if (event_base == WIFI_EVENT && event_id == WIFI_EVENT_STA_DISCONNECTED) {
        /* Clear connected state */''',
    '''    if (event_base == WIFI_EVENT && event_id == WIFI_EVENT_STA_DISCONNECTED) {
        const wifi_event_sta_disconnected_t *disc =
            static_cast<const wifi_event_sta_disconnected_t *>(event_data);
        ESP_LOGW(TAG, "WiFi station disconnected, reason=%u",
                 disc ? static_cast<unsigned>(disc->reason) : 0u);
        /* Clear connected state */''')
replace_once(WIFI,
    '''        /* Small backoff */
        vTaskDelay(pdMS_TO_TICKS(1000));

        if (s_retry_num < WIFI_MAXIMUM_RETRY) {
            esp_wifi_connect();
            s_retry_num++;''',
    '''        // A one-shot timer preserves the backoff without stopping the ESP event loop.
        if (s_retry_num < WIFI_MAXIMUM_RETRY) {
            s_retry_num++;''')
replace_once(WIFI,
    '''            /* Keep reconnecting indefinitely in background */
            s_retry_num = 0;
            esp_wifi_connect();
        }
        return;
    }

    if (event_base == IP_EVENT''',
    '''            /* Keep reconnecting indefinitely in background */
            s_retry_num = 0;
        }
        if (s_wifi_retry_timer) {
            xTimerReset(s_wifi_retry_timer, 0);
        } else {
            ESP_LOGW(TAG, "WiFi retry timer missing, reconnecting immediately");
            esp_wifi_connect();
        }
        return;
    }

    if (event_base == IP_EVENT''')
replace_once(WIFI,
    '''        s_retry_num = 0;

        if (s_wifi_event_group) {''',
    '''        s_retry_num = 0;
        if (s_wifi_retry_timer) xTimerStop(s_wifi_retry_timer, 0);

        if (s_wifi_event_group) {''')
replace_once(WIFI,
    '''    if (!s_inited) {
        esp_event_handler_instance_t instance_any_id;''',
    '''    if (!s_wifi_retry_timer) {
        s_wifi_retry_timer = xTimerCreate("wifi_retry", pdMS_TO_TICKS(1000),
                                         pdFALSE, nullptr, wifi_retry_timer_cb);
        if (!s_wifi_retry_timer) ESP_LOGE(TAG, "Unable to create WiFi retry timer");
    }

    if (!s_inited) {
        esp_event_handler_instance_t instance_any_id;''')
replace_once(WIFI,
    '''    s_scan_suppress_reconnect = true;
    esp_wifi_disconnect();''',
    '''    s_scan_suppress_reconnect = true;
    if (s_wifi_retry_timer) xTimerStop(s_wifi_retry_timer, 0);
    esp_wifi_disconnect();''')

# Condition-variable signals are ephemeral. The original code had no predicate,
# so a signal sent just before the worker waited could be lost until the next
# 1200ms periodic timer. The predicate coalesces pending work and handles spurious
# wakeups. Keep the existing pthread synchronization for least disruptive change.
replace_once(JOBS,
    'pthread_cond_t job_cond = PTHREAD_COND_INITIALIZER;\n',
    'pthread_cond_t job_cond = PTHREAD_COND_INITIALIZER;\n'
    'static bool s_job_pending = false;\n'
    'static int64_t s_last_external_trigger_us = 0;\n')
replace_once(JOBS,
    '''static void create_job_timer(TimerHandle_t xTimer)
{
    pthread_mutex_lock(&job_mutex);
    pthread_cond_signal(&job_cond);
    pthread_mutex_unlock(&job_mutex);
}

void trigger_job_creation()
{
    pthread_mutex_lock(&job_mutex);
    pthread_cond_signal(&job_cond);
    pthread_mutex_unlock(&job_mutex);
}''',
    '''static void create_job_timer(TimerHandle_t xTimer)
{
    (void)xTimer;
    pthread_mutex_lock(&job_mutex);
    s_job_pending = true;
    pthread_cond_signal(&job_cond);
    pthread_mutex_unlock(&job_mutex);
}

void trigger_job_creation()
{
    pthread_mutex_lock(&job_mutex);
    s_job_pending = true;
    s_last_external_trigger_us = esp_timer_get_time();
    pthread_cond_signal(&job_cond);
    pthread_mutex_unlock(&job_mutex);
}''')
replace_once(JOBS,
    '''        pthread_mutex_lock(&job_mutex);
        pthread_cond_wait(&job_cond, &job_mutex); // Wait for the timer or external trigger
        pthread_mutex_unlock(&job_mutex);''',
    '''        pthread_mutex_lock(&job_mutex);
        while (!s_job_pending) {
            pthread_cond_wait(&job_cond, &job_mutex);
        }
        s_job_pending = false;
        const int64_t external_trigger_us = s_last_external_trigger_us;
        s_last_external_trigger_us = 0;
        pthread_mutex_unlock(&job_mutex);''')
replace_once(JOBS,
    '''        int asic_job_id = asics->sendWork(extranonce_2, next_job);

        ESP_LOGD''',
    '''        int asic_job_id = asics->sendWork(extranonce_2, next_job);
        if (external_trigger_us > 0) {
            ESP_LOGI(TAG, "External trigger to ASIC job send: %lld us",
                     (long long)(esp_timer_get_time() - external_trigger_us));
        }

        ESP_LOGD''')

print("All v1.1.2 patches applied. Changes are experimental until built and validated.")
