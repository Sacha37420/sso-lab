"""Entrée web — l'interface lab-admin, donc un humain sans IA.

AUCUNE LOGIQUE ICI : chaque route lit ses arguments (chemin, requête, corps JSON)
et appelle l'opération du moteur (`Engine.call`), la même que l'outil MCP
correspondant. Formes des réponses et des erreurs : API.md.

Trois routes n'ont pas d'appelant Keycloak et ne passent donc pas par
`Engine.call` : le webhook GitHub (signature HMAC du projet), le contrôle
d'accès des espaces (cookie de session, appelé par la passerelle), la santé.
"""
from __future__ import annotations

import json
from typing import Any

from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Route

from .auth import Caller
from .engine import Engine, audit
from .errors import LabError

MAX_BODY = 256 * 1024
# `POST /projects` peut porter une graine (seed.py) : 1 600 000 caractères au plus, soit jusqu'à
# 12 octets chacun une fois échappés en JSON (« \\ud83d\\ude00 »), 19,2 Mo. Sa taille réelle est contrôlée
# en caractères par le moteur ; ceci n'est que le plafond du corps brut de cette route.
MAX_BODY_CREATE = 20 * 1024 * 1024
# (automatisation-ui v3, I7) un prompt fait jusqu'à 60 000 caractères, soit jusqu'à 12 octets chacun une fois
# échappés en JSON : 720 000 octets ; sa taille réelle est jugée par auto.sh.
MAX_BODY_PROMPT = 1024 * 1024
# (relais-campagne v1, I1) la spec porte jusqu'à 512 Kio de texte UTF-8 ; échappé en JSON, un octet de contrôle
# devient « \u0001 » (6 octets) : 3 Mio au pire, plus les petits champs. Sa taille réelle est jugée par le moteur.
MAX_BODY_CAMPAIGN = 4 * 1024 * 1024
# Au-delà de la borne d'une route, le reste du corps est lu et jeté, jusqu'à ceci ; plus loin, la
# lecture s'arrête.
DRAIN_MAX = 32 * 1024 * 1024


def error_response(exc: LabError) -> JSONResponse:
    return JSONResponse(exc.body(), status_code=exc.status)


async def read_capped(request: Request, limit: int) -> bytes | None:
    """Corps brut lu par morceaux, ou None s'il dépasse `limit`. Au-delà de la borne, rien n'est gardé
    en mémoire (`request.body()` gardait tout AVANT de comparer — et le webhook est ouvert sans jeton)."""
    chunks: list[bytes] = []
    size = 0
    async for chunk in request.stream():
        size += len(chunk)
        if size <= limit:
            chunks.append(chunk)
        else:
            chunks.clear()
            if size > limit + DRAIN_MAX:
                break
    return b"".join(chunks) if size <= limit else None


