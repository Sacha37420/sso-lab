"""Socle de l'API — convention `django-angular@3` (contrat socle-v3 I1, I2, I4).

Chaque ligne des tables du contrat a son test : corps d'erreur (400 et 409), décimaux rendus en
chaîne, listes paginées, file de tâches de fond. Les vues de test sont dans
`api/tests/urls_socle.py` (vraies vues DRF, jamais branchées en service).
Ces tests protègent la convention : une app ne les adapte pas, elle ajoute les siens.
"""
import json
import math
from datetime import timedelta
from decimal import Decimal
from io import StringIO
from unittest import mock

from django.core.management import call_command
from django.test import SimpleTestCase, TestCase, override_settings
from django.utils import timezone
from rest_framework.settings import api_settings

from api import taches
from api.erreurs import CODES_409, MSG_DEJA_EN_COURS, MSG_DOUBLON, MSG_UTILISE, Conflit
from api.models import Department, TacheFond
from api.rendu import Encodeur, RenduJSON, decimal_en_chaine
from api.reponses import donnees

URLS = 'api.tests.urls_socle'


class ReglagesTests(SimpleTestCase):
    """Le socle est bien branché par REST_FRAMEWORK (config/settings.py)."""

    def test_reglages_drf(self):
        self.assertEqual(api_settings.EXCEPTION_HANDLER.__module__ + '.' + api_settings.EXCEPTION_HANDLER.__name__,
                         'api.erreurs.gestionnaire')
        self.assertEqual([r.__module__ + '.' + r.__name__ for r in api_settings.DEFAULT_RENDERER_CLASSES],
                         ['api.rendu.RenduJSON'])
        self.assertEqual(api_settings.DEFAULT_PAGINATION_CLASS.__module__ + '.'
                         + api_settings.DEFAULT_PAGINATION_CLASS.__name__, 'api.pagination.Pagination')


# ── I1 — 400 ─────────────────────────────────────────────────────────────────

@override_settings(ROOT_URLCONF=URLS)
class Erreur400Tests(TestCase):
    def _post(self, corps):
        return self.client.post('/saisie/', corps, content_type='application/json')

    def assert400(self, reponse, attendu):
        self.assertEqual(reponse.status_code, 400)
        corps = reponse.json()
        self.assertIsInstance(corps, dict)
        self.assertNotIn('code', corps)
        self.assertEqual(corps, attendu)

    def test_champ_en_erreur(self):
        corps = self._post({'quantite': 0}).json()
        self.assertEqual(list(corps), ['quantite'])
        self.assertIsInstance(corps['quantite'], list)
        self.assertTrue(all(isinstance(m, str) for m in corps['quantite']))

    def test_erreur_hors_champ_du_serialiseur(self):
        self.assert400(self._post({'quantite': 2, 'debut': 5, 'fin': 1}),
                       {'non_field_errors': ['Période incohérente.']})

    def test_champs_imbriques_forme_drf(self):
        from api.tests.urls_socle import Saisie
        saisie = {'quantite': 1, 'lignes': [{'prix': '1.00'}, {'prix': 'abc'}]}
        attendu = Saisie(data=saisie)
        self.assertFalse(attendu.is_valid())
        corps = self._post(saisie).json()
        # Forme standard de DRF, inchangée par le gestionnaire.
        self.assertEqual(corps, json.loads(json.dumps(attendu.errors)))
        self.assertEqual(list(corps), ['lignes'])

    def test_liste_nue_normalisee(self):
        self.assert400(self.client.get('/erreur/liste/'), {'non_field_errors': ['Refus hors champ.']})
        self.assert400(self.client.get('/erreur/liste2/'), {'non_field_errors': ['Premier.', 'Second.']})

    def test_message_seul_d_un_champ_devient_une_liste(self):
        self.assert400(self.client.get('/erreur/dict-chaine/'), {'champ': ['Message seul.']})

    def test_validation_django_d_un_modele(self):
        corps = self.client.get('/erreur/django-modele/').json()
        self.assertEqual(list(corps), ['name'])
        self.assertIsInstance(corps['name'], list)

    def test_validation_django_hors_champ(self):
        self.assert400(self.client.get('/erreur/django-simple/'), {'non_field_errors': ['Refus du modèle.']})
        self.assert400(self.client.get('/erreur/django-all/'),
                       {'non_field_errors': ['Ensemble incohérent.'], 'name': ['Nom requis.']})

    def test_json_illisible(self):
        reponse = self.client.post('/saisie/', '{pas du json', content_type='application/json')
        self.assertEqual(reponse.status_code, 400)
        corps = reponse.json()
        self.assertEqual(list(corps), ['non_field_errors'])
        self.assertIsInstance(corps['non_field_errors'][0], str)


