#!/usr/bin/env python3
"""Lesson 7 - Everyone in the middle is hostile.

    python3 learn/lesson07_sealing_a_message.py

Every byte a rover sends crosses hardware the mission does not own: relays,
foreign ground stations, terrestrial fibre. The design assumes all of it is
hostile. An adversary can read every packet, change any of them, drop them,
replay them, and stand up their own relay claiming to be part of the fleet.

So the mission does not try to secure the *network*. It secures the
*message*, end to end, and then lets the hostile network carry it.

An envelope has three parts, and the split is the whole idea:

    header      cleartext, because a relay must read the destination to
                route it at all - but signed, so it cannot be edited
    payload     encrypted to the final recipient, so relays carry a box
                they have no key for
    signature   over header and ciphertext together, so one flipped bit
                anywhere is caught on arrival

Python you will meet
    hashlib, hmac, bytes vs str, canonical JSON, base64, exception classes,
    and why hmac.compare_digest exists

A WARNING ABOUT THIS TOY
    This lesson signs with HMAC and "encrypts" with a keystream from a hash,
    using one shared secret. That is enough to *demonstrate* the ideas with
    nothing but the standard library, and it is not what the mission uses.
    A shared secret would be fatal here: every relay would need it to be
    installed anywhere, and possessing it means being able to forge. The
    real system uses Ed25519 signatures (a private key signs, a public key
    verifies, so a relay can verify without being able to forge) and X25519
    key agreement with a fresh ephemeral per envelope (so recovering a
    rover's key next year does not decrypt today's traffic). Read
    marsnet/crypto.py after this - it will make sense.

The real thing
    marsnet/crypto.py (Envelope, Sealer, Opener, KeyRing)
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
from dataclasses import dataclass, field
from typing import Any

from toolkit import head, show, try_this


class CryptoError(Exception):
    """Base for every envelope failure. Never leaks key material."""


class BadSignature(CryptoError):
    pass


class NotForUs(CryptoError):
    pass


class UnknownPeer(CryptoError):
    pass


# ---- keys -------------------------------------------------------------------
#
# In this toy, a "key" is 32 bytes derived from a name. Do not do this - see
# the warning above. But note the *shape*, because the shape is real: each
# node has two keys with two different jobs.

def signing_key(node: str) -> bytes:
    """The key that proves ``node`` wrote something.

    Stands in for an Ed25519 key *pair*. In the real system the sender holds
    a private half and everybody else holds the matching public half, so a
    relay can check a rover's signature without gaining the ability to forge
    one. Here both jobs use the same bytes, which is exactly the property
    you must not ship.
    """
    return hashlib.sha256(f"toy-marsnet/sign/{node}".encode()).digest()


def box_key(node: str) -> bytes:
    """The key that lets ``node``, and only ``node``, open a payload.

    Stands in for X25519 key agreement. Sealing uses the *recipient's* key,
    which is why a rover can seal something for master control that the
    five relays in between cannot read.
    """
    return hashlib.sha256(f"toy-marsnet/box/{node}".encode()).digest()


# ---- the envelope -----------------------------------------------------------


@dataclass
class Envelope:
    """What actually travels. Everything here is safe to hand a stranger.

    ``trace`` is the exception that proves the rule: each relay scribbles
    its name on the way past, and *nothing* is authenticated about it. It
    is a diagnostic breadcrumb. The moment you make an authorization
    decision from it, an attacker gets to write your decisions for you.
    """

    hdr: dict[str, Any]
    ct: str                                     # base64 ciphertext
    sig: str                                    # base64 signature
    trace: list[str] = field(default_factory=list)

    def to_json(self) -> str:
        return json.dumps({"hdr": self.hdr, "ct": self.ct,
                           "sig": self.sig, "trace": self.trace})


def canonical(obj: Any) -> bytes:
    """One object, exactly one byte string.

    ``sort_keys=True`` and tight separators mean two dicts that are equal
    always serialise identically. Without that, an attacker could reorder
    the header's keys, produce different bytes with the same meaning, and
    your signature check would be over something other than what you read.
    """
    return json.dumps(obj, sort_keys=True, separators=(",", ":")).encode()


def keystream(key: bytes, nonce: bytes, length: int) -> bytes:
    """A toy stream cipher: hash(key + nonce + counter), repeated.

    Real AEAD ciphers do far more than this, including authenticating the
    ciphertext themselves. This exists so you can watch bytes go opaque.
    """
    out = bytearray()
    counter = 0
    while len(out) < length:
        out += hashlib.sha256(key + nonce + counter.to_bytes(4, "big")).digest()
        counter += 1
    return bytes(out[:length])


def xor(a: bytes, b: bytes) -> bytes:
    """zip() pairs the bytes; the generator XORs each pair."""
    return bytes(x ^ y for x, y in zip(a, b))


def seal(src: str, dst: str, kind: str, seq: int, ts: float,
         payload: dict[str, Any]) -> Envelope:
    """Build a sealed envelope from ``src`` to ``dst``."""
    hdr = {"v": 1, "src": src, "dst": dst, "kind": kind, "seq": seq, "ts": ts}
    aad = canonical(hdr)                       # "additional authenticated data"

    # Encrypt to the *recipient*. Nobody else has a use for this ciphertext.
    nonce = hashlib.sha256(aad).digest()[:12]
    plaintext = canonical(payload)
    ct = xor(plaintext, keystream(box_key(dst), nonce, len(plaintext)))

    # Sign as the *sender*, over the header AND the ciphertext together, as
    # one message. Signing only the payload would leave the destination
    # editable; signing only the header would leave the payload editable.
    sig = hmac.new(signing_key(src), aad + ct, hashlib.sha256).digest()

    return Envelope(hdr=hdr, ct=base64.b64encode(ct).decode(),
                    sig=base64.b64encode(sig).decode())


def open_envelope(env: Envelope, me: str, known_peers: set[str]) -> dict[str, Any]:
    """Validate and decrypt, or raise.

    The *order* of these checks is a security decision, not a style choice.
    Cheap, non-cryptographic conditions first - is this even for us, do we
    know the sender - then the signature, and only then anything that
    changes our state. Anything that mutates state before the signature is
    verified is a lever an unauthenticated stranger gets to pull.
    """
    hdr = env.hdr
    if hdr.get("dst") != me:
        raise NotForUs(f"addressed to {hdr.get('dst')!r}, we are {me!r}")
    if hdr.get("src") not in known_peers:
        # Not "unverified" - refused. A rogue relay can sign perfectly well
        # with its own key. What it cannot do is be on this list.
        raise UnknownPeer(f"no key on file for {hdr.get('src')!r}")

    aad = canonical(hdr)
    ct = base64.b64decode(env.ct)
    expected = hmac.new(signing_key(hdr["src"]), aad + ct, hashlib.sha256).digest()

    # compare_digest, never ==. A plain comparison returns as soon as two
    # bytes differ, so how long it takes leaks how much of the signature was
    # right, and an attacker can guess one byte at a time. This one takes
    # the same time either way.
    if not hmac.compare_digest(expected, base64.b64decode(env.sig)):
        raise BadSignature("signature does not verify - header or payload "
                           "was altered in transit")

    nonce = hashlib.sha256(aad).digest()[:12]
    return json.loads(xor(ct, keystream(box_key(me), nonce, len(ct))))


def main() -> int:
    fleet = {"rover-01", "master-control", "mod-alpha", "gs-madrid"}

    head("A rover seals an assay for master control")
    env = seal("rover-01", "master-control", "science", seq=41, ts=1_767_225_600.0,
               payload={"sample_id": "s-0042", "marzite_ppb": 1204.5,
                        "lat_deg": 18.44, "lon_deg": 77.45, "depth_in": 9.5})
    print("  This is the entire wire format. Nothing is hidden from you here")
    print("  that is hidden from an attacker:")
    print()
    for line in json.dumps(json.loads(env.to_json()), indent=2).splitlines():
        print("    " + line)
    print()
    print("  The header is readable, because a relay has to read 'dst' to")
    print("  route it. The payload is not. Note what leaks anyway: who is")
    print("  talking to whom, when, and roughly how much. That is traffic")
    print("  analysis, and no amount of encryption removes it.")

    head("The relay carries what it cannot read")
    env.trace.append("mod-alpha")
    try:
        open_envelope(env, "mod-alpha", fleet)
    except CryptoError as exc:
        show("mod-alpha tries to open it", f"{type(exc).__name__}: {exc}")
    print()
    print("  Compromising the entire constellation yields ciphertext and a")
    print("  routing table. That is the point of end-to-end: the relay is")
    print("  not trusted, so it is not given anything to betray.")

    head("Master control opens it")
    env.trace.append("gs-madrid")
    payload = open_envelope(env, "master-control", fleet)
    show("marzite", f"{payload['marzite_ppb']} ppb")
    show("from", f"{payload['lat_deg']}, {payload['lon_deg']} "
                 f"at {payload['depth_in']} inches")
    show("relays it passed through", " -> ".join(env.trace))

    head("A hostile station edits the science in flight")
    tampered = seal("rover-01", "master-control", "science", 42, 1_767_225_600.0,
                    {"sample_id": "s-0043", "marzite_ppb": 1180.0})
    # The attacker cannot read the payload, but they can certainly corrupt
    # it - flip one bit of the ciphertext and see what happens.
    raw = bytearray(base64.b64decode(tampered.ct))
    raw[0] ^= 0x01
    tampered.ct = base64.b64encode(bytes(raw)).decode()
    tampered.trace.append("gs-rogue")
    try:
        open_envelope(tampered, "master-control", fleet)
    except CryptoError as exc:
        show("one bit flipped", f"{type(exc).__name__}")
        show("last hop that touched it", tampered.trace[-1])
    print()
    print("  Refused, and the rejection names the leg it came in through.")
    print("  Five of these clustering on one hop is how the mission spots a")
    print("  hostile receive site - not by trusting the trace, but by")
    print("  noticing where the failures pile up.")

    head("The attacker tries editing the header instead")
    redirected = seal("rover-01", "master-control", "science", 43,
                      1_767_225_600.0, {"marzite_ppb": 990.0})
    redirected.hdr["dst"] = "gs-rogue"          # "send it to me instead"
    try:
        open_envelope(redirected, "gs-rogue", fleet | {"gs-rogue"})
    except CryptoError as exc:
        show("redirect the destination", f"{type(exc).__name__}")
    print()
    print("  The header is cleartext but it is *signed*. Readable and")
    print("  editable are different properties, and confusing them is where")
    print("  most real protocol bugs live.")

    head("And tries introducing itself as a rover")
    imposter = seal("rover-99", "master-control", "science", 1, 1_767_225_600.0,
                    {"marzite_ppb": 999999.0})
    try:
        open_envelope(imposter, "master-control", fleet)
    except CryptoError as exc:
        show("a rover nobody has ever heard of", f"{type(exc).__name__}: {exc}")
    print()
    print("  Its signature is perfectly valid - over its own key. Being")
    print("  cryptographically correct and being part of the mission are")
    print("  two different questions, and the keyring answers the second.")

    try_this("""
    1. Change one character of the *body* of a payload before sealing and
       compare the two ciphertexts. How much of the output changes?
    2. Sign only `ct`, leaving `aad` out of both hmac.new calls. Now seal a
       telemetry envelope, change hdr["kind"] to "command" in flight, and
       open it. The signature check passes - you just made the header
       attacker-writable. It still fails a moment later, but only by luck:
       this toy derives its nonce from the header, so the decrypt garbles.
       Security that works by accident is not security. Put the aad back.
    3. Replace hmac.compare_digest with ==. Everything still passes. Write
       down why the tests cannot catch what you just broke.
    4. Two envelopes sealed with the same header produce the same nonce and
       the same keystream. Work out why that is dangerous for a stream
       cipher, then look at how marsnet/crypto.py avoids it with a fresh
       ephemeral key per envelope.
    5. Open marsnet/crypto.py and find _open(). Read the checks in order and
       find the comment explaining why replay is checked last. That is
       lesson 8.
    """)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
