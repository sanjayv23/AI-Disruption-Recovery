"""Passenger Communication Agent.

Responsibility: compose personalised, multilingual notifications and expose rebooking
options for passenger self-service.
Decision boundary: it only communicates decisions that a controller has approved (or a
passenger's own confirmed choice). All delivery is simulated; nothing is sent externally.
"""
from __future__ import annotations

from typing import Optional

from ..engine import RouteIndex, break_context, eval_booking, hhmm, route_label
from ..models import Booking, Decision, Disruption, Notification, RebookOption, Service
from ..state import OpsState, wall_now

AGENT = "Passenger Communication Agent"

CAUSE = {
    "severe_weather": {"en": "severe weather", "es": "condiciones meteorologicas adversas", "fr": "des conditions meteorologiques severes", "de": "schweres Wetter", "hi": "kharab mausam"},
    "runway_closure": {"en": "a runway closure", "es": "el cierre de una pista", "fr": "la fermeture d'une piste", "de": "eine Pistensperrung", "hi": "runway band hone"},
    "signaling_failure": {"en": "a signaling failure", "es": "una averia de senalizacion", "fr": "une panne de signalisation", "de": "eine Signalstoerung", "hi": "signal kharabi"},
    "equipment_breakdown": {"en": "an equipment fault", "es": "una averia del equipo", "fr": "une panne d'equipement", "de": "eine technische Stoerung", "hi": "upkaran kharabi"},
}
CAUSE["severe_weather"]["hi"] = "खराब मौसम"
CAUSE["runway_closure"]["hi"] = "रनवे बंद होने"
CAUSE["signaling_failure"]["hi"] = "सिग्नल में खराबी"
CAUSE["equipment_breakdown"]["hi"] = "उपकरण में खराबी"

