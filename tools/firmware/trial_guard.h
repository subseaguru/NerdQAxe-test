#pragma once

// Experimental NerdQAxe++ firmware trial watchdog. Not a replacement for
// physical current protection or the existing power-management safety system.
// All mutations require the existing local-network + OTP settings API checks.
#include <stdint.h>

class Board;

namespace TrialGuard {

struct Status {
    bool active;
    bool lockout; // ASIC power must remain off pending explicit recovery
    uint32_t remaining_seconds;
    uint16_t original_frequency;
    uint16_t original_voltage;
    uint16_t trial_frequency;
    uint16_t trial_voltage;
    uint32_t rollback_count;
    uint32_t last_reason;
};

// Must run after Config::migrate_config() and BEFORE board->loadSettings().
// If an interrupted trial is found, preserve its NVS marker and block mining.
// False means safe-mode boot: bring up network/API only, never initialize ASICs.
bool recoverAtBoot();

// Start once, after BOARD has been initialized and before accepting API trials.
bool startWatchdog();

bool active();
Status status();

// An intentionally downward-only prototype. Requires 20-60 min deadline.
// Saves original settings to independent NVS before touching Config.
bool begin(Board* board, uint16_t frequency, uint16_t voltage,
           uint32_t deadline_seconds, const char** reason);

// Operator explicitly commits after at least 15 min of stable runtime.
bool commit(const char** reason);

// Operator abort restores only during a healthy unlatched trial.
// Critical faults latch ASICs OFF, and interrupted boots require acknowledgement.
bool abort(const char** reason);
// Authenticated acknowledgement; persists original profile, never starts ASICs.
// Requires a separate operator reboot to resume mining.
bool clearLockout(const char** reason);
#ifdef TRIAL_GUARD_HOST_TEST
void tickForHostTest();
void resetForHostTest();
#endif
}
