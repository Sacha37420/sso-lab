#!/usr/bin/env python3
"""Double de `kcadm.sh` (Keycloak 26) pour automatisation/relais/keycloak-client.sh.

Appelé par le faux `docker` de essai-keycloak.sh :
    faux-kcadm.py <commande> [options…]
Environnement :
    FAUX_KC_ETAT          fichier JSON de l'état du realm (lu et réécrit)
    FAUX_KC_JOURNAL       journal, une ligne JSON par appel
    FAUX_KC_MDP_ATTENDU   mot de passe admin attendu (pour refuser qu'il passe en argument)
    KC_CLI_PASSWORD       doit être présent (transmis par `docker exec -e KC_CLI_PASSWORD`)

Initialiser un état :
    faux-kcadm.py --initialiser <fichier> [--sans-utilisateur]

Simule seulement ce dont le script a besoin : get / create / update / add-roles / get-roles
sur clients, scopes de client, mappers, rôles realm, utilisateurs, flows, exécutions et
configurations d'authentificateur. Le reste est refusé bruyamment (code 2).
"""
import json
import os
import sys
import uuid

REALM = "ssolab"


def nid():
    return str(uuid.uuid4())


def etat_initial(avec_utilisateur=True):
    scopes = [{"id": nid(), "name": n, "protocol": "openid-connect"} for n in
              ("profile", "email", "roles", "web-origins", "acr", "basic",
               "address", "phone", "microprofile-jwt", "offline_access", "organization")]
    roles = [
        {"id": nid(), "name": "offline_access", "composite": False, "composites": []},
        {"id": nid(), "name": "uma_authorization", "composite": False, "composites": []},
        {"id": nid(), "name": "default-roles-ssolab", "composite": True,
         "composites": ["offline_access", "uma_authorization"]},
    ]
    groups = [{"id": nid(), "name": "developers", "path": "/developers", "realmRoles": []},
              {"id": nid(), "name": "admins", "path": "/admins", "realmRoles": []}]
    users = [{"id": nid(), "username": "sacha", "realmRoles": ["default-roles-ssolab"],
              "groups": [groups[0]["id"], groups[1]["id"]]}]
    if avec_utilisateur:
        users.append({"id": nid(), "username": "relais", "realmRoles": ["default-roles-ssolab"],
                      "groups": [groups[0]["id"]]})
    flows = [{"id": nid(), "alias": "browser", "providerId": "basic-flow", "topLevel": True,
              "builtIn": True, "description": "browser based authentication"}]
    return {"clients": [], "client_scopes": scopes, "default_scopes": {}, "optional_scopes": {},
            "mappers": {}, "roles": roles, "groups": groups, "users": users, "flows": flows,
            "executions": [], "configs": []}


class Erreur(Exception):
    def __init__(self, msg, code=1):
        super().__init__(msg)
        self.code = code


def parse(argv):
    if not argv:
        raise Erreur("faux-kcadm : aucune commande", 2)
    cmd, rest = argv[0], argv[1:]
    o = {"cmd": cmd, "uri": None, "q": [], "flags": set()}
    valeurs = {"--server", "--realm", "--user", "-r", "--target-realm", "-f", "--file",
               "--uusername", "--rolename"}
    interdits = {"--password", "-p", "--secret", "--keystore", "--storepass", "--keypass",
                 "--truststore", "--trustpass", "--token", "-s", "--set", "-b", "--body"}
    drapeaux = {"--no-config", "-i", "--id", "-n", "--no-merge", "--effective"}
    i = 0
    while i < len(rest):
        a = rest[i]
        if a in interdits:
            raise Erreur(f"faux-kcadm : option {a} refusée par le double", 2)
        if a in drapeaux:
            o["flags"].add({"--id": "-i", "--no-merge": "-n"}.get(a, a))
        elif a in valeurs:
            if i + 1 >= len(rest):
                raise Erreur(f"faux-kcadm : {a} sans valeur", 2)
            k = {"--target-realm": "-r", "--file": "-f"}.get(a, a)
            o[k] = rest[i + 1]
            i += 1
        elif a in ("-q", "--query"):
            o["q"].append(rest[i + 1])
            i += 1
        elif a.startswith("-"):
            raise Erreur(f"faux-kcadm : option inconnue {a}", 2)
        elif o["uri"] is None:
            o["uri"] = a
        else:
            raise Erreur(f"faux-kcadm : argument en trop {a}", 2)
        i += 1
    return o


