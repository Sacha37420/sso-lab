# Phase de correction — une seule

Les contrôles de l'orchestrateur ont refusé ta branche (sortie entre `<<<TESTS` et `TESTS>>>`, à la fin
de la mission) : tests rouges, chemin refusé, secret, ou refus de `validate-app.sh`. C'est la **seule**
correction permise : si la branche est encore refusée après, il n'y aura pas de PR.

- Reste sur `relais/{{element}}` (ne recrée pas la branche) et corrige par de **nouveaux commits**.
- Corrige la cause, jamais le test : aucun test existant retiré, sauté ni assoupli.
- Un chemin refusé se retire de la branche (`git checkout <point de départ> -- <chemin>` puis commit).
- Si la sortie montre un défaut de l'environnement de test et non de ton code, ne change rien et dis-le.

Termine par la même ligne `RELAIS-RESULTAT:` qu'à la session principale (résumé mis à jour : il
remplace le précédent dans la PR).
