"""Новые заявки U-ON без ID в АМО. Без --send только показывает отчёт."""
import argparse
from datetime import date, datetime
import fcntl
import html
import json
import os
from pathlib import Path
import tempfile
import time
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo

FIELD = "208476"
UON_WEB = "https://id39330.u-on.ru/request_edit.php?r_id="
ROOT = Path(__file__).resolve().parents[1]


def environment(path):
    return {key.strip(): value.strip() for line in path.read_text().splitlines()
            for key, separator, value in [line.partition("=")]
            if separator and not key.lstrip().startswith("#")}


class Uon:
    def __init__(self, key):
        self.base = f"https://api.u-on.ru/{key}/"

    def get(self, path):
        for attempt in range(3):
            try:
                with urlopen(self.base + path, timeout=25) as response:
                    body = json.load(response)
                if not isinstance(body, dict) or body.get("error"):
                    raise RuntimeError("U-ON вернул ошибку или неизвестный формат ответа")
                return body
            except HTTPError as error:
                if error.code == 404:
                    return None
                if error.code not in (429, 500, 502, 503, 504) or attempt == 2:
                    raise RuntimeError(f"U-ON: HTTP {error.code}") from None
            except (URLError, TimeoutError, ValueError):
                if attempt == 2:
                    raise RuntimeError("U-ON: нет корректного ответа") from None
            finally:
                time.sleep(0.15)
            time.sleep(2 ** attempt)


def records(body, key):
    value = body.get(key)
    if isinstance(value, dict):
        value = [value] if "id" in value else list(value.values())
    if not isinstance(value, list) or any(not isinstance(row, dict) for row in value):
        raise RuntimeError(f"U-ON: неизвестный формат {key}")
    return value


def missing_amo(request):
    fields = request.get("extended_fields") or []
    if isinstance(fields, dict) and FIELD in fields:
        value = fields[FIELD]
        fields = [{**value, "id": FIELD} if isinstance(value, dict) else {"id": FIELD, "value": value}]
    elif isinstance(fields, dict):
        fields = list(fields.values())
    if not isinstance(fields, list) or any(not isinstance(field, dict) for field in fields):
        raise RuntimeError("U-ON: неизвестный формат дополнительных полей")
    return not any(str(field.get("id")) == FIELD and
                   str(field.get("value") or "").strip() not in ("", "0") for field in fields)


def scan(client, day, manager_ids):
    missing, seen, page = [], set(), 1
    while True:
        body = client.get(f"requests/{day}/{day}/{page}.json")
        if body is None:
            if page > 1:
                raise RuntimeError("U-ON: не получена страница списка заявок")
            break
        rows = records(body, "requests")
        pages = int(body.get("pages_all") or 0)
        if not rows:
            if page < pages:
                raise RuntimeError("U-ON: пустая страница внутри списка заявок")
            break
        if pages < 1:
            raise RuntimeError("U-ON: не указано число страниц списка заявок")
        fresh = {str(row.get("id")) for row in rows} - seen
        if not fresh:
            raise RuntimeError("U-ON: повтор страницы, проверка не завершена")
        for rid in sorted(fresh):
            if not rid.isdigit():
                raise RuntimeError("U-ON: заявка без ID")
            body_detail = client.get(f"request/{rid}.json")
            details = records(body_detail, "request") if body_detail is not None else []
            if len(details) != 1 or str(details[0].get("id")) != rid:
                raise RuntimeError(f"U-ON: не удалось проверить заявку {rid}")
            entry = details[0]
            created = datetime.fromisoformat(str(entry.get("dat") or ""))
            if created.tzinfo is not None:
                created = created.astimezone(ZoneInfo("Asia/Novosibirsk"))
            if (created.date() == day and str(entry.get("manager_id")) in manager_ids
                    and missing_amo(entry)):
                manager = " ".join(str(entry.get(key) or "").strip() for key in
                                   ("manager_surname", "manager_name") if entry.get(key))
                manager = manager or (f"Менеджер #{entry['manager_id']}" if entry.get("manager_id")
                                      else "Ответственный не назначен")
                missing.append({"id": rid, "number": str(entry.get("id_internal") or rid), "manager": manager})
        seen.update(fresh)
        if page >= pages:
            break
        page += 1
    return len(seen), missing


