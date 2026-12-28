"""Realm du banc, réglé comme le vrai sur ce qui compte ici : annuaire WRITABLE, syncRegistrations, groupes LDAP_ONLY."""
import json, subprocess, sys, time, urllib.error, urllib.parse, urllib.request
B, A = "http://localhost:18080", "/admin/realms/ssolab"
def req(m, p, d=None, h=None):
    h = dict(h or {})
    if isinstance(d, (dict, list)): d = json.dumps(d).encode(); h["Content-Type"] = "application/json"
    with urllib.request.urlopen(urllib.request.Request(B + p, data=d, headers=h, method=m), timeout=60) as r:
        b = r.read(); return (json.loads(b) if b else None), r.headers
for _ in range(240):
    try: req("GET", "/realms/master"); break
    except (OSError, ValueError): time.sleep(1)
def tok(): return {"Authorization": "Bearer " + req("POST", "/realms/master/protocol/openid-connect/token", urllib.parse.urlencode({"grant_type": "password", "client_id": "admin-cli", "username": "admin", "password": "adm"}).encode())[0]["access_token"]}
H = tok()
req("POST", "/admin/realms", {"realm": "ssolab", "enabled": True, "verifyEmail": True, "registrationAllowed": True}, H); H = tok()
rid = req("GET", A, None, H)[0]["id"]
base = "dc=ssolab,dc=local"
ldif = "".join(f"dn: ou={o},{base}\nobjectClass: organizationalUnit\nou: {o}\n\n" for o in ("users", "groups"))
ldif += f"dn: uid=bob,ou=users,{base}\nobjectClass: inetOrgPerson\nuid: bob\ncn: bob\nsn: bob\nmail: bob@x.test\n\n"
ldif += "".join(f"dn: cn={g},ou=groups,{base}\nobjectClass: groupOfNames\ncn: {g}\nmember: uid=bob,ou=users,{base}\n\n" for g in ("developers", "amis"))
for _ in range(30):
    if subprocess.run(["docker", "exec", "-i", "zz-ei-ldap", "ldapadd", "-c", "-x", "-D", f"cn=admin,{base}", "-w", "adm"], input=ldif.encode(), capture_output=True).returncode in (0, 68): break
    time.sleep(1)
one = lambda d: {k: [v] for k, v in d.items()}
lid = req("POST", A + "/components", {"name": "ldap", "providerId": "ldap", "providerType": "org.keycloak.storage.UserStorageProvider", "parentId": rid, "config": one({"enabled": "true", "priority": "0", "editMode": "WRITABLE", "syncRegistrations": "true", "importEnabled": "true", "vendor": "other", "usernameLDAPAttribute": "uid", "rdnLDAPAttribute": "uid", "uuidLDAPAttribute": "entryUUID", "userObjectClasses": "inetOrgPerson, organizationalPerson", "connectionUrl": "ldap://zz-ei-ldap:389", "usersDn": f"ou=users,{base}", "authType": "simple", "bindDn": f"cn=admin,{base}", "bindCredential": "adm", "searchScope": "1", "pagination": "false"})}, H)[1]["Location"].split("/")[-1]
mid = req("POST", A + "/components", {"name": "groups", "providerId": "group-ldap-mapper", "providerType": "org.keycloak.storage.ldap.mappers.LDAPStorageMapper", "parentId": lid, "config": one({"mode": "LDAP_ONLY", "groups.dn": f"ou=groups,{base}", "group.name.ldap.attribute": "cn", "group.object.classes": "groupOfNames", "preserve.group.inheritance": "true", "membership.ldap.attribute": "member", "membership.attribute.type": "DN", "membership.user.ldap.attribute": "uid", "user.roles.retrieve.strategy": "LOAD_GROUPS_BY_MEMBER_ATTRIBUTE", "groups.path": "/", "drop.non.existing.groups.during.sync": "false", "ignore.missing.groups": "false"})}, H)[1]["Location"].split("/")[-1]
print("  realm du banc :", req("POST", f"{A}/user-storage/{lid}/mappers/{mid}/sync?direction=fedToKeycloak", b"", H)[0]["status"])
