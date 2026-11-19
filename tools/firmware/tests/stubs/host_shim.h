#pragma once
// Fake ESP-IDF contract for NATIVE HOST TESTS ONLY.
// This header intentionally provides only symbols used by trial_guard.cpp.
#include <cstdint>
#include <cstddef>
#include <vector>

using esp_err_t = int;
constexpr esp_err_t ESP_OK = 0;
constexpr esp_err_t ESP_FAIL = -1;
constexpr esp_err_t ESP_ERR_NVS_NOT_FOUND = 0x1102;
using nvs_handle_t = unsigned int;
constexpr int NVS_READONLY = 1;
constexpr int NVS_READWRITE = 2;
esp_err_t nvs_open(const char* ns, int mode, nvs_handle_t* handle);
esp_err_t nvs_get_blob(nvs_handle_t handle, const char* key, void* out, size_t* len);
esp_err_t nvs_set_blob(nvs_handle_t handle, const char* key, const void* data, size_t len);
esp_err_t nvs_get_u32(nvs_handle_t handle, const char* key, uint32_t* value);
esp_err_t nvs_set_u32(nvs_handle_t handle, const char* key, uint32_t value);
esp_err_t nvs_erase_key(nvs_handle_t handle, const char* key);
esp_err_t nvs_commit(nvs_handle_t handle);
void nvs_close(nvs_handle_t handle);

int64_t esp_timer_get_time();

using SemaphoreHandle_t = void*;
using TaskFunction_t = void(*)(void*);
using TaskHandle_t = void*;
constexpr int pdTRUE = 1;
constexpr int pdPASS = 1;
inline int pdMS_TO_TICKS(int ms) { return ms; }
SemaphoreHandle_t xSemaphoreCreateMutex();
int xSemaphoreTake(SemaphoreHandle_t, int);
int xSemaphoreGive(SemaphoreHandle_t);
int xTaskCreate(TaskFunction_t, const char*, uint32_t, void*, unsigned, TaskHandle_t*);
void vTaskDelay(uint32_t);
#define ESP_LOGE(...) do {} while (0)
#define ESP_LOGW(...) do {} while (0)
#define ESP_LOGI(...) do {} while (0)

class Board {
public:
    enum class Error { NONE = 0, FAILED = 1 };
    int freq = 600;
    int voltage = 1150;
    float max_current = 8.0f;
    bool validateFrequency(float f) { return f > 0 && f <= 800; }
    bool validateVoltage(float v) { return v >= 0.8f && v <= 1.4f; }
    int getAsicFrequency() { return freq; }
    int getAsicVoltageMillis() { return voltage; }
    float getMaxCurrentA() { return max_current; }
    const std::vector<uint32_t>& getFrequencyOptions() const {
        static const std::vector<uint32_t> choices{500, 515, 525, 550, 575, 590, 600};
        return choices;
    }
    const std::vector<uint32_t>& getVoltageOptions() const {
        static const std::vector<uint32_t> choices{1120, 1130, 1140, 1150, 1160, 1170, 1180, 1190, 1200};
        return choices;
    }
    void loadSettings();
};
namespace Config {
    void setAsicFrequency(uint16_t value);
    void setAsicVoltage(uint16_t value);
    void flush();
    bool flushForTrialGuardSync();
}
struct FakeSystem {
    Board* board = nullptr;
    Board::Error boardError = Board::Error::NONE;
    Board* getBoard() { return board; }
    Board::Error getBoardError() { return boardError; }
};
struct FakePower {
    bool powered_down = false;
    float milliamp = 7550;
    float chip_temp = 49;
    float vr_temp = 52;
    bool isShutdown() { return powered_down; }
    void shutdown() { powered_down = true; }
    float getCurrent() { return milliamp; }
    float getChipTempMax() { return chip_temp; }
    float getVRTemp() { return vr_temp; }
};
extern FakeSystem SYSTEM_MODULE;
extern FakePower POWER_MANAGEMENT_MODULE;
