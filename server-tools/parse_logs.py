import os
import re
import json


def main():
    log_path = os.path.join(os.path.dirname(__file__), "server.log")

    if not os.path.isfile(log_path):
        print("Log file missing.")
        raise SystemExit(1)

    timestamp_pattern = r"\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}"
    ip_pattern = r"\d{1,3}\.\d{1,3}\.\d{1,3}\.\d{1,3}"

    errors = []

    with open(log_path, "r") as f:
        for line in f:
            if "ERROR" not in line:
                continue
            ts_match = re.search(timestamp_pattern, line)
            ip_match = re.search(ip_pattern, line)
            if ts_match and ip_match:
                errors.append({"timestamp": ts_match.group(), "ip": ip_match.group()})

    output_path = os.path.join(os.path.dirname(__file__), "error_summary.json")
    with open(output_path, "w") as f:
        json.dump(errors, f, indent=4)


if __name__ == "__main__":
    main()
