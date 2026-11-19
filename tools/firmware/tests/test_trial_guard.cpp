// Execute the actual trial_guard.cpp with a deterministic in-memory ESP-IDF
// shim. No flash hardware, network, or mining device is accessed.
#include "host_shim.h"
#include "trial_guard.h"
#include <cmath>
#include <cstring>
#include <iostream>
#include <limits>
#include <map>
#include <optional>
#include <stdexcept>
#include <string>
#include <utility>
#include <vector>

FakeSystem SYSTEM_MODULE;
FakePower POWER_MANAGEMENT_MODULE;

namespace {
using Bytes = std::vector<uint8_t>;
struct Session {
    std::string ns;
    std::map<std::string, std::optional<Bytes>> pending;
};
std::map<std::string, Bytes> flash;
std::map<unsigned, Session> sessions;
unsigned next_handle = 1;
bool fail_nvs_commit = false;
bool fail_config_flush = false;
bool fail_mutex_take = false;
int64_t clock_us = 0;
uint16_t current_freq = 600, current_mv = 1150;
uint16_t stored_freq = 600, stored_mv = 1150;
Board board;
int passed = 0;

std::string keypath(unsigned handle, const char* key) {
    return sessions.at(handle).ns + "/" + key;
}
void require(bool condition, const std::string& reason) {
    if (!condition) throw std::runtime_error(reason);
}
void reset() {
    flash.clear();
    sessions.clear();
    next_handle = 1;
    fail_nvs_commit = fail_config_flush = fail_mutex_take = false;
    clock_us = 0;
    stored_freq = current_freq = 600;
    stored_mv = current_mv = 1150;
    board = Board{};
    SYSTEM_MODULE = FakeSystem{};
    POWER_MANAGEMENT_MODULE = FakePower{};
    TrialGuard::resetForHostTest();
    require(TrialGuard::recoverAtBoot(), "clean boot must succeed");
    SYSTEM_MODULE.board = &board;
    board.loadSettings();
    require(TrialGuard::startWatchdog(), "fake task should start");
}
bool begin(uint16_t f = 550, uint16_t mv = 1140, uint32_t seconds = 1800) {
    const char* why = nullptr;
    return TrialGuard::begin(&board, f, mv, seconds, &why);
}
bool abortTrial() {
    const char* why = nullptr;
    return TrialGuard::abort(&why);
}
bool commitTrial() {
    const char* why = nullptr;
    return TrialGuard::commit(&why);
}
bool clearLockout() {
    const char* why = nullptr;
    return TrialGuard::clearLockout(&why);
}
bool hasPendingMarker() {
    return flash.count("sq_trial_v1/pending") != 0;
}
void simulateAsyncConfigFlush() {
    stored_freq = current_freq;
    stored_mv = current_mv;
}
// Reboot: all RAM state is discarded; only committed "flash" remains.
// Just as in production, the recovery function runs with no board attached.
bool powerCycle() {
    SYSTEM_MODULE.board = nullptr;
    current_freq = stored_freq;
    current_mv = stored_mv;
    TrialGuard::resetForHostTest();
    POWER_MANAGEMENT_MODULE = FakePower{}; // MCU reboot resets RAM and power manager
    bool ok = TrialGuard::recoverAtBoot();
    if (!ok) return false;
    board = Board{};
    SYSTEM_MODULE.board = &board;
    board.loadSettings();
    return TrialGuard::startWatchdog();
}
void acknowledgeAndReboot() {
    require(!powerCycle(), "interrupted trial must block ASIC boot");
    require(TrialGuard::status().lockout, "boot lockout absent");
    require(hasPendingMarker(), "durable recovery marker lost");
    require(clearLockout(), "operator recovery acknowledgement failed");
    require(TrialGuard::status().lockout, "ack unexpectedly enabled ASICs");
    require(!hasPendingMarker(), "marker still present after acknowledgement");
    require(powerCycle(), "operator-authorized restart failed");
}
void run(const char* name, void(*test)()) {
    reset();
    test();
    ++passed;
    std::cout << "[PASS] " << name << '\n';
}
} // namespace