# ── I1 — 409 et autres erreurs ───────────────────────────────────────────────

@override_settings(ROOT_URLCONF=URLS)
class Erreur409Tests(TestCase):
    def assert409(self, reponse, code):
        self.assertEqual(reponse.status_code, 409)
        corps = reponse.json()
        self.assertEqual(corps['code'], code)
        self.assertIsInstance(corps['detail'], str)
        self.assertTrue(corps['detail'])
        return corps

    def test_codes_fermes(self):
        self.assertEqual(CODES_409, ('conflit', 'etat', 'deja_en_cours', 'utilise', 'doublon'))

    def test_conflit_par_defaut(self):
        corps = self.assert409(self.client.get('/erreur/conflit/'), 'conflit')
        self.assertEqual(corps, {'detail': 'Refus métier.', 'code': 'conflit'})

    def test_etat_avec_details(self):
        corps = self.assert409(self.client.get('/erreur/etat/'), 'etat')
        self.assertEqual(corps, {'detail': 'Facture close : modification impossible.', 'code': 'etat',
                                 'statut': 'close'})

    def test_utilise(self):
        for cas in ('utilise', 'utilise-restricted'):
            with self.subTest(cas=cas):
                reponse = self.client.get(f'/erreur/{cas}/')
                corps = self.assert409(reponse, 'utilise')
                self.assertEqual(corps['detail'], MSG_UTILISE)
                self.assertNotIn('texte-secret', reponse.content.decode())

    def test_doublon_message_fixe(self):
        Department.objects.create(name='Valeur-Secrete-42')
        reponse = self.client.post('/doublon/', {'name': 'Valeur-Secrete-42'}, content_type='application/json')
        corps = self.assert409(reponse, 'doublon')
        self.assertEqual(corps, {'detail': MSG_DOUBLON, 'code': 'doublon'})
        self.assertNotIn('Valeur-Secrete-42', reponse.content.decode())
        self.assertEqual(Department.objects.count(), 1)   # la transaction du test reste utilisable

    def test_deja_en_cours_par_une_vraie_vue(self):
        avant = dict(taches.REGISTRE)
        self.addCleanup(lambda: (taches.REGISTRE.clear(), taches.REGISTRE.update(avant)))
        taches.tache('_socle_one_per', one_per='Department')(lambda t: None)
        self.assertEqual(self.client.post('/lancer/7/').status_code, 202)
        corps = self.assert409(self.client.post('/lancer/7/'), 'deja_en_cours')
        self.assertEqual(corps, {'detail': MSG_DEJA_EN_COURS, 'code': 'deja_en_cours'})
        self.assertEqual(self.client.post('/lancer/8/').status_code, 202)   # autre objet : libre

    def test_conflit_mal_construit(self):
        with self.assertRaises(ValueError):
            Conflit('Refus.', code='autre')
        with self.assertRaises(ValueError):
            Conflit('Refus.', code='')
        with self.assertRaises(ValueError):
            Conflit('Refus.', detail='écrase le message')
        with self.assertRaises(TypeError):   # `code` est le paramètre nommé : jamais un détail
            Conflit('Refus.', 'conflit', code='etat')

    def test_404_avec_code(self):
        for cas, detail in (('http404', None), ('notfound', 'Élément absent.')):
            with self.subTest(cas=cas):
                reponse = self.client.get(f'/erreur/{cas}/')
                self.assertEqual(reponse.status_code, 404)
                corps = reponse.json()
                self.assertEqual(set(corps), {'detail', 'code'})
                self.assertEqual(corps['code'], 'not_found')
                if detail:
                    self.assertEqual(corps['detail'], detail)
                self.assertNotIn('texte-secret', reponse.content.decode())
        self.assertEqual(self.client.get('/route-inexistante/').status_code, 404)

    def test_403_django(self):
        reponse = self.client.get('/erreur/interdit/')
        self.assertEqual(reponse.status_code, 403)
        self.assertEqual(reponse.json()['code'], 'permission_denied')
        self.assertNotIn('texte-secret', reponse.content.decode())

    def test_405(self):
        reponse = self.client.delete('/erreur/conflit/')
        self.assertEqual(reponse.status_code, 405)
        self.assertEqual(set(reponse.json()), {'detail', 'code'})
        self.assertEqual(reponse.json()['code'], 'method_not_allowed')

    def test_erreur_ia_rendue_comme_lab_ai(self):
        from api import lab_ai
        for cas, exc in (('ia', lab_ai.LabAIError('budget')),
                         ('ia-not-ready', lab_ai.LabAIError('not_ready', state='building'))):
            with self.subTest(cas=cas):
                reponse = self.client.get(f'/erreur/{cas}/')
                self.assertEqual(reponse.status_code, exc.status)
                self.assertEqual(reponse.json(), exc.as_dict())

    def test_500_sans_texte_d_exception(self):
        self.client.raise_request_exception = False
        reponse = self.client.get('/erreur/panne/')
        self.assertEqual(reponse.status_code, 500)
        self.assertNotIn('texte-secret', reponse.content.decode())
        self.assertNotIn('key=abc', reponse.content.decode())