T = {
    "rebooked": {
        "en": ("Your trip {pnr} has been rebooked", "Hello {name}, due to {cause} your journey was disrupted. We have rebooked you.\nPrevious: {old}\nNew itinerary: {new}\nExpected arrival: {eta} ({delay}). You can change this in the self-service portal."),
        "es": ("Su viaje {pnr} ha sido reprogramado", "Hola {name}, debido a {cause} su viaje se vio afectado. Le hemos reubicado.\nAnterior: {old}\nNuevo itinerario: {new}\nLlegada prevista: {eta} ({delay}). Puede cambiarlo en el portal de autoservicio."),
        "fr": ("Votre voyage {pnr} a ete reserve a nouveau", "Bonjour {name}, a cause de {cause}, votre voyage a ete perturbe. Nous vous avons reaccommode.\nPrecedent : {old}\nNouvel itineraire : {new}\nArrivee prevue : {eta} ({delay}). Vous pouvez le modifier dans le portail libre-service."),
        "de": ("Ihre Reise {pnr} wurde umgebucht", "Hallo {name}, wegen {cause} wurde Ihre Reise gestoert. Wir haben Sie umgebucht.\nBisher: {old}\nNeue Reise: {new}\nVoraussichtliche Ankunft: {eta} ({delay}). Sie koennen dies im Self-Service-Portal aendern."),
        "hi": ("आपकी यात्रा {pnr} को दोबारा बुक किया गया है", "नमस्ते {name}, {cause} के कारण आपकी यात्रा प्रभावित हुई। हमने आपको दोबारा बुक कर दिया है।\nपहले: {old}\nनया यात्रा-कार्यक्रम: {new}\nअनुमानित आगमन: {eta} ({delay})। आप सेल्फ-सर्विस पोर्टल में इसे बदल सकते हैं।"),
    },
    "delay": {
        "en": ("Delay update for trip {pnr}", "Hello {name}, due to {cause} your service is delayed.\nYour itinerary: {new}\nExpected arrival: {eta} ({delay}). No action is needed unless you want to change plans."),
        "es": ("Actualizacion de retraso del viaje {pnr}", "Hola {name}, debido a {cause} su servicio sufre un retraso.\nSu itinerario: {new}\nLlegada prevista: {eta} ({delay}). No necesita hacer nada salvo que desee cambiar sus planes."),
        "fr": ("Retard pour le voyage {pnr}", "Bonjour {name}, a cause de {cause}, votre service est retarde.\nVotre itineraire : {new}\nArrivee prevue : {eta} ({delay}). Aucune action n'est necessaire."),
        "de": ("Verspaetung fuer Reise {pnr}", "Hallo {name}, wegen {cause} verspaetet sich Ihre Verbindung.\nIhre Reise: {new}\nVoraussichtliche Ankunft: {eta} ({delay}). Sie muessen nichts tun."),
        "hi": ("यात्रा {pnr} में देरी की सूचना", "नमस्ते {name}, {cause} के कारण आपकी सेवा में देरी है।\nआपकी यात्रा: {new}\nअनुमानित आगमन: {eta} ({delay})। कोई कार्रवाई आवश्यक नहीं है।"),
    },
    "action_required": {
        "en": ("Action needed for trip {pnr}", "Hello {name}, due to {cause} we could not automatically rebook you.\nAffected itinerary: {old}\nPlease choose an alternative in the self-service portal. Best options now: {alts}"),
        "es": ("Accion requerida para el viaje {pnr}", "Hola {name}, debido a {cause} no pudimos reubicarle automaticamente.\nItinerario afectado: {old}\nElija una alternativa en el portal de autoservicio. Mejores opciones: {alts}"),
        "fr": ("Action requise pour le voyage {pnr}", "Bonjour {name}, a cause de {cause}, nous n'avons pas pu vous reaccommoder automatiquement.\nItineraire concerne : {old}\nChoisissez une alternative dans le portail libre-service. Meilleures options : {alts}"),
        "de": ("Handlung erforderlich fuer Reise {pnr}", "Hallo {name}, wegen {cause} konnten wir Sie nicht automatisch umbuchen.\nBetroffene Reise: {old}\nBitte waehlen Sie im Self-Service-Portal eine Alternative. Beste Optionen: {alts}"),
        "hi": ("यात्रा {pnr} के लिए कार्रवाई आवश्यक", "नमस्ते {name}, {cause} के कारण हम आपको स्वतः दोबारा बुक नहीं कर सके।\nप्रभावित यात्रा: {old}\nकृपया सेल्फ-सर्विस पोर्टल में विकल्प चुनें। सर्वोत्तम विकल्प: {alts}"),
    },
    "update": {
        "en": ("Your itinerary for {pnr} changed again", "Hello {name}, a new event ({cause}) required another change.\nPrevious: {old}\nNew itinerary: {new}\nExpected arrival: {eta} ({delay})."),
        "es": ("Su itinerario {pnr} cambio de nuevo", "Hola {name}, un nuevo evento ({cause}) exigio otro cambio.\nAnterior: {old}\nNuevo itinerario: {new}\nLlegada prevista: {eta} ({delay})."),
        "fr": ("Votre itineraire {pnr} a de nouveau change", "Bonjour {name}, un nouvel evenement ({cause}) a impose un autre changement.\nPrecedent : {old}\nNouvel itineraire : {new}\nArrivee prevue : {eta} ({delay})."),
        "de": ("Ihre Reise {pnr} wurde erneut geaendert", "Hallo {name}, ein neues Ereignis ({cause}) erforderte eine weitere Aenderung.\nBisher: {old}\nNeue Reise: {new}\nVoraussichtliche Ankunft: {eta} ({delay})."),
        "hi": ("आपकी यात्रा {pnr} फिर से बदली गई", "नमस्ते {name}, एक नई घटना ({cause}) के कारण एक और बदलाव करना पड़ा।\nपहले: {old}\nनया यात्रा-कार्यक्रम: {new}\nअनुमानित आगमन: {eta} ({delay})।"),
    },
    "self_service": {
        "en": ("Rebooking confirmed for {pnr}", "Hello {name}, your self-service change is confirmed.\nPrevious: {old}\nNew itinerary: {new}\nExpected arrival: {eta} ({delay})."),
        "es": ("Reprogramacion confirmada para {pnr}", "Hola {name}, su cambio en el autoservicio esta confirmado.\nAnterior: {old}\nNuevo itinerario: {new}\nLlegada prevista: {eta} ({delay})."),
        "fr": ("Modification confirmee pour {pnr}", "Bonjour {name}, votre modification en libre-service est confirmee.\nPrecedent : {old}\nNouvel itineraire : {new}\nArrivee prevue : {eta} ({delay})."),
        "de": ("Umbuchung bestaetigt fuer {pnr}", "Hallo {name}, Ihre Aenderung im Self-Service ist bestaetigt.\nBisher: {old}\nNeue Reise: {new}\nVoraussichtliche Ankunft: {eta} ({delay})."),
        "hi": ("{pnr} के लिए पुनः बुकिंग की पुष्टि", "नमस्ते {name}, आपका सेल्फ-सर्विस बदलाव पुष्ट हो गया है।\nपहले: {old}\nनया यात्रा-कार्यक्रम: {new}\nअनुमानित आगमन: {eta} ({delay})।"),
    },
}
ON_TIME = {"en": "on time", "es": "a tiempo", "fr": "a l'heure", "de": "puenktlich", "hi": "समय पर"}
DELAY_FMT = {"en": "{n} min late", "es": "{n} min de retraso", "fr": "{n} min de retard", "de": "{n} Min. Verspaetung", "hi": "{n} मिनट देरी"}


