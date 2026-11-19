"""Windows read-only monitor executable entry point.

Never enable tuning in the packaged release; the API layer rejects all miner
writes even if a UI or POST client tries to invoke a tuning endpoint.
"""
import autotune


def main():
    autotune.MONITOR_ONLY = True
    autotune.main()


if __name__ == "__main__":
    main()