def lire_corps(o):
    if o.get("-f") is None:
        return None
    if o["-f"] != "-":
        raise Erreur("faux-kcadm : seul -f - (entrée standard) est simulé", 2)
    txt = sys.stdin.read()
    try:
        return json.loads(txt)
    except ValueError:
        raise Erreur("faux-kcadm : corps JSON invalide", 2)


def introuvable(uri):
    raise Erreur(f"Resource not found for url: http://localhost:8080/admin/realms/{REALM}/{uri}")


def pub_client(c):
    return {k: v for k, v in c.items()}


def trouver(liste, cle, val):
    for x in liste:
        if x.get(cle) == val:
            return x
    return None


def role_rep(r):
    return {"id": r["id"], "name": r["name"], "composite": r.get("composite", False),
            "clientRole": False, "containerId": REALM}


def roles_effectifs(e, noms):
    vus, pile = [], list(noms)
    while pile:
        n = pile.pop()
        if n in vus:
            continue
        vus.append(n)
        r = trouver(e["roles"], "name", n)
        if r:
            pile.extend(r.get("composites", []))
    return vus


def flow_par_alias(e, alias):
    f = trouver(e["flows"], "alias", alias)
    if f is None:
        raise Erreur(f"Could not find flow with alias {alias}")
    return f


def lister_execs(e, flow_id, niveau=0):
    out = []
    enfants = sorted([x for x in e["executions"] if x["parentFlow"] == flow_id], key=lambda x: x["index"])
    for i, x in enumerate(enfants):
        rep = {"id": x["id"], "requirement": x["requirement"], "level": niveau, "index": i,
               "priority": x["index"] * 10}
        if x["authenticatorFlow"]:
            sf = trouver(e["flows"], "id", x["flowId"])
            rep.update({"displayName": sf["alias"], "description": sf.get("description", ""),
                        "authenticationFlow": True, "flowId": sf["id"], "configurable": False,
                        "requirementChoices": ["REQUIRED", "ALTERNATIVE", "DISABLED", "CONDITIONAL"]})
            out.append(rep)
            out.extend(lister_execs(e, sf["id"], niveau + 1))
        else:
            rep.update({"displayName": x["authenticator"], "providerId": x["authenticator"],
                        "authenticationFlow": False, "configurable": True,
                        "requirementChoices": ["REQUIRED", "ALTERNATIVE", "DISABLED"]})
            if x.get("authenticatorConfig"):
                rep["authenticationConfig"] = x["authenticatorConfig"]
            out.append(rep)
    return out


def arbre_ids(e, flow_id):
    ids = []
    for x in e["executions"]:
        if x["parentFlow"] == flow_id:
            ids.append(x["id"])
            if x["authenticatorFlow"]:
                ids.extend(arbre_ids(e, x["flowId"]))
    return ids


def ajouter_exec(e, parent, **champs):
    idx = len([x for x in e["executions"] if x["parentFlow"] == parent["id"]])
    x = {"id": nid(), "parentFlow": parent["id"], "index": idx, "requirement": "DISABLED",
         "authenticatorFlow": False, "authenticator": None, "flowId": None, "authenticatorConfig": None}
    x.update(champs)
    e["executions"].append(x)
    return x


