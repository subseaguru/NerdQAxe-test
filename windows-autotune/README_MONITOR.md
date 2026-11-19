# NerdQAxe++ Monitor — Windows release candidate

This is a MONITORING-ONLY package for NerdQAxe++ / NerdOS v1.1.2.

It does not install miner firmware, modify ASIC frequency/voltage, submit
shares or change mining pool settings. The executable blocks every HTTP
write directed at the miner.

## Starting the monitor

1. Extract the entire Windows ZIP; keep the NerdQAxeMonitor folder together.
2. Double-click NerdQAxeMonitor.exe. Leave the console window running.
3. It opens a browser at http://127.0.0.1:8765 on this Windows PC.
4. Verify your miner's LAN IP, then press Connect & Inspect.
5. Keep the application running for a one-hour monitoring session.
   The controller samples miner telemetry every 60 seconds.
6. Download compact diagnostic summaries from the dashboard when needed.

Closing the browser leaves monitoring running; closing the console stops it.
The monitor is not a service and does not work while the PC is shut down.
The application is unsigned and may trigger Windows SmartScreen. Check the
repository build, downloaded ZIP SHA-256 and publisher before running it.
Never disable antivirus or OS safeguards merely to install the program.

## Telemetry and bounded storage

The Windows bundle writes only selected, compact monitoring information
under %LOCALAPPDATA%\NerdQAxeController\data. The folder is retained when
you replace the executable with a newer version.

The one-minute CSV now stores 10-minute and one-minute hashrate,
input power, ASIC/VR temperatures, computed GH/W, both fan PWM commands
and tach RPM feedback, plus pool state and share counter changes. Main
hashrate/power/temperature tiles update each minute after connection.

UTC hourly and daily summaries are generated from each successful one-minute
observation. The controller retains up to 14 days of hourly buckets and
180 days of daily buckets for up to two miner addresses. The single
baseline_rollups.json file has a strict 256 KiB maximum. Each summary
shows actual sample counts and expected minute counts so missing time
is not confused with normal operation. Valid share deltas are summed
only for comparable monitoring intervals. Summaries persist across restarts
and are included in the downloaded diagnostic ZIP.

When this version is first connected, it also imports up to 60 retained
historical minute readings to seed its baseline, without keeping another
raw-data copy. Existing history is not erased.
No full raw HTTP responses, raw Stratum packets or raw NerdOS scrollback
are persistently collected by this release. Each monitoring CSV is
size-bounded and window-limited; events are compacted automatically.

A prior source-mode installation saved data in the adjacent data directory,
but that directory is NOT automatically migrated to the Windows bundle.
Do not delete either directory until you have saved any desired summaries.

IMPORTANT: pool usernames or passwords entered in the profile editor are
stored locally in plaintext by the original pool configuration code. The
monitor never transmits those credentials during passive subscribe checks.
Treat the Windows account and computer as trusted.

## Additional command line arguments

  NerdQAxeMonitor.exe --miner 192.168.1.171
  NerdQAxeMonitor.exe --port 8765 --no-browser

For support and source code, see:
https://github.com/subseaguru/NerdQAxe-test

This is a software release candidate. A passing Windows simulated-miner
test does not validate any miner's physical shutdown or tuning safeguards.
