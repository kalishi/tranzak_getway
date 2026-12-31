# Guide d'intégration de TranzakHT

Ce guide vous mène d'un projet vide à des paiements réels, sans double paiement et sans
commande livrée par erreur. Suivez les étapes dans l'ordre ; les sections 9 à 13 ne
concernent que certains projets.

1. [Avant de commencer](#1-avant-de-commencer)
2. [Installer et configurer](#2-installer-et-configurer)
3. [Créer un premier paiement](#3-créer-un-premier-paiement)
4. [Comprendre le parcours complet](#4-comprendre-le-parcours-complet)
5. [Intégration complète avec Django](#5-intégration-complète-avec-django)
6. [Flask et FastAPI](#6-flask-et-fastapi)
7. [Gérer les erreurs](#7-gérer-les-erreurs)
8. [Tester sans argent réel](#8-tester-sans-argent-réel)
9. [Carte bancaire dans votre page](#9-carte-bancaire-dans-votre-page)
10. [QR code et remboursements (Tranzak Pay)](#10-qr-code-et-remboursements-tranzak-pay)
11. [Marketplace (Split)](#11-marketplace-split)
12. [Cartes virtuelles USD (Cards)](#12-cartes-virtuelles-usd-cards)
13. [Envoyer de l'argent (Payouts)](#13-envoyer-de-largent-payouts)
14. [Passer en production](#14-passer-en-production)
15. [Dépannage](#15-dépannage)
16. [Migrer depuis la version 0.2](#16-migrer-depuis-la-version-02)

## 1. Avant de commencer

Dans le tableau de bord Tranzak, section **Developer** :

1. Créez un **Website** (votre boutique). Donnez-lui :
   - une **Callback URL** : l'adresse de votre webhook, par exemple
     `https://votre-site.com/webhooks/tranzak`. Elle doit être publique et en `https`.
     Sans site en ligne, mettez `https://example.com/webhook` pour l'instant ;
   - une **Return URL** : la page où le client revient, par exemple
     `https://votre-site.com/pay/return`. `http://localhost:8000/pay/return` marche en test.
2. Créez une **clé de test** (`tk_test_...`). Elle n'est affichée qu'une fois.
3. Copiez le **webhook secret** du site.

Avec une clé `tk_test_`, aucun argent réel ne circule.

## 2. Installer et configurer

Il faut Python 3.10 ou plus récent.

```bash
pip install tranzakht
```

Mettez vos secrets dans des variables d'environnement, sur votre serveur :

```bash
export TRANZAK_API_KEY="tk_test_..."
export TRANZAK_WEBHOOK_SECRET="..."
```

Sous Windows (PowerShell) : `$env:TRANZAK_API_KEY = "tk_test_..."`.

> **Ne mettez jamais la clé** dans le code, dans Git, dans une page web ou dans une
> application mobile. Celui qui la possède peut créer des paiements en votre nom.

Vérifiez que tout marche :

```python
import os

from tranzakht import TranzakClient

client = TranzakClient(os.environ["TRANZAK_API_KEY"])
print(client.is_test_mode)              # True avec une clé tk_test_
print(client.health())                  # l'API répond et accepte votre clé
print(client.list_payment_methods())    # les méthodes que vous pouvez utiliser, et leurs limites
```

Créez **un seul client** au démarrage et réutilisez-le partout.

## 3. Créer un premier paiement

```python
session = client.create_checkout_session(
    amount=500,                       # 500 gourdes, pas des centimes
    currency="HTG",
    payment_method="moncash",         # "moncash", "natcash" ou "card"
    customer_name="Jean Dupont",
    reference="CMD-1042",             # votre numéro de commande, unique
    idempotency_key="CMD-1042-1",     # une clé par tentative
)
print(session["transaction_id"])      # à enregistrer avec la commande
print(session["payment_url"])         # y envoyer le client
```

| Champ | À savoir |
|---|---|
| `amount` | `int`, `float` ou `Decimal`, 2 décimales au plus. Calculez-le **sur votre serveur** : n'utilisez jamais un montant envoyé par le navigateur. |
| `currency` | `HTG` ou `USD`. |
| `payment_method` | Trois méthodes, toutes avec une page de paiement hébergée. |
| `customer_name` | Obligatoire. |
| `reference` | Votre numéro de commande. Tranzak **n'empêche pas** les doublons. |
| `idempotency_key` | Rappeler avec la même clé renvoie le même paiement au lieu d'en créer un second. |
| `customer_email`, `customer_phone`, `description`, `metadata` | Facultatifs. |

**Prix en USD.** MonCash et NatCash encaissent toujours en gourdes. Si vous envoyez
`amount=30, currency="USD"`, Tranzak convertit : la réponse contient par exemple
`amount: 3900`, `currency: "HTG"`. Enregistrez toujours `session["amount"]` et
`session["currency"]`, et comparez avec eux plus tard.

`create_payment()` existe aussi, mais **sans** clé d'idempotence. Il ne sert que pour la
carte intégrée à votre page (section 9).

## 4. Comprendre le parcours complet

```text
Client            Votre serveur                      Tranzak
  | clique Payer ----> |                                |
  |                    |-- create_checkout_session ---->|
  |                    |<-- transaction_id, payment_url |
  |                    | ENREGISTRE transaction_id      |
  |<-- redirection ----|                                |
  |------------------ paie sur la page ---------------->|
  |                    |<------- webhook signé ---------|   1. signal principal
  |-- revient -------->|  page « vérification »         |   2. retour du client
  |                    |-- get_payment ---------------->|   3. toujours vérifier
  |                    |  commande payée, UNE fois      |
```

Quatre règles suffisent à éviter les pertes :

1. **Le retour du client ne prouve rien.** Seul `get_payment()` avec le statut `completed`
   prouve un paiement.
2. **Une seule fonction marque la commande payée** (`settle` dans ce guide). Le webhook,
   la page de retour et la tâche planifiée l'appellent toutes les trois.
3. **Cette fonction peut être appelée dix fois sans danger** : Tranzak peut envoyer
   plusieurs fois le même webhook.
4. **Une tâche planifiée vérifie les paiements en attente.** Un paiement expiré n'envoie
   pas toujours de webhook, et NatCash prévient avec du retard.

| Statut | Sens |
|---|---|
| `pending`, `processing` | Le client n'a pas fini. Après 15 minutes, Tranzak passe à `failed`. |
| `completed` | Payé. |
| `failed` | Refusé, abandonné ou expiré. Une **carte** peut encore passer de `failed` à `completed`. |
| `refunded` | Paiement par carte entièrement remboursé. |

## 5. Intégration complète avec Django

Une commande peut avoir plusieurs paiements : le client échoue, puis réessaie. Il faut
donc deux tables.

```python
# shop/models.py
from django.db import models


class Order(models.Model):
    reference = models.CharField(max_length=64, unique=True)
    price = models.DecimalField(max_digits=12, decimal_places=2)
    currency = models.CharField(max_length=3, default="HTG")
    customer_name = models.CharField(max_length=255)
    status = models.CharField(max_length=16, default="unpaid")  # unpaid, paid, refunded


class Payment(models.Model):
    order = models.ForeignKey(Order, on_delete=models.PROTECT, related_name="payments")
    transaction_id = models.CharField(max_length=64, unique=True)
    amount = models.DecimalField(max_digits=12, decimal_places=2)  # ce que Tranzak encaisse
    currency = models.CharField(max_length=3)
    status = models.CharField(max_length=16, default="pending")
```

Toute la logique de paiement tient dans un fichier :

```python
# shop/payments.py
import logging
import os

from tranzakht import TranzakClient, is_payment_confirmed

from .models import Order, Payment

logger = logging.getLogger(__name__)
# Tranzak attend 15 secondes la réponse d'un webhook : restez en dessous.
client = TranzakClient(os.environ["TRANZAK_API_KEY"], timeout=10)


def start_payment(order, method):
    """Crée le paiement et renvoie l'adresse où envoyer le client."""
    # Même tentative, même clé : un double clic ne crée jamais deux paiements.
    attempt = order.payments.filter(status="failed").count() + 1
    session = client.create_checkout_session(
        amount=order.price,
        currency=order.currency,
        payment_method=method,
        customer_name=order.customer_name,
        reference=order.reference,
        idempotency_key=f"{order.reference}-{method}-{attempt}",
    )
    Payment.objects.get_or_create(
        transaction_id=session["transaction_id"],
        defaults={"order": order, "amount": session["amount"], "currency": session["currency"]},
    )
    return session["payment_url"]


def settle(transaction_id, ask_provider=False):
    """Demande la vérité à Tranzak et met la commande à jour. Sans danger si répété."""
    payment = Payment.objects.select_related("order").filter(transaction_id=transaction_id).first()
    if payment is None:
        return False
    if ask_provider:
        client.verify_payment(transaction_id)
    remote = client.get_payment(transaction_id)
    status = remote["data"]["status"]

    if status == "completed":
        if not is_payment_confirmed(
            remote, amount=payment.amount, currency=payment.currency, reference=payment.order.reference
        ):
            logger.error("Le paiement %s ne correspond pas à sa commande", transaction_id)
            return True
        Payment.objects.filter(pk=payment.pk).update(status="completed")
        # La condition « unpaid » garantit qu'un seul appel gagne, même en parallèle.
        if Order.objects.filter(pk=payment.order_id, status="unpaid").update(status="paid"):
            fulfil(payment.order)
        elif payment.status != "completed" and payment.order.status == "paid":
            logger.error("Commande %s payée deux fois : à rembourser", payment.order.reference)
    elif status in ("failed", "refunded"):
        Payment.objects.filter(pk=payment.pk).update(status=status)
        if status == "refunded":
            Order.objects.filter(pk=payment.order_id).update(status="refunded")
    return True


def fulfil(order):
    """Email, accès, livraison... Appelée une seule fois par commande."""
```

Les trois pages :

```python
# shop/views.py
import logging
import os

from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from tranzakht import SignatureVerificationError, TranzakError, construct_event, parse_return_url

from .models import Order, Payment
from .payments import settle, start_payment

logger = logging.getLogger(__name__)
WEBHOOK_SECRET = os.environ["TRANZAK_WEBHOOK_SECRET"]


@require_POST
def pay(request, order_id):
    # Vérifiez aussi que la commande appartient à request.user.
    order = get_object_or_404(Order, pk=order_id, status="unpaid")
    try:
        # Une tentative précédente a peut-être été payée, ou a échoué.
        for payment in order.payments.filter(status="pending"):
            settle(payment.transaction_id, ask_provider=True)
        order.refresh_from_db()
        if order.status != "unpaid":
            return HttpResponse("Cette commande est déjà payée.")
        return redirect(start_payment(order, request.POST.get("method", "moncash")))
    except TranzakError as error:
        # Pour vous, dans les logs. Jamais pour le client.
        logger.error("Tranzak, commande %s : %s %s", order.reference, type(error).__name__, error.code)
        return HttpResponse("Le paiement est indisponible. Réessayez dans un instant.", status=503)


@csrf_exempt  # le webhook est protégé par sa signature
@require_POST
def tranzak_webhook(request):
    try:
        event = construct_event(request.body, request.headers.get("X-Tranzak-Signature"), WEBHOOK_SECRET)
    except SignatureVerificationError:
        return HttpResponse(status=403)
    if not event["event"].startswith("payment."):
        return HttpResponse(status=200)
    try:
        known = settle(event["data"]["transaction_id"])
    except TranzakError:
        return HttpResponse(status=503)  # Tranzak renverra le webhook
    return HttpResponse(status=200 if known else 404)


def pay_return(request):
    try:
        params = parse_return_url(request.META["QUERY_STRING"], WEBHOOK_SECRET)
    except SignatureVerificationError:
        return HttpResponse("Lien invalide.", status=403)
    try:
        settle(params["transaction_id"])
    except TranzakError:
        pass  # le webhook ou la tâche planifiée finira le travail
    payment = get_object_or_404(Payment, transaction_id=params["transaction_id"])
    if payment.order.status == "paid":
        return HttpResponse("Merci, votre commande est payée.")
    return HttpResponse("Nous vérifions votre paiement. Actualisez cette page dans un instant.")
```

```python
# shop/urls.py
from django.urls import path

from . import views

urlpatterns = [
    path("orders/<int:order_id>/pay", views.pay, name="pay"),
    path("webhooks/tranzak", views.tranzak_webhook),
    path("pay/return", views.pay_return),
]
```

La tâche planifiée, à lancer chaque minute avec cron (`python manage.py reconcile`) :

```python
# shop/management/commands/reconcile.py
from django.core.management.base import BaseCommand

from shop.models import Payment
from shop.payments import settle
from tranzakht import TranzakError


class Command(BaseCommand):
    help = "Vérifie les paiements en attente auprès de Tranzak."

    def handle(self, *args, **options):
        for payment in Payment.objects.filter(status="pending"):
            try:
                settle(payment.transaction_id, ask_provider=True)
            except TranzakError as error:
                self.stderr.write(f"{payment.transaction_id} : {error.code}, nouvel essai plus tard")
```

Tranzak limite à 60 requêtes par minute et par adresse IP : avec beaucoup de paiements en
attente, traitez-les par petits lots.

## 6. Flask et FastAPI

**Flask** : une boutique complète et testée est dans
[`examples/flask_shop.py`](../examples/flask_shop.py). Elle suit la même logique que la
version Django, avec SQLite, et se lance en trois commandes.

**FastAPI** : lisez le corps brut avec `await request.body()`. Le SDK est synchrone, donc
appelez `settle` dans un thread pour ne pas bloquer le serveur :

```python
# api.py
import os

from fastapi import FastAPI, Request, Response
from fastapi.concurrency import run_in_threadpool

from payments import settle  # votre fonction, comme dans la section 5
from tranzakht import SignatureVerificationError, TranzakError, construct_event

app = FastAPI()


@app.post("/webhooks/tranzak")
async def tranzak_webhook(request: Request) -> Response:
    try:
        event = construct_event(
            await request.body(),
            request.headers.get("X-Tranzak-Signature"),
            os.environ["TRANZAK_WEBHOOK_SECRET"],
        )
    except SignatureVerificationError:
        return Response(status_code=403)
    if not event["event"].startswith("payment."):
        return Response(status_code=200)
    try:
        known = await run_in_threadpool(settle, event["data"]["transaction_id"])
    except TranzakError:
        return Response(status_code=503)
    return Response(status_code=200 if known else 404)
```

**Pour tous** : la signature porte sur les octets exacts reçus. N'utilisez jamais
`request.json` puis `json.dumps` : la signature ne correspondrait plus.

## 7. Gérer les erreurs

Toutes les erreurs héritent de `TranzakError`. Le plus utile est `error.code`, un code
stable donné par Tranzak.

```python
from tranzakht import NetworkError, RateLimitError, TranzakError, ValidationError

try:
    session = client.create_checkout_session(
        500, "HTG", "natcash", "Jean Dupont", reference="CMD-1043", idempotency_key="CMD-1043-1"
    )
except ValidationError as error:
    print("Champ invalide :", error.errors)
except RateLimitError as error:
    print("Trop de requêtes, attendre", error.retry_after, "secondes")
except NetworkError:
    print("Pas de réponse : réessayer avec la MÊME clé d'idempotence")
except TranzakError as error:
    print("Refusé :", error.code, error.status_code)
```

| Exception | Cause | Que faire |
|---|---|---|
| `ValidationError` | Donnée invalide (422, ou refus local avant l'envoi) | Corriger. Voir `error.errors`. |
| `AuthenticationError` | Clé absente ou fausse (401) | Corriger la clé. **Ne pas réessayer en boucle** : 10 essais par heure. |
| `PermissionDeniedError` | Action interdite (403), par exemple `payment_method_not_approved` | Demander l'accès dans le tableau de bord. |
| `NotFoundError` | Paiement inconnu, ou d'un autre site (404) | Vérifier l'identifiant et la clé. |
| `ConflictError` | État incompatible (409), par exemple `idempotency_in_progress` | Attendre un instant, puis réessayer. |
| `RateLimitError` | Trop de requêtes (429) | Attendre `error.retry_after` secondes. |
| `ServerError` | Panne, ou réponse illisible (5xx) | Réessayer plus tard avec la même clé. |
| `NetworkError` | Aucune réponse | **Le paiement existe peut-être.** Réessayer avec la même clé. |
| `SignatureVerificationError` | Webhook ou retour non authentique | Répondre 403 et ignorer. |

Autres codes fréquents (400) : `amount_too_low`, `amount_too_high`,
`payment_method_not_available`, `payment_processing_failed`.

N'affichez pas ces messages à vos clients, et n'écrivez pas `error.response` tel quel dans
vos logs : il peut contenir leurs données.

## 8. Tester sans argent réel

| Méthode | Comment réussir le paiement en test | Webhook envoyé ? |
|---|---|---|
| `moncash` | `client.verify_payment(transaction_id)` (la page de paiement ne fait rien) | Non |
| `natcash` | Ouvrir `payment_url` dans le navigateur | Oui |
| `card` | Carte `4242 4242 4242 4242`, date future, CVC quelconque | Oui |

Pour un **échec** : montant `1` avec MonCash (erreur 400), ou la carte `4000 0000 0000 0002`.
Tranzak efface les données de test chaque nuit.

**Tester votre webhook sur votre machine.** Tranzak ne peut pas appeler `localhost`, mais
vous pouvez signer un faux webhook vous-même :

```python
import hashlib
import hmac
import json
import os

import requests

body = json.dumps({"event": "payment.success", "timestamp": 1, "data": {"transaction_id": "17843268616389"}})
signature = hmac.new(os.environ["TRANZAK_WEBHOOK_SECRET"].encode(), body.encode(), hashlib.sha256).hexdigest()
response = requests.post(
    "http://localhost:8000/webhooks/tranzak",
    data=body,
    headers={"X-Tranzak-Signature": signature, "Content-Type": "application/json"},
)
print(response.status_code)  # 200 si le paiement est dans votre base, 403 si la signature est fausse
```

Vous pouvez aussi lire les paiements de test terminés sous forme d'événements :

```python
for event in client.iter_events():
    print(event["event"], event["data"]["transaction_id"])
```

Pour recevoir de vrais webhooks en local, utilisez un tunnel HTTPS (ngrok, Cloudflare Tunnel).

**À vérifier avant la production :**

- [ ] un paiement réussi, un paiement échoué ;
- [ ] un double clic sur « Payer » crée un seul paiement ;
- [ ] le même webhook envoyé deux fois ne livre qu'une fois ;
- [ ] un webhook avec une fausse signature reçoit 403 ;
- [ ] une page de retour dont on change le montant est refusée ;
- [ ] un client qui ferme son navigateur après avoir payé est quand même livré.

Pour contrôler le SDK lui-même avec votre clé de test, depuis le dépôt :
`python examples/sandbox_check.py`.

## 9. Carte bancaire dans votre page

Avec `create_checkout_session(..., payment_method="card")`, le client paie sur une page
Tranzak : c'est le plus simple. Pour garder le formulaire **dans votre page**, utilisez
`create_payment` :

```python
payment = client.create_payment(500, "HTG", "card", "Jean Dupont", reference="CMD-1044")
widget = {"client_secret": payment["client_secret"], "publishable_key": payment["publishable_key"]}
# Envoyez uniquement `widget` au navigateur. Jamais votre clé API.
```

```html
<div id="carte"></div>
<button id="payer">Payer</button>
<script src="https://api.tranzak.co/js/tranzak-card.js"></script>
<script>
  // `widget` vient de votre serveur
  TranzakCard.mount({
    containerId: 'carte',
    clientSecret: widget.client_secret,
    publishableKey: widget.publishable_key,
  });
  document.getElementById('payer').addEventListener('click', function () {
    TranzakCard.confirm({
      onSuccess: function () { /* afficher « vérification en cours » */ },
      onError: function (error) { /* afficher error.message */ },
    });
  });
</script>
```

`onSuccess` s'exécute dans le navigateur du client : ce n'est pas une preuve. La commande
est payée quand `settle` le dit. En production, Tranzak doit d'abord approuver les cartes
(**Payment methods → Request access**).

`create_payment` n'a pas de clé d'idempotence. Après une `NetworkError`, cherchez d'abord
le paiement avant d'en créer un autre :

```python
from tranzakht import NotFoundError

try:
    existing = client.get_payment_by_reference("CMD-1044")["data"]
except NotFoundError:
    existing = None  # rien n'a été créé, vous pouvez recommencer
```

## 10. QR code et remboursements (Tranzak Pay)

Le client scanne un QR code avec l'application Tranzak Pay. Montants de 5 à 1 000 USD (ou
l'équivalent en HTG). Choisissez d'abord dans le tableau de bord qui paie les frais.

```python
quote = client.tranzak_pay.get_quote(25, "USD")          # frais et total, sans rien créer
created = client.tranzak_pay.create_payment(
    25, "USD", reference="CMD-1045", expires_in=600, idempotency_key="CMD-1045-qr"
)
payment_id = created["data"]["id"]
qr_text = created["data"]["qr"]["payload"]               # à transformer en image QR
status = client.tranzak_pay.get_payment(payment_id)["data"]["status"]
```

> Ici le statut de réussite est **`paid`**, pas `completed`. `is_payment_confirmed` ne
> s'applique donc pas à ces réponses. Les webhooks restent `payment.success`,
> `payment.failed` et `payment.refunded`.

Rembourser la carte du client, dans les 30 jours :

```python
refund = client.tranzak_pay.refund_payment(
    payment_id,
    amount=5,                               # sans amount : tout ce qui reste
    reason="Article retourné",
    idempotency_key="CMD-1045-remb-1",      # obligatoire, 8 à 100 caractères
)
```

Si l'appel échoue sans réponse claire, recommencez avec **la même clé** : le client ne sera
jamais remboursé deux fois.

**Quel remboursement pour quel paiement ?**

| Paiement | Remboursement |
|---|---|
| QR code (Tranzak Pay) | `client.tranzak_pay.refund_payment` |
| Marketplace (Split) | `client.split.create_refund`, voir la [section 11](#11-marketplace-split) |
| MonCash, NatCash ou carte ordinaire | Aucune route dans l'API : voyez avec Tranzak |

## 11. Marketplace (Split)

Le client paie une fois, et Tranzak partage entre vos vendeurs et votre commission.

```python
# 1. Connecter un vendeur, une seule fois
connection = client.split.create_connect_session(
    "https://votre-site.com/vendeurs/retour", external_ref="vendeur-42"
)
connection["url"]                           # y envoyer le vendeur

# 2. À son retour, demander le résultat à Tranzak (pas à l'adresse de la page)
result = client.split.get_connect_session(connection["id"])
if result["status"] == "completed":
    seller_id = result["seller_id"]         # à enregistrer

# 3. Encaisser. La somme des parts doit être égale au total
payment = client.split.create_payment(
    1500, "HTG",
    sellers=[{"seller_id": "sel_marie", "amount": 1000}, {"seller_id": "sel_jean", "amount": 500}],
    reference="CMD-1046",
    idempotency_key="CMD-1046",
)
payment["checkout_url"]                     # y envoyer le client
```

Livrez sur le webhook `split.payment.completed`, seulement si
`event["environment"] == "live"` en production. Vérifiez ensuite avec
`client.split.get_payment(...)` que le statut est `paid`. Contrairement au reste de l'API,
ces réponses n'ont pas de clé `data`.

**Rembourser**, tant que les parts des vendeurs sont encore en attente :

```python
refund = client.split.create_refund(
    payment["id"],
    seller_id="sel_marie",                  # obligatoire si partiel avec plusieurs vendeurs
    amount=500,                             # sans amount : tout ce qui est remboursable
    receiver="50937000000",                 # numéro du client, obligatoire pour NatCash
    idempotency_key="CMD-1046-remb-1",      # la même si vous réessayez
)
client.split.get_refund(refund["id"])["status"]
```

En réel, le remboursement n'est pas immédiat : il est `pending`, puis `succeeded`, `failed`
ou `canceled`. Les webhooks `refund.succeeded`, `refund.failed` et `refund.canceled`
donnent le résultat. Les frais Tranzak ne sont jamais remboursés, et les montants MonCash
et NatCash sont en gourdes entières.

## 12. Cartes virtuelles USD (Cards)

> **Pas de mode test.** Il faut une clé `tk_live_` autorisée pour Cards, et ces appels
> dépensent votre solde USD réel.

```python
# Le titulaire doit d'abord prouver son identité
person = client.cards.create_person(
    "Marie", "Joseph", "1995-04-12", "marie@example.com", "+50937123456",
    document_type="national_id", reference="client-42",
)
person["verification"]["url"]               # y envoyer la personne, puis attendre person.verified

# Étape 1 : prix exact, rien n'est débité
quote = client.cards.authorize_card(person["person"]["person_id"], reference="CARTE-42")
print(quote["authorization"]["total_debited"])

# Étape 2 : débite votre solde
card = client.cards.create_card(quote["authorization"]["authorization_token"])
```

Le numéro complet n'est jamais renvoyé par l'API : il s'affiche dans le widget Tranzak.
Avant `create_widget_session`, **vérifiez que l'utilisateur connecté possède la carte**.

## 13. Envoyer de l'argent (Payouts)

Pour payer un client, un fournisseur ou un employé sur son compte MonCash ou NatCash.

> **Pas de mode test.** `send_payout` envoie de l'argent réel, qu'on ne peut pas rappeler.

Dans le tableau de bord, il faut d'abord :

1. un compte **Treasury** activé par Tranzak ;
2. un portefeuille MonCash ou NatCash approvisionné (**Payouts → Fund from Treasury**) ;
3. une clé `tk_live_` autorisée (**Payouts → Security → Authorize**).

Enregistrez toujours la référence dans votre base **avant** l'envoi. Une référence ne sert
qu'une fois : c'est elle qui empêche de payer deux fois la même personne.

```python
from tranzakht import NetworkError

balance = client.payouts.get_balance()
print(balance["wallets"], balance["fees"], balance["minimums"], balance["remaining_today"])

# Étape 1 : prix exact, rien n'est débité. Le jeton est valable 5 minutes
quote = client.payouts.authorize_payout(
    1000, "moncash", "50937000000", reference="SALAIRE-2026-10-001", description="Salaire octobre"
)["authorization"]
print(quote["total_debited"])               # montant + frais

# Étape 2 : l'argent part
try:
    payout = client.payouts.send_payout(quote["authorization_token"])["payout"]
except NetworkError:
    # Le MÊME jeton renvoie le même envoi : le portefeuille n'est débité qu'une fois
    payout = client.payouts.send_payout(quote["authorization_token"])["payout"]
print(payout["payout_id"], payout["status"])
```

| Statut | Que faire |
|---|---|
| `processing`, `pending` | Attendre. **Ne créez jamais un autre envoi** pour la même opération. |
| `completed` | L'argent est arrivé. |
| `failed` | Montant et frais sont rendus à votre portefeuille. Lisez `failure_code` ; si `retryable` est vrai, recommencez avec une **nouvelle** référence. |

Le résultat arrive par les webhooks `payout.completed` et `payout.failed`, à la même
adresse que les paiements. Traitez-les à part, car ils n'ont pas de `transaction_id` :

```python
if event["event"] in ("payout.completed", "payout.failed"):
    result = event["data"]
    print(result["payout_id"], result["reference"], result["status"], result.get("failure_code"))
```

Sans webhook, ou si vous ne savez pas si un envoi est parti, demandez à Tranzak :

```python
payout = client.payouts.get_payout_by_reference("SALAIRE-2026-10-001")
```

Erreurs fréquentes : `live_key_required` et `payouts_not_enabled_for_key` (403),
`insufficient_wallet_balance` (402), `authorization_expired` (410, refaites l'étape 1),
`reference_already_used` (409, cet envoi existe déjà), `receiver_network_mismatch` (422, le
numéro est de l'autre réseau).

## 14. Passer en production

- [ ] Identité vérifiée par Tranzak, puis clé `tk_live_` placée dans l'environnement du serveur.
- [ ] Un **Website séparé** pour la production, avec sa propre clé et son propre secret. Un
      événement de test ne pourra ainsi jamais toucher une vraie commande.
- [ ] Callback URL et Return URL de production, en `https`.
- [ ] Aucune clé dans Git, dans le navigateur ou dans les logs.
- [ ] La tâche `reconcile` tourne chaque minute.
- [ ] Un vrai paiement de petit montant, suivi de bout en bout.

Le code ne change pas : seule la clé change.

## 15. Dépannage

| Symptôme | Cause probable |
|---|---|
| Le webhook répond toujours 403 | Corps relu puis réécrit au lieu du corps brut, ou secret d'un autre site. |
| Aucun webhook n'arrive | MonCash en test n'en envoie pas ; adresse non publique ; ou votre serveur répond autre chose que 2xx. |
| Django répond 403 « CSRF » | `@csrf_exempt` manque sur la vue du webhook. |
| La page de retour est refusée | Passez la chaîne brute (`request.META["QUERY_STRING"]`, `request.query_string`), pas des paramètres décodés. |
| `status=failed` au retour, mais le client a payé | Normal avec NatCash : la confirmation arrive plus tard. |
| Le montant ne correspond pas | Prix en USD encaissé en HTG : comparez avec `session["amount"]`, pas avec votre prix. |
| `too_many_attempts` | Trop d'essais avec une mauvaise clé. Attendez une heure. |
| `idempotency_key_reused` | Même clé avec d'autres données (montant changé ?). Utilisez une nouvelle clé. |
| `ValueError: base_url must use https` | Seul `localhost` accepte `http`. |
| `ValueError: api_key contains spaces...` | Un espace ou un retour à la ligne s'est glissé dans la variable. |
| « Unexpected redirect » | `base_url` est fausse. La valeur par défaut convient. |

## 16. Migrer depuis la version 0.2

- Python 3.10 et `requests` 2.33 sont les minimums.
- `customer_name` est obligatoire dans `create_payment`.
- L'adresse par défaut devient `https://api.tranzak.co/api/gateway/v1`. Si vous passiez
  l'ancienne dans `base_url`, vous pouvez la retirer.
- `verify_return_url` veut la chaîne **brute**. L'ancien format `transaction_id:status`
  n'est plus accepté.
- Une réponse illisible lève maintenant `ServerError` au lieu de renvoyer `{}`.
- Les erreurs 403 et 409 ont leur propre exception. `except TranzakError` les attrape toujours.
- `verify_webhook_signature` marche toujours, mais préférez `construct_event`.

La liste complète est dans le [CHANGELOG](../CHANGELOG.md), et toutes les méthodes sont
dans la [référence](reference.md).