def creer(o, e, sortie_id):
    uri, corps = o["uri"], lire_corps(o)
    p = uri.split("/")
    if corps is None:
        raise Erreur("faux-kcadm : create sans corps", 2)
    if uri == "clients":
        if trouver(e["clients"], "clientId", corps.get("clientId")):
            raise Erreur(f"Client {corps.get('clientId')} already exists")
        c = {"id": nid(), "enabled": True, "attributes": {}, "redirectUris": [], "webOrigins": [],
             "publicClient": False, "standardFlowEnabled": True, "directAccessGrantsEnabled": True,
             "implicitFlowEnabled": False, "serviceAccountsEnabled": False, "protocol": "openid-connect",
             "authenticationFlowBindingOverrides": {}}
        c.update(corps)
        c["id"] = c.get("id") or nid()
        e["clients"].append(c)
        # Défauts du realm : offline_access n'y est volontairement PAS (exercer le rattachement).
        e["default_scopes"][c["id"]] = [s["id"] for s in e["client_scopes"]
                                        if s["name"] in ("profile", "email", "roles", "web-origins", "acr", "basic")]
        e["optional_scopes"][c["id"]] = [s["id"] for s in e["client_scopes"]
                                         if s["name"] in ("address", "phone", "microprofile-jwt")]
        e["mappers"][c["id"]] = []
        return "client", c["id"]
    if len(p) == 4 and p[0] == "clients" and p[2:] == ["protocol-mappers", "models"]:
        if not trouver(e["clients"], "id", p[1]):
            introuvable(uri)
        lst = e["mappers"].setdefault(p[1], [])
        if trouver(lst, "name", corps.get("name")):
            raise Erreur("Protocol mapper exists with same name")
        m = dict(corps)
        m["id"] = nid()
        m["config"] = dict(m.get("config", {}))
        m["config"].setdefault("introspection.token.claim", "true")  # ajouté par KC ≥ 25
        lst.append(m)
        return "protocol mapper", m["id"]
    if uri == "roles":
        if trouver(e["roles"], "name", corps.get("name")):
            raise Erreur(f"Role with name {corps.get('name')} already exists")
        r = {"id": nid(), "name": corps["name"], "description": corps.get("description", ""),
             "composite": False, "composites": []}
        e["roles"].append(r)
        return "role", r["name"]
    if uri == "authentication/flows":
        if trouver(e["flows"], "alias", corps.get("alias")):
            raise Erreur("Flow " + corps.get("alias", "") + " already exists")
        f = {"id": nid(), "alias": corps["alias"], "providerId": corps.get("providerId", "basic-flow"),
             "topLevel": bool(corps.get("topLevel")), "builtIn": bool(corps.get("builtIn")),
             "description": corps.get("description", "")}
        e["flows"].append(f)
        return "flow", f["id"]
    if len(p) == 5 and p[:2] == ["authentication", "flows"] and p[3] == "executions" and p[4] in ("flow", "execution"):
        parent = flow_par_alias(e, p[2])
        if p[4] == "flow":
            if trouver(e["flows"], "alias", corps.get("alias")):
                raise Erreur("New flow alias name already exists")
            sf = {"id": nid(), "alias": corps["alias"], "providerId": corps.get("type", "basic-flow"),
                  "topLevel": False, "builtIn": False, "description": corps.get("description", "")}
            e["flows"].append(sf)
            x = ajouter_exec(e, parent, authenticatorFlow=True, flowId=sf["id"],
                             authenticator=corps.get("provider"))
            return "execution", x["id"]
        if not corps.get("provider"):
            raise Erreur("faux-kcadm : provider manquant", 2)
        x = ajouter_exec(e, parent, authenticator=corps["provider"])
        return "execution", x["id"]
    if len(p) == 4 and p[:2] == ["authentication", "executions"] and p[3] == "config":
        x = trouver(e["executions"], "id", p[2])
        if x is None:
            introuvable(uri)
        cfg = {"id": nid(), "alias": corps.get("alias"), "config": dict(corps.get("config", {}))}
        e["configs"].append(cfg)
        x["authenticatorConfig"] = cfg["id"]
        return "authenticator config", cfg["id"]
    raise Erreur(f"faux-kcadm : create {uri} non simulé", 2)


