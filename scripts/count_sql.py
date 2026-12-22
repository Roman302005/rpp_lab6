"""Число SQL-запросов при выполнении запроса А (по журналу контейнера api).

python scripts/count_sql.py
"""
import json
import re
import subprocess
import time
import urllib.request

URL = "http://localhost:8000/graphql"
QUERY_A = """
query A($status: OrderStatus) {
  orders(status: $status) {
    id status total customerName
    restaurant { name }
    items { quantity price dish { name } }
  }
}"""
SQL_LINE = re.compile(r"sqlalchemy\.engine\.Engine (SELECT|INSERT|UPDATE|DELETE)\b")


def api_log() -> list[str]:
    out = subprocess.run(["docker", "compose", "logs", "--no-log-prefix", "api"],
                         capture_output=True, text=True, encoding="utf-8", check=True)
    return out.stdout.splitlines()


def run_query(status: str | None) -> int:
    body = json.dumps({"query": QUERY_A, "variables": {"status": status}}).encode()
    request = urllib.request.Request(URL, body, {"Content-Type": "application/json"})
    with urllib.request.urlopen(request) as response:
        return len(json.load(response)["data"]["orders"])


def wait_api(seconds: int = 30) -> None:
    for _ in range(seconds):
        try:
            urllib.request.urlopen(URL + "?query=%7B__typename%7D")
            return
        except OSError:
            time.sleep(1)
    raise SystemExit("api не отвечает")


def main() -> None:
    wait_api()
    print(f"{'Состояние':<12}{'Заказов':>9}{'SQL-запросов':>14}")
    for status in ("CANCELLED", "READY", None):
        before = len(api_log())
        orders = run_query(status)
        time.sleep(1)                      # журнал контейнера пишется с задержкой
        new_lines = api_log()[before:]
        count = sum(1 for line in new_lines if SQL_LINE.search(line))
        print(f"{status or 'не указано':<12}{orders:>9}{count:>14}")


if __name__ == "__main__":
    main()
