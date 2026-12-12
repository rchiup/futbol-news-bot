"""Run locally with Python and an authenticated GitHub CLI. Never print credentials."""
import getpass
import json
import subprocess
import sys
from urllib.parse import urlencode
from urllib.request import urlopen, Request
from urllib.error import HTTPError

APP = "2665797190605001"
PAGE = "1610063538850706"
IG = "17841464710644652"
REPO = "rchiup/futbol-news-bot"


def graph(path, token, **params):
    headers = {"Authorization": "Bearer " + token} if token else {}
    request = Request("https://graph.facebook.com/v27.0/" + path + "?" + urlencode(params),
                      headers=headers)
    with urlopen(request, timeout=25) as response:
        return json.load(response)


def prepare(user, secret):
    long_user = graph("oauth/access_token", None, grant_type="fb_exchange_token",
                      client_id=APP, client_secret=secret, fb_exchange_token=user)["access_token"]
    result = {}
    after = None
    for _ in range(10):
        batch = graph("me/accounts", long_user, fields="id,access_token", limit=100,
                      **({"after": after} if after else {}))
        for page in batch["data"]:
            pid = page["id"]
            if pid not in (PAGE, "321951794345631"):
                continue
            token = page["access_token"]
            info = graph("debug_token", token, input_token=token)["data"]
            if not info.get("is_valid") or info.get("expires_at") != 0 or str(info.get("app_id")) != APP:
                raise ValueError("Meta no entregó una credencial de página duradera.")
            if graph("me", token, fields="id")["id"] != pid:
                raise ValueError("Página incorrecta.")
            required = {"pages_read_engagement", "pages_show_list", "pages_manage_posts"} if pid == PAGE else {"instagram_basic", "instagram_content_publish"}
            missing = required - set(info.get("scopes", []))
            if missing:
                raise ValueError("Faltan permisos " + ", ".join(sorted(missing)))
            if pid == PAGE:
                result["FB_PAGE_ACCESS_TOKEN"] = token
            else:
                profile = graph(IG, token, fields="id,username")
                if profile["id"] != IG or profile["username"].lower() != "chaofelicevich":
                    raise ValueError("Instagram incorrecto.")
                result["IG_ACCESS_TOKEN"] = token
        if len(result) == 2:
            return result
        paging = batch.get("paging", {})
        after = paging.get("cursors", {}).get("after")
        if not paging.get("next") or not after:
            break
    raise ValueError("Autoriza Chaofelicevich y Chiu Store en futnews.")


if __name__ == "__main__":
    if not sys.stdin.isatty():
        sys.exit("Usa una terminal interactiva.")
    try:
        subprocess.run(["gh", "auth", "status", "--hostname", "github.com"], check=True,
                       capture_output=True)
        tokens = prepare(getpass.getpass("Token de usuario de futnews: "),
                         getpass.getpass("Clave secreta de futnews: "))
        for name, value in tokens.items():
            subprocess.run(["gh", "secret", "set", name, "--repo", REPO],
                           input=value, text=True, check=True, capture_output=True)
            print(name, "actualizado")
    except HTTPError as exc:
        sys.exit(f"Meta rechazó la solicitud HTTP {exc.code}. Revisa permisos y credenciales.")
    except (OSError, subprocess.SubprocessError, KeyError, TypeError, json.JSONDecodeError):
        sys.exit("No se completó la renovación. Revisa la conexión, gh auth login y el acceso al repo.")
    except ValueError as exc:
        sys.exit(str(exc) if type(exc) is ValueError else "Respuesta inválida.")
