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

# Firmware guard is built from separately reviewed source files, without
# copying the whole upstream repository into this project. Version-locked.
GUARD_FILES = Path(__file__).resolve().parent / "firmware"
for filename in ("trial_guard.h", "trial_guard.cpp"):
    source = GUARD_FILES / filename
    target = Path("main") / filename
    if target.exists():
        raise SystemExit(f"Refusing to overwrite upstream file {target}")
    target.write_text(source.read_text(encoding="utf-8"), encoding="utf-8")
    print(f"added {target}")

replace_once("main/CMakeLists.txt",
    '    "history.cpp"\n',
    '    "history.cpp"\n    "trial_guard.cpp"\n')

replace_once("main/nvs_config.h",
    '    void flush();    // Signal the non-PSRAM flush task to persist batched changes.\n',
    '    void flush();    // Signal the non-PSRAM flush task to persist batched changes.\n'
    '    bool flushForTrialGuardSync(); // Synchronous durable write; internal-RAM task only.\n')

replace_once("main/nvs_config.cpp",
    '''void flush()
{
    if (s_flush_eg) {
        xEventGroupSetBits(s_flush_eg, FLUSH_BIT);
    } else {
        flush_sync();
    }
}''',
    '''void flush()
{
    if (s_flush_eg) {
        xEventGroupSetBits(s_flush_eg, FLUSH_BIT);
    } else {
        flush_sync();
    }
}

// Only call from app_main or trial-guard's internal-RAM FreeRTOS task.
// Failure means the independent NVS recovery marker MUST remain present.
bool flushForTrialGuardSync()
{
    PThreadGuard guard(s_mutex);
    if (!s_dirty) return true;
    if (!write_to_nvs()) return false;
    s_dirty = false;
    return true;
}''')

MAIN = "main/main.cpp"
replace_once(MAIN,
    '#include "nvs_config.h"\n',
    '#include "nvs_config.h"\n#include "trial_guard.h"\n')
replace_once(MAIN,
    '''    Config::migrate_config();

    esp_err_t err = gpio_install_isr_service(0);''',
    '''    Config::migrate_config();
    // A pending or damaged trial marker forces a network-only SAFE BOOT.
    // ASICs never initialize until an operator explicitly clears lockout.
    const bool trialSafeMode = !TrialGuard::recoverAtBoot();
    if (trialSafeMode) {
        ESP_LOGE(TAG, "Trial recovery interlock: SAFE BOOT; mining disabled");
    }

    esp_err_t err = gpio_install_isr_service(0);''')
replace_once(MAIN,
    '''    board->loadSettings();
    board->initBoard();''',
    '''    board->loadSettings();
    board->initBoard();
    if (!TrialGuard::startWatchdog()) {
        ESP_LOGE(TAG, "Cannot start tuning guard watchdog; mining disabled");
        vTaskSuspend(nullptr); // no trusted guard task; physical USB service required
    }''')

replace_once(MAIN,
    '''    const bool canSlave = board->isCanSlave();''',
    '''    const bool canSlave = board->isCanSlave();
    if (trialSafeMode && canSlave) {
        ESP_LOGE(TAG, "CAN slave in trial lockout requires serial recovery");
        vTaskSuspend(nullptr);
    }''')
replace_once(MAIN,
    '''        xTaskCreatePSRAM(POWER_MANAGEMENT_MODULE.taskWrapper, "power mangement", 8192, (void *) &POWER_MANAGEMENT_MODULE, 10, NULL);
        SYSTEM_MODULE.setStartupDone();

        setup_network(board->hasEthernet());''',
    '''        // Keep the regulator management task stopped in safe mode:
        // initBoard() leaves ASIC enable and LDO pins LOW.
        if (!trialSafeMode) {
            xTaskCreatePSRAM(POWER_MANAGEMENT_MODULE.taskWrapper, "power mangement", 8192, (void *) &POWER_MANAGEMENT_MODULE, 10, NULL);
        }
        SYSTEM_MODULE.setStartupDone();

        setup_network(board->hasEthernet());
        if (trialSafeMode) {
            // OTP and SNTP are normally initialized only in the mining branch.
            // Recovery mode must initialize them before authenticated release.
            if (!otp.init()) {
                ESP_LOGE(TAG, "OTP init failed; recovery requires USB service");
                for (;;) vTaskDelay(pdMS_TO_TICKS(10000));
            }
            sntp.start();
            ESP_LOGE(TAG, "Trial lockout: REST available for authenticated clearLockout; ASICs OFF");
            for (;;) vTaskDelay(pdMS_TO_TICKS(10000)); // no ASIC init in this boot
        }''')