def lire(o, e):
    uri = o["uri"]
    p = uri.split("/")
    q = dict(kv.split("=", 1) for kv in o["q"])
    if uri == "clients":
        return [pub_client(c) for c in e["clients"]
                if "clientId" not in q or c["clientId"] == q["clientId"]]
    if len(p) == 2 and p[0] == "clients":
        c = trouver(e["clients"], "id", p[1])
        if c is None:
            introuvable(uri)
        return pub_client(c)
    if len(p) == 3 and p[0] == "clients" and p[2] in ("default-client-scopes", "optional-client-scopes"):
        if not trouver(e["clients"], "id", p[1]):
            introuvable(uri)
        cle = "default_scopes" if p[2].startswith("default") else "optional_scopes"
        return [{"id": s["id"], "name": s["name"]} for s in e["client_scopes"]
                if s["id"] in e[cle].get(p[1], [])]
    if len(p) == 4 and p[0] == "clients" and p[2:] == ["protocol-mappers", "models"]:
        if not trouver(e["clients"], "id", p[1]):
            introuvable(uri)
        return e["mappers"].get(p[1], [])
    if uri == "client-scopes":
        return e["client_scopes"]
    if uri == "roles":
        return [role_rep(r) for r in e["roles"]]
    if len(p) == 2 and p[0] == "roles":
        r = trouver(e["roles"], "name", p[1])
        if r is None:
            raise Erreur(f"Could not find role: {p[1]}")
        return role_rep(r)
    if len(p) == 3 and p[0] == "roles" and p[2] == "groups":
        if not trouver(e["roles"], "name", p[1]):
            raise Erreur(f"Could not find role: {p[1]}")
        return [{"id": g["id"], "name": g["name"], "path": g["path"]} for g in e["groups"]
                if p[1] in g.get("realmRoles", [])]
    if uri == "users":
        out = []
        for u in e["users"]:
            if "username" in q:
                if q.get("exact") == "true":
                    if u["username"] != q["username"]:
                        continue
                elif q["username"] not in u["username"]:
                    continue
            out.append({"id": u["id"], "username": u["username"], "enabled": True})
        return out
    if uri == "authentication/flows":
        return [f for f in e["flows"] if f["topLevel"]]
    if len(p) == 4 and p[:2] == ["authentication", "flows"] and p[3] == "executions":
        return lister_execs(e, flow_par_alias(e, p[2])["id"])
    if len(p) == 3 and p[:2] == ["authentication", "config"]:
        c = trouver(e["configs"], "id", p[2])
        if c is None:
            introuvable(uri)
        return c
    raise Erreur(f"faux-kcadm : get {uri} non simulé", 2)


def mettre_a_jour(o, e):
    uri, p = o["uri"], o["uri"].split("/")
    if "-n" not in o["flags"]:
        raise Erreur("faux-kcadm : update sans -n non simulé", 2)
    corps = lire_corps(o)
    if len(p) == 2 and p[0] == "clients":
        c = trouver(e["clients"], "id", p[1])
        if c is None:
            introuvable(uri)
        if corps is None:
            raise Erreur("faux-kcadm : update client sans corps", 2)
        nouveau = dict(corps)
        nouveau["id"] = c["id"]
        e["clients"][e["clients"].index(c)] = nouveau
        return
    if len(p) == 4 and p[0] == "clients" and p[2] == "optional-client-scopes":
        if not trouver(e["clients"], "id", p[1]) or not trouver(e["client_scopes"], "id", p[3]):
            introuvable(uri)
        lst = e["optional_scopes"].setdefault(p[1], [])
        if p[3] not in lst:
            lst.append(p[3])
        return
    if len(p) == 5 and p[0] == "clients" and p[2:4] == ["protocol-mappers", "models"]:
        lst = e["mappers"].get(p[1], [])
        m = trouver(lst, "id", p[4])
        if m is None:
            introuvable(uri)
        nouveau = dict(corps)
        nouveau["id"] = m["id"]
        lst[lst.index(m)] = nouveau
        return
    if len(p) == 4 and p[:2] == ["authentication", "flows"] and p[3] == "executions":
        f = flow_par_alias(e, p[2])
        if not corps or "id" not in corps:
            raise Erreur("faux-kcadm : exécution sans id", 2)
        if corps["id"] not in arbre_ids(e, f["id"]):
            raise Erreur("Illegal execution")
        x = trouver(e["executions"], "id", corps["id"])
        x["requirement"] = corps.get("requirement", x["requirement"])
        return
    raise Erreur(f"faux-kcadm : update {uri} non simulé", 2)