def leg_text(state: OpsState, sid: str) -> str:
    s = state.services[sid]
    return f"{s.number} {state.nodes[s.origin].name} to {state.nodes[s.dest].name}, dep {hhmm(s.est_dep)} arr {hhmm(s.est_arr)}" + (" (CANCELLED)" if s.cancelled else "")


def itinerary_text(state: OpsState, legs: list[str]) -> str:
    return " | ".join(leg_text(state, l) for l in legs) if legs else "-"


def render(kind: str, lang: str, ctx: dict[str, str]) -> tuple[str, str]:
    subj, body = T[kind].get(lang, T[kind]["en"])
    return subj.format(**ctx), body.format(**ctx)


def _context(state: OpsState, b: Booking, d: Optional[Disruption], old: list[str], alts: str = "") -> tuple[dict[str, str], int]:
    ev = eval_booking(state, b)
    lang = b.language
    last = state.services[b.legs[-1]]
    arr = last.est_arr + b.extra_min
    delay = max(0, arr - b.planned_arrival)
    cause = CAUSE[d.kind][lang] if d else CAUSE["severe_weather"][lang]
    return {
        "name": b.name, "pnr": b.pnr, "cause": cause, "delay": DELAY_FMT[lang].format(n=delay) if delay >= 5 else ON_TIME[lang],
        "old": itinerary_text(state, old), "new": itinerary_text(state, b.legs), "eta": hhmm(arr), "alts": alts or "-",
    }, delay


def _channel(b: Booking) -> str:
    if b.tier in ("platinum", "gold"):
        return "app"
    return "sms" if sum(ord(c) for c in b.id) % 2 else "email"


def _make(state: OpsState, b: Booking, kind: str, d: Optional[Disruption], old: list[str], decision_id: Optional[str], alts: str = "") -> Notification:
    ctx, delay = _context(state, b, d, old, alts)
    subj, body = render(kind, b.language, ctx)
    n = Notification(
        id=state.next_id("NTF"), booking_id=b.id, passenger_name=b.name, pnr=b.pnr, language=b.language, channel=_channel(b),  # type: ignore[arg-type]
        kind=kind, subject=subj, body=body, itinerary_before=[leg_text(state, l) for l in old], itinerary_after=[leg_text(state, l) for l in b.legs],  # type: ignore[arg-type]
        delay_min=delay, sim_time=state.clock, wall_time=wall_now(), disruption_id=d.id if d else None, decision_id=decision_id,
    )
    state.notifications[n.id] = n
    b.notification_ids.append(n.id)
    return n


def notify_decision(state: OpsState, d: Disruption, decision: Decision, before: dict[str, list[str]], scope: set[str]) -> int:
    """Send personalised notifications after an approved decision. Returns count."""
    idx = RouteIndex(state)
    sent = 0
    for bid in sorted(scope):
        b = state.bookings[bid]
        ev = eval_booking(state, b)
        old = before.get(bid, b.legs)
        changed = b.legs != old
        if changed:
            kind = "update" if any(state.notifications[n].disruption_id == d.id or state.notifications[n].kind in ("rebooked", "update") for n in b.notification_ids) else "rebooked"
            _make(state, b, kind, d, old, decision.id)
            b.status = "rebooked"
            sent += 1
        elif ev.outcome in ("stranded", "missed_connection"):
            node, ready, keep = break_context(state, b, ev)
            dest = state.services[b.original_legs[-1]].dest
            opts = idx.best(node, dest, ready, b.pax_count, keep == 0, limit=2)
            alts = "; ".join(f"{', '.join(state.services[l].number for l in o.legs)} arr {hhmm(o.arrive)}" for o in opts) or "no seats today, our team will contact you"
            _make(state, b, "action_required", d, old, decision.id, alts)
            b.status = "stranded" if ev.outcome == "stranded" else "disrupted"
            sent += 1
        elif ev.outcome == "delayed":
            _make(state, b, "delay", d, old, decision.id)
            if b.status == "confirmed":
                b.status = "disrupted"
            sent += 1
    return sent


