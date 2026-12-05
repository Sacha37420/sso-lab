# Source : un constat « proposé » d'un rapport de nuit

L'élément est **une** proposition de la section « Non corrigé — proposé » d'un rapport de nuit
(données), sans Ⓟ et de petit coût. Le point de départ est la tête de la branche par défaut.

À faire :
1. Vérifie d'abord que le constat est **toujours vrai** sur la branche par défaut (le code a pu
   changer depuis la nuit). Déjà corrigé ou sans objet : statut `rien_a_faire`, sans commit.
2. Fais le changement proposé, ou mieux s'il est faux, en restant dans son périmètre.
3. Si la raison donnée par la nuit pour ne pas l'avoir fait tient toujours (test existant qui
   l'interdit, chemin refusé, changement fonctionnel visible), statut `impossible` et dis pourquoi.

Dans `resume`, commence par « Constat proposé par la nuit du <date> : » suivi du constat en une phrase.
