# Source : une PR de nuit ouverte

L'élément est une **PR de relecture de nuit** encore ouverte (branche `auto/…`), corps et
commentaires du propriétaire dans les données. Le point de départ est la tête de cette branche :
ta branche `relais/<id>` **contient** ses commits, et ta PR la remplacera.

À faire, dans cet ordre, en restant petit :
1. Si la branche de nuit est en conflit avec la branche par défaut, fusionne `origin/<branche par
   défaut>` dans ta branche (`git merge` n'est pas permis : utilise `git checkout`/`git restore` et
   des commits ; si le conflit est trop gros, statut `impossible` et explique pourquoi).
2. Applique les **commentaires du propriétaire** sur la PR (données), s'il y en a.
3. Termine les constats de la section « Non corrigé — proposé » du corps de la PR qui sont **sans
   Ⓟ**, de coût S, et hors des chemins refusés. Un constat marqué Ⓟ attend une décision : n'y touche
   pas, cite-le dans ton résumé.
4. Si rien de tout cela ne reste à faire, statut `rien_a_faire`.

Dans `resume`, commence par « Reprend la PR de nuit #<n> » et liste ce que tu as ajouté à ses commits.
