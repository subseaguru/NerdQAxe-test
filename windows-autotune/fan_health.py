"""Passive fan-command/tachometer verification for NerdOS NerdQAxe++.

NerdOS exposes thermal.fans[].speed (the *commanded duty percentage*) and
thermal.fans[].rpm (tachometer feedback). These do NOT measure supply voltage
at individual fan connectors. In particular, power.voltage is miner input
voltage, not fan-header voltage; never call a PWM command voltage applied.

Hardware fan presence is not discoverable from this API. A channel at 0 RPM without any prior detected tach signal is classified
*fan presence unverified*, NOT a failure. A no-tach advisory requires the
same channel to have previously reported a valid running tach signal. No fan settings are altered by this code.
"""
import math


CHANNEL_LABELS = {0: "M2 / ASIC fan channel", 1: "M1 / regulator fan channel"}
MIN_COMMANDED_DUTY = 35.0
MIN_RUNNING_RPM = 200
WARNING_STREAK = 3
RECOVERY_STREAK = 2


def fan_readings(dashboard):
    """Validate fan telemetry without propagating untrusted identifiers."""
    thermal = dashboard.get("thermal") if isinstance(dashboard,dict) else None
    raw = thermal.get("fans") if isinstance(thermal,dict) else None
    if not isinstance(raw,list) or len(raw)>4:
        return []
    result=[]
    for index,fan in enumerate(raw):
        if not isinstance(fan,dict):
            return []
        duty, rpm=fan.get("speed"),fan.get("rpm")
        if any(isinstance(x,bool) or not isinstance(x,(int,float)) or
               not math.isfinite(x) for x in (duty,rpm)):
            return []
        if not 0<=duty<=100 or not 0<=rpm<=100000 or not float(rpm).is_integer():
            return []
        result.append(dict(channel=index,
                           label=CHANNEL_LABELS.get(index,f"Fan channel {index}"),
                           commanded_duty_pct=round(float(duty),1),
                           measured_rpm=int(rpm),
                           tach_detected=int(rpm)>=MIN_RUNNING_RPM,
                           fan_header_voltage_v=None))
    return result


class FanHealth:
    """Evidence-only hysteresis; no direct fan or voltage controls."""

    def __init__(self):
        self.reset()

    def reset(self):
        self.streak={}
        self.recovered={}
        self.advisories=set()
        self.observed_running=set()  # Learned actual tach-producing channels.
        self.latest=[]
        self.available=False

    def observe(self,dashboard):
        readings=fan_readings(dashboard)
        events=[]
        if not readings:
            self.available=False
            self.latest=[]
            # Missing feedback is inconclusive; preserve a previously raised
            # no-tach advisory rather than declaring a false recovery.
            self.streak.clear()
            self.recovered.clear()
            return events
        self.available=True
        # A silent/unused connector must not be diagnosed as a stalled fan.
        # Keep previously learned tach presence across a temporary missing
        # reading, but reset it when the user selects a different miner.
        self.latest=readings
        for row in readings:
            ch=row["channel"]
            command=row["commanded_duty_pct"]
            rpm=row["measured_rpm"]
            trying=command>=MIN_COMMANDED_DUTY
            if rpm>=MIN_RUNNING_RPM:
                self.observed_running.add(ch)
            expected=ch in self.observed_running
            no_tach=expected and trying and rpm<MIN_RUNNING_RPM
            if no_tach:
                self.streak[ch]=self.streak.get(ch,0)+1
                self.recovered[ch]=0
                if self.streak[ch]>=WARNING_STREAK and ch not in self.advisories:
                    self.advisories.add(ch)
                    events.append(("warning",
                        f"Fan channel {ch}: commanded duty >= {MIN_COMMANDED_DUTY:.0f}% "
                        f"but RPM < {MIN_RUNNING_RPM} across {WARNING_STREAK} readings. "
                        "Tach response unverified (unused channel, wiring, sensor or stall). "
                        "No fan voltage measurement available."))
            elif trying and rpm>=MIN_RUNNING_RPM:
                self.streak[ch]=0
                self.recovered[ch]=self.recovered.get(ch,0)+1
                if ch in self.advisories and self.recovered[ch]>=RECOVERY_STREAK:
                    self.advisories.remove(ch)
                    events.append(("info",
                        f"Fan channel {ch}: tach RPM detected on two readings; "
                        "prior no-tach advisory cleared."))
            else:
                # Duty below threshold is not proof that the fan could spin;
                # do not clear an active advisory on reduced duty alone.
                self.streak[ch]=0
                self.recovered[ch]=0
            row["observation"]=(
                "tach_detected" if rpm>=MIN_RUNNING_RPM else
                "no_tach_at_command" if no_tach else
                "presence_unverified" if trying else
                "insufficient_drive_to_assess")
            row["fan_presence_confirmed_by_tach"]=expected
            row["advisory_active"]=ch in self.advisories
            row["command_is_voltage_measurement"]=False
        return events

    def public(self):
        return dict(available=self.available,
                    fan_channels=list(self.latest),
                    no_tach_advisories=sorted(self.advisories),
                    observed_running_channels=sorted(self.observed_running),
                    voltage_verification="not_available_from_nerdos_api",
                    command_type="PWM duty %, not measured fan-header voltage")