# ------------------------------------------------------------ self-service
def self_service_context(state: OpsState, b: Booking) -> tuple[str, int, int]:
    """Return the node/time from which a traveler can still change their trip.

    Completed and in-progress legs are immutable: a passenger must never be
    routed back to an origin they have already left.
    """
    keep = 0
    node = state.services[b.legs[0]].origin
    ready = state.clock
    for i, sid in enumerate(b.legs):
        s = state.services[sid]
        if s.phase == "arrived":
            keep, node, ready = i + 1, s.dest, max(state.clock, s.est_arr + 30)
        elif s.phase == "en_route":
            keep, node, ready = i + 1, s.dest, s.est_arr + 30
            break
        else:
            break
    return node, ready, keep


def options_for(state: OpsState, b: Booking, limit: int = 8) -> tuple[str, list[RebookOption]]:
    """Return (booking_state, options). Eligibility rules:
    - Disrupted/stranded passengers: free change on any mode.
    - Voluntary changes: flex fares free, standard fares $75 per passenger, basic fares not eligible."""
    ev = eval_booking(state, b)
    broken = ev.outcome in ("stranded", "missed_connection")
    disrupted = broken or ev.outcome == "delayed" or b.status in ("disrupted", "stranded")
    dest_node = state.services[b.original_legs[-1]].dest
    if broken:
        node, ready, keep = break_context(state, b, ev)
    else:
        node, ready, keep = self_service_context(state, b)
    if keep >= len(b.legs):
        return "on_track", []
    exclude = set() if broken else set(b.legs[keep:])
    idx = RouteIndex(state)
    found = idx.best(node, dest_node, ready, b.pax_count, keep == 0, exclude=exclude, limit=limit * 2)
    out: list[RebookOption] = []
    for it in found:
        legs = b.legs[:keep] + it.legs
        if not broken and legs == b.legs:
            continue
        svcs: list[Service] = [state.services[l] for l in it.legs]
        if disrupted:
            elig, note, fee = "free_change", "Free change: your trip was disrupted.", 0
        elif b.fare == "basic":
            elig, note, fee = "ineligible", "Basic fares cannot be changed voluntarily.", 0
        elif b.fare == "standard":
            elig, note, fee = "fee_applies", "Standard fare: $75 per passenger change fee.", 75 * b.pax_count
        else:
            elig, note, fee = "free_change", "Flex fare: free change.", 0
        arr = it.arrive
        out.append(RebookOption(
            option_id="OPT-" + "-".join(it.legs), legs=it.legs,
            legs_detail=[{"id": s.id, "number": s.number, "mode": s.mode, "origin": s.origin, "dest": s.dest, "dep": s.est_dep, "arr": s.est_arr, "delay": s.delay_min, "seats_left": s.capacity - s.booked} for s in svcs],
            depart=svcs[0].est_dep, arrive=arr, duration_min=arr - svcs[0].est_dep, transfers=len(svcs) - 1, modes=sorted({s.mode for s in svcs}),
            seats_left=it.seats, delay_vs_plan=max(0, arr - b.planned_arrival), extra_min=it.extra_min, fee_usd=fee,
            eligibility=elig, eligibility_note=note,  # type: ignore[arg-type]
        ))
    out.sort(key=lambda o: (o.eligibility == "ineligible", o.arrive))
    out = out[:limit]
    if out:
        out[0].recommended = out[0].eligibility != "ineligible"
    label = "stranded" if ev.outcome == "stranded" else "missed_connection" if ev.outcome == "missed_connection" else "delayed" if ev.outcome == "delayed" else "on_track"
    return label, out
