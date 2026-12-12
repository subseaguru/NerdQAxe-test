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
5. Leave the monitor running for ongoing history. It samples miner
   telemetry every 60 seconds; an additional supervised hour-long
   baseline is not required if the miner is already validated.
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


## Private phone dashboard (requires Tailscale on PC and phone)

The updated app starts two separate local servers:

* Desktop administration and diagnostics: http://127.0.0.1:8765
* **Read-only phone status:** http://127.0.0.1:8766

The phone service contains no tuning or pool-settings endpoints and does
not reveal the controller's security token, wallet address or mining pool
credentials. Both servers bind ONLY to 127.0.0.1. No phone access is
possible when the Windows controller is closed or the PC is shut down.

1. On the Windows PC, launch this version, connect the miner, and confirm
   that http://127.0.0.1:8766 opens and shows up-to-date readings.
2. Install Tailscale on the PC and your phone. Log both into the same
   private tailnet; check tailnet access policies if you manage multiple users.
3. In Windows PowerShell on the PC, run:

       tailscale serve --bg http://127.0.0.1:8766
       tailscale serve status

   The status command prints the private HTTPS address for your tailnet.
   Open that address in your phone browser while Tailscale is connected.
   Test with mobile cellular data and Wi-Fi disabled on the phone.
4. Set the PC's sleep policy to keep the controller awake during the
   intended monitoring window. The EXE is NOT a background Windows service.

Do NOT use Tailscale Funnel, forward router ports, expose 8765/8766 to
the internet, or publish your private tailnet HTTPS address publicly.
To disable remote sharing, run \`tailscale serve reset\` after confirming
there are no unrelated Serve routes to preserve. Only the read-only phone
port (8766) should be shared.

If port 8766 is already in use, this release prints a warning and the
main desktop monitor continues without phone access.

## Block finds, confirmations, and reward information

The optional SoloPool.org DGB/SHA256d block watcher is disabled until
you configure an HTTPS public JSON API URL from the EXACT pool that your
miner uses. It refuses unrelated hosts, private LAN addresses, redirects
and non-HTTPS URLs. It does not use pool credentials or submit shares.
Use the desktop panel named "Block finder & chain status" to configure
the URL and run the first check. The pool API must return the
\`blocks[]\` shape containing block heights and hashes. A valid public
webpage URL is not necessarily an API URL.

Do not assume the pool address or API endpoint from another SoloPool
provider: SoloPool.org, SoloPool.eu, and other similar names are different
services. If no verified JSON endpoint can be obtained, the rest of the
monitor and private phone dashboard still work normally.

The block tracker distinguishes: (1) pool reported a find;
(2) independently verified as being on DigiByte's main chain; and
(3) the pool's reported miner reward in DGB. A pool reward field does NOT
prove a wallet credit, coinbase maturity, spendability, or a payout.
Those are separate future checks. Failed API queries never mean the ASIC
itself failed.

The history is bounded to 48 block entries and 64 KiB, and can record
new block/verification transitions in the normal compact event log.
Raw API responses and configured URL/wallet are not included in exports
or mobile output. Your configured URL is stored locally in
\`blockwatch_config.json\`; treat your Windows account as trusted.

## Current operational safeguards

All Windows EXE builds remain READ-ONLY: frequency, core voltage, miner
pool settings, and fan controls are never changed by this package.
Remote control, autonomous tuning, remote login, and automatic pool
switching are deliberately absent.

## Additional command line arguments

  NerdQAxeMonitor.exe --miner 192.168.1.171
  NerdQAxeMonitor.exe --port 8765 --no-browser

For support and source code, see:
https://github.com/subseaguru/NerdQAxe-test

This is a software release candidate. A passing Windows simulated-miner
test does not validate any miner's physical shutdown or tuning safeguards.