esp_err_t nvs_open(const char* ns, int, nvs_handle_t* h) {
    *h = next_handle++;
    sessions[*h] = {ns, {}};
    return ESP_OK;
}
esp_err_t nvs_get_blob(nvs_handle_t h, const char* key, void* out, size_t* len) {
    auto it = flash.find(keypath(h, key));
    if (it == flash.end()) return ESP_ERR_NVS_NOT_FOUND;
    size_t n = it->second.size();
    if (out && *len < n) return ESP_FAIL;
    if (out && n) std::memcpy(out, it->second.data(), n);
    *len = n;
    return ESP_OK;
}
esp_err_t nvs_set_blob(nvs_handle_t h, const char* key, const void* data, size_t len) {
    Bytes bytes(len);
    if (len) std::memcpy(bytes.data(), data, len);
    sessions.at(h).pending[keypath(h, key)] = std::move(bytes);
    return ESP_OK;
}
esp_err_t nvs_get_u32(nvs_handle_t h, const char* key, uint32_t* out) {
    size_t len = sizeof(*out);
    return nvs_get_blob(h, key, out, &len);
}
esp_err_t nvs_set_u32(nvs_handle_t h, const char* key, uint32_t value) {
    return nvs_set_blob(h, key, &value, sizeof(value));
}
esp_err_t nvs_erase_key(nvs_handle_t h, const char* key) {
    auto k = keypath(h, key);
    if (!flash.count(k)) return ESP_ERR_NVS_NOT_FOUND;
    sessions.at(h).pending[k] = std::nullopt;
    return ESP_OK;
}
esp_err_t nvs_commit(nvs_handle_t h) {
    if (fail_nvs_commit) return ESP_FAIL;
    for (auto& [key, value] : sessions.at(h).pending) {
        if (value) flash[key] = *value;
        else flash.erase(key);
    }
    sessions.at(h).pending.clear();
    return ESP_OK;
}
void nvs_close(nvs_handle_t h) { sessions.erase(h); }

int64_t esp_timer_get_time() { return clock_us; }
SemaphoreHandle_t xSemaphoreCreateMutex() { return reinterpret_cast<void*>(uintptr_t(1)); }
int xSemaphoreTake(SemaphoreHandle_t, int) { return fail_mutex_take ? 0 : pdTRUE; }
int xSemaphoreGive(SemaphoreHandle_t) { return pdTRUE; }
int xTaskCreate(TaskFunction_t, const char*, uint32_t, void*, unsigned, TaskHandle_t*) { return pdPASS; }
void vTaskDelay(uint32_t ms) { clock_us += int64_t(ms) * 1000; }

void Board::loadSettings() {
    freq = current_freq;
    voltage = current_mv;
}
namespace Config {
    void setAsicFrequency(uint16_t value) { current_freq = value; }
    void setAsicVoltage(uint16_t value) { current_mv = value; }
    void flush() {} // simulate uncompleted asynchronous NVS write
    bool flushForTrialGuardSync() {
        if (fail_config_flush) return false;
        simulateAsyncConfigFlush();
        return true;
    }
}