def routes(engine: Engine) -> list[Route]:
    async def body(request: Request, limit: int = MAX_BODY) -> dict:
        raw = await read_capped(request, limit)
        if raw is None:
            raise LabError("invalid", "Corps de requête trop volumineux.")
        if not raw:
            return {}
        try:
            data = json.loads(raw)
        except ValueError:
            raise LabError("invalid", "Corps JSON illisible.") from None
        if not isinstance(data, dict):
            raise LabError("invalid", "Un objet JSON est attendu.")
        return data

    def need(data: dict, *keys: str) -> list[Any]:
        missing = [k for k in keys if k not in data]
        if missing:
            raise LabError("invalid", "Champ(s) manquant(s).", reasons=[f"champ manquant : {k}" for k in missing])
        return [data[k] for k in keys]

    def endpoint(fn):
        async def handler(request: Request) -> Response:
            caller = request.scope.get("lab.caller")
            try:
                if not isinstance(caller, Caller):
                    raise LabError("unauthorized", "Jeton requis.")
                return JSONResponse(await fn(request, caller))
            except LabError as exc:
                return error_response(exc)
        return handler

    P = "/mcp/api"
    call = engine.call
    q = lambda r, k, d=None: r.query_params.get(k, d)  # noqa: E731
    app = lambda r: r.path_params["app"]               # noqa: E731

    async def me(r, c): return await call("me", c, as_uid=q(r, "as"))
    async def me_init(r, c): return await call("me_init", c)
    async def smtp_list(r, c): return await call("smtp_list", c, as_uid=q(r, "as"))
    async def smtp_update(r, c): return await call("smtp_update", c, profile_id=r.path_params["pid"], data=await body(r))
    async def smtp_delete(r, c): return await call("smtp_delete", c, profile_id=r.path_params["pid"])
    async def smtp_test(r, c): return await call("smtp_test", c, profile_id=r.path_params["pid"])

    async def project_smtp(r, c):
        d = await body(r)
        (profile,) = need(d, "profile")
        return await call("project_smtp", c, app=app(r), profile=profile, apply=d.get("apply", "next_deploy"))

    async def smtp_create(request: Request) -> Response:
        """Seule route qui rend 201 (I10)."""
        caller = request.scope.get("lab.caller")
        try:
            if not isinstance(caller, Caller):
                raise LabError("unauthorized", "Jeton requis.")
            return JSONResponse(await call("smtp_create", caller, data=await body(request)), status_code=201)
        except LabError as exc:
            return error_response(exc)

    async def pg_open(r, c): return await call("pgadmin_open", c)
    async def pg_close(r, c): return await call("pgadmin_close", c)
    async def groups(r, c): return await call("groups", c)
    async def devs(r, c): return await call("devs", c)
    flag = lambda r, k: q(r, k, "") in ("1", "true")   # noqa: E731
    async def projects(r, c): return await call("projects", c, as_uid=q(r, "as"), refresh=flag(r, "refresh"))

    async def create(r, c):
        d = await body(r, MAX_BODY_CREATE)
        name, typ, groups_ = need(d, "name", "type", "required_groups")
        return await call("create_project", c, name=name, type=typ, required_groups=groups_,
                          visibility=d.get("visibility", "private"), seed=d.get("seed"))

    async def check_name(r, c):
        (name,) = need(await body(r), "name")
        return await call("check_name", c, name=name)

    async def project(r, c): return await call("project", c, app=app(r), refresh=flag(r, "refresh"))
    async def deploy(r, c): return await call("deploy", c, app=app(r), sha=(await body(r)).get("sha") or "")
    async def commits(r, c): return await call("commits", c, app=app(r))
    async def preview_deploy(r, c): return await call("preview_deploy", c, app=app(r))   # sans corps (I2)
    async def preview_status(r, c): return await call("preview_status", c, app=app(r))
    async def preview_e2e(r, c): return await call("preview_e2e", c, app=app(r))         # sans corps
    async def preview_stop(r, c): return await call("preview_stop", c, app=app(r))
    async def logs(r, c): return await call("logs", c, app=app(r), service=q(r, "service", ""), tail=q(r, "tail", 200))
    async def env_list(r, c): return await call("env_list", c, app=app(r))

    async def env_set(r, c):
        (value,) = need(await body(r), "value")
        return await call("env_set", c, app=app(r), key=r.path_params["key"], value=value)

    async def env_unset(r, c): return await call("env_unset", c, app=app(r), key=r.path_params["key"])
    async def run_all(r, c): return await call("run_all_tests", c)

    # (modules, contrat modules v1, I4) — superutilisateur seul ; aucun outil MCP (D11)
    def module_body(d: dict, allowed: tuple[str, ...]) -> dict:
        unknown = sorted(k for k in d if k not in allowed)
        if unknown:
            raise LabError("invalid", "Champ(s) inconnu(s).", reasons=[f"champ inconnu : {k}" for k in unknown[:10]])
        (mods,) = need(d, "modules")
        return {"modules": mods, "reinstall": d.get("reinstall", False), "with_deps": d.get("with_deps", False),
                **({"settings": d.get("settings")} if "settings" in allowed else {})}

    async def modules(r, c): return await call("modules", c)
    async def module(r, c): return await call("module", c, name=r.path_params["name"], check=flag(r, "check"))
    async def module_plan(r, c):
        return await call("module_plan", c, **module_body(await body(r), ("modules", "reinstall", "with_deps")))
    async def module_install(r, c):
        return await call("module_install", c,
                          **module_body(await body(r), ("modules", "reinstall", "with_deps", "settings")))

    async def env_get(request: Request) -> Response:
        """Valeur d'une variable : comme le mot de passe de la base, jamais mise en cache."""
        caller = request.scope.get("lab.caller")
        headers = {"Cache-Control": "no-store", "Pragma": "no-cache"}
        try:
            if not isinstance(caller, Caller):
                raise LabError("unauthorized", "Jeton requis.")
            return JSONResponse(await call("env_get", caller, app=request.path_params["app"],
                                           key=request.path_params["key"]), headers=headers)
        except LabError as exc:
            return JSONResponse(exc.body(), status_code=exc.status, headers=headers)

    async def sql(r, c):
        (query,) = need(await body(r), "query")
        return await call("sql", c, app=app(r), query=query)

    async def tests(r, c): return await call("run_tests", c, app=app(r))

    async def tickets(r, c):
        d = await body(r)
        title, text = need(d, "title", "body")
        return await call("open_ticket", c, title=title, body=text, scope=d.get("scope", "app"), app=app(r))

    async def auto_deploy(r, c):
        (enabled,) = need(await body(r), "enabled")
        return await call("auto_deploy", c, app=app(r), enabled=enabled)

    async def ws_open(r, c): return await call("workspace_open", c, app=app(r), target=(await body(r)).get("target"))
    async def ws_close(r, c): return await call("workspace_close", c, app=app(r))
    async def job(r, c): return await call("job", c, job_id=r.path_params["job_id"], tail=q(r, "tail", 200))

    # (claude-code-app-builder, I1) — l'espace de l'appelant, en conception ; aucun outil MCP.
    async def design_open(r, c):   # spec_id absent ⇒ None ⇒ 400 « field: spec_id », APRÈS les gardes d'appelant
        return await call("design_workspace_open", c, spec_id=(await body(r)).get("spec_id"))

    async def design_close(r, c): return await call("design_workspace_close", c)

    # (relais, I2) — superutilisateur seul ; aucun outil MCP.
    def deleg(r): return {"app": r.path_params["app"], "uid": r.path_params["uid"]}   # noqa: E306
    async def delegations(r, c): return await call("delegations", c)
    async def delegation_put(r, c): return await call("delegation_put", c, **deleg(r))     # corps vide (ignoré)
    async def delegation_delete(r, c): return await call("delegation_delete", c, **deleg(r))
    async def relais(r, c): return await call("relais", c)
    async def relais_stop(r, c): return await call("relais_stop", c, reason=(await body(r)).get("reason"))
    async def relais_resume(r, c): return await call("relais_resume", c)
    async def relais_observe(r, c): return await call("relais_observe", c)

    # (relais-campagne, contrat v1, I1) — superutilisateur seul ; aucun outil MCP. Le contrat veut une ligne
    # d'audit pour chaque appel ET chaque refus : un corps illisible (refusé avant `Engine.call`) en a une aussi.
    async def campaign_handler(request: Request, op: str, limit: int, args, ok_status: int) -> Response:
        caller = request.scope.get("lab.caller")
        try:
            if not isinstance(caller, Caller):
                raise LabError("unauthorized", "Jeton requis.")
            if not caller.is_superuser:      # 403 AVANT de lire le corps (le moteur refait la garde, et l'audite)
                return JSONResponse(await call(op, caller))
            try:
                d = await body(request, limit)
            except LabError as exc:
                audit(caller.label, op, "", "refused", f"{exc.code} : {exc.detail}", caller.entrance)
                raise
            return JSONResponse(await call(op, caller, **args(d)), status_code=ok_status)
        except LabError as exc:
            return error_response(exc)

    def campaign_args(d: dict) -> dict:
        budget = {"budget": d["budget"]} if "budget" in d else {}    # absent ⇒ défaut 15 ; null ⇒ refusé
        return {"app": d.get("app"), "spec": d.get("spec"), **budget}

    async def relais_campaign(request: Request) -> Response:
        """Rend 202 : la demande est déposée, l'orchestrateur la prendra (I3)."""
        return await campaign_handler(request, "relais_campaign", MAX_BODY_CAMPAIGN, campaign_args, 202)

    async def relais_campaign_stop(request: Request) -> Response:
        return await campaign_handler(request, "relais_campaign_stop", MAX_BODY,
                                      lambda d: {"mode": d.get("mode")}, 200)

    # (automatisation-ui, contrat v2, I5) — superutilisateur seul ; aucun outil MCP.
    async def auto_state(r, c): return await call("auto", c)
    async def auto_journal(r, c):
        return await call("auto_journal", c, passage=r.path_params["passage"], n=q(r, "n"))
    async def auto_pause_put(r, c): return await call("auto_pause_put", c, reason=(await body(r)).get("reason"))
    async def auto_pause_delete(r, c): return await call("auto_pause_delete", c)
    async def auto_calendrier_put(r, c):
        return await call("auto_calendrier_put", c, jours=(await body(r)).get("jours"))
    async def auto_calendrier_delete(r, c): return await call("auto_calendrier_delete", c)
    async def auto_exclus_put(r, c): return await call("auto_exclus_put", c, apps=(await body(r)).get("apps"))
    async def auto_rotation_put(r, c):
        return await call("auto_rotation_put", c, tache=r.path_params["tache"], app=(await body(r)).get("app"))
    async def auto_prompts(r, c): return await call("auto_prompts", c)
    async def auto_prompt_put(r, c):
        return await call("auto_prompt_put", c, nom=r.path_params["nom"], texte=(await body(r, MAX_BODY_PROMPT)).get("texte"))
    async def auto_prompt_delete(r, c): return await call("auto_prompt_delete", c, nom=r.path_params["nom"])
    async def auto_token_put(r, c):
        return await call("auto_token_put", c, cible=r.path_params["cible"], token=(await body(r)).get("token"))

    async def auto_demande_post(request: Request) -> Response:
        """Rend 202 : la demande est déposée, l'hôte la traitera (I3)."""
        caller = request.scope.get("lab.caller")
        try:
            if not isinstance(caller, Caller):
                raise LabError("unauthorized", "Jeton requis.")
            d = await body(request)
            return JSONResponse(await call("auto_demande_post", caller, type=d.get("type"), tache=d.get("tache")),
                                status_code=202)
        except LabError as exc:
            return error_response(exc)

    async def db_password(request: Request) -> Response:
        """Le seul secret que l'API rende : jamais mis en cache, ni par le navigateur ni par un relais."""
        caller = request.scope.get("lab.caller")
        headers = {"Cache-Control": "no-store", "Pragma": "no-cache"}
        try:
            if not isinstance(caller, Caller):
                raise LabError("unauthorized", "Jeton requis.")
            if request.query_params.get("as"):
                raise LabError("forbidden", "Le mot de passe d'une base ne se lit que par son propriétaire.")
            return JSONResponse(await call("database_password", caller), headers=headers)
        except LabError as exc:
            return JSONResponse(exc.body(), status_code=exc.status, headers=headers)

    # ── sans appelant Keycloak ──────────────────────────────────────────────
    async def hook(request: Request) -> Response:
        raw = await read_capped(request, 5 * 1024 * 1024)
        if raw is None:
            return error_response(LabError("invalid", "Corps trop volumineux."))
        try:
            return JSONResponse(await engine.hook(
                request.path_params["app"], request.headers.get("x-github-event", ""),
                request.headers.get("x-hub-signature-256", ""), raw))
        except LabError as exc:
            return error_response(exc)

    async def ws_auth(request: Request) -> Response:
        """Appelé par la passerelle des espaces, pour CHAQUE requête (WebSocket compris).
        200 = laisser passer ; 302 = ticket échangé contre un cookie ; 401 = refus."""
        decision, info = engine.ws_authorize(
            request.headers.get("x-lab-ws-kind", "ws"),
            request.headers.get("x-lab-ws-uid", ""), request.headers.get("x-forwarded-uri", ""),
            request.headers.get("cookie", ""))
        if decision == "ok":
            return Response(status_code=200)
        if decision == "redirect":
            return Response(status_code=302, headers={"Location": info["location"], "Set-Cookie": info["set_cookie"],
                                                      "Cache-Control": "no-store"})
        return JSONResponse({"error": "unauthorized",
                             "detail": "Service fermé ou session expirée — rouvrez-le depuis lab-admin.",
                             "reason": info.get("reason")}, status_code=401, headers={"Cache-Control": "no-store"})

    async def healthz(_request: Request) -> Response:
        return JSONResponse({"ok": True})

    R = lambda path, fn, method: Route(P + path, endpoint(fn), methods=[method])  # noqa: E731
    return [
        R("/me", me, "GET"), R("/me/init", me_init, "POST"),
        Route(P + "/me/database-password", db_password, methods=["GET"]),
        R("/me/pgadmin", pg_open, "POST"), R("/me/pgadmin", pg_close, "DELETE"),
        R("/me/smtp", smtp_list, "GET"), Route(P + "/me/smtp", smtp_create, methods=["POST"]),
        R("/me/smtp/{pid}", smtp_update, "PUT"), R("/me/smtp/{pid}", smtp_delete, "DELETE"),
        R("/me/smtp/{pid}/test", smtp_test, "POST"),
        R("/projects/{app}/smtp", project_smtp, "PUT"),
        R("/groups", groups, "GET"), R("/devs", devs, "GET"),
        R("/projects", projects, "GET"), R("/projects", create, "POST"),
        R("/projects/check-name", check_name, "POST"),
        R("/projects/{app}", project, "GET"),
        R("/projects/{app}/deploy", deploy, "POST"),
        R("/projects/{app}/commits", commits, "GET"),
        R("/projects/{app}/preview", preview_deploy, "POST"), R("/projects/{app}/preview", preview_status, "GET"),
        R("/projects/{app}/preview", preview_stop, "DELETE"),
        R("/projects/{app}/preview/e2e", preview_e2e, "POST"),
        R("/projects/{app}/logs", logs, "GET"),
        R("/projects/{app}/env", env_list, "GET"),
        Route(P + "/projects/{app}/env/{key}", env_get, methods=["GET"]),
        R("/projects/{app}/env/{key}", env_set, "PUT"), R("/projects/{app}/env/{key}", env_unset, "DELETE"),
        R("/tests/run-all", run_all, "POST"),
        R("/modules", modules, "GET"), R("/modules/plan", module_plan, "POST"),
        R("/modules/install", module_install, "POST"), R("/modules/{name}", module, "GET"),
        R("/projects/{app}/sql", sql, "POST"),
        R("/projects/{app}/tests", tests, "POST"),
        R("/projects/{app}/tickets", tickets, "POST"),
        R("/projects/{app}/auto-deploy", auto_deploy, "PUT"),
        R("/projects/{app}/workspace", ws_open, "POST"), R("/projects/{app}/workspace", ws_close, "DELETE"),
        R("/design/workspace", design_open, "POST"), R("/design/workspace", design_close, "DELETE"),
        R("/jobs/{job_id}", job, "GET"),
        R("/delegations", delegations, "GET"),
        R("/delegations/{app}/{uid}", delegation_put, "PUT"), R("/delegations/{app}/{uid}", delegation_delete, "DELETE"),
        R("/relais", relais, "GET"), R("/relais/stop", relais_stop, "POST"),
        R("/relais/resume", relais_resume, "POST"), R("/relais/observe", relais_observe, "POST"),
        Route(P + "/relais/campaign", relais_campaign, methods=["POST"]),
        Route(P + "/relais/campaign/stop", relais_campaign_stop, methods=["POST"]),
        R("/auto", auto_state, "GET"), R("/auto/passages/{passage}/journal", auto_journal, "GET"),
        R("/auto/pause", auto_pause_put, "PUT"), R("/auto/pause", auto_pause_delete, "DELETE"),
        R("/auto/calendrier", auto_calendrier_put, "PUT"), R("/auto/calendrier", auto_calendrier_delete, "DELETE"),
        R("/auto/exclus", auto_exclus_put, "PUT"), R("/auto/rotation/{tache}", auto_rotation_put, "PUT"),
        R("/auto/jetons/{cible}", auto_token_put, "PUT"),
        R("/auto/prompts", auto_prompts, "GET"),
        R("/auto/prompts/{nom}", auto_prompt_put, "PUT"), R("/auto/prompts/{nom}", auto_prompt_delete, "DELETE"),
        Route(P + "/auto/demandes", auto_demande_post, methods=["POST"]),
        Route(P + "/hooks/github/{app}", hook, methods=["POST"]),
        Route(P + "/ws-auth", ws_auth, methods=["GET"]),
        Route("/mcp/healthz", healthz, methods=["GET"]),
    ]


# Chemins servis sans jeton Keycloak (chacun a son propre contrôle, ou n'en demande pas).
def is_open_path(path: str) -> bool:
    return (path in ("/mcp/healthz", "/mcp/api/ws-auth", "/mcp/.well-known/oauth-protected-resource",
                     "/.well-known/oauth-protected-resource", "/.well-known/oauth-protected-resource/mcp")
            or path.startswith("/mcp/api/hooks/github/"))
