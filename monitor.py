
#!/usr/bin/env python3
"""NOL 티켓 취소표 모니터 - Telegram 알림"""

import json
import os
import time
import urllib.request
import urllib.parse
from datetime import datetime, timedelta, timezone

KST = timezone(timedelta(hours=9))

# ===== 공연 설정 =====
GOODS_CODE = "26015983"
GOODS_NAME = "NOL 공연 취소표 알림"

# 임시 회차 코드 - 실제 확인 필요!
PLAY_SEQS = ["001", "002", "003"]

PLAY_SEQ_LABELS = {
    "001": "2027년 1월 22일(금) 19:00",
    "002": "2027년 1월 23일(토) 17:00",
    "003": "2027년 1월 24일(일) 16:00",
}

# ===== 감시 설정 =====
POLL_INTERVAL = int(os.environ.get("POLL_INTERVAL", "30"))
BACKOFF_INTERVAL = int(os.environ.get("BACKOFF_INTERVAL", "300"))
BACKOFF_AFTER = 3
FAILURE_ALERT_AFTER = int(os.environ.get("FAILURE_ALERT_AFTER", "0"))
MAX_RUNTIME_MIN = int(os.environ.get("MAX_RUNTIME_MIN", "350"))

BOT_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "")
CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID", "")

API_URL = (
    "https://api-ticketfront.interpark.com/v1/goods/"
    "{goods}/playSeq/PlaySeq/{seq}/REMAINSEAT"
)

BOOKING_URL = f"https://nol.yanolja.com/ticket/products/{GOODS_CODE}"

HEADERS = {
    "User-Agent": "Mozilla/5.0",
    "Accept": "application/json",
    "Referer": BOOKING_URL,
}


def log(message):
    now = datetime.now(KST).strftime("%Y-%m-%d %H:%M:%S")
    print(f"[{now}] {message}", flush=True)


def send_telegram(message):
    url = f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage"
    data = urllib.parse.urlencode({
        "chat_id": CHAT_ID,
        "text": message,
        "disable_web_page_preview": "true",
    }).encode()

    try:
        req = urllib.request.Request(url, data=data)
        with urllib.request.urlopen(req, timeout=15) as response:
            return json.loads(response.read()).get("ok", False)
    except Exception as e:
        log(f"텔레그램 전송 실패: {e}")
        return False


def fetch_remain(seq):
    url = API_URL.format(goods=GOODS_CODE, seq=seq)
    req = urllib.request.Request(url, headers=HEADERS)

    with urllib.request.urlopen(req, timeout=15) as response:
        data = json.loads(response.read())

    return (data.get("data") or {}).get("remainSeat") or []


def main():
    if not BOT_TOKEN or not CHAT_ID:
        log("텔레그램 토큰 또는 Chat ID가 없습니다.")
        return 1

    last_state = {}
    failures = 0
    failure_alerted = False

    deadline = (
        time.monotonic() + MAX_RUNTIME_MIN * 60
        if MAX_RUNTIME_MIN > 0 else None
    )

    log(f"감시 시작: {GOODS_NAME}")

    # 시작 알림 및 첫 잔여석 조회
    startup_lines = []

    for seq in PLAY_SEQS:
        try:
            remain = fetch_remain(seq)
            current = {
                r.get("seatGradeName", "좌석")
                : int(r.get("remainCnt") or 0)
                for r in remain
            }

            last_state[seq] = current
            total = sum(current.values())

            startup_lines.append(
                f"{PLAY_SEQ_LABELS[seq]}: {total}석"
            )

        except Exception as e:
            startup_lines.append(
                f"{PLAY_SEQ_LABELS[seq]}: 조회 실패"
            )
            log(f"{seq} 첫 조회 실패: {e}")

    send_telegram(
        "🚀 취소표 감시 시작\n"
        + "\n".join(startup_lines)
        + f"\n감시 간격: {POLL_INTERVAL}초"
    )

    while True:
        if deadline and time.monotonic() >= deadline:
            send_telegram("⏹ 취소표 감시가 종료되었습니다.")
            return 0

        cycle_failed = False

        for seq in PLAY_SEQS:
            try:
                remain = fetch_remain(seq)

                current = {
                    r.get("seatGradeName", "좌석")
                    : int(r.get("remainCnt") or 0)
                    for r in remain
                }

                previous = last_state.get(seq, {})

                available = []

                for grade, count in current.items():
                    old_count = previous.get(grade, 0)

                    if count > 0 and (
                        grade not in previous or old_count == 0
                        or count > old_count
                    ):
                        available.append((grade, count))

                if available:
                    lines = [
                        "🎫 취소표 발생!",
                        PLAY_SEQ_LABELS[seq],
                    ]

                    for grade, count in available:
                        lines.append(f"· {grade}: {count}석")

                    lines.append(f"👉 {BOOKING_URL}")

                    send_telegram("\n".join(lines))
                    log(f"{seq} 취소표 알림 발송")

                last_state[seq] = current

            except Exception as e:
                cycle_failed = True
                log(f"{seq} 조회 실패: {e}")

        if cycle_failed:
            failures += 1

            if (
                FAILURE_ALERT_AFTER > 0
                and failures >= FAILURE_ALERT_AFTER
                and not failure_alerted
            ):
                send_telegram(
                    "⚠️ 잔여석 조회가 계속 실패하고 있습니다."
                )
                failure_alerted = True

        else:
            failures = 0
            failure_alerted = False

        if failures >= BACKOFF_AFTER:
            time.sleep(BACKOFF_INTERVAL)
        else:
            time.sleep(POLL_INTERVAL)


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        log("감시 중단")
