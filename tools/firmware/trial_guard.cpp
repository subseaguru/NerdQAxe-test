#include "trial_guard.h"

#include <string.h>
#include <algorithm>
#include <cmath>
#include "nvs.h"
#include "nvs_config.h"
#include "esp_err.h"
#include "esp_log.h"
#include "esp_timer.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "freertos/semphr.h"
#include "boards/board.h"
#include "system.h"
#include "global_state.h"

namespace TrialGuard {
namespace {

constexpr uint32_t MAGIC = 0x53514731u; // "SQG1"
constexpr const char* NAMESPACE = "sq_trial_v1";
constexpr const char* KEY = "pending";
constexpr uint32_t MIN_TRIAL_SECS = 1200;
constexpr uint32_t MAX_TRIAL_SECS = 3600;
constexpr int64_t MIN_COMMIT_US = 15LL * 60LL * 1000000LL;
// Conservative prototype rail; not permission to upgrade original 8A connector.
// Uses the LOWER of the board's own rated maximum and this cap.
constexpr float INPUT_LIMIT_AMPS = 7.8f;
constexpr float MAX_ASIC_TEMP = 60.0f;
constexpr float MAX_VR_TEMP = 65.0f;
constexpr int64_t SENSOR_GRACE_US = 60LL * 1000000LL;

struct Record {
    uint32_t magic;
    uint16_t old_freq;
    uint16_t old_mv;
    uint16_t new_freq;
    uint16_t new_mv;
    uint32_t check;
};

static const char *TAG = "sq_trial_guard";
static SemaphoreHandle_t s_mutex = nullptr;
static bool s_pending = false;
static Record s_record = {};
static int64_t s_started_us = 0;
static int64_t s_deadline_us = 0;
static bool s_watchdog_started = false;
static bool s_lockout = false;
static int64_t s_next_recovery_retry_us = 0;

enum Reason : uint32_t {
    NONE = 0, BOOT_RECOVERY = 1, EXPIRED = 2, CURRENT = 3,
    TEMPERATURE = 4, BOARD_FAULT = 5, SENSOR_MISSING = 6,
    OPERATOR_ABORT = 7, INTERRUPTED_BOOT = 8
};

bool createMutex()
{
    if (!s_mutex) s_mutex = xSemaphoreCreateMutex(); // called at boot before tasks
    return s_mutex != nullptr;
}

struct Guard {
    bool owned;
    Guard() : owned(s_mutex && xSemaphoreTake(s_mutex, pdMS_TO_TICKS(2000)) == pdTRUE) {}
    ~Guard() { if (owned) xSemaphoreGive(s_mutex); }
};

uint32_t check(const Record& r)
{
    // CRC32 over canonical fields. An XOR of frequency/voltage fields
    // could miss compensating two-field corruption in the durable marker.
    const uint32_t fields[] = {
        r.magic, (uint32_t)r.old_freq | ((uint32_t)r.old_mv << 16),
        (uint32_t)r.new_freq | ((uint32_t)r.new_mv << 16)
    };
    uint32_t crc = 0xffffffffu;
    for (uint32_t value : fields) {
        for (int i = 0; i < 4; ++i) {
            crc ^= (value >> (i * 8)) & 0xffu;
            for (int bit = 0; bit < 8; ++bit) {
                crc = (crc >> 1) ^ ((crc & 1u) ? 0xedb88320u : 0u);
            }
        }
    }
    return ~crc;
}

bool valid(const Record& r)
{
    return r.magic == MAGIC && r.check == check(r) &&
           r.old_freq >= 100 && r.old_mv >= 800 &&
           r.new_freq >= 100 && r.new_mv >= 800 &&
           r.new_freq <= r.old_freq && r.new_mv <= r.old_mv;
}

// Returns false on NVS error or corrupt record; missing key is not an error.
bool readRecord(Record* r, bool* found)
{
    *found = false;
    nvs_handle_t nvs;
    esp_err_t e = nvs_open(NAMESPACE, NVS_READWRITE, &nvs);
    if (e != ESP_OK) return false;
    size_t size = sizeof(*r);
    e = nvs_get_blob(nvs, KEY, r, &size);
    nvs_close(nvs);
    if (e == ESP_ERR_NVS_NOT_FOUND) return true;
    if (e != ESP_OK || size != sizeof(*r) || !valid(*r)) return false;
    *found = true;
    return true;
}

bool persistRecord(const Record& r)
{
    nvs_handle_t nvs;
    esp_err_t e = nvs_open(NAMESPACE, NVS_READWRITE, &nvs);
    if (e != ESP_OK) return false;
    e = nvs_set_blob(nvs, KEY, &r, sizeof(r));
    if (e == ESP_OK) e = nvs_commit(nvs);
    nvs_close(nvs);
    return e == ESP_OK;
}

// Persist the audit reason and number of rollbacks in the SAME transaction as
// removal of the pending record. Do not write flash in the 1-second polling loop.
bool clearRecord(Reason reason)
{
    nvs_handle_t nvs;
    esp_err_t e = nvs_open(NAMESPACE, NVS_READWRITE, &nvs);
    if (e != ESP_OK) return false;
    if (reason != NONE) {
        uint32_t count = 0;
        nvs_get_u32(nvs, "rollbacks", &count);
        e = nvs_set_u32(nvs, "rollbacks", count == UINT32_MAX ? count : count + 1);
        if (e == ESP_OK) e = nvs_set_u32(nvs, "last_reason", reason);
    }
    if (e == ESP_OK) e = nvs_erase_key(nvs, KEY);
    if (e == ESP_OK || e == ESP_ERR_NVS_NOT_FOUND) e = nvs_commit(nvs);
    nvs_close(nvs);
    return e == ESP_OK;
}

void audit(uint32_t *count, uint32_t *last)
{
    *count = *last = 0;
    nvs_handle_t nvs;
    if (nvs_open(NAMESPACE, NVS_READONLY, &nvs) != ESP_OK) return;
    nvs_get_u32(nvs, "rollbacks", count);
    nvs_get_u32(nvs, "last_reason", last);
    nvs_close(nvs);
}

bool restoreLocked(Reason reason)
{
    if (!s_pending) return true;
    // If flash write fails, KEEP the pending record, so every reboot retries.
    Config::setAsicFrequency(s_record.old_freq);
    Config::setAsicVoltage(s_record.old_mv);
    const bool durable = Config::flushForTrialGuardSync();
    Board* board = SYSTEM_MODULE.getBoard();
    if (board) board->loadSettings(); // PowerManagementTask applies the values
    if (!durable || !clearRecord(reason)) {
        ESP_LOGE(TAG, "Rollback NOT durably confirmed; pending marker retained");
        return false;
    }
    ESP_LOGW(TAG, "Trial rolled back, reason=%u; restored %uMHz / %umV",
             (unsigned)reason, (unsigned)s_record.old_freq, (unsigned)s_record.old_mv);
    s_pending = false;
    s_started_us = s_deadline_us = 0;
    s_next_recovery_retry_us = 0;
    return true;
}

Reason evaluateFault()
{
    Board* board = SYSTEM_MODULE.getBoard();
    if (!board || SYSTEM_MODULE.getBoardError() != Board::Error::NONE ||
        POWER_MANAGEMENT_MODULE.isShutdown()) return BOARD_FAULT;

    float current = POWER_MANAGEMENT_MODULE.getCurrent() / 1000.0f;
    float max_current = board->getMaxCurrentA();
    if (!std::isfinite(current) || !std::isfinite(max_current)) return SENSOR_MISSING;
    if (current > INPUT_LIMIT_AMPS || (max_current > 0 && current > max_current)) {
        return CURRENT;
    }

    float chip = POWER_MANAGEMENT_MODULE.getChipTempMax();
    float vr = POWER_MANAGEMENT_MODULE.getVRTemp();
    if (!std::isfinite(chip) || !std::isfinite(vr)) return SENSOR_MISSING;
    if (chip >= MAX_ASIC_TEMP || vr >= MAX_VR_TEMP) return TEMPERATURE;
    if (esp_timer_get_time() - s_started_us > SENSOR_GRACE_US &&
        (current <= 0 || chip <= 0 || vr <= 0)) return SENSOR_MISSING;
    return NONE;
}

void latchCriticalLocked(Reason fault)
{
    // Hard shutdown FIRST. No restoration of a potentially higher-power profile.
    s_lockout = true;
    POWER_MANAGEMENT_MODULE.shutdown();
    ESP_LOGE(TAG, "Trial critical fault=%u; ASICs latched OFF; manual recovery needed",
             (unsigned)fault);
    // Diagnostic only. The already-committed pending trial marker is the
    // durable boot interlock even if this audit write fails.
    nvs_handle_t h;
    if (nvs_open(NAMESPACE, NVS_READWRITE, &h) == ESP_OK) {
        if (nvs_set_u32(h, "fault", (uint32_t)fault) == ESP_OK)
            (void)nvs_commit(h);
        nvs_close(h);
    }
}

void watchdogTick()
{
    Guard g;
    if (!g.owned || !s_pending || s_lockout) return;
    if (esp_timer_get_time() < s_next_recovery_retry_us) return;
    Reason fault = evaluateFault();
    if (fault == NONE && esp_timer_get_time() >= s_deadline_us) fault = EXPIRED;
    if (fault != NONE) {
        if (fault != EXPIRED) {
            latchCriticalLocked(fault);
            return;
        }
        ESP_LOGE(TAG, "Trial deadline passed; reverting settings");
        if (!restoreLocked(fault)) {
            s_next_recovery_retry_us = esp_timer_get_time() + 30LL * 1000000LL;
            ESP_LOGE(TAG, "Recovery failed: retrying in 30 s; no further trials allowed");
        }
    }
}

void watchdogTask(void*)
{
    while (true) {
        vTaskDelay(pdMS_TO_TICKS(1000));
        watchdogTick();
    }
}
} // namespace

bool recoverAtBoot()
{
    if (!createMutex()) return false;
    Guard g;
    if (!g.owned) return false;
    Record record = {};
    bool found = false;
    if (!readRecord(&record, &found)) {
        s_lockout = true;
        ESP_LOGE(TAG, "Corrupt/unreadable NVS trial marker; ASIC startup blocked");
        return false;
    }
    if (!found) return true;
    s_record = record;
    s_pending = true;
    s_lockout = true;
    // Fail closed on ANY interrupted trial: the cause of a reboot is unknown.
    // Never enable ASICs with the old, potentially higher-power profile.
    ESP_LOGE(TAG, "Interrupted trial: ASICs blocked, original profile %uMHz/%umV saved",
             (unsigned)record.old_freq, (unsigned)record.old_mv);
    return false;
}

bool startWatchdog()
{
    if (!createMutex()) return false;
    Guard g;
    if (!g.owned) return false;
    if (s_watchdog_started) return true;
    if (xTaskCreate(watchdogTask, "sq_trial_guard", 4096, nullptr, 5, nullptr) != pdPASS) {
        return false;
    }
    s_watchdog_started = true;
    return true;
}

bool active()
{
    // Fail closed: if the guard cannot be inspected, deny ordinary settings
    // updates rather than assuming no trial is active.
    if (!createMutex()) return true;
    Guard g;
    return !g.owned || s_pending || s_lockout;
}

Status status()
{
    Status result = {};
    if (!createMutex()) return result;
    Guard g;
    if (!g.owned) return result;
    result.active = s_pending;
    result.lockout = s_lockout;
    if (s_pending) {
        int64_t remaining = s_deadline_us - esp_timer_get_time();
        result.remaining_seconds = remaining > 0 ? static_cast<uint32_t>((remaining + 999999) / 1000000) : 0;
        result.original_frequency = s_record.old_freq;
        result.original_voltage = s_record.old_mv;
        result.trial_frequency = s_record.new_freq;
        result.trial_voltage = s_record.new_mv;
    }
    audit(&result.rollback_count, &result.last_reason);
    return result;
}

bool begin(Board* board, uint16_t freq, uint16_t mv, uint32_t seconds, const char** error)
{
    if (!createMutex()) { *error = "Trial lock unavailable"; return false; }
    Guard g;
    if (!g.owned) { *error = "Trial busy"; return false; }
    if (s_pending || s_lockout || !s_watchdog_started) { *error = "Trial busy or watchdog absent"; return false; }
    if (!board || seconds < MIN_TRIAL_SECS || seconds > MAX_TRIAL_SECS) {
        *error = "Expected initialized board and 20-60 min deadline"; return false;
    }
    const int old_freq = board->getAsicFrequency();
    const int old_mv = board->getAsicVoltageMillis();
    // Explicitly forbid overclocking or voltage increases in this first version.
    if (freq < 500 || mv < 1120 || freq > old_freq || mv > old_mv ||
        (freq == old_freq && mv == old_mv)) {
        *error = "Only downward frequency/voltage trials are permitted"; return false;
    }
    // No arbitrary PLL frequencies: accept only board-advertised choices,
    // with the saved current value explicitly permitted as the unchanged axis.
    const auto& frequencies = board->getFrequencyOptions();
    const auto& voltages = board->getVoltageOptions();
    if ((freq != old_freq && std::find(frequencies.begin(), frequencies.end(), freq) == frequencies.end()) ||
        (mv != old_mv && std::find(voltages.begin(), voltages.end(), mv) == voltages.end()) ||
        !board->validateFrequency(freq) || !board->validateVoltage(mv / 1000.0f)) {
        *error = "Unsupported board frequency or voltage"; return false;
    }
    if (POWER_MANAGEMENT_MODULE.isShutdown() ||
        SYSTEM_MODULE.getBoardError() != Board::Error::NONE ||
        evaluateFault() != NONE) {
        *error = "Existing power, temperature, sensor or board fault"; return false;
    }
    Record rec = {MAGIC, (uint16_t)old_freq, (uint16_t)old_mv, freq, mv, 0};
    rec.check = check(rec);
    if (!persistRecord(rec)) {
        *error = "Could not store durable rollback marker; settings unchanged"; return false;
    }
    s_record = rec;
    s_pending = true;
    s_started_us = esp_timer_get_time();
    s_deadline_us = s_started_us + (int64_t)seconds * 1000000LL;
    Config::setAsicFrequency(freq);
    Config::setAsicVoltage(mv);
    Config::flush(); // boot recovery always treats marker as authoritative
    board->loadSettings();
    ESP_LOGW(TAG, "Started guarded LOWER-ONLY trial %uMHz/%umV for %us",
             (unsigned)freq, (unsigned)mv, (unsigned)seconds);
    return true;
}

bool commit(const char** error)
{
    if (!createMutex()) { *error = "Trial lock unavailable"; return false; }
    Guard g;
    if (!g.owned || !s_pending || s_lockout) { *error = "No active unlatched trial"; return false; }
    if (esp_timer_get_time() - s_started_us < MIN_COMMIT_US) {
        *error = "Cannot commit before 15 minutes of supervised stability"; return false;
    }
    if (esp_timer_get_time() >= s_deadline_us || evaluateFault() != NONE) {
        restoreLocked(EXPIRED);
        *error = "Unsafe or expired trial; rollback requested"; return false;
    }
    if (!Config::flushForTrialGuardSync() || !clearRecord(NONE)) {
        *error = "Could not durably commit trial; recovery marker retained"; return false;
    }
    ESP_LOGI(TAG, "Explicitly confirmed tuning trial %uMHz/%umV",
             (unsigned)s_record.new_freq, (unsigned)s_record.new_mv);
    s_pending = false;
    s_started_us = s_deadline_us = 0;
    s_next_recovery_retry_us = 0;
    return true;
}

bool abort(const char** error)
{
    if (!createMutex()) { *error = "Trial lock unavailable"; return false; }
    Guard g;
    if (!g.owned || !s_pending || s_lockout) { *error = "No active unlatched trial"; return false; }
    const Reason fault = evaluateFault();
    if (fault != NONE) {
        latchCriticalLocked(fault);
        *error = "Unsafe trial; ASICs latched off"; return false;
    }
    if (!restoreLocked(OPERATOR_ABORT)) {
        *error = "Rollback not durably confirmed; retry or reboot to recover"; return false;
    }
    return true;
}

#ifdef TRIAL_GUARD_HOST_TEST
// Host-only fault injection hooks: never compiled into production firmware.
void tickForHostTest() { watchdogTick(); }
void resetForHostTest()
{
    s_pending = false;
    s_record = {};
    s_started_us = s_deadline_us = s_next_recovery_retry_us = 0;
    s_watchdog_started = false;
    s_lockout = false;
    s_mutex = nullptr;
}
#endif

// Requires explicit authenticated operator acknowledgement. Does NOT power on
// ASICs: the operator must separately restart after inspection.
bool clearLockout(const char** error)
{
    if (!createMutex()) { *error = "Guard lock unavailable"; return false; }
    Guard g;
    if (!g.owned || !s_lockout || !s_pending) {
        *error = "No recoverable lockout; invalid NVS requires USB service";
        return false;
    }
    if (!valid(s_record)) { *error = "Backup invalid; USB service required"; return false; }
    Config::setAsicFrequency(s_record.old_freq);
    Config::setAsicVoltage(s_record.old_mv);
    if (!Config::flushForTrialGuardSync() || !clearRecord(INTERRUPTED_BOOT)) {
        *error = "Could not persist recovery; marker retained"; return false;
    }
    s_pending = false;
    // Keep in-RAM lockout until a completely separate operator reboot.
    ESP_LOGW(TAG, "Recovery acknowledged; original profile saved; manual REBOOT required");
    return true;
}

} // namespace TrialGuard
