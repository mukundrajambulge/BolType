"""Runs on the user's own server, started by BolType over SSH. Sends a finished note to the user's own Telegram chat with their bot.
The bot's token stays in the bot's own .env file on the server; it is never sent to the PC, printed or put on a command line.

In:  one line {"message": ..., "name": "Title.txt", "file": ...} or {"check": true}.   Out: one line {"text": ...} or {"error": ...}"""
import json
import os
import select
import sys
import urllib.error
import urllib.request
import uuid


def settings():
    d = {}
    with open(os.path.expanduser("~/telegram-bridge/.env"), encoding="utf-8") as f:
        for line in f:
            if "=" in line and not line.startswith("#"):
                k, v = line.strip().split("=", 1)
                d[k] = v.strip().strip("\"'")
    return d["TELEGRAM_BOT_TOKEN"], d["ALLOWED_USER_IDS"].split(",")[0].strip()


def call(method, fields, file=None):
    token, _ = settings()
    mark = uuid.uuid4().hex
    body = b"".join(f'--{mark}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode() for k, v in fields.items())
    if file:
        name = file[0].replace('"', "").replace("\r", "").replace("\n", " ")
        body += f'--{mark}\r\nContent-Disposition: form-data; name="document"; filename="{name}"\r\nContent-Type: text/plain; charset=utf-8\r\n\r\n'.encode() + file[1].encode("utf-8-sig") + b"\r\n"
    body += f"--{mark}--\r\n".encode()
    q = urllib.request.Request(f"https://api.telegram.org/bot{token}/{method}", body, {"Content-Type": f"multipart/form-data; boundary={mark}"})
    with urllib.request.urlopen(q, timeout=30) as r:
        return json.load(r)["result"]


def main():
    print(json.dumps({"ready": True}), flush=True)
    while select.select([sys.stdin], [], [], 300)[0]:
        line = sys.stdin.buffer.readline()
        if not line:
            break
        try:
            q = json.loads(line)
            chat = settings()[1]
            if q.get("check"):
                bot, me = call("getMe", {"x": 1}), call("getChat", {"chat_id": chat})
                out = {"text": f"{bot['first_name']} -> {me['type']}"}
            else:
                message = q["message"]
                call("sendMessage", {"chat_id": chat, "text": message if len(message) < 4000 else message[:3990] + "…"})
                if q.get("file"):
                    call("sendDocument", {"chat_id": chat}, (q["name"], q["file"]))
                out = {"text": "sent"}
        except urllib.error.HTTPError as e:
            out = {"error": f"Telegram said {e.code}"}
        except Exception as e:
            out = {"error": type(e).__name__}  # not the message: it could hold the address with the token
        print(json.dumps(out), flush=True)


main()
