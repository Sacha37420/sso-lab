# Source : une décision « Ⓟ » tranchée par le propriétaire

L'élément est une **issue « Ⓟ »** (une question posée au propriétaire, souvent par une relecture de
nuit) qu'il a étiquetée « décidé », avec **sa réponse** dans les données. Le point de départ est la
tête de la branche par défaut.

À faire : appliquer **exactement** ce que dit la réponse du propriétaire, rien de plus, avec les tests
qui le prouvent. Si la réponse est ambiguë, choisis l'interprétation la plus restreinte et dis-le. Si
elle demande ce que le préambule interdit (chemin refusé, contrôle affaibli, déploiement, test
retiré), statut `impossible` et explique ce qui bloque : l'orchestrateur le rapporte sur l'issue.

Dans `resume`, commence par « Applique la décision de l'issue #<n> : » suivi de la décision en une
phrase. La PR fermera l'issue à sa fusion.