class Erreur401Tests(TestCase):
    """Route réelle de l'app (authentification Keycloak) : `{detail, code}`."""

    def test_sans_jeton(self):
        reponse = self.client.get('/api/me/')
        self.assertIn(reponse.status_code, (401, 403))
        corps = reponse.json()
        self.assertEqual(set(corps), {'detail', 'code'})
        self.assertEqual(corps['code'], 'not_authenticated')

    def test_jeton_fantaisiste(self):
        corps = self.client.get('/api/me/', HTTP_AUTHORIZATION='Bearer pas-un-jeton').json()
        self.assertEqual(set(corps), {'detail', 'code'})
        self.assertEqual(corps['code'], 'authentication_failed')


# ── I2 — décimaux ────────────────────────────────────────────────────────────

class DecimauxTests(SimpleTestCase):
    TABLE = (
        (Decimal('40'), '40.00'),
        (Decimal('12.5'), '12.50'),
        (Decimal('12.345'), '12.345'),
        (Decimal('-0.1'), '-0.10'),
        (Decimal('1E+3'), '1000.00'),
        (Decimal('0'), '0.00'),
        (Decimal('123456789012345678.123456'), '123456789012345678.123456'),
        (Decimal('1E-7'), '0.0000001'),
    )

    def test_table(self):
        for valeur, attendu in self.TABLE:
            with self.subTest(valeur=valeur):
                self.assertEqual(decimal_en_chaine(valeur), attendu)
                self.assertEqual(json.loads(RenduJSON().render({'v': valeur})), {'v': attendu})

    def test_non_finis_refuses(self):
        for valeur in (Decimal('NaN'), Decimal('Infinity'), Decimal('-Infinity'), Decimal('sNaN')):
            with self.subTest(valeur=valeur):
                with self.assertRaises(ValueError):
                    RenduJSON().render({'v': valeur})
                with self.assertRaises(ValueError):
                    json.dumps(valeur, cls=Encodeur)

    def test_float_non_touche(self):
        self.assertEqual(json.loads(RenduJSON().render({'v': 1.5, 'w': 2})), {'v': 1.5, 'w': 2})

    def test_donnees_refuse_un_float_non_fini(self):
        for corps in ({'v': math.nan}, [1.0, math.inf], {'a': [{'b': -math.inf}]}):
            with self.subTest(corps=corps):
                with self.assertRaises(ValueError):
                    donnees(corps)

    def test_donnees_garde_le_corps_et_le_statut(self):
        reponse = donnees({'a': Decimal('1')}, status=201)
        self.assertEqual(reponse.status_code, 201)
        self.assertEqual(reponse.data, {'a': Decimal('1')})


@override_settings(ROOT_URLCONF=URLS)
class DecimauxParUneVueTests(TestCase):
    def test_dict_brut_via_donnees(self):
        reponse = self.client.get('/decimaux/')
        self.assertEqual(reponse.status_code, 200)
        self.assertEqual(reponse['Content-Type'], 'application/json')
        self.assertEqual(reponse.json(), {
            'montant': '40.00',
            'taux': '12.345',
            'liste': ['1000.00', '-0.10'],
            'imbrique': {'reste': '12.50'},
            'flottant': 1.5,
            'serialiseur': {'prix': '12.50'},
        })

    def test_pas_de_rendu_html(self):
        # JSON seulement : un client qui n'accepte que du HTML reçoit un 406 de forme I1.
        reponse = self.client.get('/decimaux/', HTTP_ACCEPT='text/html')
        self.assertEqual(reponse.status_code, 406)
        self.assertEqual(reponse['Content-Type'], 'application/json')
        self.assertEqual(set(reponse.json()), {'detail', 'code'})
        self.assertEqual(reponse.json()['code'], 'not_acceptable')