SETTINGS = "main/http_server/v2/handler_v2_settings.cpp"
replace_once(SETTINGS,
    '#include <math.h>\n',
    '#include <math.h>\n#include <string.h>\n')
replace_once(SETTINGS,
    '#include "nvs_config.h"\n',
    '#include "nvs_config.h"\n#include "trial_guard.h"\n')
replace_once(SETTINGS,
    '''    doc["apActive"]    = NETWORK.isApActive();

    // --- can ---''',
    '''    doc["apActive"]    = NETWORK.isApActive();
    // An advisory status only; no separate API endpoint exposed.
    {
        TrialGuard::Status state = TrialGuard::status();
        JsonObject trial = doc["tuningTrial"].to<JsonObject>();
        trial["active"] = state.active;
        trial["lockout"] = state.lockout;
        trial["manualRebootRequired"] = state.lockout;
        trial["remainingSeconds"] = state.remaining_seconds;
        trial["originalFrequency"] = state.original_frequency;
        trial["originalCoreVoltage"] = state.original_voltage;
        trial["trialFrequency"] = state.trial_frequency;
        trial["trialCoreVoltage"] = state.trial_voltage;
        trial["rollbackCount"] = state.rollback_count;
        trial["lastReason"] = state.last_reason;
        trial["downwardOnly"] = true;
    }

    // --- can ---''')
replace_once(SETTINGS,
    '''    esp_err_t err = getJsonData(req, doc);
    if (err != ESP_OK) {
        return err;
    }

    // --- network ---''',
    '''    esp_err_t err = getJsonData(req, doc);
    if (err != ESP_OK) {
        return err;
    }

    // If OTP is configured in NVS but initialization has not completed,
    // reject settings writes rather than trusting an uninitialized OTP object.
    if (Config::isOTPEnabled() && !otp.isEnabled()) {
        return httpd_resp_send_err(req, HTTPD_401_UNAUTHORIZED,
                                   "OTP is configured but not initialized");
    }

    // New opt-in supervised trial flow, authenticated by the ORIGINAL
    // local-network permission and OTP checks at the top of this handler.
    if (doc["trialAction"].is<const char*>()) {
        const char* action = doc["trialAction"].as<const char*>();
        const char* failure = "Unknown trial action";
        bool ok = false;
        if (strcmp(action, "begin") == 0) {
            if (!doc["frequency"].is<uint16_t>() ||
                !doc["coreVoltage"].is<uint16_t>() ||
                !doc["trialSeconds"].is<uint32_t>()) {
                return httpd_resp_send_err(req, HTTPD_400_BAD_REQUEST,
                                           "begin requires frequency, coreVoltage, trialSeconds");
            }
            ok = TrialGuard::begin(SYSTEM_MODULE.getBoard(),
                                   doc["frequency"].as<uint16_t>(),
                                   doc["coreVoltage"].as<uint16_t>(),
                                   doc["trialSeconds"].as<uint32_t>(), &failure);
        } else if (strcmp(action, "commit") == 0) {
            ok = TrialGuard::commit(&failure);
        } else if (strcmp(action, "abort") == 0) {
            ok = TrialGuard::abort(&failure);
        } else if (strcmp(action, "clearLockout") == 0) {
            // Deliberate hardware-inspection acknowledgement, in addition
            // to the existing local-network and OTP authorization.
            if (!doc["inspectedHardware"].is<bool>() ||
                !doc["inspectedHardware"].as<bool>()) {
                return httpd_resp_send_err(req, HTTPD_400_BAD_REQUEST,
                                           "inspectedHardware:true acknowledgement required");
            }
            ok = TrialGuard::clearLockout(&failure);
        }
        if (!ok) return httpd_resp_send_err(req, HTTPD_400_BAD_REQUEST, failure);
        return httpd_resp_send_chunk(req, NULL, 0);
    }
    if (TrialGuard::active()) {
        return httpd_resp_send_err(req, HTTPD_400_BAD_REQUEST,
                                   "Normal settings updates blocked during trial");
    }

    // --- network ---''')

print("All v1.1.2 patches applied. Changes are experimental until built and validated.")