int main() {
    try {
        run("clean boot / no pending marker", [] {
            require(!TrialGuard::active(), "unexpected trial");
            require(board.freq == 600 && board.voltage == 1150, "baseline changed");
        });
        run("marker NVS commit fails; candidate remains unapplied", [] {
            fail_nvs_commit = true;
            require(!begin(), "trial accepted with failed NVS commit");
            require(!hasPendingMarker(), "undurable marker unexpectedly visible");
            require(board.freq == 600 && board.voltage == 1150, "settings changed on failed backup");
        });
        run("power cut before async flush enters safe boot until acknowledgement", [] {
            require(begin(), "trial start");
            require(hasPendingMarker(), "backup marker missing");
            require(board.freq == 550 && board.voltage == 1140, "trial not applied");
            acknowledgeAndReboot();
            require(board.freq == 600 && board.voltage == 1150, "original not restored");
        });
        run("power cut after candidate persisted requires manual safe-mode recovery", [] {
            require(begin(), "trial start");
            simulateAsyncConfigFlush();
            require(stored_freq == 550, "candidate not persisted");
            acknowledgeAndReboot();
            require(board.freq == 600 && board.voltage == 1150, "candidate survived recovery");
            require(stored_freq == 600 && stored_mv == 1150, "rollback not durable");
        });
        run("expired trial rolls back without Windows heartbeat", [] {
            require(begin(), "trial start");
            clock_us = 1801LL * 1000000;
            TrialGuard::tickForHostTest();
            require(!TrialGuard::active(), "deadline ignored");
            require(board.freq == 600, "frequency not rolled back");
            require(TrialGuard::status().rollback_count == 1, "missing audit");
        });
        run("overcurrent latches ASICs OFF without increasing frequency", [] {
            require(begin(), "trial start");
            POWER_MANAGEMENT_MODULE.milliamp = 7900;
            TrialGuard::tickForHostTest();
            require(POWER_MANAGEMENT_MODULE.powered_down, "ASIC shutdown not requested");
            require(TrialGuard::active() && TrialGuard::status().lockout, "lockout missing");
            require(board.freq == 550 && board.voltage == 1140, "unsafe higher-power rollback");
            require(hasPendingMarker(), "durable interlock missing");
            require(!abortTrial() && !commitTrial(), "operator bypassed active fault lockout");
        });
        run("VR thermal fault stops ASICs and retains backup marker", [] {
            require(begin(), "trial start");
            POWER_MANAGEMENT_MODULE.vr_temp = 70;
            TrialGuard::tickForHostTest();
            require(POWER_MANAGEMENT_MODULE.powered_down, "VR thermal shutdown missing");
            require(board.voltage == 1140 && TrialGuard::status().lockout, "thermal fault restored higher voltage");
            require(hasPendingMarker(), "backup lost after thermal fault");
        });
        run("NaN sensor causes latched safe shutdown", [] {
            require(begin(), "trial start");
            POWER_MANAGEMENT_MODULE.chip_temp = std::numeric_limits<float>::quiet_NaN();
            TrialGuard::tickForHostTest();
            require(POWER_MANAGEMENT_MODULE.powered_down && TrialGuard::status().lockout, "NaN allowed mining");
            require(board.freq == 550, "invalid sensor restored higher frequency");
        });
        run("failed rollback flush preserves marker", [] {
            require(begin(), "trial start");
            fail_config_flush = true;
            clock_us = 1801LL * 1000000;
            TrialGuard::tickForHostTest();
            require(hasPendingMarker(), "unsafe marker cleared");
            require(TrialGuard::active(), "trial deemed safe after failed flush");
            require(!powerCycle(), "boot succeeded with undurable restore");
            require(hasPendingMarker(), "marker lost on failed boot recovery");
            require(!clearLockout(), "recovery accepted while config NVS write failed");
            fail_config_flush = false;
            require(clearLockout(), "explicit recovery acknowledgement failed");
            require(powerCycle(), "reboot failed after recovery");
            require(!hasPendingMarker() && board.freq == 600, "eventual recovery incorrect");
        });
        run("rollback marker erase fails, next reboot retries", [] {
            require(begin(), "trial start");
            fail_nvs_commit = true;
            clock_us = 1801LL * 1000000;
            TrialGuard::tickForHostTest();
            require(hasPendingMarker(), "marker erased despite failed commit");
            fail_nvs_commit = false;
            acknowledgeAndReboot();
            require(!hasPendingMarker() && board.voltage == 1150, "reboot restore incorrect");
        });
        run("unsupported or upward settings cannot begin a trial", [] {
            require(!begin(625, 1140), "overclock accepted");
            require(!begin(550, 1180), "voltage increase accepted");
            require(!begin(545, 1140), "non-listed PLL accepted");
            require(!begin(550, 1121), "non-listed voltage accepted");
            require(!begin(550, 1140, 120), "short deadline accepted");
            require(!hasPendingMarker(), "failed begin left NVS marker");
        });
        run("early commit denied; after 15 minutes explicit commit persists", [] {
            require(begin(), "trial start");
            require(!commitTrial(), "early commit accepted");
            require(hasPendingMarker(), "marker cleared by early commit");
            clock_us = 16LL * 60LL * 1000000LL;
            require(commitTrial(), "valid commit rejected");
            require(!hasPendingMarker(), "marker remained after commit");
            require(powerCycle(), "reboot failed after commit");
            require(board.freq == 550 && board.voltage == 1140, "approved setting not durable");
        });
        run("operator abort returns to original", [] {
            require(begin(), "trial start");
            require(abortTrial(), "abort failed");
            require(!hasPendingMarker(), "marker not erased on abort");
            require(powerCycle() && board.freq == 600, "abort recovery failed");
        });
        run("corrupt recovery record blocks boot", [] {
            require(begin(), "trial start");
            flash.at("sq_trial_v1/pending")[0] ^= 0xff;
            require(!powerCycle(), "corrupt marker allowed boot");
            require(hasPendingMarker(), "corrupt record was erased");
        });
        run("correlated two-field NVS corruption is rejected", [] {
            require(begin(), "trial start");
            // Original weak XOR checksum would miss equal bit flips in the
            // old and new frequency fields; a CRC must reject this.
            auto& blob = flash.at("sq_trial_v1/pending");
            require(blob.size() >= 16, "unexpected record size");
            blob[4] ^= 0x01; // old frequency low byte
            blob[8] ^= 0x01; // new frequency low byte
            require(!powerCycle(), "compensating corruption permitted boot");
            require(TrialGuard::status().lockout, "corrupt marker not quarantined");
            require(!clearLockout(), "corrupt record was releaseable");
        });
        run("ASIC thermal trip leaves trial lower profile and powers off", [] {
            require(begin(), "trial start");
            POWER_MANAGEMENT_MODULE.chip_temp = 62;
            TrialGuard::tickForHostTest();
            require(POWER_MANAGEMENT_MODULE.powered_down && TrialGuard::status().lockout,
                    "ASIC thermal trip failed to latch power off");
            require(board.freq == 550 && hasPendingMarker(), "unsafe profile restoration");
        });
        run("board fault triggers hardware shutdown without rollback", [] {
            require(begin(), "trial start");
            SYSTEM_MODULE.boardError = Board::Error::FAILED;
            TrialGuard::tickForHostTest();
            require(POWER_MANAGEMENT_MODULE.powered_down, "board fault did not shut down");
            require(board.freq == 550 && hasPendingMarker(), "board fault lost pending interlock");
        });
        run("missing current sensor after grace period latches shutdown", [] {
            require(begin(), "trial start");
            clock_us = 65LL * 1000000LL;
            POWER_MANAGEMENT_MODULE.milliamp = 0;
            TrialGuard::tickForHostTest();
            require(POWER_MANAGEMENT_MODULE.powered_down && TrialGuard::status().lockout,
                    "invalid current measurement permitted mining");
        });
        run("operator release never restarts ASICs without separate reboot", [] {
            require(begin(), "trial start");
            POWER_MANAGEMENT_MODULE.vr_temp = 71;
            TrialGuard::tickForHostTest();
            require(clearLockout(), "manual release failed");
            require(POWER_MANAGEMENT_MODULE.powered_down, "release unexpectedly powered on ASIC");
            require(TrialGuard::status().lockout, "release prematurely cleared runtime lockout");
            require(!begin(), "trial began during release lockout");
            require(powerCycle(), "explicit restart failed");
            require(!TrialGuard::status().lockout, "new boot remains incorrectly latched");
        });
        run("manual recovery cannot be invoked without a lockout", [] {
            require(!clearLockout(), "clearLockout succeeded without interrupted trial");
        });
        run("critical fault survives reboot as safe-mode lockout", [] {
            require(begin(), "trial start");
            POWER_MANAGEMENT_MODULE.vr_temp = 71;
            TrialGuard::tickForHostTest();
            require(POWER_MANAGEMENT_MODULE.powered_down, "fault never shut down ASICs");
            require(!powerCycle(), "reboot unexpectedly restarted mining");
            require(TrialGuard::status().lockout && hasPendingMarker(), "reboot did not retain interlock");
            require(clearLockout(), "explicit operator release failed");
            require(powerCycle(), "authorized restart failed");
            require(board.freq == 600, "wrong baseline after authorized release");
        });
        run("critical fault audit NVS failure still blocks reboot", [] {
            require(begin(), "trial start");
            POWER_MANAGEMENT_MODULE.milliamp = 8100;
            fail_nvs_commit = true;
            TrialGuard::tickForHostTest();
            require(POWER_MANAGEMENT_MODULE.powered_down, "flash failure prevented shutdown");
            require(hasPendingMarker(), "NVS pending marker unexpectedly lost");
            fail_nvs_commit = false;
            require(!powerCycle(), "audit failure permitted unsafe boot");
        });
        run("operator abort under active fault latches ASICs off", [] {
            require(begin(), "trial start");
            POWER_MANAGEMENT_MODULE.vr_temp = 75;
            require(!abortTrial(), "abort accepted while dangerously hot");
            require(POWER_MANAGEMENT_MODULE.powered_down && TrialGuard::status().lockout,
                    "abort did not initiate safe shutdown");
            require(board.freq == 550 && board.voltage == 1140, "abort restored higher-power profile");
        });
        run("lock unavailability denies settings mutations", [] {
            require(begin(), "trial start");
            fail_mutex_take = true;
            require(TrialGuard::active(), "lock failure incorrectly returned inactive");
            require(!abortTrial(), "abort succeeded without lock");
            fail_mutex_take = false;
        });
        run("normal settings can be read while trial is active", [] {
            require(begin(), "trial start");
            auto state = TrialGuard::status();
            require(state.active && state.original_frequency == 600 &&
                    state.trial_frequency == 550, "status does not reflect live trial");
        });
        std::cout << "[OK] " << passed << " deterministic firmware fault tests passed\n";
        return 0;
    } catch (const std::exception& ex) {
        std::cerr << "[FAIL] " << ex.what() << '\n';
        return 1;
    }
}