# ── I2 — listes paginées ─────────────────────────────────────────────────────

@override_settings(ROOT_URLCONF=URLS)
class PaginationTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        Department.objects.bulk_create([Department(name=f'D{i:03d}') for i in range(250)])

    def test_premiere_page(self):
        corps = self.client.get('/departements/').json()
        self.assertEqual(set(corps), {'count', 'next', 'previous', 'results'})
        self.assertEqual(corps['count'], 250)
        self.assertEqual(len(corps['results']), 50)
        self.assertIsNone(corps['previous'])
        self.assertIn('page=2', corps['next'])

    def test_page_suivante_et_derniere(self):
        corps = self.client.get('/departements/?page=5').json()
        self.assertEqual(len(corps['results']), 50)
        self.assertIsNone(corps['next'])
        self.assertIsNotNone(corps['previous'])
        self.assertEqual(corps['results'][-1]['name'], 'D249')

    def test_taille(self):
        self.assertEqual(len(self.client.get('/departements/?taille=10').json()['results']), 10)

    def test_taille_plafonnee_a_200(self):
        corps = self.client.get('/departements/?taille=500').json()
        self.assertEqual(len(corps['results']), 200)
        self.assertIn('taille=500', corps['next'])

    def test_page_hors_limite(self):
        for page in ('99', 'abc'):
            with self.subTest(page=page):
                reponse = self.client.get(f'/departements/?page={page}')
                self.assertEqual(reponse.status_code, 404)
                corps = reponse.json()
                self.assertEqual(set(corps), {'detail', 'code'})
                self.assertEqual(corps['code'], 'not_found')


# ── I4 — file de tâches de fond ──────────────────────────────────────────────

class _RegistreDeTest(TestCase):
    """Remplace le registre le temps d'un test (le gabarit ne déclare aucune tâche)."""

    def setUp(self):
        avant = dict(taches.REGISTRE)
        self.addCleanup(lambda: (taches.REGISTRE.clear(), taches.REGISTRE.update(avant)))
        taches.REGISTRE.clear()
        self.appels = []
        taches.tache('compter', one_per='Department')(lambda t: self.appels.append(t.pk))
        taches.tache('libre')(lambda t: self.appels.append(t.pk))