def messages(rows, day):
    heading = f"⚠️ В заявках U-ON нет ID в АМО\nСозданы {day:%d.%m.%Y}\n\n"
    ending = '\n\nОтветственные, добавьте номер соответствующей сделки amoCRM в поле «ID в АМО».'
    lines, ids, size = [], [], len(heading) + len(ending)
    for row in rows:
        line = (f'<a href="{UON_WEB}{row["id"]}">№{html.escape(row["number"])}</a>'
                f' — {html.escape(row["manager"])}')
        if size + len(line) > 3400 and lines:
            yield heading + "\n".join(lines) + ending, ids
            lines, ids, size = [], [], len(heading) + len(ending)
        lines.append(line)
        ids.append(row["id"])
        size += len(line) + 1
    if lines:
        yield heading + "\n".join(lines) + ending, ids


def telegram(config):
    # Используется тот же бот и шлюз, которым Надежда отправляет алерты ОП.
    target = str(config["TELEGRAM_ALERT_CHAT_ID"])
    base = config["WORKER_URL"].rstrip("/")
    token = config["TELEGRAM_ALERT_BOT_TOKEN"]

    def send(text):
        request = Request(f"{base}/bot{token}/sendMessage", data=json.dumps({
            "chat_id": target, "text": text, "parse_mode": "HTML", "disable_web_page_preview": True,
        }).encode(), headers={"Content-Type": "application/json", "User-Agent": "Discovery-UON-Check/1.0"})
        try:
            with urlopen(request, timeout=25) as response:
                answer = json.load(response)
            if answer.get("ok") is not True or not answer.get("result", {}).get("message_id"):
                raise RuntimeError("Telegram не подтвердил отправку")
        except (HTTPError, URLError, TimeoutError, ValueError):
            raise RuntimeError("Не удалось подтвердить отправку в Telegram. Проверьте чат перед повтором") from None
    return target, send


def save(path, state):
    fd, temporary = tempfile.mkstemp(dir=path.parent, prefix=path.name + ".")
    try:
        with os.fdopen(fd, "w") as stream:
            json.dump(state, stream)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def deliver(rows, day, path, target, send):
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with path.with_suffix(".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        state = json.loads(path.read_text()) if path.exists() else {}
        key = f"{day}:{target}"
        sent = set(state.get(key, []))
        count = 0
        for text, ids in messages([row for row in rows if row["id"] not in sent], day):
            send(text)
            sent.update(ids)
            state[key] = sorted(sent)
            save(path, state)
            count += len(ids)
        return count


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--date", type=date.fromisoformat,
                        default=datetime.now(ZoneInfo("Asia/Novosibirsk")).date())
    parser.add_argument("--env", type=Path, required=True, help="Файл с UON_API_KEY")
    parser.add_argument("--bot-config", type=Path, help="Конфигурация бота алертов Надежды")
    parser.add_argument("--state", type=Path, default=ROOT / "logs/uon-amo-alerts.json")
    parser.add_argument("--send", action="store_true")
    args = parser.parse_args(argv)
    try:
        env = environment(args.env)
        key = env.get("UON_API_KEY")
        if not key:
            raise RuntimeError("Не настроен UON_API_KEY")
        manager_ids = {value.strip() for value in env.get("UON_AMO_MANAGER_IDS", "").split(",") if value.strip()}
        if not manager_ids or any(not value.isascii() or not value.isdigit() or int(value) <= 0
                                  for value in manager_ids):
            raise RuntimeError("Не настроен список ответственных UON_AMO_MANAGER_IDS")
        checked, rows = scan(Uon(key), args.date, manager_ids)
        print(f"{args.date}: проверено {checked}, без AMO ID в выбранной группе {len(rows)}", flush=True)
        if args.send:
            if not args.bot_config:
                raise RuntimeError("Для отправки нужен --bot-config")
            import yaml
            target, send = telegram(yaml.safe_load(args.bot_config.read_text()))
            count = deliver(rows, args.date, args.state, target, send)
            print(f"Отправлено новых пунктов в чат ОП: {count}")
        else:
            for text, _ in messages(rows, args.date):
                print(text)
        return 0
    except Exception as error:
        # URL U-ON содержит ключ. Тексты сетевых исключений никогда не печатаются.
        print(f"Проверка U-ON не завершена: {type(error).__name__}", flush=True)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