def utilisateur(o, e):
    nom = o.get("--uusername")
    u = trouver(e["users"], "username", nom) if nom else None
    if u is None:
        raise Erreur(f"User not found for username: {nom}")
    return u


def principal(argv):
    if argv[:1] == ["--initialiser"]:
        e = etat_initial(avec_utilisateur="--sans-utilisateur" not in argv)
        with open(argv[1], "w") as fh:
            json.dump(e, fh, indent=1)
        return 0

    mdp = os.environ.get("KC_CLI_PASSWORD")
    attendu = os.environ.get("FAUX_KC_MDP_ATTENDU", "")
    en_argv = bool(attendu) and any(attendu in a for a in argv)
    propre = [a.replace(attendu, "***") if attendu else a for a in argv]
    entree = {"argv": propre, "kc_cli_password": mdp is not None and mdp != "", "mdp_en_argv": en_argv}
    try:
        if en_argv:
            raise Erreur("faux-kcadm : mot de passe passé en argument — refusé", 3)
        if not mdp:
            raise Erreur("faux-kcadm : KC_CLI_PASSWORD absent — refusé", 3)
        if attendu and mdp != attendu:
            raise Erreur("Invalid user credentials", 1)
        o = parse(argv)
        if "--no-config" not in o["flags"]:
            raise Erreur("faux-kcadm : --no-config exigé", 3)
        if o.get("--server") != "http://localhost:8080" or o.get("--realm") != "master" or not o.get("--user"):
            raise Erreur("faux-kcadm : --server http://localhost:8080 --realm master --user … exigés", 3)
        if o.get("-r") != REALM:
            raise Erreur(f"faux-kcadm : -r {REALM} exigé", 3)
        entree["verbe"] = o["cmd"]
        with open(os.environ["FAUX_KC_ETAT"]) as fh:
            e = json.load(fh)
        cmd = o["cmd"]
        ecrire = False
        if cmd == "get":
            print(json.dumps(lire(o, e), indent=2))
        elif cmd == "create":
            sorte, ident = creer(o, e, "-i" in o["flags"])
            print(ident if "-i" in o["flags"] else f"Created new {sorte} with id '{ident}'")
            ecrire = True
        elif cmd == "update":
            mettre_a_jour(o, e)
            ecrire = True
        elif cmd == "add-roles":
            u = utilisateur(o, e)
            r = trouver(e["roles"], "name", o.get("--rolename"))
            if r is None:
                raise Erreur(f"Role not found for name: {o.get('--rolename')}")
            if r["name"] not in u["realmRoles"]:
                u["realmRoles"].append(r["name"])
            ecrire = True
        elif cmd == "get-roles":
            u = utilisateur(o, e)
            noms = list(u["realmRoles"])
            if "--effective" in o["flags"]:
                for gid in u.get("groups", []):
                    g = trouver(e["groups"], "id", gid)
                    noms.extend(g.get("realmRoles", []))
                noms = roles_effectifs(e, noms)
            print(json.dumps([role_rep(trouver(e["roles"], "name", n)) for n in noms], indent=2))
        else:
            raise Erreur(f"faux-kcadm : commande {cmd} non simulée", 2)
        if ecrire:
            with open(os.environ["FAUX_KC_ETAT"], "w") as fh:
                json.dump(e, fh, indent=1)
        entree["code"] = 0
        return 0
    except Erreur as err:
        entree["code"] = err.code
        print(str(err), file=sys.stderr)
        return err.code
    finally:
        j = os.environ.get("FAUX_KC_JOURNAL")
        if j:
            with open(j, "a") as fh:
                fh.write(json.dumps(entree) + "\n")


if __name__ == "__main__":
    sys.exit(principal(sys.argv[1:]))