class FileTests(_RegistreDeTest):
    def test_champs_du_modele(self):
        noms = {f.name for f in TacheFond._meta.get_fields()}
        self.assertEqual(noms, {'id', 'nom', 'objet_id', 'owner_sub', 'parametres', 'statut', 'cree_le',
                                'debut', 'fin', 'message'})
        self.assertEqual(TacheFond._meta.db_table, 'api_tachefond')

    def test_lancer_puis_executer(self):
        t = taches.lancer('compter', objet_id=3, owner_sub='sub-1', mode='rapide')
        self.assertEqual((t.statut, t.owner_sub, t.parametres), ('en_attente', 'sub-1', {'mode': 'rapide'}))
        self.assertEqual(self.appels, [])   # rien ne s'exécute dans la requête
        self.assertEqual(taches.executer_en_attente(), 1)
        t.refresh_from_db()
        self.assertEqual(t.statut, 'reussie')
        self.assertIsNotNone(t.debut)
        self.assertIsNotNone(t.fin)
        self.assertEqual(self.appels, [t.pk])

    def test_one_per(self):
        taches.lancer('compter', objet_id=3)
        with self.assertRaises(taches.TacheDejaEnCours):
            taches.lancer('compter', objet_id=3)
        self.assertIsNone(taches.lancer_si_libre('compter', objet_id=3))
        self.assertIsNotNone(taches.lancer_si_libre('compter', objet_id=4))
        TacheFond.objects.filter(objet_id=3).update(statut='en_cours')
        with self.assertRaises(taches.TacheDejaEnCours):   # en cours : toujours occupé
            taches.lancer('compter', objet_id=3)
        taches.executer_en_attente()
        TacheFond.objects.filter(objet_id=3).update(statut='reussie')
        self.assertIsNotNone(taches.lancer('compter', objet_id=3))   # terminée : libre
        # Sans one_per, aucun refus.
        taches.lancer('libre', objet_id=3)
        taches.lancer('libre', objet_id=3)

    def test_nom_inconnu_au_lancement(self):
        with self.assertRaises(KeyError):
            taches.lancer('inexistante')

    def test_echec_message_fixe(self):
        def panne(t):
            raise RuntimeError('https://exemple.test/?key=secret-123')
        taches.tache('panne')(panne)
        t = taches.lancer('panne')
        with self.assertLogs('api.taches', level='ERROR') as journal:
            self.assertEqual(taches.executer_en_attente(), 1)
        t.refresh_from_db()
        self.assertEqual((t.statut, t.message), ('echouee', taches.MSG_ECHEC))
        self.assertNotIn('secret-123', ' '.join(journal.output))
        self.assertIn('RuntimeError', ' '.join(journal.output))

    def test_erreur_lisible(self):
        def refus(t):
            raise taches.ErreurLisible('Fichier illisible.')
        taches.tache('refus')(refus)
        t = taches.lancer('refus')
        taches.executer_en_attente()
        t.refresh_from_db()
        self.assertEqual((t.statut, t.message), ('echouee', 'Fichier illisible.'))

    def test_tache_retiree_du_registre(self):
        t = TacheFond.objects.create(nom='disparue')
        taches.executer_en_attente()
        t.refresh_from_db()
        self.assertEqual((t.statut, t.message), ('echouee', taches.MSG_INCONNUE))

    def test_limite_et_ordre(self):
        a = taches.lancer('libre')
        b = taches.lancer('libre')
        self.assertEqual(taches.executer_en_attente(limite=1), 1)
        self.assertEqual(self.appels, [a.pk])
        self.assertEqual(taches.executer_en_attente(), 1)
        self.assertEqual(self.appels, [a.pk, b.pk])
        self.assertEqual(taches.executer_en_attente(), 0)

    def test_every(self):
        taches.tache('planifiee', every=900)(lambda t: None)
        maintenant = timezone.now()
        self.assertEqual(taches.planifier(maintenant), ['planifiee'])
        self.assertEqual(taches.planifier(maintenant + timedelta(seconds=10)), [])
        self.assertEqual(taches.planifier(maintenant + timedelta(seconds=1000)), ['planifiee'])
        self.assertEqual(TacheFond.objects.filter(nom='planifiee').count(), 2)
        self.assertEqual(taches.planifier(), [])   # le lancement précédent vient d'être fait

    def test_every_ignore_les_lancements_sur_un_objet(self):
        taches.tache('planifiee', every=900)(lambda t: None)
        TacheFond.objects.create(nom='planifiee', objet_id=1)
        self.assertEqual(taches.planifier(), ['planifiee'])

    def test_sans_every_jamais_planifiee(self):
        self.assertEqual(taches.planifier(), [])
        self.assertFalse(TacheFond.objects.exists())

    def test_definitions_chargees(self):
        taches.charger()
        import api.taches.definitions  # noqa: F401 — le module existe et s'importe


class WorkerTests(_RegistreDeTest):
    def test_une_fois(self):
        t = taches.lancer('libre')
        # close_old_connections fermerait la connexion de la transaction du test.
        with mock.patch('api.management.commands.worker.close_old_connections'):
            call_command('worker', '--une-fois', stdout=StringIO())
        t.refresh_from_db()
        self.assertEqual(t.statut, 'reussie')

    def _pause_du_premier_passage(self, *args):
        class Arret(Exception):
            pass
        with mock.patch('api.management.commands.worker.time.sleep', side_effect=Arret) as sommeil, \
                mock.patch('api.management.commands.worker.close_old_connections'):
            with self.assertRaises(Arret):
                call_command('worker', *args, stdout=StringIO())
        return sommeil.call_args.args[0]

    def test_pause(self):
        self.assertEqual(self._pause_du_premier_passage(), 3.0)
        self.assertEqual(self._pause_du_premier_passage('--pause', '1'), 1.0)

    def test_registre_vide_pause_60_s(self):
        taches.REGISTRE.clear()
        with mock.patch.object(taches, 'charger'):   # une app aura déclaré des tâches
            self.assertEqual(self._pause_du_premier_passage(), 60.0)
            self.assertEqual(self._pause_du_premier_passage('--pause', '1'), 60.0)
